# -*- coding: utf-8 -*-
"""Recording page events into actions, and the eyedropper selectors."""

import json
import time

from gi.repository import Adw, GLib, Gdk

from webstudio.browser.locator_probe import (
    LocatorProbeError, describe_probe, probe_locator,
)
from webstudio.browser.ui import frame_scripts
from webstudio.app.session import command_target
from webstudio.browser.ui.recorder_actions import (
    format_frame_path, parse_eyedropper_payload, parse_recorded_event,
    wrap_action_with_frame,
)
from webstudio.command_engine.batch import command_batch
from webstudio.command_engine.builders import action_command


# A short quiet period lets a click, the following typing, and a key press
# land in one command batch and one undo step.  Longer than an idle callback,
# but far below the time a user notices while recording.
RECORD_BATCH_MS = 150
# A probe is only a hint beside the recorded action.  Do not let a slow page
# hold the recorder (and the main loop it pumps) for the full probe timeout.
RECORDER_PROBE_TIMEOUT = 0.5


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
    def on_record_clicked(self, button):
        # Recording appends actions to the project, so it is an edit too.
        if not self.is_recording and self.refuse_edit():
            return
        self.is_recording = not self.is_recording
        if self.is_recording:
            button.add_css_class("destructive-action")
            button.set_label("Stop Recording")
            self.log_browser_message("Browser recording started")
            toast = Adw.Toast.new("Browser recording started")
            self.toast_overlay.add_toast(toast)
        else:
            self._flush_recorded_events()
            button.remove_css_class("destructive-action")
            button.set_label("Record Actions")
            self.log_browser_message("Browser recording stopped")
            toast = Adw.Toast.new("Browser recording stopped")
            self.toast_overlay.add_toast(toast)
        self._drag_source = None
        self.inject_recorder_script(enable=self.is_recording)

    def inject_recorder_script(self, enable, web_view=None):
        self.is_recording = bool(enable)
        self._apply_browser_capture_mode(web_view)

    def inject_eyedropper_script(self, enable, web_view=None):
        self.eyedropper_active = bool(enable)
        self._apply_browser_capture_mode(web_view)

    def _apply_browser_capture_mode(self, web_view=None):
        """Tell every frame in the active view whether capture is active."""
        self._send_browser_capture_mode(
            web_view or getattr(self, "web_view", None),
            bool(getattr(self, "is_recording", False)),
            bool(getattr(self, "eyedropper_active", False)),
        )

    def _send_browser_capture_mode(self, web_view, recorder, eyedropper,
                                   flush=True):
        """Send one explicit mode to a view, used to silence old tabs."""
        if web_view is None or not hasattr(web_view, "evaluate_javascript"):
            return
        config = getattr(self, "webdriver_config", None) or {}
        method = config.get("default_selector", "XPath")
        js_code = frame_scripts.apply_mode_js(
            recorder, eyedropper, method, flush=flush)
        try:
            web_view.evaluate_javascript(js_code, -1, None, None, None, None, None)
        except Exception as exc:
            print(f"Could not update browser recording mode: {exc}")

    def _append_recorded_actions(self, action_objs, message):
        """Record actions through the command engine, respecting ignore filters.

        Each action is added via ``actions\\add`` so the command engine handles
        validation, undo state, and change notification.  Action types listed
        in ``recorder_ignore_actions`` are skipped.
        """
        action_objs = [action for action in action_objs if action]
        if not action_objs:
            return False

        # Filter out ignored action types.
        ignored = set()
        config = getattr(self, "webdriver_config", None) or {}
        raw = config.get("recorder_ignore_actions")
        if raw:
            try:
                ignored = set(json.loads(str(raw)))
            except (TypeError, ValueError):
                ignored = set(
                    item.strip()
                    for item in str(raw).split(",") if item.strip())

        filtered = [
            action for action in action_objs
            if str(action.get("name", "")) not in ignored]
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
            is_flush = data.get("type") == "type" and bool(data.get("flush"))
            if not getattr(self, "is_recording", False) and not is_flush:
                return
            if getattr(self, "eyedropper_active", False):
                return
            if self.refuse_edit():
                return

            ev_type = data.get("type")
            by_method = data.get("by", "XPath")
            selector = data.get("selector", "")
            frame_path = data.get("frame_path") or []
            action_obj = None
            message = None

            if ev_type == "click":
                action_obj = {
                    "name": "Press_Element",
                    "locator_strategy": by_method,
                    "locator_value": selector,
                    "children": None,
                    "collapsed": False
                }
                message = f"Recorded click on {selector}"

            elif ev_type == "type":
                val = data.get("value", "")
                action_obj = {
                    "name": "Type_Text",
                    "locator_strategy": by_method,
                    "locator_value": selector,
                    "text": val,
                    "children": None,
                    "collapsed": False
                }
                message = f"Recorded typing into {selector}"

            elif ev_type == "keypress":
                key_name = data.get("key", "ENTER")
                action_obj = {
                    "name": "Press_Key",
                    "locator_strategy": by_method,
                    "locator_value": selector,
                    "key": key_name,
                    "children": None,
                    "collapsed": False
                }
                message = f"Recorded key press ({key_name}) on {selector}"

            elif ev_type == "select":
                val = data.get("value", "")
                action_obj = {
                    "name": "Select_Dropdown_Option",
                    "locator_strategy": by_method,
                    "locator_value": selector,
                    "option": val,
                    "children": None,
                    "collapsed": False
                }
                message = f"Recorded dropdown option selection on {selector}"

            elif ev_type == "check":
                action_obj = {
                    "name": "Check_Box",
                    "locator_strategy": by_method,
                    "locator_value": selector,
                    "children": None,
                    "collapsed": False
                }
                message = f"Recorded checkbox toggle on {selector}"

            elif ev_type == "scroll":
                sx = int(data.get("dx", 0))
                sy = int(data.get("dy", 0))
                if not (sx or sy):
                    return
                action_obj = {
                    "name": "Scroll_by_Pixels",
                    "offset": f"{sx}, {sy}",
                    "children": None,
                    "collapsed": False
                }
                message = f"Recorded scroll by ({sx}, {sy})"

            elif ev_type == "dblclick":
                action_obj = {
                    "name": "Double_Click_Element",
                    "locator_strategy": by_method,
                    "locator_value": selector,
                    "children": None,
                    "collapsed": False
                }
                message = f"Recorded double-click on {selector}"

            elif ev_type == "contextmenu":
                action_obj = {
                    "name": "Right_Click_Element",
                    "locator_strategy": by_method,
                    "locator_value": selector,
                    "children": None,
                    "collapsed": False
                }
                message = f"Recorded right-click on {selector}"

            elif ev_type == "hover":
                action_obj = {
                    "name": "Hover_Over_Element",
                    "locator_strategy": by_method,
                    "locator_value": selector,
                    "children": None,
                    "collapsed": False
                }
                message = f"Recorded hover over {selector}"

            elif ev_type == "dragstart":
                # Remember the drag source; the matching ``drop`` event
                # completes the drag-and-drop action.
                self._drag_source = {
                    "locator": selector,
                    "strategy": by_method,
                    "frame_path": frame_path,
                }
                return

            elif ev_type == "drop":
                source = getattr(self, "_drag_source", None)
                if source:
                    action_obj = {
                        "name": "Drag_and_Drop_Element",
                        "source_strategy": source["strategy"],
                        "source_value": source["locator"],
                        "target_strategy": by_method,
                        "target_value": selector,
                        "children": None,
                        "collapsed": False
                    }
                    message = (f"Recorded drag from {source['locator']} "
                               f"to {selector}")
                self._drag_source = None

            elif ev_type == "fileinput":
                action_obj = {
                    "name": "Upload_File",
                    "locator_strategy": by_method,
                    "locator_value": selector,
                    "file": "@upload_file",
                    "children": None,
                    "collapsed": False
                }
                message = f"Recorded file input on {selector}"

            if action_obj is not None:
                frame_note = format_frame_path(frame_path)
                if frame_note:
                    message = f"{message} in frame {frame_note}"
                match_desc = _locator_match_description(self, by_method, selector)
                if match_desc:
                    message = f"{message} ({match_desc})"
                self._queue_recorded_action(
                    wrap_action_with_frame(action_obj, frame_path), message)
                if is_flush:
                    self._flush_recorded_events()

        except Exception as e:
            print(f"Error handling recorded event: {e}")

    def on_eyedropper_clicked(self, button):
        self.eyedropper_active = not self.eyedropper_active
        if self.eyedropper_active:
            button.add_css_class("suggested-action")
            toast = Adw.Toast.new("Eyedropper active: Click any element in the browser")
            self.toast_overlay.add_toast(toast)
            self.log_browser_message("Eyedropper active: Click any element in the browser")
        else:
            button.remove_css_class("suggested-action")
            toast = Adw.Toast.new("Eyedropper deactivated")
            self.toast_overlay.add_toast(toast)
            self.log_browser_message("Eyedropper deactivated")
        self.inject_eyedropper_script(enable=self.eyedropper_active)

    def on_xpath_received(self, content_manager, result):
        try:
            if getattr(self, "_shutting_down", False):
                return
            if not getattr(self, "eyedropper_active", False):
                return
            config = getattr(self, "webdriver_config", None) or {}
            default_method = config.get("default_selector", "XPath")
            xpath_str, method, frame_path = parse_eyedropper_payload(
                _script_result_text(result), default_method)
            if not xpath_str:
                return

            match_desc = _locator_match_description(self, method, xpath_str)

            display = Gdk.Display.get_default()
            if display is not None:
                clipboard = display.get_clipboard()
                clipboard.set(xpath_str)

            self.eyedropper_active = False
            self.eyedropper_btn.remove_css_class("suggested-action")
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
        return (getattr(self, "is_recording", False)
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
