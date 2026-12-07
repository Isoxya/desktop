# -*- coding: utf-8 -*-
"""Recording page events into actions, and the eyedropper selectors."""

import time

from gi.repository import Adw, GLib, Gdk, Gtk

from isoxya.browser.locator_probe import (
    LocatorProbeError, describe_probe, probe_locator,
)
from isoxya.ui.browser import frame_scripts
from isoxya.app.session import command_target
from isoxya.settings.defaults import DEFAULT_SELECTORS
from isoxya.settings.recorder_preferences import (
    load_recorder_ignore_actions,
)
from isoxya.settings.ui_preferences import (
    RECORDER_MODE_COORDINATES, RECORDER_MODE_NORMAL, RECORDER_MODES,
    eyedropper_selector, recorder_mode,
)
from isoxya.ui.icons import Icon
from isoxya.ui.browser.recorder_actions import (
    drop_empty_frame_switches, flatten_actions,
    format_frame_path, parse_coordinate_axis_payload,
    parse_coordinate_move_payload, parse_coordinate_pick_payload,
    parse_eyedropper_payload, parse_recorded_event,
    wrap_action_with_frame,
)
from isoxya.ui.browser.recorder_event import recorded_action_for_event
from isoxya.command_engine.batch import command_batch
from isoxya.command_engine.builders import action_command


# A short quiet period lets a click, the following typing, and a key press
# land in one command batch and one undo step.  Longer than an idle callback,
# but far below the time a user notices while recording.
RECORD_BATCH_MS = 150
# A probe is only a hint beside the recorded action.  Do not let a slow page
# hold the recorder (and the main loop it pumps) for the full probe timeout.
RECORDER_PROBE_TIMEOUT = 0.5

RECORDER_MODE_LABELS = {
    RECORDER_MODE_NORMAL: "Normal mode",
    RECORDER_MODE_COORDINATES: "Coordinates mode",
}

COORDINATE_PICKER_AXES = ("X", "Y")
COORDINATE_PICKER_AXIS_LABELS = {
    "X": "X Coordinate",
    "Y": "Y Coordinate",
}

BROWSER_TOOL_RECORDER = "recorder"
BROWSER_TOOL_EYEDROPPER = "eyedropper"
BROWSER_TOOL_COORDINATE_PICKER = "coordinate_picker"
BROWSER_TOOLS = (
    BROWSER_TOOL_RECORDER,
    BROWSER_TOOL_EYEDROPPER,
    BROWSER_TOOL_COORDINATE_PICKER,
)


def _script_result_text(result):
    """Read the string payload from a WebKit script message."""
    if hasattr(result, "to_string"):
        try:
            return result.to_string()
        except Exception:
            pass
    if hasattr(result, "get_string"):
        try:
            return result.get_string()
        except Exception:
            pass
    return str(result)


def _locator_match_description(self, strategy, selector):
    """Probe a locator against the live page and return a short description.

    Returns something like ``"1 match · Visible"`` or ``"⚠ 0 matches"``, or
    ``None`` when the page cannot be probed.  Never raises.  Results are kept
    briefly so typing into one field does not probe it for every keystroke.
    """
    key = (str(strategy or ""), str(selector or ""))
    now = time.monotonic()
    cache = getattr(self, "_locator_probe_cache", None)
    if cache is None:
        cache = self._locator_probe_cache = {}
    cached = cache.get(key)
    if cached is not None and now - cached[0] < 2.0:
        return cached[1]
    try:
        result = probe_locator(
            self, strategy, selector, timeout=RECORDER_PROBE_TIMEOUT)
        title, detail = describe_probe(result)
        # detail is like "First match: <button> Buy now · Visible." or
        # "No elements on the current page match this selector. ..."
        if title == "No matches":
            description = "⚠ 0 matches"
        else:
            parts = detail.split(" · ")
            visibility = parts[-1].rstrip(".") if parts else ""
            description = f"{title} · {visibility}".strip(" ·")
    except LocatorProbeError:
        description = None
    except Exception:
        description = None
    cache[key] = (now, description)
    if len(cache) > 128:
        oldest = min(cache, key=lambda item: cache[item][0])
        cache.pop(oldest, None)
    return description


class BrowserRecorderMixin:
    @property
    def active_browser_tool(self):
        """The single active browser capture tool, or ``None``."""
        tool = getattr(self, "_active_browser_tool", None)
        return tool if tool in BROWSER_TOOLS else None

    @active_browser_tool.setter
    def active_browser_tool(self, tool):
        self._active_browser_tool = tool if tool in BROWSER_TOOLS else None

    # Compatibility views for the rest of the window.  The only stored capture
    # state is active_browser_tool; these cannot drift out of sync.
    @property
    def is_recording(self):
        return self.active_browser_tool == BROWSER_TOOL_RECORDER

    @property
    def eyedropper_active(self):
        return self.active_browser_tool == BROWSER_TOOL_EYEDROPPER

    @property
    def coordinate_picker_active(self):
        return self.active_browser_tool == BROWSER_TOOL_COORDINATE_PICKER

    def _set_active_browser_tool(self, tool):
        """Switch the one active capture tool and clean up the previous one."""
        if tool not in BROWSER_TOOLS:
            tool = None
        previous = self.active_browser_tool
        if previous == tool:
            return previous
        self.active_browser_tool = tool
        if previous == BROWSER_TOOL_RECORDER:
            flush = getattr(self, "_flush_recorded_events", None)
            if callable(flush):
                try:
                    flush()
                except Exception:
                    pass
            record_btn = getattr(self, "record_btn", None)
            if record_btn is not None:
                record_btn.remove_css_class("destructive-action")
            self._refresh_recorder_mode_button()
            self._drag_source = None
            log = getattr(self, "log_browser_message", None)
            if callable(log):
                log("Browser recording stopped")
        elif previous == BROWSER_TOOL_EYEDROPPER:
            eyedropper_btn = getattr(self, "eyedropper_btn", None)
            if eyedropper_btn is not None:
                eyedropper_btn.remove_css_class("suggested-action")
            self._refresh_eyedropper_selector_button()
        elif previous == BROWSER_TOOL_COORDINATE_PICKER:
            picker_btn = getattr(self, "coordinate_picker_btn", None)
            if picker_btn is not None:
                picker_btn.remove_css_class("suggested-action")
            self._refresh_coordinate_picker_button()
            refresh_viewport = getattr(
                self, "_refresh_browser_viewport_button", None)
            if callable(refresh_viewport):
                refresh_viewport()
        return previous

    def on_record_clicked(self, button):
        mode = self._current_recorder_mode()
        active = self.active_browser_tool == BROWSER_TOOL_RECORDER
        # Recording appends actions to the project, so it is an edit too.
        if not active and self.refuse_edit():
            return
        if active:
            self._set_active_browser_tool(None)
            button.remove_css_class("destructive-action")
            self._refresh_recorder_mode_button()
            self._drag_source = None
            self.inject_recorder_script(enable=False)
            return
        self._set_active_browser_tool(BROWSER_TOOL_RECORDER)
        if mode == RECORDER_MODE_COORDINATES:
            force_fixed = getattr(
                self, "_force_fixed_browser_viewport", None)
            if callable(force_fixed):
                force_fixed("coordinate recording")
        button.add_css_class("destructive-action")
        if mode == RECORDER_MODE_COORDINATES:
            self.log_browser_message(
                "Browser recording started (coordinates mode)")
        else:
            self.log_browser_message("Browser recording started")
        self._refresh_recorder_mode_button()
        self._drag_source = None
        self.inject_recorder_script(enable=True)

    def inject_recorder_script(self, enable, web_view=None):
        if enable:
            if self.active_browser_tool != BROWSER_TOOL_RECORDER:
                self._set_active_browser_tool(BROWSER_TOOL_RECORDER)
        elif self.active_browser_tool == BROWSER_TOOL_RECORDER:
            self._set_active_browser_tool(None)
        self._apply_browser_capture_mode(web_view)

    def inject_eyedropper_script(self, enable, web_view=None):
        if enable:
            if self.active_browser_tool != BROWSER_TOOL_EYEDROPPER:
                self._set_active_browser_tool(BROWSER_TOOL_EYEDROPPER)
        elif self.active_browser_tool == BROWSER_TOOL_EYEDROPPER:
            self._set_active_browser_tool(None)
        self._apply_browser_capture_mode(web_view)

    def inject_coordinate_picker_script(self, enable, web_view=None):
        if enable:
            if self.active_browser_tool != BROWSER_TOOL_COORDINATE_PICKER:
                self._set_active_browser_tool(BROWSER_TOOL_COORDINATE_PICKER)
                force_fixed = getattr(
                    self, "_force_fixed_browser_viewport", None)
                if callable(force_fixed):
                    force_fixed("coordinate picking")
        elif self.active_browser_tool == BROWSER_TOOL_COORDINATE_PICKER:
            self._set_active_browser_tool(None)
        self._apply_browser_capture_mode(web_view)

    def _apply_browser_capture_mode(self, web_view=None):
        """Tell every frame in the active view whether capture is active."""
        self._send_browser_capture_mode(
            web_view or getattr(self, "web_view", None),
            self.active_browser_tool == BROWSER_TOOL_RECORDER,
            self.active_browser_tool == BROWSER_TOOL_EYEDROPPER,
            coordinate_picker=(
                self.active_browser_tool == BROWSER_TOOL_COORDINATE_PICKER),
        )

    def _send_browser_capture_mode(self, web_view, recorder, eyedropper,
                                   flush=True, coordinate_picker=False,
                                   coordinate_picker_axis=None):
        """Send one explicit mode to a view, used to silence old tabs."""
        if web_view is None or not hasattr(web_view, "evaluate_javascript"):
            return
        config = getattr(self, "webdriver_config", None) or {}
        method = config.get("default_selector", "XPath")
        coordinates = (
            bool(recorder)
            and self._current_recorder_mode() == RECORDER_MODE_COORDINATES)
        if coordinate_picker_axis is None:
            coordinate_picker_axis = self._current_coordinate_picker_axis()
        js_code = frame_scripts.apply_mode_js(
            recorder, eyedropper, method, flush=flush,
            eyedropper_method=self._current_eyedropper_selector(),
            coordinates=coordinates,
            coordinate_picker=coordinate_picker,
            coordinate_picker_axis=coordinate_picker_axis)
        try:
            web_view.evaluate_javascript(js_code, -1, None, None, None, None, None)
        except Exception as exc:
            print(f"Could not update browser recording mode: {exc}")

    def _current_recorder_mode(self):
        """The recording style chosen from the status-bar arrow menu."""
        preferences = getattr(self, "ui_preferences", None)
        if not isinstance(preferences, dict):
            mode = getattr(self, "recorder_mode", None)
            return mode if mode in RECORDER_MODES else RECORDER_MODE_NORMAL
        return recorder_mode(preferences)

    def _recorder_locks_fixed_viewport(self):
        """Coordinates mode needs the fixed viewport for stable points."""
        return self._current_recorder_mode() == RECORDER_MODE_COORDINATES

    def _refresh_recorder_mode_button(self):
        """Reflect the chosen recorder mode in the status-bar controls."""
        mode = self._current_recorder_mode()
        recording = self.is_recording
        button = getattr(self, "record_btn", None)
        if button is not None:
            if recording:
                tooltip = "Stop Recording"
            elif mode == RECORDER_MODE_COORDINATES:
                tooltip = "Record Actions (coordinate mode)"
            else:
                tooltip = "Record Actions"
            button.set_tooltip_text(tooltip)
        menu_button = getattr(self, "record_mode_btn", None)
        if menu_button is not None:
            menu_button.set_sensitive(not recording)
            menu_button.set_tooltip_text(
                f"Recorder mode: {RECORDER_MODE_LABELS[mode]}")
        if hasattr(self, "_record_mode_menu_stale"):
            self._record_mode_menu_stale = True

    def _toggle_record_mode_menu(self, _button=None):
        """Show the recorder mode choices below the linked arrow button."""
        popover = getattr(self, "record_mode_popover", None)
        if popover is None:
            return
        if popover.get_visible():
            popover.popdown()
            return
        self._record_mode_menu_stale = True
        self._rebuild_record_mode_menu()
        popover.popup()

    def _rebuild_record_mode_menu(self):
        """Fill the recorder's popover with its two recording modes."""
        box = getattr(self, "record_mode_menu_box", None)
        if box is None:
            return
        if not getattr(self, "_record_mode_menu_stale", True):
            return
        self._record_mode_menu_stale = False
        popover = getattr(self, "record_mode_popover", None)

        child = box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt

        current = self._current_recorder_mode()
        header = Gtk.Label(label="Recorder Mode")
        header.add_css_class("dim-label")
        header.set_halign(Gtk.Align.START)
        header.set_margin_bottom(2)
        box.append(header)

        for mode in RECORDER_MODES:
            row = Gtk.Button()
            row.add_css_class("flat")
            row.set_halign(Gtk.Align.FILL)
            inner = Gtk.Box(
                orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            label = Gtk.Label(label=RECORDER_MODE_LABELS[mode])
            label.set_halign(Gtk.Align.START)
            label.set_hexpand(True)
            inner.append(label)
            if mode == current:
                inner.append(Gtk.Image.new_from_icon_name(Icon.SUCCESS))
            row.set_child(inner)
            row.connect(
                "clicked",
                lambda _button, value=mode, pop=popover:
                    self._pick_recorder_mode(value, pop))
            box.append(row)

    def _pick_recorder_mode(self, mode, popover=None):
        """Remember the recorder mode without changing project settings."""
        if mode not in RECORDER_MODES:
            return
        if popover is not None:
            popover.popdown()
        previous = self._current_recorder_mode()
        if self.is_recording and mode != previous:
            # A recording belongs to the mode it started in.  Stop it cleanly
            # instead of letting the next events cross modes.
            button = getattr(self, "record_btn", None)
            if button is not None:
                self.on_record_clicked(button)
        preferences = getattr(self, "ui_preferences", None)
        if isinstance(preferences, dict):
            preferences["recorder_mode"] = mode
            save = getattr(self, "on_ui_preferences_saved", None)
            if callable(save):
                save(preferences, None)
        else:
            self.recorder_mode = mode
        if mode == RECORDER_MODE_COORDINATES:
            force_fixed = getattr(
                self, "_force_fixed_browser_viewport", None)
            if callable(force_fixed):
                force_fixed("coordinate recording")
        refresh_viewport = getattr(
            self, "_refresh_browser_viewport_button", None)
        if callable(refresh_viewport):
            refresh_viewport()
        self._refresh_recorder_mode_button()
        self.log_browser_message(f"Recorder mode: {RECORDER_MODE_LABELS[mode]}")

    def _current_eyedropper_selector(self):
        """The selector type the eyedropper should use for the next pick."""
        config = getattr(self, "webdriver_config", None) or {}
        preferences = getattr(self, "ui_preferences", None)
        if not isinstance(preferences, dict):
            preferences = {
                "eyedropper_selector": getattr(
                    self, "eyedropper_selector", "")}
        return eyedropper_selector(
            preferences, config.get("default_selector"))

    def _refresh_eyedropper_selector_button(self):
        """Show the active eyedropper selector in the status bar."""
        current = self._current_eyedropper_selector()
        button = getattr(self, "eyedropper_btn", None)
        if button is not None:
            button.set_tooltip_text(
                f"Eyedropper ({current}): Click an element to copy its locator")
        menu_button = getattr(self, "eyedropper_selector_btn", None)
        if menu_button is not None:
            menu_button.set_tooltip_text(
                f"Eyedropper selector type: {current}")
        if hasattr(self, "_eyedropper_selector_menu_stale"):
            self._eyedropper_selector_menu_stale = True

    def _toggle_eyedropper_selector_menu(self, _button=None):
        """Show the selector choices below the linked arrow button."""
        popover = getattr(self, "eyedropper_selector_popover", None)
        if popover is None:
            return
        if popover.get_visible():
            popover.popdown()
            return
        self._eyedropper_selector_menu_stale = True
        self._rebuild_eyedropper_selector_menu()
        popover.popup()

    def _rebuild_eyedropper_selector_menu(self):
        """Fill the eyedropper's popover with the selector choices."""
        box = getattr(self, "eyedropper_selector_menu_box", None)
        if box is None:
            return
        if not getattr(self, "_eyedropper_selector_menu_stale", True):
            return
        self._eyedropper_selector_menu_stale = False
        popover = getattr(self, "eyedropper_selector_popover", None)

        child = box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt

        current = self._current_eyedropper_selector()
        header = Gtk.Label(label="Eyedropper Selector")
        header.add_css_class("dim-label")
        header.set_halign(Gtk.Align.START)
        header.set_margin_bottom(2)
        box.append(header)

        for option in DEFAULT_SELECTORS:
            row = Gtk.Button()
            row.add_css_class("flat")
            row.set_halign(Gtk.Align.FILL)
            inner = Gtk.Box(
                orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            label = Gtk.Label(label=option)
            label.set_halign(Gtk.Align.START)
            label.set_hexpand(True)
            inner.append(label)
            if option == current:
                inner.append(Gtk.Image.new_from_icon_name(Icon.SUCCESS))
            row.set_child(inner)
            row.connect(
                "clicked",
                lambda _button, value=option, pop=popover:
                    self._pick_eyedropper_selector(value, pop))
            box.append(row)

    def _pick_eyedropper_selector(self, selector, popover=None):
        """Remember a selector type for the eyedropper only."""
        if selector not in DEFAULT_SELECTORS:
            return
        if popover is not None:
            popover.popdown()
        preferences = getattr(self, "ui_preferences", None)
        if isinstance(preferences, dict):
            preferences["eyedropper_selector"] = selector
            save = getattr(self, "on_ui_preferences_saved", None)
            if callable(save):
                save(preferences, None)
        else:
            self.eyedropper_selector = selector
        self._refresh_eyedropper_selector_button()
        if self.eyedropper_active:
            self._apply_browser_capture_mode()
        self.log_browser_message(
            f"Eyedropper selector type: {selector}")

    def _current_coordinate_picker_axis(self):
        """Whether the coordinate picker copies the X or Y viewport value."""
        axis = str(getattr(self, "coordinate_picker_axis", "X") or "X")
        axis = axis.strip().upper()
        return axis if axis in COORDINATE_PICKER_AXES else "X"

    def _refresh_coordinate_picker_button(self):
        """Show the selected axis in the coordinate picker controls."""
        axis = self._current_coordinate_picker_axis()
        picking = self.coordinate_picker_active
        button = getattr(self, "coordinate_picker_btn", None)
        if button is not None:
            if picking:
                button.set_tooltip_text(
                    f"Coordinate picker active ({axis}): Click the page to "
                    f"copy the {axis} coordinate")
            else:
                button.set_tooltip_text(
                    f"Pick Coordinate: Click the page to copy the {axis} "
                    "coordinate")
        axis_button = getattr(self, "coordinate_picker_axis_btn", None)
        if axis_button is not None:
            axis_button.set_tooltip_text(
                f"Coordinate picker axis: {axis}")
        set_overlay = getattr(
            self, "_set_coordinate_picker_overlay_active", None)
        if callable(set_overlay):
            set_overlay(picking, axis)
        if hasattr(self, "_coordinate_picker_axis_menu_stale"):
            self._coordinate_picker_axis_menu_stale = True

    def on_coordinate_picker_key_pressed(self, _controller, keyval, keycode,
                                         state):
        """Switch the picker axis when X or Y is pressed while picking."""
        if not self.coordinate_picker_active:
            return False
        blocked = (Gdk.ModifierType.CONTROL_MASK
                   | Gdk.ModifierType.ALT_MASK
                   | Gdk.ModifierType.SUPER_MASK)
        if state & blocked:
            return False
        try:
            key_name = (
                Gdk.keyval_name(Gdk.keyval_to_lower(keyval)) or "").lower()
        except Exception:
            return False
        axis = {"x": "X", "y": "Y"}.get(key_name)
        if axis is None:
            try:
                character = chr(Gdk.keyval_to_unicode(
                    Gdk.keyval_to_lower(keyval))).lower()
            except (TypeError, ValueError):
                character = ""
            axis = {"x": "X", "y": "Y"}.get(character)
        if axis is None:
            return False
        if axis != self._current_coordinate_picker_axis():
            self._pick_coordinate_picker_axis(axis)
        else:
            self._refresh_coordinate_picker_button()
            self._apply_browser_capture_mode()
        return True

    def _toggle_coordinate_picker_axis_menu(self, _button=None):
        """Show the X/Y choices below the coordinate picker arrow."""
        popover = getattr(self, "coordinate_picker_axis_popover", None)
        if popover is None:
            return
        if popover.get_visible():
            popover.popdown()
            return
        self._coordinate_picker_axis_menu_stale = True
        self._rebuild_coordinate_picker_axis_menu()
        popover.popup()

    def _rebuild_coordinate_picker_axis_menu(self):
        """Fill the coordinate picker's popover with X and Y."""
        box = getattr(self, "coordinate_picker_axis_menu_box", None)
        if box is None:
            return
        if not getattr(self, "_coordinate_picker_axis_menu_stale", True):
            return
        self._coordinate_picker_axis_menu_stale = False
        popover = getattr(self, "coordinate_picker_axis_popover", None)

        child = box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt

        current = self._current_coordinate_picker_axis()
        header = Gtk.Label(label="Pick Coordinate")
        header.add_css_class("dim-label")
        header.set_halign(Gtk.Align.START)
        header.set_margin_bottom(2)
        box.append(header)

        for axis in COORDINATE_PICKER_AXES:
            row = Gtk.Button()
            row.add_css_class("flat")
            row.set_halign(Gtk.Align.FILL)
            inner = Gtk.Box(
                orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            label = Gtk.Label(label=COORDINATE_PICKER_AXIS_LABELS[axis])
            label.set_halign(Gtk.Align.START)
            label.set_hexpand(True)
            inner.append(label)
            if axis == current:
                inner.append(Gtk.Image.new_from_icon_name(Icon.SUCCESS))
            row.set_child(inner)
            row.connect(
                "clicked",
                lambda _button, value=axis, pop=popover:
                    self._pick_coordinate_picker_axis(value, pop))
            box.append(row)

    def _pick_coordinate_picker_axis(self, axis, popover=None):
        """Remember whether the coordinate picker copies X or Y."""
        axis = str(axis or "").strip().upper()
        if axis not in COORDINATE_PICKER_AXES:
            return
        self.coordinate_picker_axis = axis
        if popover is not None:
            popover.popdown()
        self._refresh_coordinate_picker_button()
        if self.coordinate_picker_active:
            self._apply_browser_capture_mode()
        self.log_browser_message(f"Coordinate picker axis: {axis}")

    def _append_recorded_actions(self, action_objs, message):
        """Record actions through the command engine, respecting ignore filters.

        Each action is added via ``actions\\add`` so the command engine handles
        validation, undo state, and change notification.  Action types listed
        in the application-wide recorder preferences are skipped.
        """
        # A frame-wrapped recording arrives as a list of actions, and batching
        # can queue several of those lists.  Flatten before reading action ids.
        action_objs = flatten_actions(action_objs)
        if not action_objs:
            return False

        # Recorder filters are application preferences, never project data.
        ignored = set(load_recorder_ignore_actions())

        filtered = [
            action for action in action_objs
            if str(action.get("name", "")) not in ignored]
        # Ignoring an event inside an iframe leaves its frame switches empty.
        # Drop those wrappers, but keep the path when a recorded action sits
        # between the enter and exit switches.
        filtered = drop_empty_frame_switches(filtered)
        if not filtered:
            return False

        runner = getattr(self, "run_edit_command", None)
        if not callable(runner):
            return False

        supports_batch = (
            callable(getattr(self, "begin_command_batch", None))
            and callable(getattr(self, "end_command_batch", None)))
        target = command_target(self)
        with command_batch(target):
            for action in filtered:
                try:
                    line = action_command(action, is_new=True)
                except Exception as exc:  # Keep going even if one fails.
                    print(
                        "Could not build command for recorded action: "
                        f"{exc}")
                    continue
                runner(line, context={"from_recorder": True})

        self.log_browser_message(message)
        if not supports_batch:
            self.rebuild_list_box()
            self.main_stack.set_visible_child_name("list")
            self.save_app_state()
        return True

    def _append_recorded_action(self, action_obj, message):
        return self._append_recorded_actions([action_obj], message)

    def _queue_recorded_action(self, action_obj, message):
        """Collect rapid browser events and apply them in one short batch."""
        pending = getattr(self, "_pending_recorded_events", None)
        if pending is None:
            pending = self._pending_recorded_events = []
        pending.append((action_obj, message))
        if getattr(self, "_record_flush_source", None) is None:
            # ``False`` tells the timeout not to remove its own source.
            self._record_flush_source = GLib.timeout_add(
                RECORD_BATCH_MS, self._flush_recorded_events, False)

    def _flush_recorded_events(self, cancel_source=True):
        """Apply every queued recorder event as one command batch."""
        source = getattr(self, "_record_flush_source", None)
        self._record_flush_source = None
        if cancel_source and source is not None:
            try:
                GLib.source_remove(source)
            except Exception:
                pass
        if getattr(self, "_shutting_down", False):
            return GLib.SOURCE_REMOVE
        pending = getattr(self, "_pending_recorded_events", None)
        if not pending:
            return GLib.SOURCE_REMOVE
        self._pending_recorded_events = []
        actions = [action for action, _message in pending]
        messages = [message for _action, message in pending if message]
        try:
            self._append_recorded_actions(
                actions, "\n".join(messages) or "Recorded browser actions")
        except Exception as exc:
            print(f"Could not apply recorded actions: {exc}")
        return GLib.SOURCE_REMOVE

    def on_recorded_event_received(self, content_manager, result):
        try:
            if getattr(self, "_shutting_down", False):
                return
            # A user script lives in every frame, so stale messages can arrive
            # after recording was stopped or the project was locked.
            data = parse_recorded_event(_script_result_text(result))
            if data is None:
                return
            is_flush = (
                data.get("type") in ("type", "keytext")
                and bool(data.get("flush")))
            if not self.is_recording and not is_flush:
                return
            if self.active_browser_tool not in (
                    None, BROWSER_TOOL_RECORDER):
                return
            if self.refuse_edit():
                return

            coordinate_mode = (
                data.get("coordinates") is True
                or self._current_recorder_mode() == RECORDER_MODE_COORDINATES)
            by_method = data.get("by", "XPath")
            selector = data.get("selector", "")
            frame_path = data.get("frame_path") or []
            action_obj, message, drag_source = recorded_action_for_event(
                data, coordinate_mode, getattr(self, "_drag_source", None))
            self._drag_source = drag_source
            if action_obj is not None:
                frame_note = format_frame_path(frame_path)
                if frame_note:
                    message = f"{message} in frame {frame_note}"
                if not coordinate_mode:
                    match_desc = _locator_match_description(
                        self, by_method, selector)
                    if match_desc:
                        message = f"{message} ({match_desc})"
                self._queue_recorded_action(
                    wrap_action_with_frame(action_obj, frame_path), message)
                if is_flush:
                    self._flush_recorded_events()

        except Exception as e:
            print(f"Error handling recorded event: {e}")

    def on_eyedropper_clicked(self, button):
        if self.eyedropper_active:
            self._set_active_browser_tool(None)
            button.remove_css_class("suggested-action")
            self._refresh_eyedropper_selector_button()
            self.log_browser_message("Eyedropper deactivated")
            self.inject_eyedropper_script(enable=False)
            return
        self._set_active_browser_tool(BROWSER_TOOL_EYEDROPPER)
        button.add_css_class("suggested-action")
        self._refresh_eyedropper_selector_button()
        selector = self._current_eyedropper_selector()
        message = (f"Eyedropper active ({selector}): "
                   "Click any element in the browser")
        toast = Adw.Toast.new(message)
        self.toast_overlay.add_toast(toast)
        self.log_browser_message(message)
        self.inject_eyedropper_script(enable=True)

    def on_xpath_received(self, content_manager, result):
        try:
            if getattr(self, "_shutting_down", False):
                return
            if not self.eyedropper_active:
                return
            default_method = self._current_eyedropper_selector()
            xpath_str, method, frame_path = parse_eyedropper_payload(
                _script_result_text(result), default_method)
            if not xpath_str:
                return

            match_desc = _locator_match_description(self, method, xpath_str)

            display = Gdk.Display.get_default()
            if display is not None:
                clipboard = display.get_clipboard()
                clipboard.set(xpath_str)

            self._set_active_browser_tool(None)
            eyedropper_btn = getattr(self, "eyedropper_btn", None)
            if eyedropper_btn is not None:
                eyedropper_btn.remove_css_class("suggested-action")
            self.inject_eyedropper_script(enable=False)

            frame_note = format_frame_path(frame_path)
            suffix = f" (frame {frame_note})" if frame_note else ""
            if match_desc:
                msg = f"Eyedropper [{method}]{suffix}: {xpath_str} ({match_desc})"
            else:
                msg = f"Eyedropper [{method}]{suffix}: {xpath_str}"
            self.log_browser_message(msg)

            if frame_note:
                toast_text = (f"Copied {method} from frame {frame_note} "
                              f"to clipboard: {xpath_str}")
            else:
                toast_text = f"Copied {method} to clipboard: {xpath_str}"
            if match_desc:
                toast_text = f"{toast_text} · {match_desc}"
            toast = Adw.Toast.new(toast_text)
            self.toast_overlay.add_toast(toast)
        except Exception as e:
            print(f"Error handling Locator: {e}")

    def on_coordinate_picker_clicked(self, button):
        if self.coordinate_picker_active:
            self._set_active_browser_tool(None)
            button.remove_css_class("suggested-action")
            self._refresh_coordinate_picker_button()
            refresh_viewport = getattr(
                self, "_refresh_browser_viewport_button", None)
            if callable(refresh_viewport):
                refresh_viewport()
            self.log_browser_message("Coordinate picker deactivated")
            self.inject_coordinate_picker_script(enable=False)
            return
        self._set_active_browser_tool(BROWSER_TOOL_COORDINATE_PICKER)
        force_fixed = getattr(self, "_force_fixed_browser_viewport", None)
        if callable(force_fixed):
            force_fixed("coordinate picking")
        button.add_css_class("suggested-action")
        self._refresh_coordinate_picker_button()
        refresh_viewport = getattr(
            self, "_refresh_browser_viewport_button", None)
        if callable(refresh_viewport):
            refresh_viewport()
        axis = self._current_coordinate_picker_axis()
        message = (f"Coordinate picker active ({axis}): Click the page "
                   f"to copy the {axis} coordinate")
        toast = Adw.Toast.new(message)
        self.toast_overlay.add_toast(toast)
        self.log_browser_message(message)
        self.inject_coordinate_picker_script(enable=True)

    def on_coordinate_received(self, content_manager, result):
        try:
            if getattr(self, "_shutting_down", False):
                return
            if not self.coordinate_picker_active:
                return
            raw = _script_result_text(result)
            default_axis = self._current_coordinate_picker_axis()
            axis_switch = parse_coordinate_axis_payload(raw)
            if axis_switch is not None:
                if axis_switch != default_axis:
                    self._pick_coordinate_picker_axis(axis_switch)
                else:
                    self._refresh_coordinate_picker_button()
                return
            move = parse_coordinate_move_payload(raw, default_axis)
            if move is not None:
                move_x, move_y, _move_axis, width, height = move
                update_overlay = getattr(
                    self, "_update_coordinate_picker_overlay_point", None)
                if callable(update_overlay):
                    update_overlay(
                        move_x, move_y, default_axis, width, height)
                return
            payload = parse_coordinate_pick_payload(raw, default_axis)
            if payload is None:
                return
            x, y, _payload_axis, frame_path = payload
            # The native selection is authoritative: a page may not have
            # received the latest axis update before the click was posted.
            axis = self._current_coordinate_picker_axis()
            value = y if axis == "Y" else x

            display = Gdk.Display.get_default()
            if display is not None:
                clipboard = display.get_clipboard()
                clipboard.set(str(value))

            self._set_active_browser_tool(None)
            picker_btn = getattr(self, "coordinate_picker_btn", None)
            if picker_btn is not None:
                picker_btn.remove_css_class("suggested-action")
            self.inject_coordinate_picker_script(enable=False)

            frame_note = format_frame_path(frame_path)
            suffix = f" (frame {frame_note})" if frame_note else ""
            self.log_browser_message(
                f"Coordinate picker [{axis}]{suffix}: {value}")

            if frame_note:
                toast_text = (f"Copied {axis} coordinate from frame "
                              f"{frame_note} to clipboard: {value}")
            else:
                toast_text = (
                    f"Copied {axis} coordinate to clipboard: {value}")
            toast = Adw.Toast.new(toast_text)
            self.toast_overlay.add_toast(toast)
        except Exception as e:
            print(f"Error handling coordinate: {e}")

    def _mark_tab_event_from_code(self):
        """Suppress the next selection signal caused by our own tab code."""
        self._tab_event_from_code = True
        if not getattr(self, "_tab_event_clear_scheduled", False):
            self._tab_event_clear_scheduled = True
            GLib.idle_add(self._clear_tab_event_from_code)

    def _clear_tab_event_from_code(self):
        self._tab_event_from_code = False
        self._tab_event_clear_scheduled = False
        return False

    def _can_record_tab_action(self):
        """True when a native tab operation came from the user while recording."""
        return (self.is_recording
                and not getattr(self, "is_running", False)
                and not getattr(self, "_recreating_browser_tabs", False)
                and not getattr(self, "_switching_builtin_profile", False)
                and not getattr(self, "_ws_ai_tab_action", False)
                and not getattr(self, "_shutting_down", False)
                and not self.edits_locked())

    def _record_tab_action(self, action_obj, message):
        if not self._can_record_tab_action():
            return False
        try:
            return self._append_recorded_action(action_obj, message)
        except Exception as exc:
            # A recording failure must never block opening or closing a tab.
            print(f"Could not record tab action: {exc}")
            return False
