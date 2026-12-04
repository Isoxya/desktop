# -*- coding: utf-8 -*-
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw

from isoxya.ui.icons import Icon


def create_browser_sidebar_widget(parent_window):
    """Build the embedded browser panel.

    Layout (top to bottom)::

        Adw.TabOverview                 -> the "Overview" grid of open tabs
        └── Gtk.Box (vertical)
            ├── Gtk.Paned (vertical)
            │   ├── Adw.TabView         -> the web pages themselves
            │   └── DevTools dock       -> hidden until opened; drag to resize
            ├── log console             -> hidden until expanded
            └── status bar              -> Record + Eyedropper + status + DevTools

    There is deliberately no tab strip: the Adw.TabOverview grid is the only
    place to add, switch between, or close tabs.

    Navigation (back / forward / address bar) and the browser actions live in
    the header bar supplied by the caller (see ``setup_browser_sidebar``), so
    this widget only builds the tabbed content below that header.
    """
    tab_view = Adw.TabView()
    tab_view.set_vexpand(True)
    tab_view.connect("close-page", parent_window.on_browser_tab_close_page)
    tab_view.connect(
        "notify::n-pages", parent_window.on_browser_page_count_changed)
    tab_view.connect("notify::selected-page", parent_window.on_browser_tab_selected)
    parent_window.browser_tab_view = tab_view

    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    body.add_css_class("browser-sidebar")

    # The inspector is embedded here instead of being left to WebKit's
    # attached view.  WebKit refuses to dock below 750px wide or 250px tall,
    # which made DevTools open in a separate window (or not at all) in a small
    # browser panel.  This pane accepts the inspector view at any size, and
    # the paned handle lets the user resize the dock.
    parent_window.browser_devtools_pane = Gtk.Paned(
        orientation=Gtk.Orientation.VERTICAL)
    parent_window.browser_devtools_pane.set_start_child(tab_view)
    parent_window.browser_devtools_pane.set_resize_start_child(True)
    parent_window.browser_devtools_pane.set_resize_end_child(False)
    parent_window.browser_devtools_pane.set_shrink_start_child(True)
    parent_window.browser_devtools_pane.set_shrink_end_child(False)
    parent_window.browser_devtools_pane.set_vexpand(True)
    parent_window.browser_devtools_container = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL, spacing=0)
    parent_window.browser_devtools_container.add_css_class(
        "browser-devtools")
    parent_window.browser_devtools_container.set_size_request(-1, 200)
    parent_window.browser_devtools_container.set_visible(False)
    parent_window.browser_devtools_pane.set_end_child(
        parent_window.browser_devtools_container)
    body.append(parent_window.browser_devtools_pane)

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
    # Kept on the window so a host view can hide the whole browser chrome
    # (record/eyedropper/log status) without rebuilding the panel.
    parent_window.browser_status_bar = browser_status_bar

    parent_window.record_btn = Gtk.Button(label="Record Actions")
    parent_window.record_btn.set_icon_name(Icon.RECORD)
    parent_window.record_btn.add_css_class("pill")
    parent_window.record_btn.connect("clicked", parent_window.on_record_clicked)
    browser_status_bar.append(parent_window.record_btn)

    # The eyedropper sits in the status bar, next to the record button.  Its
    # selector type is a capture-only choice: the linked arrow menu changes
    # what the eyedropper generates without touching the project's recorder or
    # action defaults.
    eyedropper_group = Gtk.Box(
        orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
    eyedropper_group.add_css_class("linked")
    parent_window.eyedropper_btn = Gtk.Button(icon_name=Icon.EYEDROPPER)
    parent_window.eyedropper_btn.set_tooltip_text(
        "Eyedropper: Click an element to copy its locator")
    parent_window.eyedropper_btn.connect(
        "clicked", parent_window.on_eyedropper_clicked)
    eyedropper_group.append(parent_window.eyedropper_btn)

    parent_window.eyedropper_selector_btn = Gtk.Button(icon_name=Icon.DOWN)
    parent_window.eyedropper_selector_btn.set_tooltip_text(
        "Eyedropper selector type")
    selector_popover = Gtk.Popover()
    selector_popover.set_parent(parent_window.eyedropper_selector_btn)
    selector_popover.set_position(Gtk.PositionType.BOTTOM)
    selector_popover.set_has_arrow(True)
    parent_window.eyedropper_selector_popover = selector_popover
    selector_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    selector_box.set_margin_top(6)
    selector_box.set_margin_bottom(6)
    selector_box.set_margin_start(6)
    selector_box.set_margin_end(6)
    parent_window.eyedropper_selector_menu_box = selector_box
    selector_popover.set_child(selector_box)
    parent_window.eyedropper_selector_btn.connect(
        "clicked", parent_window._toggle_eyedropper_selector_menu)
    parent_window._eyedropper_selector_menu_stale = True
    eyedropper_group.append(parent_window.eyedropper_selector_btn)
    browser_status_bar.append(eyedropper_group)
    refresh_selector = getattr(
        parent_window, "_refresh_eyedropper_selector_button", None)
    if callable(refresh_selector):
        refresh_selector()

    parent_window.browser_status_lbl = Gtk.Label(label="Recorder idle")
    parent_window.browser_status_lbl.set_halign(Gtk.Align.START)
    parent_window.browser_status_lbl.set_hexpand(True)
    parent_window.browser_status_lbl.set_ellipsize(3)
    browser_status_bar.append(parent_window.browser_status_lbl)

    parent_window.browser_expand_log_btn = Gtk.Button(icon_name=Icon.UP)
    parent_window.browser_expand_log_btn.add_css_class("flat")
    parent_window.browser_expand_log_btn.set_tooltip_text("Expand Log")
    parent_window.browser_expand_log_btn.connect("clicked", parent_window.on_browser_expand_log_clicked)
    browser_status_bar.append(parent_window.browser_expand_log_btn)

    parent_window.browser_devtools_btn = Gtk.ToggleButton(
        icon_name=Icon.CODE)
    parent_window.browser_devtools_btn.add_css_class("flat")
    parent_window.browser_devtools_btn.set_tooltip_text(
        "Open Developer Tools (Web Inspector)")
    parent_window.browser_devtools_btn.connect(
        "clicked", parent_window.on_browser_devtools_clicked)
    browser_status_bar.append(parent_window.browser_devtools_btn)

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
    overview.connect(
        "notify::open", parent_window.on_browser_overview_toggled)
    parent_window.browser_overview = overview

    # The first tab is seeded by the window after the project's browser
    # profile has been loaded.  Creating it here used to bind the initial tab
    # to Default before the project's profile (e.g. youcan) was known.
    return overview
