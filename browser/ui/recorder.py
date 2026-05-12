# -*- coding: utf-8 -*-
"""Recording page events into actions, and the eyedropper selectors."""

import json

from gi.repository import Gtk, Adw, GLib, Gdk


class BrowserRecorderMixin:
    RECORDER_JS = r"""
    window.__recorderBy = '__METHOD__';
    if (!window.__webstudioRecorderInjected) {
        window.__webstudioRecorderInjected = true;

        var getLocator = function(node, method) {
            if (!node || node.nodeType !== 1) return '';
            if (method === 'ID' && node.id) return node.id;
            if (method === 'Class Name' && node.className) return String(node.className).split(' ')[0];
            if (method === 'Name' && node.name) return node.name;
            if (method === 'Tag Name') return node.tagName.toLowerCase();
            if (method === 'CSS Selector') {
                if (node.id) return '#' + node.id;
                var cssPath = node.tagName.toLowerCase();
                if (node.className && typeof node.className === 'string') {
                    var cls = node.className.trim().replace(/\s+/g, '.');
                    if (cls) cssPath += '.' + cls;
                }
                return cssPath;
            }
            if (node.id !== '') return '//*[@id="' + node.id + '"]';
            if (node === document.body) return '/html/body';
            var siblings = node.parentNode ? node.parentNode.childNodes : [];
            var sameTagCount = 0, sameTagIndex = 1;
            var tagName = node.tagName.toLowerCase();
            for (var j = 0; j < siblings.length; j++) {
                var sibling = siblings[j];
                if (sibling.nodeType === 1 && sibling.tagName.toLowerCase() === tagName) {
                    sameTagCount++;
                    if (sibling === node) sameTagIndex = sameTagCount;
                }
            }
            var path = getLocator(node.parentNode, 'XPath') + '/' + tagName;
            return sameTagCount > 1 ? path + '[' + sameTagIndex + ']' : path;
        };

        var post = function(payload) {
            window.webkit.messageHandlers.recorderHandler.postMessage(JSON.stringify(payload));
        };

        // Typing is recorded once per field (when it is committed), not once per keystroke.
        var pending = null;
        var flushPending = function() {
            if (!pending) return;
            var t = pending; pending = null;
            var loc = getLocator(t, window.__recorderBy);
            if (loc) post({type: 'type', by: window.__recorderBy, selector: loc, value: t.value || ''});
        };
        window.__recorderFlush = flushPending;

        var isToggle = function(t) { return t.type === 'checkbox' || t.type === 'radio'; };

        document.addEventListener('input', function(e) {
            if (!window.__recorderActive) return;
            var t = e.target;
            if (t.tagName.toLowerCase() === 'select' || isToggle(t)) return;
            if (pending && pending !== t) flushPending();
            pending = t;
        }, true);

        document.addEventListener('change', function(e) {
            if (!window.__recorderActive) return;
            var t = e.target;
            var loc = getLocator(t, window.__recorderBy);
            if (!loc) return;
            if (t.tagName.toLowerCase() === 'select') {
                flushPending();
                post({type: 'select', by: window.__recorderBy, selector: loc, value: t.value || ''});
            } else if (isToggle(t)) {
                if (t.checked) post({type: 'check', by: window.__recorderBy, selector: loc});
            } else if (pending === t) {
                flushPending();
            }
        }, true);

        document.addEventListener('mousedown', function(e) {
            if (!window.__recorderActive) return;
            flushPending();
            var loc = getLocator(e.target, window.__recorderBy);
            if (!loc) return;
            post({type: 'click', by: window.__recorderBy, selector: loc});
        }, true);

        document.addEventListener('keydown', function(e) {
            if (!window.__recorderActive) return;
            if (['Enter', 'Tab', 'Escape'].indexOf(e.key) === -1) return;
            flushPending();   // keep "type" before the key press that submits it
            var loc = getLocator(e.target, window.__recorderBy);
            if (!loc) return;
            post({type: 'keypress', by: window.__recorderBy, selector: loc, key: e.key.toUpperCase()});
        }, true);

        // "Scroll by Pixels" replays an offset, so record the distance moved, not the position.
        var lastX = window.scrollX, lastY = window.scrollY, scrollTimer = null;
        window.addEventListener('scroll', function() {
            if (!window.__recorderActive) return;
            clearTimeout(scrollTimer);
            scrollTimer = setTimeout(function() {
                flushPending();
                var dx = Math.round(window.scrollX - lastX), dy = Math.round(window.scrollY - lastY);
                lastX = window.scrollX; lastY = window.scrollY;
                if (dx || dy) post({type: 'scroll', dx: dx, dy: dy});
            }, 250);
        }, true);
    }
    window.__recorderActive = true;
    """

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
            self.inject_recorder_script(enable=True)
        else:
            button.remove_css_class("destructive-action")
            button.set_label("Record Actions")
            self.log_browser_message("Browser recording stopped")
            toast = Adw.Toast.new("Browser recording stopped")
            self.toast_overlay.add_toast(toast)
            self.inject_recorder_script(enable=False)

    def inject_recorder_script(self, enable, web_view=None):
        web_view = web_view or getattr(self, "web_view", None)
        if web_view is None:
            return

        if enable:
            method = self.webdriver_config.get("default_selector", "XPath")
            js_code = self.RECORDER_JS.replace("__METHOD__", method)
        else:
            js_code = "if (window.__recorderFlush) window.__recorderFlush(); window.__recorderActive = false;"

        web_view.evaluate_javascript(js_code, -1, None, None, None, None, None)

    def _append_recorded_action(self, action_obj, message):
        """Append one recorder action with its own undo snapshot and save."""
        self.push_undo_state()
        self.actions.append(action_obj)
        self.log_browser_message(message)
        self.rebuild_list_box()
        self.main_stack.set_visible_child_name("list")
        self.save_app_state()
        return True

    def on_recorded_event_received(self, content_manager, result):
        try:
            # Recorder events mutate the action list; a locked project must not
            # absorb them even if recording was started before locking.
            if self.refuse_edit():
                return

            res_str = ""
            if hasattr(result, "to_string"):
                res_str = result.to_string()
            elif hasattr(result, "get_string"):
                res_str = result.get_string()
            else:
                res_str = str(result)

            data = json.loads(res_str)
            ev_type = data.get("type")
            by_method = data.get("by", "XPath")
            selector = data.get("selector", "")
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
                self._append_recorded_action(action_obj, message)
        except Exception as e:
            print(f"Error handling recorded event: {e}")

    def on_eyedropper_clicked(self, button):
        self.eyedropper_active = not self.eyedropper_active
        if self.eyedropper_active:
            button.add_css_class("suggested-action")
            toast = Adw.Toast.new("Eyedropper active: Click any element in the browser")
            self.toast_overlay.add_toast(toast)
            self.log_browser_message("Eyedropper active: Click any element in the browser")
            self.inject_eyedropper_script(enable=True)
        else:
            button.remove_css_class("suggested-action")
            toast = Adw.Toast.new("Eyedropper deactivated")
            self.toast_overlay.add_toast(toast)
            self.log_browser_message("Eyedropper deactivated")
            self.inject_eyedropper_script(enable=False)

    def inject_eyedropper_script(self, enable, web_view=None):
        web_view = web_view or getattr(self, "web_view", None)
        if web_view is None:
            return

        method = self.webdriver_config.get("default_selector", "XPath")

        if enable:
            js_code = f"""
            if (!window.__webstudioEyedropperInjected) {{
                window.__webstudioEyedropperInjected = true;
                
                let style = document.createElement('style');
                style.id = '__webstudio_style';
                style.innerHTML = `
                    .webstudio-highlight {{
                        outline: 3px solid #3584e4 !important;
                        background-color: rgba(53, 132, 228, 0.2) !important;
                        cursor: crosshair !important;
                    }}
                `;
                document.head.appendChild(style);

                document.addEventListener('mouseover', function(e) {{
                    if (!window.__eyedropperEnabled) return;
                    e.stopPropagation();
                    if (window.__lastHovered) window.__lastHovered.classList.remove('webstudio-highlight');
                    window.__lastHovered = e.target;
                    e.target.classList.add('webstudio-highlight');
                }}, true);

                document.addEventListener('mouseout', function(e) {{
                    if (!window.__eyedropperEnabled) return;
                    e.stopPropagation();
                    if (e.target) e.target.classList.remove('webstudio-highlight');
                }}, true);

                document.addEventListener('click', function(e) {{
                    if (!window.__eyedropperEnabled) return;
                    e.preventDefault();
                    e.stopPropagation();
                    
                    let el = e.target;
                    el.classList.remove('webstudio-highlight');
                    
                    function getLocator(node, method) {{
                        if (method === 'ID' && node.id) return node.id;
                        if (method === 'Class Name' && node.className) return node.className.split(' ')[0];
                        if (method === 'Name' && node.name) return node.name;
                        if (method === 'Tag Name') return node.tagName.toLowerCase();
                        if (method === 'CSS Selector') {{
                            if (node.id) return '#' + node.id;
                            let path = node.tagName.toLowerCase();
                            if (node.className) {{
                                let cls = node.className.trim().replace(/\\s+/g, '.');
                                if (cls) path += '.' + cls;
                            }}
                            return path;
                        }}
                        if (node.id !== '') {{
                            return '//*[@id="' + node.id + '"]';
                        }}
                        if (node === document.body) {{
                            return '/html/body';
                        }}
                        let siblings = node.parentNode ? node.parentNode.childNodes : [];
                        for (let i = 0; i < siblings.length; i++) {{
                            let sibling = siblings[i];
                            if (sibling === node) {{
                                let tagName = node.tagName.toLowerCase();
                                let path = getLocator(node.parentNode, 'XPath') + '/' + tagName;
                                let sameTagCount = 0;
                                let sameTagIndex = 1;
                                for (let j = 0; j < siblings.length; j++) {{
                                    if (siblings[j].nodeType === 1 && siblings[j].tagName.toLowerCase() === tagName) {{
                                        sameTagCount++;
                                        if (siblings[j] === node) sameTagIndex = sameTagCount;
                                    }}
                                }}
                                return sameTagCount > 1 ? path + '[' + sameTagIndex + ']' : path;
                            }}
                        }}
                        return '';
                    }}

                    let locator = getLocator(el, '{method}');
                    window.webkit.messageHandlers.xpathHandler.postMessage(locator);
                    window.__eyedropperEnabled = false;
                }}, true);
            }}
            window.__eyedropperEnabled = true;
            """
        else:
            js_code = """
            window.__eyedropperEnabled = false;
            if (window.__lastHovered) {
                window.__lastHovered.classList.remove('webstudio-highlight');
            }
            """
        
        web_view.evaluate_javascript(js_code, -1, None, None, None, None, None)

    def on_xpath_received(self, content_manager, result):
        try:
            xpath_str = ""
            if hasattr(result, "to_string"):
                xpath_str = result.to_string()
            elif hasattr(result, "get_string"):
                xpath_str = result.get_string()
            else:
                xpath_str = str(result)

            if xpath_str:
                display = Gdk.Display.get_default()
                clipboard = display.get_clipboard()
                clipboard.set(xpath_str)

                self.eyedropper_active = False
                self.eyedropper_btn.remove_css_class("suggested-action")
                self.inject_eyedropper_script(enable=False)

                method = self.webdriver_config.get("default_selector", "XPath")
                msg = f"Eyedropper [{method}]: {xpath_str}"
                self.log_browser_message(msg)

                toast = Adw.Toast.new(f"Copied {method} to clipboard: {xpath_str}")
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
