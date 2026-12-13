# -*- coding: utf-8 -*-
"""A deterministic fake model for golden tasks.

The replay model returns the next scripted turn.  It does not read the prompt
for control flow: a task's scripted turns are the fixture, exactly like the
project and browser state.  Call IDs are fixed when the fixture omits them so
traces and baselines stay stable.
"""

import copy


class ReplayError(RuntimeError):
    """The run asked for more model turns than the task scripted."""


class ReplayModel:
    """Serve scripted model turns in order."""

    def __init__(self, turns, seed=0):
        self.seed = int(seed or 0)
        self.turns = [copy.deepcopy(turn) for turn in (turns or [])]
        self.index = 0
        self.requests = []

    @property
    def exhausted(self):
        return self.index >= len(self.turns)

    def call_model(self, messages, tools, on_chunk, should_stop):
        """Implement the ``call_model`` contract used by ``run_agent``."""
        self.requests.append({
            "messages": copy.deepcopy(messages),
            "tools": list(tools or []),
        })
        if self.index >= len(self.turns):
            raise ReplayError(
                "The replay script has no turn for this model request.")
        turn = copy.deepcopy(self.turns[self.index])
        self.index += 1
        calls = turn.get("tool_calls")
        if isinstance(calls, list):
            clean = []
            for number, call in enumerate(calls, 1):
                if not isinstance(call, dict):
                    continue
                item = dict(call)
                item.setdefault("id", f"call_{self.index}_{number}")
                item.setdefault("name", "thought")
                item.setdefault("arguments", {})
                clean.append(item)
            turn["tool_calls"] = clean
        return turn

    __call__ = call_model
