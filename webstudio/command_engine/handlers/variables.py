# -*- coding: utf-8 -*-
"""What the variable commands do to the project."""

from webstudio import variables as variable_module
from webstudio.command_engine.handlers.common import (
    arguments, guard, settings_only, words_only,
)
from webstudio.command_engine.language import SEPARATOR, CommandError
from webstudio.variables import registry as variable_registry
from webstudio.variables.tree import find_variable, variable_add_target


def _project_copy(target, value):
    """File values are already project-owned lazy handles."""
    return value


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


def add_variable_value(target, name, type_name, value, parent_ref=None):
    """Add an already-built value, used by pickers and file drops."""
    name = variable_module.normalize_name(name)
    type_name = variable_module.base_type(type_name)
    if type_name not in variable_module.BY_NAME:
        raise CommandError(f"\"{type_name}\" is not a kind of variable.")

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
                raise CommandError(f"\"{parent_ref}\" already holds \"{name}\".")
        elif isinstance(found, list):
            container = found
            key = None
        else:
            raise CommandError(f"\"{parent_ref}\" cannot hold other variables.")
    else:
        problem = variable_module.name_problem(name)
        if problem:
            raise CommandError(problem)
        if name in container:
            raise CommandError(f"There is already a variable called \"{name}\".")

    guard(target)
    target.push_undo_state()
    if isinstance(container, list):
        variable_module.append_list_item(container, value)
    else:
        container[key] = value
    target.command_changed(variables=True)
    if key is None:
        return f"Added an item under \"{parent_ref}\"."
    if parent_ref:
        return f"Added \"{key}\" under \"{parent_ref}\"."
    return f"Added the variable \"{key}\"."


def replace_variable_value(target, reference, value, rename=None):
    """Replace a value built outside the command language, such as a file."""
    parent, key, _old_value = find_variable(target.variables, reference)
    new_key = key
    if rename is not None:
        wanted = variable_module.normalize_name(rename)
        if wanted and wanted != key:
            if not isinstance(parent, dict):
                raise CommandError(
                    "A list item is addressed by its position, so it "
                    "cannot be renamed.")
            problem = variable_module.name_problem(wanted)
            if problem:
                raise CommandError(problem)
            if wanted in parent:
                raise CommandError(
                    f"There is already a variable called \"{wanted}\".")
            new_key = wanted
    guard(target)
    target.push_undo_state()
    if new_key != key:
        items = list(parent.items())
        parent.clear()
        for existing_key, existing_value in items:
            if existing_key == key:
                parent[new_key] = value
            else:
                parent[existing_key] = existing_value
    else:
        parent[key] = value
    target.command_changed(variables=True)
    if new_key != key:
        return f'Changed "{reference}" and renamed it to "{new_key}".'
    return f'Changed the variable "{reference}".'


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
    if parent is target.variables and isinstance(key, str):
        # The variables dictionary is the source of truth for project data.
        # Drop the registry entry with the value; otherwise reconciliation
        # treats the old entry as declared and the variable list keeps a stale
        # card for a variable that no longer exists.  A remaining reference
        # is restored as a transient by the command-changed reconciliation.
        registry = getattr(target, "variable_meta", None)
        if registry is not None:
            entry = variable_registry.find(registry, key)
            if entry is not None:
                registry.remove(entry)
    target.command_changed(variables=True)
    return f"Deleted the variable \"{named[0]}\"."


def promote_variable(target, tail, context=None):
    """Turn a transient value into a normal variable, optionally renaming it."""
    named, settings = words_only(tail, 1)
    if not named:
        raise CommandError("No transient value was named.")
    values = dict(settings)
    unknown = [key for key in values if key != "rename"]
    if unknown:
        raise CommandError(f"\"{unknown[0]}\" is not part of this command.")
    from webstudio.graph import view_state as view_state_module
    from webstudio.graph import wiring
    from webstudio.variables import library as variable_library
    from webstudio.variables.types import BY_NAME

    name = str(named[0]).strip().lstrip("@")
    registry = getattr(target, "variable_meta", None) or []
    entry = variable_registry.find(registry, name)
    if entry is None or entry.kind != variable_registry.TRANSIENT:
        raise CommandError(f"\"{name}\" is not a transient value.")

    new_name = variable_module.normalize_name(values.get("rename") or name)
    problem = variable_module.name_problem(new_name)
    if problem:
        raise CommandError(problem)
    if new_name != name and variable_registry.find(registry, new_name):
        raise CommandError(f"There is already a variable called \"{new_name}\".")
    if new_name in target.variables:
        raise CommandError(f"There is already a variable called \"{new_name}\".")
    if new_name != name:
        problem = wiring.reference_rewrite_problem(target.actions, name)
        if problem:
            raise CommandError(problem)

    guard(target)
    target.push_undo_state()
    if new_name != name:
        wiring.rewrite_references(target.actions, name, new_name)
        view_state_module.rename_variable(
            getattr(target, "view_state", None), name, new_name)
    variable_library.promote(registry, name, new_name)
    kind = BY_NAME.get(entry.type)
    target.variables[new_name] = kind.empty if kind is not None else ""
    entry.has_initial = True
    target.command_changed(variables=True)
    if new_name != name:
        return f'Promoted "{name}" as "{new_name}".'
    return f'Promoted "{name}" to a normal variable.'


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


def _move_registry_beside(target, source, neighbour, place):
    """Keep the registry's declared order in step with project order."""
    registry = getattr(target, "variable_meta", None)
    if not isinstance(registry, list):
        return
    entry = variable_registry.find(registry, source)
    at = variable_registry.find(registry, neighbour)
    if entry is None or at is None or entry is at:
        return
    registry.remove(entry)
    position = registry.index(at)
    if place == "under":
        position += 1
    registry.insert(position, entry)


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
    if parent is target.variables and target_parent is target.variables:
        _move_registry_beside(
            target, new_key or key, target_key, place)
    target.command_changed(variables=True)
    label = f' as "{new_key}"' if new_key else ""
    return (f"Moved \"{named[0]}\"{label} {place} \"{named[1]}\".")


def move_variable_above(target, tail, context=None):
    """Move a variable just above another one."""
    return move_variable_beside(target, tail, "above", context=context)


def move_variable_under(target, tail, context=None):
    """Move a variable just under another one."""
    return move_variable_beside(target, tail, "under", context=context)


HANDLERS = {
    "variables/add": add_variable,
    "variables/edit": edit_variable,
    "variables/delete": delete_variable,
    "variables/promote": promote_variable,
    "variables/parent": parent_variable,
    "variables/unparent": unparent_variable,
    "variables/move_above": move_variable_above,
    "variables/move_under": move_variable_under,
}
