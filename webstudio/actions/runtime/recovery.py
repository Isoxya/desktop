# -*- coding: utf-8 -*-
"""Resume a failed run at the action that failed.

The interpreter attaches a *continuation* to every :class:`ActionError` as it
unwinds: the innermost action list resumes at the failed action, and each
enclosing block resumes after itself once the inner part finishes.  This module
holds the small, headless helpers used to compose those continuations without
letting the interpreter or the runner know about each other's details.

A continuation is called as ``continuation(driver, runtime_vars)`` and returns
``(driver, flow_result)`` where ``flow_result`` is ``None`` or a
:class:`FlowResult`.  It may raise another :class:`ActionError`; that error
carries a fresh continuation of its own.
"""

from webstudio.actions.runtime.execution.errors import ActionError


def continuation_root(continuation):
    """The root variable mapping captured by a continuation, if any."""
    return getattr(continuation, "runtime_root", None)


def extend_continuation(error, after, error_hook=None):
    """Run ``after`` once ``error``'s own continuation finishes.

    ``after(driver, runtime_vars)`` resumes the enclosing block.  It only runs
    when the inner part finished without a control-flow result, so a Break,
    Continue, Return or Stop keeps unwinding.

    If the inner part fails again, ``after`` is attached to the new error's own
    continuation, so a later Retry still completes the whole enclosing chain.
    """
    inner = getattr(error, "retry_continuation", None)
    if inner is None:
        return None

    def chained(driver, runtime_vars=None):
        try:
            driver, result = inner(driver, runtime_vars)
        except ActionError as exc:
            if error_hook is not None:
                error_hook(exc)
            extend_continuation(exc, after, error_hook)
            raise
        if result is not None:
            return driver, result
        return after(driver, runtime_vars)

    # The root mapping outlives the continuation; the runner uses it to keep
    # the variable panel in sync after a retry.
    chained.runtime_root = continuation_root(inner)
    error.retry_continuation = chained
    return chained


