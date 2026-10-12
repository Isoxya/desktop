# -*- coding: utf-8 -*-
"""The variable registry: identity and presentation, independent of values.

The ``variables`` dictionary remains the initial-value store.  The registry
adds the information the graph and the variables panel need: scope, whether a
value is declared project data or a transient discovered from a reference, a
display type, and whether an initial value exists.
"""

from dataclasses import dataclass

from webstudio.variables.names import name_problem, normalize_name
from webstudio.variables.types import BY_NAME

DECLARED = "declared"
TRANSIENT = "transient"
KINDS = frozenset((DECLARED, TRANSIENT))
TRANSIENT_PREFIX = "__value_"
# Older modules and project files called the same state "hidden".
HIDDEN_PREFIX = TRANSIENT_PREFIX

KNOWN_TYPES = frozenset(BY_NAME) | {"any"}
KNOWN_SCOPES = frozenset(("project", "workflow")) | {
    "subflow:" + str(name) for name in ()
}


class RegistryError(ValueError):
    """The registry data is invalid."""


@dataclass(init=False)
class Variable:
    name: str
    scope: str = "project"
    kind: str = DECLARED
    type: str = "any"
    has_initial: bool = False

    def __init__(self, name, scope="project", kind=DECLARED, type="any",
                 has_initial=False, hidden=None, generated=None):
        # ``hidden`` and ``generated`` are accepted only so old callers and
        # stored metadata keep their meaning.  ``kind`` is the state.
        if hidden is not None:
            kind = TRANSIENT if hidden else DECLARED
        elif generated and kind == DECLARED:
            kind = TRANSIENT
        self.name = str(name)
        self.scope = str(scope or "project")
        self.kind = kind if kind in KINDS else DECLARED
        self.type = str(type or "any")
        self.has_initial = bool(has_initial)
        # Set by reconciliation when a transient value has grown another
        # reader.  It is derived state, not project data.
        self.needs_promotion = False

    @property
    def transient(self):
        return self.kind == TRANSIENT

    @transient.setter
    def transient(self, value):
        self.kind = TRANSIENT if value else DECLARED

    @property
    def hidden(self):
        """Compatibility spelling for a transient entry."""
        return self.transient

    @hidden.setter
    def hidden(self, value):
        self.transient = value

    @property
    def generated(self):
        """Compatibility spelling for a generated transient name."""
        return self.transient and self.name.startswith(TRANSIENT_PREFIX)

    @generated.setter
    def generated(self, value):
        if value:
            self.kind = TRANSIENT

    @property
    def visible(self):
        return self.kind == DECLARED

    def to_storage(self):
        """Plain JSON data, including aliases older apps still understand."""
        return {
            "name": self.name,
            "scope": self.scope,
            "kind": self.kind,
            "type": self.type,
            "has_initial": bool(self.has_initial),
            "hidden": self.transient,
            "generated": self.generated,
        }


def clean_name(value):
    """A valid top-level variable name, or ``None``."""
    name = normalize_name(value)
    if name_problem(name):
        return None
    return name


_clean_name = clean_name


def _clean_scope(value):
    text = str(value or "").strip() or "project"
    if text in ("project", "workflow") or text.startswith("subflow:"):
        if text.startswith("subflow:") and len(text) <= len("subflow:"):
            return "project"
        return text
    return "project"


def _clean_type(value):
    text = str(value or "").strip().lower()
    return text if text in KNOWN_TYPES else "any"


def _clean_kind(item):
    kind = str(item.get("kind") or "").strip().lower()
    if kind in KINDS:
        return kind
    if bool(item.get("hidden")) or bool(item.get("generated")):
        return TRANSIENT
    return DECLARED


def from_values(values):
    """Build the default declared registry from a variables dictionary."""
    registry = []
    for name in values or {}:
        clean = _clean_name(name)
        if clean is not None and clean not in {item.name for item in registry}:
            registry.append(Variable(clean, has_initial=True))
    return registry


def order_by_values(registry, values):
    """Order entries the way the project stores them.

    Project data is the value dictionary, and its insertion order is the
    order the variables panel shows and the project file writes.  Entries
    with a value therefore come first, in exactly that order; metadata-only
    entries (transients and workflow-local names) follow in their existing
    order.  Keeping one canonical order means deleting or moving a variable
    cannot leave the registry and the values disagreeing.
    """
    names = []
    seen = set()
    for name in values or {}:
        clean = _clean_name(name)
        if clean is not None and clean not in seen:
            seen.add(clean)
            names.append(clean)
    by_name = {item.name: item for item in registry}
    ordered = [by_name[name] for name in names if name in by_name]
    ordered.extend(item for item in registry
                   if item.name in by_name and item not in ordered)
    return ordered


def normalize(raw, values=None, warn=None):
    """Normalize variable registry entries read from a project.

    Invalid entries are dropped with one warning.  A value in ``values`` that
    has no entry gets a declared project variable so old projects keep working.
    """
    result = []
    seen = set()

    def note(message):
        if warn is not None:
            warn(message)

    entries = raw if isinstance(raw, list) else []
    for item in entries[:1000]:
        if not isinstance(item, dict):
            note("dropped an invalid variable registry entry")
            continue
        name = _clean_name(item.get("name"))
        if name is None or name in seen:
            note("dropped an invalid or duplicate variable registry entry")
            continue
        seen.add(name)
        kind = _clean_kind(item)
        has_initial = bool(item.get("has_initial")) or (
            isinstance(values, dict) and name in values)
        if has_initial:
            # A name with project data is declared by definition.  An old
            # hidden flag must not make a real variable disappear.
            kind = DECLARED
        result.append(Variable(
            name=name,
            scope=_clean_scope(item.get("scope")),
            kind=kind,
            type=_clean_type(item.get("type")),
            has_initial=has_initial,
        ))
    for name in values or {}:
        clean = _clean_name(name)
        if clean is not None and clean not in seen:
            seen.add(clean)
            result.append(Variable(clean, has_initial=True))
    return order_by_values(result, values)


def to_storage(registry):
    """Plain JSON data for the in-memory variable registry."""
    return [item.to_storage() for item in registry
            if isinstance(item, Variable)]


def declared_names(registry):
    return [item.name for item in registry if item.kind == DECLARED]


def transient_names(registry):
    return [item.name for item in registry if item.kind == TRANSIENT]


def visible_names(registry):
    """Compatibility spelling for the declared names."""
    return declared_names(registry)


def hidden_names(registry):
    """Compatibility spelling for the transient names."""
    return transient_names(registry)


def all_names(registry):
    return [item.name for item in registry]


def find(registry, name):
    clean = _clean_name(name)
    for item in registry:
        if item.name == clean:
            return item
    return None


def add(registry, name, scope="project", type="any", kind=DECLARED,
        has_initial=False, hidden=None, generated=None):
    """Add a variable, returning it or raising :class:`RegistryError`."""
    clean = _clean_name(name)
    if clean is None:
        raise RegistryError("That is not a valid variable name.")
    if find(registry, clean) is not None:
        raise RegistryError(f"A variable called '{clean}' already exists.")
    variable = Variable(
        clean,
        scope=_clean_scope(scope),
        kind=kind,
        type=_clean_type(type),
        has_initial=has_initial,
        hidden=hidden,
        generated=generated,
    )
    registry.append(variable)
    return variable


def rename(registry, old, new):
    """Rename a registry entry in place."""
    variable = find(registry, old)
    if variable is None:
        raise RegistryError(f"There is no variable called '{old}'.")
    clean = _clean_name(new)
    if clean is None:
        raise RegistryError("That is not a valid variable name.")
    if clean != variable.name and find(registry, clean) is not None:
        raise RegistryError(f"A variable called '{clean}' already exists.")
    variable.name = clean
    return variable


def remove(registry, name):
    variable = find(registry, name)
    if variable is None:
        raise RegistryError(f"There is no variable called '{name}'.")
    registry.remove(variable)
    return variable


def set_transient(registry, name, transient):
    variable = find(registry, name)
    if variable is None:
        raise RegistryError(f"There is no variable called '{name}'.")
    variable.transient = bool(transient)
    return variable


def set_hidden(registry, name, hidden):
    """Compatibility spelling for :func:`set_transient`."""
    return set_transient(registry, name, hidden)


def derive_transients(actions, registry=None):
    """A registry whose entries include every value the actions use."""
    from webstudio.variables.library import reconcile
    return reconcile(actions, registry)


def derive_hidden(actions, registry=None):
    """Compatibility spelling for :func:`derive_transients`."""
    return derive_transients(actions, registry)
