# -*- coding: utf-8 -*-
import json

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

try:
    gi.require_version("WebKit", "6.0")
    HAS_WEBKIT = True
except (ValueError, ImportError):
    HAS_WEBKIT = False

from gi.repository import Gtk, Adw

from webstudio.browser.builtin import javascript_to_python


def current_web_view(parent_window):
    """The WebKit view of the page that is on screen, if there is one."""
    tab_view = getattr(parent_window, "browser_tab_view", None)
    if tab_view is None:
        return None
    try:
        page = tab_view.get_selected_page()
    except Exception:
        return None
    if page is None:
        return None
    child = page.get_child()
    if child is None or not hasattr(child, "evaluate_javascript"):
        return None
    return child


def read_current_page(parent_window, limit=60000, on_result=None):
    """Read the title, the address and the visible text of the current page.

    WebKit answers asynchronously, so the result is handed to ``on_result``
    on the main loop.  It is called with a ``(title, url, text)`` tuple; the
    strings are empty when there is no page to read.
    """
    view = current_web_view(parent_window)
    if view is None:
        if on_result is not None:
            on_result(("", "", ""))
        return False

    script = (
        "JSON.stringify({title: document.title || '', url: location.href || '',"
        " text: (document.body ? document.body.innerText : '').slice(0, %d)})"
        % int(limit)
    )

    def finished(source, result, data=None):
        title = url = text = ""
        try:
            payload = javascript_to_python(view.evaluate_javascript_finish(result))
            if isinstance(payload, dict):
                title = str(payload.get("title") or "")
                url = str(payload.get("url") or "")
                text = str(payload.get("text") or "")
        except Exception:
            pass
        if on_result is not None:
            on_result((title, url, text))
        return False

    view.evaluate_javascript(script, -1, None, None, None, finished, None)
    return True


def create_browser_sidebar_widget(parent_window):
    """Build the embedded browser panel.

    Layout (top to bottom)::

        Adw.TabOverview                 -> the "Overview" grid of open tabs
        └── Gtk.Box (vertical)
            ├── Adw.TabView             -> the web pages themselves
            ├── log console             -> hidden until expanded
            └── status bar              -> Record + Eyedropper + status

    There is deliberately no tab strip: the Adw.TabOverview grid is the only
    place to add, switch between, or close tabs.

    Navigation (back / forward / address bar) and the browser actions live in
    the header bar supplied by the caller (see ``setup_browser_sidebar``), so
    this widget only builds the tabbed content below that header.
    """
    tab_view = Adw.TabView()
    tab_view.set_vexpand(True)
    tab_view.connect("close-page", parent_window.on_browser_tab_close_page)
    tab_view.connect("notify::selected-page", parent_window.on_browser_tab_selected)
    parent_window.browser_tab_view = tab_view

    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    body.add_css_class("browser-sidebar")
    body.append(tab_view)

    if not HAS_WEBKIT:
        fallback_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        fallback_box.set_valign(Gtk.Align.CENTER)
        fallback_box.set_halign(Gtk.Align.CENTER)
        fallback_box.set_vexpand(True)

        lbl = Gtk.Label(label="WebKitGTK (WebKit 6.0) is not available.\nEmbedded browser preview requires python3-webkit6.")
        lbl.set_justify(Gtk.Justification.CENTER)
        fallback_box.append(lbl)
        body.append(fallback_box)

    parent_window.browser_log_buffer = Gtk.TextBuffer()
    parent_window.browser_log_text_view = Gtk.TextView(buffer=parent_window.browser_log_buffer)
    parent_window.browser_log_text_view.set_editable(False)
    parent_window.browser_log_text_view.set_monospace(True)
    parent_window.browser_log_text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)

    parent_window.browser_log_scrolled = Gtk.ScrolledWindow()
    parent_window.browser_log_scrolled.set_child(parent_window.browser_log_text_view)
    parent_window.browser_log_scrolled.set_size_request(-1, 140)
    parent_window.browser_log_scrolled.add_css_class("log-console")

    # Revealer so expanding/collapsing the console slides instead of snapping.
    parent_window.browser_log_revealer = Gtk.Revealer()
    parent_window.browser_log_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
    parent_window.browser_log_revealer.set_transition_duration(250)
    parent_window.browser_log_revealer.set_reveal_child(False)
    parent_window.browser_log_revealer.set_child(parent_window.browser_log_scrolled)
    body.append(parent_window.browser_log_revealer)

    browser_status_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    browser_status_bar.add_css_class("status-bar")

    parent_window.record_btn = Gtk.Button(label="Record Actions")
    parent_window.record_btn.set_icon_name("media-record-symbolic")
    parent_window.record_btn.add_css_class("pill")
    parent_window.record_btn.connect("clicked", parent_window.on_record_clicked)
    browser_status_bar.append(parent_window.record_btn)

    # The eyedropper sits in the status bar, next to the record button.
    parent_window.eyedropper_btn = Gtk.Button(icon_name="color-select-symbolic")
    parent_window.eyedropper_btn.set_tooltip_text("Eyedropper: Click an element to copy its locator")
    parent_window.eyedropper_btn.connect("clicked", parent_window.on_eyedropper_clicked)
    browser_status_bar.append(parent_window.eyedropper_btn)

    parent_window.browser_status_lbl = Gtk.Label(label="Recorder idle")
    parent_window.browser_status_lbl.set_halign(Gtk.Align.START)
    parent_window.browser_status_lbl.set_hexpand(True)
    parent_window.browser_status_lbl.set_ellipsize(3)
    browser_status_bar.append(parent_window.browser_status_lbl)

    parent_window.browser_expand_log_btn = Gtk.Button(label="Expand Log")
    parent_window.browser_expand_log_btn.add_css_class("flat")
    parent_window.browser_expand_log_btn.connect("clicked", parent_window.on_browser_expand_log_clicked)
    browser_status_bar.append(parent_window.browser_expand_log_btn)

    body.append(browser_status_bar)

    # Native tab overview: the "Overview" grid of every open tab.
    overview = Adw.TabOverview()
    overview.set_view(tab_view)
    overview.set_child(body)
    overview.set_show_start_title_buttons(False)
    overview.set_show_end_title_buttons(False)
    overview.set_enable_new_tab(True)
    overview.set_enable_search(True)
    overview.connect("create-tab", parent_window.on_browser_overview_create_tab)
    parent_window.browser_overview = overview

    # Seed the first tab.
    parent_window.create_browser_tab("https://duckduckgo.com")

    return overview
