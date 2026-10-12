# -*- coding: utf-8 -*-
"""Atomic graph wiring operations.

The action list stays the source of truth: a wire is a variable reference
inside an action's settings.  This module enforces the one-output rule,
creates transient generated values for direct action-to-action wires, and
promotes/renames them without corrupting scripts.
"""

import re

from webstudio.actions.registry import get_spec
from webstudio.actions.spec import ParamType
from webstudio.actions.tree import action_path, iter_actions
from webstudio.graph import view_state as view_state_module
from webstudio.graph.ports import (
    ANY, BOOL, DICT, FILE, LIST, NUMBER, TEXT, is_output_param,
)
from webstudio.graph.refs import Access, parse_access
from webstudio.graph.rewire import rewrite_param
from webstudio.variables import registry as variable_registry

TRANSIENT_PREFIX = "__value_"
# Compatibility spelling used by older callers and stored names.
HIDDEN_PREFIX = TRANSIENT_PREFIX
_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_TYPE_TO_PORT = {
    "string": TEXT, "integer": NUMBER, "float": NUMBER,
    "boolean": BOOL, "dictionary": DICT, "list": LIST,
    "file": FILE, "any": ANY,
}
_PORT_TO_TYPE = {
    TEXT: "string", NUMBER: "float", BOOL: "boolean", DICT: "dictionary",
    LIST: "list", FILE: "file", ANY: "any",
}


class WiringError(ValueError):
    """The connection or rename was refused; the message says why."""


def _validate_name(name):
    text = str(name or "").strip()
    if not _NAME_RE.match(text):
        raise WiringError(f"'{text}' is not a valid variable name.")
    return text


def _actions(target):
    actions = getattr(target, "actions", None)
    if not isinstance(actions, list):
        raise WiringError("There is no workflow to change.")
    return actions


def _registry(target):
    registry = getattr(target, "variable_meta", None)
    if registry is None:
        registry = variable_registry.from_values(
            getattr(target, "variables", None) or {})
        setattr(target, "variable_meta", registry)
    return registry


def _view_state(target):
    state = getattr(target, "view_state", None)
    if not isinstance(state, dict):
        state = view_state_module.empty_document()
        setattr(target, "view_state", state)
    return state


def _find_action(actions, action_id):
    from webstudio.actions.tree import find_action_anywhere
    try:
        if hasattr(actions, "actions"):
            return find_action_anywhere(actions, action_id)
        return action_path(actions, action_id)[1]
    except Exception as exc:
        raise WiringError(str(exc)) from exc


def _string_params(action):
    spec = get_spec(str(action.get("name") or ""))
    for key, value in list(action.items()):
        if not isinstance(value, str):
            continue
        param = spec.param(key) if spec is not None else None
        yield key, value, param


def _setting_value(action, key):
    """An output setting's own value, ignoring a mere schema default.

    New actions are normalised with their default settings written in, so a
    field such as Get_Page_Title's ``save_to=page_title`` holds a name the user
    never chose.  It is an implicit destination, not a binding: the port still
    looks unwired on the canvas and there is no variable card to wire from.
    Only a value the user actually wrote counts as an existing output.
    """
    value = str(action.get(key) or "").strip()
    if not value:
        return ""
    spec = get_spec(str(action.get("name") or ""))
    param = spec.param(key) if spec is not None else None
    default = str(getattr(param, "default", "") or "").strip().lstrip("@")
    if default and value.lstrip("@") == default:
        return ""
    return value


def output_reference(action, port=None):
    """The variable an action output writes, or ``None``."""
    keys = []
    if port is not None:
        keys = list(getattr(port, "params", None) or [])
    if not keys:
        spec = get_spec(str(action.get("name") or ""))
        keys = [param.key for param in spec.params
                if is_output_param(param)] if spec is not None else []
    from webstudio.graph.refs import scan_text
    from webstudio.actions.runtime.values import split_set_assignment
    for key in keys:
        value = _setting_value(action, key)
        if not value:
            continue
        if (str(action.get("name") or "") in (
                "Set_Variable", "Math_Operation") and key == "assignment"):
            # An assignment writes its target and reads its value.  A bare
            # ``@name`` has no target: it is not an output at all.  Check the
            # target before scan_text(), which would otherwise report the
            # first value read as if it were the variable written.
            pieces = split_set_assignment(value)
            if pieces is None or not pieces[0].strip():
                continue
            access = parse_access(pieces[0].strip().lstrip("@"))
            if access is not None:
                return access
            continue
        if value.startswith("@"):
            access = parse_access(value[1:])
            if access is not None:
                return access
        found = scan_text(value)
        if found:
            return found[0]
        if "=" in value:
            target = value.split("=", 1)[0].strip().lstrip("@")
            access = parse_access(target)
            if access is not None:
                return access
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", value):
            return Access(value)
    return None


def references_name(actions, name):
    """Whether any action setting reads or writes ``name``."""
    target = Access(name)
    for action in iter_actions(actions):
        for _key, value, _param in _string_params(action):
            if parse_access(value.strip().lstrip("@")) == target:
                return True
            if re.search(r"[@]?" + re.escape(name) + r"\b", value):
                return True
    return False


def type_of_output(action, port=None, default=ANY):
    """The port kind of an action output."""
    if port is not None:
        kind = getattr(port, "kind", ANY)
        return kind if kind != ANY else default
    access = output_reference(action, port)
    from webstudio.graph.ports import analyze
    io = analyze(action)
    for write in io.writes:
        if access is None or write.access == access:
            return write.kind
    return default


def _next_transient_name(actions, registry):
    used = set(variable_registry.all_names(registry))
    counter = 1
    while True:
        name = f"{TRANSIENT_PREFIX}{counter}"
        if name not in used and not references_name(actions, name):
            return name
        counter += 1


def rewrite_references(actions, old, new):
    """Rewrite references to ``old`` through the parser-aware rewriter."""
    return _rewrite_all(actions, old, new)


def reference_rewrite_problem(actions, old):
    """Why ``old`` cannot be renamed safely, or ``None`` when it can."""
    for action in iter_actions(actions):
        for _key, value, param in _string_params(action):
            if param is not None and param.type is ParamType.CODE \
                    and (old in value or "@" + old in value):
                return (
                    f"Cannot rename '{old}': it appears in Python code or an "
                    "extension, where an automatic rewrite is not safe.")
    return None


def _rewrite_all(actions, old, new):
    """Rewrite references to ``old`` through the parser-aware rewriter."""
    problem = reference_rewrite_problem(actions, old)
    if problem is not None:
        raise WiringError(problem)
    old_access = Access(old)
    replacement = "@" + new
    changed = False
    for action in iter_actions(actions):
        for key, value, param in _string_params(action):
            if param is None:
                from webstudio.graph.rewire import replace_in_expression
                result = replace_in_expression(value, old_access, replacement)
            else:
                updated = dict(action)
                rewrite_param(updated, param, old_access, replacement)
                result = updated.get(key, value)
            if result == value:
                # Assignment targets are bare names, not ``@references``.
                # The parser-aware rewriter cannot see those, so handle only
                # exact identifier occurrences after it has had its chance.
                result = re.sub(
                    r"(?<![A-Za-z0-9_])" + re.escape(old)
                    + r"(?![A-Za-z0-9_])", new, value)
            if result != value:
                action[key] = result
                changed = True
    return changed


def _set_output(action, key, name, path=()):
    """Rewrite one output setting while keeping assignment targets intact."""
    from webstudio.graph.rewire import output_name, rewrite_output
    spec = get_spec(str(action.get("name") or ""))
    param = spec.param(key) if spec is not None else key
    if not rewrite_output(action, param, name, path):
        expected = output_name(name, path)
        current = str(action.get(key) or "").strip()
        assignment_target = current.split("=", 1)[0].strip().lstrip("@") \
            if "=" in current else ""
        if current not in (expected, "@" + expected) \
                and assignment_target != expected:
            if str(action.get("name") or "") in (
                    "Set_Variable", "Math_Operation") \
                    and key == "assignment":
                # Old wires could leave a bare ``@name`` here.  It is not an
                # assignment, so repair it: the generated variable becomes
                # the target and any existing value expression is kept.
                action[key] = expected + " = " + current
            else:
                action[key] = "@" + expected


def _write_input_reference(action, key, text):
    """Put a variable reference into an input, keeping assignment targets."""
    from webstudio.graph.refs import scan_text
    from webstudio.graph.rewire import (
        replace_in_expression, write_assignment_reference,
    )
    if write_assignment_reference(action, key, text):
        return
    current = str(action.get(key) or "")
    old = next(iter(scan_text(current)), None)
    if old is not None:
        action[key] = replace_in_expression(current, old, text)
    elif current:
        action[key] = current + " " + text
    else:
        action[key] = text


def _commit(target):
    push = getattr(target, "push_undo_state", None)
    if callable(push):
        push()
    changed = getattr(target, "command_changed", None)
    if callable(changed):
        changed()


def connect_action_output(target, source_id, source_port, dest_id, dest_port,
                          producer_type=ANY):
    """Connect an action output to an action input via a transient value.

    The output must be unbound.  A second destination is refused; fan-out
    must go through a normal variable output.
    """
    actions = _actions(target)
    source = _find_action(actions, source_id)
    destination = _find_action(actions, dest_id)
    if source is destination:
        raise WiringError("An action cannot wire its output to itself.")
    if getattr(source_port, "side", "out") != "out":
        raise WiringError("Start the wire at an action output.")
    if getattr(dest_port, "side", "in") != "in":
        raise WiringError("End the wire at an action input.")
    existing = output_reference(source, source_port)
    if existing is not None:
        # Dropping an output onto an input that already reads it is a no-op,
        # not a second destination.  Accept it so re-drawing a faint wire does
        # not report an error for a wire that is already there.
        from webstudio.graph.refs import scan_text
        already = any(
            access.root == existing.root
            and tuple(access.path) == tuple(existing.path)
            for key in (getattr(dest_port, "params", None) or [])
            for access in scan_text(str(destination.get(key) or "")))
        if already:
            return "@" + existing.root
        # A generated value whose reader has gone is not a real wire.  Remove
        # it from the writer as well, so this connection can be made instead
        # of failing on a name that no longer means anything.
        registry = _registry(target)
        if (existing.root.startswith(TRANSIENT_PREFIX)
                and existing.root not in _transient_readers(actions)):
            if variable_registry.find(registry, existing.root) is not None:
                variable_registry.remove(registry, existing.root)
            _clear_writers(actions, existing.root)
            existing = None
        if existing is not None:
            raise WiringError(
                "That output already has one wire. Click the circle on the "
                "wire to name its value or disconnect it before wiring it "
                "somewhere else.")
    registry = _registry(target)
    name = _next_transient_name(actions, registry)
    kind = type_of_output(source, source_port, producer_type)
    type_name = _PORT_TO_TYPE.get(kind, "any")
    _commit(target)
    # Write the producer and the one consumer.
    from webstudio.graph.rewire import reference_text
    for key in (getattr(source_port, "params", None) or []):
        _set_output(source, key, name)
    text = reference_text(name)
    for key in (getattr(dest_port, "params", None) or []):
        _write_input_reference(destination, key, text)
    variable_registry.add(
        registry, name, kind=variable_registry.TRANSIENT, type=type_name)
    return name


def bind_output_to_variable(target, source_id, source_port, name, path=()):
    """Point one action output at a named variable."""
    actions = _actions(target)
    source = _find_action(actions, source_id)
    if getattr(source_port, "side", "out") != "out":
        raise WiringError("Start the wire at an action output.")
    name = _validate_name(name)
    keys = getattr(source_port, "params", None) or []
    if not keys:
        raise WiringError("That output has no setting to change.")
    _commit(target)
    for key in keys:
        _set_output(source, key, name, path)
    return "@" + name


def bind_variable_output_to_input(target, name, dest_id, dest_port, path=()):
    """Use a variable output in one action input; fan-out is allowed."""
    actions = _actions(target)
    destination = _find_action(actions, dest_id)
    if getattr(dest_port, "side", "in") != "in":
        raise WiringError("End the wire at an action input.")
    name = _validate_name(name)
    from webstudio.graph.rewire import reference_text
    text = reference_text(name, path)
    keys = getattr(dest_port, "params", None) or []
    if not keys:
        # A port with no setting can be filled with a variable by the UI;
        # there is nothing to rewrite here.
        return text
    _commit(target)
    for key in keys:
        if (str(destination.get("name") or "") in (
                "Set_Variable", "Math_Operation")
                and key == "assignment"):
            _write_input_reference(destination, key, text)
        elif not str(destination.get(key) or ""):
            destination[key] = text.lstrip("@") \
                if str(name).startswith("__") else text
        else:
            _write_input_reference(destination, key, text)
    return text


def disconnect_output(target, source_id, source_port):
    """Clear one action output, removing an orphaned transient value."""
    actions = _actions(target)
    source = _find_action(actions, source_id)
    reference = output_reference(source, source_port)
    keys = getattr(source_port, "params", None) or []
    if reference is None and not any(source.get(key) for key in keys):
        return False
    registry = _registry(target)
    transient = reference.root if reference is not None else None
    _commit(target)
    for key in keys:
        source[key] = ""
    if transient is not None and transient.startswith(TRANSIENT_PREFIX):
        cleanup_orphans(target, registry, actions)
    return True


def restore_transient_references(actions, registry, cleanup=True):
    """Restore transient entries for values already used by the actions.

    An older project could keep a ``@__value_N`` or a typed reference in a
    setting without a registry entry, so the graph showed a wire to a value
    that did not exist.  Reconcile the library, drop half-wires, then
    reconcile again so only real values remain.  Mid-batch callers pass
    ``cleanup=False``: one end of a new wire may be waiting for the other.
    """
    from webstudio.variables import library
    registry[:] = library.reconcile(actions, registry)
    if cleanup:
        cleanup_orphans(None, registry, actions)
        registry[:] = library.reconcile(actions, registry)
    return registry


def restore_hidden_references(actions, registry):
    """Compatibility spelling for :func:`restore_transient_references`."""
    return restore_transient_references(actions, registry)


def _output_keys(action):
    spec = get_spec(str(action.get("name") or ""))
    if spec is None:
        return []
    return [param.key for param in spec.params
            if is_output_param(param)]


def disconnect_edge(target, name, src, dst=""):
    """Remove one wire by its endpoints, transient or declared.

    A declared variable may have other readers, so only the wire's own ends are
    cleared.  A transient value is removed when no reference is left.
    """
    if str(name or "").startswith(TRANSIENT_PREFIX):
        return disconnect_transient(target, name, src, dst)
    actions = _actions(target)
    changed = _clear_readers(
        [action for action in iter_actions(actions)
         if str(action.get("id") or "") == str(dst) or not dst], name)
    if not changed:
        # A wire into a variable card has no reader setting to clear; break
        # it at the writer instead.
        changed = _clear_writers(
            [action for action in iter_actions(actions)
             if str(action.get("id") or "") == str(src)], name)
    if changed:
        _commit(target)
    return changed


def detach_input(target, dest_id, port):
    """Remove the wire that currently ends at one input port.

    Used when a wire is dragged away from an input: clearing the reader alone
    is not enough for a generated value, since its writer would then be left
    holding a value nobody reads.
    """
    from webstudio.graph.refs import Access, scan_text
    from webstudio.graph.rewire import replace_in_expression
    actions = _actions(target)
    destination = _find_action(actions, dest_id)
    name = str(getattr(port, "root", "") or "")
    keys = [key for key in (getattr(port, "params", None) or [])
            if any(item.root == name for item in scan_text(
                str(destination.get(key) or "")))]
    if not keys:
        return False
    _commit(target)
    for key in keys:
        value = str(destination.get(key) or "")
        stripped = value.strip()
        if stripped == name or stripped == "@" + name:
            destination[key] = ""
        elif "=" in value:
            left, right = value.split("=", 1)
            if right.strip() == "@" + name:
                destination[key] = left.strip() + " = "
            else:
                destination[key] = replace_in_expression(
                    value, Access(name), "").strip()
        else:
            destination[key] = replace_in_expression(
                value, Access(name), "").strip()
    if name.startswith(TRANSIENT_PREFIX):
        cleanup_orphans(target, _registry(target), actions)
    return True


def disconnect_transient(target, name, source_id="", dest_id=""):
    """Remove a transient wire: unbind its producer and its reader.

    ``name`` is the value on the wire.  The source and destination ids come
    from the midpoint token, so the two ends are changed together and the
    transient value is cleaned up when no reference is left.
    """
    actions = _actions(target)
    name = _validate_name(name)
    registry = _registry(target)
    from webstudio.graph.refs import Access, scan_text
    from webstudio.graph.rewire import replace_in_expression
    changed = False
    _commit(target)
    for action in iter_actions(actions):
        action_id = str(action.get("id") or "")
        if action_id == str(source_id):
            for key in _output_keys(action):
                access = output_reference(action, type(
                    "P", (), {"params": [key]})())
                if access is not None and access.root == name:
                    action[key] = ""
                    changed = True
        if action_id == str(dest_id) or not dest_id:
            for key, value, _param in _string_params(action):
                if not value or not any(
                        item.root == name for item in scan_text(value)):
                    continue
                stripped = value.strip()
                if stripped == name or stripped == "@" + name:
                    action[key] = ""
                elif "=" in value:
                    left, right = value.split("=", 1)
                    if right.strip() == "@" + name:
                        action[key] = left.strip() + " = "
                    else:
                        action[key] = replace_in_expression(
                            value, Access(name), "").strip()
                else:
                    action[key] = replace_in_expression(
                        value, Access(name), "").strip()
                changed = True
    cleanup_orphans(target, registry, actions)
    return changed


def disconnect_hidden(target, name, source_id="", dest_id=""):
    """Compatibility spelling for :func:`disconnect_transient`."""
    return disconnect_transient(target, name, source_id, dest_id)


def promote_transient(target, old_name, new_name, position=(0, 0), level=""):
    """Promote a transient value and give it a declared variable card."""
    actions = _actions(target)
    old_name = _validate_name(old_name)
    new_name = _validate_name(new_name)
    registry = _registry(target)
    variable = variable_registry.find(registry, old_name)
    if variable is None or not variable.transient:
        raise WiringError(f"There is no transient value called '{old_name}'.")
    if not references_name(actions, old_name):
        raise WiringError("That transient value is no longer used.")
    if variable_registry.find(registry, new_name) is not None:
        raise WiringError(f"A variable called '{new_name}' already exists.")
    if old_name != new_name:
        problem = reference_rewrite_problem(actions, old_name)
        if problem is not None:
            raise WiringError(problem)
    _commit(target)
    _rewrite_all(actions, old_name, new_name)
    variable.name = new_name
    variable.kind = variable_registry.DECLARED
    if not getattr(variable, "has_initial", False):
        initial = getattr(target, "variables", None)
        if isinstance(initial, dict):
            initial[new_name] = "" if variable.type in (
                "string", "any") else _empty_for(variable.type)
            variable.has_initial = True
    card = {
        "id": f"card_{new_name}",
        "variable": new_name,
        "x": position[0],
        "y": position[1],
        "expanded_paths": [],
    }
    state = _view_state(target)
    graph = state.setdefault("graph", {})
    cards = graph.setdefault("variable_cards", {})
    cards.setdefault(str(level), []).append(card)
    return variable


def promote_hidden(target, old_name, new_name, position=(0, 0), level=""):
    """Compatibility spelling for :func:`promote_transient`."""
    return promote_transient(target, old_name, new_name, position, level)


def _empty_for(type_name):
    from webstudio.variables.types import BY_NAME
    kind = BY_NAME.get(type_name)
    return kind.empty if kind is not None else ""


def rename_variable(target, old_name, new_name):
    """Rename a variable and rewrite every reference to it."""
    actions = _actions(target)
    old_name = _validate_name(old_name)
    new_name = _validate_name(new_name)
    registry = _registry(target)
    variable = variable_registry.find(registry, old_name)
    if variable is None:
        raise WiringError(f"There is no variable called '{old_name}'.")
    if old_name != new_name and variable_registry.find(registry, new_name):
        raise WiringError(f"A variable called '{new_name}' already exists.")
    if old_name != new_name:
        problem = reference_rewrite_problem(actions, old_name)
        if problem is not None:
            raise WiringError(problem)
    _commit(target)
    if old_name != new_name:
        _rewrite_all(actions, old_name, new_name)
        variables = getattr(target, "variables", None)
        if isinstance(variables, dict) and old_name in variables:
            variables[new_name] = variables.pop(old_name)
        variable.name = new_name
        state = _view_state(target)
        for card in view_state_module.cards_for(state):
            if card.get("variable") == old_name:
                card["variable"] = new_name
    return variable


def _transient_readers(actions):
    """Transient values still read by at least one action setting."""
    from webstudio.graph.refs import scan_text
    readers = set()
    for action in iter_actions(actions):
        for _key, value, _param in _string_params(action):
            for access in scan_text(str(value or "")):
                if access.root.startswith(TRANSIENT_PREFIX):
                    readers.add(access.root)
    return readers


def _transient_writers(actions):
    """Transient values still written by an action output."""
    writers = set()
    for action in iter_actions(actions):
        for key in _output_keys(action):
            access = output_reference(action, type(
                "P", (), {"params": [key]})())
            if access is not None and access.root.startswith(TRANSIENT_PREFIX):
                writers.add(access.root)
    return writers


def _hidden_readers(actions):
    """Compatibility spelling for :func:`_transient_readers`."""
    return _transient_readers(actions)


def _hidden_writers(actions):
    """Compatibility spelling for :func:`_transient_writers`."""
    return _transient_writers(actions)


def _clear_writers(actions, name):
    """Clear every output setting that writes ``name``."""
    changed = False
    for action in iter_actions(actions):
        for key in _output_keys(action):
            access = output_reference(action, type(
                "P", (), {"params": [key]})())
            if access is not None and access.root == name:
                action[key] = ""
                changed = True
    return changed


def _clear_readers(actions, name):
    """Remove every read of ``name`` from its settings."""
    from webstudio.graph.refs import Access, scan_text
    from webstudio.graph.rewire import replace_in_expression
    changed = False
    for action in iter_actions(actions):
        for key, value, _param in _string_params(action):
            if not any(item.root == name for item in scan_text(value)):
                continue
            stripped = str(value).strip()
            if stripped == name or stripped == "@" + name:
                action[key] = ""
            elif "=" in value:
                left, right = value.split("=", 1)
                if right.strip() == "@" + name:
                    action[key] = left.strip() + " = "
                else:
                    action[key] = replace_in_expression(
                        value, Access(name), "").strip()
            else:
                action[key] = replace_in_expression(
                    value, Access(name), "").strip()
            changed = True
    return changed


def cleanup_orphans(target, registry=None, actions=None):
    """Keep a generated value only while both ends of its wire exist.

    A generated transient is nothing but the middle of one wire.  If nobody
    reads it or nobody writes it, clear whichever end is left and forget the
    value, so no dangling setting or invisible variable survives.
    """
    actions = actions if actions is not None else _actions(target)
    registry = registry if registry is not None else _registry(target)
    writers = _transient_writers(actions)
    readers = _transient_readers(actions)
    removed = []
    for variable in list(registry):
        if not variable.transient or not variable.generated:
            continue
        if variable.name in writers and variable.name in readers:
            continue
        _clear_writers(actions, variable.name)
        _clear_readers(actions, variable.name)
        registry.remove(variable)
        removed.append(variable.name)
    return removed


def validate_bindings(actions, registry=None):
    """Check output fan-out and transient-value integrity.

    Returns a list of human-readable problems.  A declared variable may have
    many readers, but a transient value is readable once and an action output
    that writes it has exactly one destination.
    """
    problems = []
    from webstudio.graph.refs import scan_text
    for action in iter_actions(actions):
        action_id = str(action.get("id") or "")
        for key, value, _param in _string_params(action):
            reference = output_reference(action, type(
                "P", (), {"params": [key]})())
            if reference is None:
                continue
            roots = {item.root for item in scan_text(value)}
            if "=" in value:
                roots.add(reference.root)
            if not roots:
                roots.add(reference.root)
            if len(roots) > 1:
                problems.append(
                    f"Output {key} of {action_id} has {len(roots)} "
                    "destinations; an action output may have only one.")
    writers = _transient_writers(actions)
    readers = _transient_readers(actions)
    for name in sorted(writers | readers):
        if name not in writers:
            problems.append(f"Transient value '{name}' has no writer.")
        elif name not in readers:
            problems.append(f"Transient value '{name}' has no reader.")
    from webstudio.variables import library
    transient_names = {
        item.name for item in (registry or ())
        if item.kind == variable_registry.TRANSIENT
    } | writers | readers
    for name in sorted(transient_names):
        count = library.transient_readers(actions, name)
        if count > 1:
            problems.append(
                f"Transient value '{name}' is read by {count} settings; "
                "promote it to a normal variable first.")
    return problems
