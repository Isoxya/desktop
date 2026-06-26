# -*- coding: utf-8 -*-
"""Recording page events into actions, and the eyedropper selectors."""

from gi.repository import Adw, GLib, Gdk

from webstudio.browser.ui import frame_scripts
from webstudio.browser.ui.recorder_actions import (
    format_frame_path, parse_eyedropper_payload, parse_recorded_event,
    wrap_action_with_frame,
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
            button.remove_css_class("destructive-action")
            button.set_label("Record Actions")
            self.log_browser_message("Browser recording stopped")
            toast = Adw.Toast.new("Browser recording stopped")
            self.toast_overlay.add_toast(toast)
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
        """Append a recorded action group with one undo snapshot and save."""
        action_objs = [action for action in action_objs if action]
        if not action_objs:
            return False
        self.push_undo_state()
        self.actions.extend(action_objs)
        self.log_browser_message(message)
        self.rebuild_list_box()
        self.main_stack.set_visible_child_name("list")
        self.save_app_state()
        return True

    def _append_recorded_action(self, action_obj, message):
        return self._append_recorded_actions([action_obj], message)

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

            if action_obj is not None:
                frame_note = format_frame_path(frame_path)
                if frame_note:
                    message = f"{message} in frame {frame_note}"
                self._append_recorded_actions(
                    wrap_action_with_frame(action_obj, frame_path), message)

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

            display = Gdk.Display.get_default()
            if display is not None:
                clipboard = display.get_clipboard()
                clipboard.set(xpath_str)

            self.eyedropper_active = False
            self.eyedropper_btn.remove_css_class("suggested-action")
            self.inject_eyedropper_script(enable=False)

            frame_note = format_frame_path(frame_path)
            suffix = f" (frame {frame_note})" if frame_note else ""
            msg = f"Eyedropper [{method}]{suffix}: {xpath_str}"
            self.log_browser_message(msg)

            if frame_note:
                toast_text = (f"Copied {method} from frame {frame_note} "
                              f"to clipboard: {xpath_str}")
            else:
                toast_text = f"Copied {method} to clipboard: {xpath_str}"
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
