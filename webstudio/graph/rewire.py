# -*- coding: utf-8 -*-
"""Changing which variable an action reads.

The graph shows a wire for every ``@variable`` an action uses.  Moving the
end of a wire therefore means rewriting that reference inside the action's
settings.  This follows the same rules as :mod:`webstudio.graph.ports`, so a
wire that was drawn from a setting can be changed in that setting.
"""

from webstudio.graph.ports import _split_assignment, is_output_param
from webstudio.graph.refs import (
    DYNAMIC, path_label, parse_access, reference_span,
)


class RewireError(ValueError):
    """The wire cannot be changed in the way that was asked."""


def reference_text(root, path=()):
    """``@user.name`` for a variable and the part of it that is used."""
    if DYNAMIC in tuple(path):
        raise RewireError(
            "That value is picked while the workflow runs, so it cannot be "
            "wired by hand.")
    return "@" + path_label(root, path)


def _matches(access, old):
    return (access is not None and access.root == old.root
            and tuple(access.path) == tuple(old.path))


def replace_in_text(text, old, new):
    """``text`` with every reference to ``old`` written as ``new``."""
    text = str(text or "")
    out = []
    cursor = 0
    index = text.find("@")
    while index >= 0:
        end = reference_span(text, index)
        if end <= index:
            index = text.find("@", index + 1)
            continue
        span = text[index:end]
        if _matches(parse_access(span), old):
            replacement = new
        elif "@" in span[1:]:
            replacement = "@" + replace_in_text(span[1:], old, new)
        else:
            replacement = span
        out.append(text[cursor:index])
        out.append(replacement)
        cursor = end
        index = text.find("@", end)
    out.append(text[cursor:])
    return "".join(out)


def replace_in_expression(text, old, new):
    """The same, for an expression: only real references change."""
    text = str(text or "")
    try:
        from webstudio.actions.runtime.expressions import (
            nodes, parse_expression,
        )

        tree = parse_expression(text)
    except Exception:
        return replace_in_text(text, old, new)

    found = []

    def walk(node):
        if isinstance(node, nodes.Reference):
            found.append(node)
        elif isinstance(node, nodes.Unary):
            walk(node.operand)
        elif isinstance(node, nodes.Binary):
            walk(node.left)
            walk(node.right)
        elif isinstance(node, nodes.FunctionCall):
            for argument in node.arguments:
                walk(argument)

    walk(tree)
    for reference in sorted(found, key=lambda item: -item.position):
        start = reference.position
        original = reference.text
        if text[start:start + len(original)] != original:
            return replace_in_text(text, old, new)
        changed = replace_in_text(original, old, new)
        text = text[:start] + changed + text[start + len(original):]
    return text


def _bare(value, old, new):
    """A line that is just a variable path, with or without ``@``."""
    stripped = value.strip()
    prefix = "@" if stripped.startswith("@") else ""
    if _matches(parse_access(stripped.lstrip("@")), old):
        return prefix + new.lstrip("@")
    return value


def _lines(text, change):
    return "\n".join(change(line) for line in str(text or "").split("\n"))


def rewrite_param(action, param, old, new):
    """Point the setting ``param`` of ``action`` at ``new`` instead of
    ``old``.  Returns whether anything changed."""
    from webstudio.actions.spec import ParamType

    key = param.key if hasattr(param, "key") else str(param)
    value = action.get(key)
    if not isinstance(value, str) or not value:
        return False
    name = action.get("name", "")
    if name in ("Set_Variable", "Math_Operation") and key == "assignment":
        pieces = _split_assignment(value)
        if pieces is None:
            return False
        target, right = pieces
        result = (replace_in_text(target, old, new) + "="
                  + replace_in_expression(right, old, new))
    elif hasattr(param, "type"):
        result = _rewrite_by_type(value, name, param, old, new, ParamType)
    else:
        result = replace_in_text(value, old, new)
    if result == value:
        return False
    action[key] = result
    return True


def _rewrite_by_type(value, name, param, old, new, ParamType):
    if param.type is ParamType.VARIABLE:
        if value.strip().startswith("="):
            return "=" + replace_in_expression(value.strip()[1:], old, new)
        return _bare(value, old, new)
    if param.type in (ParamType.EXPRESSION, ParamType.CONDITION):
        return replace_in_expression(value, old, new)
    if param.widget == "subflow_arguments":
        def argument(line):
            head, equals, tail = line.partition("=")
            return head + equals + replace_in_text(tail, old, new)

        return _lines(value, argument)
    if param.widget == "variables" or param.type is ParamType.FILE_LIST:
        return _lines(value, lambda line: _bare(line, old, new))
    if param.type is ParamType.CODE and name == "Run_Python_Code":
        return value
    if param.type in (ParamType.SELECT, ParamType.BOOLEAN):
        return value
    return replace_in_text(value, old, new)


def output_name(root, path=()):
    """The name an action saves into: ``total`` or ``user.name``."""
    if DYNAMIC in tuple(path):
        raise RewireError(
            "That variable is picked while the workflow runs, so it cannot "
            "be wired by hand.")
    return path_label(root, path)


def rewrite_output(action, param, root, path=()):
    """Make the setting ``param`` save into ``root`` (and ``path``).
    Returns whether anything changed."""
    name = output_name(root, path)
    key = param.key if hasattr(param, "key") else str(param)
    value = str(action.get(key) or "")
    if action.get("name", "") in ("Set_Variable", "Math_Operation") \
            and key == "assignment":
        pieces = _split_assignment(value)
        if pieces is None:
            return False
        target, right = pieces
        stripped = target.strip()
        start = target.index(stripped[0]) if stripped else 0
        end = start + len(stripped)
        at = "@" if stripped.startswith("@") else ""
        result = target[:start] + at + name + target[end:] + "=" + right
    else:
        stripped = value.strip()
        if stripped.startswith("="):
            return False
        prefix_at = stripped.startswith("@") or (
            not stripped and getattr(param, "ref_prefix", "") == "@")
        result = ("@" if prefix_at else "") + name
    if result == value:
        return False
    action[key] = result
    return True


def write_assignment_reference(action, key, text):
    """Write ``text`` into an assignment, keeping its ``target = value`` form.

    An assignment names both the variable written and the value read.  It is
    both an input and an output, so a wire from either side must not replace
    the whole setting with a bare ``@reference``.  Returns whether this helper
    handled the setting; other settings follow the normal parameter rules.
    """
    if action.get("name") not in ("Set_Variable", "Math_Operation") \
            or key != "assignment":
        return False
    pieces = _split_assignment(str(action.get(key) or ""))
    if pieces is not None and pieces[0].strip():
        action[key] = pieces[0].strip() + " = " + str(text)
    else:
        # No target yet.  The incoming value becomes the variable the wire
        # created, so the action stays runnable and the wire can be drawn.
        root = str(text or "").lstrip("@").split(".", 1)[0].split("[", 1)[0]
        action[key] = root + " = " + str(text)
    return True


def fillable_params(spec):
    """The settings a variable can be dropped into, for a card that has no
    wire for it yet."""
    from webstudio.actions.spec import ParamType

    if spec is None or spec.name in ("Set_Variable", "Math_Operation"):
        return []
    kinds = (ParamType.TEXT, ParamType.MULTILINE, ParamType.INTEGER,
             ParamType.NUMBER, ParamType.VARIABLE, ParamType.EXPRESSION,
             ParamType.CONDITION)
    return [param for param in spec.params
            if param.type in kinds and not (
                param.type is ParamType.VARIABLE and is_output_param(param))
            and param.widget in ("", None)]


def fill_param(action, param, new):
    """Write ``new`` into a setting that did not read this variable yet."""
    from webstudio.actions.spec import ParamType

    current = str(action.get(param.key) or "").strip()
    if param.type is ParamType.VARIABLE:
        text = new if param.ref_prefix == "@" else new.lstrip("@")
    elif not current:
        text = new
    elif param.type in (ParamType.TEXT, ParamType.MULTILINE):
        text = current + " " + new
    else:
        text = new
    action[param.key] = text
