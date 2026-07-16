# -*- coding: utf-8 -*-
"""Breakpoints and step state shared by the interpreter.

The controller is deliberately headless: it knows paths, depths and step
modes, but nothing about GTK.  The window supplies a pause handler, and the
interpreter calls :meth:`pause_before_action` before every action it runs.

Paths are dotted indexes from the outermost action list: ``2`` is the third
top-level action, ``2.0`` is the first action inside it, and ``2.0.1`` is a
nested action below that.  A subflow called from action ``2`` also starts at
``2.0`` because it is the next action list below the call.  Paths are stable
for one execution tree, which is all a breakpoint needs.
"""

STEP_OVER = "over"
STEP_INTO = "into"
STEP_OUT = "out"


class DebugController:
    """One run's breakpoints and pending step request."""

    def __init__(self, breakpoints=None):
        self.breakpoints = set()
        self.set_breakpoints(breakpoints)
        self.step_mode = None
        self.step_depth = 0
        self.skip_path = None
        self.last_paused_path = ""
        self.last_paused_depth = 0
        self.last_pause_reason = ""

    def set_breakpoints(self, breakpoints):
        self.breakpoints = {
            str(item) for item in (breakpoints or ()) if str(item or "")
        }

    def disable(self):
        """Remove every breakpoint and pending step request."""
        self.breakpoints.clear()
        self.step_mode = None
        self.step_depth = 0
        self.skip_path = None

    # ---- commands -------------------------------------------------------

    def step_over(self, depth=None):
        self._arm(STEP_OVER, depth)

    def step_into(self, depth=None):
        self._arm(STEP_INTO, depth)

    def step_out(self, depth=None):
        self._arm(STEP_OUT, depth)

    def continue_run(self):
        self.step_mode = None
        self.skip_path = self.last_paused_path

    def _arm(self, mode, depth=None):
        self.step_mode = mode
        self.step_depth = (self.last_paused_depth if depth is None
                           else int(depth))
        # The action the user is paused on must run before the step target.
        self.skip_path = self.last_paused_path

    # ---- decisions ------------------------------------------------------

    def should_pause(self, action_id, path, depth):
        """Return ``(pause, reason)`` for one action boundary."""
        path = str(path)
        if self.skip_path is not None and path == self.skip_path:
            self.skip_path = None
            return False, ""
        if action_id and str(action_id) in self.breakpoints:
            return True, "breakpoint"
        if self.step_mode == STEP_INTO:
            return True, "step"
        if self.step_mode == STEP_OVER and depth <= self.step_depth:
            return True, "step"
        if self.step_mode == STEP_OUT and depth < self.step_depth:
            return True, "step"
        return False, ""

    def pause_before_action(self, parent_window, action, path, depth):
        """Pause before an action when a breakpoint or step asks for it.

        Returns ``True`` when the user stopped the run while paused, so the
        interpreter can unwind.  A window without a debug hook still works:
        the controller uses the normal pause condition.
        """
        action_id = str((action or {}).get("id") or "")
        pause, reason = self.should_pause(action_id, path, depth)
        if not pause:
            return False
        self.last_paused_path = str(path)
        self.last_paused_depth = int(depth)
        self.last_pause_reason = reason
        self.step_mode = None
        handler = getattr(parent_window, "on_debug_pause", None)
        if handler is not None:
            handler(path, action, depth, reason)
        else:
            with parent_window.pause_cond:
                parent_window.is_paused = True
        return bool(parent_window.check_pause_and_stop())
