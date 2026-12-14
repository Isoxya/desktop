# -*- coding: utf-8 -*-
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw

from isoxya.ui.icons import Icon


def create_browser_sidebar_widget(parent_window):
    """Build the embedded browser panel.

    Layout::

        Adw.TabOverview                 -> the "Overview" grid of open tabs
        └── Gtk.Box (horizontal)
            ├── Gtk.Paned (vertical)
            │   ├── Gtk.Overlay
            │   │   └── Adw.TabView     -> web pages + native pointer overlay
            │   └── DevTools dock       -> hidden until opened; drag to resize
            └── vertical status rail    -> Record + Eyedropper + Coordinates
                                           + viewport + DevTools

    The browser log and browser status text live in the editor status bar, so
    they stay visible and open beside the command history and run journal.

    There is deliberately no tab strip: the Adw.TabOverview grid is the only
    place to add, switch between, or close tabs.

    Navigation (back / forward / address bar) and the browser actions live in
    the header bar supplied by the caller (see ``setup_browser_sidebar``), so
    this widget only builds the tabbed content below that header.
    """
    tab_view = Adw.TabView()
    tab_view.set_vexpand(True)
    tab_view.set_hexpand(True)
    tab_view.set_halign(Gtk.Align.FILL)
    tab_view.set_valign(Gtk.Align.FILL)
    tab_view.connect("close-page", parent_window.on_browser_tab_close_page)
    tab_view.connect(
        "notify::n-pages", parent_window.on_browser_page_count_changed)
    tab_view.connect("notify::selected-page", parent_window.on_browser_tab_selected)
    parent_window.browser_tab_view = tab_view

    # Fixed-viewport mode centers the rounded page viewport in an aspect
    # frame so the viewport itself shrinks to the project's resolution.
    # The page scales with that allocation instead of painting letterbox
    # bars inside the viewport.  Panel mode leaves the frame hidden and lets
    # the viewport fill the inset host below.
    parent_window.browser_viewport_mode = parent_window.VIEWPORT_PANEL
    parent_window._browser_viewport_scale_value = None
    parent_window._browser_viewport_tick_id = None
    parent_window.browser_viewport_frame = Gtk.AspectFrame()
    parent_window.browser_viewport_frame.set_obey_child(False)
    viewport_width, viewport_height = (
        parent_window._browser_viewport_resolution())
    parent_window.browser_viewport_frame.set_ratio(
        viewport_width / float(viewport_height))
    parent_window.browser_viewport_frame.set_xalign(0.5)
    parent_window.browser_viewport_frame.set_yalign(0.5)
    parent_window.browser_viewport_frame.set_halign(Gtk.Align.FILL)
    parent_window.browser_viewport_frame.set_valign(Gtk.Align.FILL)
    parent_window.browser_viewport_frame.set_hexpand(True)
    parent_window.browser_viewport_frame.set_vexpand(True)
    parent_window.browser_viewport_frame.set_visible(False)

    # The page overlay hosts the native coordinate crosshair and its data
    # strip.  It is the rounded page viewport itself, so shrinking it in
    # fixed mode shrinks the page and its overlays together.
    browser_page_overlay = Gtk.Overlay()
    browser_page_overlay.add_css_class("browser-viewport")
    browser_page_overlay.set_overflow(Gtk.Overflow.HIDDEN)
    browser_page_overlay.set_hexpand(True)
    browser_page_overlay.set_vexpand(True)
    browser_page_overlay.set_halign(Gtk.Align.FILL)
    browser_page_overlay.set_valign(Gtk.Align.FILL)
    browser_page_overlay.set_child(tab_view)
    parent_window.browser_page_overlay = browser_page_overlay

    # The translucent host provides the inset around the viewport without
    # becoming part of the rounded/shadowed surface itself.
    browser_viewport_host = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL, spacing=0)
    browser_viewport_host.add_css_class("browser-viewport-host")
    browser_viewport_host.set_hexpand(True)
    browser_viewport_host.set_vexpand(True)
    browser_viewport_host.set_halign(Gtk.Align.FILL)
    browser_viewport_host.set_valign(Gtk.Align.FILL)
    browser_viewport_host.append(browser_page_overlay)
    parent_window.browser_viewport_host = browser_viewport_host

    body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
    body.add_css_class("browser-sidebar")

    # The inspector is embedded here instead of being left to WebKit's
    # attached view.  WebKit refuses to dock below 750px wide or 250px tall,
    # which made DevTools open in a separate window (or not at all) in a small
    # browser panel.  This pane accepts the inspector view at any size, and
    # the paned handle lets the user resize the dock.
    parent_window.browser_devtools_pane = Gtk.Paned(
        orientation=Gtk.Orientation.VERTICAL)
    parent_window.browser_devtools_pane.add_css_class(
        "browser-devtools-pane")
    parent_window.browser_devtools_pane.set_start_child(
        browser_viewport_host)
    parent_window.browser_devtools_pane.set_resize_start_child(True)
    parent_window.browser_devtools_pane.set_resize_end_child(False)
    parent_window.browser_devtools_pane.set_shrink_start_child(True)
    parent_window.browser_devtools_pane.set_shrink_end_child(False)
    parent_window.browser_devtools_pane.set_hexpand(True)
    parent_window.browser_devtools_pane.set_vexpand(True)
    parent_window.browser_devtools_container = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL, spacing=0)
    parent_window.browser_devtools_container.add_css_class(
        "browser-devtools")
    parent_window.browser_devtools_container.set_overflow(
        Gtk.Overflow.HIDDEN)
    parent_window.browser_devtools_container.set_size_request(-1, 200)
    parent_window.browser_devtools_container.set_visible(False)
    parent_window.browser_devtools_pane.set_end_child(
        parent_window.browser_devtools_container)

    # Native pointer-location-style coordinate overlay.  It sits above the
    # page without accepting input, so clicks still reach the web document.
    coordinate_canvas = Gtk.DrawingArea()
    coordinate_canvas.set_hexpand(True)
    coordinate_canvas.set_vexpand(True)
    coordinate_canvas.set_halign(Gtk.Align.FILL)
    coordinate_canvas.set_valign(Gtk.Align.FILL)
    coordinate_canvas.set_can_target(False)
    coordinate_canvas.add_css_class("coordinate-picker-overlay-canvas")
    coordinate_canvas.set_visible(False)
    coordinate_canvas.set_draw_func(
        parent_window._draw_coordinate_picker_overlay)
    parent_window.coordinate_picker_overlay_canvas = coordinate_canvas
    browser_page_overlay.add_overlay(coordinate_canvas)

    coordinate_bar = Gtk.Box(
        orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
    coordinate_bar.add_css_class("coordinate-picker-overlay-bar")
    coordinate_bar.set_halign(Gtk.Align.FILL)
    coordinate_bar.set_valign(Gtk.Align.START)
    coordinate_bar.set_hexpand(True)
    coordinate_bar.set_can_target(False)
    coordinate_bar.set_visible(False)
    coordinate_fields = {}
    for field_key, text in (
            ("x", "X:0.0"),
            ("y", "Y:0.0")):
        label = Gtk.Label(label=text)
        label.add_css_class("coordinate-picker-overlay-cell")
        label.set_hexpand(True)
        label.set_halign(Gtk.Align.FILL)
        label.set_xalign(0.0)
        label.set_can_target(False)
        coordinate_bar.append(label)
        coordinate_fields[field_key] = label
    parent_window.coordinate_picker_overlay_bar = coordinate_bar
    parent_window.coordinate_picker_overlay_labels = coordinate_fields
    parent_window.coordinate_picker_overlay_point = None
    parent_window.coordinate_picker_overlay_widget_point = None
    parent_window.coordinate_picker_overlay_active = False
    parent_window.coordinate_picker_overlay_axis = "X"
    browser_page_overlay.add_overlay(coordinate_bar)
    coordinate_motion = Gtk.EventControllerMotion()
    coordinate_motion.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    coordinate_motion.connect(
        "motion", parent_window.on_coordinate_picker_overlay_motion)
    browser_page_overlay.add_controller(coordinate_motion)
    parent_window._coordinate_picker_overlay_motion_controller = (
        coordinate_motion)
    body.append(parent_window.browser_devtools_pane)

    browser_status_bar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    browser_status_bar.add_css_class("browser-chrome")
    browser_status_bar.add_css_class("browser-status-bar")
    browser_status_bar.set_halign(Gtk.Align.END)
    browser_status_bar.set_valign(Gtk.Align.FILL)
    # Kept on the window so a host view can hide the whole browser chrome
    # (record/eyedropper/coordinates/viewport/DevTools) without rebuilding
    # the panel.  The browser log and status text live in the editor bar.
    parent_window.browser_status_bar = browser_status_bar

    # The recorder mirrors the eyedropper: a linked icon button and arrow.
    # The arrow chooses how the record button behaves; the record button
    # itself remains the one-click start/stop control it has always been.
    record_group = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL, spacing=0)
    record_group.add_css_class("linked")
    parent_window.record_btn = Gtk.Button(icon_name=Icon.RECORD)
    parent_window.record_btn.set_tooltip_text("Record Actions")
    parent_window.record_btn.connect("clicked", parent_window.on_record_clicked)
    record_group.append(parent_window.record_btn)

    parent_window.record_mode_btn = Gtk.Button(icon_name=Icon.DOWN)
    parent_window.record_mode_btn.add_css_class("browser-tool-dropdown")
    parent_window.record_mode_btn.set_tooltip_text("Recorder mode")
    record_mode_popover = Gtk.Popover()
    record_mode_popover.set_parent(parent_window.record_mode_btn)
    record_mode_popover.set_position(Gtk.PositionType.BOTTOM)
    record_mode_popover.set_has_arrow(True)
    parent_window.record_mode_popover = record_mode_popover
    record_mode_box = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL, spacing=2)
    record_mode_box.set_margin_top(6)
    record_mode_box.set_margin_bottom(6)
    record_mode_box.set_margin_start(6)
    record_mode_box.set_margin_end(6)
    parent_window.record_mode_menu_box = record_mode_box
    record_mode_popover.set_child(record_mode_box)
    parent_window.record_mode_btn.connect(
        "clicked", parent_window._toggle_record_mode_menu)
    parent_window._record_mode_menu_stale = True
    record_group.append(parent_window.record_mode_btn)
    browser_status_bar.append(record_group)
    refresh_record_mode = getattr(
        parent_window, "_refresh_recorder_mode_button", None)
    if callable(refresh_record_mode):
        refresh_record_mode()

    # The eyedropper sits in the status bar, next to the record button.  Its
    # selector type is a capture-only choice: the linked arrow menu changes
    # what the eyedropper generates without touching the project's recorder or
    # action defaults.
    eyedropper_group = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL, spacing=0)
    eyedropper_group.add_css_class("linked")
    parent_window.eyedropper_btn = Gtk.Button(icon_name=Icon.EYEDROPPER)
    parent_window.eyedropper_btn.set_tooltip_text(
        "Eyedropper: Click an element to copy its locator")
    parent_window.eyedropper_btn.connect(
        "clicked", parent_window.on_eyedropper_clicked)
    eyedropper_group.append(parent_window.eyedropper_btn)

    parent_window.eyedropper_selector_btn = Gtk.Button(icon_name=Icon.DOWN)
    parent_window.eyedropper_selector_btn.add_css_class(
        "browser-tool-dropdown")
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

    # Coordinate picker: a capture tool beside the recorder and eyedropper.
    # Its linked arrow chooses whether a page click copies the X or Y value.
    coordinate_group = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL, spacing=0)
    coordinate_group.add_css_class("linked")
    parent_window.coordinate_picker_btn = Gtk.Button(
        icon_name=Icon.CROSSHAIR)
    parent_window.coordinate_picker_btn.set_tooltip_text(
        "Pick Coordinate: Click the page to copy X or Y")
    parent_window.coordinate_picker_btn.connect(
        "clicked", parent_window.on_coordinate_picker_clicked)
    coordinate_group.append(parent_window.coordinate_picker_btn)

    parent_window.coordinate_picker_axis_btn = Gtk.Button(
        icon_name=Icon.DOWN)
    parent_window.coordinate_picker_axis_btn.add_css_class(
        "browser-tool-dropdown")
    parent_window.coordinate_picker_axis_btn.set_tooltip_text(
        "Coordinate picker axis")
    axis_popover = Gtk.Popover()
    axis_popover.set_parent(parent_window.coordinate_picker_axis_btn)
    axis_popover.set_position(Gtk.PositionType.BOTTOM)
    axis_popover.set_has_arrow(True)
    parent_window.coordinate_picker_axis_popover = axis_popover
    axis_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    axis_box.set_margin_top(6)
    axis_box.set_margin_bottom(6)
    axis_box.set_margin_start(6)
    axis_box.set_margin_end(6)
    parent_window.coordinate_picker_axis_menu_box = axis_box
    axis_popover.set_child(axis_box)
    parent_window.coordinate_picker_axis_btn.connect(
        "clicked", parent_window._toggle_coordinate_picker_axis_menu)
    parent_window._coordinate_picker_axis_menu_stale = True
    coordinate_group.append(parent_window.coordinate_picker_axis_btn)
    browser_status_bar.append(coordinate_group)
    refresh_coordinate_picker = getattr(
        parent_window, "_refresh_coordinate_picker_button", None)
    if callable(refresh_coordinate_picker):
        refresh_coordinate_picker()

    # Push the two panel-level controls to the bottom of the rail.
    tool_spacer = Gtk.Box()
    tool_spacer.set_vexpand(True)
    browser_status_bar.append(tool_spacer)

    # Browser viewport: the button toggles between fitting the panel and
    # emulating the project's fixed logical viewport scaled to fit.  The
    # pressed state shows which mode is active.
    parent_window.browser_viewport_btn = Gtk.ToggleButton(icon_name=Icon.DISPLAY)
    parent_window.browser_viewport_btn.add_css_class("flat")
    parent_window.browser_viewport_btn.set_tooltip_text(
        "Browser Viewport: fit the browser panel")
    parent_window.browser_viewport_btn.connect(
        "toggled", parent_window.on_browser_viewport_btn_toggled)
    browser_status_bar.append(parent_window.browser_viewport_btn)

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

    # X and Y switch the coordinate picker's active axis even when the
    # status-bar button, rather than the page, currently has focus.
    coordinate_keys = Gtk.EventControllerKey()
    coordinate_keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    coordinate_keys.connect(
        "key-pressed", parent_window.on_coordinate_picker_key_pressed)
    body.add_controller(coordinate_keys)
    parent_window._coordinate_picker_key_controller = coordinate_keys

    # The first tab is seeded by the window after the project's browser
    # profile has been loaded.  Creating it here used to bind the initial tab
    # to Default before the project's profile (e.g. youcan) was known.
    return overview
