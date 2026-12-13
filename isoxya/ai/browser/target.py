# -*- coding: utf-8 -*-
"""The visible tab, its state and tab switching."""

from isoxya.ai.browser.bridge import evaluate, pump
from isoxya.ai.browser.common import (
    BrowserToolError, _TAB_SEQ, _assert_prepared_target,
)
from isoxya.ai.browser.panel import panel_visible
from isoxya.ai.browser.urls import _clean_url


class Target(object):
    """The page, view and profile of the tab the user is looking at."""

    __slots__ = ("page", "view", "profile", "tab_id", "window")

    def __init__(self, page, view, profile, tab_id, window=None):
        self.page = page
        self.view = view
        self.profile = profile
        self.tab_id = tab_id
        self.window = window


def _active_driver(target):
    """The attached browser driver, when one is already running.

    Reads and saved runs share one frame path.  The driver owns it; the view
    attribute is a fallback for headless tests and legacy callers.
    """
    window = getattr(target, "window", None)
    if window is None:
        view = getattr(target, "view", None)
        get_root = getattr(view, "get_root", None)
        if callable(get_root):
            try:
                window = get_root()
            except Exception:
                window = None
    return getattr(window, "active_driver", None) if window is not None else None


def frame_path(target):
    """The AI's current frame path inside ``target``; [] means the top page."""
    driver = _active_driver(target)
    path = getattr(driver, "_frame_path", None) if driver is not None else None
    if not isinstance(path, list):
        try:
            path = getattr(target.view, "_ws_ai_frame_path", None)
        except Exception:
            path = None
    if not isinstance(path, list):
        return []
    return [step for step in path if isinstance(step, (int, str))]


def set_frame_path(target, path):
    """Remember the AI's frame path per tab so tab switches keep their place."""
    clean = [step for step in (path or []) if isinstance(step, (int, str))]
    try:
        target.view._ws_ai_frame_path = clean
    except Exception:
        pass
    driver = _active_driver(target)
    if driver is not None:
        try:
            driver._frame_path = list(clean)
        except Exception:
            pass
    return list(clean)


def reset_frame_path(target):
    return set_frame_path(target, [])


def _tab_id(view):
    tab_id = getattr(view, "_ws_ai_tab_id", None)
    if not tab_id:
        tab_id = "tab-%d" % next(_TAB_SEQ)
        try:
            view._ws_ai_tab_id = tab_id
        except Exception:
            pass
    return tab_id

def _page_title(page, view):
    try:
        title = page.get_title() if page is not None else None
    except Exception:
        title = None
    if not title and view is not None:
        try:
            title = view.get_title()
        except Exception:
            title = None
    return str(title or "New Tab")

def _page_url(view):
    try:
        return str(view.get_uri() or "")
    except Exception:
        return ""

def _page_loading(view):
    try:
        return bool(view.is_loading())
    except Exception:
        return False

def _is_web_view(view):
    return view is not None and hasattr(view, "evaluate_javascript")

def _refuse_running(window):
    """The AI must not touch the browser while an automation owns it."""
    if getattr(window, "is_running", False):
        raise BrowserToolError(
            "The built-in browser is busy running an automation. Stop the "
            "automation before using the browser tools.")

def _tab_view(window):
    tab_view = getattr(window, "browser_tab_view", None)
    if tab_view is None:
        raise BrowserToolError(
            "The built-in browser panel is not available.")
    return tab_view

def _tab_entry(page, index, selected_page):
    view = page.get_child() if page is not None else None
    entry = {
        "id": None,
        "index": index,
        "title": _page_title(page, view),
        "url": "",
        "profile": None,
        "selected": page is selected_page,
        "webview": _is_web_view(view),
        "loading": False,
    }
    if _is_web_view(view):
        entry.update({
            "id": _tab_id(view),
            "url": _page_url(view),
            "profile": getattr(view, "_ws_profile_name", None),
            "loading": _page_loading(view),
        })
    return entry

def list_tabs(window):
    _refuse_running(window)
    tab_view = _tab_view(window)
    try:
        count = tab_view.get_n_pages()
    except Exception:
        count = 0
    try:
        selected_page = tab_view.get_selected_page()
    except Exception:
        selected_page = None
    tabs = []
    for index in range(count):
        try:
            page = tab_view.get_nth_page(index)
        except Exception:
            page = None
        if page is not None:
            tabs.append(_tab_entry(page, index, selected_page))
    selected = None
    for entry in tabs:
        if entry["selected"]:
            selected = entry["id"]
            break
    return {
        "tabs": tabs,
        "selected": selected,
        "tab_count": len(tabs),
        "panel_visible": panel_visible(window),
    }

def selected_target(window):
    """Resolve the selected tab right now.  Never returns a stale handle."""
    _refuse_running(window)
    tab_view = _tab_view(window)
    try:
        page = tab_view.get_selected_page()
    except Exception:
        page = None
    if page is None:
        raise BrowserToolError(
            "The built-in browser has no selected tab. Open a tab and try "
            "again.")
    view = page.get_child()
    if not _is_web_view(view):
        raise BrowserToolError(
            "The selected tab is not a usable web page. Open a web page in "
            "the built-in browser and try again.")
    profile = getattr(view, "_ws_profile_name", None)
    if not profile:
        raise BrowserToolError(
            "The selected tab has no browser profile attached, so it cannot "
            "be used safely.")
    return Target(page, view, profile, _tab_id(view), window)

def target_state(target):
    return {
        "id": target.tab_id,
        "title": _page_title(target.page, target.view),
        "url": _page_url(target.view),
        "profile": target.profile,
        "loading": _page_loading(target.view),
        "frame_path": frame_path(target),
    }

def page_state(target):
    path = frame_path(target)
    state = {
        "url": _page_url(target.view),
        "title": _page_title(target.page, target.view),
        "loading": _page_loading(target.view),
        "can_go_back": _history_flag(target.view, "can_go_back"),
        "can_go_forward": _history_flag(target.view, "can_go_forward"),
        "frame_path": path,
    }
    state.update(_page_metrics(target.view, path))
    return state

def _history_flag(view, name):
    getter = getattr(view, name, None)
    if not callable(getter):
        return False
    try:
        return bool(getter())
    except Exception:
        return False

_EMPTY_PAGE_METRICS = {
    "ready_state": "", "scroll_x": 0, "scroll_y": 0,
    "viewport_width": 0, "viewport_height": 0,
}


def _page_metrics(view, path=None):
    """Ready state, viewport and scroll position in one round trip."""
    body = (
        "var __w = document.defaultView || window;\n"
        "return {ok: {ready_state: String(document.readyState || ''),\n"
        "             scroll_x: Math.round(__w.scrollX || 0),\n"
        "             scroll_y: Math.round(__w.scrollY || 0),\n"
        "             viewport_width: Math.round(__w.innerWidth || 0),\n"
        "             viewport_height: Math.round(__w.innerHeight || 0)}};"
    )
    try:
        state = evaluate(
            view, body, timeout=3.0, label="the page state",
            frame_path=path)
    except Exception:
        return dict(_EMPTY_PAGE_METRICS)
    if not isinstance(state, dict):
        return dict(_EMPTY_PAGE_METRICS)
    result = {}
    for key in ("ready_state", "scroll_x", "scroll_y",
                "viewport_width", "viewport_height"):
        value = state.get(key)
        if key == "ready_state":
            result[key] = str(value or "")
            continue
        try:
            result[key] = int(value or 0)
        except (TypeError, ValueError):
            result[key] = 0
    return result

def _find_page(window, tab_id):
    tab_view = _tab_view(window)
    try:
        count = tab_view.get_n_pages()
    except Exception:
        count = 0
    for index in range(count):
        page = tab_view.get_nth_page(index)
        view = page.get_child() if page is not None else None
        if _is_web_view(view) and _tab_id(view) == tab_id:
            return page, view
    return None, None

def _tab_label(entry):
    if not isinstance(entry, dict):
        return "an unknown tab"
    return "#%s %s" % (entry.get("index", "?"),
                       entry.get("title") or entry.get("url") or "New Tab")

def _entry_for(window, page, selected_page):
    """Describe one page with its real index in the tab strip."""
    index = 0
    try:
        tab_view = _tab_view(window)
        for position in range(tab_view.get_n_pages()):
            if tab_view.get_nth_page(position) is page:
                index = position
                break
    except Exception:
        pass
    return _tab_entry(page, index, selected_page)

def switch_to(window, tab_id):
    """Select one open tab.  This is how the AI changes its working tab."""
    _refuse_running(window)
    tab_view = _tab_view(window)
    page, view = _find_page(window, tab_id)
    if page is None:
        current = list_tabs(window)
        names = ", ".join(
            "%s (%s)" % (entry.get("id"), _tab_label(entry))
            for entry in current["tabs"] if entry.get("id"))
        raise BrowserToolError(
            "There is no open tab with the id \"%s\". Open tabs: %s."
            % (tab_id, names or "none"))
    mark = getattr(window, "_mark_tab_event_from_code", None)
    if callable(mark):
        mark()
    tab_view.set_selected_page(page)
    sync = getattr(window, "sync_browser_active_view", None)
    if callable(sync):
        sync()
    if tab_view.get_selected_page() is not page:
        raise BrowserToolError(
            "The built-in browser did not select that tab. Try again.")
    target = selected_target(window)
    if target.tab_id != tab_id:
        raise BrowserToolError(
            "The built-in browser selected a different tab. Try again.")
    return target

def open_tab(window, url=None):
    """Open a new tab in the visible tab's profile and select it."""
    current = selected_target(window)
    profile = current.profile
    clean = _clean_url(url, allow_blank=True) if url else "about:blank"
    creator = getattr(window, "create_browser_tab", None)
    if not callable(creator):
        raise BrowserToolError(
            "The built-in browser cannot create a tab right now.")
    page = creator(clean, select=True, profile_name=profile)
    if page is None:
        raise BrowserToolError(
            "The new tab could not be created with the profile \"%s\"."
            % profile)
    view = page.get_child()
    if not _is_web_view(view) or getattr(view, "_ws_profile_name", None) != profile:
        _close_page_quietly(window, page)
        raise BrowserToolError(
            "The new tab did not use the visible tab's profile \"%s\", so it "
            "was closed." % profile)
    tab_view = _tab_view(window)
    if tab_view.get_selected_page() is not page:
        mark = getattr(window, "_mark_tab_event_from_code", None)
        if callable(mark):
            mark()
        tab_view.set_selected_page(page)
        sync = getattr(window, "sync_browser_active_view", None)
        if callable(sync):
            sync()
    if tab_view.get_selected_page() is not page:
        raise BrowserToolError(
            "The new tab was created but could not be selected.")
    pump(0.05)
    return selected_target(window)

def _close_page_quietly(window, page):
    tab_view = getattr(window, "browser_tab_view", None)
    if tab_view is None or page is None:
        return
    previous = getattr(window, "_ws_ai_tab_action", False)
    window._ws_ai_tab_action = True
    try:
        tab_view.close_page(page)
    except Exception:
        pass
    finally:
        window._ws_ai_tab_action = previous

def close_visible(window, prepared=None):
    """Close the visible tab.  The last remaining tab is never closed."""
    target = selected_target(window)
    if prepared is not None:
        _assert_prepared_target(target, prepared)
    tab_view = _tab_view(window)
    try:
        count = tab_view.get_n_pages()
    except Exception:
        count = 0
    if count <= 1:
        raise BrowserToolError(
            "The visible tab is the only open tab, so it was not closed.")
    previous = getattr(window, "_ws_ai_tab_action", False)
    window._ws_ai_tab_action = True
    mark = getattr(window, "_mark_tab_event_from_code", None)
    if callable(mark):
        mark()
    try:
        tab_view.close_page(target.page)
        # Let any queued selection signal arrive while the code-driven flag
        # is still set, so closing a tab never becomes a recorded switch.
        pump(0.1)
    finally:
        window._ws_ai_tab_action = previous
    if _find_page(window, target.tab_id)[0] is not None:
        raise BrowserToolError(
            "The browser did not close that tab. Close it yourself and try "
            "again.")
    return selected_target(window)
