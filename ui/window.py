# -*- coding: utf-8 -*-
import os
import json
import time
import threading
import queue
import copy
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, GLib, Gdk, Gio, GObject

from webstudio.config import DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG, DEFAULT_STATE_FILE_PATH
from webstudio.state import save_app_state, load_app_state
from webstudio.browser.embedded import create_browser_sidebar_widget
from webstudio.ui.dialogs import WebDriverConfigDialog, ChildTypePickerDialog
from webstudio.actions.editor import AddActionDialog, EditActionDialog, AddOrEditVariableDialog
from webstudio.ui.actions_list import populate_action_level
from webstudio.ui.variables_list import populate_var_level

from webstudio.ui.window_runner import WindowRunnerMixin
from webstudio.ui.window_sidebar import WindowSidebarMixin
from webstudio.ui.window_actions import WindowActionsMixin

class MyAppWindow(Adw.ApplicationWindow, WindowRunnerMixin, WindowSidebarMixin, WindowActionsMixin):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.set_default_size(1250, 750)
        self.set_title("WebStudio")

        self.has_unsaved_changes = False
        self.connect("close-request", self.on_close_request)

        css_provider = Gtk.CssProvider()
        css_provider.load_from_data(b"""
            list row, list row:selected, list row:hover, list row:active,
            .boxed-list row, .boxed-list row:selected, .boxed-list row:hover, .boxed-list row:active {
                background-color: transparent;
                background-image: none;
                color: inherit;
            }
            
            .code-editor-frame {
                background-color: alpha(currentColor, 0.03);
                border: 1px solid alpha(currentColor, 0.12);
                border-radius: 8px;
                padding: 6px;
            }
            .code-editor-frame textview {
                background-color: transparent;
                font-family: monospace;
                font-size: 13px;
            }

            .chip-blue {
                background-color: alpha(@accent_color, 0.18);
                color: @accent_color;
                border: 1px solid alpha(@accent_color, 0.4);
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: bold;
                box-shadow: 0 1px 2px rgba(0,0,0,0.05);
            }
            .chip-green {
                background-color: alpha(@success_color, 0.18);
                color: @success_color;
                border: 1px solid alpha(@success_color, 0.4);
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: bold;
                box-shadow: 0 1px 2px rgba(0,0,0,0.05);
            }
            .chip-red {
                background-color: alpha(@error_color, 0.18);
                color: @error_color;
                border: 1px solid alpha(@error_color, 0.4);
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: bold;
                box-shadow: 0 1px 2px rgba(0,0,0,0.05);
            }
            .chip-yellow {
                background-color: alpha(@warning_color, 0.18);
                color: @warning_color;
                border: 1px solid alpha(@warning_color, 0.4);
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: bold;
                box-shadow: 0 1px 2px rgba(0,0,0,0.05);
            }
            .status-bar {
                background-color: rgba(0, 0, 0, 0.06);
                border-top: 1px solid rgba(0, 0, 0, 0.12);
                padding: 10px 16px;
                font-size: 12px;
            }
            .log-console {
                background-color: rgba(0, 0, 0, 0.04);
                border-top: 1px solid rgba(0, 0, 0, 0.1);
                padding: 0px;
                font-family: monospace;
            }
            .browser-sidebar {
                border-left: 1px solid rgba(0, 0, 0, 0.12);
                padding: 0px;
            }
            .variables-sidebar {
                border-right: 1px solid rgba(0, 0, 0, 0.12);
                padding: 6px;
            }
            .large-pill-btn {
                padding: 12px 28px;
                font-size: 15px;
                font-weight: bold;
                border-radius: 24px;
            }
        """)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.toast_overlay = Adw.ToastOverlay()
        self.set_content(self.toast_overlay)

        self.overlay_split_view = Adw.OverlaySplitView()
        self.overlay_split_view.set_sidebar_position(Gtk.PackType.END)
        self.overlay_split_view.set_min_sidebar_width(520)
        self.overlay_split_view.set_max_sidebar_width(1100)
        self.overlay_split_view.set_show_sidebar(False)
        self.overlay_split_view.connect("notify::show-sidebar", self.on_browser_sidebar_notify_show)
        self.toast_overlay.set_child(self.overlay_split_view)

        self.setup_browser_sidebar()

        main_split_view = Adw.OverlaySplitView()
        main_split_view.set_sidebar_position(Gtk.PackType.START)
        main_split_view.set_min_sidebar_width(320)
        main_split_view.set_max_sidebar_width(500)
        main_split_view.set_show_sidebar(False)
        main_split_view.connect("notify::show-sidebar", self.on_var_sidebar_notify_show)
        self.overlay_split_view.set_content(main_split_view)

        self.default_variables = DEFAULT_VARIABLES
        self.default_webdriver_config = DEFAULT_WEBDRIVER_CONFIG

        self.actions = []
        self.variables = dict(self.default_variables)
        self.runtime_variables = dict(self.variables)
        self.webdriver_config = dict(self.default_webdriver_config)
        self.collapsed_vars = set()
        self.var_filter_text = ""

        self.undo_stack = []
        self.redo_stack = []
        self.clipboard_action = None

        self.state_file_path = DEFAULT_STATE_FILE_PATH
        self.load_app_state()

        key_controller = Gtk.EventControllerKey.new()
        key_controller.connect("key-pressed", self.on_key_pressed)
        self.add_controller(key_controller)

        self.setup_variables_sidebar()
        main_split_view.set_sidebar(self.var_sidebar_toolbar)

        content_toolbar = Adw.ToolbarView()
        self.header_bar = Adw.HeaderBar()
        content_toolbar.add_top_bar(self.header_bar)

        self.var_sidebar_toggle_btn = Gtk.Button(icon_name="go-next-symbolic")
        self.var_sidebar_toggle_btn.set_tooltip_text("Toggle Variables Sidebar")
        self.var_sidebar_toggle_btn.connect("clicked", self.on_toggle_var_sidebar)
        self.header_bar.pack_start(self.var_sidebar_toggle_btn)

        self.projects_btn = Gtk.Button(label="Projects")
        self.projects_btn.set_icon_name("folder-open-symbolic")
        self.projects_btn.set_tooltip_text("Manage & Switch Projects")
        self.projects_btn.connect("clicked", self.on_projects_clicked)
        self.header_bar.pack_start(self.projects_btn)

        self.save_proj_btn = Gtk.Button(icon_name="media-floppy-symbolic")
        self.save_proj_btn.set_tooltip_text("Save Project to Disk")
        self.save_proj_btn.connect("clicked", self.on_save_project_clicked)
        self.header_bar.pack_start(self.save_proj_btn)

        menu = Gio.Menu()
        menu.append("Configuration & Settings", "win.open_webdriver_config")
        menu.append("Keyboard Shortcuts", "win.open_shortcuts")

        popover = Gtk.PopoverMenu.new_from_model(menu)
        self.menu_btn = Gtk.MenuButton()
        self.menu_btn.set_icon_name("open-menu-symbolic")
        self.menu_btn.set_popover(popover)
        self.header_bar.pack_start(self.menu_btn)

        action_cfg = Gio.SimpleAction.new("open_webdriver_config", None)
        action_cfg.connect("activate", lambda a, p: self.on_open_webdriver_config(None))
        self.add_action(action_cfg)

        action_sc = Gio.SimpleAction.new("open_shortcuts", None)
        action_sc.connect("activate", lambda a, p: self.open_shortcuts_dialog(None))
        self.add_action(action_sc)

        self.browser_sidebar_toggle_btn = Gtk.Button(icon_name="go-previous-symbolic")
        self.browser_sidebar_toggle_btn.set_tooltip_text("Toggle Embedded Browser Sidebar")
        self.browser_sidebar_toggle_btn.connect("clicked", self.on_toggle_browser_sidebar)
        self.header_bar.pack_end(self.browser_sidebar_toggle_btn)

        self.center_add_btn = Gtk.Button(label="Add Action")
        self.center_add_btn.set_tooltip_text("Add Action")
        self.center_add_btn.add_css_class("suggested-action")
        self.center_add_btn.add_css_class("large-pill-btn")
        self.center_add_btn.connect("clicked", self.on_open_add_dialog)

        self.center_projects_btn = Gtk.Button(label="Manage Projects")
        self.center_projects_btn.set_tooltip_text("Manage & Switch Projects")
        self.center_projects_btn.add_css_class("pill")
        self.center_projects_btn.add_css_class("large-pill-btn")
        self.center_projects_btn.connect("clicked", self.on_projects_clicked)

        center_buttons_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        center_buttons_box.set_halign(Gtk.Align.CENTER)
        center_buttons_box.set_valign(Gtk.Align.CENTER)
        center_buttons_box.append(self.center_add_btn)
        center_buttons_box.append(self.center_projects_btn)

        main_content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        clamp = Adw.Clamp(maximum_size=780)
        clamp.set_margin_top(12)
        clamp.set_margin_bottom(12)
        clamp.set_margin_start(16)
        clamp.set_margin_end(16)
        
        self.list_box = Gtk.ListBox()
        self.list_box.add_css_class("boxed-list")
        self.list_box.set_margin_top(12)
        self.list_box.set_margin_bottom(12)
        self.list_box.set_margin_start(8)
        self.list_box.set_margin_end(8)

        self.list_add_btn = Gtk.Button(icon_name="list-add-symbolic")
        self.list_add_btn.set_tooltip_text("Add Action")
        self.list_add_btn.add_css_class("suggested-action")
        self.list_add_btn.add_css_class("large-pill-btn")
        self.list_add_btn.set_halign(Gtk.Align.CENTER)
        self.list_add_btn.set_margin_top(16)
        self.list_add_btn.set_margin_bottom(16)
        self.list_add_btn.connect("clicked", self.on_open_add_dialog)

        self.list_container_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.list_container_box.append(self.list_box)
        self.list_container_box.append(self.list_add_btn)

        self.status_page = Adw.StatusPage(
            icon_name="face-smile-symbolic",
            title="No Actions Yet",
            description="Click below to start building your automation."
        )

        status_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        status_box.set_valign(Gtk.Align.CENTER)
        status_box.set_margin_top(40)
        status_box.set_margin_bottom(40)
        status_box.append(self.status_page)
        status_box.append(center_buttons_box)

        list_wrapper = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        list_wrapper.set_valign(Gtk.Align.START)
        list_wrapper.append(self.list_container_box)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_child(list_wrapper)
        scrolled.set_vexpand(True)
        
        self.main_stack = Gtk.Stack()
        self.main_stack.add_named(status_box, "empty")
        self.main_stack.add_named(scrolled, "list")

        if self.actions:
            self.main_stack.set_visible_child_name("list")
        else:
            self.main_stack.set_visible_child_name("empty")

        clamp.set_child(self.main_stack)
        main_content_box.append(clamp)

        self.log_buffer = Gtk.TextBuffer()
        self.log_text_view = Gtk.TextView(buffer=self.log_buffer)
        self.log_text_view.set_editable(False)
        self.log_text_view.set_monospace(True)
        self.log_text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)

        self.log_scrolled = Gtk.ScrolledWindow()
        self.log_scrolled.set_child(self.log_text_view)
        self.log_scrolled.set_size_request(-1, 160)
        self.log_scrolled.set_visible(False)
        self.log_scrolled.add_css_class("log-console")
        main_content_box.append(self.log_scrolled)

        self.status_bar_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.status_bar_box.add_css_class("status-bar")

        self.play_btn = Gtk.Button(label="Run Automation")
        self.play_btn.set_icon_name("media-playback-start-symbolic")
        self.play_btn.add_css_class("suggested-action")
        self.play_btn.add_css_class("pill")
        self.play_btn.connect("clicked", self.on_play_stop_clicked)
        self.status_bar_box.append(self.play_btn)

        self.pause_btn = Gtk.Button(icon_name="media-playback-pause-symbolic")
        self.pause_btn.set_tooltip_text("Pause/Resume Execution")
        self.pause_btn.set_sensitive(False)
        self.pause_btn.connect("clicked", self.on_pause_clicked)
        self.status_bar_box.append(self.pause_btn)

        self.status_label = Gtk.Label(label="Ready")
        self.status_label.set_halign(Gtk.Align.START)
        self.status_label.set_hexpand(True)
        self.status_label.set_ellipsize(3)
        self.status_label.set_single_line_mode(True)
        self.status_bar_box.append(self.status_label)

        self.expand_log_btn = Gtk.Button(label="Expand Log")
        self.expand_log_btn.add_css_class("flat")
        self.expand_log_btn.connect("clicked", self.on_expand_log_clicked)
        self.status_bar_box.append(self.expand_log_btn)

        main_content_box.append(self.status_bar_box)

        content_toolbar.set_content(main_content_box)
        main_split_view.set_content(content_toolbar)

        self.main_split_view = main_split_view
        self.active_parent_list = None
        self.last_focused_action = None
        self.detached_browser_window = None
        self.detached_var_window = None
        self.eyedropper_active = False
        self.is_recording = False
        
        self.is_running = False
        self.is_paused = False
        self.stop_requested = False
        self.pause_cond = threading.Condition()
        self.current_running_action = None
        self.ui_queue = queue.Queue()
        self.is_log_expanded = False
        
        self.rebuild_var_list()
        self.rebuild_list_box()

        GLib.timeout_add(50, self.process_ui_queue)

    def setup_browser_sidebar(self):
        self.sidebar_toolbar = Adw.ToolbarView()
        self.sidebar_header = Adw.HeaderBar()
        self.sidebar_header.set_title_widget(Gtk.Label(label="Browser"))
        self.sidebar_toolbar.add_top_bar(self.sidebar_header)

        self.browser_content_widget = create_browser_sidebar_widget(self)
        self.sidebar_toolbar.set_content(self.browser_content_widget)
        self.overlay_split_view.set_sidebar(self.sidebar_toolbar)

    def on_browser_expand_log_clicked(self, button):
        current_vis = self.browser_log_scrolled.get_visible()
        self.browser_log_scrolled.set_visible(not current_vis)
        if not current_vis:
            self.browser_expand_log_btn.set_label("Collapse Log")
        else:
            self.browser_expand_log_btn.set_label("Expand Log")

    def log_browser_message(self, msg):
        timestamp = time.strftime("[%H:%M:%S] ")
        full_line = timestamp + msg
        end_iter = self.browser_log_buffer.get_end_iter()
        self.browser_log_buffer.insert(end_iter, full_line + "\n")
        first_line = msg.splitlines()[0] if msg else ""
        self.browser_status_lbl.set_text(first_line)

    def on_record_clicked(self, button):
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

    def inject_recorder_script(self, enable):
        if not hasattr(self, "web_view"):
            return

        method = self.webdriver_config.get("default_selector", "XPath")

        if enable:
            js_code = f"""
            if (!window.__webstudioRecorderInjected) {{
                window.__webstudioRecorderInjected = true;

                function getLocator(node, method) {{
                    if (!node || node.nodeType !== 1) return '';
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
                    let sameTagCount = 0;
                    let sameTagIndex = 1;
                    let tagName = node.tagName.toLowerCase();
                    for (let j = 0; j < siblings.length; j++) {{
                        let sibling = siblings[j];
                        if (sibling.nodeType === 1 && sibling.tagName.toLowerCase() === tagName) {{
                            sameTagCount++;
                            if (sibling === node) sameTagIndex = sameTagCount;
                        }}
                    }}
                    let parentPath = getLocator(node.parentNode, 'XPath');
                    let path = parentPath + '/' + tagName;
                    return sameTagCount > 1 ? path + '[' + sameTagIndex + ']' : path;
                }}

                document.addEventListener('mousedown', function(e) {{
                    if (!window.__recorderActive) return;
                    let locator = getLocator(e.target, '{method}');
                    if (!locator) return;
                    window.webkit.messageHandlers.recorderHandler.postMessage(JSON.stringify({{
                        type: "click",
                        by: "{method}",
                        selector: locator
                    }}));
                }}, true);

                document.addEventListener('input', function(e) {{
                    if (!window.__recorderActive) return;
                    let target = e.target;
                    let locator = getLocator(target, '{method}');
                    if (!locator) return;

                    if (target.tagName.toLowerCase() === 'select') {{
                        window.webkit.messageHandlers.recorderHandler.postMessage(JSON.stringify({{
                            type: "select",
                            by: "{method}",
                            selector: locator,
                            value: target.value || ''
                        }}));
                    }} else if (target.type === 'checkbox' || target.type === 'radio') {{
                        if (target.checked) {{
                            window.webkit.messageHandlers.recorderHandler.postMessage(JSON.stringify({{
                                type: "check",
                                by: "{method}",
                                selector: locator
                            }}));
                        }}
                    }} else {{
                        window.webkit.messageHandlers.recorderHandler.postMessage(JSON.stringify({{
                            type: "type",
                            by: "{method}",
                            selector: locator,
                            value: target.value || ''
                        }}));
                    }}
                }}, true);

                document.addEventListener('keydown', function(e) {{
                    if (!window.__recorderActive) return;
                    if (['Enter', 'Tab', 'Escape'].includes(e.key)) {{
                        let target = e.target;
                        let locator = getLocator(target, '{method}');
                        if (!locator) return;
                        window.webkit.messageHandlers.recorderHandler.postMessage(JSON.stringify({{
                            type: "keypress",
                            by: "{method}",
                            selector: locator,
                            key: e.key.toUpperCase()
                        }}));
                    }}
                }}, true);

                let scrollTimer = null;
                window.addEventListener('scroll', function() {{
                    if (!window.__recorderActive) return;
                    clearTimeout(scrollTimer);
                    scrollTimer = setTimeout(function() {{
                        window.webkit.messageHandlers.recorderHandler.postMessage(JSON.stringify({{
                            type: "scroll",
                            x: window.scrollX,
                            y: window.scrollY
                        }}));
                    }}, 100);
                }}, true);
            }}
            window.__recorderActive = true;
            """
        else:
            js_code = "window.__recorderActive = false;"

        self.web_view.evaluate_javascript(js_code, -1, None, None, None, None, None)

    def on_recorded_event_received(self, content_manager, result):
        try:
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
            default_by = self.webdriver_config.get("default_selector", "XPath")

            self.push_undo_state()

            if ev_type == "click":
                action_obj = {
                    "name": "Press Element",
                    "by": by_method,
                    "selector": selector,
                    "src_by": default_by,
                    "src_selector": "",
                    "tgt_by": default_by,
                    "tgt_selector": "",
                    "extra": "",
                    "attr": "src",
                    "param": "",
                    "children": None,
                    "collapsed": False
                }
                self.actions.append(action_obj)
                self.log_browser_message(f"Recorded click on {selector}")

            elif ev_type == "type":
                val = data.get("value", "")
                action_obj = {
                    "name": "Type Text",
                    "by": by_method,
                    "selector": selector,
                    "src_by": default_by,
                    "src_selector": "",
                    "tgt_by": default_by,
                    "tgt_selector": "",
                    "extra": val,
                    "attr": "src",
                    "param": "",
                    "children": None,
                    "collapsed": False
                }
                self.actions.append(action_obj)
                self.log_browser_message(f"Recorded typing into {selector}")

            elif ev_type == "keypress":
                key_name = data.get("key", "ENTER")
                action_obj = {
                    "name": "Press Key",
                    "by": by_method,
                    "selector": selector,
                    "src_by": default_by,
                    "src_selector": "",
                    "tgt_by": default_by,
                    "tgt_selector": "",
                    "extra": key_name,
                    "attr": "src",
                    "param": "",
                    "children": None,
                    "collapsed": False
                }
                self.actions.append(action_obj)
                self.log_browser_message(f"Recorded key press ({key_name}) on {selector}")

            elif ev_type == "select":
                val = data.get("value", "")
                action_obj = {
                    "name": "Select Dropdown Option",
                    "by": by_method,
                    "selector": selector,
                    "src_by": default_by,
                    "src_selector": "",
                    "tgt_by": default_by,
                    "tgt_selector": "",
                    "extra": val,
                    "attr": "src",
                    "param": "",
                    "children": None,
                    "collapsed": False
                }
                self.actions.append(action_obj)
                self.log_browser_message(f"Recorded dropdown option selection on {selector}")

            elif ev_type == "check":
                action_obj = {
                    "name": "Check Box",
                    "by": by_method,
                    "selector": selector,
                    "src_by": default_by,
                    "src_selector": "",
                    "tgt_by": default_by,
                    "tgt_selector": "",
                    "extra": "",
                    "attr": "src",
                    "param": "",
                    "children": None,
                    "collapsed": False
                }
                self.actions.append(action_obj)
                self.log_browser_message(f"Recorded checkbox toggle on {selector}")

            elif ev_type == "scroll":
                sx = data.get("x", 0)
                sy = data.get("y", 0)
                action_obj = {
                    "name": "Scroll by Pixels",
                    "by": default_by,
                    "selector": "",
                    "src_by": default_by,
                    "src_selector": "",
                    "tgt_by": default_by,
                    "tgt_selector": "",
                    "extra": "",
                    "attr": "src",
                    "param": f"{sx}, {sy}",
                    "children": None,
                    "collapsed": False
                }
                self.actions.append(action_obj)
                self.log_browser_message(f"Recorded scroll to ({sx}, {sy})")

            self.rebuild_list_box()
            self.main_stack.set_visible_child_name("list")
            self.save_app_state()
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

    def inject_eyedropper_script(self, enable):
        if not hasattr(self, "web_view"):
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
        
        self.web_view.evaluate_javascript(js_code, -1, None, None, None, None, None)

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

    def on_browser_back(self, button):
        if hasattr(self, "web_view") and self.web_view.can_go_back():
            self.web_view.go_back()

    def on_browser_forward(self, button):
        if hasattr(self, "web_view") and self.web_view.can_go_forward():
            self.web_view.go_forward()

    def on_url_activated(self, entry):
        url = entry.get_text().strip()
        if url:
            if not url.startswith("http://") and not url.startswith("https://"):
                url = "https://" + url
            if hasattr(self, "web_view"):
                self.web_view.load_uri(url)
                
                if self.is_recording:
                    self.push_undo_state()
                    default_by = self.webdriver_config.get("default_selector", "XPath")
                    action_obj = {
                        "name": "Open URL",
                        "by": default_by,
                        "selector": "",
                        "src_by": default_by,
                        "src_selector": "",
                        "tgt_by": default_by,
                        "tgt_selector": "",
                        "extra": "",
                        "attr": "src",
                        "param": url,
                        "children": None,
                        "collapsed": False
                    }
                    self.actions.append(action_obj)
                    self.rebuild_list_box()
                    self.main_stack.set_visible_child_name("list")
                    self.save_app_state()

    def on_web_uri_changed(self, web_view, pspec):
        uri = web_view.get_uri()
        if uri:
            self.url_entry.set_text(uri)

    def on_web_load_changed(self, web_view, load_event):
        try:
            from gi.repository import WebKit
            if load_event == WebKit.LoadEvent.STARTED:
                self.browser_status_lbl.set_text("Loading page...")
            elif load_event == WebKit.LoadEvent.COMMISSIONED:
                pass
            elif load_event == WebKit.LoadEvent.FINISHED:
                self.browser_status_lbl.set_text("Page load complete")
                if self.is_recording:
                    self.inject_recorder_script(enable=True)
                if self.eyedropper_active:
                    self.inject_eyedropper_script(enable=True)
        except Exception as e:
            print(f"Error handling load-changed: {e}")

    def log_message(self, msg):
        timestamp = time.strftime("[%H:%M:%S] ")
        full_line = timestamp + msg
        self.ui_queue.put(("log_append", full_line))

    def on_expand_log_clicked(self, button):
        current_vis = self.log_scrolled.get_visible()
        self.log_scrolled.set_visible(not current_vis)
        if not current_vis:
            self.expand_log_btn.set_label("Collapse Log")
        else:
            self.expand_log_btn.set_label("Expand Log")

    def save_app_state(self):
        save_app_state(self.state_file_path, self.actions, self.variables, self.webdriver_config)
        self.has_unsaved_changes = False

    def load_app_state(self):
        self.actions, self.variables, self.webdriver_config = load_app_state(
            self.state_file_path, self.default_variables, self.default_webdriver_config
        )
        self.runtime_variables = dict(self.variables)
        self.has_unsaved_changes = False

    def on_close_request(self, window):
        if self.has_unsaved_changes:
            dialog = Adw.MessageDialog(
                transient_for=self,
                heading="Unsaved Changes",
                body="You have unsaved changes in your project. Do you want to save before quitting?"
            )
            dialog.add_response("cancel", "Cancel")
            dialog.add_response("discard", "Discard")
            dialog.add_response("save", "Save")
            dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
            dialog.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)

            def on_response(dlg, response_id):
                if response_id == "save":
                    self.save_app_state()
                    self.destroy()
                elif response_id == "discard":
                    self.has_unsaved_changes = False
                    self.destroy()

            dialog.connect("response", on_response)
            dialog.present()
            return True
        return False

    def rebuild_var_list(self):
        while child := self.var_list_box.get_first_child():
            self.var_list_box.remove(child)

        source_vars = self.runtime_variables if self.is_running else self.variables
        populate_var_level(self, source_vars, self.var_list_box, level=0, path_prefix="")

    def toggle_var_collapse(self, path):
        if path in self.collapsed_vars:
            self.collapsed_vars.remove(path)
        else:
            self.collapsed_vars.add(path)
        self.rebuild_var_list()

    def on_add_variable_clicked(self, button):
        if self.is_running:
            return
        t_idx = self.var_type_dropdown.get_selected()
        
        if t_idx in [5, 6]:
            dialog = Gtk.FileDialog.new()
            dialog.set_title("Select File" if t_idx == 5 else "Select Folder")

            def on_dialog_finished(dlg, res):
                try:
                    file_or_dir = dlg.open_finish(res) if t_idx == 5 else dlg.select_folder_finish(res)
                    if file_or_dir:
                        path = file_or_dir.get_path()
                        base_name = os.path.basename(path)
                        var_name = "".join(c if c.isalnum() else "_" for c in base_name).lower()
                        if not var_name or var_name[0].isdigit():
                            var_name = f"var_{var_name}"

                        self.push_undo_state()
                        self.variables[var_name] = path
                        self.runtime_variables = dict(self.variables)
                        self.rebuild_var_list()
                        self.save_app_state()

                        toast = Adw.Toast.new(f"Added variable '{var_name}'")
                        self.toast_overlay.add_toast(toast)
                except Exception as e:
                    print(f"Selection cancelled or failed: {e}")

            if t_idx == 5:
                dialog.open(self, None, on_dialog_finished)
            else:
                dialog.select_folder(self, None, on_dialog_finished)
            return

        def on_var_saved(old_name, new_name, new_val):
            self.push_undo_state()
            self.variables[new_name] = new_val
            self.runtime_variables = dict(self.variables)
            self.rebuild_var_list()
            self.save_app_state()

        dialog = AddOrEditVariableDialog(parent=self, var_type_idx=t_idx, var_name="", var_val=None, on_saved=on_var_saved)
        dialog.present()

    def open_add_child_variable_dialog(self, container):
        if self.is_running:
            return

        def on_type_chosen(t_idx):
            if t_idx in [5, 6]:
                dialog = Gtk.FileDialog.new()
                dialog.set_title("Select File" if t_idx == 5 else "Select Folder")

                def on_dialog_finished(dlg, res):
                    try:
                        file_or_dir = dlg.open_finish(res) if t_idx == 5 else dlg.select_folder_finish(res)
                        if file_or_dir:
                            path = file_or_dir.get_path()
                            self.push_undo_state()
                            if isinstance(container, dict):
                                base_name = os.path.basename(path)
                                key_name = "".join(c if c.isalnum() else "_" for c in base_name).lower()
                                if not key_name or key_name[0].isdigit():
                                    key_name = f"item_{key_name}"
                                container[key_name] = path
                            elif isinstance(container, list):
                                container.append(path)
                            self.runtime_variables = dict(self.variables)
                            self.rebuild_var_list()
                            self.save_app_state()
                    except Exception as e:
                        print(f"Child file/folder selection failed: {e}")

                if t_idx == 5:
                    dialog.open(self, None, on_dialog_finished)
                else:
                    dialog.select_folder(self, None, on_dialog_finished)
                return

            def on_child_saved(old_key, new_key, val):
                self.push_undo_state()
                if isinstance(container, dict):
                    if old_key is not None and old_key in container and old_key != new_key:
                        del container[old_key]
                    container[new_key] = val
                elif isinstance(container, list):
                    if isinstance(old_key, int) and 0 <= old_key < len(container):
                        container[old_key] = val
                    else:
                        container.append(val)
                self.runtime_variables = dict(self.variables)
                self.rebuild_var_list()
                self.save_app_state()

            default_val = [] if t_idx == 3 else ({} if t_idx == 4 else ("" if t_idx == 0 else (0 if t_idx == 1 else False)))
            dialog = AddOrEditVariableDialog(parent=self, var_type_idx=t_idx, var_name="", var_val=default_val, on_saved=on_child_saved, is_container_item=True)
            dialog.present()

        picker = ChildTypePickerDialog(parent=self, container=container, on_type_chosen=on_type_chosen)
        picker.present()

    def open_edit_variable_dialog(self, key, val, parent_container=None):
        if self.is_running:
            return
        
        target_container = parent_container if parent_container is not None else self.variables
        t_idx = 0
        if isinstance(val, bool):
            t_idx = 2
        elif isinstance(val, int) and not isinstance(val, bool):
            t_idx = 1
        elif isinstance(val, list):
            t_idx = 3
        elif isinstance(val, dict):
            t_idx = 4
        elif isinstance(val, str) and (os.path.isfile(val) or (os.path.exists(val) and not os.path.isdir(val))):
            t_idx = 5
        elif isinstance(val, str) and os.path.isdir(val):
            t_idx = 6
        else:
            t_idx = 0

        def on_var_saved(old_k, new_k, new_val):
            self.push_undo_state()
            if isinstance(target_container, dict):
                if old_k is not None and old_k in target_container and old_k != new_k:
                    del target_container[old_k]
                target_container[new_k] = new_val
            elif isinstance(target_container, list) and isinstance(old_k, int):
                target_container[old_k] = new_val

            self.runtime_variables = dict(self.variables)
            self.rebuild_var_list()
            self.save_app_state()

        is_container_item = parent_container is not None
        dialog = AddOrEditVariableDialog(parent=self, var_type_idx=t_idx, var_name=str(key), var_val=val, on_saved=on_var_saved, is_container_item=is_container_item)
        dialog.present()

    def delete_variable_item(self, container, key):
        if self.is_running:
            return
        self.push_undo_state()
        if isinstance(container, dict) and key in container:
            del container[key]
        elif isinstance(container, list) and isinstance(key, int) and 0 <= key < len(container):
            container.pop(key)
        self.runtime_variables = dict(self.variables)
        self.rebuild_var_list()
        self.save_app_state()

    def delete_variable(self, name):
        self.delete_variable_item(self.variables, name)

    def on_open_webdriver_config(self, button):
        if self.is_running:
            return
        dialog = WebDriverConfigDialog(
            parent=self, 
            config_dict=self.webdriver_config, 
            on_saved=self.save_app_state,
            on_reset=self.reset_app_data
        )
        dialog.present()

    def on_open_add_dialog(self, button):
        if self.is_running:
            return
        self.active_parent_list = self.actions
        dialog = AddActionDialog(parent=self, on_action_selected=lambda: None)
        dialog.present()

    def add_child_to_block(self, block_obj):
        if self.is_running:
            return
        self.active_parent_list = block_obj.setdefault("children", [])
        dialog = AddActionDialog(parent=self, on_action_selected=lambda: None)
        dialog.present()

    def on_new_action_configured(self, action_obj, is_new):
        self.push_undo_state()
        if is_new and self.active_parent_list is not None:
            self.active_parent_list.append(action_obj)

        self.rebuild_list_box()
        self.main_stack.set_visible_child_name("list")
        self.save_app_state()

    def remove_action(self, target_list, action_obj):
        if self.is_running:
            return
        self.push_undo_state()
        try:
            target_list.remove(action_obj)
        except ValueError:
            pass
        self.rebuild_list_box()
        self.save_app_state()
        if not self.actions:
            self.main_stack.set_visible_child_name("empty")

    def open_edit_dialog(self, action_obj):
        if self.is_running:
            return
        def on_saved_action(obj, is_new):
            self.push_undo_state()
            self.rebuild_list_box()
            self.save_app_state()
        dialog = EditActionDialog(parent=self, action_item=action_obj, on_saved=on_saved_action, is_new=False)
        dialog.present()

    def rebuild_list_box(self):
        while child := self.list_box.get_first_child():
            self.list_box.remove(child)

        populate_action_level(self, self.actions, self.list_box, level=0)

    def handle_drag_prepare(self, obj, lst):
        self.dragged_item = obj
        self.dragged_origin_list = lst
        value = GObject.Value(GObject.TYPE_PYOBJECT, obj)
        return Gdk.ContentProvider.new_for_value(value)

    def handle_drop_above(self, target_list, target_obj, value):
        if not self.dragged_item or self.dragged_item == target_obj:
            return False
        self.push_undo_state()
        try:
            self.dragged_origin_list.remove(self.dragged_item)
        except ValueError:
            pass
        try:
            idx = target_list.index(target_obj)
            target_list.insert(idx, self.dragged_item)
        except ValueError:
            target_list.append(self.dragged_item)
        self.rebuild_list_box()
        self.save_app_state()
        toast = Adw.Toast.new("Action moved successfully!")
        self.toast_overlay.add_toast(toast)
        return True

    def handle_drop_below(self, target_list, target_obj, value):
        if not self.dragged_item or self.dragged_item == target_obj:
            return False
        self.push_undo_state()
        try:
            self.dragged_origin_list.remove(self.dragged_item)
        except ValueError:
            pass
        try:
            idx = target_list.index(target_obj) + 1
            target_list.insert(idx, self.dragged_item)
        except ValueError:
            target_list.append(self.dragged_item)
        self.rebuild_list_box()
        self.save_app_state()
        toast = Adw.Toast.new("Action moved successfully!")
        self.toast_overlay.add_toast(toast)
        return True

    def handle_drop_center(self, target_obj, value):
        if not self.dragged_item or self.dragged_item == target_obj:
            return False
        self.push_undo_state()
        try:
            self.dragged_origin_list.remove(self.dragged_item)
        except ValueError:
            pass
        target_obj.setdefault("children", []).append(self.dragged_item)
        self.rebuild_list_box()
        self.save_app_state()
        toast = Adw.Toast.new("Action nested successfully!")
        self.toast_overlay.add_toast(toast)
        return True

    def toggle_collapse(self, action_obj):
        action_obj["collapsed"] = not action_obj.get("collapsed", False)
        self.rebuild_list_box()
        self.save_app_state()

    def set_app_interactive(self, interactive):
        self.list_add_btn.set_sensitive(interactive)
        self.menu_btn.set_sensitive(interactive)
        self.var_type_dropdown.set_sensitive(interactive)
        self.add_var_btn.set_sensitive(interactive)
        self.rebuild_var_list()
        self.rebuild_list_box()

    def reset_app_data(self):
        self.push_undo_state()
        self.actions = []
        self.variables = dict(self.default_variables)
        self.runtime_variables = dict(self.variables)
        self.webdriver_config = dict(self.default_webdriver_config)

        if os.path.exists(self.state_file_path):
            try:
                os.remove(self.state_file_path)
            except Exception as e:
                print(f"Error deleting state file: {e}")

        self.rebuild_var_list()
        self.rebuild_list_box()
        self.main_stack.set_visible_child_name("empty")

        toast = Adw.Toast.new("Application has been reset to defaults.")
        self.toast_overlay.add_toast(toast)

    def create_variables_content_widget(self):
        side_content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        side_content.add_css_class("variables-sidebar")
        side_content.set_margin_top(10)
        side_content.set_margin_bottom(10)
        side_content.set_margin_start(10)
        side_content.set_margin_end(10)

        add_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        
        self.var_type_dropdown = Gtk.DropDown.new(
            Gtk.StringList.new(["String", "Int", "Boolean", "List", "Dictionary", "File", "Folder"]), 
            None
        )
        self.var_type_dropdown.set_selected(0)
        self.var_type_dropdown.set_hexpand(True)
        
        self.add_var_btn = Gtk.Button(icon_name="list-add-symbolic")
        self.add_var_btn.set_tooltip_text("Add Variable")
        self.add_var_btn.add_css_class("suggested-action")
        self.add_var_btn.connect("clicked", self.on_add_variable_clicked)

        add_box.append(self.var_type_dropdown)
        add_box.append(self.add_var_btn)
        side_content.append(add_box)

        self.var_search_entry = Gtk.SearchEntry()
        self.var_search_entry.set_placeholder_text("Search variables...")
        self.var_search_entry.connect("search-changed", self.on_var_search_changed)
        side_content.append(self.var_search_entry)

        self.var_list_box = Gtk.ListBox()
        self.var_list_box.add_css_class("boxed-list")
        self.var_list_box.set_margin_top(6)
        self.var_list_box.set_margin_bottom(6)
        self.var_list_box.set_margin_start(4)
        self.var_list_box.set_margin_end(4)

        var_list_wrapper = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        var_list_wrapper.set_valign(Gtk.Align.START)
        var_list_wrapper.append(self.var_list_box)

        var_scrolled = Gtk.ScrolledWindow()
        var_scrolled.set_child(var_list_wrapper)
        var_scrolled.set_vexpand(True)
        side_content.append(var_scrolled)

        return side_content

    def on_var_search_changed(self, entry):
        self.var_filter_text = entry.get_text()
        self.rebuild_var_list()

    def setup_variables_sidebar(self):
        self.var_sidebar_toolbar = Adw.ToolbarView()
        self.var_sidebar_header = Adw.HeaderBar()
        self.var_sidebar_header.set_show_title(True)
        self.var_sidebar_header.set_title_widget(Gtk.Label(label="Variables"))

        self.var_reset_btn = Gtk.Button(icon_name="view-refresh-symbolic")
        self.var_reset_btn.set_tooltip_text("Reset runtime variables to initial state")
        self.var_reset_btn.connect("clicked", self.on_reset_runtime_variables)
        self.var_reset_btn.set_visible(False)
        self.var_sidebar_header.pack_start(self.var_reset_btn)

        self.var_detach_btn = Gtk.Button(icon_name="view-restore-symbolic")
        self.var_detach_btn.set_tooltip_text("Detach Variables Panel into Separate Window")
        self.var_detach_btn.connect("clicked", self.on_var_detach_toggle_clicked)
        self.var_sidebar_header.pack_end(self.var_detach_btn)

        self.var_sidebar_toolbar.add_top_bar(self.var_sidebar_header)

        self.var_content_widget = self.create_variables_content_widget()
        self.var_sidebar_toolbar.set_content(self.var_content_widget)

    def on_reset_runtime_variables(self, button):
        self.runtime_variables = dict(self.variables)
        self.rebuild_var_list()
        self.var_reset_btn.set_visible(False)
        toast = Adw.Toast.new("Runtime variables reset successfully.")
        self.toast_overlay.add_toast(toast)
