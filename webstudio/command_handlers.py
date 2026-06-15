# -*- coding: utf-8 -*-
"""What each command of the palette does to the project.

The palette only reads a line, looks the command up, and reports what comes
back.  Everything a command means lives here.  A window is asked for the few
things these handlers need: its actions and variables, a way to take an undo
step, and a way to say that something changed.

Every handler returns a sentence to show the user, and raises
:class:`webstudio.commands.CommandError` when the line cannot be carried out.
"""

from webstudio import commands
from webstudio import variables as variable_module
from webstudio.actions.catalog import get_spec, validate_action

# The keys of an action that belong to the workflow, not to its settings.
PROTECTED_KEYS = ("id", "name", "children", "collapsed")


def run(window, command, tail, context=None):
    """Carry out a command.  Returns what to tell the user.

    ``context`` carries things the command line cannot say, such as the
    block a freshly built action is to go into.  The same command line is
    used by the palette and by the dialogs.
    """
    handler = HANDLERS.get(command["id"])
    if handler is None:
        raise commands.CommandError(
            f"There is nothing to do for \"{command['id']}\".")
    return handler(window, tail, context=context)


def carry_out(window, text, context=None):
    """Read a command line and carry it out.

    This is the one way into the command engine: the palette and every
    dialog built from the schema use it, so neither can drift from the
    other.
    """
    command, tail = commands.parse_command(text)
    return run(window, command, tail, context=context)


# --------------------------------------------------------------------------- #
# Reading what a line says
# --------------------------------------------------------------------------- #
def _arguments(tail):
    items = commands.split_arguments(tail)
    return commands.words(items), commands.pairs(items)


def _settings_only(tail):
    """The settings a line gives, refusing plain words."""
    named, settings = _arguments(tail)
    if named:
        raise commands.CommandError(
            f'"{named[0]}" is not a setting: write "key=value".')
    return settings


def _words(tail, most):
    """The plain words a line gives, refusing more than the command takes."""
    named, settings = _arguments(tail)
    if len(named) > most:
        raise commands.CommandError(
            f'"{named[most]}" is not part of this command.')
    return named, settings


def _guard(window):
    """Refuse to work on a locked project."""
    if window.refuse_edit():
        raise commands.CommandError(
            "This project is locked, so nothing was changed.")


def _check_settings(name, settings):
    """Refuse a setting the action does not have, or one it owns itself."""
    spec = get_spec(name)
    if spec is None:
        raise commands.CommandError(f"There is no action called \"{name}\".")
    allowed = set()
    for param in spec.params:
        allowed.add(param.key)
        allowed.update(param.aliases)
    for key, _value in settings:
        if key in PROTECTED_KEYS:
            raise commands.CommandError(f"\"{key}\" cannot be set by hand.")
        if key not in allowed:
            raise commands.CommandError(
                f"\"{key}\" is not a setting of \"{name}\".")


def _is_block(action):
    return commands.is_block_action(action)


# --------------------------------------------------------------------------- #
# The actions
# --------------------------------------------------------------------------- #
def add_action(window, tail, context=None):
    """Add an action to the end of the workflow.

    A dialog may name the list it belongs to (the children of a block, for
    example) in the command context; the palette leaves it out and the
    action goes at the top level.
    """
    name, rest = commands.read_action_name(tail)
    if not name:
        raise commands.CommandError("No action was named.")
    spec = get_spec(name)
    if spec is None:
        raise commands.CommandError(f"There is no action called \"{name}\".")

    settings = _settings_only(rest)
    _check_settings(name, settings)

    action = commands.action_with_settings(window, {
        "name": name,
        "children": [] if spec.is_block else None,
        "collapsed": False,
    }, dict(settings))
    problems = validate_action(action, variables=getattr(window, "variables", None))
    if problems:
        raise commands.CommandError(" ".join(problems))

    target = (context or {}).get("target_list")
    if target is None:
        target = window.actions
    _guard(window)
    window.push_undo_state()
    target.append(action)
    window.command_changed()                      # assigns the id
    if context is not None:
        context["added_action"] = action
    return f"Added \"{name}\" as {action.get('id', '')}."


def edit_action(window, tail, context=None):
    """Change what an action does."""
    named, settings = _words(tail, 1)
    if not named:
        raise commands.CommandError("No action id was given.")

    _path, action = commands.action_path(window.actions, named[0])
    name = str(action.get("name") or "")
    _check_settings(name, settings)

    merged = commands.action_with_settings(window, action, dict(settings))
    problems = validate_action(
        merged, only=commands.setting_keys(name, dict(settings)),
        variables=getattr(window, "variables", None))
    if problems:
        raise commands.CommandError(" ".join(problems))

    _guard(window)
    window.push_undo_state()
    # The action keeps its place in the workflow; only its contents change.
    action.clear()
    action.update(merged)
    window.command_changed()
    if context is not None:
        context["edited_action"] = action
    return f"Changed {action.get('id')} ({action.get('name', 'action')})."


def delete_action(window, tail, context=None):
    """Take an action out of the workflow."""
    named, _settings_ = _words(tail, 1)
    if not named:
        raise commands.CommandError("No action was named.")

    path, action = commands.action_path(window.actions, named[0])
    _guard(window)
    window.push_undo_state()
    holding = commands.action_list(window.actions, path)
    del holding[path[-1] - 1]
    window.command_changed()
    return f"Deleted \"{action.get('name', 'the action')}\"."


def parent_action(window, tail, context=None):
    """Put an action inside a block."""
    named, _settings_ = _words(tail, 2)
    if len(named) < 2:
        raise commands.CommandError(
            "Give the id of the action and the id of the block that holds it.")

    child_path, child = commands.action_path(window.actions, named[0])
    _parent_path, parent = commands.action_path(window.actions, named[1])
    if parent is child or commands.holds(child, parent):
        raise commands.CommandError("An action cannot be put inside itself.")
    if not _is_block(parent):
        raise commands.CommandError(
            f"{named[1]} is not a block, so it cannot hold other actions.")

    _guard(window)
    window.push_undo_state()
    holding = commands.action_list(window.actions, child_path)
    del holding[child_path[-1] - 1]
    if not isinstance(parent.get("children"), list):
        parent["children"] = []
    parent["children"].append(child)
    parent["collapsed"] = False
    window.command_changed()
    return f"Put {child.get('id')} inside {parent.get('id')}."


def unparent_action(window, tail, context=None):
    """Take an action out of the one that holds it."""
    named, _settings_ = _words(tail, 1)
    if not named:
        raise commands.CommandError("No action was named.")

    path, action = commands.action_path(window.actions, named[0])
    if len(path) < 2:
        raise commands.CommandError("That action is not inside another one.")

    _guard(window)
    window.push_undo_state()
    holding = commands.action_list(window.actions, path)
    del holding[path[-1] - 1]
    # It goes out beside the one that held it, not in its place: the block
    # keeps where it was.
    outer = commands.action_list(window.actions, path[:-1])
    position = path[-2] - 1
    outer.insert(min(position + 1, len(outer)), action)
    window.command_changed()
    return f"Took \"{action.get('name', 'the action')}\" out."


def move_action(window, tail, step, word, context=None):
    """Move an action one place up or down among its brothers."""
    named, _settings_ = _words(tail, 1)
    if not named:
        raise commands.CommandError("No action was named.")

    path, action = commands.action_path(window.actions, named[0])
    _guard(window)
    holding = commands.action_list(window.actions, path)
    index = path[-1] - 1
    target = index + step
    if target < 0 or target >= len(holding):
        raise commands.CommandError(
            f"That action cannot move any further {word}.")

    window.push_undo_state()
    holding[index], holding[target] = holding[target], holding[index]
    window.command_changed()
    return f"Moved \"{action.get('name', 'the action')}\" {word}."


def move_action_up(window, tail, context=None):
    """Move an action one place up."""
    return move_action(window, tail, -1, "up", context=context)


def move_action_down(window, tail, context=None):
    """Move an action one place down."""
    return move_action(window, tail, 1, "down", context=context)


# --------------------------------------------------------------------------- #
# The variables
# --------------------------------------------------------------------------- #
def add_variable(window, tail, context=None):
    """Add a variable to the project."""
    settings = dict(_settings_only(tail))
    name = variable_module.normalize_name(settings.get("name"))
    type_name = str(settings.get("type") or "").strip().lower()
    value = settings.get("value", "")

    problem = variable_module.name_problem(name)
    if problem:
        raise commands.CommandError(problem)
    if type_name not in variable_module.BY_NAME:
        raise commands.CommandError(
            f"\"{type_name}\" is not a kind of variable.")
    if name in window.variables:
        raise commands.CommandError(
            f"There is already a variable called \"{name}\".")
    try:
        new_value = variable_module.parse_value(type_name, value)
    except variable_module.VariableError as exc:
        raise commands.CommandError(str(exc)) from exc

    _guard(window)
    window.push_undo_state()
    window.variables[name] = new_value
    window.command_changed(variables=True)
    return f"Added the variable \"{name}\"."


def edit_variable(window, tail, context=None):
    """Give a variable another value."""
    named, settings = _arguments(tail)
    if not named:
        raise commands.CommandError("No variable was named.")
    name = named[0]

    value = dict(settings).get("value")
    if value is None:
        # "variables\edit\<name>\<value>" is also understood; the value is
        # the rest of the line, separately written.
        _head, _, rest = str(tail or "").strip().partition(
            commands.SEPARATOR)
        value = rest
    value = str(value or "")
    if not value.strip():
        raise commands.CommandError(f"Give \"{name}\" a new value.")

    parent, key, old_value = commands.find_variable(window.variables, name)
    try:
        new_value = variable_module.parse_like(value, old_value)
    except variable_module.VariableError as exc:
        raise commands.CommandError(str(exc)) from exc

    _guard(window)
    window.push_undo_state()
    parent[key] = new_value
    window.command_changed(variables=True)
    return f"Changed the variable \"{name}\"."


def delete_variable(window, tail, context=None):
    """Take a variable out of the project."""
    named, _settings_ = _words(tail, 1)
    if not named:
        raise commands.CommandError("No variable was named.")

    parent, key, _value = commands.find_variable(window.variables, named[0])
    _guard(window)
    window.push_undo_state()
    del parent[key]
    window.command_changed(variables=True)
    return f"Deleted the variable \"{named[0]}\"."


def parent_variable(window, tail, context=None):
    """Put a variable inside a dictionary variable."""
    named, _settings_ = _words(tail, 2)
    if len(named) < 2:
        raise commands.CommandError(
            "Both a variable and the one to hold it were named.")

    parent, key, value = commands.find_variable(window.variables, named[0])
    holder, _holder_key, holder_value = commands.find_variable(
        window.variables, named[1])
    if not isinstance(holder_value, dict):
        raise commands.CommandError(
            f"\"{named[1]}\" is not a dictionary, so it cannot hold "
            "other variables.")
    if variable_module.holds_value(value, holder_value):
        raise commands.CommandError("A variable cannot be put inside itself.")
    if holder_value is not parent and key in holder_value:
        raise commands.CommandError(
            f"\"{named[1]}\" already holds a variable called \"{key}\".")

    _guard(window)
    window.push_undo_state()
    del parent[key]
    holder_value[key] = value
    window.command_changed(variables=True)
    return f"Put \"{named[0]}\" inside \"{named[1]}\"."


def unparent_variable(window, tail, context=None):
    """Take a variable out of the one that holds it."""
    named, _settings_ = _words(tail, 1)
    if not named:
        raise commands.CommandError("No variable was named.")

    parent, key, value = commands.find_variable(window.variables, named[0])
    if parent is window.variables:
        raise commands.CommandError(
            "That variable is not inside another one.")
    # A top level variable of that name would be hidden, so refuse rather
    # than write over it.
    if key in window.variables:
        raise commands.CommandError(
            f"There is already a variable called \"{key}\" at the top level.")

    _guard(window)
    window.push_undo_state()
    del parent[key]
    window.variables[key] = value
    window.command_changed(variables=True)
    return f"Took \"{named[0]}\" out."


def move_variable(window, tail, step, word, context=None):
    """Move a variable one place up or down among its brothers."""
    named, _settings_ = _words(tail, 1)
    if not named:
        raise commands.CommandError("No variable was named.")

    parent, key, _value = commands.find_variable(window.variables, named[0])
    _guard(window)

    keys = list(parent.keys())
    index = keys.index(key)
    target = index + step
    if target < 0 or target >= len(keys):
        raise commands.CommandError(
            f"That variable cannot move any further {word}.")

    window.push_undo_state()
    keys.insert(target, keys.pop(index))
    # A dictionary keeps the order it is given, so it is built again.
    rebuilt = {name: parent[name] for name in keys}
    parent.clear()
    parent.update(rebuilt)
    window.command_changed(variables=True)
    return f"Moved \"{key}\" {word}."


def move_variable_up(window, tail, context=None):
    """Move a variable one place up."""
    return move_variable(window, tail, -1, "up", context=context)


def move_variable_down(window, tail, context=None):
    """Move a variable one place down."""
    return move_variable(window, tail, 1, "down", context=context)


# --------------------------------------------------------------------------- #
# The commands
# --------------------------------------------------------------------------- #
HANDLERS = {
    "actions/add": add_action,
    "actions/edit": edit_action,
    "actions/delete": delete_action,
    "actions/parent": parent_action,
    "actions/unparent": unparent_action,
    "actions/moveup": move_action_up,
    "actions/movedown": move_action_down,
    "variables/add": add_variable,
    "variables/edit": edit_variable,
    "variables/delete": delete_variable,
    "variables/parent": parent_variable,
    "variables/unparent": unparent_variable,
    "variables/moveup": move_variable_up,
    "variables/movedown": move_variable_down,
}
