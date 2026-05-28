# -*- coding: utf-8 -*-
"""What the variable commands do to the project."""

from webstudio import variables as variable_module
from webstudio.command_engine.handlers.common import (
    arguments, guard, settings_only, words_only,
)
from webstudio.command_engine.language import SEPARATOR, CommandError
from webstudio.project.asset_copy import internalize_assets
from webstudio.variables.tree import find_variable, variable_add_target


def _project_copy(target, value):
    """Copy any file/folder value into the project as soon as it is chosen."""
    try:
        return internalize_assets(
            value, getattr(target, "state_file_path", None))
    except OSError as exc:
        raise CommandError(
            f"The file or folder could not be copied into the project: {exc}"
        ) from exc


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


def add_variable(target, tail, context=None):
    """Add a variable, or a new item to a container."""
    settings = dict(settings_only(tail))
    path_ref = str(settings.get("path") or "").strip()
    name = variable_module.normalize_name(settings.get("name"))
    type_name = variable_module.base_type(settings.get("type"))
    value = settings.get("value", "")
    parent_ref = str(settings.get("parent") or "").strip()

    if type_name not in variable_module.BY_NAME:
        raise CommandError(
            f"\"{settings.get('type')}\" is not a kind of variable.")

    if path_ref:
        if "name" in settings or parent_ref:
            raise CommandError(
                "Write either path= or name=/parent=, not both.")

        if (variable_module.needs_value(type_name)
                and "value" not in settings):
            raise CommandError("Give the new item a value.")

        try:
            new_value = variable_module.parse_value(type_name, value)
        except variable_module.VariableError as exc:
            raise CommandError(str(exc)) from exc

        container, key, is_list, parts = variable_add_target(
            target.variables, path_ref)
        where = variable_module.format_path(parts)

        guard(target)
        new_value = _project_copy(target, new_value)
        target.push_undo_state()
        if is_list:
            variable_module.insert_list_item(container, key, new_value)
        else:
            container[key] = new_value
        target.command_changed(variables=True)

        if not parts:
            return f"Added the variable \"{key}\"."
        if is_list:
            return f"Added an item under \"{where}\"."
        return f"Added \"{key}\" under \"{where}\"."

    container = target.variables
    key = name
    if parent_ref:
        _parent, _parent_key, found = find_variable(
            target.variables, parent_ref)
        if isinstance(found, dict):
            container = found
            problem = variable_module.name_problem(name)
            if problem:
                raise CommandError(problem)
            if name in container:
                raise CommandError(
                    f"\"{parent_ref}\" already holds \"{name}\".")
        elif isinstance(found, list):
            container = found
            key = None
        else:
            raise CommandError(
                f"\"{parent_ref}\" cannot hold other variables.")
    else:
        problem = variable_module.name_problem(name)
        if problem:
            raise CommandError(problem)
        if name in container:
            raise CommandError(
                f"There is already a variable called \"{name}\".")

    if variable_module.needs_value(type_name) and "value" not in settings:
        raise CommandError(f"Give \"{name}\" a value.")

    try:
        new_value = variable_module.parse_value(type_name, value)
    except variable_module.VariableError as exc:
        raise CommandError(str(exc)) from exc

    guard(target)
    new_value = _project_copy(target, new_value)
    target.push_undo_state()
    if isinstance(container, list):
        variable_module.append_list_item(container, new_value)
    else:
        container[key] = new_value
    target.command_changed(variables=True)
    if key is None:
        return f"Added an item under \"{parent_ref}\"."
    if parent_ref:
        return f"Added \"{key}\" under \"{parent_ref}\"."
    return f"Added the variable \"{key}\"."


def edit_variable(target, tail, context=None):
    """Give a variable another value or name."""
    named, settings = arguments(tail)
    if not named:
        raise CommandError("No variable was named.")
    name = named[0]
    values = dict(settings)

    value = values.get("value")
    if value is None:
        # "variables\edit\<name>\<value>" is also understood; the value is
        # the rest of the line, separately written.
        _head, _, rest = str(tail or "").strip().partition(SEPARATOR)
        if not rest.strip():
            raise CommandError(f"Give \"{name}\" a new value.")
        value = rest
    value = str(value or "")

    parent, key, old_value = find_variable(target.variables, name)
    try:
        new_value = variable_module.parse_like(value, old_value)
    except variable_module.VariableError as exc:
        raise CommandError(str(exc)) from exc

    new_key = key
    rename = values.get("rename")
    if rename is not None:
        wanted = variable_module.normalize_name(rename)
        if wanted:
            if isinstance(parent, list):
                if str(wanted) != str(key):
                    raise CommandError(
                        "A list item is addressed by its position, so it "
                        "cannot be renamed.")
            elif wanted != key:
                problem = variable_module.name_problem(wanted)
                if problem:
                    raise CommandError(problem)
                if wanted in parent:
                    raise CommandError(
                        f"There is already a variable called \"{wanted}\".")
                new_key = wanted

    guard(target)
    new_value = _project_copy(target, new_value)
    target.push_undo_state()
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
    target.command_changed(variables=True)
    if new_key != key:
        return f"Changed \"{name}\" and renamed it to \"{new_key}\"."
    return f"Changed the variable \"{name}\"."


def delete_variable(target, tail, context=None):
    """Take a variable or container item out of the project."""
    named, _settings = words_only(tail, 1)
    if not named:
        raise CommandError("No variable was named.")

    parent, key, _value = find_variable(target.variables, named[0])
    guard(target)
    target.push_undo_state()
    del parent[key]
    target.command_changed(variables=True)
    return f"Deleted the variable \"{named[0]}\"."


def parent_variable(target, tail, context=None):
    """Put a variable inside a dictionary or list variable."""
    named, _settings = words_only(tail, 2)
    if len(named) < 2:
        raise CommandError(
            "Both a variable and the one to hold it were named.")

    parent, key, value = find_variable(target.variables, named[0])
    holder, _holder_key, holder_value = find_variable(
        target.variables, named[1])
    if not isinstance(holder_value, (dict, list)):
        raise CommandError(
            f"\"{named[1]}\" is not a dictionary or list, so it cannot hold "
            "other variables.")
    if variable_module.holds_value(value, holder_value):
        raise CommandError("A variable cannot be put inside itself.")

    if isinstance(holder_value, list):
        name = _source_name(parent, key)
        guard(target)
        target.push_undo_state()
        del parent[key]
        variable_module.append_list_item(holder_value, value, name)
        target.command_changed(variables=True)
        return f"Put \"{named[0]}\" at the end of \"{named[1]}\"."

    new_key = _dict_key_for(parent, key)
    if holder_value is not parent and new_key in holder_value:
        if isinstance(key, str):
            raise CommandError(
                f"\"{named[1]}\" already holds a variable called \"{new_key}\".")
        new_key = _available_key(holder_value, new_key)

    guard(target)
    target.push_undo_state()
    del parent[key]
    holder_value[new_key] = value
    target.command_changed(variables=True)
    return f"Put \"{named[0]}\" inside \"{named[1]}\"."


def unparent_variable(target, tail, context=None):
    """Take a variable out of the one that holds it."""
    named, _settings = words_only(tail, 1)
    if not named:
        raise CommandError("No variable was named.")

    parent, key, value = find_variable(target.variables, named[0])
    if parent is target.variables:
        raise CommandError(
            "That variable is not inside another one.")
    if isinstance(key, str):
        # A top level variable of that name would be hidden, so refuse rather
        # than write over it.
        if key in target.variables:
            raise CommandError(
                f"There is already a variable called \"{key}\" at the top level.")
        new_key = key
    else:
        remembered = _source_name(parent, key)
        candidate = variable_module.normalize_name(remembered)
        if candidate and not variable_module.name_problem(candidate):
            # A variable that came from a list keeps the name it went in
            # with; only a genuine collision adds a suffix.
            new_key = _available_key(target.variables, candidate)
        else:
            new_key = _unique_key(target.variables, "moved_item")

    guard(target)
    target.push_undo_state()
    del parent[key]
    target.variables[new_key] = value
    target.command_changed(variables=True)
    return f"Took \"{named[0]}\" out as \"{new_key}\"."


def move_variable(target, tail, step, word, context=None):
    """Move a variable a number of places up or down among its brothers."""
    named, settings = arguments(tail)
    if not named:
        raise CommandError("No variable was named.")
    count = _move_count(named, settings)

    parent, key, _value = find_variable(target.variables, named[0])
    guard(target)

    keys = (list(parent.keys()) if isinstance(parent, dict)
            else list(range(len(parent))))
    index = keys.index(key)
    destination = index + step * count
    if destination < 0 or destination >= len(keys):
        distance = "one place" if count == 1 else f"{count} places"
        raise CommandError(
            f"That variable cannot move {distance} {word}.")

    target.push_undo_state()
    if isinstance(parent, dict):
        keys.insert(destination, keys.pop(index))
        # A dictionary keeps the order it is given, so it is built again.
        rebuilt = {name: parent[name] for name in keys}
        parent.clear()
        parent.update(rebuilt)
    else:
        item, name = variable_module.pop_list_item(parent, index)
        variable_module.insert_list_item(parent, destination, item, name)
    target.command_changed(variables=True)
    distance = "one place" if count == 1 else f"{count} places"
    return f"Moved \"{key}\" {distance} {word}."


def move_variable_beside(target, tail, place, context=None):
    """Move a variable just above or under another one.

    The target says which container the variable belongs to: moving it into
    a list or dictionary takes it out of whatever held it before.
    """
    named, settings = words_only(tail, 2)
    if settings:
        raise CommandError(
            f"\"{settings[0][0]}\" is not part of this command.")
    if len(named) < 2:
        raise CommandError(
            "Give the variable and the one to move it beside.")

    parent, key, value = find_variable(target.variables, named[0])
    target_parent, target_key, target_value = find_variable(
        target.variables, named[1])
    if parent is target_parent and key == target_key:
        raise CommandError("A variable cannot be moved beside itself.")
    if (isinstance(value, (dict, list))
            and variable_module.holds_value(value, target_value)):
        raise CommandError(
            "A variable cannot be moved inside itself.")

    guard(target)
    target.push_undo_state()
    source_name = _source_name(parent, key)
    new_key = None
    if isinstance(target_parent, dict):
        new_key = _dict_key_for(parent, key)
        if target_parent is target.variables:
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
    target.command_changed(variables=True)
    label = f' as "{new_key}"' if new_key else ""
    return (f"Moved \"{named[0]}\"{label} {place} \"{named[1]}\".")


def _move_count(named, settings):
    """How many places a variable move asks for, one by default."""
    values = dict(settings)
    extra = [key for key, _value in settings if key != "count"]
    if extra:
        raise CommandError(
            f"\"{extra[0]}\" is not part of this command.")
    if len(named) > 2:
        raise CommandError(
            f"\"{named[2]}\" is not part of this command.")
    if len(named) > 1 and "count" in values:
        raise CommandError(
            "Give the count once, either as a word or as count=.")
    raw = values.get("count", named[1] if len(named) > 1 else "1")
    try:
        count = int(str(raw).strip())
    except (TypeError, ValueError):
        raise CommandError(
            f"\"{raw}\" is not a whole number of places.")
    if count < 1:
        raise CommandError("The count must be at least 1.")
    return count


def move_variable_above(target, tail, context=None):
    """Move a variable just above another one."""
    return move_variable_beside(target, tail, "above", context=context)


def move_variable_under(target, tail, context=None):
    """Move a variable just under another one."""
    return move_variable_beside(target, tail, "under", context=context)


def move_variable_up(target, tail, context=None):
    """Move a variable one place up."""
    return move_variable(target, tail, -1, "up", context=context)


def move_variable_down(target, tail, context=None):
    """Move a variable one place down."""
    return move_variable(target, tail, 1, "down", context=context)


HANDLERS = {
    "variables/add": add_variable,
    "variables/edit": edit_variable,
    "variables/delete": delete_variable,
    "variables/parent": parent_variable,
    "variables/unparent": unparent_variable,
    "variables/move_above": move_variable_above,
    "variables/move_under": move_variable_under,
    "variables/move_up": move_variable_up,
    "variables/move_down": move_variable_down,
}
