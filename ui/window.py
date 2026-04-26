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

from webstudio.config import (
    DEFAULT_VARIABLES,
    DEFAULT_WEBDRIVER_CONFIG,
    DEFAULT_STATE_FILE_PATH,
    load_app_settings,
    save_app_settings,
    load_ai_settings,
    save_ai_settings,
)
from webstudio.state import (
    save_app_state as write_state_file,
    load_app_state as read_state_file,
    backup_state_file,
    StateLoadError,
)
from webstudio import command_handlers
from webstudio import commands
from webstudio import variables as variable_module
from webstudio.browser.embedded import create_browser_sidebar_widget
from webstudio.ui.ai_panel import AIPanelMixin
from webstudio.ui.dialogs import (
    ChildTypePickerDialog,
    SettingsWindow,
    _is_safe_project_name,
)
from webstudio.actions.editor import AddActionDialog, EditActionDialog, AddOrEditVariableDialog
from webstudio.ui.actions_list import populate_action_level
from webstudio.ui.variables_list import populate_var_level
from webstudio.ui.animation import flash, scroll_child_into_view
from webstudio.utils.helpers import ensure_action_ids

from webstudio.ui.window_runner import WindowRunnerMixin
from webstudio.ui.window_sidebar import WindowSidebarMixin
from webstudio.ui.window_actions import WindowActionsMixin
from webstudio.ui.command_palette import CommandPaletteMixin

class MyAppWindow(Adw.ApplicationWindow, WindowRunnerMixin, WindowSidebarMixin, WindowActionsMixin, AIPanelMixin, CommandPaletteMixin):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # The window never gets narrower than the actions editor needs, and it
        # opens wide enough for the actions and the browser side by side.
        self.set_default_size(self.ACTIONS_MIN_WIDTH + self.BROWSER_SIDEBAR_MIN_WIDTH, 750)
        self.set_size_request(self.ACTIONS_MIN_WIDTH, 400)

        self.set_title("WebStudio")

        self.has_unsaved_changes = False
        self.connect("close-request", self.on_close_request)

        # The AI conversation belongs to the project, so it is loaded and
        # saved with the rest of it.  It is set up before the panel is built
        # so the panel can show it right away.
        self.ai_chat = []

        css_provider = Gtk.CssProvider()
        css_provider.load_from_data(b"""
            list row, list row:selected, list row:hover, list row:active,
            .boxed-list row, .boxed-list row:selected, .boxed-list row:hover, .boxed-list row:active {
                background-color: transparent;
                background-image: none;
                color: inherit;
            }

            /* The Settings sidebar is a real navigation list, so it keeps the
               platform hover/selection treatment; the flat rule above must not
               win there.  GNOME Settings selects with a neutral grey pill and
               rounded corners, not the accent colour, so match that. */
            .navigation-sidebar row {
                border-radius: 9px;
            }
            .navigation-sidebar row:hover {
                background-color: alpha(currentColor, 0.08);
                color: inherit;
            }
            .navigation-sidebar row:selected {
                background-color: alpha(currentColor, 0.10);
                color: inherit;
            }
            .navigation-sidebar row:selected:hover {
                background-color: alpha(currentColor, 0.13);
                color: inherit;
            }

            /* The button that leaves an overlaying panel and returns to the
               actions editor.  A light shade sets it apart from the flat
               toolbar buttons around it, so it reads as the panel-level way
               out rather than another browser control. */
            .panel-exit {
                background-color: alpha(currentColor, 0.10);
                border-radius: 8px;
                min-width: 24px;
                min-height: 24px;
                padding: 3px;
            }
            .panel-exit:hover {
                background-color: alpha(currentColor, 0.16);
            }
            .panel-exit:active {
                background-color: alpha(currentColor, 0.22);
            }
            
            button.action-id {
                font-family: monospace;
                font-size: 11px;
                font-weight: bold;
                min-height: 0;
                min-width: 0;
                padding: 1px 7px;
                border-radius: 6px;
                color: @accent_color;
                background-color: alpha(@accent_color, 0.14);
            }
            button.action-id:hover { background-color: alpha(@accent_color, 0.24); }

            .code-editor-frame {
                background-color: alpha(currentColor, 0.03);
                border: 1px solid alpha(currentColor, 0.12);
                border-radius: 8px;
                padding: 6px;
            }            .code-editor-frame textview {
                background-color: transparent;
                font-family: monospace;
                font-size: 13px;
            }

            /* The AI chat.  It follows the look of a GNOME chat room: an
               avatar beside every message, the name of the sender in bold
               above the text, and the text itself plain and quiet. */
            .ai-chat {
                background-color: transparent;
                padding: 8px 0;
            }
            .ai-row {
                background-color: transparent;
                border: none;
            }
            .ai-row:hover {
                background-color: alpha(currentColor, 0.04);
            }
            .ai-time {
                font-size: 11px;
                opacity: 0.55;
            }
            .ai-text {
                font-size: 13px;
            }
            .ai-bubble {
                border-radius: 10px;
                padding: 6px 10px;
            }
            /* What the user wrote, and what the model answered: two
               bubbles, one on each side of the conversation. */
            .ai-bubble-mine {
                background-color: alpha(@accent_color, 0.22);
            }
            .ai-bubble-theirs {
                background-color: alpha(currentColor, 0.08);
            }
            /* A message that is still being written has no bubble yet. */
            .ai-bubble-empty {
                background-color: transparent;
                padding: 0;
            }
            /* The field a message is written again in.  While it is being
               written the bubble gives up its own frame. */
            .ai-bubble-editing {
                background-color: transparent;
                padding: 0;
            }
            .ai-editor {
                background-color: alpha(currentColor, 0.06);
                border: 1px solid alpha(@accent_color, 0.55);
                border-radius: 10px;
            }
            .ai-editor textview {
                background-color: transparent;
            }
            .ai-note {
                font-size: 12px;
                opacity: 0.65;
            }
            /* The ways out of a message: writing it again and taking it
               back sit together under one button, and the button is only
               there while the message is looked at. */
            .ai-more {
                background-color: transparent;
                border: none;
                box-shadow: none;
                padding: 2px;
                min-width: 24px;
                min-height: 24px;
                opacity: 0;
            }
            .ai-more-shown {
                opacity: 0.75;
            }
            .ai-row:hover .ai-more {
                opacity: 0.85;
            }
            .ai-more-shown:hover {
                opacity: 1;
                background-color: alpha(currentColor, 0.10);
            }
            .ai-delete, .ai-edit {
                background-color: transparent;
                border: none;
                box-shadow: none;
                padding: 2px;
                min-width: 24px;
                min-height: 24px;
                opacity: 0.45;
            }
            .ai-row:hover .ai-delete,
            .ai-row:hover .ai-edit {
                opacity: 0.85;
            }
            .ai-delete:hover,
            .ai-edit:hover {
                opacity: 1;
                background-color: alpha(currentColor, 0.10);
            }
            .ai-edit:disabled {
                opacity: 0.2;
            }

            /* The command palette: a panel that lies over the window with
               a field to write in.  The sheet under it takes the clicks
               that are not meant for the palette. */
            .command-sheet {
                background-color: alpha(black, 0.22);
            }
            .command-palette {
                background-color: @theme_bg_color;
                border: 1px solid alpha(currentColor, 0.14);
                border-radius: 12px;
                box-shadow: 0 2px 14px alpha(black, 0.28);
                padding: 6px;
            }
            .command-list {
                background-color: transparent;
            }
            .command-row {
                background-color: transparent;
                border: none;
                padding: 6px 8px;
            }
            .command-row:hover {
                background-color: alpha(currentColor, 0.06);
            }
            .command-row-run {
                background-color: alpha(@accent_color, 0.12);
                border-radius: 8px;
            }
            .command-syntax {
                font-size: 12px;
                font-family: monospace;
                opacity: 0.75;
            }
            .command-note {
                font-size: 13px;
                opacity: 0.6;
                padding: 10px 8px;
            }

            /* The composer is a quiet card at the foot of the panel.  The
               button that sends stands outside of it. */
            .composer-bar {
                padding: 4px;
                border-radius: 15px;
                background-color: alpha(currentColor, 0.05);
                border: 1px solid alpha(currentColor, 0.08);
            }
            /* The hint lies over the field: it wears the cursor of the
               field, so that where one writes, the cursor says so. */
            .composer-hint {
                background-color: transparent;
            }
            .composer-frame {
                background-color: transparent;
                border-radius: 10px;
            }
            .composer-frame textview {
                background-color: transparent;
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
            /* The schema-built action editor: a quiet description card at
               the top, and one large primary button that stays in reach at
               the bottom of the window. */
            .action-dialog-description {
                background-color: alpha(@accent_color, 0.08);
                border: 1px solid alpha(@accent_color, 0.22);
                border-radius: 12px;
                padding: 14px 16px;
            }
            .action-dialog-group {
                color: @accent_color;
                font-size: 11px;
                font-weight: bold;
            }
            .action-dialog-summary {
                font-size: 14px;
            }
            .action-dialog-warning {
                background-color: alpha(@warning_color, 0.12);
                border: 1px solid alpha(@warning_color, 0.38);
                border-radius: 10px;
                padding: 12px 14px;
            }
            .action-dialog-primary {
                min-height: 48px;
                padding: 0 24px;
                font-size: 15px;
                font-weight: bold;
                border-radius: 24px;
            }

            .large-pill-btn {
                padding: 12px 28px;
                font-size: 15px;
                font-weight: bold;
                border-radius: 24px;
            }

            /* ---------------- Motion design ---------------- */
            @keyframes ws-pulse {
                0%   { background-color: alpha(@accent_color, 0.12); box-shadow: 0 0 0 0 alpha(@accent_color, 0.00); }
                50%  { background-color: alpha(@accent_color, 0.34); box-shadow: 0 0 0 3px alpha(@accent_color, 0.16); }
                100% { background-color: alpha(@accent_color, 0.12); box-shadow: 0 0 0 0 alpha(@accent_color, 0.00); }
            }
            @keyframes ws-flash {
                0%   { opacity: 0.0; background-color: alpha(@accent_color, 0.32); }
                35%  { opacity: 1.0; background-color: alpha(@accent_color, 0.32); }
                100% { opacity: 1.0; background-color: transparent; }
            }
            @keyframes ws-soft-flash {
                0%   { background-color: alpha(@accent_color, 0.22); }
                100% { background-color: transparent; }
            }

            .action-row, .var-row {
                transition: background-color 160ms ease, box-shadow 160ms ease,
                            opacity 160ms ease, border-color 160ms ease;
                border-radius: 10px;
            }
            .action-row:hover {
                background-color: alpha(currentColor, 0.05);
            }
            list row.var-row:hover, .boxed-list row.var-row:hover {
                background-color: alpha(currentColor, 0.05);
            }
            .action-row.dragging, .var-row.dragging {
                opacity: 0.40;
            }
            .action-row:drop(active), .var-row:drop(active) {
                background-color: alpha(@accent_color, 0.18);
                box-shadow: inset 0 0 0 2px alpha(@accent_color, 0.65);
            }
            /* Variable rows carry the above/below lines themselves, so the
               boxed-list rows keep their direct-child styling.  The middle
               zone keeps the normal full-row highlight for nesting. */
            .var-row.drop-above {
                background-color: transparent;
                box-shadow: inset 0 3px 0 @accent_color;
            }
            .var-row.drop-under {
                background-color: transparent;
                box-shadow: inset 0 -3px 0 @accent_color;
            }
            .var-row.drop-inside {
                background-color: alpha(@accent_color, 0.18);
                box-shadow: inset 0 0 0 2px alpha(@accent_color, 0.65);
            }

            .running-action {
                animation: ws-pulse 1.25s ease-in-out infinite;
            }
            .ws-flash { animation: ws-flash 620ms ease-out 1; }
            .ws-soft-flash { animation: ws-soft-flash 640ms ease-out 1; }

            .drop-line {
                min-height: 6px;
                background-color: transparent;
                border-radius: 999px;
                transition: min-height 130ms ease, background-color 130ms ease;
            }
            .drop-line:drop(active) {
                min-height: 10px;
                background-color: @accent_color;
            }

            .drag-handle {
                opacity: 0.5;
                transition: opacity 160ms ease;
            }
            .action-row:hover .drag-handle,
            list row.var-row:hover .drag-handle {
                opacity: 1.0;
            }

            /* Variable nesting mirrors the accent-tinted nesting of the actions
               list.  Each level uses its own class so an outer provider never
               bleeds its border/tint onto deeper levels. */
            .var-nested { border-radius: 8px; }
            .var-nested-l1 { border-left: 4px solid alpha(@accent_color, 0.45); background-color: alpha(@accent_color, 0.05); }
            .var-nested-l2 { border-left: 5px solid alpha(@accent_color, 0.55); background-color: alpha(@accent_color, 0.09); }
            .var-nested-l3 { border-left: 6px solid alpha(@accent_color, 0.65); background-color: alpha(@accent_color, 0.13); }
            .var-nested-l4 { border-left: 7px solid alpha(@accent_color, 0.75); background-color: alpha(@accent_color, 0.17); }
            .var-nested-l5 { border-left: 7px solid alpha(@accent_color, 0.85); background-color: alpha(@accent_color, 0.21); }
            .var-nested-l6 { border-left: 7px solid alpha(@accent_color, 0.95); background-color: alpha(@accent_color, 0.25); }
        """)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.toast_overlay = Adw.ToastOverlay()
        # The window may not be resized thinner than the actions editor needs.
        # The request goes on the content, not the window: asking the window
        # itself for a minimum height makes libadwaita warn about a missing
        # height-request.
        self.toast_overlay.set_size_request(self.ACTIONS_MIN_WIDTH, -1)
        # The command palette lies over the whole window.
        self.window_overlay = Gtk.Overlay()
        self.window_overlay.set_child(self.toast_overlay)
        self.set_content(self.window_overlay)

        self.overlay_split_view = Adw.OverlaySplitView()
        self.overlay_split_view.set_sidebar_position(Gtk.PackType.END)
        self.overlay_split_view.set_min_sidebar_width(self.BROWSER_SIDEBAR_MIN_WIDTH)
        self.overlay_split_view.set_max_sidebar_width(self.BROWSER_SIDEBAR_MAX_WIDTH)
        self.overlay_split_view.set_sidebar_width_fraction(0.5)
        self.overlay_split_view.set_show_sidebar(False)
        self.overlay_split_view.connect("notify::show-sidebar", self.on_browser_sidebar_notify_show)
        self.toast_overlay.set_child(self.overlay_split_view)

        self.setup_browser_sidebar()

        main_split_view = Adw.OverlaySplitView()
        main_split_view.set_sidebar_position(Gtk.PackType.START)
        main_split_view.set_min_sidebar_width(self.VAR_SIDEBAR_MIN_WIDTH)
        main_split_view.set_max_sidebar_width(self.VAR_SIDEBAR_MAX_WIDTH)
        main_split_view.set_show_sidebar(False)
        main_split_view.connect("notify::show-sidebar", self.on_var_sidebar_notify_show)
        self.overlay_split_view.set_content(main_split_view)
        # Assigned here so the panel layout can tell the two split views
        # apart from the moment the layout starts listening to them.
        self.main_split_view = main_split_view

        # A collapsed split view *hides* its sidebar unless the sidebar is
        # pinned.  Pinning keeps the two decisions apart, and that is what
        # makes an overlay possible at all: `collapsed` says how a panel is
        # placed (beside the actions or on top of them) and `show-sidebar`
        # says whether it is there at all.
        self.overlay_split_view.set_pin_sidebar(True)
        main_split_view.set_pin_sidebar(True)

        # Which panels are open.  These only record what the user asked for;
        # `_apply_panel_layout` is the only thing that decides where they go.
        self._vars_shown = False
        self._vars_overlay_requested = False
        self._browser_shown = False
        self._applying_panel_layout = False
        self._setup_panel_layout(main_split_view)

        # Deep copies: the defaults contain nested lists/dicts, and a project
        # must never mutate the shared template (or another project).
        self.default_variables = variable_module.as_variable_lists(
            copy.deepcopy(DEFAULT_VARIABLES))
        # New projects start from the application-wide settings, not from
        # whatever the currently open project happens to use.
        self.default_webdriver_config = load_app_settings(DEFAULT_WEBDRIVER_CONFIG)
        # The AI settings are application-wide too: the provider and the model
        # every project sends its prompts to.
        self.ai_config = load_ai_settings()

        self.actions = []
        self.variables = copy.deepcopy(self.default_variables)
        self.runtime_variables = copy.deepcopy(self.variables)
        self.webdriver_config = copy.deepcopy(self.default_webdriver_config)
        self.collapsed_vars = set()
        self.var_filter_text = ""

        self.undo_stack = []
        self.redo_stack = []
        self.clipboard_action = None

        self.state_file_path = DEFAULT_STATE_FILE_PATH
        self._pending_load_error = None
        self._close_dialog_open = False
        self._save_error_path = None
        self._load_initial_state()
        # The conversation of the project is on screen before the window is.
        self.render_ai_chat()
        # The profile the browser panel currently runs on; a settings change
        # compares against it to know when the tabs must be rebuilt.
        self._applied_builtin_profile = self.builtin_profile_name()

        key_controller = Gtk.EventControllerKey.new()
        key_controller.connect("key-pressed", self.on_key_pressed)
        self.add_controller(key_controller)

        self.setup_variables_sidebar()
        main_split_view.set_sidebar(self.var_sidebar_toolbar)

        content_toolbar = Adw.ToolbarView()
        self.header_bar = Adw.HeaderBar()
        content_toolbar.add_top_bar(self.header_bar)

        self.var_sidebar_toggle_btn = Gtk.Button(icon_name="sidebar-show-symbolic")
        self.var_sidebar_toggle_btn.set_tooltip_text("Show or Hide the Variables Sidebar")
        self.var_sidebar_toggle_btn.connect("clicked", self.on_toggle_var_sidebar)
        self.header_bar.pack_start(self.var_sidebar_toggle_btn)

        # Project Manager and Save moved: projects are switched from the
        # Settings window, and every edit auto-saves, so no header buttons.
        self.projects_btn = None
        self.save_proj_btn = None

        # Editing lock.  A locked project stays fully runnable and browsable,
        # but actions and variables become read-only, so a working automation
        # cannot be damaged by a stray click, drag or delete.  The toggle now
        # lives in Project Settings; this button stays off-screen but keeps the
        # state/icon bookkeeping (and the lock flow) in one place.
        self.lock_btn = Gtk.Button(icon_name="changes-allow-symbolic")
        self.lock_btn.set_tooltip_text("Lock Editing on This Project")
        self.lock_btn.connect("clicked", self.on_toggle_project_lock_clicked)
        self.lock_btn.set_visible(False)

        # The cog is the single entry point to everything (Project Manager,
        # Project Settings, Profile Manager, Preferences, Shortcuts); the
        # actions below stay registered so shortcuts and tests can still drive
        # them, they just no longer hang off a hamburger menu.
        self.settings_btn = Gtk.Button(icon_name="preferences-other-symbolic")
        self.settings_btn.set_tooltip_text("Settings")
        self.settings_btn.add_css_class("flat")
        self.settings_btn.connect("clicked", lambda b: self.open_settings_window())
        self.header_bar.pack_start(self.settings_btn)

        # The command palette: a field to write in, over the window.
        self.search_btn = Gtk.Button(icon_name="system-search-symbolic")
        self.search_btn.set_tooltip_text("Search Commands (Ctrl+K)")
        self.search_btn.add_css_class("flat")
        self.search_btn.connect("clicked", lambda b: self.toggle_command_palette())
        self.header_bar.pack_start(self.search_btn)

        action_palette = Gio.SimpleAction.new("open_command_palette", None)
        action_palette.connect("activate",
                               lambda a, p: self.toggle_command_palette())
        self.add_action(action_palette)
        application = self.get_application()
        if application is not None:
            application.set_accels_for_action(
                "win.open_command_palette", ["<Ctrl>k"])

        # The palette itself lies over the window, ready to be called up.
        self.setup_command_palette(self.window_overlay)

        action_pm = Gio.SimpleAction.new("open_project_manager", None)
        action_pm.connect("activate", lambda a, p: self.open_settings_window("project_manager"))
        self.add_action(action_pm)

        action_ps = Gio.SimpleAction.new("open_project_settings", None)
        action_ps.connect("activate", lambda a, p: self.open_settings_window("project_settings"))
        self.add_action(action_ps)

        action_prm = Gio.SimpleAction.new("open_profile_manager", None)
        action_prm.connect("activate", lambda a, p: self.open_settings_window("profile_manager"))
        self.add_action(action_prm)

        action_cfg = Gio.SimpleAction.new("open_webdriver_config", None)
        action_cfg.connect("activate", lambda a, p: self.open_settings_window("preferences"))
        self.add_action(action_cfg)

        action_sc = Gio.SimpleAction.new("open_shortcuts", None)
        action_sc.connect("activate", lambda a, p: self.open_settings_window("shortcuts"))
        self.add_action(action_sc)

        action_ai = Gio.SimpleAction.new("open_ai_settings", None)
        action_ai.connect("activate", lambda a, p: self.open_settings_window("ai_settings"))
        self.add_action(action_ai)

        action_settings = Gio.SimpleAction.new("open_settings", None)
        action_settings.connect("activate", lambda a, p: self.open_settings_window())
        self.add_action(action_settings)

        self.browser_sidebar_toggle_btn = Gtk.Button(icon_name="web-browser-symbolic")
        self.browser_sidebar_toggle_btn.set_tooltip_text("Show or Hide the Embedded Browser Sidebar")
        self.browser_sidebar_toggle_btn.connect("clicked", self.on_toggle_browser_sidebar)
        self.header_bar.pack_end(self.browser_sidebar_toggle_btn)

        # The AI chat takes the same slot as the browser, so it gets a button
        # of its own right next to the browser one.
        self.ai_sidebar_toggle_btn = Gtk.Button(icon_name=self.AI_SIDEBAR_ICON)
        self.ai_sidebar_toggle_btn.set_tooltip_text("Show or Hide the AI Chat Panel")
        self.ai_sidebar_toggle_btn.connect("clicked", self.on_toggle_ai_sidebar)
        self.header_bar.pack_end(self.ai_sidebar_toggle_btn)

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
        self.list_scrolled = scrolled

        self.main_stack = Gtk.Stack()
        self.main_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.main_stack.set_transition_duration(220)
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
        self.log_scrolled.add_css_class("log-console")

        # Revealer so expanding/collapsing the console slides instead of snapping.
        self.log_revealer = Gtk.Revealer()
        self.log_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.log_revealer.set_transition_duration(250)
        self.log_revealer.set_reveal_child(False)
        self.log_revealer.set_child(self.log_scrolled)
        main_content_box.append(self.log_revealer)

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

        # Both sidebars and both close buttons exist now: put the buttons in
        # step with the current (possibly already collapsed) state.
        self._sync_sidebar_back_buttons()
        self.active_parent_list = None
        self.last_focused_action = None
        self.detached_browser_window = None
        self.detached_var_window = None
        self.eyedropper_active = False
        self.is_recording = False
        
        self.is_running = False
        self.runtime_snapshot = None
        self.active_driver = None
        self.is_paused = False
        self.stop_requested = False
        self.pause_cond = threading.Condition()
        self.current_running_action = None
        self.current_running_widget = None
        self.running_ancestors = set()
        self.flash_action = None
        self._scroll_anim = None
        self.ui_queue = queue.Queue()
        self.is_log_expanded = False
        
        self.rebuild_var_list()
        self.rebuild_list_box()

        # Reflect the project's saved lock state on the UI (no dialog: the
        # project file already records the user's choice).
        self.apply_project_lock()

        # The browser panel header is built before the project is read, so the
        # avatar starts on the fallback profile.  Re-sync it now that the real
        # project config (and its built-in profile) is loaded.
        self.refresh_browser_profile_button()

        # Establish the panel layout for the state the window actually opens in.
        self._apply_panel_layout()

        if self._pending_load_error:
            GLib.idle_add(self._show_pending_load_error)

        GLib.timeout_add(50, self.process_ui_queue)

    # --- how the panels are arranged ----------------------------------------
    #
    # Three panels share the window: the actions editor in the middle, the
    # variables list on the left and the browser on the right.  Each of them
    # has a minimum width, and the width of the window decides which of them
    # can sit side by side and which has to overlay the actions instead:
    #
    #   wide    (>= 1260)  all three side by side
    #   medium  (>= 940)   the actions and the browser side by side; the
    #                      variables list has no room and overlays the actions
    #   narrow  (< 940)    the browser takes the window over and replaces the
    #                      actions editor
    #
    # The thresholds are the sums of the minimum widths involved, so they
    # follow the panels automatically.
    WIDTH_ACTIONS_AND_VARS = 740        # 420 + 320
    WIDTH_ACTIONS_AND_BROWSER = 940      # 420 + 520
    WIDTH_ALL_THREE = 1260               # 420 + 320 + 520

    # The browser panel is a full workspace: when it overlays, it takes the
    # whole window so the actions editor is fully replaced rather than left as
    # a sliver beside it.  An upper bound, not a requested width.
    OVERLAY_FULL_WIDTH = 2000

    # The variables list only ever needs its own narrow column.  When it
    # overlays it keeps that width, so it covers just the part of the actions
    # it needs to and the rest of the editor stays visible and usable.
    VAR_SIDEBAR_MIN_WIDTH = 320
    VAR_SIDEBAR_MAX_WIDTH = 320

    BROWSER_SIDEBAR_MIN_WIDTH = 520
    BROWSER_SIDEBAR_MAX_WIDTH = 1100
    ACTIONS_MIN_WIDTH = 420

    def _setup_panel_layout(self, main_split_view):
        """Wire up the signals the panel layout listens to.

        The layout is re-decided whenever the window is resized, whenever a
        panel is toggled, and whenever libadwaita changes a panel's
        visibility by itself -- clicking outside an overlay dismisses it.
        """
        # `notify::width` never fires on a Gtk.Window being resized, so the
        # width comes from `default-width`, which does notify -- though it
        # reports the *previous* width, so the decision is deferred to an
        # idle callback where the new allocation is already in place.
        self.connect("notify::default-width", self._on_window_width_changed)
        for split in (main_split_view, self.overlay_split_view):
            split.connect("notify::show-sidebar", self._on_panel_visibility_changed)

    def _on_window_width_changed(self, *_args):
        """Re-decide the panel layout once the new size has been allocated."""
        GLib.idle_add(self._apply_panel_layout, "resize")

    def _on_panel_visibility_changed(self, split, pspec):
        """Follow a panel whose visibility libadwaita changed on its own.

        Clicking outside an overlay dismisses it, so what the split view says
        is the truth about what is on screen.
        """
        if self._applying_panel_layout:
            return
        if split is getattr(self, "main_split_view", None):
            self._vars_shown = bool(split.get_show_sidebar())
        elif split is getattr(self, "overlay_split_view", None):
            self._browser_shown = bool(split.get_show_sidebar())
        self._apply_panel_layout("sync")

    def _apply_panel_layout(self, reason="sync"):
        """Place the two side panels for the width the window has right now.

        This is the only place that decides how the panels are arranged.  It
        is driven by two things: what the user asked for (which panels are
        open) and how much room the window has.

        * The **browser panel** sits beside the actions while there is room
          for both.  Below that it takes the window over and replaces the
          actions editor, since a sliver of editor beside a browser is
          useless to both.  A resize never closes it -- it only moves it, so
          a browser that was opened stays open when the window grows.
        * The **variables list** sits beside the actions while there is room
          for both, and only while the browser is not there as well.  With
          the browser open the list has to overlay the actions, and the user
          has to ask for that: opening the browser closes the list, and the
          list only comes back -- as an overlay -- when its own button is
          pressed again.  A resize that leaves the list without room hides it
          as well.
        """
        split = getattr(self, "main_split_view", None)
        browser_split = getattr(self, "overlay_split_view", None)
        if split is None or browser_split is None:
            return
        if self._applying_panel_layout:
            return
        self._applying_panel_layout = True
        try:
            self._place_panels(reason, split, browser_split)
        finally:
            self._applying_panel_layout = False

    def _place_panels(self, reason, split, browser_split):
        """Work out where each panel goes and put it there."""
        width = self.get_width()
        if width <= 0:
            return

        browser_shown = self._browser_shown
        vars_shown = self._vars_shown

        # The browser covers the actions when it cannot sit beside them.
        browser_beside = width >= self.WIDTH_ACTIONS_AND_BROWSER
        browser_overlays = browser_shown and not browser_beside

        # The variables list needs the actions to itself: it sits beside them
        # only while the browser is not taking that space as well.
        vars_beside = width >= self.WIDTH_ACTIONS_AND_VARS
        if browser_shown and browser_beside:
            vars_beside = width >= self.WIDTH_ALL_THREE

        # A resize that leaves the variables list without room hides it, so it
        # only comes back -- as an overlay -- when it is opened again.
        if reason == "resize" and vars_shown and not vars_beside:
            vars_shown = False

        # With the browser open only two panels fit side by side, so the
        # variables list closes and the browser takes its place.  The list
        # comes back as an overlay only when the user asks for it again.
        if browser_shown and browser_beside and not vars_beside \
                and not self._vars_overlay_requested:
            vars_shown = False

        # The browser has taken the whole window: the variables list would be
        # hidden behind it, so it steps aside.
        if browser_overlays and vars_shown:
            vars_shown = False

        if not vars_shown:
            self._vars_overlay_requested = False

        self._browser_shown = browser_shown
        self._vars_shown = vars_shown

        self._set_split_state(browser_split, browser_shown, browser_overlays)
        self._set_split_state(split, vars_shown, vars_shown and not vars_beside)

        self._sync_sidebar_back_buttons()

    def _set_split_state(self, split, shown, overlays):
        """Put a split view into the state the layout decided on.

        `collapsed` says how the panel is placed -- beside the content or on
        top of it -- and `show-sidebar` says whether it is there at all.
        """
        if bool(split.get_collapsed()) != bool(overlays):
            split.set_collapsed(bool(overlays))
        if bool(split.get_show_sidebar()) != bool(shown):
            split.set_show_sidebar(bool(shown))

    def _apply_panel_overlay_geometry(self):
        """Give each panel the width that suits its role in the current layout.

        Overlaying, the browser panel expands to the full window so it
        *replaces* the actions editor, while the variables list keeps its narrow
        width so it only covers the part of the editor it sits over.  Side by
        side, both keep their normal limits again.

        The browser also drops its minimum width while it overlays: it covers
        the actions rather than sitting beside them, so it has no business
        holding the window open at its own minimum.
        """
        browser = getattr(self, "overlay_split_view", None)
        if browser is not None:
            overlay = browser.get_collapsed()
            shown = browser.get_show_sidebar()
            if shown and not overlay:
                # Side by side: the browser needs its own width.
                browser.set_min_sidebar_width(self.BROWSER_SIDEBAR_MIN_WIDTH)
                browser.set_max_sidebar_width(float(self.BROWSER_SIDEBAR_MAX_WIDTH))
            else:
                # Overlaying or hidden: the panel covers the actions instead of
                # sitting beside them, so it has no business holding the
                # window open at its own minimum.
                browser.set_min_sidebar_width(0)
                browser.set_max_sidebar_width(float(
                    self.OVERLAY_FULL_WIDTH if overlay
                    else self.BROWSER_SIDEBAR_MAX_WIDTH))

        # The variables list is a narrow column either way: side by side it
        # takes its own width, and as an overlay it covers just that much of
        # the actions.
        vars_split = getattr(self, "main_split_view", None)
        if vars_split is not None:
            vars_split.set_min_sidebar_width(self.VAR_SIDEBAR_MIN_WIDTH)
            vars_split.set_max_sidebar_width(float(self.VAR_SIDEBAR_MAX_WIDTH))

    def _sync_sidebar_back_buttons(self):
        """Re-apply the per-panel overlay geometry and each panel-exit button.

        Both panels get the shaded exit button while they overlay the editor,
        and lose it again side by side, where the toolbar toggle already
        dismisses them and the header should stay uncluttered.
        """
        self._apply_panel_overlay_geometry()
        for split, button in (
            (getattr(self, "overlay_split_view", None),
             getattr(self, "browser_sidebar_back_btn", None)),
            (getattr(self, "main_split_view", None),
             getattr(self, "var_sidebar_back_btn", None)),
        ):
            if split is not None and button is not None:
                button.set_visible(bool(split.get_collapsed()))

        # The AI panel has a way out of its own, and it follows the same rule:
        # it is only worth having while the panel covers the actions editor.
        ai_button = getattr(self, "ai_panel_back_btn", None)
        if ai_button is not None:
            ai_button.set_visible(bool(self.overlay_split_view.get_collapsed()))

    def setup_browser_sidebar(self):
        self.sidebar_toolbar = Adw.ToolbarView()
        self.sidebar_header = Adw.HeaderBar()

        # When the panel overlays the actions it replaces the editor, so it
        # needs its own way back.  Deliberately NOT a back arrow: the browser
        # toolbar already has web back/forward buttons pointing the same way,
        # and a second identical glyph would read as the same control.  An undo
        # arrow reads as "return to the previous view" without echoing web
        # navigation, and the shaded pill marks it as the panel-level action.
        #
        # Built before `populate_browser_header` because that is what packs it,
        # immediately left of the profile avatar.
        self.browser_sidebar_back_btn = Gtk.Button(icon_name="edit-undo-symbolic")
        self.browser_sidebar_back_btn.set_tooltip_text("Return to the Actions Editor")
        self.browser_sidebar_back_btn.add_css_class("panel-exit")
        self.browser_sidebar_back_btn.connect(
            "clicked", lambda *_: self.overlay_split_view.set_show_sidebar(False)
        )
        self.browser_sidebar_back_btn.set_visible(False)

        # Navigation (back / forward / address bar) and the browser actions live
        # in the panel header bar; the tabbed browser itself sits below it.
        self.populate_browser_header(self.sidebar_header)
        self.sidebar_toolbar.add_top_bar(self.sidebar_header)

        self.browser_content_widget = create_browser_sidebar_widget(self)
        self.sidebar_toolbar.set_content(self.browser_content_widget)

        # The embedded browser panel lives in the right slot.
        self.sidebar_stack = Gtk.Stack()
        self.sidebar_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.sidebar_stack.set_transition_duration(150)
        self.sidebar_stack.add_named(self.sidebar_toolbar, "browser")
        self.overlay_split_view.set_sidebar(self.sidebar_stack)
        # The AI button opens the chat in a dedicated window.
        try:
            if hasattr(self, "setup_ai_sidebar"):
                self.setup_ai_sidebar()
        except Exception as exc:
            print(f"Failed to build AI chat: {exc}")


    def build_browser_nav(self):
        """Create the shared browser navigation/actions toolbar."""
        nav_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        return nav_box

    def populate_browser_header(self, header_bar):
        """Place the shared browser navigation into `header_bar`.

        The navigation is built once and moved between the attached sidebar
        header and the detached window header, so it is never duplicated.
        The active built-in profile avatar sits at the start.

        The navigation is packed as an ordinary expanding child rather than set
        as the *title widget*.  A header bar reserves symmetrical space either
        side of a centred title widget, which left a gap beyond the trailing
        buttons; packed, the navigation simply runs to the edge.
        """
        if not hasattr(self, "browser_nav_box"):
            self.browser_nav_box = self.build_browser_nav()
        else:
            owner = getattr(self, "_browser_nav_owner", None)
            if owner is not None and owner is not header_bar:
                # It was the previous header's title widget *and* a packed
                # child at different times, so clear whichever holds it.
                owner.set_title_widget(None)
                parent = self.browser_nav_box.get_parent()
                if parent is not None:
                    parent.remove(self.browser_nav_box)
            elif self.browser_nav_box.get_parent() is not None and owner is not header_bar:
                self.browser_nav_box.unparent()

        # The header keeps no centred title widget, so nothing reserves space
        # beyond the trailing buttons.  Everything is packed from the start, in
        # the order it should read: exit button, avatar, then the navigation
        # expanding into the remaining width.
        header_bar.set_title_widget(None)

        if not hasattr(self, "browser_profile_btn"):
            self.browser_profile_btn = self.build_browser_profile_button()
        owner = getattr(self, "_browser_profile_owner", None)
        if owner is not None and owner is not header_bar:
            try:
                owner.remove(self.browser_profile_btn)
            except Exception:
                parent = self.browser_profile_btn.get_parent()
                if parent is not None:
                    parent.remove(self.browser_profile_btn)
        # The panel-exit button sits immediately left of the avatar, so it is
        # repacked here rather than once at build time: this runs on every
        # attach/detach, and the two must not drift apart.
        #
        # It belongs to the attached sidebar only.  A detached browser window
        # is not overlaying anything -- there is no actions editor behind it to
        # return to -- so the button is kept out of the detached header.
        exit_btn = getattr(self, "browser_sidebar_back_btn", None)
        if exit_btn is not None:
            btn_owner = getattr(self, "_browser_exit_owner", None)
            belongs_here = header_bar is getattr(self, "sidebar_header", None)
            if btn_owner is not None and (btn_owner is not header_bar or not belongs_here):
                try:
                    btn_owner.remove(exit_btn)
                except Exception:
                    parent = exit_btn.get_parent()
                    if parent is not None:
                        try:
                            parent.remove(exit_btn)
                        except Exception:
                            pass
                if btn_owner is header_bar:
                    self._browser_exit_owner = None
            if belongs_here:
                ep = exit_btn.get_parent()
                if ep is header_bar:
                    pass
                elif ep is not None:
                    try:
                        ep.remove(exit_btn)
                    except Exception:
                        pass
                else:
                    try:
                        header_bar.pack_start(exit_btn)
                        self._browser_exit_owner = header_bar
                    except Exception:
                        pass
        header_bar.set_title_widget(None)
        if not hasattr(self, "browser_profile_btn"):
            self.browser_profile_btn = self.build_browser_profile_button()
        p = self.browser_profile_btn.get_parent()
        if p is header_bar:
            pass
        elif p is not None:
            try:
                p.remove(self.browser_profile_btn)
            except Exception:
                pass
        else:
            try:
                header_bar.pack_start(self.browser_profile_btn)
            except Exception:
                pass
        self._browser_profile_owner = header_bar

        for btn_name in ["back_btn", "forward_btn"]:
            if not hasattr(self, btn_name):
                if btn_name == "back_btn":
                    self.back_btn = Gtk.Button(icon_name="go-previous-symbolic")
                    self.back_btn.set_tooltip_text("Go Back")
                    self.back_btn.connect("clicked", self.on_browser_back)
                elif btn_name == "forward_btn":
                    self.forward_btn = Gtk.Button(icon_name="go-next-symbolic")
                    self.forward_btn.set_tooltip_text("Go Forward")
                    self.forward_btn.connect("clicked", self.on_browser_forward)
            btn = getattr(self, btn_name)
            p = btn.get_parent()
            if p is header_bar:
                continue
            if p is not None:
                try:
                    p.remove(btn)
                except Exception:
                    pass
            try:
                header_bar.pack_start(btn)
            except Exception:
                pass

        if not hasattr(self, "url_entry"):
            self.url_entry = Gtk.Entry()
            self.url_entry.set_placeholder_text("Enter URL and press Enter...")
            self.url_entry.connect("activate", self.on_url_activated)
        else:
            p = self.url_entry.get_parent()
            if p is not None and p is not header_bar:
                try:
                    p.remove(self.url_entry)
                except Exception:
                    pass
        self.url_entry.set_hexpand(True)
        self.url_entry.set_halign(Gtk.Align.FILL)
        try:
            header_bar.set_title_widget(self.url_entry)
        except Exception:
            pass

        for btn_name in ["detach_btn", "browser_devtools_btn", "browser_overview_btn"]:
            if not hasattr(self, btn_name):
                if btn_name == "detach_btn":
                    self.detach_btn = Gtk.Button(icon_name="focus-top-bar-symbolic")
                    self.detach_btn.set_tooltip_text("Detach Panel into Separate Window")
                    self.detach_btn.connect("clicked", self.on_detach_toggle_clicked)
                elif btn_name == "browser_devtools_btn":
                    self.browser_devtools_btn = Gtk.Button(icon_name="utilities-terminal-symbolic")
                    self.browser_devtools_btn.set_tooltip_text("Toggle Developer Tools (Web Inspector)")
                    self.browser_devtools_btn.connect("clicked", self.on_browser_devtools_clicked)
                elif btn_name == "browser_overview_btn":
                    self.browser_overview_btn = Gtk.Button(icon_name="view-grid-symbolic")
                    self.browser_overview_btn.set_tooltip_text("Manage Tabs (Overview)")
                    self.browser_overview_btn.connect("clicked", self.on_browser_overview_clicked)
            btn = getattr(self, btn_name)
            p = btn.get_parent()
            if p is header_bar:
                continue
            if p is not None:
                try:
                    p.remove(btn)
                except Exception:
                    pass
            try:
                header_bar.pack_end(btn)
            except Exception:
                pass

        self._browser_nav_owner = header_bar

    def build_browser_profile_button(self):
        """A header button showing the active built-in profile.

        Pressing it drops a menu of the bundled profiles for a quick switch,
        so the panel profile can be changed without opening Settings.  The
        avatar mirrors the letters used in the profile manager.
        """
        button = Gtk.MenuButton()
        button.set_tooltip_text("Switch Built-in Browser Profile")
        button.add_css_class("flat")

        avatar = Adw.Avatar()
        avatar.set_size(24)
        avatar.set_show_initials(True)
        avatar.set_valign(Gtk.Align.CENTER)
        button.set_child(avatar)
        self.browser_profile_avatar = avatar

        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(6)
        box.set_margin_end(6)
        self.browser_profile_menu_box = box
        popover.set_child(box)
        button.set_popover(popover)

        # Build the menu lazily, on the way down: rebuilding it while it is
        # open would tear down the very button the user is pressing, which
        # swallowed the click and made the menu look broken.
        popover.connect("show", lambda *_: self._rebuild_browser_profile_menu())
        self._browser_profile_menu_stale = True

        self.refresh_browser_profile_button()
        return button

    def refresh_browser_profile_button(self):
        """Sync the avatar with the configured built-in profile.

        Deliberately does *not* touch the menu rows; the menu is rebuilt when
        the popover is next opened, so an open popover is never disturbed.
        """
        avatar = getattr(self, "browser_profile_avatar", None)
        if avatar is None:
            return
        from webstudio.browser import profiles
        current = self.builtin_profile_name()
        avatar.set_text(current or profiles.DEFAULT_PROFILE)
        self._browser_profile_menu_stale = True

    def _rebuild_browser_profile_menu(self):
        """Fill the popover with the current built-in profile list."""
        box = getattr(self, "browser_profile_menu_box", None)
        if box is None:
            return
        popover = None
        btn = getattr(self, "browser_profile_btn", None)
        if btn is not None:
            popover = btn.get_popover()
        if not self._browser_profile_menu_stale:
            return
        self._browser_profile_menu_stale = False

        from webstudio.browser import profiles
        current = self.builtin_profile_name()

        # Drop the previous menu; it is rebuilt from the live library so a
        # newly imported profile appears without reopening the app.
        child = box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt

        try:
            names = [r["name"] for r in
                     profiles.list_library_profiles(profiles.BUILTIN_TOKEN)]
        except Exception as exc:
            print(f"Could not list built-in profiles for the header menu: {exc}")
            names = []
        if not names:
            names = [profiles.DEFAULT_PROFILE]
        if current not in names and current:
            names.insert(0, current)

        header = Gtk.Label(label="Built-in Browser Profile")
        header.add_css_class("dim-label")
        header.set_halign(Gtk.Align.START)
        header.set_margin_bottom(2)
        box.append(header)

        for name in names:
            row = Gtk.Button()
            row.add_css_class("flat")
            row.set_halign(Gtk.Align.FILL)
            inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            av = Adw.Avatar()
            av.set_size(24)
            av.set_show_initials(True)
            av.set_text(name)
            inner.append(av)
            label = Gtk.Label(label=name)
            label.set_halign(Gtk.Align.START)
            label.set_hexpand(True)
            inner.append(label)
            if name == current:
                check = Gtk.Image.new_from_icon_name("object-select-symbolic")
                inner.append(check)
            row.set_child(inner)
            # Close the popover first, so the switch never happens while the
            # menu is mid-interaction.
            row.connect("clicked",
                        lambda b, n=name, p=popover: self._pick_browser_profile(n, p))
            box.append(row)

    def _pick_browser_profile(self, name, popover):
        """Handle a menu click: close the menu, then switch the profile."""
        if popover is not None:
            popover.popdown()
        self.on_browser_profile_selected(name)

    def on_browser_profile_selected(self, name):
        """Switch the built-in profile straight from the header menu."""
        from webstudio.browser import profiles
        if not name or name == self.builtin_profile_name():
            return
        if self.is_running:
            self._show_browser_profile_busy()
            return
        if self.refuse_edit():
            return
        cfg = getattr(self, "webdriver_config", None)
        if not isinstance(cfg, dict):
            return
        # Flush the profile we are leaving before its session is swapped out.
        try:
            profiles.sync_dirty_profiles(include_builtin_sessions=True)
        except Exception as exc:
            print(f"Could not snapshot the previous profile: {exc}")
        cfg["builtin_profile"] = profiles.sanitize_profile_name(name)
        # The button rebuilds its tabs when it notices the applied profile
        # differs from the configured one.
        self._applied_builtin_profile = None
        self.on_webdriver_config_saved()

    def _show_browser_profile_busy(self):
        """Tell the user a profile cannot be swapped mid-run."""
        dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Automation Running",
            body="Stop the running automation before switching the browser "
                 "profile, so a run is never split across two profiles.",
        )
        dialog.add_response("ok", "OK")
        dialog.set_default_response("ok")
        dialog.set_close_response("ok")
        dialog.present()

    def on_browser_expand_log_clicked(self, button):
        current_vis = self.browser_log_revealer.get_reveal_child()
        self.browser_log_revealer.set_reveal_child(not current_vis)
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
            default_by = self.webdriver_config.get("default_selector", "XPath")

            if ev_type == "scroll" and not (data.get("dx") or data.get("dy")):
                return

            self.push_undo_state()

            if ev_type == "click":
                action_obj = {
                    "name": "Press_Element",
                    "locator_strategy": by_method,
                    "locator_value": selector,
                    "children": None,
                    "collapsed": False
                }
                self.actions.append(action_obj)
                self.log_browser_message(f"Recorded click on {selector}")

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
                self.actions.append(action_obj)
                self.log_browser_message(f"Recorded typing into {selector}")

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
                self.actions.append(action_obj)
                self.log_browser_message(f"Recorded key press ({key_name}) on {selector}")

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
                self.actions.append(action_obj)
                self.log_browser_message(f"Recorded dropdown option selection on {selector}")

            elif ev_type == "check":
                action_obj = {
                    "name": "Check_Box",
                    "locator_strategy": by_method,
                    "locator_value": selector,
                    "children": None,
                    "collapsed": False
                }
                self.actions.append(action_obj)
                self.log_browser_message(f"Recorded checkbox toggle on {selector}")

            elif ev_type == "scroll":
                sx = int(data.get("dx", 0))
                sy = int(data.get("dy", 0))
                action_obj = {
                    "name": "Scroll_by_Pixels",
                    "offset": f"{sx}, {sy}",
                    "children": None,
                    "collapsed": False
                }
                self.actions.append(action_obj)
                self.log_browser_message(f"Recorded scroll by ({sx}, {sy})")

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

    def on_browser_back(self, button):
        web_view = getattr(self, "web_view", None)
        if web_view is not None and web_view.can_go_back():
            web_view.go_back()

    def on_browser_forward(self, button):
        web_view = getattr(self, "web_view", None)
        if web_view is not None and web_view.can_go_forward():
            web_view.go_forward()

    def on_url_activated(self, entry):
        url = entry.get_text().strip()
        if url:
            if not url.startswith("http://") and not url.startswith("https://"):
                url = "https://" + url
            web_view = getattr(self, "web_view", None)
            if web_view is not None:
                web_view.load_uri(url)
                
                if self.is_recording:
                    self.push_undo_state()
                    default_by = self.webdriver_config.get("default_selector", "XPath")
                    action_obj = {
                        "name": "Open_URL",
                        "url": url,
                        "children": None,
                        "collapsed": False
                    }
                    self.actions.append(action_obj)
                    self.rebuild_list_box()
                    self.main_stack.set_visible_child_name("list")
                    self.save_app_state()

    def on_web_uri_changed(self, web_view, pspec):
        # Only the visible tab drives the address bar and back/forward buttons.
        if web_view is not getattr(self, "web_view", None):
            return
        uri = web_view.get_uri()
        if uri:
            self.url_entry.set_text(uri)
        self.update_browser_nav_buttons()

    def on_web_load_changed(self, web_view, load_event):
        try:
            from gi.repository import WebKit
            is_active = web_view is getattr(self, "web_view", None)
            if load_event == WebKit.LoadEvent.STARTED:
                if is_active:
                    self.browser_status_lbl.set_text("Loading page...")
            elif load_event == WebKit.LoadEvent.COMMITTED:
                pass
            elif load_event == WebKit.LoadEvent.FINISHED:
                if is_active:
                    self.browser_status_lbl.set_text("Page load complete")
                    self.update_browser_nav_buttons()
                if getattr(self, "is_recording", False):
                    self.inject_recorder_script(enable=True, web_view=web_view)
                if getattr(self, "eyedropper_active", False):
                    self.inject_eyedropper_script(enable=True, web_view=web_view)
                # Manual browsing mutates the active built-in profile
                # (cookies, logins, site storage).  Snapshot it back over its
                # archive once the page settles, so those changes are kept
                # even if the app is killed later.  Never during a run: the
                # automation owns the profile until it finishes.
                if not self.is_running:
                    self._schedule_profile_autosave()
        except Exception as e:
            print(f"Error handling load-changed: {e}")

    def _schedule_profile_autosave(self):
        """Debounce a built-in profile snapshot after manual browsing."""
        pending = getattr(self, "_profile_autosave_id", None)
        if pending is not None:
            try:
                GLib.source_remove(pending)
            except Exception:
                pass
        # A short quiet period lets a burst of redirects settle into one write.
        self._profile_autosave_id = GLib.timeout_add(4000, self._run_profile_autosave)

    def _run_profile_autosave(self):
        self._profile_autosave_id = None
        if self.is_running:
            return False
        try:
            from webstudio.browser import profiles
            name = self.builtin_profile_name()
            profiles.mark_dirty(name, profiles.BUILTIN_TOKEN)
            profiles.sync_dirty_profiles(include_builtin_sessions=True)
        except Exception as exc:
            print(f"Could not save the browser profile after browsing: {exc}")
        return False

    def on_web_title_changed(self, web_view, pspec):
        tab_view = getattr(self, "browser_tab_view", None)
        if tab_view is None:
            return
        # A view that is mid-close no longer belongs to the tab view; get_page()
        # would assert, so membership is proven with a scan first.
        page = None
        try:
            for i in range(tab_view.get_n_pages()):
                candidate = tab_view.get_nth_page(i)
                if candidate is not None and candidate.get_child() is web_view:
                    page = candidate
                    break
        except Exception:
            page = None
        if page is None:
            return
        title = web_view.get_title() or "New Tab"
        page.set_title(title)
        page.set_tooltip(title)

    # ------------------------------------------------------------------ #
    # Built-in browser profiles (persistent cookies and site data)
    # ------------------------------------------------------------------ #
    def builtin_profile_name(self):
        """Name of the built-in browser profile selected in the settings."""
        cfg = getattr(self, "webdriver_config", None) or {}
        try:
            from webstudio.browser.profiles import DEFAULT_PROFILE
        except Exception:
            DEFAULT_PROFILE = "Default"
        return cfg.get("builtin_profile") or DEFAULT_PROFILE

    def create_browser_webview(self):
        """A WebKit view bound to the selected profile's network session.

        One session per profile means cookies, logins and site storage are
        reused on every run and never leak between profiles.  Falls back to
        WebKit's shared default session if the profile cannot be opened.
        """
        from gi.repository import WebKit
        view = None
        try:
            from webstudio.browser import profiles
            session = profiles.network_session(self.builtin_profile_name())
            if session is not None:
                view = WebKit.WebView(network_session=session)
        except Exception as exc:
            print(f"Could not open the built-in browser profile, using the shared session: {exc}")
        if view is None:
            view = WebKit.WebView()
        return view

    def apply_builtin_profile_change(self):
        """Rebuild the browser tabs so they run on the newly selected profile.

        Views created earlier keep the old profile's session until they are
        replaced, so a profile switch never mixes cookies of two profiles in
        the panel.  Open tabs and their URLs are preserved.
        """
        tab_view = getattr(self, "browser_tab_view", None)
        if tab_view is None:
            return False
        urls = []
        pages = []
        selected = None
        current = tab_view.get_selected_page()
        for i in range(tab_view.get_n_pages()):
            page = tab_view.get_nth_page(i)
            pages.append(page)
            if page is current:
                selected = len(pages) - 1
            view = page.get_child() if page is not None else None
            uri = view.get_uri() if view is not None and hasattr(view, "get_uri") else None
            urls.append(uri or "https://duckduckgo.com")
        if not pages:
            self.create_browser_tab(urls[0] if urls else None)
            return True
        self._recreating_browser_tabs = True
        try:
            for page in pages:
                try:
                    tab_view.close_page(page)
                except Exception as exc:
                    print(f"Could not close browser tab during profile switch: {exc}")
        finally:
            self._recreating_browser_tabs = False
        if selected is None or selected >= len(urls):
            selected = 0
        for i, url in enumerate(urls):
            self.create_browser_tab(url, select=(i == selected))
        return True

    def _sync_applied_builtin_profile(self):
        """Re-home the tabs and refresh the header avatar after a profile change.

        Every settings handler funnels through here, so the avatar can never
        lag behind the profile the panel is actually running on.
        """
        new_profile = self.builtin_profile_name()
        old_profile = getattr(self, "_applied_builtin_profile", None)
        if old_profile != new_profile and not self.is_running:
            self.apply_builtin_profile_change()
        self._applied_builtin_profile = new_profile
        try:
            self.refresh_browser_profile_button()
        except Exception as exc:
            print(f"Could not refresh the profile header button: {exc}")

    def on_webdriver_config_saved(self):
        """Persist browser settings; re-home the tabs on a profile change."""
        self._sync_applied_builtin_profile()
        return self.save_app_state()

    def on_profile_library_change(self, token, old_name=None, new_name=None):
        """Keep the active profile selection valid after library edits.

        Called by the profile manager when a profile was renamed (``new_name``
        set) or deleted (``new_name`` None) so the settings and any open tabs
        follow along instead of pointing at a profile that no longer exists.
        """
        from webstudio.browser import profiles
        key = "builtin_profile" if token == profiles.BUILTIN_TOKEN else "profile"
        cfg = getattr(self, "webdriver_config", None)
        if not isinstance(cfg, dict) or not old_name:
            return
        current = cfg.get(key)
        if current != old_name:
            return
        changed = False
        if new_name:
            cfg[key] = new_name
            changed = True
        else:
            names = [r["name"] for r in profiles.list_library_profiles(token, adopt=False)]
            fallback = None
            if profiles.DEFAULT_PROFILE in names:
                fallback = profiles.DEFAULT_PROFILE
            elif names:
                fallback = names[0]
            if fallback:
                cfg[key] = fallback
                changed = True
            else:
                cfg.pop(key, None)
                changed = True
        if not changed:
            return
        if token == profiles.BUILTIN_TOKEN and not self.is_running:
            self._sync_applied_builtin_profile()
        try:
            self.save_app_state()
        except Exception as exc:
            print(f"Could not persist the profile change: {exc}")

    # ------------------------------------------------------------------ #
    # Tabs
    # ------------------------------------------------------------------ #
    def create_browser_tab(self, url=None, select=True):
        """Open a new browser tab and return its Adw.TabPage."""
        if not hasattr(self, "browser_tab_view"):
            return None

        try:
            from gi.repository import WebKit
        except Exception:
            WebKit = None

        if WebKit is not None:
            child = self.create_browser_webview()
            child.set_vexpand(True)
            child.set_hexpand(True)
            try:
                child.get_settings().set_enable_developer_extras(True)
            except Exception:
                pass
            child.connect("notify::uri", self.on_web_uri_changed)
            child.connect("notify::title", self.on_web_title_changed)
            child.connect("load-changed", self.on_web_load_changed)
            try:
                content_manager = child.get_user_content_manager()
                content_manager.register_script_message_handler("xpathHandler")
                content_manager.connect("script-message-received::xpathHandler", self.on_xpath_received)
                content_manager.register_script_message_handler("recorderHandler")
                content_manager.connect("script-message-received::recorderHandler", self.on_recorded_event_received)
            except Exception:
                pass
        else:
            child = Gtk.Label(
                label="WebKitGTK (WebKit 6.0) is not available.\n"
                      "Embedded browser preview requires python3-webkit6."
            )
            child.set_justify(Gtk.Justification.CENTER)
            child.set_vexpand(True)
            child.set_valign(Gtk.Align.CENTER)

        page = self.browser_tab_view.append(child)
        page.set_title("New Tab")
        page.set_tooltip("New Tab")

        if url and WebKit is not None:
            child.load_uri(url)

        if select:
            self.browser_tab_view.set_selected_page(page)
            self.sync_browser_active_view()

        return page

    def sync_browser_active_view(self):
        """Point `self.web_view` at the selected tab and refresh the chrome."""
        tab_view = getattr(self, "browser_tab_view", None)
        page = tab_view.get_selected_page() if tab_view is not None else None
        child = page.get_child() if page is not None else None

        # A tab is only usable for recording/injection if it is a WebKit view.
        self.web_view = child if (child is not None and hasattr(child, "load_uri")) else None

        if self.web_view is not None:
            uri = self.web_view.get_uri()
            if uri:
                self.url_entry.set_text(uri)
        self.update_browser_nav_buttons()

    def update_browser_nav_buttons(self):
        web_view = getattr(self, "web_view", None)
        if hasattr(self, "back_btn"):
            self.back_btn.set_sensitive(bool(web_view is not None and web_view.can_go_back()))
        if hasattr(self, "forward_btn"):
            self.forward_btn.set_sensitive(bool(web_view is not None and web_view.can_go_forward()))

    def on_browser_tab_selected(self, tab_view, pspec):
        self.sync_browser_active_view()
        if getattr(self, "is_recording", False):
            self.inject_recorder_script(enable=True)
        if getattr(self, "eyedropper_active", False):
            self.inject_eyedropper_script(enable=True)

    def on_browser_tab_close_page(self, tab_view, page):
        last_tab = tab_view.get_n_pages() <= 1
        tab_view.close_page_finish(page, True)
        # Never leave the panel without a page to show — unless the tabs are
        # being rebuilt on purpose (built-in browser profile switch).
        if last_tab and not getattr(self, "_recreating_browser_tabs", False):
            self.create_browser_tab("https://duckduckgo.com")
        return True

    def on_browser_overview_create_tab(self, overview):
        self.create_browser_tab("https://duckduckgo.com")

    def on_browser_overview_clicked(self, button):
        overview = getattr(self, "browser_overview", None)
        if overview is None:
            return
        overview.set_open(not overview.get_open())

    def on_browser_devtools_clicked(self, button):
        web_view = getattr(self, "web_view", None)
        if web_view is None or not hasattr(web_view, "get_inspector"):
            toast = Adw.Toast.new("Developer Tools are only available in the embedded browser.")
            self.toast_overlay.add_toast(toast)
            return
        try:
            web_view.get_inspector().show()
            self.log_browser_message("Opened developer tools (Web Inspector)")
        except Exception as e:
            print(f"Error opening developer tools: {e}")

    def log_message(self, msg):
        timestamp = time.strftime("[%H:%M:%S] ")
        full_line = timestamp + msg
        self.ui_queue.put(("log_append", full_line))

    def on_expand_log_clicked(self, button):
        current_vis = self.log_revealer.get_reveal_child()
        self.log_revealer.set_reveal_child(not current_vis)
        if not current_vis:
            self.expand_log_btn.set_label("Collapse Log")
        else:
            self.expand_log_btn.set_label("Expand Log")

    # ------------------------------------------------------------------ #
    # Project persistence
    # ------------------------------------------------------------------ #
    def _project_name(self):
        if not self.state_file_path:
            return "project"
        return os.path.basename(self.state_file_path).removesuffix(".webstudio")

    def _show_error_dialog(self, heading, body, transient_for=None):
        dialog = Adw.MessageDialog(
            transient_for=transient_for or self,
            heading=heading,
            body=body,
        )
        dialog.add_response("ok", "OK")
        dialog.present()

    def _recovery_state_path(self, original_path):
        """A fresh path used when the original project could not be decoded.

        New work is saved here so the unreadable (but possibly recoverable)
        original file is never overwritten.
        """
        directory = os.path.dirname(original_path) or "."
        base = os.path.basename(original_path)
        stem, ext = os.path.splitext(base)
        if not ext:
            ext = ".webstudio"
        candidate = os.path.join(directory, f"{stem}.recovered{ext}")
        counter = 1
        while os.path.exists(candidate):
            candidate = os.path.join(directory, f"{stem}.recovered-{counter}{ext}")
            counter += 1
        return candidate

    def _load_initial_state(self):
        try:
            (self.actions, self.variables, self.webdriver_config,
             self.project_locked, self.ai_chat) = read_state_file(
                self.state_file_path,
                self.default_variables,
                self.default_webdriver_config,
            )
        except StateLoadError as exc:
            original = self.state_file_path
            backup = None
            try:
                backup = backup_state_file(original, reason="corrupt")
            except Exception as backup_error:
                print(f"Could not back up unreadable project: {backup_error}")
            self.state_file_path = self._recovery_state_path(original)
            self.actions = []
            self.variables = copy.deepcopy(self.default_variables)
            self.webdriver_config = copy.deepcopy(self.default_webdriver_config)
            self.project_locked = False
            self._pending_load_error = (original, backup, self.state_file_path, str(exc))

        self.runtime_variables = copy.deepcopy(self.variables)
        self.has_unsaved_changes = False

    def _show_pending_load_error(self):
        if not self._pending_load_error:
            return False
        original, backup, recovered, detail = self._pending_load_error
        self._pending_load_error = None

        backup_line = f"\n\nA copy was saved to:\n{backup}" if backup else ""
        self._show_error_dialog(
            "Could Not Read Project",
            f"WebStudio could not read:\n{original}\n\n{detail}{backup_line}\n\n"
            f"The original file was left untouched. New work will be saved to:\n{recovered}",
        )
        return False

    def save_app_state(self):
        """Persist the project. Returns ``True`` when the file was written.

        ``has_unsaved_changes`` is only cleared after a successful write, so a
        disk error can never make the close prompt skip the save.
        """
        path = getattr(self, "state_file_path", None)
        if not path:
            self.has_unsaved_changes = True
            self._show_error_dialog(
                "Cannot Save Project",
                "No project file is selected. Open or create a project first.",
            )
            return False

        if write_state_file(path, self.actions, self.variables, self.webdriver_config,
                            locked=self.edits_locked(), chat=self.ai_chat):
            self.has_unsaved_changes = False
            self._save_error_path = None
            return True

        self.has_unsaved_changes = True
        if self._save_error_path != path:
            self._save_error_path = path
            self._show_error_dialog(
                "Could Not Save Project",
                f"WebStudio could not write to:\n{path}\n\n"
                "Your changes are still in memory. Check that the folder exists and is "
                "writable, then try again (Ctrl+S).",
            )
        return False

    def guard_unsaved_changes(self, on_proceed, action="continue", transient_for=None):
        """Run ``on_proceed`` after offering to save any unsaved changes.

        Cancelling leaves the current project untouched.  If saving fails the
        action is aborted rather than discarded.
        """
        if not self.has_unsaved_changes:
            on_proceed()
            return

        dialog = Adw.MessageDialog(
            transient_for=transient_for or self,
            heading="Unsaved Changes",
            body=f"You have unsaved changes in '{self._project_name()}'. "
                 f"Save them before you {action}?",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("discard", "Discard Changes")
        dialog.add_response("save", "Save")
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("save")
        dialog.set_close_response("cancel")

        def on_response(dlg, response_id):
            if response_id == "save":
                if self.save_app_state():
                    on_proceed()
            elif response_id == "discard":
                on_proceed()

        dialog.connect("response", on_response)
        dialog.present()

    def on_close_request(self, window):
        # Profiles may hold mutations from browsing or from a run that was
        # interrupted; write every used profile back over its .wsp archive
        # before anything else (also runs when the close is cancelled — the
        # snapshot is idempotent, nothing is lost either way).
        try:
            from webstudio.browser import profiles
            profiles.sync_dirty_profiles(include_builtin_sessions=True)
        except Exception as exc:
            print(f"Could not write browser profiles on close: {exc}")
        if not self.has_unsaved_changes:
            return False
        if self._close_dialog_open:
            return True
        self._close_dialog_open = True

        dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Unsaved Changes",
            body=f"You have unsaved changes in '{self._project_name()}'. "
                 "Do you want to save before quitting?",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("discard", "Discard")
        dialog.add_response("save", "Save")
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("save")
        dialog.set_close_response("cancel")

        def on_response(dlg, response_id):
            self._close_dialog_open = False
            if response_id == "save":
                if self.save_app_state():
                    self.destroy()
            elif response_id == "discard":
                self.has_unsaved_changes = False
                self.destroy()

        dialog.connect("response", on_response)
        dialog.present()
        return True

    def rebuild_var_list(self, animate=False):
        while child := self.var_list_box.get_first_child():
            self.var_list_box.remove(child)

        # While running, show the worker's private snapshot (never the dict the worker is mutating).
        source_vars = self.runtime_snapshot if (self.is_running and self.runtime_snapshot is not None) else self.variables
        populate_var_level(self, source_vars, self.var_list_box, level=0, path_prefix="")

        if animate:
            flash(self.var_list_box, "ws-soft-flash")

    def toggle_var_collapse(self, path, holder=None):
        """Flip a container's collapsed flag.

        For dict/list rows the caller passes the per-row ``holder`` so the change
        animates through the row's revealer; folders have to rebuild because their
        contents are listed lazily.
        """
        if path in self.collapsed_vars:
            self.collapsed_vars.remove(path)
        else:
            self.collapsed_vars.add(path)
        collapsed = path in self.collapsed_vars

        revealer = (holder or {}).get("revealer")
        if revealer is not None:
            revealer.set_transition_duration(220)
            revealer.set_reveal_child(not collapsed)
            btn = (holder or {}).get("btn")
            if btn is not None:
                btn.set_icon_name("pan-end-symbolic" if collapsed else "pan-down-symbolic")
        else:
            self.rebuild_var_list(animate=True)

    def run_variable_command(self, line):
        """Carry out a variable change through the command engine."""
        try:
            message = command_handlers.carry_out(self, line)
        except commands.CommandError as exc:
            self.toast_overlay.add_toast(Adw.Toast.new(str(exc)))
            return False
        if message:
            self.toast_overlay.add_toast(Adw.Toast.new(message))
        return True

    def on_add_variable_clicked(self, button):
        if self.is_running or self.refuse_edit():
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
                        # Never replace an existing variable just because two
                        # dropped/selected files share a name.
                        var_name = self._unique_var_name(var_name)
                        self.run_variable_command(
                            commands.variable_add_command(
                                var_name,
                                variable_module.type_from_menu(t_idx),
                                path, path=var_name))
                except Exception as e:
                    print(f"Selection cancelled or failed: {e}")

            if t_idx == 5:
                dialog.open(self, None, on_dialog_finished)
            else:
                dialog.select_folder(self, None, on_dialog_finished)
            return

        def on_var_saved(old_name, new_name, new_val):
            self.run_variable_command(
                commands.variable_add_command(
                    new_name, variable_module.type_from_menu(t_idx), new_val,
                    path=new_name))

        dialog = AddOrEditVariableDialog(
            parent=self,
            var_type_idx=t_idx,
            var_name="",
            var_val=None,
            on_saved=on_var_saved,
            name_exists=lambda n: n in self.variables,
        )
        dialog.present()

    def open_add_child_variable_dialog(self, container, segments=None):
        if self.is_running or self.refuse_edit():
            return
        if segments is None:
            segments = variable_module.path_to(self.variables, container) or []
        parent_ref = variable_module.format_path(segments)

        def on_type_chosen(t_idx):
            if t_idx in [5, 6]:
                dialog = Gtk.FileDialog.new()
                dialog.set_title("Select File" if t_idx == 5 else "Select Folder")

                def on_dialog_finished(dlg, res):
                    try:
                        file_or_dir = dlg.open_finish(res) if t_idx == 5 else dlg.select_folder_finish(res)
                        if file_or_dir:
                            path = file_or_dir.get_path()
                            key_name = "item"
                            if isinstance(container, dict):
                                base_name = os.path.basename(path)
                                key_name = "".join(c if c.isalnum() else "_" for c in base_name).lower()
                                if not key_name or key_name[0].isdigit():
                                    key_name = f"item_{key_name}"
                                key_name = self._unique_var_name(key_name, container)
                            if isinstance(container, dict):
                                target_ref = variable_module.format_path(
                                    list(segments) + [key_name])
                            else:
                                target_ref = f"{parent_ref}[]"
                            self.run_variable_command(
                                commands.variable_add_command(
                                    key_name,
                                    variable_module.type_from_menu(t_idx),
                                    path, path=target_ref))
                    except Exception as e:
                        print(f"Child file/folder selection failed: {e}")

                if t_idx == 5:
                    dialog.open(self, None, on_dialog_finished)
                else:
                    dialog.select_folder(self, None, on_dialog_finished)
                return

            def on_child_saved(old_key, new_key, val):
                if isinstance(container, list):
                    key_name = "item"
                    target_ref = f"{parent_ref}[]"
                else:
                    key_name = new_key
                    target_ref = variable_module.format_path(
                        list(segments) + [key_name])
                self.run_variable_command(
                    commands.variable_add_command(
                        key_name, variable_module.type_from_menu(t_idx),
                        val, path=target_ref))

            default_val = ([] if t_idx == 3 else
                           ({} if t_idx == 4 else
                            ("" if t_idx == 0 else
                             (0 if t_idx == 1 else
                              (0.0 if t_idx == 7 else False)))))
            dialog = AddOrEditVariableDialog(
                parent=self,
                var_type_idx=t_idx,
                var_name="",
                var_val=default_val,
                on_saved=on_child_saved,
                is_container_item=True,
                name_exists=(lambda n: n in container) if isinstance(container, dict) else None,
            )
            dialog.present()

        picker = ChildTypePickerDialog(parent=self, container=container, on_type_chosen=on_type_chosen)
        picker.present()

    def open_edit_variable_dialog(self, key, val, parent_container=None,
                                  segments=None):
        if self.is_running or self.refuse_edit():
            return
        
        target_container = parent_container if parent_container is not None else self.variables
        if segments is None:
            segments = variable_module.path_to(self.variables, target_container)
            if segments is None:
                segments = []
        target_segments = segments + [key]
        t_idx = 0
        if isinstance(val, bool):
            t_idx = 2
        elif isinstance(val, int) and not isinstance(val, bool):
            t_idx = 1
        elif isinstance(val, float):
            t_idx = 7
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
            reference = variable_module.format_path(target_segments)
            rename = None
            if isinstance(target_container, dict) and str(new_k) != str(old_k):
                rename = new_k
            self.run_variable_command(
                commands.variable_edit_command(reference, new_val, rename))

        is_container_item = parent_container is not None
        dialog = AddOrEditVariableDialog(
            parent=self,
            var_type_idx=t_idx,
            var_name=str(key),
            var_val=val,
            on_saved=on_var_saved,
            is_container_item=is_container_item,
            name_exists=(lambda n: n in target_container and n != key) if isinstance(target_container, dict) else None,
        )
        dialog.present()

    def delete_variable_item(self, container, key, segments=None):
        if self.is_running or self.refuse_edit():
            return
        if segments is None:
            segments = variable_module.path_to(self.variables, container)
        if segments is None:
            return
        reference = variable_module.format_path(list(segments) + [key])
        self.run_variable_command(commands.variable_delete_command(reference))

    def delete_variable(self, name):
        self.delete_variable_item(self.variables, name)

    def on_open_webdriver_config(self, button):
        """Open the application-wide settings new projects inherit from."""
        if self.is_running:
            return
        # Writing app defaults is an edit; keep it behind the lock so a locked
        # project cannot be reshaped through the template.
        if self.refuse_edit():
            return
        self.open_settings_window("preferences")

    def on_app_settings_saved(self, new_config, _new_name=None):
        """Persist the application-wide settings; leave the open project alone.

        Editing *Preferences* changes what future projects start from.  The
        project that is currently open keeps its own settings.
        """
        if isinstance(self.default_webdriver_config, dict) and isinstance(new_config, dict):
            self.default_webdriver_config.clear()
            self.default_webdriver_config.update(copy.deepcopy(new_config))
        else:
            self.default_webdriver_config = copy.deepcopy(new_config)
        if not save_app_settings(self.default_webdriver_config):
            self._show_error_dialog(
                "Could Not Save Preferences",
                "WebStudio could not write the application settings. "
                "Your changes are still applied for this session.",
            )
        # Preferences may have changed the built-in profile (the project does
        # not follow, but the header avatar must not lag behind the setting).
        self._sync_applied_builtin_profile()
        return True

    def on_ai_settings_saved(self, new_config, _new_name=None):
        """Persist the AI settings; they are application-wide.

        The config dict is updated *in place* so the dialog, which holds the
        same object, keeps writing to the live config on every edit.
        """
        if isinstance(self.ai_config, dict) and isinstance(new_config, dict):
            self.ai_config.clear()
            self.ai_config.update(copy.deepcopy(new_config))
        else:
            self.ai_config = copy.deepcopy(new_config)
        if not save_ai_settings(self.ai_config):
            self._show_error_dialog(
                "Could Not Save AI Settings",
                "WebStudio could not write the AI settings. "
                "Your changes are still applied for this session.",
            )
        return True

    def on_open_project_settings(self):
        """Open this project's settings: browser/profile, name and lock."""
        if self.is_running:
            return
        if self.refuse_edit():
            return
        self.open_settings_window("project_settings")

    def project_name(self):
        """The current project's bare name (file name without extension)."""
        return os.path.basename(self.state_file_path).removesuffix(".webstudio")

    def on_project_settings_saved(self, new_config, _new_name=None):
        """Apply project settings to this project only (rename handled apart).

        The config dict is updated *in place* so the dialog, which holds the
        same object, keeps writing to the live project config on every edit.
        """
        if isinstance(self.webdriver_config, dict) and isinstance(new_config, dict):
            self.webdriver_config.clear()
            self.webdriver_config.update(copy.deepcopy(new_config))
        else:
            self.webdriver_config = copy.deepcopy(new_config)
        self._sync_applied_builtin_profile()
        return self.save_app_state()

    def rename_current_project(self, new_name):
        """Rename the open project's file, keeping the backup and open path in sync.

        Returns ``True`` on success.  The old file is only replaced by an atomic
        move, and the previous contents remain available as its ``.bak``.
        """
        if not _is_safe_project_name(new_name):
            self._show_error_dialog(
                "Invalid Project Name",
                "Use a single file name without '/' or '\\' characters.",
            )
            return False
        directory = os.path.dirname(self.state_file_path) or "."
        new_path = os.path.join(directory, f"{new_name}.webstudio")
        if os.path.abspath(new_path) == os.path.abspath(self.state_file_path):
            return True
        if os.path.exists(new_path):
            self._show_error_dialog(
                "Project Already Exists",
                f"A project named '{new_name}' already exists:\n{new_path}\n\n"
                "Choose a different name.",
            )
            return False
        try:
            backup_state_file(self.state_file_path, reason="before-rename")
            import shutil
            shutil.move(self.state_file_path, new_path)
        except Exception as exc:
            self._show_error_dialog(
                "Could Not Rename Project",
                f"The project could not be renamed:\n{exc}",
            )
            return False
        # Move the rotating backup alongside, so the renamed project keeps its
        # safety net instead of leaving it orphaned under the old name.
        old_bak = self.state_file_path + ".bak"
        if os.path.exists(old_bak):
            try:
                import shutil
                shutil.move(old_bak, new_path + ".bak")
            except Exception as exc:
                print(f"Could not move project backup: {exc}")
        self.state_file_path = new_path
        return True

    def open_settings_window(self, initial="project_manager"):
        """Open (or raise) the Settings window with its sidebar of pages."""
        existing = getattr(self, "_settings_window", None)
        if existing is not None:
            try:
                existing.present()
                existing.select(initial)
                return existing
            except Exception:
                # The window was closed/destroyed; fall through and rebuild.
                self._settings_window = None
        window = SettingsWindow(self, initial=initial)
        self._settings_window = window
        window.connect("close-request",
                       lambda w: (setattr(self, "_settings_window", None), False)[1])
        window.present()
        return window

    def on_open_add_dialog(self, button):
        if self.is_running or self.refuse_edit():
            return
        self.active_parent_list = self.actions
        dialog = AddActionDialog(parent=self, on_action_selected=lambda: None)
        dialog.present()

    def add_child_to_block(self, block_obj):
        if self.is_running or self.refuse_edit():
            return
        # Make sure the block is open so the child being added (and its highlight
        # animation) is actually visible.
        block_obj["collapsed"] = False
        self.active_parent_list = block_obj.setdefault("children", [])
        dialog = AddActionDialog(parent=self, on_action_selected=lambda: None)
        dialog.present()

    def remove_action(self, target_list, action_obj):
        if self.is_running or self.refuse_edit():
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
        if self.is_running or self.refuse_edit():
            return
        # The dialog works on its own copy.  Saving writes a command line
        # for the command engine, which changes the live action in place;
        # cancelling therefore leaves it untouched.
        dialog = EditActionDialog(
            parent=self, action_item=action_obj, is_new=False)
        dialog.present()

    def rebuild_list_box(self):
        ensure_action_ids(self.actions)
        while child := self.list_box.get_first_child():
            self.list_box.remove(child)

        # While running, force the ancestors of the highlighted action open so the
        # pulse animation is actually on screen.  The stored `collapsed` state is
        # left untouched (this is a display-only override).
        self.running_ancestors = self._compute_running_ancestors() if self.is_running else set()
        self.current_running_widget = None

        populate_action_level(self, self.actions, self.list_box, level=0)

    def _compute_running_ancestors(self):
        ancestors = set()
        target = self.current_running_action
        if target is None:
            return ancestors

        def walk(lst):
            for obj in lst:
                if obj is target:
                    return True
                children = obj.get("children")
                if children and walk(children):
                    ancestors.add(id(obj))
                    return True
            return False

        walk(self.actions)
        return ancestors

    def scroll_to_running_action(self):
        """Smoothly bring the currently executing action into view."""
        widget = self.current_running_widget
        if widget is None:
            return False
        self._scroll_anim = scroll_child_into_view(self.list_scrolled, widget)
        return False

    def handle_drag_prepare(self, obj, lst):
        if self.edits_locked():
            # No drag may start from a locked project.
            return None
        self.dragged_item = obj
        value = GObject.Value(GObject.TYPE_PYOBJECT, obj)
        return Gdk.ContentProvider.new_for_value(value)

    def _drop_would_cycle(self, target_obj):
        """Whether dropping the dragged action on ``target_obj`` makes a loop.

        A block may not be put inside itself or one of its own descendants:
        the first drop would detach the subtree from the root and then make
        every later walk of the workflow recurse forever.
        """
        item = getattr(self, "dragged_item", None)
        return bool(
            item is not None
            and (item is target_obj or commands.holds(item, target_obj))
        )

    def _drop_by_command(self, target_obj, place):
        """Put the dragged action where it was dropped, through a command.

        A drop and a palette line mean the same thing, so both go through the
        command engine: it validates the move, records one undo step, saves the
        project and repaints the list.
        """
        item = getattr(self, "dragged_item", None)
        if self.edits_locked() or item is None or self._drop_would_cycle(target_obj):
            return False
        item_id = str(item.get("id") or "")
        target_id = str(target_obj.get("id") or "")
        if not item_id or not target_id:
            return False

        if place == "inside":
            pieces = ("actions", "parent", item_id, target_id)
        else:
            pieces = ("actions", f"move_{place}", item_id, target_id)
        line = commands.SEPARATOR.join(
            commands.escape_piece(piece) for piece in pieces)

        self.flash_action = item
        try:
            message = command_handlers.carry_out(self, line)
        except commands.CommandError as exc:
            self.flash_action = None
            self.toast_overlay.add_toast(Adw.Toast.new(str(exc)))
            return False
        if message:
            self.toast_overlay.add_toast(Adw.Toast.new(message))
        return True

    def handle_drop_above(self, target_list, target_obj, value):
        return self._drop_by_command(target_obj, "above")

    def handle_drop_below(self, target_list, target_obj, value):
        return self._drop_by_command(target_obj, "under")

    def handle_drop_center(self, target_obj, value):
        return self._drop_by_command(target_obj, "inside")

    def toggle_collapse(self, action_obj, holder=None):
        """Flip a block's collapsed flag.

        When the caller passes the per-row ``holder`` (with the ``revealer`` and
        ``btn`` it built) the change animates instead of rebuilding the list.
        """
        collapsed = not action_obj.get("collapsed", False)
        action_obj["collapsed"] = collapsed

        holder = holder or {}
        revealer = holder.get("revealer")
        if revealer is not None:
            revealer.set_transition_duration(220)
            revealer.set_reveal_child(not collapsed)

        btn = holder.get("btn")
        if btn is not None:
            btn.set_icon_name("pan-end-symbolic" if collapsed else "pan-down-symbolic")

        self.save_app_state()

    def set_app_interactive(self, interactive):
        # A locked project stays read-only even after an automation finishes.
        editable = interactive and not self.edits_locked()
        self.list_add_btn.set_sensitive(editable)
        self.center_add_btn.set_sensitive(editable)
        settings_btn = getattr(self, "settings_btn", None)
        if settings_btn is not None:
            settings_btn.set_sensitive(interactive)
        self.var_type_dropdown.set_sensitive(editable)
        self.add_var_btn.set_sensitive(editable)
        self.rebuild_var_list()
        self.rebuild_list_box()

    def edits_locked(self):
        """True while the open project is locked against edits."""
        return bool(getattr(self, "project_locked", False))

    def refuse_edit(self):
        """Explain why an edit was blocked.  Returns True when locked.

        Every mutating entry point funnels through this, so a locked project
        can never be changed even if a code path misses the visual feedback.
        """
        if not self.edits_locked():
            return False
        toast = Adw.Toast.new("This project is locked. Unlock it to edit.")
        self.toast_overlay.add_toast(toast)
        return True

    def apply_project_lock(self):
        """Reflect the lock state on the header button and editing controls."""
        locked = self.edits_locked()
        self.lock_btn.set_icon_name("changes-prevent-symbolic" if locked else "changes-allow-symbolic")
        self.lock_btn.set_tooltip_text(
            "Unlock Editing on This Project" if locked else "Lock Editing on This Project"
        )
        self.lock_btn.remove_css_class("warning")
        if locked:
            self.lock_btn.add_css_class("warning")
        # Keep an open Project Settings switch in step with the real state.
        dlg = getattr(self, "_project_settings_dialog", None)
        sync = getattr(dlg, "sync_lock_switch", None)
        if sync is not None:
            try:
                sync(locked)
            except Exception as exc:
                print(f"Could not update the project settings lock switch: {exc}")
        self.set_app_interactive(not self.is_running)

    def on_toggle_project_lock_clicked(self, button, use_command=False):
        locking = not self.edits_locked()
        heading = "Lock This Project?" if locking else "Unlock This Project?"
        body = (
            "Actions and variables become read-only, so a working automation "
            "cannot be damaged by a stray click, drag or delete. Running the "
            "automation and the embedded browser keep working."
            if locking else
            "Editing becomes possible again. Any change you make is saved to "
            "the project file like usual."
        )
        dialog = Adw.MessageDialog(
            transient_for=self,
            heading=heading,
            body=body,
        )
        dialog.add_response("cancel", "Cancel")
        # Only the chosen action is added, so only it gets an appearance.
        confirm_id = "lock" if locking else "unlock"
        dialog.add_response(confirm_id, "Lock" if locking else "Unlock")
        dialog.set_response_appearance(
            confirm_id,
            Adw.ResponseAppearance.SUGGESTED if locking
            else Adw.ResponseAppearance.DESTRUCTIVE,
        )
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(dlg, response_id):
            if response_id == "cancel":
                # Snap an open Project Settings switch back to the real state.
                self.apply_project_lock()
                return
            if use_command:
                # The Project Settings switch goes through the same command
                # as the palette; the header button keeps its direct path.
                line = commands.settings_command([
                    ("lock", "true" if locking else "false"),
                ])
                if not self.run_edit_command(
                        line, context={"from_settings_dialog": True}):
                    self.apply_project_lock()
                return
            self.project_locked = locking
            self.apply_project_lock()
            # Persist right away: the whole point of locking is that it sticks
            # across restarts, and a save failure must not silently drop it
            # (save_app_state reports the failure and keeps the flag set).
            self.save_app_state()
            toast = Adw.Toast.new(
                "Project locked. Editing is disabled." if locking
                else "Project unlocked. Editing is enabled."
            )
            self.toast_overlay.add_toast(toast)

        dialog.connect("response", on_response)
        dialog.present()

    def reset_app_data(self):
        # A locked project is protected from the nuclear option too: unlocking
        # is an explicit, confirmed step, wiping is not.
        if self.refuse_edit():
            return
        # The runner holds references to the live action list and variables.
        # Replacing them underneath a run would make the next step read a
        # half-reset project, so the reset waits for the run to stop.
        if self.is_running:
            self.toast_overlay.add_toast(Adw.Toast.new(
                "Stop the automation before resetting the application."))
            return
        # Keep the pre-reset project instead of deleting it outright.  The
        # timestamped copy is made before the reset is written, so it survives
        # any number of subsequent saves.  If it cannot be made, do not reset:
        # the user asked for a recoverable reset, not an irreversible wipe.
        backup = None
        try:
            backup = backup_state_file(self.state_file_path, reason="before-reset")
        except Exception as e:
            self._show_error_dialog(
                "Could Not Back Up Project",
                f"The application was not reset because the current project could not "
                f"be backed up first:\n\n{e}",
            )
            return

        self.push_undo_state()
        self.actions = []
        self.variables = copy.deepcopy(self.default_variables)
        self.runtime_variables = copy.deepcopy(self.variables)
        self.webdriver_config = copy.deepcopy(self.default_webdriver_config)

        self.rebuild_var_list(animate=True)
        self.rebuild_list_box()
        self.main_stack.set_visible_child_name("empty")

        # Also re-homes the browser panel if the reset changed the profile.
        if not self.on_webdriver_config_saved():
            return

        if backup:
            message = f"Application reset. Previous project backed up to {os.path.basename(backup)}."
        else:
            message = "Application has been reset to defaults."
        toast = Adw.Toast.new(message)
        self.toast_overlay.add_toast(toast)

    def _unique_var_name(self, base_name, container=None):
        """Return a name that does not overwrite an existing variable/key."""
        container = self.variables if container is None else container
        if not isinstance(container, dict):
            return base_name
        candidate = base_name
        counter = 1
        while candidate in container:
            candidate = f"{base_name}_{counter}"
            counter += 1
        return candidate

    def create_variables_content_widget(self):
        side_content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        side_content.add_css_class("variables-sidebar")
        side_content.set_margin_top(10)
        side_content.set_margin_bottom(10)
        side_content.set_margin_start(10)
        side_content.set_margin_end(10)

        add_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        
        self.var_type_dropdown = Gtk.DropDown.new(
            Gtk.StringList.new(list(variable_module.TYPE_MENU_LABELS)),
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

        # The variables list overlays only part of the editor, but it can still
        # hide the left edge of the actions, so it gets the same panel-exit
        # affordance as the browser panel.  Shown only while overlaying.
        self.var_sidebar_back_btn = Gtk.Button(icon_name="edit-undo-symbolic")
        self.var_sidebar_back_btn.set_tooltip_text("Return to the Actions Editor")
        self.var_sidebar_back_btn.add_css_class("panel-exit")
        self.var_sidebar_back_btn.connect(
            "clicked", lambda *_: self.main_split_view.set_show_sidebar(False)
        )
        self.var_sidebar_back_btn.set_visible(False)
        self.var_sidebar_header.pack_start(self.var_sidebar_back_btn)

        self.var_detach_btn = Gtk.Button(icon_name="focus-top-bar-symbolic")
        self.var_detach_btn.set_tooltip_text("Detach Variables Panel into Separate Window")
        self.var_detach_btn.connect("clicked", self.on_var_detach_toggle_clicked)
        self.var_sidebar_header.pack_end(self.var_detach_btn)

        self.var_sidebar_toolbar.add_top_bar(self.var_sidebar_header)

        self.var_content_widget = self.create_variables_content_widget()
        self.var_sidebar_toolbar.set_content(self.var_content_widget)

    def on_reset_runtime_variables(self, button):
        self.runtime_variables = dict(self.variables)
        self.rebuild_var_list(animate=True)
        self.var_reset_btn.set_visible(False)
        toast = Adw.Toast.new("Runtime variables reset successfully.")
        self.toast_overlay.add_toast(toast)
