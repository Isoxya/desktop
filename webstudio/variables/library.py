# -*- coding: utf-8 -*-
"""Reconcile the variable library with the references a project actually uses.

The action tree is the source of truth for transient values: a typed reference
or a generated ``__value_N`` exists because some action setting names it.  The
library records those names as transient registry entries so the panel can show
them behind the transient toggle and the graph can validate their use.
"""

from dataclasses import dataclass, field

from webstudio.actions.registry import get_spec
from webstudio.actions.tree import iter_actions
from webstudio.graph.ports import (
    ANY, BOOL, DICT, FILE, LIST, NUMBER, TEXT, analyze, is_output_param,
)
from webstudio.variables import registry as variable_registry
from webstudio.variables.registry import DECLARED, TRANSIENT

_KIND_TO_TYPE = {
    TEXT: "string", NUMBER: "float", BOOL: "boolean", DICT: "dictionary",
    LIST: "list", FILE: "file", ANY: "any",
}


@dataclass
class Usage:
    """Where one variable is read and written.

    The entries are settings, not textual occurrences: ``@foo + @foo`` in one
    expression is still one reader, while the same value in two settings is
    two readers.
    """

    name: str
    reads: set = field(default_factory=set)
    writes: set = field(default_factory=set)
    kinds: set = field(default_factory=set)
    # Variables an action declares for its own body, such as For_Each's item.
    defines: set = field(default_factory=set)

    @property
    def defined(self):
        return bool(self.defines)

    @property
    def read_count(self):
        return len(self.reads)

    @property
    def write_count(self):
        return len(self.writes)

    @property
    def type_name(self):
        kinds = {kind for kind in self.kinds if kind != ANY}
        if len(kinds) != 1:
            return "any"
        return _KIND_TO_TYPE.get(next(iter(kinds)), "any")


class _Port:
    """A tiny stand-in for the graph port used by output_reference."""

    def __init__(self, params):
        self.params = list(params)


def _usage(store, name):
    item = store.get(name)
    if item is None:
        item = Usage(name)
        store[name] = item
    return item


def _action_reads(action, spec=None):
    """The reads of one action, with a fallback for unknown extensions."""
    if spec is None:
        from webstudio.graph.refs import scan_text
        found = []
        for value in action.values():
            if isinstance(value, str):
                found.extend(scan_text(value))
        return found
    return analyze(action, spec).reads


def _action_writes(action, spec):
    """Writes chosen by the user, ignoring a schema default that was copied in.

    New actions store their default destination in the setting, but the user
    never chose it and the graph does not draw a wire for it.  Such a default
    must not populate the library.
    """
    if spec is None:
        return ()
    from webstudio.graph.wiring import output_reference
    found = []
    for param in spec.params:
        if not is_output_param(param):
            continue
        access = output_reference(action, _Port([param.key]))
        if access is not None:
            found.append(access)
    return found


_SCOPE_KEYS = ("item_var", "index_var", "key_var")


def _action_definitions(action, spec):
    """Variables a block action declares for the actions inside it."""
    if spec is None:
        return ()
    from webstudio.graph.refs import parse_access
    found = []
    for key in _SCOPE_KEYS:
        param = spec.param(key)
        if param is None:
            continue
        raw = str(action.get(key) or getattr(param, "default", "") or "")
        raw = raw.strip().lstrip("@")
        if not raw:
            continue
        access = parse_access(raw)
        if access is not None:
            found.append((key, access))
    return found


def scan_usage(actions):
    """Scan every action for read and write references.

    Returns a dictionary keyed by the root variable name, in first-use order.
    """
    from webstudio.graph.ports import output_kind
    store = {}
    for index, action in enumerate(iter_actions(actions or ())):
        name = str(action.get("name") or "")
        spec = get_spec(name)
        # Ids survive the deep copies used for edit previews, so a reader
        # that an edit does not touch compares equal before and after.
        owner = str(action.get("id") or "") or id(action)
        for access in _action_reads(action, spec):
            usage = _usage(store, access.root)
            usage.reads.add((owner, access.param or "", tuple(access.path)))
        for access in _action_writes(action, spec):
            usage = _usage(store, access.root)
            usage.writes.add((owner, access.param or "", tuple(access.path)))
            usage.kinds.add(output_kind(action, access.param))
        for key, access in _action_definitions(action, spec):
            usage = _usage(store, access.root)
            marker = (owner, key, tuple(access.path))
            usage.writes.add(marker)
            usage.defines.add(marker)
            usage.kinds.add(output_kind(action, key))
    return store


def reconcile(actions, registry=None, values=None):
    """Return a registry containing every variable the actions use.

    Declared entries and their order are preserved.  New entries are transient
    unless the name has a project value.  A transient that no action references
    any more is dropped; declared entries survive because they are project data.
    """
    entries = list(registry or ())
    values = values if isinstance(values, dict) else {}
    if not entries:
        entries = variable_registry.from_values(values)

    for name, value in values.items():
        clean = variable_registry._clean_name(name)
        if clean is None:
            continue
        entry = variable_registry.find(entries, clean)
        if entry is None:
            entries.append(variable_registry.Variable(
                clean, kind=DECLARED, has_initial=True))
        elif clean in values:
            entry.kind = DECLARED
            entry.has_initial = True

    usage = scan_usage(actions)
    for name, used in usage.items():
        entry = variable_registry.find(entries, name)
        if entry is None:
            entries.append(variable_registry.Variable(
                name,
                scope="workflow" if used.defined else "project",
                kind=DECLARED if used.defined else TRANSIENT,
                type=used.type_name,
                has_initial=name in values))
            continue
        if used.defined and entry.kind == TRANSIENT:
            entry.kind = DECLARED
            if not entry.has_initial:
                entry.scope = "workflow"
        if entry.kind == DECLARED:
            entry.has_initial = name in values
            continue
        if entry.type in ("", "any") and used.type_name != "any":
            entry.type = used.type_name

    # A generated name is only a declared variable while it has a project
    # value.  An empty ``__value_N`` entry is a stale copy of a transient
    # (historically left behind when a promoted value was deleted), and a
    # declared entry would hide its wire and circle.
    for item in entries:
        used = usage.get(item.name)
        if (item.kind == DECLARED and item.name not in values
                and not (used is not None and used.defined)
                and item.name.startswith(variable_registry.TRANSIENT_PREFIX)):
            item.kind = TRANSIENT
            item.has_initial = False
            item.scope = "project"

    def keep(item):
        if item.name in usage:
            return True
        if item.kind != DECLARED:
            return False
        if item.scope == "project":
            # A declared project variable without a value is a stale registry
            # entry, not project data.  Keeping it used to leave an empty row
            # in the sidebar after the value was deleted or undone away.
            return item.name in values
        return item.scope != "workflow" or item.has_initial

    entries = [item for item in entries if keep(item)]
    for item in entries:
        used = usage.get(item.name)
        item.needs_promotion = (
            item.kind == TRANSIENT and used is not None
            and used.read_count > 1)
    return variable_registry.order_by_values(entries, values)


def ensure_transient(actions, registry, name):
    """Find or create a transient entry for ``name`` while it is in use."""
    entry = variable_registry.find(registry, name)
    if entry is not None:
        if entry.kind == DECLARED:
            raise variable_registry.RegistryError(
                f"'{name}' is already a normal variable.")
        return entry
    usage = scan_usage(actions).get(name)
    if usage is None:
        raise variable_registry.RegistryError(
            f"'{name}' is not used by this project.")
    return variable_registry.add(
        registry, name, kind=TRANSIENT, type=usage.type_name)


def promote(registry, name, new_name=None):
    """Turn a transient entry into a declared variable."""
    entry = variable_registry.find(registry, name)
    if entry is None:
        raise variable_registry.RegistryError(
            f"There is no transient value called '{name}'.")
    if entry.kind != TRANSIENT:
        raise variable_registry.RegistryError(
            f"'{name}' is already a normal variable.")
    wanted = str(new_name or name).strip()
    if not wanted:
        raise variable_registry.RegistryError("Give the variable a name.")
    if wanted != name and variable_registry.find(registry, wanted) is not None:
        raise variable_registry.RegistryError(
            f"A variable called '{wanted}' already exists.")
    entry.name = wanted
    entry.kind = DECLARED
    return entry


def transient_readers(actions, name):
    """The number of settings that read ``name``."""
    usage = scan_usage(actions).get(name)
    return usage.read_count if usage is not None else 0


def names_needing_promotion(registry, before_actions, after_actions):
    """Transient names the edit would make (or keep) multiply read.

    New reuse crosses from one reader to more.  A project opened with an
    already-reused transient prompts only when the edit touches one of its
    readers or writers, not when an unrelated action changes.  The list is
    deterministic and contains each name once.
    """
    before = scan_usage(before_actions)
    after = scan_usage(after_actions)
    names = []
    for name, used in after.items():
        if used.defined:
            continue
        entry = variable_registry.find(registry, name)
        if entry is not None and entry.kind == DECLARED:
            continue
        previous = before.get(name)
        old_count = previous.read_count if previous is not None else 0
        if old_count <= 1 < used.read_count:
            names.append(name)
        elif used.read_count > 1 and (
                previous is None or previous.reads != used.reads
                or previous.writes != used.writes):
            names.append(name)
    return names


def reused_transients(actions, registry):
    """Transient registry entries read by more than one setting."""
    usage = scan_usage(actions)
    reused = []
    for entry in registry:
        if entry.kind != TRANSIENT:
            continue
        used = usage.get(entry.name)
        if used is not None and not used.defined and used.read_count > 1:
            reused.append(entry.name)
    return reused
