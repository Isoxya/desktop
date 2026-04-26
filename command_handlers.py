# -*- coding: utf-8 -*-
"""What each command of the palette does to the project.

The palette only reads a line, looks the command up, and reports what comes
back.  Everything a command means lives here.  A window is asked for the few
things these handlers need: its actions and variables, a way to take an undo
step, and a way to say that something changed.

Every handler returns a sentence to show the user, and raises
:class:`webstudio.commands.CommandError` when the line cannot be carried out.
"""

import copy
import os

from webstudio import commands
from webstudio import variables as variable_module
from webstudio.actions.catalog import get_spec, validate_action
from webstudio.utils.helpers import strip_action_ids

# The keys of an action that belong to the workflow, not to its settings.
PROTECTED_KEYS = ("id", "name", "children", "collapsed")


def run(window, command, tail, context=None):
    """Carry out a command.  Returns what to tell the user.

    ``context`` carries things the command line cannot say, such as the
    block a freshly built action is to go into.  The same command line is
    used by the palette and by the dialogs.
    """
    if getattr(window, "is_running", False):
        raise commands.CommandError(
            "Stop the automation before using commands.")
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


def _no_arguments(tail, command_name):
    """Refuse words or settings a no-argument command did not ask for."""
    named, settings = _arguments(tail)
    if named or settings:
        raise commands.CommandError(
            f"\"{command_name}\" takes no further arguments.")


def _guard(window):
    """Refuse to work on a locked project without announcing it twice."""
    checker = getattr(window, "edits_locked", None)
    if callable(checker):
        locked = bool(checker())
    else:
        state = getattr(window, "project_locked", None)
        if state is None:
            state = getattr(window, "locked", None)
        if state is not None:
            locked = bool(state)
        else:
            fallback = getattr(window, "refuse_edit", None)
            locked = bool(fallback()) if callable(fallback) else False
    if locked:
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
    items = settings.items() if hasattr(settings, "items") else settings
    for key, _value in items:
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

    settings, placement = commands.split_action_placement(
        dict(_settings_only(rest)))
    _check_settings(name, settings)

    action = commands.action_with_settings(window, {
        "name": name,
        "children": [] if spec.is_block else None,
        "collapsed": False,
    }, settings)
    problems = validate_action(action, variables=getattr(window, "variables", None))
    if problems:
        raise commands.CommandError(" ".join(problems))

    placement_target = None
    if placement:
        placement_target = commands.action_placement_target(
            window.actions, placement)
    target = (context or {}).get("target_list")
    if target is None:
        target = window.actions

    _guard(window)
    window.push_undo_state()
    if placement_target is None:
        target.append(action)
    elif placement_target[0] == "parent":
        holder = placement_target[1]
        children = holder.get("children")
        if not isinstance(children, list):
            children = []
            holder["children"] = children
        children.append(action)
        holder["collapsed"] = False
    else:
        _kind, destination, position = placement_target
        destination.insert(position, action)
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


def _move_count(named, settings):
    """How many places a move command asks for, one by default."""
    values = dict(settings)
    extra = [key for key, _value in settings if key != "count"]
    if extra:
        raise commands.CommandError(
            f"\"{extra[0]}\" is not part of this command.")
    if len(named) > 2:
        raise commands.CommandError(
            f"\"{named[2]}\" is not part of this command.")
    if len(named) > 1 and "count" in values:
        raise commands.CommandError(
            "Give the count once, either as a word or as count=.")
    raw = values.get("count", named[1] if len(named) > 1 else "1")
    try:
        count = int(str(raw).strip())
    except (TypeError, ValueError):
        raise commands.CommandError(
            f"\"{raw}\" is not a whole number of places.")
    if count < 1:
        raise commands.CommandError("The count must be at least 1.")
    return count


def move_action(window, tail, step, word, context=None):
    """Move an action a number of places up or down among its brothers."""
    named, settings = _arguments(tail)
    if not named:
        raise commands.CommandError("No action was named.")
    count = _move_count(named, settings)

    path, action = commands.action_path(window.actions, named[0])
    _guard(window)
    holding = commands.action_list(window.actions, path)
    index = path[-1] - 1
    target = index + step * count
    if target < 0 or target >= len(holding):
        distance = "one place" if count == 1 else f"{count} places"
        raise commands.CommandError(
            f"That action cannot move {distance} {word}.")

    window.push_undo_state()
    holding.insert(target, holding.pop(index))
    window.command_changed()
    distance = "one place" if count == 1 else f"{count} places"
    return (f"Moved \"{action.get('name', 'the action')}\" "
            f"{distance} {word}.")


def move_action_beside(window, tail, place, context=None):
    """Move an action just above or under another one.

    The target says which list the action belongs to: moving it above or
    under an action inside a block also parents it there, and takes it out of
    whatever list held it before.
    """
    named, settings = _words(tail, 2)
    if settings:
        raise commands.CommandError(
            f"\"{settings[0][0]}\" is not part of this command.")
    if len(named) < 2:
        raise commands.CommandError(
            "Give the action and the action to move it beside.")

    path, action = commands.action_path(window.actions, named[0])
    target_path, target = commands.action_path(window.actions, named[1])
    if action is target or commands.holds(action, target):
        raise commands.CommandError("An action cannot be moved inside itself.")

    _guard(window)
    destination = commands.action_list(window.actions, target_path)
    holding = commands.action_list(window.actions, path)
    window.push_undo_state()
    del holding[path[-1] - 1]
    position = destination.index(target)
    if place == "under":
        position += 1
    destination.insert(position, action)
    window.command_changed()
    return (f"Moved \"{action.get('name', 'the action')}\" "
            f"{place} \"{target.get('name', 'the action')}\".")


def move_action_above(window, tail, context=None):
    """Move an action just above another one."""
    return move_action_beside(window, tail, "above", context=context)


def move_action_under(window, tail, context=None):
    """Move an action just under another one."""
    return move_action_beside(window, tail, "under", context=context)


def move_action_up(window, tail, context=None):
    """Move an action one place up."""
    return move_action(window, tail, -1, "up", context=context)


def move_action_down(window, tail, context=None):
    """Move an action one place down."""
    return move_action(window, tail, 1, "down", context=context)


# --------------------------------------------------------------------------- #
# The variables
# --------------------------------------------------------------------------- #
def _unique_key(container, base):
    """A key that does not overwrite one already in a dictionary."""
    if not isinstance(container, dict):
        return base
    key = str(base)
    if key not in container:
        return key
    candidate = "moved_item"
    counter = 1
    while candidate in container:
        candidate = f"moved_item_{counter}"
        counter += 1
    return candidate


def _available_key(container, base):
    """The remembered name, with a suffix only when it is already taken."""
    key = str(base or "moved_item")
    if key not in container:
        return key
    counter = 1
    while f"{key}_{counter}" in container:
        counter += 1
    return f"{key}_{counter}"


def _source_name(parent, key):
    """The name a variable had before it was put in a list."""
    if isinstance(parent, list):
        return variable_module.list_item_name(parent, key)
    return str(key) if isinstance(key, str) else None


def _dict_key_for(source_parent, key):
    """The name a variable should keep when put in a dictionary."""
    name = _source_name(source_parent, key)
    return str(name) if name else "moved_item"


def add_variable(window, tail, context=None):
    """Add a variable, or a new item to a container."""
    settings = dict(_settings_only(tail))
    path_ref = str(settings.get("path") or "").strip()
    name = variable_module.normalize_name(settings.get("name"))
    type_name = variable_module.base_type(settings.get("type"))
    value = settings.get("value", "")
    parent_ref = str(settings.get("parent") or "").strip()

    if type_name not in variable_module.BY_NAME:
        raise commands.CommandError(
            f"\"{settings.get('type')}\" is not a kind of variable.")

    if path_ref:
        if "name" in settings or parent_ref:
            raise commands.CommandError(
                "Write either path= or name=/parent=, not both.")

        if (variable_module.needs_value(type_name)
                and "value" not in settings):
            raise commands.CommandError("Give the new item a value.")

        try:
            new_value = variable_module.parse_value(type_name, value)
        except variable_module.VariableError as exc:
            raise commands.CommandError(str(exc)) from exc

        container, key, is_list, parts = commands.variable_add_target(
            window.variables, path_ref)
        where = variable_module.format_path(parts)

        _guard(window)
        window.push_undo_state()
        if is_list:
            variable_module.insert_list_item(container, key, new_value)
        else:
            container[key] = new_value
        window.command_changed(variables=True)

        if not parts:
            return f"Added the variable \"{key}\"."
        if is_list:
            return f"Added an item under \"{where}\"."
        return f"Added \"{key}\" under \"{where}\"."

    container = window.variables
    key = name
    if parent_ref:
        _parent, _parent_key, found = commands.find_variable(
            window.variables, parent_ref)
        if isinstance(found, dict):
            container = found
            problem = variable_module.name_problem(name)
            if problem:
                raise commands.CommandError(problem)
            if name in container:
                raise commands.CommandError(
                    f"\"{parent_ref}\" already holds \"{name}\".")
        elif isinstance(found, list):
            container = found
            key = None
        else:
            raise commands.CommandError(
                f"\"{parent_ref}\" cannot hold other variables.")
    else:
        problem = variable_module.name_problem(name)
        if problem:
            raise commands.CommandError(problem)
        if name in container:
            raise commands.CommandError(
                f"There is already a variable called \"{name}\".")

    if variable_module.needs_value(type_name) and "value" not in settings:
        raise commands.CommandError(f"Give \"{name}\" a value.")

    try:
        new_value = variable_module.parse_value(type_name, value)
    except variable_module.VariableError as exc:
        raise commands.CommandError(str(exc)) from exc

    _guard(window)
    window.push_undo_state()
    if isinstance(container, list):
        variable_module.append_list_item(container, new_value)
    else:
        container[key] = new_value
    window.command_changed(variables=True)
    if key is None:
        return f"Added an item under \"{parent_ref}\"."
    if parent_ref:
        return f"Added \"{key}\" under \"{parent_ref}\"."
    return f"Added the variable \"{key}\"."


def edit_variable(window, tail, context=None):
    """Give a variable another value or name."""
    named, settings = _arguments(tail)
    if not named:
        raise commands.CommandError("No variable was named.")
    name = named[0]
    values = dict(settings)

    value = values.get("value")
    if value is None:
        # "variables\edit\<name>\<value>" is also understood; the value is
        # the rest of the line, separately written.
        _head, _, rest = str(tail or "").strip().partition(
            commands.SEPARATOR)
        if not rest.strip():
            raise commands.CommandError(f"Give \"{name}\" a new value.")
        value = rest
    value = str(value or "")

    parent, key, old_value = commands.find_variable(window.variables, name)
    try:
        new_value = variable_module.parse_like(value, old_value)
    except variable_module.VariableError as exc:
        raise commands.CommandError(str(exc)) from exc

    new_key = key
    rename = values.get("rename")
    if rename is not None:
        wanted = variable_module.normalize_name(rename)
        if wanted:
            if isinstance(parent, list):
                if str(wanted) != str(key):
                    raise commands.CommandError(
                        "A list item is addressed by its position, so it "
                        "cannot be renamed.")
            elif wanted != key:
                problem = variable_module.name_problem(wanted)
                if problem:
                    raise commands.CommandError(problem)
                if wanted in parent:
                    raise commands.CommandError(
                        f"There is already a variable called \"{wanted}\".")
                new_key = wanted

    _guard(window)
    window.push_undo_state()
    if new_key != key:
        # A dictionary keeps the order it is given.  Rebuild it in place so a
        # rename changes the key without moving the variable to the end.
        items = list(parent.items())
        parent.clear()
        for existing_key, existing_value in items:
            if existing_key == key:
                parent[new_key] = new_value
            else:
                parent[existing_key] = existing_value
    else:
        parent[key] = new_value
    window.command_changed(variables=True)
    if new_key != key:
        return f"Changed \"{name}\" and renamed it to \"{new_key}\"."
    return f"Changed the variable \"{name}\"."


def delete_variable(window, tail, context=None):
    """Take a variable or container item out of the project."""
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
    """Put a variable inside a dictionary or list variable."""
    named, _settings_ = _words(tail, 2)
    if len(named) < 2:
        raise commands.CommandError(
            "Both a variable and the one to hold it were named.")

    parent, key, value = commands.find_variable(window.variables, named[0])
    holder, _holder_key, holder_value = commands.find_variable(
        window.variables, named[1])
    if not isinstance(holder_value, (dict, list)):
        raise commands.CommandError(
            f"\"{named[1]}\" is not a dictionary or list, so it cannot hold "
            "other variables.")
    if variable_module.holds_value(value, holder_value):
        raise commands.CommandError("A variable cannot be put inside itself.")

    if isinstance(holder_value, list):
        name = _source_name(parent, key)
        _guard(window)
        window.push_undo_state()
        del parent[key]
        variable_module.append_list_item(holder_value, value, name)
        window.command_changed(variables=True)
        return f"Put \"{named[0]}\" at the end of \"{named[1]}\"."

    new_key = _dict_key_for(parent, key)
    if holder_value is not parent and new_key in holder_value:
        if isinstance(key, str):
            raise commands.CommandError(
                f"\"{named[1]}\" already holds a variable called \"{new_key}\".")
        new_key = _available_key(holder_value, new_key)

    _guard(window)
    window.push_undo_state()
    del parent[key]
    holder_value[new_key] = value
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
    if isinstance(key, str):
        # A top level variable of that name would be hidden, so refuse rather
        # than write over it.
        if key in window.variables:
            raise commands.CommandError(
                f"There is already a variable called \"{key}\" at the top level.")
        new_key = key
    else:
        remembered = _source_name(parent, key)
        candidate = variable_module.normalize_name(remembered)
        if candidate and not variable_module.name_problem(candidate):
            # A variable that came from a list keeps the name it went in
            # with; only a genuine collision adds a suffix.
            new_key = _available_key(window.variables, candidate)
        else:
            new_key = _unique_key(window.variables, "moved_item")

    _guard(window)
    window.push_undo_state()
    del parent[key]
    window.variables[new_key] = value
    window.command_changed(variables=True)
    return f"Took \"{named[0]}\" out as \"{new_key}\"."


def move_variable(window, tail, step, word, context=None):
    """Move a variable a number of places up or down among its brothers."""
    named, settings = _arguments(tail)
    if not named:
        raise commands.CommandError("No variable was named.")
    count = _move_count(named, settings)

    parent, key, _value = commands.find_variable(window.variables, named[0])
    _guard(window)

    keys = (list(parent.keys()) if isinstance(parent, dict)
            else list(range(len(parent))))
    index = keys.index(key)
    target = index + step * count
    if target < 0 or target >= len(keys):
        distance = "one place" if count == 1 else f"{count} places"
        raise commands.CommandError(
            f"That variable cannot move {distance} {word}.")

    window.push_undo_state()
    if isinstance(parent, dict):
        keys.insert(target, keys.pop(index))
        # A dictionary keeps the order it is given, so it is built again.
        rebuilt = {name: parent[name] for name in keys}
        parent.clear()
        parent.update(rebuilt)
    else:
        item, name = variable_module.pop_list_item(parent, index)
        variable_module.insert_list_item(parent, target, item, name)
    window.command_changed(variables=True)
    distance = "one place" if count == 1 else f"{count} places"
    return f"Moved \"{key}\" {distance} {word}."


def move_variable_beside(window, tail, place, context=None):
    """Move a variable just above or under another one.

    The target says which container the variable belongs to: moving it into
    a list or dictionary takes it out of whatever held it before.
    """
    named, settings = _words(tail, 2)
    if settings:
        raise commands.CommandError(
            f"\"{settings[0][0]}\" is not part of this command.")
    if len(named) < 2:
        raise commands.CommandError(
            "Give the variable and the one to move it beside.")

    parent, key, value = commands.find_variable(window.variables, named[0])
    target_parent, target_key, target = commands.find_variable(
        window.variables, named[1])
    if parent is target_parent and key == target_key:
        raise commands.CommandError("A variable cannot be moved beside itself.")
    if (isinstance(value, (dict, list))
            and variable_module.holds_value(value, target)):
        raise commands.CommandError(
            "A variable cannot be moved inside itself.")

    _guard(window)
    window.push_undo_state()
    source_name = _source_name(parent, key)
    new_key = None
    if isinstance(target_parent, dict):
        new_key = _dict_key_for(parent, key)
        if target_parent is window.variables:
            candidate = variable_module.normalize_name(new_key)
            new_key = (candidate
                       if candidate and not variable_module.name_problem(candidate)
                       else "moved_item")
        del parent[key]
        if new_key in target_parent:
            # A dictionary key from a dictionary keeps the older collision
            # spelling; a remembered list name keeps as much of itself as it
            # can and only then adds a suffix.
            new_key = (_unique_key(target_parent, new_key)
                       if isinstance(key, str)
                       else _available_key(target_parent, new_key))
        items = list(target_parent.items())
        position = next(index for index, (name, _value) in enumerate(items)
                        if name == target_key)
        if place == "under":
            position += 1
        items.insert(position, (new_key, value))
        target_parent.clear()
        target_parent.update(items)
    else:
        del parent[key]
        position = target_key
        if parent is target_parent and key < target_key:
            position -= 1
        if place == "under":
            position += 1
        variable_module.insert_list_item(
            target_parent, position, value, source_name)
    window.command_changed(variables=True)
    label = f' as "{new_key}"' if new_key else ""
    return (f"Moved \"{named[0]}\"{label} {place} \"{named[1]}\".")


def move_variable_above(window, tail, context=None):
    """Move a variable just above another one."""
    return move_variable_beside(window, tail, "above", context=context)


def move_variable_under(window, tail, context=None):
    """Move a variable just under another one."""
    return move_variable_beside(window, tail, "under", context=context)


def move_variable_up(window, tail, context=None):
    """Move a variable one place up."""
    return move_variable(window, tail, -1, "up", context=context)


def move_variable_down(window, tail, context=None):
    """Move a variable one place down."""
    return move_variable(window, tail, 1, "down", context=context)


# --------------------------------------------------------------------------- #
# The project settings
# --------------------------------------------------------------------------- #
def _project_name_of(window):
    getter = getattr(window, "project_name", None)
    if callable(getter):
        return str(getter() or "")
    path = str(getattr(window, "state_file_path", "") or "")
    return os.path.basename(path).removesuffix(".webstudio")


def _resolve_browser(value):
    """An installed browser record named by a label or, if unique, a name."""
    return commands.resolve_browser(value)


def _set_browser(config, browser):
    """Write one browser record into a project configuration."""
    config["browser"] = str(browser.get("name", ""))
    config["browser_type"] = str(browser.get("type", ""))
    config["browser_app_id"] = str(browser.get("app_id", ""))
    config["browser_exec"] = str(browser.get("exec", ""))


def _browser_token(config):
    from webstudio.browser import profiles as browser_profiles
    return browser_profiles.browser_token(
        config.get("browser"), config.get("browser_type"))


def _library_profile_names(token):
    from webstudio.browser import profiles as browser_profiles
    return [record["name"]
            for record in browser_profiles.list_library_profiles(token)]


def _resolve_profile(value, token):
    return commands.resolve_profile(value, token)


def _profile_key(token):
    from webstudio.browser import profiles as browser_profiles
    return ("builtin_profile" if token == browser_profiles.BUILTIN_TOKEN
            else "profile")


def _settle_profile(config, token):
    """Keep the selected profile valid when the browser changes."""
    from webstudio.browser import profiles as browser_profiles
    key = _profile_key(token)
    names = _library_profile_names(token)
    current = config.get(key)
    if current in names:
        return
    if names:
        config[key] = names[0]
    else:
        config[key] = browser_profiles.DEFAULT_PROFILE


def _save_project_settings(window, config):
    """Apply a whole project configuration through the existing save path."""
    handler = getattr(window, "on_project_settings_saved", None)
    if callable(handler):
        return handler(config) is not False
    live = getattr(window, "webdriver_config", None)
    if isinstance(live, dict):
        live.clear()
        live.update(copy.deepcopy(config))
    else:
        window.webdriver_config = copy.deepcopy(config)
    saver = getattr(window, "save_app_state", None)
    return saver() is not False if callable(saver) else True


def _refresh_project_settings(window):
    settings_window = getattr(window, "_settings_window", None)
    refresh = getattr(settings_window, "refresh_project_settings", None)
    if callable(refresh):
        try:
            refresh()
        except Exception:
            pass


def _requested_lock(values):
    """The lock state a ``lock=`` setting asks for, or ``None``."""
    if "lock" not in values:
        return None
    try:
        return variable_module.parse_value("boolean", values["lock"])
    except variable_module.VariableError as exc:
        raise commands.CommandError(str(exc)) from exc


def _project_locked(window):
    checker = getattr(window, "edits_locked", None)
    if callable(checker):
        return bool(checker())
    return bool(getattr(window, "project_locked", False))


def set_project_settings(window, tail, context=None):
    """Change this project's name, lock, browser, profile and defaults."""
    named, settings = _arguments(tail)
    if named:
        raise commands.CommandError(
            f'"{named[0]}" is not a setting: write "key=value".')
    if not settings:
        raise commands.CommandError("Name a project setting to change.")

    values = {}
    for key, value in settings:
        if key not in commands.PROJECT_SETTING_KEYS:
            choices = ", ".join(commands.PROJECT_SETTING_KEYS)
            raise commands.CommandError(
                f"\"{key}\" is not a project setting. Use one of: {choices}.")
        values[key] = value

    requested_lock = _requested_lock(values)
    running = bool(getattr(window, "is_running", False))
    locked = _project_locked(window)
    keys = set(values)

    # ``run`` already refuses every command while the automation is running.
    # These checks stay for direct handler callers and keep the error clear.
    if running and keys != {"lock"}:
        raise commands.CommandError(
            "Project settings cannot be changed while the automation is running.")
    if locked and keys != {"lock"}:
        raise commands.CommandError(
            "This project is locked. Set lock=false before changing anything "
            "else.")

    new_config = copy.deepcopy(getattr(window, "webdriver_config", {}) or {})
    rename_to = None
    if "project_name" in values:
        wanted = commands.strip_project_extension(
            str(values["project_name"]).strip())
        if not commands.is_safe_project_name(wanted):
            raise commands.CommandError(
                "Use a single project name without '/', '\\' or a leading dot.")
        current = _project_name_of(window)
        if wanted == current:
            values.pop("project_name", None)
            if not values:
                return f'The project is already named "{current}".'
        else:
            path = str(getattr(window, "state_file_path", "") or "")
            if path:
                target = os.path.join(os.path.dirname(path) or ".",
                                      f"{wanted}.webstudio")
                if (os.path.abspath(target) != os.path.abspath(path)
                        and os.path.exists(target)):
                    raise commands.CommandError(
                        f"A project named \"{wanted}\" already exists.")
            rename_to = wanted

    keys = set(values)
    if keys == {"lock"} and requested_lock == locked:
        return ("This project is already locked." if locked
                else "This project is already unlocked.")
    if keys != {"lock"}:
        _guard(window)

    if "browser" in values:
        _set_browser(new_config, _resolve_browser(values["browser"]))
    if "profile" in values:
        token = _browser_token(new_config)
        profile = _resolve_profile(values["profile"], token)
        new_config[_profile_key(token)] = profile
    elif "browser" in values:
        _settle_profile(new_config, _browser_token(new_config))

    if "verbose_logging" in values:
        try:
            new_config["verbose_logging"] = variable_module.parse_value(
                "boolean", values["verbose_logging"])
        except variable_module.VariableError as exc:
            raise commands.CommandError(str(exc)) from exc
    if "default_selector" in values:
        selector = commands.canonical_selector(values["default_selector"])
        if selector is None:
            raise commands.CommandError(
                "\"" + str(values["default_selector"])
                + "\" is not a default selector. Use one of: "
                + ", ".join(commands.DEFAULT_SELECTORS) + ".")
        new_config["default_selector"] = selector

    if rename_to is not None:
        rename = getattr(window, "rename_current_project", None)
        if not callable(rename) or rename(rename_to) is False:
            raise commands.CommandError("The project could not be renamed.")

    lock_changed = False
    if requested_lock is not None:
        current_locked = _project_locked(window)
        if requested_lock != current_locked:
            window.project_locked = requested_lock
            lock_changed = True
        apply_lock = getattr(window, "apply_project_lock", None)
        if callable(apply_lock):
            apply_lock()

    config_keys = [key for key in values
                   if key not in ("project_name", "lock")]
    if config_keys:
        if not _save_project_settings(window, new_config):
            raise commands.CommandError(
                "The project settings could not be saved.")
    elif lock_changed:
        saver = getattr(window, "save_app_state", None)
        if callable(saver) and saver() is False:
            raise commands.CommandError(
                "The project lock could not be saved.")

    # A Project Settings control already has the live values on screen.  It
    # syncs itself after the command, so rebuilding the page here would throw
    # away the widget the user is still interacting with.
    if not (context or {}).get("from_settings_dialog"):
        _refresh_project_settings(window)
    changed_keys = [key for key in values
                    if key != "project_name"
                    and not (key == "lock" and not lock_changed)]
    changed = [commands.PROJECT_SETTING_LABELS[key] for key in changed_keys]
    if changed_keys == ["lock"]:
        return ("Project locked. Editing is disabled." if requested_lock
                else "Project unlocked. Editing is enabled.")
    if rename_to is not None and changed:
        return (f"Renamed the project to \"{rename_to}\" and changed "
                f"{', '.join(changed)}.")
    if rename_to is not None:
        return f'Renamed the project to "{rename_to}".'
    if changed:
        return f"Changed project settings: {', '.join(changed)}."
    return "Nothing changed."


# --------------------------------------------------------------------------- #
# The project edit commands
# --------------------------------------------------------------------------- #
def undo_edit(window, tail, context=None):
    """Undo the last action or variable change."""
    _no_arguments(tail, "edit\\undo")
    _guard(window)
    if not getattr(window, "undo_stack", None):
        raise commands.CommandError("There is nothing to undo.")
    if window.perform_undo(announce=False) is False:
        raise commands.CommandError("The last change could not be undone.")
    return "Undid the last change."


def redo_edit(window, tail, context=None):
    """Put back the last change that was undone."""
    _no_arguments(tail, "edit\\redo")
    _guard(window)
    if not getattr(window, "redo_stack", None):
        raise commands.CommandError("There is nothing to redo.")
    if window.perform_redo(announce=False) is False:
        raise commands.CommandError("The last change could not be redone.")
    return "Redid the last change."


def save_edit(window, tail, context=None):
    """Write the project to disk."""
    _no_arguments(tail, "edit\\save")
    if window.save_app_state() is False:
        raise commands.CommandError("The project could not be saved.")
    return "Project saved."


def copy_action_to_clipboard(window, tail, context=None):
    """Copy an action and its children to the action clipboard."""
    named, settings = _words(tail, 1)
    if not named:
        raise commands.CommandError("No action id was given.")
    if settings:
        raise commands.CommandError(
            f"\"{settings[0][0]}\" is not part of this command.")
    _path, action = commands.action_path(window.actions, named[0])
    window.clipboard_action = copy.deepcopy(action)
    name = str(action.get("name") or "the action")
    return f"Copied \"{name}\" to the clipboard."


def paste_action(window, tail, context=None):
    """Paste the copied action at the end, inside a block, or beside one."""
    named, settings = _arguments(tail)
    if named:
        raise commands.CommandError(
            f"\"{named[0]}\" is not a placement: write parent=, under= or "
            "above=.")

    values = dict(settings)
    target_list = (context or {}).get("target_list")
    expand = (context or {}).get("expand")
    holder = None

    if values:
        if set(values) not in ({"parent"}, {"under"}, {"above"}):
            raise commands.CommandError(
                "Paste with exactly one of parent=, under= or above=.")
        try:
            placement = commands.action_placement_target(
                window.actions, values)
        except commands.CommandError as exc:
            raise commands.CommandError(str(exc)) from exc
        if placement[0] == "parent":
            holder = placement[1]
            children = holder.get("children")
            if not isinstance(children, list):
                children = []
                holder["children"] = children
            destination = children
            position = len(children)
        else:
            _kind, destination, position = placement
    else:
        # A row's paste button names the list it belongs to.  With no such
        # context (Ctrl+V from the palette, for example) the top level is the
        # natural append target.
        if isinstance(target_list, list):
            destination = target_list
            holder = expand if isinstance(expand, dict) else None
        else:
            destination = window.actions
        position = len(destination)

    clipboard = getattr(window, "clipboard_action", None)
    if not isinstance(clipboard, dict):
        raise commands.CommandError("Copy an action first.")

    _guard(window)
    window.push_undo_state()
    pasted = copy.deepcopy(clipboard)
    strip_action_ids(pasted)
    destination.insert(position, pasted)
    if isinstance(holder, dict):
        holder["collapsed"] = False
    window.flash_action = pasted
    window.command_changed()
    name = str(pasted.get("name") or "the action")
    return f"Pasted \"{name}\" as {pasted.get('id', '')}."


# --------------------------------------------------------------------------- #
# The commands
# --------------------------------------------------------------------------- #
HANDLERS = {
    "actions/add": add_action,
    "actions/edit": edit_action,
    "actions/delete": delete_action,
    "actions/parent": parent_action,
    "actions/unparent": unparent_action,
    "actions/move_above": move_action_above,
    "actions/move_under": move_action_under,
    "actions/move_up": move_action_up,
    "actions/move_down": move_action_down,
    "variables/add": add_variable,
    "variables/edit": edit_variable,
    "variables/delete": delete_variable,
    "variables/parent": parent_variable,
    "variables/unparent": unparent_variable,
    "variables/move_above": move_variable_above,
    "variables/move_under": move_variable_under,
    "variables/move_up": move_variable_up,
    "variables/move_down": move_variable_down,
    "edit/undo": undo_edit,
    "edit/redo": redo_edit,
    "edit/save": save_edit,
    "edit/copy_to_clipboard": copy_action_to_clipboard,
    "edit/paste": paste_action,
    "settings/set": set_project_settings,
}
