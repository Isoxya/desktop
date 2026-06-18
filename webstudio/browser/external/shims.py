# -*- coding: utf-8 -*-
"""Minimal stand-ins for the pieces of Selenium that WebStudio uses.

These are imported only when the ``selenium`` package is not installed, so
automations keep working on the built-in browser without any external
dependency. They implement just enough of the WebDriver surface for element
waits, key codes and locators; anything that truly requires an external
browser raises a clear error instead of a ``NameError``.
"""
import time


class By:
    """Locator strategies (the values are the W3C wire-protocol strings)."""
    ID = "id"
    XPATH = "xpath"
    CSS_SELECTOR = "css selector"
    NAME = "name"
    TAG_NAME = "tag name"
    CLASS_NAME = "class name"
    LINK_TEXT = "link text"
    PARTIAL_LINK_TEXT = "partial link text"


class Keys:
    """WebDriver key codes (Unicode private use area, U+E000..U+E040)."""
    NULL = "\ue000"
    CANCEL = "\ue001"
    HELP = "\ue001"
    BACK_SPACE = "\ue002"
    BACKSPACE = "\ue002"
    TAB = "\ue003"
    CLEAR = "\ue004"
    RETURN = "\ue005"
    ENTER = "\ue006"
    SHIFT = "\ue007"
    CONTROL = "\ue008"
    ALT = "\ue009"
    PAUSE = "\ue00a"
    ESCAPE = "\ue00b"
    ESC = "\ue00b"
    SPACE = "\ue00c"
    PAGE_UP = "\ue00d"
    PAGE_DOWN = "\ue00e"
    END = "\ue00f"
    HOME = "\ue010"
    LEFT = "\ue011"
    ARROW_LEFT = "\ue011"
    UP = "\ue012"
    ARROW_UP = "\ue012"
    RIGHT = "\ue013"
    ARROW_RIGHT = "\ue013"
    DOWN = "\ue014"
    ARROW_DOWN = "\ue014"
    INSERT = "\ue015"
    DELETE = "\ue016"
    DEL = "\ue016"
    SEMICOLON = "\ue017"
    EQUALS = "\ue018"
    NUMPAD0 = "\ue019"
    NUMPAD1 = "\ue01a"
    NUMPAD2 = "\ue01b"
    NUMPAD3 = "\ue01c"
    NUMPAD4 = "\ue01d"
    NUMPAD5 = "\ue01e"
    NUMPAD6 = "\ue01f"
    NUMPAD7 = "\ue020"
    NUMPAD8 = "\ue021"
    NUMPAD9 = "\ue022"
    MULTIPLY = "\ue02a"
    ADD = "\ue02b"
    SEPARATOR = "\ue02c"
    SUBTRACT = "\ue02d"
    DECIMAL = "\ue02e"
    DIVIDE = "\ue02f"
    F1 = "\ue031"
    F2 = "\ue032"
    F3 = "\ue033"
    F4 = "\ue034"
    F5 = "\ue035"
    F6 = "\ue036"
    F7 = "\ue037"
    F8 = "\ue038"
    F9 = "\ue039"
    F10 = "\ue03a"
    F11 = "\ue03b"
    F12 = "\ue03c"
    META = "\ue03d"
    ZENKAKU_HANKAKU = "\ue040"


class WebDriverException(Exception):
    """Base class for all WebDriver errors."""


class TimeoutException(WebDriverException):
    pass


class NoSuchElementException(WebDriverException):
    pass


class StaleElementReferenceException(WebDriverException):
    pass


class NoAlertPresentException(WebDriverException):
    pass


class NoSuchFrameException(WebDriverException):
    pass


class NoSuchWindowException(WebDriverException):
    pass


class ElementNotInteractableException(WebDriverException):
    pass


class UnexpectedTagNameException(WebDriverException):
    pass


class InvalidSelectorException(WebDriverException):
    pass


class WebDriverWait:
    """Polls ``method(driver)`` until it returns a truthy value.

    Mirrors selenium's behaviour: non-ignored exceptions propagate, the wait
    ends with :class:`TimeoutException`.
    """

    def __init__(self, driver, timeout, poll_frequency=0.5, ignored_exceptions=None):
        self._driver = driver
        self._timeout = float(timeout)
        self._poll = float(poll_frequency)
        if ignored_exceptions is None:
            ignored_exceptions = (NoSuchElementException,)
        self._ignored = tuple(ignored_exceptions)

    def until(self, method):
        end = time.monotonic() + self._timeout
        last_exc = None
        while True:
            try:
                value = method(self._driver)
                if value:
                    return value
                last_exc = None
            except self._ignored as exc:
                last_exc = exc
            if time.monotonic() >= end:
                raise TimeoutException(
                    f"Message: \nStacktrace:\n{last_exc}" if last_exc else "Message: "
                )
            time.sleep(self._poll)

    def __call__(self, driver=None):
        return self


def presence_of_element_located(locator):
    def predicate(driver):
        return driver.find_element(*locator)
    return predicate


def visibility_of_element_located(locator):
    def predicate(driver):
        element = driver.find_element(*locator)
        return element if element.is_displayed() else False
    return predicate


def invisibility_of_element_located(locator):
    def predicate(driver):
        try:
            element = driver.find_element(*locator)
        except NoSuchElementException:
            return True
        return not element.is_displayed()
    return predicate


def element_to_be_clickable(locator):
    def predicate(driver):
        element = driver.find_element(*locator)
        if element.is_displayed() and element.is_enabled():
            return element
        return False
    return predicate


def staleness_of(element):
    def predicate(driver):
        try:
            return not element.is_connected()
        except WebDriverException:
            return True
    return predicate


def url_contains(url):
    def predicate(driver):
        return url in (driver.current_url or "")
    return predicate


def title_contains(title):
    def predicate(driver):
        return title in (driver.title or "")
    return predicate


def alert_is_present(driver=None):
    """Accepts both call shapes: ``EC.alert_is_present`` and ``EC.alert_is_present()``."""
    def predicate(d):
        try:
            alert = d.switch_to.alert
            _ = alert.text
            return alert
        except (NoAlertPresentException, WebDriverException):
            return False
    if driver is None:
        return predicate
    return predicate(driver)


class EC:
    """Namespace mirroring ``selenium.webdriver.support.expected_conditions``."""
    presence_of_element_located = staticmethod(presence_of_element_located)
    visibility_of_element_located = staticmethod(visibility_of_element_located)
    invisibility_of_element_located = staticmethod(invisibility_of_element_located)
    element_to_be_clickable = staticmethod(element_to_be_clickable)
    staleness_of = staticmethod(staleness_of)
    url_contains = staticmethod(url_contains)
    title_contains = staticmethod(title_contains)
    alert_is_present = staticmethod(alert_is_present)


class Select:
    """Small ``selenium.webdriver.support.ui.Select`` equivalent."""

    def __init__(self, element):
        if element.tag_name.lower() != "select":
            raise UnexpectedTagNameException(
                f"Select only works on <select> tags, not '{element.tag_name}'"
            )
        self._element = element

    @property
    def options(self):
        return self._element.find_elements(By.TAG_NAME, "option")

    @property
    def first_selected_option(self):
        for opt in self.options:
            if opt.is_selected():
                return opt
        raise NoSuchElementException("No option is selected")

    def select_by_visible_text(self, text):
        want = " ".join(str(text).split())
        for opt in self.options:
            if " ".join((opt.text or "").split()) == want:
                opt.click()
                return
        raise NoSuchElementException(f"Cannot locate option with text: {text}")

    def select_by_value(self, value):
        for opt in self.options:
            if opt.get_attribute("value") == str(value):
                opt.click()
                return
        raise NoSuchElementException(f"Cannot locate option with value: {value}")

    def deselect_all(self):
        raise WebDriverException("deselect_all requires the selenium package.")


class ActionChains:
    """Only used for external browsers, which require selenium itself."""

    def __init__(self, driver, *args, **kwargs):
        raise RuntimeError(
            "Mouse action chains require the selenium package. "
            "Choose 'Built-in Browser' in settings, or install selenium for external browsers."
        )
