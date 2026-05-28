# -*- coding: utf-8 -*-
"""WebDriver helpers shared by the browser action modules."""

import re
import time

from webstudio.browser.config import is_builtin_config
from webstudio.browser.external.driver import init_selenium_driver
from webstudio.actions.runtime.logging import log_verbose

try:
    from selenium.webdriver.common.by import By
    from selenium.webdriver.common.keys import Keys
    from selenium.webdriver.support.ui import WebDriverWait, Select
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.common.exceptions import TimeoutException, NoSuchElementException
    HAS_SELENIUM = True
except ImportError:
    from webstudio.browser.external.shims import (
        By, Keys, WebDriverWait, Select, EC, ActionChains,
        TimeoutException, NoSuchElementException,
    )
    HAS_SELENIUM = False

DEFAULT_TIMEOUT = 10
KEY_ALIASES = {"ESC": "ESCAPE", "RETURN": "ENTER", "DEL": "DELETE"}


def get_timeout(parent_window):
    """Seconds to wait for a browser condition, from the project config."""
    config = getattr(parent_window, "webdriver_config", None) or {}
    try:
        return float(config.get("wait_timeout", DEFAULT_TIMEOUT))
    except (AttributeError, TypeError, ValueError):
        return DEFAULT_TIMEOUT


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

def start_driver(parent_window, driver):
    """Return the running driver, starting the browser if needed."""
    if getattr(parent_window, "stop_requested", False):
        raise RuntimeError("Stopped by user.")
    if driver:
        return driver
    if is_builtin_config(getattr(parent_window, "webdriver_config", {})):
        log_verbose(parent_window, "[VERBOSE] Attaching to the built-in browser...")
        from webstudio.browser.builtin import create_builtin_driver
        driver = create_builtin_driver(parent_window)
    else:
        log_verbose(parent_window, "[VERBOSE] Initializing Selenium WebDriver...")
        driver = init_selenium_driver(parent_window.webdriver_config)
    if not driver:
        raise RuntimeError("Failed to initialize Selenium WebDriver. Check browser and driver installation.")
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

def require_driver(driver, action_name):
    if not driver:
        raise RuntimeError(f"'{action_name}' needs an open browser. Add an 'Open URL' action before it.")
    return driver

def wait_for_alert(d, timeout):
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

def element_target(ctx, name=None, strategy_key="locator_strategy",
                   value_key="locator_value"):
    """The driver, strategy, selector and Selenium locator for one element."""
    name = name or ctx.action.get("name", "action")
    driver = require_driver(ctx.driver, name)
    strategy = ctx.action.get(strategy_key, "XPath")
    selector = ctx.res(ctx.action.get(value_key, ""))
    return driver, strategy, selector, get_selenium_locator(strategy, selector)


def wait_for(ctx, condition, timeout=None):
    """Wait on a Selenium expected condition for an element target."""
    driver, _strategy, _selector, locator = element_target(ctx)
    return WebDriverWait(driver, timeout or ctx.timeout).until(condition(locator))
