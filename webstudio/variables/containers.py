# -*- coding: utf-8 -*-
"""Variable containers: lists that remember the names of their items."""

from webstudio.variables.references import format_path

class VariableList(list):
    """A list that remembers the original names of items moved into it.

    A list item is addressed by its position, so its name would otherwise be
    lost when a variable is moved in or out.  ``item_names`` runs parallel to
    the items, with ``None`` for items that never had a name.
    """

    def __init__(self, iterable=(), item_names=None):
        super().__init__(iterable)
        self.item_names = _clean_names(item_names, len(self))

    def append(self, value, name=None):
        super().append(value)
        self.item_names.append(name)

    def insert(self, index, value, name=None):
        position = index
        if position < 0:
            position = max(0, len(self) + position)
        else:
            position = min(position, len(self))
        super().insert(index, value)
        self.item_names.insert(position, name)

    def extend(self, values, names=None):
        values = list(values)
        super().extend(values)
        if names is None:
            self.item_names.extend([None] * len(values))
        else:
            self.item_names.extend(_clean_names(names, len(values)))

    def pop(self, index=-1):
        value = super().pop(index)
        self.item_names.pop(index)
        return value

    def remove(self, value):
        self.pop(self.index(value))

    def clear(self):
        super().clear()
        self.item_names.clear()

    def __delitem__(self, key):
        super().__delitem__(key)
        del self.item_names[key]

    def __setitem__(self, key, value):
        if not isinstance(key, slice):
            super().__setitem__(key, value)
            return

        replaced = list(range(*key.indices(len(self))))
        super().__setitem__(key, value)
        if key.step in (None, 1):
            # A normal slice changes the number of items; the new ones have
            # no remembered name.
            self.item_names[key] = [None] * len(value)
        else:
            for index in replaced:
                self.item_names[index] = None

    def __iadd__(self, values):
        self.extend(values)
        return self

    def __imul__(self, count):
        super().__imul__(count)
        self.item_names *= count
        return self

    def copy(self):
        return VariableList(self, list(self.item_names))

    def __deepcopy__(self, memo):
        import copy as _copy
        clone = VariableList()
        memo[id(self)] = clone
        clone.extend(_copy.deepcopy(list(self), memo))
        clone.item_names = _copy.deepcopy(list(self.item_names), memo)
        return clone


def _clean_names(names, length):
    """A name for every item, with ``None`` where nothing is remembered."""
    if not isinstance(names, (list, tuple)):
        names = []
    result = []
    for name in list(names)[:length]:
        result.append(str(name) if isinstance(name, str) and name else None)
    result.extend([None] * (length - len(result)))
    return result


def as_variable_lists(value, item_names=None):
    """Make every list in a value a :class:`VariableList`.

    Project files store lists as plain JSON arrays, so their remembered
    names live in a side map keyed by path.  A list already in memory keeps
    the names it carries.
    """
    names_by_path = item_names if isinstance(item_names, dict) else {}

    def convert(node, parts):
        if isinstance(node, dict):
            return {key: convert(child, parts + [key])
                    for key, child in node.items()}
        if isinstance(node, list):
            children = [convert(child, parts + [index])
                        for index, child in enumerate(node)]
            remembered = names_by_path.get(format_path(parts))
            if remembered is None:
                remembered = getattr(node, "item_names", None)
            return VariableList(children, remembered)
        return node

    return convert(value, [])


def list_names(value):
    """The remembered list-item names, keyed by list path.

    Only lists with at least one remembered name are included, so ordinary
    lists do not add noise to a project file.
    """
    found = {}

    def visit(node, parts):
        if isinstance(node, dict):
            for key, child in node.items():
                visit(child, parts + [key])
        elif isinstance(node, list):
            names = _clean_names(getattr(node, "item_names", None), len(node))
            if any(name is not None for name in names):
                found[format_path(parts)] = names
            for index, child in enumerate(node):
                visit(child, parts + [index])

    visit(value, [])
    return found


def list_item_name(container, index):
    """The name remembered for one list item, or ``None``."""
    names = getattr(container, "item_names", None)
    if not isinstance(names, list):
        return None
    if index < 0:
        index += len(container)
    if 0 <= index < len(names):
        return names[index]
    return None


def insert_list_item(container, index, value, name=None):
    """Insert into a list, keeping the remembered names aligned."""
    if isinstance(container, VariableList):
        container.insert(index, value, name)
    else:
        container.insert(index, value)


def append_list_item(container, value, name=None):
    """Append to a list, keeping the remembered names aligned."""
    if isinstance(container, VariableList):
        container.append(value, name)
    else:
        container.append(value)


def pop_list_item(container, index=-1):
    """Remove a list item and return ``(value, remembered name)``."""
    name = list_item_name(container, index)
    return container.pop(index), name
