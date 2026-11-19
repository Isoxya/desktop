# -*- coding: utf-8 -*-
"""Host hooks for observing and parenting a live run.

The project manager runs headlessly and builds its status bar from the
shared ``status_bar`` builder, so the editor window only exposes the
observer and parent lookups used by the run workers.
"""


class WindowRunHostMixin:
    """Host-side hooks used by the project manager's in-place run view."""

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
