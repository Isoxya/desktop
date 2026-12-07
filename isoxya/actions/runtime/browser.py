# -*- coding: utf-8 -*-
# ruff: noqa: F401
"""Browser helpers shared by the browser action modules."""

import math
import re
import time

from isoxya.browser.compat import (
    ActionChains, By, EC, Keys, NoSuchElementException, Select, TimeoutException,
    WebDriverWait,
)
from isoxya.browser.locators import locator_for

DEFAULT_TIMEOUT = 10
DEFAULT_HARD_ACTION_DELAY = 2.0
KEY_ALIASES = {"ESC": "ESCAPE", "RETURN": "ENTER", "DEL": "DELETE"}

# Pointer event sequences for actions that address a viewport point directly.
CLICK_SEQUENCE = (
    "pointerover", "mouseover", "pointermove", "mousemove",
    "pointerdown", "mousedown", "pointerup", "mouseup", "click",
)
HOVER_SEQUENCE = ("pointerover", "mouseover", "pointermove", "mousemove")
CONTEXT_SEQUENCE = (
    "pointerover", "mouseover", "pointermove", "mousemove",
    "pointerdown", "mousedown", "pointerup", "mouseup", "contextmenu",
)


def get_timeout(parent_window):
    """Seconds to wait for a browser condition, from the project config."""
    config = getattr(parent_window, "webdriver_config", None) or {}
    try:
        return float(config.get("wait_timeout", DEFAULT_TIMEOUT))
    except (AttributeError, TypeError, ValueError):
        return DEFAULT_TIMEOUT


def get_locator(by_str, value):
    return locator_for(by_str, value)

def _configure_downloads(parent_window, driver):
    """Point a built-in driver at the active run's staging directory."""
    setter = getattr(driver, "set_download_directory", None)
    if not callable(setter):
        return
    try:
        from isoxya.actions.runtime.vfs import for_run
        run_id = getattr(parent_window, "run_id", "") or ""
        setter(for_run(run_id).local("__downloads__"))
    except Exception:
        # A download can still use the driver's private temporary directory;
        # the action that saves it will report an error if the run path is
        # unavailable.
        pass


def start_driver(parent_window, driver):
    """Return the running driver, starting the browser if needed."""
    if getattr(parent_window, "stop_requested", False):
        raise RuntimeError("Stopped by user.")
    if driver:
        _configure_downloads(parent_window, driver)
        return driver
    from isoxya.browser.backends import (
        CEF2GTK, WEBKIT, select_backend, unavailable_message,
    )
    backend = select_backend()
    if not backend.available:
        raise RuntimeError(unavailable_message(backend))
    if backend.name == WEBKIT:
        from isoxya.browser.builtin import create_builtin_driver
        driver = create_builtin_driver(parent_window)
    elif backend.name == CEF2GTK:
        from isoxya.browser.cef2gtk.driver import create_cef2gtk_driver
        driver = create_cef2gtk_driver(parent_window)
    else:
        raise RuntimeError(
            f"The {backend.label} browser backend is not supported by the "
            "action driver.")
    if not driver:
        raise RuntimeError(
            f"Failed to initialize the {backend.label} browser.")
    _configure_downloads(parent_window, driver)
    parent_window.active_driver = driver
    if getattr(parent_window, "stop_requested", False):
        quit_driver = getattr(parent_window, "_quit_driver_once", None)
        if quit_driver is not None:
            quit_driver(driver)
        else:
            try:
                driver.quit()
            except Exception:
                pass
        parent_window.active_driver = None
        raise RuntimeError("Stopped by user.")
    return driver


def upload_file(driver, element, path):
    """Attach a local file to a file input.

    The built-in driver uses WebKit's file-chooser request, so no picker
    dialog opens.
    """
    api = getattr(driver, "upload_file", None)
    if callable(api):
        return api(element, path)
    return element.send_keys(path)

def require_driver(driver, action_name):
    if not driver:
        raise RuntimeError(f"'{action_name}' needs an open browser. Add an 'Open URL' action before it.")
    return driver

def wait_for_alert(d, timeout):
    """Poll until a JavaScript dialog is open."""
    waiter = getattr(d, "wait_for_alert", None)
    if callable(waiter):
        return waiter(timeout)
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

def resolve_key(name):
    if not isinstance(name, str):
        name = str(name)
    key = KEY_ALIASES.get(name.strip().upper(), name.strip().upper())
    value = getattr(Keys, key, None)
    if value is None:
        raise ValueError(f"Unknown key '{name}'. Try ENTER, TAB, ESCAPE, BACKSPACE, SPACE, DELETE, ARROW_DOWN, ...")
    return value

def parse_pair(value):
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return float(value[0]), float(value[1])
    parts = [p for p in re.split(r"[,xX\s]+", str(value).strip()) if p]
    if len(parts) != 2:
        raise ValueError(f"Expected two numbers like '800, 600', got '{value}'")
    return float(parts[0]), float(parts[1])


def parse_point(value):
    """A non-negative viewport point from an x, y pair."""
    x, y = parse_pair(value)
    if x < 0 or y < 0:
        raise ValueError(
            f"Viewport coordinates cannot be negative, got '{value}'")
    return x, y


def parse_coordinate(value, label="Coordinate", allow_negative=False):
    """A numeric coordinate field, optionally rejecting negative values."""
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"{label} must be a number, got '{value}'") from exc
    if not math.isfinite(number):
        raise ValueError(
            f"{label} must be a finite number, got '{value}'")
    if not allow_negative and number < 0:
        raise ValueError(
            f"{label} cannot be negative, got '{value}'")
    return number


def parse_point_xy(ctx, x_key="x", y_key="y"):
    """Resolve separate x and y settings into a non-negative viewport point."""
    x = parse_coordinate(
        ctx.res(ctx.action.get(x_key, 0)), "X Coordinate")
    y = parse_coordinate(
        ctx.res(ctx.action.get(y_key, 0)), "Y Coordinate")
    return x, y


def hard_action_delay(ctx):
    """Seconds to wait before running a browser hard action."""
    raw = ctx.res(ctx.action.get("delay", DEFAULT_HARD_ACTION_DELAY))
    if raw is None or str(raw).strip() == "":
        raw = DEFAULT_HARD_ACTION_DELAY
    delay = parse_coordinate(raw, "Delay", allow_negative=True)
    if delay < 0:
        raise ValueError(
            f"Delay must be zero or more seconds, got '{raw}'")
    return delay


def wait_for_hard_action(ctx, driver):
    """Wait for a hard action's delay without freezing the app or ignoring Stop."""
    seconds = hard_action_delay(ctx)
    if seconds <= 0:
        return
    end = time.monotonic() + seconds
    check_stop = getattr(ctx, "check_stop", None)
    while True:
        if callable(check_stop) and check_stop():
            raise RuntimeError("Stopped by user.")
        remaining = end - time.monotonic()
        if remaining <= 0:
            return
        _pause_driver(driver, min(0.1, remaining))

def element_target(ctx, name=None, strategy_key="locator_strategy",
                   value_key="locator_value"):
    """The driver, strategy, selector and backend-neutral locator."""
    name = name or ctx.action.get("name", "action")
    driver = require_driver(ctx.driver, name)
    strategy = ctx.action.get(strategy_key, "XPath")
    selector = ctx.res(ctx.action.get(value_key, ""))
    return driver, strategy, selector, get_locator(strategy, selector)


def wait_for(ctx, condition, timeout=None):
    """Wait on an expected condition for an element target."""
    driver, _strategy, _selector, locator = element_target(ctx)
    return WebDriverWait(driver, timeout or ctx.timeout).until(condition(locator))


def wait_for_all(ctx, timeout=None):
    """Return every match, polling until one exists or ``timeout`` expires.

    The caller decides whether an empty result is acceptable.  Stop is honored
    between polls so a long extraction can still be cancelled.
    """
    driver, _strategy, _selector, locator = element_target(ctx)
    seconds = ctx.timeout if timeout is None else max(0.0, float(timeout))
    end = time.monotonic() + seconds
    while True:
        if ctx.check_stop():
            raise TimeoutException("Stopped by user while waiting for elements.")
        matches = driver.find_elements(*locator)
        if matches:
            return matches
        if ctx.check_stop():
            raise TimeoutException("Stopped by user while waiting for elements.")
        remaining = end - time.monotonic()
        if remaining <= 0:
            return []
        _pause_driver(driver, min(0.2, remaining))


def _stop_requested(driver):
    owner = getattr(driver, "window", None)
    return bool(getattr(owner, "stop_requested", False))


def _pause_driver(driver, seconds):
    pump = getattr(driver, "pump_main", None)
    if callable(pump):
        pump(seconds)
    else:
        time.sleep(seconds)


def execute_async_script(driver, code, timeout):
    """Run an async script with a timeout on both browser backends.

    The built-in driver accepts the timeout directly.  External drivers use
    their WebDriver script-timeout setting, which is part of the same public
    contract.
    """
    setter = getattr(driver, "set_script_timeout", None)
    if callable(setter):
        try:
            setter(max(0.1, float(timeout)))
        except Exception:
            pass
    method = driver.execute_async_script
    try:
        return method(code, timeout=timeout)
    except TypeError:
        return method(code)


def wait_for_condition(driver, code, timeout, interval=0.25):
    """Poll a JavaScript predicate until it returns a truthy value."""
    code = str(code or "").strip()
    if not code:
        raise ValueError("Wait_for_Condition needs JavaScript code.")
    timeout = max(0.0, float(timeout))
    interval = max(0.01, float(interval))
    end = time.monotonic() + timeout
    while True:
        if _stop_requested(driver):
            raise TimeoutException("Stopped by user while waiting for a condition.")
        result = driver.execute_script(code)
        if result:
            return result
        if time.monotonic() >= end:
            raise TimeoutException(
                "JavaScript condition did not become true within %.1fs" % timeout)
        _pause_driver(driver, interval)


def wait_for_network_idle(driver, timeout, idle_time=0.5):
    """Wait for tracked fetch/XHR work and the page load to settle."""
    waiter = getattr(driver, "wait_for_network_idle", None)
    if callable(waiter):
        return waiter(timeout, idle_time)
    timeout = max(0.0, float(timeout))
    idle_time = max(0.0, float(idle_time))
    end = time.monotonic() + timeout
    idle_since = None
    while True:
        if _stop_requested(driver):
            raise TimeoutException("Stopped by user while waiting for network idle.")
        ready = driver.execute_script("return document.readyState") == "complete"
        now = time.monotonic()
        if ready:
            if idle_since is None:
                idle_since = now
            elif now - idle_since >= idle_time:
                return True
        else:
            idle_since = None
        if now >= end:
            raise TimeoutException(
                "Network did not become idle within %.1fs" % timeout)
        _pause_driver(driver, 0.05)
