# -*- coding: utf-8 -*-
"""Browser panel viewport modes.

The panel normally gives the page every pixel the split view makes available.
The fixed mode emulates the project's configured resolution (1024x720 by
default) by shrinking the rounded page viewport itself to that aspect ratio
and centering it in the panel; the page is scaled with the viewport instead
of gaining letterbox bars inside it.
"""

from gi.repository import GLib

from isoxya.settings.project_resolution import (
    DEFAULT_PROJECT_HEIGHT, DEFAULT_PROJECT_WIDTH, parse_project_resolution,
    project_resolution, resolution_label,
)


class BrowserViewportMixin:
    """A status-bar choice between fitted and fixed browser viewports."""

    # The default resolution; projects can override it in Configure.
    VIEWPORT_WIDTH = 1024
    VIEWPORT_HEIGHT = 720
    VIEWPORT_PANEL = "panel"
    VIEWPORT_FIXED = "fixed"
    VIEWPORT_MODES = (VIEWPORT_PANEL, VIEWPORT_FIXED)

    # A tick callback keeps the page scale in step while the paned layout is
    # being dragged or the window is resized.  GTK resets the tab view's size
    # before it emits ordinary property notifications, so polling the small
    # size value here is both simpler and less fragile.
    def _browser_viewport_resolution(self):
        """The resolution for the page currently being edited."""
        editing = getattr(self, "editing_subflow", None)
        if callable(editing) and editing():
            from isoxya.projects.core.subflows import (
                SUBFLOW_TAB_SEPARATE, normalize_subflow_tab_mode,
            )

            try:
                mode = normalize_subflow_tab_mode(
                    getattr(self, "subflow_tab_mode", None))
            except Exception:
                mode = None
            if mode == SUBFLOW_TAB_SEPARATE:
                parsed = parse_project_resolution(
                    getattr(self, "subflow_resolution", None))
                if parsed is not None:
                    return parsed
        return project_resolution(getattr(self, "webdriver_config", None))

    def _browser_viewport_default_resolution(self):
        return (self._browser_viewport_resolution()
                == (DEFAULT_PROJECT_WIDTH, DEFAULT_PROJECT_HEIGHT))

    def _sync_browser_viewport_frame_ratio(self):
        frame = getattr(self, "browser_viewport_frame", None)
        if frame is None:
            return
        width, height = self._browser_viewport_resolution()
        try:
            frame.set_ratio(width / float(height))
        except Exception:
            pass

    def _apply_browser_viewport_resolution(self):
        """Reflect a changed project resolution in the open browser panel."""
        self._sync_browser_viewport_frame_ratio()
        self._browser_viewport_scale_value = None
        self._sync_browser_viewport_zoom(force=True)
        self._refresh_browser_viewport_button()

    def _current_browser_viewport_mode(self):
        mode = getattr(
            self, "browser_viewport_mode", self.VIEWPORT_PANEL)
        return mode if mode in self.VIEWPORT_MODES else self.VIEWPORT_PANEL

    def _browser_viewport_preference(self):
        """The mode saved in the interface preferences, if one is valid."""
        preferences = getattr(self, "ui_preferences", None)
        if not isinstance(preferences, dict):
            return self.VIEWPORT_PANEL
        mode = preferences.get("browser_viewport_mode")
        return mode if mode in self.VIEWPORT_MODES else self.VIEWPORT_PANEL

    def _browser_viewport_locked_to_fixed(self):
        """Whether coordinate work requires the fixed project viewport."""
        lock = getattr(self, "_recorder_locks_fixed_viewport", None)
        if callable(lock) and lock():
            return True
        return bool(getattr(self, "coordinate_picker_active", False))

    def _browser_viewport_recorder_locked(self):
        lock = getattr(self, "_recorder_locks_fixed_viewport", None)
        return bool(callable(lock) and lock())

    def _apply_browser_viewport_mode(self, mode=None):
        """Switch the tab view between the panel and the fixed resolution."""
        mode = mode if mode in self.VIEWPORT_MODES \
            else self._current_browser_viewport_mode()
        if (mode == self.VIEWPORT_PANEL
                and self._browser_viewport_locked_to_fixed()):
            mode = self.VIEWPORT_FIXED
        self.browser_viewport_mode = mode
        self._sync_browser_viewport_frame_ratio()
        self._set_browser_viewport_child(mode == self.VIEWPORT_FIXED)
        if mode == self.VIEWPORT_FIXED:
            self._start_browser_viewport_tick()
        else:
            self._stop_browser_viewport_tick()
        self._sync_browser_viewport_zoom(force=True)
        self._refresh_browser_viewport_button()
        sync_visibility = getattr(
            self, "_sync_browser_native_visibility", None)
        if callable(sync_visibility):
            sync_visibility()
        return mode

    def _save_browser_viewport_preference(self, mode):
        """Remember the viewport choice in the app-wide interface settings."""
        preferences = getattr(self, "ui_preferences", None)
        if not isinstance(preferences, dict):
            return
        preferences["browser_viewport_mode"] = mode
        save = getattr(self, "on_ui_preferences_saved", None)
        if callable(save):
            save(preferences, None)

    def _force_fixed_browser_viewport(self, reason=""):
        """Use the fixed project viewport for coordinate-based browser work."""
        if self._current_browser_viewport_mode() == self.VIEWPORT_FIXED:
            return False
        self._apply_browser_viewport_mode(self.VIEWPORT_FIXED)
        self._save_browser_viewport_preference(self.VIEWPORT_FIXED)
        log = getattr(self, "log_browser_message", None)
        if callable(log):
            width, height = self._browser_viewport_resolution()
            if (width, height) == (
                    DEFAULT_PROJECT_WIDTH, DEFAULT_PROJECT_HEIGHT):
                message = "Browser viewport: 1024 × 720, scaled to fit"
            else:
                message = (
                    f"Browser viewport: {resolution_label(width, height)}, "
                    "scaled to fit")
            if reason:
                message = f"{message} ({reason})"
            log(message)
        return True

    def _set_browser_viewport_child(self, use_frame):
        """Put the page overlay directly in the host or inside the aspect frame."""
        tab_view = getattr(self, "browser_tab_view", None)
        frame = getattr(self, "browser_viewport_frame", None)
        pane = getattr(self, "browser_devtools_pane", None)
        overlay = getattr(self, "browser_page_overlay", None)
        host = getattr(self, "browser_viewport_host", None)
        if tab_view is None or frame is None or pane is None:
            return
        if host is not None and overlay is not None:
            if pane.get_start_child() is not host:
                pane.set_start_child(host)
            if use_frame:
                if host.get_first_child() is overlay:
                    host.remove(overlay)
                elif host.get_first_child() is not frame:
                    while host.get_first_child() is not None:
                        host.remove(host.get_first_child())
                if overlay.get_parent() is not frame:
                    if overlay.get_parent() is not None:
                        overlay.unparent()
                    frame.set_child(overlay)
                if host.get_first_child() is not frame:
                    host.append(frame)
                frame.set_visible(True)
            else:
                if overlay.get_parent() is frame:
                    frame.set_child(None)
                elif (overlay.get_parent() is not None
                      and overlay.get_parent() is not host):
                    overlay.unparent()
                if overlay.get_parent() is not host:
                    host.append(overlay)
                child = host.get_first_child()
                while child is not None:
                    next_child = child.get_next_sibling()
                    if child is not overlay:
                        host.remove(child)
                    child = next_child
                frame.set_visible(False)
            return
        if overlay is not None:
            if pane.get_start_child() is not overlay:
                pane.set_start_child(overlay)
            if use_frame:
                if tab_view.get_parent() is overlay:
                    overlay.set_child(None)
                if tab_view.get_parent() is not frame:
                    if tab_view.get_parent() is not None:
                        tab_view.unparent()
                    frame.set_child(tab_view)
                if overlay.get_child() is not frame:
                    if overlay.get_child() is not None:
                        overlay.set_child(None)
                    overlay.set_child(frame)
                frame.set_visible(True)
            else:
                if tab_view.get_parent() is frame:
                    frame.set_child(None)
                if overlay.get_child() is not tab_view:
                    if overlay.get_child() is not None:
                        overlay.set_child(None)
                    if tab_view.get_parent() is not None:
                        tab_view.unparent()
                    overlay.set_child(tab_view)
                frame.set_visible(False)
            return
        if use_frame:
            if tab_view.get_parent() is pane:
                pane.set_start_child(None)
            if tab_view.get_parent() is not frame:
                if tab_view.get_parent() is not None:
                    tab_view.unparent()
                frame.set_child(tab_view)
            if pane.get_start_child() is not frame:
                pane.set_start_child(frame)
            frame.set_visible(True)
        else:
            if tab_view.get_parent() is frame:
                frame.set_child(None)
            if pane.get_start_child() is not tab_view:
                pane.set_start_child(tab_view)
            frame.set_visible(False)

    def _start_browser_viewport_tick(self):
        self._stop_browser_viewport_tick()
        tab_view = getattr(self, "browser_tab_view", None)
        if tab_view is None:
            return
        self._browser_viewport_tick_id = tab_view.add_tick_callback(
            self._on_browser_viewport_tick)

    def _stop_browser_viewport_tick(self):
        tick_id = getattr(self, "_browser_viewport_tick_id", None)
        self._browser_viewport_tick_id = None
        tab_view = getattr(self, "browser_tab_view", None)
        if tick_id is None or tab_view is None:
            return
        try:
            tab_view.remove_tick_callback(tick_id)
        except Exception:
            pass

    def _on_browser_viewport_tick(self, _widget, _clock):
        if self._current_browser_viewport_mode() != self.VIEWPORT_FIXED:
            self._browser_viewport_tick_id = None
            return GLib.SOURCE_REMOVE
        self._sync_browser_viewport_zoom()
        return GLib.SOURCE_CONTINUE

    def _browser_viewport_scale(self):
        """The display scale that keeps the configured logical viewport."""
        tab_view = getattr(self, "browser_tab_view", None)
        if tab_view is None:
            return None
        logical_width, logical_height = self._browser_viewport_resolution()
        try:
            width = int(tab_view.get_width())
            height = int(tab_view.get_height())
        except Exception:
            return None
        if width <= 0 or height <= 0:
            return None
        scale = min(width / float(logical_width),
                    height / float(logical_height))
        return scale if scale > 0 else None

    def _sync_browser_viewport_zoom(self, force=False):
        """Apply the current scale to every tab's page view.

        WebKit uses page zoom, which keeps the CSS viewport at the project's
        configured resolution while the GTK allocation shrinks to fit.  CEF
        exposes a fixed viewport instead because its off-screen frame is
        scaled while drawing.
        """
        tab_view = getattr(self, "browser_tab_view", None)
        if tab_view is None:
            return False
        fixed = self._current_browser_viewport_mode() == self.VIEWPORT_FIXED
        scale = self._browser_viewport_scale() if fixed else 1.0
        if fixed and scale is None:
            return False
        previous = getattr(self, "_browser_viewport_scale_value", None)
        if (not force and previous is not None
                and abs(previous - scale) < 0.001):
            return False
        self._browser_viewport_scale_value = scale
        try:
            count = tab_view.get_n_pages()
        except Exception:
            return False
        for index in range(count):
            try:
                page = tab_view.get_nth_page(index)
                view = page.get_child() if page is not None else None
            except Exception:
                continue
            self._apply_browser_viewport_to_view(view, scale)
        return True

    def _apply_browser_viewport_to_view(self, view, scale=None):
        """Apply the viewport mode to one freshly created or existing view."""
        if view is None:
            return
        fixed = self._current_browser_viewport_mode() == self.VIEWPORT_FIXED
        set_fixed_viewport = getattr(view, "set_fixed_viewport", None)
        if callable(set_fixed_viewport):
            try:
                if fixed:
                    width, height = self._browser_viewport_resolution()
                    set_fixed_viewport(width, height)
                else:
                    set_fixed_viewport(None, None)
            except Exception:
                pass
            return
        set_zoom = getattr(view, "set_zoom_level", None)
        if not callable(set_zoom):
            return
        value = scale if (fixed and scale is not None) else (
            self._browser_viewport_scale() if fixed else 1.0)
        if not value:
            return
        try:
            set_zoom(float(value))
        except Exception:
            pass

    def _refresh_browser_viewport_button(self):
        button = getattr(self, "browser_viewport_btn", None)
        if button is None:
            return
        fixed = self._current_browser_viewport_mode() == self.VIEWPORT_FIXED
        # keep the visible pressed state in sync without re-entering the
        # toggle handler that is calling us.
        self._syncing_browser_viewport_button = True
        try:
            button.set_active(fixed)
        finally:
            self._syncing_browser_viewport_button = False
        width, height = self._browser_viewport_resolution()
        default = self._browser_viewport_default_resolution()
        if fixed:
            if self._browser_viewport_locked_to_fixed():
                if self._browser_viewport_recorder_locked():
                    if default:
                        button.set_tooltip_text(
                            "Browser Viewport: 1024 × 720, required by "
                            "Coordinates mode\nSwitch the recorder to Normal "
                            "mode to use the panel's available resolution")
                    else:
                        button.set_tooltip_text(
                            f"Browser Viewport: {resolution_label(width, height)}"
                            ", required by Coordinates mode\nSwitch the "
                            "recorder to Normal mode to use the panel's "
                            "available resolution")
                else:
                    if default:
                        button.set_tooltip_text(
                            "Browser Viewport: 1024 × 720, required by the "
                            "coordinate picker\nTurn off the coordinate picker "
                            "to use the panel's available resolution")
                    else:
                        button.set_tooltip_text(
                            f"Browser Viewport: {resolution_label(width, height)}"
                            ", required by the coordinate picker\nTurn off the "
                            "coordinate picker to use the panel's available "
                            "resolution")
            else:
                if default:
                    button.set_tooltip_text(
                        "Browser Viewport: 1024 × 720, scaled to fit\n"
                        "Click to use the panel's available resolution")
                else:
                    button.set_tooltip_text(
                        f"Browser Viewport: {resolution_label(width, height)}"
                        ", scaled to fit\nClick to use the panel's available "
                        "resolution")
        else:
            if default:
                button.set_tooltip_text(
                    "Browser Viewport: fit the browser panel\n"
                    "Click to force a 1024 × 720 viewport")
            else:
                button.set_tooltip_text(
                    "Browser Viewport: fit the browser panel\n"
                    f"Click to force a {resolution_label(width, height)} "
                    "viewport")

    def on_browser_viewport_btn_toggled(self, button):
        if getattr(self, "_syncing_browser_viewport_button", False):
            return
        if (not button.get_active()
                and self._browser_viewport_locked_to_fixed()):
            self._refresh_browser_viewport_button()
            log = getattr(self, "log_browser_message", None)
            if callable(log):
                width, height = self._browser_viewport_resolution()
                default = self._browser_viewport_default_resolution()
                label = resolution_label(width, height)
                if self._browser_viewport_recorder_locked():
                    if default:
                        log(
                            "Coordinates mode requires the 1024 × 720 browser "
                            "viewport. Switch the recorder to Normal mode to use the "
                            "panel's resolution.")
                    else:
                        log(
                            f"Coordinates mode requires the {label} browser "
                            "viewport. Switch the recorder to Normal mode to "
                            "use the panel's resolution.")
                else:
                    if default:
                        log(
                            "The coordinate picker requires the 1024 × 720 "
                            "browser viewport. Turn off the coordinate picker "
                            "to use the panel's resolution.")
                    else:
                        log(
                            f"The coordinate picker requires the {label} "
                            "browser viewport. Turn off the coordinate picker "
                            "to use the panel's resolution.")
            return
        mode = (self.VIEWPORT_FIXED if button.get_active()
                else self.VIEWPORT_PANEL)
        self._apply_browser_viewport_mode(mode)
        self._save_browser_viewport_preference(mode)
        log = getattr(self, "log_browser_message", None)
        if callable(log):
            if mode == self.VIEWPORT_FIXED:
                if self._browser_viewport_default_resolution():
                    log("Browser viewport: 1024 × 720, scaled to fit")
                else:
                    log(
                        "Browser viewport: "
                        f"{resolution_label(*self._browser_viewport_resolution())}"
                        ", scaled to fit")
            else:
                log("Browser viewport: fit the browser panel")
