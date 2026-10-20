# -*- coding: utf-8 -*-
"""Graph gestures expressed as ordinary project commands.

Every semantic edit goes through ``engine.carry_out`` and is therefore an
``actions/edit`` command.  This module only decides which setting changes and
builds the command line; it never touches an action or the registry directly.
"""

from contextlib import contextmanager

from webstudio.actions.registry import get_spec
from webstudio.actions.tree import find_action_anywhere, iter_actions
from webstudio.command_engine.engine import carry_out
from webstudio.graph import binding
from webstudio.graph.refs import scan_text
from webstudio.graph.rewire import reference_text
from webstudio.graph.wiring import WiringError, output_reference


@contextmanager
def _batch(target):
    begin = getattr(target, "begin_command_batch", None)
    end = getattr(target, "end_command_batch", None)
    if callable(begin) and callable(end):
        begin()
    try:
        yield
    finally:
        if callable(end):
            end()


def _action(target, action_id):
    return find_action_anywhere(target, action_id)


def _keys(port):
    return list(getattr(port, "params", None) or [])


def set_setting(target, action_id, key, value):
    """Change one setting with an ``actions/edit`` command."""
    from webstudio.command_engine.language import SEPARATOR, escape_piece
    from webstudio.settings.encoding import encode_setting
    action = _action(target, action_id)
    if str(action.get(key) or "") == str(value):
        return False
    spec = get_spec(str(action.get("name") or ""))
    param = spec.param(key) if spec is not None else None
    piece = f"{key}={encode_setting(param, value)}"
    line = SEPARATOR.join(escape_piece(item) for item in (
        "actions", "edit", str(action_id), piece))
    carry_out(target, line)
    return True


def bind_input(target, action_id, port, name, path=()):
    action = _action(target, action_id)
    changed = False
    for key in _keys(port):
        value = binding.insert_reference(
            action, key, name, role="read", path=path)
        changed |= set_setting(target, action_id, key, value)
    return changed


def bind_output(target, action_id, port, name, path=()):
    action = _action(target, action_id)
    changed = False
    for key in _keys(port):
        value = binding.insert_reference(
            action, key, name, role="write", path=path)
        changed |= set_setting(target, action_id, key, value)
    return changed


def unbind(target, action_id, port, name=""):
    """Remove one wire endpoint from the settings named by ``port``."""
    action = _action(target, action_id)
    changed = False
    for key in _keys(port):
        current = str(action.get(key) or "")
        wanted = name or next(
            (item.root for item in scan_text(current)
             if item.root.startswith(binding.TRANSIENT_PREFIX)), "")
        value = binding.remove_reference(action, key, wanted) if wanted else ""
        changed |= set_setting(target, action_id, key, value)
    return changed


def clear_output(target, action_id, port):
    return unbind(target, action_id, port, "")


def connect_action_output(target, src_id, src_port, dst_id, dst_port,
                          producer_type=binding.ANY):
    """Join two action outputs via a generated value when needed."""
    source = _action(target, src_id)
    existing = set()
    reference = output_reference(source, src_port)
    if reference is not None:
        existing.add(reference.root)
    name = next(iter(existing), "")
    if not name:
        name = binding.next_transient_name(target.actions)
    with _batch(target):
        if not existing:
            bind_output(target, src_id, src_port, name)
        bind_input(target, dst_id, dst_port, name)
    return name


def bind_variable_output_to_input(target, name, dest_id, dest_port, path=()):
    with _batch(target):
        return bind_input(target, dest_id, dest_port, name, path)


def set_output_to_variable(target, src_id, src_port, name, path=()):
    """Wire an output to a variable, or break that wire on a second drop."""
    action = _action(target, src_id)
    keys = _keys(src_port)
    wanted = str(name or "").lstrip("@")
    current = [str(action.get(key) or "").strip().lstrip("@")
               for key in keys]
    if keys and all(value == wanted for value in current):
        return clear_output(target, src_id, src_port)
    with _batch(target):
        return bind_output(target, src_id, src_port, name, path)


def detach_input(target, dest_id, port):
    """Drop the wire ending at one input, leaving other readers alone."""
    return unbind(target, dest_id, port)


def disconnect_output(target, src_id, src_port):
    return clear_output(target, src_id, src_port)


def output_port_for(target, action_id, name):
    """The exact output setting that writes ``name``, for wire endpoints."""
    from webstudio.actions.registry import get_spec
    from webstudio.graph.model import OUT, Port
    from webstudio.graph.ports import is_output_param
    action = _action(target, action_id)
    spec = get_spec(str(action.get("name") or ""))
    keys = [p.key for p in spec.params if is_output_param(p)] if spec else []
    for key in keys:
        reference = output_reference(action, type(
            "P", (), {"params": [key]})())
        if reference is not None and reference.root == name:
            return Port(OUT, name, (), params=[key], owner=action_id)
    return None


def disconnect_edge(target, name, src, dst, src_port=None, dst_port=None):
    """Remove one wire, using the settings it actually occupies."""
    changed = False
    transient = str(name or "").startswith(binding.TRANSIENT_PREFIX)
    with _batch(target):
        if dst_port is not None:
            changed |= unbind(target, dst, dst_port, name)
        if src_port is not None and (transient or dst_port is None):
            changed |= unbind(target, src, src_port, name)
        if dst_port is None and src_port is None:
            # Fallback for callers that only know node ids: remove the value
            # from every setting that mentions it, one setting at a time.
            from webstudio.actions.registry import get_spec
            from webstudio.graph.ports import is_output_param
            for action in list(iter_actions(target.actions)):
                spec = get_spec(str(action.get("name") or ""))
                for key, value in list(action.items()):
                    if not isinstance(value, str) or name not in value:
                        continue
                    new = binding.remove_reference(action, key, name)
                    output = bool(spec and any(
                        param.key == key and is_output_param(param)
                        for param in spec.params))
                    if output and value.strip().lstrip("@") == name:
                        new = ""
                    if new != value:
                        changed |= set_setting(
                            target, str(action.get("id") or ""), key, new)
    return changed


def _transient_type(target, name):
    """Best-effort type for a generated value, from its writer's setting."""
    from webstudio.actions.registry import get_spec
    from webstudio.graph.ports import is_output_param
    for action in iter_actions(target.actions):
        spec = get_spec(str(action.get("name") or ""))
        if spec is None:
            continue
        for param in spec.params:
            if not is_output_param(param):
                continue
            value = str(action.get(param.key) or "").strip().lstrip("@")
            if value.split("=", 1)[0].strip() == name:
                accepted = tuple(getattr(param, "accepts", ()) or ())
                if len(accepted) == 1 and isinstance(accepted[0], type):
                    return {
                        str: "string", int: "integer", float: "number",
                        bool: "boolean", dict: "dictionary", list: "list",
                    }.get(accepted[0], "any")
    return "any"


def promote_transient(target, old_name, new_name, position=(0, 0), level=""):
    """Give a generated value a name, using ordinary project commands."""
    from webstudio.command_engine.language import SEPARATOR
    from webstudio.graph import view_state as vs
    from webstudio.variables import name_problem
    problem = name_problem(new_name)
    if problem:
        raise WiringError(problem)
    type_name = _transient_type(target, old_name)
    with _batch(target):
        rename_transient(target, old_name, new_name)
        text = SEPARATOR.join((
            "variables", "add", f"path={new_name}",
            f"type={type_name}", "value="))
        carry_out(target, text)
    state = getattr(target, "view_state", None)
    if isinstance(state, dict):
        graph = state.setdefault("graph", {})
        cards = graph.setdefault("variable_cards", {})
        entries = cards.setdefault(str(level), [])
        entries.append({
            "id": f"card_{new_name}", "variable": new_name,
            "x": position[0], "y": position[1], "expanded_paths": [],
        })
    return new_name


def rename_transient(target, old_name, new_name):
    """Rename a generated value everywhere it is referenced."""
    import re
    from webstudio.actions.spec import ParamType
    from webstudio.graph.refs import Access
    from webstudio.graph.rewire import replace_in_expression, rewrite_param
    old_access = Access(old_name)
    replacement = reference_text(new_name)
    changed = False
    with _batch(target):
        for action in list(iter_actions(target.actions)):
            action_id = str(action.get("id") or "")
            spec = get_spec(str(action.get("name") or ""))
            for key, value in list(action.items()):
                if not isinstance(value, str) or old_name not in value:
                    continue
                param = spec.param(key) if spec is not None else None
                if param is not None and param.type is ParamType.CODE:
                    raise WiringError(
                        f"Cannot rename '{old_name}': it appears in Python "
                        "code or an extension.")
                if param is not None:
                    edited = dict(action)
                    rewrite_param(edited, param, old_access, replacement)
                    new = edited.get(key, value)
                else:
                    new = replace_in_expression(value, old_access, replacement)
                if new == value:
                    new = re.sub(
                        r"(?<![A-Za-z0-9_])" + re.escape(old_name)
                        + r"(?![A-Za-z0-9_])", new_name, value)
                changed |= set_setting(target, action_id, key, new)
    return changed


def promote_hidden(target, old_name, new_name, position=(0, 0), level=""):
    """Compatibility spelling for :func:`promote_transient`."""
    return promote_transient(target, old_name, new_name, position, level)


def rename_hidden(target, old_name, new_name):
    """Compatibility spelling for :func:`rename_transient`."""
    return rename_transient(target, old_name, new_name)


__all__ = [
    "bind_input", "bind_output", "bind_variable_output_to_input",
    "clear_output", "connect_action_output", "detach_input",
    "disconnect_edge", "disconnect_output", "promote_hidden",
    "promote_transient", "rename_hidden", "rename_transient",
    "set_output_to_variable", "set_setting", "unbind",
]
