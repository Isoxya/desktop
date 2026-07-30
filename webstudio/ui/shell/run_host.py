# -*- coding: utf-8 -*-
"""Optional hooks for re-homing the editor's live run surface.

The project manager now runs headlessly and builds its status bar from the
shared ``status_bar`` builder, so it no longer borrows these widgets.  The
hooks remain for hosts that embed or move the editor's live journal, browser
panel, and status bar without rebuilding the window.
"""


class WindowRunHostMixin:
    """Host-side hooks used by the project manager's in-place run view."""

    def detach_run_chrome(self):
        """Remove the live journal and status bar from the editor window."""
        content = getattr(self, "main_content_box", None)
        journal = getattr(self, "journal_revealer", None)
        status = getattr(self, "status_bar_box", None)
        if content is None or journal is None or status is None:
            return None, None
        for widget in (journal, status):
            parent = widget.get_parent()
            if parent is not None:
                parent.remove(widget)
        return journal, status

    def attach_run_chrome(self):
        """Put the journal and status bar back under the editor window."""
        content = getattr(self, "main_content_box", None)
        journal = getattr(self, "journal_revealer", None)
        history = getattr(self, "command_history_revealer", None)
        status = getattr(self, "status_bar_box", None)
        if content is None or journal is None or status is None:
            return
        for widget in (journal, history, status):
            if widget is None:
                continue
            parent = widget.get_parent()
            if parent is not None:
                parent.remove(widget)
        content.append(journal)
        if history is not None:
            content.append(history)
        content.append(status)

    def detach_browser_panel(self):
        """Take the live browser panel out of the editor's sidebar."""
        reattach = getattr(self, "on_reattach_panel", None)
        if getattr(self, "detached_browser_window", None) is not None \
                and callable(reattach):
            # A detached browser owns the actual page.  Bring it home first so
            # the manager borrows a panel that still contains the tabs.
            reattach()
        stack = getattr(self, "sidebar_stack", None)
        split = getattr(self, "overlay_split_view", None)
        if stack is None or split is None:
            return None, False
        was_shown = bool(split.get_show_sidebar())
        split.set_show_sidebar(False)
        if split.get_sidebar() is not None:
            split.set_sidebar(None)
        return stack, was_shown

    def attach_browser_panel(self, was_shown=False):
        """Re-home the borrowed browser panel after a manager run."""
        stack = getattr(self, "sidebar_stack", None)
        split = getattr(self, "overlay_split_view", None)
        if stack is None or split is None:
            return
        parent = stack.get_parent()
        if parent is not None:
            parent.remove(stack)
        stack.set_visible_child_name("browser")
        split.set_sidebar(stack)
        split.set_show_sidebar(bool(was_shown))

    def set_run_ui_observer(self, observer):
        """Register the manager view that mirrors this window's run state."""
        self._run_ui_observer = observer

    def _notify_run_ui_observer(self):
        observer = getattr(self, "_run_ui_observer", None)
        if not callable(observer):
            return
        try:
            observer(
                bool(getattr(self, "is_running", False)),
                bool(getattr(self, "run_complete", False)),
                bool(getattr(self, "run_failed_pending", False)),
            )
        except Exception as exc:
            print(f"Could not update the run view host: {exc}")

    def run_ui_parent(self):
        """The window that should own prompts and reports during a run."""
        parent = getattr(self, "_run_ui_parent", None)
        if parent is not None:
            try:
                if parent.get_visible():
                    return parent
            except Exception:
                pass
        return self
