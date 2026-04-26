# -*- coding: utf-8 -*-
import os
import re
import sys
import json
import time
import copy
import queue
import subprocess
import datetime
import hashlib
import random
import pathlib
import glob
import shutil
import tempfile
import urllib.request
import urllib.error
import urllib.parse

from webstudio.browser.driver import init_selenium_driver
from webstudio.browser.builtin import create_builtin_driver, is_builtin_config
from webstudio.actions.catalog import SINGLE_ELEMENT_ACTIONS
from webstudio.utils.helpers import split_var_path, walk_path, atomic_write_text

try:
    from selenium.webdriver.common.by import By
    from selenium.webdriver.common.keys import Keys
    from selenium.webdriver.support.ui import WebDriverWait, Select
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.common.exceptions import TimeoutException, NoSuchElementException
    HAS_SELENIUM = True
except ImportError:
    # No Selenium installed: fall back to the bundled stand-ins so automations
    # keep working on the built-in browser.
    from webstudio.browser.selenium_shims import (
        By, Keys, WebDriverWait, Select, EC, ActionChains,
        TimeoutException, NoSuchElementException,
    )
    HAS_SELENIUM = False

DEFAULT_TIMEOUT = 10  # seconds; override with "wait_timeout" in the webdriver config

COMPARISON_RE = re.compile(r"^\s*(.+?)\s+(==|!=|>=|<=|>|<)\s+(.+?)\s*$", re.S)
_INT_RE = re.compile(r"^[+-]?\d+$")
_FLOAT_RE = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
KEY_ALIASES = {"ESC": "ESCAPE", "RETURN": "ENTER", "DEL": "DELETE"}


# --------------------------------------------------------------------------- #
# Generic helpers
# --------------------------------------------------------------------------- #
def get_selenium_locator(by_str, value):
    mapping = {
        "CSS Selector": By.CSS_SELECTOR,
        "XPath": By.XPATH,
        "ID": By.ID,
        "Class Name": By.CLASS_NAME,
        "Name": By.NAME,
        "Tag Name": By.TAG_NAME,
        "Link Text": By.LINK_TEXT,
        "Partial Link Text": By.PARTIAL_LINK_TEXT
    }
    return (mapping.get(by_str, By.XPATH), value)

def log_verbose(parent_window, msg):
    """Log message only if verbose logging is enabled in settings or if it's an error."""
    config = getattr(parent_window, "webdriver_config", {})
    if config.get("verbose_logging", False) or "ERROR" in msg:
        parent_window.log_message(msg)

def log_ai(parent_window, msg):
    """Always show an AI request and its answer in the log.

    The answer of an AI action is the result of the run, not a debugging
    detail, so it is shown even when verbose logging is off.
    """
    if parent_window is None:
        return
    try:
        parent_window.log_message(f"[AI] {msg}")
    except Exception:
        pass

def _preview(text, limit=300):
    """A short, single-line excerpt of a text, for the log."""
    flat = " ".join(str(text or "").split())
    if len(flat) <= limit:
        return flat
    return flat[:limit] + f"… (+{len(flat) - limit} characters)"

def get_timeout(parent_window):
    try:
        return float(getattr(parent_window, "webdriver_config", {}).get("wait_timeout", DEFAULT_TIMEOUT))
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT

def snapshot_vars(runtime_vars):
    """Copy of the variables that is safe to hand to the UI thread."""
    try:
        return copy.deepcopy(runtime_vars)
    except Exception:
        return dict(runtime_vars)

def notify_vars(parent_window, runtime_vars):
    parent_window.ui_queue.put(("vars_updated", snapshot_vars(runtime_vars)))

def interruptible_sleep(parent_window, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if getattr(parent_window, "stop_requested", False):
            return
        time.sleep(min(0.1, max(0.0, end - time.monotonic())))

def _to_int(value):
    if isinstance(value, int):
        return int(value)
    return int(float(str(value).strip()))

def _dest(action, key, default):
    return str(action.get(key) or default).strip().lstrip("@")

def _is_quoted(s):
    return len(s) >= 2 and s[0] == s[-1] and s[0] in "'\""

def start_driver(parent_window, driver):
    """Return the running driver, starting the browser if needed."""
    if driver:
        return driver
    if is_builtin_config(getattr(parent_window, "webdriver_config", {})):
        log_verbose(parent_window, "[VERBOSE] Attaching to the built-in browser...")
        driver = create_builtin_driver(parent_window)
    else:
        log_verbose(parent_window, "[VERBOSE] Initializing Selenium WebDriver...")
        driver = init_selenium_driver(parent_window.webdriver_config)
    if not driver:
        raise RuntimeError("Failed to initialize Selenium WebDriver. Check browser and driver installation.")
    parent_window.active_driver = driver
    return driver

def require_driver(driver, action_name):
    if not driver:
        raise RuntimeError(f"'{action_name}' needs an open browser. Add an 'Open URL' action before it.")
    return driver

def _wait_for_alert(d, timeout):
    """Poll until a JavaScript dialog is open.

    Works the same for real Selenium drivers, the built-in driver and the
    bundled shims: keep polling while the browser says "no dialog yet".
    """
    if getattr(d, "IS_BUILTIN", False):
        # The built-in driver keeps dialogs in its own broker and can pump the
        # main loop while it waits (needed when called from the main thread).
        return d.wait_for_alert(timeout)
    end = time.monotonic() + max(0.1, float(timeout))
    last = None
    while True:
        try:
            alert = d.switch_to.alert
            _ = alert.text
            return alert
        except Exception as exc:
            # Only keep polling for "there is no dialog"; anything else (a
            # closed window, a driver bug, ...) must surface immediately.
            if type(exc).__name__ != "NoAlertPresentException":
                raise
            last = exc
        if time.monotonic() >= end:
            raise TimeoutException(f"No JavaScript dialog was opened within {timeout} seconds.") from last
        time.sleep(0.2)


# --------------------------------------------------------------------------- #
# Variable resolution & typing
# --------------------------------------------------------------------------- #
def classify_expr(expr, runtime_vars):
    """'var' (variable reference), 'quoted' (string literal) or 'bare' (unquoted literal)."""
    s = str(expr).strip()
    if s.startswith("@"):
        return "var"
    if _is_quoted(s):
        return "quoted"
    # A legacy name may itself hold a dot; an exact match wins over a path.
    if s in runtime_vars:
        return "var"
    base, _ = split_var_path(s)
    return "var" if base in runtime_vars else "bare"

def auto_cast(value):
    """'true' -> True, '10' -> 10, '2.5' -> 2.5; everything else is returned unchanged."""
    if not isinstance(value, str):
        return value
    s = value.strip()
    if s.lower() == "true":
        return True
    if s.lower() == "false":
        return False
    if _INT_RE.match(s):
        return int(s)
    if _FLOAT_RE.match(s):
        return float(s)
    return value

def resolve_val(val_str, runtime_vars, parent_window=None):
    if not isinstance(val_str, str):
        return val_str

    clean_val = val_str.strip()
    var_expr = clean_val.lstrip("@")

    # A legacy name may itself hold a dot; an exact match wins over a path.
    if var_expr in runtime_vars:
        resolved = runtime_vars[var_expr]
        if parent_window:
            log_verbose(parent_window, f"[VERBOSE RESOLVE] Lookup variable '@{var_expr}' -> {repr(resolved)} [Type: {type(resolved).__name__}]")
        return resolved

    # quoted literal strings
    if _is_quoted(clean_val):
        lit_val = clean_val[1:-1]
        if parent_window:
            log_verbose(parent_window, f"[VERBOSE RESOLVE] Literal string '{val_str}' -> {repr(lit_val)}")
        return lit_val

    # paths through dictionaries and lists: cfg.key, items[0],
    # items[0].name, @data['a'][0]
    if not _is_quoted(clean_val):
        base, keys = split_var_path(var_expr)
        if base in runtime_vars and keys:
            try:
                resolved = walk_path(runtime_vars[base], keys)
            except (KeyError, IndexError, TypeError) as e:
                raise ValueError(f"Cannot resolve '{val_str}': {e!r}") from e
            if parent_window:
                log_verbose(parent_window, f"[VERBOSE RESOLVE] Lookup path '{val_str}' -> {repr(resolved)} [Type: {type(resolved).__name__}]")
            return resolved

    if parent_window:
        log_verbose(parent_window, f"[VERBOSE RESOLVE] Unresolved literal/value '{val_str}'")
    return val_str

def resolve_path(value, runtime_vars, parent_window=None):
    """A file or folder setting, resolving only an explicit ``@variable``.

    Paths are literals.  A bare name may happen to match a variable (a
    folder called ``data``, say), and brackets in a filename are not list
    subscripts, so passing a path through :func:`resolve_val` would silently
    turn it into something else.
    """
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not text.startswith("@"):
        return text
    return resolve_val(text, runtime_vars, parent_window)


def resolve_typed(expr, runtime_vars, parent_window=None):
    """Like resolve_val, but unquoted literals get their natural type (5 -> int, true -> bool)."""
    kind = classify_expr(expr, runtime_vars) if isinstance(expr, str) else "var"
    value = resolve_val(expr, runtime_vars, parent_window)
    return auto_cast(value) if kind == "bare" else value

def _detach(value):
    """Containers are copied so two variables never alias the same list/dict."""
    return copy.deepcopy(value) if isinstance(value, (dict, list)) else value

def _get_container(action, key, runtime_vars, parent_window, expected, label):
    raw = action.get(key, "")
    obj = resolve_val(raw, runtime_vars, parent_window)
    if not isinstance(obj, expected):
        raise TypeError(f"'{raw}' is not a {label} (got {type(obj).__name__}).")
    return obj


# --------------------------------------------------------------------------- #
# Conditions (If / While)
# --------------------------------------------------------------------------- #
def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)

def coerce_operands(left, right, right_kind):
    if isinstance(left, str):
        left = left.strip()
    if isinstance(right, str):
        right = right.strip()
        if right_kind == "bare":
            right = None if right.lower() == "none" else auto_cast(right)

    # number vs numeric string -> compare as numbers
    if isinstance(left, str) and _is_number(right):
        cast = auto_cast(left)
        left = cast if _is_number(cast) else left
    elif isinstance(right, str) and _is_number(left):
        cast = auto_cast(right)
        right = cast if _is_number(cast) else right

    # bool vs "true"/"false" text
    if isinstance(left, bool) and isinstance(right, str) and right.lower() in ("true", "false"):
        right = right.lower() == "true"
    elif isinstance(right, bool) and isinstance(left, str) and left.lower() in ("true", "false"):
        left = left.lower() == "true"
    return left, right

def evaluate_condition(condition, runtime_vars, parent_window):
    m = COMPARISON_RE.match(condition or "")
    if not m:
        raise ValueError(f"Invalid condition '{condition}'. Expected: <value> <==|!=|>|<|>=|<=> <value>")
    left_expr, op, right_expr = m.groups()

    left = resolve_val(left_expr, runtime_vars, parent_window)
    right = resolve_val(right_expr, runtime_vars, parent_window)
    left, right = coerce_operands(left, right, classify_expr(right_expr, runtime_vars))

    try:
        if op == "==":
            result = left == right
        elif op == "!=":
            result = left != right
        elif op == ">":
            result = left > right
        elif op == "<":
            result = left < right
        elif op == ">=":
            result = left >= right
        else:
            result = left <= right
    except TypeError:
        raise TypeError(f"Cannot compare {type(left).__name__} {op} {type(right).__name__}: {left!r} {op} {right!r}")

    log_verbose(parent_window, f"[VERBOSE] Condition: {left!r} [{type(left).__name__}] {op} {right!r} [{type(right).__name__}] -> {result}")
    return result


# --------------------------------------------------------------------------- #
# Math
# --------------------------------------------------------------------------- #
def _to_num(x):
    if _is_number(x):
        return x
    if isinstance(x, str):
        s = x.strip()
        if _INT_RE.match(s):
            return int(s)
        if _FLOAT_RE.match(s):
            return float(s)
        return x
    return str(x)

def run_math(expression, runtime_vars, parent_window):
    if "=" not in expression:
        raise ValueError(f"Invalid math expression '{expression}'. Expected: target = a + b")
    target, expr = [p.strip() for p in expression.split("=", 1)]
    target = target.lstrip("@")

    for op in ("+", "-", "*"):
        if f" {op} " in expr:
            left, right = [x.strip() for x in expr.split(f" {op} ", 1)]
            break
    else:
        raise ValueError(f"Invalid math expression '{expression}'. Use '+', '-' or '*' with spaces around it.")

    v1 = _to_num(resolve_val(left, runtime_vars, parent_window))
    v2 = _to_num(resolve_val(right, runtime_vars, parent_window))
    both_num = _is_number(v1) and _is_number(v2)

    if op == "+":
        result = v1 + v2 if both_num else str(v1) + str(v2)
    elif op == "-":
        if not both_num:
            raise TypeError(f"Subtraction needs two numbers, got {v1!r} and {v2!r}")
        result = v1 - v2
    else:
        if not (both_num or (isinstance(v1, str) and isinstance(v2, int)) or (isinstance(v1, int) and isinstance(v2, str))):
            raise TypeError(f"Cannot multiply {v1!r} by {v2!r}")
        result = v1 * v2
    runtime_vars[target] = result
    return target, result


# --------------------------------------------------------------------------- #
# API call
# --------------------------------------------------------------------------- #
def _parse_headers(raw):
    if isinstance(raw, dict):
        return {str(k): str(v) for k, v in raw.items()}
    text = str(raw or "").strip()
    if not text:
        return {}
    if text.startswith("{"):
        try:
            return {str(k): str(v) for k, v in json.loads(text).items()}
        except (json.JSONDecodeError, AttributeError):
            pass
    headers = {}
    # "A: 1, B: 2" or one per line; commas inside a value ("Accept: a, b") are kept
    for part in re.split(r"\n|,\s*(?=[\w-]+\s*:)", text):
        if ":" in part:
            k, v = part.split(":", 1)
            headers[k.strip()] = v.strip()
    return headers

def _build_body(raw, headers):
    if raw is None or raw == "":
        return None
    if isinstance(raw, (dict, list)):
        data, ctype = json.dumps(raw), "application/json"
    else:
        data = str(raw)
        stripped = data.strip()
        if stripped and stripped[0] in "{[":
            ctype = "application/json"
        elif "=" in stripped:
            ctype = "application/x-www-form-urlencoded"
        else:
            ctype = "text/plain"
    if not any(k.lower() == "content-type" for k in headers):
        headers["Content-Type"] = ctype
    return data.encode("utf-8")

def run_api_call(action, runtime_vars, parent_window):
    method = str(action.get("method", "GET")).upper()
    url = str(resolve_val(action.get("url", ""), runtime_vars, parent_window))
    dest_var = _dest(action, "save_to", "api_response")

    headers = _parse_headers(resolve_val(action.get("headers", ""), runtime_vars, parent_window))
    body_raw = resolve_val(action.get("body", ""), runtime_vars, parent_window)
    body = None
    if method in ("POST", "PUT", "DELETE", "PATCH"):
        body = _build_body(body_raw, headers)
    elif body_raw not in (None, ""):
        log_verbose(parent_window, f"[VERBOSE] Request body ignored for {method} request.")
    if not any(k.lower() == "user-agent" for k in headers):
        headers["User-Agent"] = "WebStudio/1.0"

    log_verbose(parent_window, f"[VERBOSE] API Call [{method}] {url} | headers={headers} | body={'yes' if body else 'no'}")
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            charset = resp.headers.get_content_charset() or "utf-8"
            resp_body = resp.read().decode(charset, "replace")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {e.code} {e.reason} from {url}: {detail}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"Request to {url} failed: {e.reason}") from e

    try:
        runtime_vars[dest_var] = json.loads(resp_body)
    except json.JSONDecodeError:
        runtime_vars[dest_var] = resp_body
    return dest_var


# A variable reference written inside a longer text: "@name" in a prompt.
_INLINE_VAR_RE = re.compile(r"@([A-Za-z_][A-Za-z0-9_]*)")


def _expand_inline_vars(text, runtime_vars, parent_window=None):
    """Replace every "@name" in ``text`` with the value of that variable.

    Unknown names are left as they are: the prompt may legitimately contain
    an "@" that is not a variable at all.
    """
    def replace(match):
        name = match.group(1)
        if name in runtime_vars:
            value = runtime_vars[name]
            return "" if value is None else str(value)
        return match.group(0)

    return _INLINE_VAR_RE.sub(replace, str(text))


def run_prompt_ai(action, runtime_vars, parent_window):
    """Send the action's prompt to the AI provider and store the answer."""
    from webstudio import ai as ai_module

    config = dict(getattr(parent_window, "ai_config", None) or {})
    provider = str(action.get("provider") or "").strip()
    if provider:
        config["provider"] = provider
    model = str(action.get("model") or "").strip()
    if model:
        config["model"] = model

    raw_prompt = action.get("prompt", "")
    if isinstance(raw_prompt, str):
        prompt = _expand_inline_vars(raw_prompt, runtime_vars, parent_window)
    else:
        prompt = str(resolve_val(raw_prompt, runtime_vars, parent_window))

    # The attached variables hold paths to files; a variable holding a note is
    # attached as text instead.
    attachments = []
    for name in (action.get("files") or []):
        attachments.append(resolve_val(str(name), runtime_vars, parent_window))

    dest_var = _dest(action, "save_to", "ai_response")
    log_ai(parent_window,
           f"Prompt AI → {config.get('provider')}/{config.get('model')}"
           + (f" · {len(attachments)} attachment(s)" if attachments else ""))
    log_ai(parent_window, f"Prompt: {_preview(prompt)}")
    answer = ai_module.run_prompt(config, prompt, attachments)
    log_ai(parent_window, f"Answer: {_preview(answer, 1000)}")
    log_ai(parent_window, f"Saved to @{dest_var}")
    runtime_vars[dest_var] = answer
    return dest_var


# The content the "Extract Fields with AI" action can read.
SOURCE_PAGE = "page"          # the visible text of the current page
SOURCE_HTML = "html"          # the markup of the current page
SOURCE_SCREENSHOT = "shot"    # a picture of the page, for a vision model
SOURCE_VARIABLE = "variable"  # the content comes from a variable

# A page can hold megabytes of text; the model never sees all of it, so the
# content is cut before it is sent and the user is told about it.
PAGE_TEXT_LIMIT = 60000
PAGE_HTML_LIMIT = 120000


def _page_text(driver):
    """The visible text of the current page, and whether it was cut."""
    text = str(driver.execute_script(
        "return document.body ? document.body.innerText : '';") or "")
    if len(text) > PAGE_TEXT_LIMIT:
        return text[:PAGE_TEXT_LIMIT], True
    return text, False


def _capture_screenshot(driver):
    """Save a picture of the current page and return its path."""
    folder = tempfile.mkdtemp(prefix="webstudio_ai_")
    path = os.path.join(folder, "page.png")
    driver.save_screenshot(path)
    return path


def run_extract_fields(action, runtime_vars, parent_window, driver):
    """Ask the model for the given fields and store them as a dictionary."""
    from webstudio import ai as ai_module

    config = dict(getattr(parent_window, "ai_config", None) or {})
    provider = str(action.get("provider") or "").strip()
    if provider:
        config["provider"] = provider
    model = str(action.get("model") or "").strip()
    if model:
        config["model"] = model

    fields = action.get("fields") or []
    if not fields:
        raise RuntimeError("This action has no fields to extract.")

    source = str(action.get("source") or SOURCE_PAGE).strip() or SOURCE_PAGE
    content = ""
    attachments = []
    temp_folder = None
    cut = False

    # Files attached to the action are always sent along.
    for name in (action.get("files") or []):
        attachments.append(resolve_val(str(name), runtime_vars, parent_window))

    try:
        if source == SOURCE_VARIABLE:
            var_name = str(action.get("content") or "").strip().lstrip("@")
            if not var_name:
                raise RuntimeError("No content variable is selected for this action.")
            if var_name not in runtime_vars:
                raise RuntimeError(f"The variable '@{var_name}' does not exist.")
            content = str(resolve_val(f"@{var_name}", runtime_vars, parent_window) or "")
        elif source == SOURCE_SCREENSHOT:
            d = require_driver(driver, "Extract_Fields_with_AI")
            shot = _capture_screenshot(d)
            temp_folder = os.path.dirname(shot)
            attachments.append(shot)
            content = "The attached screenshot shows the page."
        elif source == SOURCE_HTML:
            d = require_driver(driver, "Extract_Fields_with_AI")
            content = str(d.page_source or "")
            if len(content) > PAGE_HTML_LIMIT:
                content = content[:PAGE_HTML_LIMIT]
                cut = True
        else:
            d = require_driver(driver, "Extract_Fields_with_AI")
            content, cut = _page_text(d)

        content = content.strip()
        if not content and not attachments:
            raise RuntimeError(
                "There is no content to read. Open a page first, or pick a "
                "variable that holds the content.")

        dest_var = _dest(action, "save_to", "ai_fields")
        log_ai(parent_window,
               f"Extract Fields → {config.get('provider')}/{config.get('model')}"
               f" · {len(fields)} field(s) · source: {source}")
        if cut:
            log_ai(parent_window, "The content was cut before it was sent to the model.")
        result = ai_module.extract_fields(
            config, fields, content, attachments,
            on_answer=lambda answer: log_ai(parent_window, f"Answer: {_preview(answer, 1000)}"))
        for key, value in result.items():
            log_ai(parent_window, f"  {key} = {_preview(value, 120)}")
        log_ai(parent_window, f"Saved to @{dest_var}")
        runtime_vars[dest_var] = result
        return dest_var
    finally:
        if temp_folder:
            shutil.rmtree(temp_folder, ignore_errors=True)


# --------------------------------------------------------------------------- #
# Browser actions
# --------------------------------------------------------------------------- #
def _resolve_key(name):
    if not isinstance(name, str):
        name = str(name)
    key = KEY_ALIASES.get(name.strip().upper(), name.strip().upper())
    value = getattr(Keys, key, None)
    if value is None:
        raise ValueError(f"Unknown key '{name}'. Try ENTER, TAB, ESCAPE, BACKSPACE, SPACE, DELETE, ARROW_DOWN, ...")
    return value

def _parse_pair(value):
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return float(value[0]), float(value[1])
    parts = [p for p in re.split(r"[,xX\s]+", str(value).strip()) if p]
    if len(parts) != 2:
        raise ValueError(f"Expected two numbers like '800, 600', got '{value}'")
    return float(parts[0]), float(parts[1])

def _download(url, dest_path):
    req = urllib.request.Request(url, headers={"User-Agent": "WebStudio/1.0"})
    directory = os.path.dirname(os.path.abspath(dest_path))
    os.makedirs(directory, exist_ok=True)
    # Download to a temp file first so a failed download never truncates an
    # existing file at the destination.
    fd, tmp_path = tempfile.mkstemp(prefix=".webstudio-dl-", suffix=".part", dir=directory)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp, os.fdopen(fd, "wb") as f:
            shutil.copyfileobj(resp, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, dest_path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

def _run_element_action(pw, name, action, runtime_vars, driver, timeout):
    d = require_driver(driver, name)
    by_str = action.get("locator_strategy", "XPath")
    sel = resolve_val(action.get("locator_value", ""), runtime_vars, pw)
    loc = get_selenium_locator(by_str, sel)
    res = lambda key, default="": resolve_val(action.get(key, default), runtime_vars, pw)
    wait = lambda cond: WebDriverWait(d, timeout).until(cond(loc))
    log_verbose(pw, f"[VERBOSE] {name} on element by {by_str}: '{sel}'")

    if name == "Type_Text":
        wait(EC.element_to_be_clickable).send_keys(str(res("text")))
    elif name == "Press_Key":
        wait(EC.element_to_be_clickable).send_keys(_resolve_key(res("key", "ENTER")))
    elif name == "Press_Element":
        wait(EC.element_to_be_clickable).click()
    elif name == "Double_Click_Element":
        el = wait(EC.element_to_be_clickable)
        if getattr(d, "IS_BUILTIN", False):
            d.double_click(el)
        else:
            ActionChains(d).double_click(el).perform()
    elif name == "Right_Click_Element":
        el = wait(EC.element_to_be_clickable)
        if getattr(d, "IS_BUILTIN", False):
            d.context_click(el)
        else:
            ActionChains(d).context_click(el).perform()
    elif name == "Hover_Over_Element":
        el = wait(EC.visibility_of_element_located)
        if getattr(d, "IS_BUILTIN", False):
            d.move_to(el)
        else:
            ActionChains(d).move_to_element(el).perform()
    elif name == "Select_Dropdown_Option":
        dropdown = Select(wait(EC.presence_of_element_located))
        option = str(res("option"))
        try:
            dropdown.select_by_visible_text(option)
        except NoSuchElementException:
            dropdown.select_by_value(option)
    elif name == "Check_Box":
        el = wait(EC.element_to_be_clickable)
        if not el.is_selected():
            el.click()
    elif name == "Upload_File":
        wait(EC.presence_of_element_located).send_keys(
            str(resolve_path(action.get("file", ""), runtime_vars, pw)))
    elif name == "Scroll_to_Element":
        el = wait(EC.presence_of_element_located)
        d.execute_script("arguments[0].scrollIntoView({behavior: 'smooth', block: 'center'});", el)
    elif name == "Get_Element_Text":
        dest = _dest(action, "save_to", "scraped_text")
        runtime_vars[dest] = wait(EC.presence_of_element_located).text
        notify_vars(pw, runtime_vars)
    elif name == "Get_Element_Attribute":
        dest = _dest(action, "save_to", "scraped_attr")
        runtime_vars[dest] = wait(EC.presence_of_element_located).get_attribute(action.get("attribute", "href"))
        notify_vars(pw, runtime_vars)
    elif name == "Extract_Table_Data":
        dest = _dest(action, "save_to", "table_data")
        table = wait(EC.presence_of_element_located)
        rows = []
        for tr in table.find_elements(By.XPATH, ".//tr"):
            rows.append([c.text.strip() for c in tr.find_elements(By.XPATH, "./th|./td")])
        runtime_vars[dest] = rows
        notify_vars(pw, runtime_vars)
        log_verbose(pw, f"[VERBOSE] Extracted {len(rows)} table rows into @{dest}")
    elif name == "Wait_for_Element_Visible":
        wait(EC.visibility_of_element_located)
    elif name == "Wait_for_Element_Clickable":
        wait(EC.element_to_be_clickable)
    elif name == "Wait_for_Element_Invisible":
        wait(EC.invisibility_of_element_located)
    elif name == "Wait_for_Element_Stale":
        try:
            el = WebDriverWait(d, 2).until(EC.presence_of_element_located(loc))
        except TimeoutException:
            log_verbose(pw, "[VERBOSE] Element is already gone; nothing to wait for.")
            return
        WebDriverWait(d, timeout).until(EC.staleness_of(el))
    elif name == "Assert_Element_Exists":
        try:
            wait(EC.presence_of_element_located)
        except TimeoutException:
            raise AssertionError(f"Element not found ({by_str}: {sel})")
    elif name == "Save_Element_to_Disk":
        el = wait(EC.presence_of_element_located)
        file_url = el.get_attribute(action.get("attribute", "src"))
        if not file_url:
            raise ValueError(f"Element has no '{action.get('attribute', 'src')}' attribute to download.")
        file_url = urllib.parse.urljoin(d.current_url, file_url)
        dest_path = os.path.expanduser(str(resolve_path(
            action.get("folder") or "downloaded_file.jpg", runtime_vars, pw)))
        if os.path.isdir(dest_path):
            base = os.path.basename(urllib.parse.urlparse(file_url).path) or "downloaded_file.jpg"
            dest_path = os.path.join(dest_path, base)
        os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
        _download(file_url, dest_path)
        log_verbose(pw, f"[VERBOSE] Saved element file from {file_url} to {dest_path}")
    else:
        raise NotImplementedError(name)

def run_browser_action(pw, name, action, runtime_vars, driver):
    """Runs every non-flow browser action. Returns True if `name` was handled."""
    timeout = get_timeout(pw)
    res = lambda key, default="": resolve_val(action.get(key, default), runtime_vars, pw)

    if name in SINGLE_ELEMENT_ACTIONS:
        _run_element_action(pw, name, action, runtime_vars, driver, timeout)
        return True

    if name == "Drag_and_Drop_Element":
        d = require_driver(driver, name)
        src_loc = get_selenium_locator(action.get("source_strategy", "XPath"), res("source_value"))
        tgt_loc = get_selenium_locator(action.get("target_strategy", "XPath"), res("target_value"))
        src = WebDriverWait(d, timeout).until(EC.presence_of_element_located(src_loc))
        tgt = WebDriverWait(d, timeout).until(EC.presence_of_element_located(tgt_loc))
        if getattr(d, "IS_BUILTIN", False):
            d.drag_and_drop(src, tgt)
        else:
            ActionChains(d).drag_and_drop(src, tgt).perform()
        return True

    handled = {
        "Go_Back", "Go_Forward", "Refresh_Page", "Switch_Tab", "Switch_to_Frame", "Switch_to_Parent_Frame",
        "Maximize_Window", "Minimize_Window", "Fullscreen_Window", "Set_Window_Size",
        "Add_Cookie", "Delete_Cookie", "Delete_All_Cookies", "Take_Screenshot",
        "Get_Page_Title", "Get_Current_URL", "Wait_for_Page_to_Load", "Wait_for_URL_to_Contain",
        "Wait_for_Page_Title", "Execute_JavaScript", "Accept_Alert", "Dismiss_Alert", "Scroll_by_Pixels",
    }
    if name not in handled:
        return False

    d = require_driver(driver, name)

    if name == "Go_Back":
        d.back()
    elif name == "Go_Forward":
        d.forward()
    elif name == "Refresh_Page":
        d.refresh()
    elif name == "Switch_Tab":
        idx = _to_int(res("index", "0"))
        handles = d.window_handles
        if not -len(handles) <= idx < len(handles):
            raise IndexError(f"Tab index {idx} out of range ({len(handles)} tabs open)")
        d.switch_to.window(handles[idx])
    elif name == "Switch_to_Frame":
        target = res("frame")
        if isinstance(target, str) and re.fullmatch(r"-?\d+", target.strip()):
            target = int(target.strip())
        d.switch_to.frame(target)
    elif name == "Switch_to_Parent_Frame":
        d.switch_to.parent_frame()
    elif name == "Maximize_Window":
        d.maximize_window()
    elif name == "Minimize_Window":
        d.minimize_window()
    elif name == "Fullscreen_Window":
        d.fullscreen_window()
    elif name == "Set_Window_Size":
        w, h = _parse_pair(res("size"))
        d.set_window_size(int(w), int(h))
    elif name == "Scroll_by_Pixels":
        x, y = _parse_pair(res("offset"))
        d.execute_script("window.scrollBy(arguments[0], arguments[1]);", x, y)
    elif name == "Add_Cookie":
        cookie = res("cookie")
        if not isinstance(cookie, dict):
            if "=" not in str(cookie):
                raise ValueError(f"Cookie must look like Name=Value, got '{cookie}'")
            k, v = str(cookie).split("=", 1)
            cookie = {"name": k.strip(), "value": v.strip()}
        d.add_cookie(cookie)
    elif name == "Delete_Cookie":
        d.delete_cookie(str(res("cookie")))
    elif name == "Delete_All_Cookies":
        d.delete_all_cookies()
    elif name == "Take_Screenshot":
        path = os.path.expanduser(str(resolve_path(
            action.get("path") or "screenshot.png", runtime_vars, pw)))
        if os.path.isdir(path):
            path = os.path.join(path, time.strftime("screenshot_%Y%m%d_%H%M%S.png"))
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        if not d.save_screenshot(path):
            raise RuntimeError(f"Could not save screenshot to {path}")
        log_verbose(pw, f"[VERBOSE] Screenshot saved to {path}")
    elif name in ("Get_Page_Title", "Get_Current_URL"):
        dest = _dest(action, "save_to", "page_title" if name == "Get_Page_Title" else "current_url")
        runtime_vars[dest] = d.title if name == "Get_Page_Title" else d.current_url
        notify_vars(pw, runtime_vars)
    elif name == "Wait_for_Page_to_Load":
        t = float(res("timeout", timeout))
        WebDriverWait(d, t).until(lambda drv: drv.execute_script("return document.readyState") == "complete")
    elif name == "Wait_for_URL_to_Contain":
        WebDriverWait(d, timeout).until(EC.url_contains(str(res("url_part"))))
    elif name == "Wait_for_Page_Title":
        WebDriverWait(d, timeout).until(EC.title_contains(str(res("title"))))
    elif name == "Execute_JavaScript":
        result = d.execute_script(action.get("code", ""))
        log_verbose(pw, f"[VERBOSE] JS execution result: {result}")
    elif name in ("Accept_Alert", "Dismiss_Alert"):
        alert = _wait_for_alert(d, timeout)
        alert.accept() if name == "Accept_Alert" else alert.dismiss()
    return True


# --------------------------------------------------------------------------- #
# Main interpreter
# --------------------------------------------------------------------------- #
_EXEC_DEPTH = 0


def execute_actions(parent_window, actions_list, runtime_vars, driver=None):
    """Run an action list and write mutated browser profiles back afterwards.

    Nested blocks (If/While/Try children) recurse through this wrapper, so
    the profile snapshot runs exactly once per outermost run — on success,
    stop and error alike.
    """
    global _EXEC_DEPTH
    _EXEC_DEPTH += 1
    try:
        return _execute_actions_impl(parent_window, actions_list, runtime_vars, driver)
    finally:
        _EXEC_DEPTH -= 1
        if _EXEC_DEPTH == 0:
            try:
                from webstudio.browser import profiles
                profiles.sync_dirty_profiles()
            except Exception as exc:
                print(f"Could not write browser profile changes back: {exc}")


def _execute_actions_impl(parent_window, actions_list, runtime_vars, driver=None):
    pw = parent_window
    driver = driver or getattr(pw, "active_driver", None)
    prev_if = None    # result of the preceding If Condition (consumed by Else Block)
    prev_try = None   # {"error": Exception | None} of the preceding Try / Catch (Catch / Finally)

    def res(expr):
        return resolve_val(expr, runtime_vars, pw)

    def run_block(act):
        """Run an action's children. Returns True if a Break was hit."""
        nonlocal driver
        if not act.get("children"):
            return False
        driver, brk = execute_actions(pw, act["children"], runtime_vars, driver)
        return brk

    for index, action in enumerate(actions_list):
        if pw.check_pause_and_stop():
            log_verbose(pw, "[VERBOSE] Execution paused or stopped by user.")
            return driver, False

        name = action["name"]
        if name not in ("If_Condition", "Else_Block", "Comment_Note"):
            prev_if = None
        if name not in ("Try_Catch", "Catch_Block", "Finally_Block", "Comment_Note"):
            prev_try = None

        pw.ui_queue.put(("highlight", action))
        log_verbose(pw, f"[VERBOSE] >>> Starting Action [{index + 1}/{len(actions_list)}]: '{name}' | Details: {action}")

        try:
            # ---------------- variables & data ----------------
            if name == "Comment_Note":
                log_verbose(pw, f"[VERBOSE] Comment: {action.get('note', '')}")

            elif name == "Set_Variable":
                param = action.get("assignment", "")
                if "=" not in param:
                    raise ValueError(f"Set Variable needs 'name = value', got '{param}'")
                vname, vexpr = [p.strip() for p in param.split("=", 1)]
                vname = vname.lstrip("@")
                runtime_vars[vname] = _detach(resolve_typed(vexpr, runtime_vars, pw))
                notify_vars(pw, runtime_vars)
                log_verbose(pw, f"[VERBOSE] @{vname} = {runtime_vars[vname]!r}")

            elif name == "Delete_Variable":
                base, keys = split_var_path(action.get("variable", ""))
                if not keys:
                    if base not in runtime_vars:
                        raise KeyError(f"Variable '@{base}' does not exist")
                    del runtime_vars[base]
                else:
                    del walk_path(runtime_vars[base], keys[:-1])[keys[-1]]
                notify_vars(pw, runtime_vars)
                log_verbose(pw, f"[VERBOSE] Deleted '@{base}{''.join(f'[{k!r}]' for k in keys)}'")

            elif name == "Math_Operation":
                target, result = run_math(action.get("assignment", ""), runtime_vars, pw)
                notify_vars(pw, runtime_vars)
                log_verbose(pw, f"[VERBOSE] Math result -> @{target} = {result}")

            elif name == "RegEx_Match_Extract":
                pattern = str(res(action.get("pattern", "")))
                text_input = str(res(action.get("text", "")))
                dest_var = _dest(action, "save_to", "regex_match")
                group_idx = _to_int(res(action.get("group") or "1"))
                match = re.search(pattern, text_input)
                if match and group_idx <= len(match.groups()):
                    out = match.group(group_idx) or ""
                else:
                    out = match.group(0) if match else ""
                runtime_vars[dest_var] = out
                notify_vars(pw, runtime_vars)
                log_verbose(pw, f"[VERBOSE] RegEx extracted -> @{dest_var} = {out!r}")

            elif name == "Get_List_Item_by_Index":
                lst = _get_container(action, "list", runtime_vars, pw, list, "list")
                idx = _to_int(res(action.get("index", "0")))
                if not -len(lst) <= idx < len(lst):
                    raise IndexError(f"Index {idx} out of range (list has {len(lst)} items)")
                dest_var = _dest(action, "save_to", "list_item")
                runtime_vars[dest_var] = _detach(lst[idx])
                notify_vars(pw, runtime_vars)

            elif name == "Update_List_Item_by_Index":
                lst = _get_container(action, "list", runtime_vars, pw, list, "list")
                idx = _to_int(res(action.get("index", "0")))
                if not -len(lst) <= idx < len(lst):
                    raise IndexError(f"Index {idx} out of range (list has {len(lst)} items)")
                lst[idx] = _detach(resolve_typed(action.get("value", ""), runtime_vars, pw))
                notify_vars(pw, runtime_vars)

            elif name == "Get_Dictionary_Item":
                dct = _get_container(action, "dictionary", runtime_vars, pw, dict, "dictionary")
                key = str(res(action.get("key", "")))
                if key not in dct:
                    raise KeyError(f"Key '{key}' not found in {action.get('dictionary')}")
                dest_var = _dest(action, "save_to", "dict_val")
                runtime_vars[dest_var] = _detach(dct[key])
                notify_vars(pw, runtime_vars)

            elif name == "Update_Dictionary_Item":
                dct = _get_container(action, "dictionary", runtime_vars, pw, dict, "dictionary")
                key = str(res(action.get("key", "")))
                dct[key] = _detach(resolve_typed(action.get("value", ""), runtime_vars, pw))
                notify_vars(pw, runtime_vars)

            elif name == "Save_Dictionary_as_JSON":
                obj = _get_container(action, "dictionary", runtime_vars, pw, (dict, list), "dictionary or list")
                file_path = os.path.expanduser(str(resolve_path(
                    action.get("path") or "data.json", runtime_vars, pw)))
                payload = json.dumps(obj, indent=4, ensure_ascii=False, default=str)
                atomic_write_text(file_path, payload)
                log_verbose(pw, f"[VERBOSE] Saved JSON to {file_path}")

            elif name == "Get_Folder_Item_by_Index":
                folder = resolve_path(action.get("folder", ""), runtime_vars, pw)
                if not isinstance(folder, str) or not os.path.isdir(folder):
                    raise NotADirectoryError(f"'{folder}' is not a valid directory")
                sort_by = action.get("sort_by", "Name")
                reverse = "Descending" in action.get("sort_order", "")
                paths = [os.path.join(folder, e) for e in os.listdir(folder)]
                if sort_by == "Size":
                    paths.sort(key=lambda p: os.path.getsize(p) if os.path.isfile(p) else 0, reverse=reverse)
                elif sort_by == "Modification Time":
                    paths.sort(key=os.path.getmtime, reverse=reverse)
                else:
                    paths.sort(key=lambda p: os.path.basename(p).lower(), reverse=reverse)
                idx = _to_int(res(action.get("index", "0")))
                if not -len(paths) <= idx < len(paths):
                    raise IndexError(f"Index {idx} out of range (folder has {len(paths)} items)")
                dest_var = _dest(action, "save_to", "folder_item")
                runtime_vars[dest_var] = paths[idx]
                notify_vars(pw, runtime_vars)

            # ---------------- scripting ----------------
            elif name == "Run_Python_Code":
                code_snippet = action.get("code", "")
                log_verbose(pw, f"[VERBOSE] Running Python Code Snippet:\n{code_snippet}")
                # One shared namespace so functions/imports defined in the snippet can see each other.
                scope = {
                    "__builtins__": __builtins__, "variables": runtime_vars, "driver": driver,
                    "os": os, "sys": sys, "re": re, "json": json, "time": time, "datetime": datetime,
                    "random": random, "hashlib": hashlib, "pathlib": pathlib, "glob": glob, "shutil": shutil,
                }
                exec(code_snippet, scope)
                notify_vars(pw, runtime_vars)

            elif name == "Run_Shell_Command_Script":
                cmd = str(res(action.get("command", "")))
                dest_var = _dest(action, "save_to", "shell_output")
                log_verbose(pw, f"[VERBOSE] Running shell command: {cmd}")
                proc = subprocess.run(cmd, shell=True, capture_output=True, text=True)
                runtime_vars[dest_var] = proc.stdout.strip()
                notify_vars(pw, runtime_vars)
                if proc.returncode != 0:
                    pw.log_message(f"WARNING: shell command exited with code {proc.returncode}: {proc.stderr.strip()}")

            elif name == "API_Call":
                dest_var = run_api_call(action, runtime_vars, pw)
                notify_vars(pw, runtime_vars)
                log_verbose(pw, f"[VERBOSE] API response saved to @{dest_var}")

            elif name == "Prompt_AI":
                dest_var = run_prompt_ai(action, runtime_vars, pw)
                notify_vars(pw, runtime_vars)
                log_verbose(pw, f"[VERBOSE] AI answer saved to @{dest_var}")

            elif name == "Extract_Fields_with_AI":
                dest_var = run_extract_fields(action, runtime_vars, pw, driver)
                notify_vars(pw, runtime_vars)

            elif name == "User_Prompt_Ask_for_User_Input":
                title = action.get("question", "Input Required")
                dest_var = _dest(action, "save_to", "user_input")
                prompt_q = queue.Queue()
                pw.ui_queue.put(("user_prompt", (title, title, prompt_q.put)))
                while True:
                    try:
                        user_val = prompt_q.get(timeout=0.25)
                        break
                    except queue.Empty:
                        if pw.check_pause_and_stop():
                            return driver, False
                runtime_vars[dest_var] = user_val
                notify_vars(pw, runtime_vars)

            # ---------------- control flow ----------------
            elif name == "Wait":
                dur = float(res(action.get("seconds", "1")))
                log_verbose(pw, f"[VERBOSE] Waiting for {dur} seconds...")
                interruptible_sleep(pw, dur)

            elif name == "If_Condition":
                prev_if = evaluate_condition(action.get("condition", ""), runtime_vars, pw)
                if prev_if and run_block(action):
                    return driver, True

            elif name == "Else_Block":
                if prev_if is None:
                    pw.log_message("WARNING: 'Else Block' has no preceding 'If Condition'; skipped.")
                elif prev_if is False and run_block(action):
                    return driver, True
                prev_if = None

            elif name == "Repeat_Loop":
                count = _to_int(res(action.get("count", "1")))
                for iteration in range(count):
                    log_verbose(pw, f"[VERBOSE] Repeat Loop iteration {iteration + 1}/{count}")
                    if pw.check_pause_and_stop():
                        return driver, True
                    if run_block(action):
                        break

            elif name == "While_Loop":
                while True:
                    if pw.check_pause_and_stop():
                        return driver, True
                    if not evaluate_condition(action.get("condition", ""), runtime_vars, pw):
                        break
                    if run_block(action):
                        break

            elif name == "Try_Catch":
                state = {"error": None}
                try:
                    if run_block(action):
                        return driver, True
                except Exception as ex:
                    driver = getattr(pw, "active_driver", None) or driver
                    state["error"] = ex
                    runtime_vars[_dest(action, "save_to", "error_message")] = str(ex)
                    notify_vars(pw, runtime_vars)
                    log_verbose(pw, f"[VERBOSE] Caught exception in Try/Catch: {ex}")
                prev_try = state

            elif name == "Catch_Block":
                if prev_try is None:
                    pw.log_message("WARNING: 'Catch Block' has no preceding 'Try / Catch'; skipped.")
                elif prev_try["error"] is not None and run_block(action):
                    return driver, True

            elif name == "Finally_Block":
                if prev_try is None:
                    pw.log_message("WARNING: 'Finally Block' has no preceding 'Try / Catch'; skipped.")
                elif run_block(action):
                    return driver, True

            elif name == "Break":
                log_verbose(pw, "[VERBOSE] Break executed.")
                return driver, True

            # ---------------- browser session ----------------
            elif name == "Open_URL":
                url = res(action.get("url", ""))
                driver = start_driver(pw, driver)
                driver.get(str(url))
                log_verbose(pw, f"[VERBOSE] Opened URL: {url}")

            elif name in ("Open_New_Tab", "Open_New_Window"):
                driver = start_driver(pw, driver)
                driver.switch_to.new_window("tab" if name == "Open_New_Tab" else "window")

            elif name == "Close_Tab":
                if driver:
                    driver.close()
                    handles = driver.window_handles
                    if handles:
                        driver.switch_to.window(handles[-1])

            elif name == "Close_Browser":
                if driver:
                    driver.quit()
                driver = None
                pw.active_driver = None

            # ---------------- everything else needs a browser ----------------
            elif not run_browser_action(pw, name, action, runtime_vars, driver):
                pw.log_message(f"WARNING: action '{name}' is not implemented and was skipped.")

        except Exception as e:
            log_verbose(pw, f"[VERBOSE ERROR] Error executing action '{name}': {e}")
            raise

    return driver, False
