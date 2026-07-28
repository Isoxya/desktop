# -*- coding: utf-8 -*-
"""Building the window shell, its header, its content and its final state."""

import copy
import queue
import threading
import weakref

from gi.repository import Gtk, Adw, GLib, Gio

from webstudio.app.application_state import ApplicationState
from webstudio.settings.defaults import (
    DEFAULT_PROJECT_CONFIG, DEFAULT_VARIABLES,
)
from webstudio.settings.ui.forms.browser_profile import WebDriverConfigDialog
from webstudio.ui.shell.styles import install_window_css
from webstudio import variables as variable_module


class WindowBuildMixin:

    def _build_window_shell(self):

        install_window_css()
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
        self.overlay_split_view.set_sidebar_width_fraction(0.4)
        self.overlay_split_view.set_show_sidebar(False)
        self.overlay_split_view.connect("notify::show-sidebar", self.on_browser_sidebar_notify_show)
        self.toast_overlay.set_child(self.overlay_split_view)

        self.setup_browser_sidebar()

        self.main_split_view = Adw.OverlaySplitView()
        self.main_split_view.set_sidebar_position(Gtk.PackType.START)
        self.main_split_view.set_min_sidebar_width(self.VAR_SIDEBAR_MIN_WIDTH)
        self.main_split_view.set_max_sidebar_width(self.VAR_SIDEBAR_MAX_WIDTH)
        self.main_split_view.set_show_sidebar(False)
        self.main_split_view.connect("notify::show-sidebar", self.on_var_sidebar_notify_show)
        self.overlay_split_view.set_content(self.main_split_view)
        # Assigned here so the panel layout can tell the two split views
        # apart from the moment the layout starts listening to them.

        # A collapsed split view *hides* its sidebar unless the sidebar is
        # pinned.  Pinning keeps the two decisions apart, and that is what
        # makes an overlay possible at all: `collapsed` says how a panel is
        # placed (beside the actions or on top of them) and `show-sidebar`
        # says whether it is there at all.
        self.overlay_split_view.set_pin_sidebar(True)
        self.main_split_view.set_pin_sidebar(True)

        # Which panels are open.  These only record what the user asked for;
        # `_apply_panel_layout` is the only thing that decides where they go.
        self._vars_shown = False
        self._vars_overlay_requested = False
        self._browser_shown = False
        self._applying_panel_layout = False
        self._setup_panel_layout(self.main_split_view)

        # Deep copies: the defaults contain nested lists/dicts, and a project
        # must never mutate the shared template (or another project).
        self.default_variables = variable_module.as_variable_lists(
            copy.deepcopy(DEFAULT_VARIABLES))
        # Browser/profile choices are project-only: a new project always starts
        # with the embedded browser and its Default profile.  Execution limits
        # are application-wide, while AI and UI settings are shared too.
        self.application_state = ApplicationState()
        self.default_project_config = copy.deepcopy(DEFAULT_PROJECT_CONFIG)
        self.default_webdriver_config = self.application_state.webdriver_config
        self.ai_config = self.application_state.ai_config
        self.ui_preferences = self.application_state.ui_preferences

        self.collapsed_vars = set()
        self.var_filter_text = ""

        self.undo_stack = []
        self.redo_stack = []
        # The shared log of commands run by the palette, the AI and dialogs.
        self.command_history = []
        self._command_history_seq = 0
        self.clipboard_action = None

        self._close_dialog_open = False
        self._save_error_path = None
        # Browser-profile snapshots run on a worker thread (zipping a profile
        # on the GTK main loop froze the window); these track the single
        # in-flight write and the requests that arrived while it ran.
        self._profile_autosave_id = None
        self._profile_sync_running = False
        self._profile_sync_again = False
        self._profile_sync_callbacks = []
        self._close_after_profiles = False
        # Start from defaults and the last project path.  The project itself is
        # read on a worker after the window is on screen, so a large archive
        # does not delay the first frame.
        self._prepare_initial_load()
        # The profile the browser panel currently runs on; a settings change
        # compares against it to know when the tabs must be rebuilt.
        self._applied_builtin_profile = self.builtin_profile_name()

    def _build_window_header(self):
        key_controller = Gtk.EventControllerKey.new()
        key_controller.connect("key-pressed", self.on_key_pressed)
        self.add_controller(key_controller)

        self.setup_variables_sidebar()
        self.main_split_view.set_sidebar(self.var_sidebar_toolbar)

        self.content_toolbar = Adw.ToolbarView()
        self.header_bar = Adw.HeaderBar()
        self.content_toolbar.add_top_bar(self.header_bar)

        self.var_sidebar_toggle_btn = Gtk.Button(icon_name="sidebar-show-symbolic")
        self.var_sidebar_toggle_btn.set_tooltip_text("Show or Hide the Variables Sidebar")
        self.var_sidebar_toggle_btn.connect("clicked", self.on_toggle_var_sidebar)
        self.header_bar.pack_start(self.var_sidebar_toggle_btn)

        # Project Manager and Save moved: projects are switched from the
        # Settings window, and every edit auto-saves, so no header buttons.

        # Editing lock.  A locked project stays fully runnable and browsable,
        # but actions and variables become read-only, so a working automation
        # cannot be damaged by a stray click, drag or delete.  The toggle now
        # lives in Configure; this button stays off-screen but keeps the
        # state/icon bookkeeping (and the lock flow) in one place.
        self.lock_btn = Gtk.Button(icon_name="changes-allow-symbolic")
        self.lock_btn.set_tooltip_text("Lock Editing on This Project")
        self.lock_btn.connect("clicked", self.on_toggle_project_lock_clicked)
        self.lock_btn.set_visible(False)

        # The cog is the single entry point to everything except project
        # settings: Project Manager, Profile Manager, Preferences, Shortcuts.
        # The actions below stay registered so shortcuts and tests can still
        # drive them, they just no longer hang off a hamburger menu.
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

        action_palette = Gio.SimpleAction.new("open_command_palette", None)
        action_palette.connect("activate",
                               lambda _action, _parameter: self.toggle_command_palette())
        self.add_action(action_palette)
        application = self.get_application()
        if application is not None:
            application.set_accels_for_action(
                "win.open_command_palette", ["<Ctrl>k"])

        # The palette itself lies over the window, ready to be called up.
        self.setup_command_palette(self.window_overlay)

        action_pm = Gio.SimpleAction.new("open_project_manager", None)
        action_pm.connect("activate", lambda _action, _parameter: self.open_settings_window("project_manager"))
        self.add_action(action_pm)

        action_ps = Gio.SimpleAction.new("open_project_settings", None)
        action_ps.connect(
            "activate",
            lambda _action, _parameter: self.show_center_view("configure"))
        self.add_action(action_ps)

        action_prm = Gio.SimpleAction.new("open_profile_manager", None)
        action_prm.connect("activate", lambda _action, _parameter: self.open_settings_window("profile_manager"))
        self.add_action(action_prm)

        action_cfg = Gio.SimpleAction.new("open_webdriver_config", None)
        action_cfg.connect("activate", lambda _action, _parameter: self.open_settings_window("preferences"))
        self.add_action(action_cfg)

        action_sc = Gio.SimpleAction.new("open_shortcuts", None)
        action_sc.connect("activate", lambda _action, _parameter: self.open_settings_window("shortcuts"))
        self.add_action(action_sc)

        action_ai = Gio.SimpleAction.new("open_ai_settings", None)
        action_ai.connect("activate", lambda _action, _parameter: self.open_settings_window("ai_settings"))
        self.add_action(action_ai)

        action_settings = Gio.SimpleAction.new("open_settings", None)
        action_settings.connect("activate", lambda _action, _parameter: self.open_settings_window())
        self.add_action(action_settings)

        self.browser_sidebar_toggle_btn = Gtk.Button(icon_name="web-browser-symbolic")
        self.browser_sidebar_toggle_btn.set_tooltip_text("Show or Hide the Embedded Browser Sidebar")
        self.browser_sidebar_toggle_btn.connect("clicked", self.on_toggle_browser_sidebar)
        self.header_bar.pack_end(self.browser_sidebar_toggle_btn)

        # The command palette sits on the end side, beside the browser button.
        self.header_bar.pack_end(self.search_btn)

    def _build_window_content(self):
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
        self.actions_view = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.actions_view.set_vexpand(True)

        clamp = Adw.Clamp(maximum_size=780)
        clamp.set_margin_top(0)
        clamp.set_margin_bottom(0)
        clamp.set_margin_start(0)
        clamp.set_margin_end(0)
        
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

        loading_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        loading_box.set_valign(Gtk.Align.CENTER)
        loading_box.set_halign(Gtk.Align.CENTER)
        self.loading_spinner = Gtk.Spinner()
        self.loading_spinner.set_size_request(36, 36)
        loading_box.append(self.loading_spinner)
        loading_box.append(Gtk.Label(label="Loading project…"))
        self.main_stack.add_named(loading_box, "loading")

        # The startup project is read on a worker thread.  Show the spinner
        # until it arrives instead of blocking the first frame.
        self.main_stack.set_visible_child_name("loading")

        clamp.set_child(self.main_stack)
        self.actions_view.append(clamp)

        # The run journal is the execution record: a compact timeline of the
        # run's lifecycle statuses and top-level actions.  The opening status
        # sits above the first action and the terminal status sits below the
        # last one.
        self.journal_action_rows = {}
        self.journal_status_rows = []
        self.journal_panel = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.journal_panel.add_css_class("journal-panel")

        journal_header = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        journal_header.set_margin_top(6)
        journal_header.set_margin_start(12)
        journal_header.set_margin_end(12)
        self.journal_title_label = Gtk.Label(label="Run Journal")
        self.journal_title_label.add_css_class("journal-title")
        self.journal_title_label.set_halign(Gtk.Align.START)
        journal_header.append(self.journal_title_label)
        self.journal_status_label = Gtk.Label(label="No run yet")
        self.journal_status_label.add_css_class("journal-status")
        self.journal_status_label.add_css_class("dim-label")
        self.journal_status_label.set_halign(Gtk.Align.END)
        self.journal_status_label.set_hexpand(True)
        journal_header.append(self.journal_status_label)
        self.journal_panel.append(journal_header)

        self.journal_timeline = Gtk.ListBox()
        self.journal_timeline.set_selection_mode(Gtk.SelectionMode.NONE)
        self.journal_timeline.add_css_class("boxed-list")
        self.journal_timeline.add_css_class("journal-timeline")
        self.journal_timeline.set_margin_start(12)
        self.journal_timeline.set_margin_end(12)
        self.journal_timeline.set_margin_top(2)
        self.journal_timeline.set_margin_bottom(6)

        self.journal_scrolled = Gtk.ScrolledWindow()
        self.journal_scrolled.set_child(self.journal_timeline)
        self.journal_scrolled.set_size_request(-1, 180)
        self.journal_scrolled.set_policy(
            Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.journal_scrolled.add_css_class("journal-scroll")
        self.journal_panel.append(self.journal_scrolled)

        # Revealer so expanding/collapsing the journal slides instead of snapping.
        self.journal_revealer = Gtk.Revealer()
        self.journal_revealer.set_transition_type(
            Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.journal_revealer.set_transition_duration(250)
        self.journal_revealer.set_reveal_child(False)
        self.journal_revealer.set_child(self.journal_panel)

        # The command history uses the same compact timeline styling as the
        # run journal: a boxed list of small rows inside a bottom panel.
        self.command_history_list = Gtk.ListBox()
        self.command_history_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.command_history_list.add_css_class("boxed-list")
        self.command_history_list.add_css_class("command-history-list")
        self.command_history_list.set_margin_start(12)
        self.command_history_list.set_margin_end(12)
        self.command_history_list.set_margin_top(6)
        self.command_history_list.set_margin_bottom(6)

        self.command_history_scrolled = Gtk.ScrolledWindow()
        self.command_history_scrolled.set_child(self.command_history_list)
        self.command_history_scrolled.set_size_request(-1, 160)
        self.command_history_scrolled.set_policy(
            Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.command_history_scrolled.add_css_class(
            "command-history-scroll")

        self.command_history_panel = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.command_history_panel.add_css_class("command-history-panel")

        history_header = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        history_header.set_margin_top(6)
        history_header.set_margin_start(12)
        history_header.set_margin_end(12)
        self.command_history_title_label = Gtk.Label(
            label="Command History")
        self.command_history_title_label.add_css_class(
            "command-history-title")
        self.command_history_title_label.set_halign(Gtk.Align.START)
        history_header.append(self.command_history_title_label)
        self.command_history_status_label = Gtk.Label(
            label="No commands yet")
        self.command_history_status_label.add_css_class(
            "command-history-status")
        self.command_history_status_label.add_css_class("dim-label")
        self.command_history_status_label.set_halign(Gtk.Align.END)
        self.command_history_status_label.set_hexpand(True)
        history_header.append(self.command_history_status_label)
        self.command_history_panel.append(history_header)
        self.command_history_panel.append(self.command_history_scrolled)

        self.command_history_revealer = Gtk.Revealer()
        self.command_history_revealer.set_transition_type(
            Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.command_history_revealer.set_transition_duration(250)
        self.command_history_revealer.set_reveal_child(False)
        self.command_history_revealer.set_child(self.command_history_panel)

        self.status_bar_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.status_bar_box.add_css_class("status-bar")

        self.play_btn = Gtk.Button(label="Run Automation")
        self.play_btn.set_icon_name("media-playback-start-symbolic")
        self.play_btn.set_tooltip_text("Run the automation workflow")
        self.play_btn.add_css_class("suggested-action")
        self.play_btn.add_css_class("pill")
        self.play_btn.connect("clicked", self.on_play_stop_clicked)
        self.status_bar_box.append(self.play_btn)

        self.pause_btn = Gtk.Button(icon_name="media-playback-pause-symbolic")
        self.pause_btn.set_tooltip_text("Pause/Resume Execution")
        for css_class in ("flat", "circular", "status-square-button"):
            self.pause_btn.add_css_class(css_class)
        self.pause_btn.set_size_request(30, 30)
        self.pause_btn.set_sensitive(False)
        self.pause_btn.set_visible(False)
        self.pause_btn.connect("clicked", self.on_pause_clicked)
        self.status_bar_box.append(self.pause_btn)

        # After a successful run the pause button is replaced by this one,
        # while the red stop button turns into the "finish" button.
        self.play_again_btn = Gtk.Button(label="Play Again")
        self.play_again_btn.set_icon_name("media-playback-start-symbolic")
        self.play_again_btn.set_tooltip_text("Run the workflow again from the start")
        self.play_again_btn.add_css_class("pill")
        self.play_again_btn.connect("clicked", self.on_play_again_clicked)
        self.play_again_btn.set_visible(False)
        self.status_bar_box.append(self.play_again_btn)

        # Recovery choices sit beside Pause and Stop, where the user is
        # already looking when a run stops.  They stay hidden until needed.
        self.recovery_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.recovery_box.set_visible(False)
        self.retry_failed_btn = Gtk.Button(icon_name="view-refresh-symbolic")
        self.retry_failed_btn.set_tooltip_text(
            "Retry from the action that failed")
        for css_class in ("flat", "circular", "status-square-button"):
            self.retry_failed_btn.add_css_class(css_class)
        self.retry_failed_btn.set_size_request(30, 30)
        self.retry_failed_btn.connect(
            "clicked", self.on_retry_failed_clicked)
        self.recovery_box.append(self.retry_failed_btn)
        self.skip_failed_btn = Gtk.Button(
            icon_name="media-skip-forward-symbolic")
        self.skip_failed_btn.set_tooltip_text(
            "Skip the failed action and continue the run")
        for css_class in ("flat", "circular", "status-square-button"):
            self.skip_failed_btn.add_css_class(css_class)
        self.skip_failed_btn.set_size_request(30, 30)
        self.skip_failed_btn.connect("clicked", self.on_skip_failed_clicked)
        self.recovery_box.append(self.skip_failed_btn)
        self.status_bar_box.append(self.recovery_box)

        # Debug controls appear only while paused at a breakpoint or step.
        self.debug_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.debug_box.add_css_class("debug-box")
        self.debug_box.set_visible(False)
        self.debug_continue_btn = self._debug_button(
            "media-playback-start-symbolic", "Continue (F5)", "continue")
        self.debug_box.append(self.debug_continue_btn)
        self.step_over_btn = self._debug_button(
            "go-down-symbolic", "Step Over (F10)", "over")
        self.debug_box.append(self.step_over_btn)
        self.step_into_btn = self._debug_button(
            "go-next-symbolic", "Step Into (F11)", "into")
        self.debug_box.append(self.step_into_btn)
        self.step_out_btn = self._debug_button(
            "go-up-symbolic", "Step Out (Shift+F11)", "out")
        self.debug_box.append(self.step_out_btn)
        self.status_bar_box.append(self.debug_box)

        self.status_label = Gtk.Label(label="Ready")
        self.status_label.set_halign(Gtk.Align.START)
        self.status_label.set_hexpand(True)
        self.status_label.set_ellipsize(3)
        self.status_label.set_single_line_mode(True)
        self.status_label.set_max_width_chars(32)
        self.status_bar_box.append(self.status_label)

        # The newest command is always visible here.  The History button
        # reveals the full shared log, including commands from the AI and
        # dialogs, which never pass through the palette.
        self.command_status_label = Gtk.Label(label="No commands in session")
        self.command_status_label.add_css_class("command-status")
        self.command_status_label.add_css_class("dim-label")
        self.command_status_label.set_halign(Gtk.Align.FILL)
        self.command_status_label.set_hexpand(True)
        self.command_status_label.set_ellipsize(3)
        self.command_status_label.set_single_line_mode(True)
        self.command_status_label.set_max_width_chars(32)
        self.command_status_label.set_tooltip_text(
            "Commands run by you, the AI, or a dialog appear here.")
        self.status_bar_box.append(self.command_status_label)

        self.report_btn = Gtk.Button(
            icon_name="document-open-recent-symbolic")
        self.report_btn.add_css_class("flat")
        self.report_btn.set_tooltip_text("Show Run Report")
        self.report_btn.connect("clicked", self.on_show_run_report_clicked)
        self.status_bar_box.append(self.report_btn)

        self.expand_journal_btn = Gtk.Button(icon_name="go-up-symbolic")
        self.expand_journal_btn.add_css_class("flat")
        self.expand_journal_btn.set_tooltip_text("Expand Journal")
        self.expand_journal_btn.connect(
            "clicked", self.on_expand_journal_clicked)
        self.status_bar_box.append(self.expand_journal_btn)

        self.history_btn = Gtk.Button(icon_name="view-list-ordered-symbolic")
        self.history_btn.add_css_class("flat")
        self.history_btn.set_tooltip_text("Show Command History")
        self.history_btn.connect("clicked", self.on_command_history_clicked)
        self.status_bar_box.append(self.history_btn)

        # The action editor and the AI prompt share the central view.  The
        # switcher sits in the header bar where the window title used to be,
        # and the chat's clear button only appears on its page.
        self.center_view_stack = Gtk.Stack()
        self.center_view_stack.set_vexpand(True)
        self.center_view_stack.set_transition_type(
            Gtk.StackTransitionType.CROSSFADE)
        self.center_view_stack.set_transition_duration(220)
        # Configure is built on first use: the project-settings form scans the
        # browser installation, and startup should not wait for that.
        self.configure_view = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.configure_view.set_vexpand(True)
        self._configure_page = None
        self._configure_dialog = None
        self.center_view_stack.add_titled(
            self.configure_view, "configure", "Configure")
        self.center_view_stack.add_titled(
            self.actions_view, "actions", "Edit")
        self.center_view_stack.add_titled(
            self._build_ai_view(), "ai", "Prompt")
        self.center_view_stack.set_visible_child_name("actions")
        self.center_view_stack.connect(
            "notify::visible-child", self._on_center_view_changed)

        self.center_view_switcher = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        self.center_view_switcher.add_css_class("view-switcher")
        self.center_view_switcher.set_halign(Gtk.Align.CENTER)
        self.center_view_switcher.set_valign(Gtk.Align.CENTER)

        self.view_configure_btn = Gtk.ToggleButton(
            icon_name="applications-system-symbolic")
        self.view_configure_btn.set_tooltip_text("Configure this project")
        self.view_configure_btn.connect(
            "toggled",
            lambda button: self._on_view_switcher_toggled(button, "configure"))
        self.view_edit_btn = Gtk.ToggleButton(label="Edit")
        self.view_edit_btn.set_tooltip_text("Edit actions")
        self.view_edit_btn.connect(
            "toggled",
            lambda button: self._on_view_switcher_toggled(button, "actions"))
        self.view_prompt_btn = Gtk.ToggleButton(label="Prompt")
        self.view_prompt_btn.set_tooltip_text("Prompt the AI")
        self.view_prompt_btn.connect(
            "toggled",
            lambda button: self._on_view_switcher_toggled(button, "ai"))
        self.view_edit_btn.set_group(self.view_prompt_btn)
        self.view_configure_btn.set_group(self.view_prompt_btn)
        self.view_edit_btn.set_active(True)
        self.center_view_switcher.append(self.view_configure_btn)
        self.center_view_switcher.append(self.view_edit_btn)
        self.center_view_switcher.append(self.view_prompt_btn)

        self.header_bar.set_title_widget(self.center_view_switcher)
        self.header_bar.pack_end(self.ai_clear_btn)
        main_content_box.append(self.center_view_stack)
        self._sync_center_view_controls()

        # The journal and command history sit outside the view stack so they
        # can stay open over either the editor or the AI prompt without
        # forcing the user back to the editor.
        main_content_box.append(self.journal_revealer)
        main_content_box.append(self.command_history_revealer)
        main_content_box.append(self.status_bar_box)

        self.content_toolbar.set_content(main_content_box)
        self.main_split_view.set_content(self.content_toolbar)

    def _ensure_configure_view(self):
        """Build the embedded project-settings page on first use."""
        if self._configure_page is not None:
            return
        page = self._build_configure_view()
        self.configure_view.append(page)
        self._configure_page = page

    def _build_configure_view(self):
        """Create the project settings form and detach its standalone page."""
        win = self
        proj_name = win.project_name()
        dlg = WebDriverConfigDialog(
            parent=win,
            # The form must not change the live project until its command has
            # gone through the command engine.
            config_dict=copy.deepcopy(win.webdriver_config),
            on_saved=win.on_project_settings_saved,
            mode=WebDriverConfigDialog.MODE_PROJECT,
            project_name=proj_name,
            project_locked=win.edits_locked(),
            on_lock_toggle=lambda button: win.on_toggle_project_lock_clicked(
                button, use_command=True),
            title=f"Configure — {proj_name}",
        )
        # The detached page keeps the dialog alive through signal handlers.
        # Keep a strong reference while it is embedded and a weak one for the
        # lock-state sync, matching the old Settings page behaviour.
        self._configure_dialog = dlg
        self._project_settings_ref = weakref.ref(dlg)
        page = dlg.build_page()
        parent = page.get_parent()
        if isinstance(parent, Adw.ToolbarView):
            parent.set_content(None)
        elif isinstance(parent, Gtk.ScrolledWindow):
            parent.set_child(None)
        elif parent is not None:
            parent.remove(page)
        page.set_vexpand(True)
        return page

    def refresh_project_settings(self):
        """Rebuild the embedded Configure page after an external change."""
        page = getattr(self, "_configure_page", None)
        if page is None:
            return
        parent = page.get_parent()
        if parent is not None:
            parent.remove(page)
        self._configure_page = None
        self._configure_dialog = None
        self._ensure_configure_view()

    def _debug_button(self, icon_name, tooltip, mode):
        """One compact button for the paused-run debug toolbar."""
        button = Gtk.Button(icon_name=icon_name)
        button.add_css_class("flat")
        button.add_css_class("circular")
        button.set_tooltip_text(tooltip)
        button.set_focus_on_click(False)
        button.connect("clicked", lambda _button: self._debug_step(mode))
        return button

    def _finish_window_setup(self):
        # Both sidebars and both close buttons exist now: put the buttons in
        # step with the current (possibly already collapsed) state.
        self._sync_sidebar_back_buttons()
        self.active_parent_list = None
        self.last_focused_action = None
        self.detached_browser_window = None
        self.detached_var_window = None
        self.eyedropper_active = False
        self.is_recording = False
        self._tab_event_from_code = False
        self._tab_event_clear_scheduled = False
        self._recreating_browser_tabs = False
        self._switching_builtin_profile = False
        self._shutting_down = False

        self.is_running = False
        self.run_failed_pending = False
        self.run_complete = False
        self.failed_run_index = None
        self.failed_run_action = None
        self.failed_run_snapshot = None
        self.failed_run_error = None
        self.skipped_count = 0
        self.run_deadline = None
        self.run_journal = None
        self.run_report = None
        self._report_dialog = None
        self._resume_dialog_open = False
        self._sync_status_bar_mode()
        self.runtime_snapshot = None
        self.active_driver = None
        self.active_process = None
        self._driver_quit_lock = threading.Lock()
        self._driver_quit_target = None
        self.is_paused = False
        self.stop_requested = False
        self.pause_cond = threading.Condition()
        self.current_running_action = None
        self.current_running_widget = None
        self.running_ancestors = set()
        self.breakpoints = set()
        self.debug_controller = None
        self.debug_paused_path = None
        self.debug_paused_depth = 0
        self.flash_action = None
        self._scroll_anim = None
        self.ui_queue = queue.Queue()
        
        self.rebuild_var_list()
        self.rebuild_list_box()
        # Debug controls are an application preference; hide them entirely
        # when they are turned off.
        self.apply_debug_options(rebuild=False)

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

        # The window is fully built; start reading the startup project.  The
        # idle callback runs after the first frame is presented.
        GLib.idle_add(self._begin_initial_load)
        GLib.timeout_add(50, self.process_ui_queue)
