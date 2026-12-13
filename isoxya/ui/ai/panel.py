# -*- coding: utf-8 -*-
"""The AI chat panel and its build helpers."""

import threading

from gi.repository import Gtk, Adw

from isoxya.ui.ai.approvals import AIApprovalsMixin
from isoxya.ui.ai.chat_view import AIChatViewMixin
from isoxya.ui.ai.common import AICommonMixin
from isoxya.ui.ai.context import AIContextMixin, ContextMeter
from isoxya.ui.ai.editing import AIEditingMixin
from isoxya.ui.ai.model import AIModelMixin
from isoxya.ui.ai.resume import AIResumeMixin
from isoxya.ui.ai.run import AIRunMixin
from isoxya.ui.ai.tool_runner import AIToolRunnerMixin
from isoxya.ui.ai.tools import AIToolsMixin
from isoxya.ui.ai.transcript import AITranscriptMixin

from isoxya.ui.icons import Icon




class AIPanelMixin(AICommonMixin, AIChatViewMixin, AIContextMixin, AIEditingMixin, AIToolsMixin, AIApprovalsMixin, AIRunMixin, AIModelMixin, AIResumeMixin, AIToolRunnerMixin, AITranscriptMixin):
    """Builds the AI view and composes the chat mixins."""

    def _ai_chat_ready(self):
        """Whether the embedded chat widgets have been built."""
        return bool(getattr(self, "ai_panel_ready", False)
                    and getattr(self, "ai_log", None) is not None)

    def _ai_chat_visible(self):
        """Whether the central view is currently showing the chat."""
        stack = getattr(self, "center_view_stack", None)
        return bool(self._ai_chat_ready()
                    and stack is not None
                    and stack.get_visible_child_name() == "ai")

    def show_center_view(self, name):
        """Switch between Configure, the action editor, and the AI prompt."""
        stack = getattr(self, "center_view_stack", None)
        if stack is None:
            return
        if name not in ("configure", "actions", "graph", "ai"):
            name = "actions"
        if name == "configure":
            ensure = getattr(self, "_ensure_configure_view", None)
            if callable(ensure):
                ensure()
        if stack.get_visible_child_name() != name:
            stack.set_visible_child_name(name)
        else:
            self._sync_center_view_controls()

    def _on_center_view_changed(self, stack, pspec):
        self._sync_center_view_controls()
        self._schedule_view_tutorial(stack.get_visible_child_name())

    def _on_view_switcher_toggled(self, button, name):
        if getattr(self, "_syncing_view_switcher", False):
            return
        if button.get_active():
            self.show_center_view(name)

    def _sync_center_view_controls(self):
        """Keep the switcher's extra controls in step with the open view."""
        stack = getattr(self, "center_view_stack", None)
        view = (stack.get_visible_child_name()
                if stack is not None else "actions")
        showing_ai = view == "ai"
        configure = getattr(self, "view_configure_btn", None)
        edit = getattr(self, "view_edit_btn", None)
        prompt = getattr(self, "view_prompt_btn", None)
        graph = getattr(self, "view_graph_btn", None)
        if configure is not None or edit is not None or prompt is not None:
            self._syncing_view_switcher = True
            try:
                if configure is not None:
                    configure.set_active(view == "configure")
                if graph is not None:
                    graph.set_active(view == "graph")
                if edit is not None:
                    edit.set_active(view == "actions")
                if prompt is not None:
                    prompt.set_active(showing_ai)
            finally:
                self._syncing_view_switcher = False
        clear = getattr(self, "ai_clear_btn", None)
        if clear is not None:
            clear.set_visible(showing_ai)
        if showing_ai:
            if getattr(self, "ai_busy", False):
                self._ai_show_run_status()
            elif self._ai_has_active_run():
                self._ai_schedule_resume()
            self._ai_scroll_soon()

    def _build_ai_view(self):
        """Build the AI prompt as a page beside the action editor."""
        self._ai_dispose_compaction_menu()
        if not hasattr(self, "ai_busy"):
            self.ai_busy = False
        if not hasattr(self, "ai_cancel"):
            self.ai_cancel = threading.Event()
        # A context summary runs independently of the agent loop, so it gets
        # its own cancellation token and never looks like a model answer.
        self._ai_cancel_context_compaction(quiet=True)
        self._ai_compact_in_progress = False
        self._ai_compact_cancel = None
        self._ai_compact_generation = getattr(
            self, "_ai_compact_generation", 0) + 1
        self._ai_context_timer_id = None
        self._ai_context_stats = {}
        self._ai_context_cache = None
        self._ai_more_state = None
        self._ai_auto_compact_signature = None
        self._ai_auto_compact_id = None
        if not hasattr(self, "_ai_browser_anchor"):
            # The tab the AI is anchored to for the current user turn.  It is
            # deliberately not persisted: tab ids do not survive a restart.
            self._ai_browser_anchor = None
        if not hasattr(self, "_ai_pending_user_messages"):
            # Messages the user sends while a run is working.  They are
            # already in the chat; this queue only marks which ones the
            # running model has not seen yet.
            self._ai_pending_user_messages = []
        if not hasattr(self, "_ai_pending_user_lock"):
            self._ai_pending_user_lock = threading.Lock()
        # The status line belongs to the view that is being built.
        self.ai_status_row = None
        self.ai_status_label = None
        self._ai_status_text = ""
        self._ai_status_phase = None
        self._ai_retry_pending = False
        self._ai_stopped_kind = None
        self._ai_status_wait_started = None
        self._ai_status_timer_id = None
        self.ai_clear_dialog = None
        self.ai_rows = {}
        self.ai_tool_parts = {}
        self.ai_batch_rows = {}

        self.ai_clear_btn = Gtk.Button(icon_name=Icon.CLEAR_ALL)
        self.ai_clear_btn.set_tooltip_text("Clear the conversation")
        self.ai_clear_btn.add_css_class("flat")
        self.ai_clear_btn.set_visible(False)
        self.ai_clear_btn.connect("clicked", self.on_ai_clear_clicked)

        self.ai_stack = Gtk.Stack()
        self.ai_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.ai_stack.set_vexpand(True)
        self.ai_stack.add_named(self._build_ai_empty(), "empty")
        self.ai_stack.add_named(self._build_ai_log(), "messages")

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        content.set_vexpand(True)
        content.append(self.ai_stack)
        content.append(self._build_ai_composer())

        clamp = Adw.Clamp(maximum_size=780)
        clamp.set_vexpand(True)
        clamp.set_margin_top(0)
        clamp.set_margin_bottom(0)
        clamp.set_margin_start(0)
        clamp.set_margin_end(0)
        clamp.set_child(content)

        self.ai_panel_ready = True
        self._ai_close_fallback_approval()
        self._ai_close_fallback_question()
        self.render_ai_chat()
        return clamp

    def _build_ai_empty(self):
        """What the panel shows before anything has been said."""
        page = Adw.StatusPage(
            icon_name=Icon.AI,
            title="Work on This Project",
            description="Ask what is in the project, or describe a change.\n"
                        "Every change is shown for your approval first.",
        )
        page.set_vexpand(True)
        page.set_valign(Gtk.Align.CENTER)
        self.ai_empty_page = page
        return page

    def _build_ai_log(self):
        """The list of what has been said."""
        self.ai_log = Gtk.ListBox()
        self.ai_log.set_selection_mode(Gtk.SelectionMode.NONE)
        self.ai_log.set_valign(Gtk.Align.START)
        self.ai_log.add_css_class("ai-chat")

        # The AI window is small enough that it needs its own margins, and the
        # messages must not stretch the whole width.
        self.ai_log.set_margin_start(8)
        self.ai_log.set_margin_end(8)
        self.ai_log.set_margin_top(4)
        self.ai_log.set_margin_bottom(4)

        # Older messages are built on demand into small lists above the log,
        # so adding them moves a few rows instead of every row of the chat.
        self.ai_history = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.ai_history.set_margin_start(8)
        self.ai_history.set_margin_end(8)
        self.ai_history.set_margin_top(4)
        self.ai_earlier_list = Gtk.ListBox()
        self.ai_earlier_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.ai_earlier_list.add_css_class("ai-chat-chunk")
        self.ai_earlier_list.set_visible(False)
        self.ai_history.append(self.ai_earlier_list)
        transcript = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        transcript.append(self.ai_history)
        transcript.append(self.ai_log)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_child(transcript)
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.ai_log_scrolled = scrolled
        # Build the Retry/Continue row with the log.  It is appended and
        # removed as the run state changes, so it scrolls with the messages.
        self._build_ai_resume_bar()
        return scrolled

    def _build_ai_resume_bar(self):
        """The Retry/Continue row at the bottom of the conversation."""
        row = Gtk.ListBoxRow()
        row.set_selectable(False)
        row.add_css_class("ai-row")
        row.add_css_class("ai-resume-row")
        row.set_visible(False)

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bar.set_margin_start(10)
        bar.set_margin_end(10)
        bar.set_margin_top(8)
        bar.set_margin_bottom(10)
        bar.set_halign(Gtk.Align.CENTER)

        self.ai_resume_btn = Gtk.Button()
        self.ai_resume_icon = Gtk.Image.new_from_icon_name(
            Icon.REFRESH)
        self.ai_resume_icon.set_pixel_size(16)
        self.ai_resume_label = Gtk.Label(label="Retry")
        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        inner.append(self.ai_resume_icon)
        inner.append(self.ai_resume_label)
        self.ai_resume_btn.set_child(inner)
        self.ai_resume_btn.set_tooltip_text("Retry the AI after a failure")
        self.ai_resume_btn.add_css_class("pill")
        self.ai_resume_btn.add_css_class("suggested-action")
        self.ai_resume_btn.connect("clicked", self.on_ai_resume_clicked)
        bar.append(self.ai_resume_btn)
        row.set_child(bar)
        self.ai_resume_bar = bar
        self.ai_resume_row = row
        return row

    def _build_ai_composer(self):
        """The bar at the bottom: what is typed and sent."""
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.set_margin_start(10)
        bar.set_margin_end(10)
        bar.set_margin_top(6)
        bar.set_margin_bottom(6)

        self.ai_input = Gtk.TextView()
        self.ai_input.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.ai_input.set_top_margin(8)
        self.ai_input.set_bottom_margin(8)
        self.ai_input.set_left_margin(10)
        self.ai_input.set_right_margin(10)
        self.ai_input.get_buffer().connect("changed", self._on_ai_input_changed)

        input_scrolled = Gtk.ScrolledWindow()
        input_scrolled.set_child(self.ai_input)
        # The field grows with the text.  It has no maximum content height,
        # so the whole prompt stays visible while it is written.
        input_scrolled.set_propagate_natural_height(True)
        input_scrolled.set_min_content_height(38)
        input_scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.NEVER)
        input_scrolled.set_hexpand(True)
        input_scrolled.set_valign(Gtk.Align.CENTER)
        input_scrolled.add_css_class("composer-field")

        # The hint sits behind the text and steps aside once something is
        # written, the same way the field list in the action editor does it.
        self.ai_input_hint = Gtk.Label(
            label="build an automation or order pizza")
        self.ai_input_hint.set_halign(Gtk.Align.START)
        self.ai_input_hint.set_valign(Gtk.Align.START)
        self.ai_input_hint.set_margin_start(12)
        self.ai_input_hint.set_margin_top(9)
        self.ai_input_hint.set_can_focus(False)
        self.ai_input_hint.set_can_target(False)
        self.ai_input_hint.set_selectable(False)
        self.ai_input_hint.add_css_class("dim-label")
        self.ai_input_hint.add_css_class("composer-hint")
        # The hint lies over the field, so it wears the cursor of the field:
        # where the text would be written, the cursor says so.
        self._ai_set_text_cursor(self.ai_input_hint)
        self._ai_set_text_cursor(input_scrolled)

        overlay = Gtk.Overlay()
        overlay.set_child(input_scrolled)
        overlay.add_overlay(self.ai_input_hint)
        overlay.set_hexpand(True)

        key_controller = Gtk.EventControllerKey.new()
        key_controller.connect("key-pressed", self._on_ai_input_key_pressed)
        self.ai_input.add_controller(key_controller)

        # The mode control sits to the left of the prompt, so the user can
        # decide whether the AI builds in the project or works in the browser.
        bar.append(self._build_ai_mode_button())
        bar.append(overlay)

        # The send button carries the context ring around it.  The ring is
        # painted in the margin kept free around the button.
        self.ai_send_btn = Gtk.Button(icon_name=self._ai_send_icon())
        self.ai_send_btn.set_tooltip_text("Send")
        self.ai_send_btn.add_css_class("suggested-action")
        self.ai_send_btn.add_css_class("circular")
        self.ai_send_btn.add_css_class("ai-send-button")
        self.ai_send_btn.set_valign(Gtk.Align.CENTER)
        self.ai_send_btn.connect("clicked", self.on_ai_send_clicked)
        self._build_ai_compaction_menu()
        secondary = Gtk.GestureClick()
        secondary.set_button(3)
        secondary.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        secondary.connect(
            "pressed", self._on_ai_send_secondary_pressed)
        self.ai_send_btn.add_controller(secondary)
        self._ai_compaction_gesture = secondary
        self._ai_context_meter = ContextMeter(self.ai_send_btn)
        self._ai_context_meter.set_valign(Gtk.Align.END)
        self._ai_context_meter.set_margin_bottom(2)
        bar.append(self._ai_context_meter)

        return bar

    def _build_ai_compaction_menu(self):
        """The one-item menu that starts a manual summary."""
        popover = Gtk.Popover()
        popover.set_parent(self.ai_send_btn)
        popover.set_autohide(True)
        popover.set_position(Gtk.PositionType.TOP)
        popover.add_css_class("ai-compaction-menu")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(6)
        box.set_margin_end(6)

        item = Gtk.Button(label="Compact conversation now")
        item.add_css_class("flat")
        item.set_halign(Gtk.Align.FILL)
        label = item.get_child()
        if label is not None:
            label.set_halign(Gtk.Align.START)
        item.connect("clicked", self._on_ai_compaction_menu_activated)
        box.append(item)
        popover.set_child(box)
        self._ai_compaction_menu = popover
        self._ai_compaction_menu_item = item

    def _ai_dispose_compaction_menu(self):
        """Drop the menu before the send button it belongs to is rebuilt."""
        menu = getattr(self, "_ai_compaction_menu", None)
        if menu is not None:
            try:
                menu.popdown()
            except Exception:
                pass
            if menu.get_parent() is not None:
                menu.unparent()
        self._ai_compaction_menu = None
        self._ai_compaction_menu_item = None

    def _on_ai_send_secondary_pressed(self, _gesture, _n_press, _x, _y):
        """Open the compaction menu without sending the composer text."""
        self._ai_open_compaction_menu()

    def _ai_open_compaction_menu(self):
        """Show the menu and explain why its item may be unavailable."""
        menu = getattr(self, "_ai_compaction_menu", None)
        item = getattr(self, "_ai_compaction_menu_item", None)
        if menu is None or item is None:
            return False
        if self._ai_compaction_active():
            item.set_sensitive(False)
            item.set_tooltip_text("A summary is already in progress.")
        elif not getattr(self, "ai_chat", None):
            item.set_sensitive(False)
            item.set_tooltip_text("There is no conversation to compact.")
        else:
            item.set_sensitive(True)
            item.set_tooltip_text("Summarize older messages now.")
        menu.popup()
        return True

    def _on_ai_compaction_menu_activated(self, _button):
        """Start the existing manual compaction path from the menu."""
        menu = getattr(self, "_ai_compaction_menu", None)
        if menu is not None:
            menu.popdown()
        self._ai_start_context_compaction(automatic=False)

    def _ai_mode(self):
        """The mode the next request will use."""
        value = str(getattr(self, "ai_mode", "build") or "").strip().lower()
        return "agent" if value == "agent" else "build"

    def _build_ai_mode_button(self):
        """The round menu button that chooses between Build and Agent mode."""
        button = Gtk.MenuButton()
        button.set_direction(Gtk.ArrowType.UP)
        button.set_always_show_arrow(False)
        button.set_valign(Gtk.Align.CENTER)
        button.set_margin_bottom(0)
        button.set_size_request(38, 38)
        # Gtk.MenuButton draws its icon through an internal toggle button.
        # Style that button directly so the square background is visible.
        # The size matches the composer field's initial height.
        inner = button.get_first_child()
        if inner is not None:
            inner.add_css_class("ai-mode-button")
            inner.set_size_request(38, 38)

        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(6)
        box.set_margin_end(6)
        self._ai_mode_checks = {}
        box.append(self._build_ai_mode_option(
            "Build mode",
            "Create and edit the project",
            "build",
        ))
        box.append(self._build_ai_mode_option(
            "Agent mode",
            "Do the task directly in the browser",
            "agent",
        ))
        popover.set_child(box)
        button.set_popover(popover)

        self.ai_mode_btn = button
        self._sync_ai_mode_button()
        return button

    def _build_ai_mode_option(self, title, description, mode):
        """One choice in the mode menu."""
        button = Gtk.Button()
        button.add_css_class("flat")
        button.add_css_class("ai-mode-option")

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        text.set_hexpand(True)

        name = Gtk.Label(label=title, xalign=0)
        name.add_css_class("ai-mode-option-title")
        note = Gtk.Label(label=description, xalign=0)
        note.set_wrap(True)
        note.add_css_class("dim-label")
        note.add_css_class("caption")
        text.append(name)
        text.append(note)
        row.append(text)

        check = Gtk.Image(icon_name=Icon.SUCCESS)
        check.set_valign(Gtk.Align.CENTER)
        row.append(check)
        self._ai_mode_checks[mode] = check

        button.set_child(row)
        button.connect("clicked", lambda _button: self.set_ai_mode(mode))
        return button

    def _sync_ai_mode_button(self):
        """Make the mode button and its check marks match the current mode."""
        button = getattr(self, "ai_mode_btn", None)
        if button is None:
            return
        mode = self._ai_mode()
        button.set_icon_name(self._ai_mode_icon(mode))
        if mode == "agent":
            tip = "Agent mode: do the task directly in the browser"
        else:
            tip = "Build mode: create and edit the project"
        button.set_tooltip_text(tip)
        inner = button.get_first_child()
        if inner is not None:
            inner.set_tooltip_text(tip)
        for name, check in getattr(self, "_ai_mode_checks", {}).items():
            check.set_visible(name == mode)
        empty = getattr(self, "ai_empty_page", None)
        if empty is not None:
            if mode == "agent":
                empty.set_title("Work in the Browser")
                empty.set_description(
                    "Ask the AI to do something on the current page.\n"
                    "It works in the browser and asks before acting.")
            else:
                empty.set_title("Work on This Project")
                empty.set_description(
                    "Ask what is in the project, or describe a change.\n"
                    "Every change is shown for your approval first.")

    def set_ai_mode(self, mode, save=True):
        """Switch the AI between building in the project and using the browser."""
        mode = ("agent" if str(mode or "").strip().lower() == "agent"
                else "build")
        changed = mode != self._ai_mode()
        self.ai_mode = mode
        self._sync_ai_mode_button()
        button = getattr(self, "ai_mode_btn", None)
        if button is not None:
            popover = button.get_popover()
            if popover is not None:
                popover.popdown()
        if changed and save and getattr(self, "state_file_path", None):
            self.save_ai_chat()
        schedule = getattr(self, "_ai_schedule_context_meter", None)
        if callable(schedule):
            schedule()
