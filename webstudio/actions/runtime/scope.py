# -*- coding: utf-8 -*-
"""Variable scopes for subflows.

A top-level run uses the project's global variable dictionary.  A subflow gets
a :class:`RuntimeScope` whose local dictionary holds its parameters and any
variable it writes.  Reads fall through to the parent scope, so a subflow can
use a project variable without copying it; writes stay local, so a subflow
cannot accidentally replace the caller's variable.  Outputs are copied back
explicitly by the call action.
"""

import copy
from collections.abc import MutableMapping


class RunMetaScope(MutableMapping):
    """A read-through view that adds the run's read-only values.

    Actions can resolve ``@run_id`` and ``@attempt``, but those names are not
    stored in the project variables and are hidden from iteration.  That keeps
    them out of subflow Return dictionaries and UI snapshots while still
    letting any expression use them.
    """

    META_KEYS = ("run_id", "attempt")

    def __init__(self, base, run_id, attempt):
        self.base = base
        self.meta = {"run_id": run_id, "attempt": attempt}

    def __getitem__(self, key):
        if key in self.meta:
            return self.meta[key]
        return self.base[key]

    def __setitem__(self, key, value):
        if key in self.meta:
            self.meta[key] = value
        else:
            self.base[key] = value

    def __delitem__(self, key):
        if key in self.meta:
            raise KeyError(f"Cannot delete the read-only '@{key}'.")
        del self.base[key]

    def __iter__(self):
        for key in self.base:
            if key not in self.meta:
                yield key

    def __len__(self):
        return sum(1 for _ in self)

    def __contains__(self, key):
        return key in self.meta or key in self.base

    def __getattr__(self, name):
        return getattr(self.base, name)

    def __deepcopy__(self, memo):
        return {key: copy.deepcopy(self[key], memo) for key in self}


class RuntimeScope(MutableMapping):
    """A local variable dictionary layered over a parent scope."""

    def __init__(self, local=None, parent=None, name="subflow"):
        self.local = local if isinstance(local, dict) else {}
        self.parent = parent
        self.name = str(name or "subflow")

    # -- reads --------------------------------------------------------------- #
    def __getitem__(self, key):
        if key in self.local:
            return self.local[key]
        if self.parent is not None:
            return self.parent[key]
        raise KeyError(key)

    def __contains__(self, key):
        if key in self.local:
            return True
        return self.parent is not None and key in self.parent

    def __iter__(self):
        seen = set()
        if self.parent is not None:
            for key in self.parent:
                seen.add(key)
                yield key
        for key in self.local:
            if key not in seen:
                yield key

    def __len__(self):
        return len(set(self.keys()))

    # -- writes -------------------------------------------------------------- #
    def __setitem__(self, key, value):
        self.local[key] = value

    def __delitem__(self, key):
        if key in self.local:
            del self.local[key]
            return
        if self.parent is not None and key in self.parent:
            raise KeyError(
                f"Cannot delete '@{key}' from the parent scope. Delete it "
                "in the workflow that owns it.")
        raise KeyError(key)

    # -- convenience --------------------------------------------------------- #
    def snapshot(self):
        """A plain, deep-copied dictionary of the visible variables."""
        merged = {}
        if self.parent is not None:
            for key in self.parent:
                merged[key] = copy.deepcopy(self.parent[key])
        for key, value in self.local.items():
            merged[key] = copy.deepcopy(value)
        return merged

    def local_snapshot(self):
        """A plain, deep-copied dictionary of only the local variables."""
        return copy.deepcopy(self.local)

    def project_snapshot(self):
        """A deep copy of the root project variables, without subflow locals.

        The variable panel is a view of the caller's project.  A subflow's
        local variables are inputs and working values, so they must not leak
        into that view while the subflow is running.
        """
        root = self
        while isinstance(root, RuntimeScope):
            if root.parent is None:
                return copy.deepcopy(root.local)
            root = root.parent
        try:
            return copy.deepcopy(root)
        except Exception:
            return dict(root)

    def copy(self):
        return self.snapshot()

    def __deepcopy__(self, memo):
        return RuntimeScope(
            copy.deepcopy(self.local, memo),
            copy.deepcopy(self.parent, memo),
            self.name,
        )

    def __repr__(self):
        return f"RuntimeScope({self.name!r}, local={list(self.local)})"
