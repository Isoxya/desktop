# -*- coding: utf-8 -*-
"""Turning some actions into a subflow of the project, and a call to it.

The chosen actions move into a new local subflow.  In their place goes a
``Call_Subflow`` and, after it, a ``Set Variable`` for each value the actions
produced, so every action after the call sees exactly what it saw before:

* What the actions read that was set before them is passed in.
* What they set that anything after them reads, or that existed before, comes
  back in the call's result and is copied into its variable again.

Nothing here knows about GTK.  It takes the same command target as
:mod:`webstudio.graph.edit` and records one undo step.
"""

import copy
import re

from webstudio.actions.registry import normalize_action
from webstudio.actions.tree import (
    iter_actions, strip_action_ids, walk_actions,
)
from webstudio.graph import ports as kinds
from webstudio.graph.edit import (
    GraphEditError, _find, _guard, _index_of, _role, unit_length,
)
from webstudio.graph.model import build_graph
from webstudio.graph.rewire import reference_text
from webstudio.project.local_subflows import (
    find_local, local_record, name_problem, clean_name,
)

_KIND_DEFAULTS = {
    kinds.DICT: dict, kinds.LIST: list, kinds.NUMBER: lambda: 0,
    kinds.BOOL: lambda: False,
}


class ExtractError(GraphEditError):
    """The actions cannot become a subflow; the message says why."""


class Extraction:
    """What an extraction would do, before anything is changed."""

    def __init__(self):
        self.name = ""
        self.inputs = []        # passed in: set before the actions
        self.outputs = []       # handed back, and copied into place again
        self.created = []       # outputs that did not exist before
        self.warnings = []


def _walk_order(actions):
    return [action for action, _parent, _depth in walk_actions(actions)]


def _selection(target, action_ids):
    """The list and the slice ``[start, end)`` the ids stand for."""
    if not action_ids:
        raise ExtractError("Choose the actions to move into a subflow.")
    holding = None
    indices = []
    for action_id in action_ids:
        path, action = _find(target, action_id)
        from webstudio.actions.tree import action_list
        items = action_list(target.actions, path)
        if holding is None:
            holding = items
        elif items is not holding:
            raise ExtractError(
                "The actions must all be in the same list, one after "
                "another.")
        indices.append(_index_of(items, action))
    start = min(indices)
    for index in indices:
        if _role(holding[index]) in ("else_if", "else", "catch", "finally"):
            raise ExtractError(
                "Choose the If or the Try as a whole, not just a part of it.")
    end = max(index + unit_length(holding, index) for index in indices)
    wanted = {i for index in indices
              for i in range(index, index + unit_length(holding, index))}
    if wanted != set(range(start, end)):
        raise ExtractError(
            "The actions must be next to each other in their list.")
    return holding, start, end


def ids_between(target, first, last=""):
    """The ids of the actions from ``first`` to ``last`` in their list.

    With no ``last`` it is just ``first``.  Both must be in the same list.
    """
    from webstudio.actions.tree import action_list

    path, start = _find(target, first)
    holding = action_list(target.actions, path)
    if not last:
        return [str(start.get("id"))]
    end_path, end = _find(target, last)
    if action_list(target.actions, end_path) is not holding:
        raise ExtractError(
            f"{first} and {last} are not in the same list of actions.")
    low, high = sorted((_index_of(holding, start), _index_of(holding, end)))
    return [str(action.get("id")) for action in holding[low:high + 1]]


def _check_flow(actions, in_loop=False):
    """Refuse what would change meaning once moved into a subflow."""
    for action in actions:
        name = action.get("name")
        role = _role(action)
        if name == "Return":
            raise ExtractError(
                "A Return would end the subflow instead of the workflow.")
        if name in ("Break", "Continue") and not in_loop:
            raise ExtractError(
                f"A {name} refers to a loop outside the chosen actions.")
        children = action.get("children")
        if isinstance(children, list):
            _check_flow(children, in_loop or role == "loop")


def _snake(name):
    text = re.sub(r"[^0-9a-zA-Z]+", "_", clean_name(name)).strip("_").lower()
    return text or "subflow"


def _default_for(root, project, graph):
    if root in project:
        value = copy.deepcopy(project[root])
        from webstudio.variables import FileValue
        return "" if isinstance(value, FileValue) else value
    for node in graph.nodes.values():
        for port in node.outputs:
            if port.root == root and port.kind in _KIND_DEFAULTS:
                return _KIND_DEFAULTS[port.kind]()
    return ""


def plan(target, action_ids, name, library_names=()):
    """Work out the extraction without changing anything.

    Returns ``(Extraction, pieces)`` where ``pieces`` holds what the change
    needs; raises :class:`ExtractError` when it cannot be done.
    """
    problem = name_problem(name)
    if problem:
        raise ExtractError(problem)
    name = clean_name(name)
    if find_local(target.local_subflows, name) is not None:
        raise ExtractError(f'This project already has a subflow "{name}".')
    if name.lower() in {str(item).lower() for item in library_names}:
        raise ExtractError(
            f'A library subflow is called "{name}"; a project subflow with '
            "the same name would hide it for every caller. Choose another "
            "name.")
    holding, start, end = _selection(target, action_ids)
    chosen = holding[start:end]
    _check_flow(chosen)

    project = dict(getattr(target, "variables", None) or {})
    graph = build_graph(target.actions, project)
    inside = {str(a.get("id")) for top in chosen for a in iter_actions([top])}

    incoming, outgoing = [], []
    for edge in graph.data_edges:
        if edge.dst in inside and edge.src not in inside:
            # A value that only arrives from a later trip around a loop may
            # not exist yet on the first call, so it is read, not passed.
            if edge.root not in incoming and not edge.carried:
                incoming.append(edge.root)
        if edge.src in inside and edge.dst not in inside \
                and edge.dst != "@variables":
            if edge.root not in outgoing:
                outgoing.append(edge.root)

    written = []
    for node_id in inside:
        node = graph.nodes.get(node_id)
        if node is not None:
            for port in node.outputs:
                if port.root not in written:
                    written.append(port.root)
    written.sort(key=lambda root: (
        incoming.index(root) if root in incoming else len(incoming), root))

    before = set(project)
    for action in _walk_order(target.actions):
        if str(action.get("id")) in inside:
            break
        node = graph.nodes.get(str(action.get("id")))
        if node is not None:
            before.update(port.root for port in node.outputs)

    result = Extraction()
    result.name = name
    for root in incoming + [r for r in written if r in before]:
        if root not in result.inputs:
            result.inputs.append(root)
    for root in outgoing + [r for r in written if r in before]:
        if root not in result.outputs:
            result.outputs.append(root)
    result.created = [r for r in result.outputs if r not in before]
    if any(a.get("name") == "Run_Python_Code" for top in chosen
           for a in iter_actions([top])):
        result.warnings.append(
            "Python code in the chosen actions may use variables that "
            "cannot be seen from here. Check what the subflow is given.")
    return result, {
        "holding": holding, "start": start, "end": end, "chosen": chosen,
        "graph": graph, "project": project, "before": before,
    }


def _result_variable(name, graph, project):
    taken = set(project)
    for node in graph.nodes.values():
        for port in node.inputs + node.outputs:
            taken.add(port.root)
    base = _snake(name) + "_result"
    candidate, counter = base, 2
    while candidate in taken:
        candidate = f"{base}_{counter}"
        counter += 1
    return candidate


def extract_to_local(target, action_ids, name, library_names=()):
    """Move the actions into a new local subflow and call it.

    Returns the :class:`Extraction` and the ``Call_Subflow`` action that now
    stands where they were.
    """
    _guard(target)
    result, pieces = plan(target, action_ids, name, library_names)
    holding, start, end = pieces["holding"], pieces["start"], pieces["end"]
    graph, project = pieces["graph"], pieces["project"]

    body = copy.deepcopy(pieces["chosen"])
    for action in body:
        strip_action_ids(action)
        for inner, _parent, _depth in walk_actions([action]):
            inner.pop("graph_pos", None)
    if result.outputs:
        body.append(normalize_action({
            "name": "Return", "variables": "\n".join(result.outputs)}))

    defaults = {}
    for root in result.inputs + result.outputs:
        if root not in defaults:
            defaults[root] = _default_for(root, project, graph)
    record = local_record(
        result.name, body, defaults, list(result.inputs))

    passed = list(result.inputs)
    result_name = (_result_variable(result.name, graph, project)
                   if result.outputs else "")
    call = normalize_action({
        "name": "Call_Subflow", "subflow": result.name,
        "arguments": "\n".join(f"{root}=@{root}" for root in passed),
        "save_to": result_name})
    after = [normalize_action({
        "name": "Set_Variable",
        "assignment": f"{root} = {reference_text(result_name, (root,))}"})
        for root in result.outputs]

    target.push_undo_state()
    holding[start:end] = [call] + after
    target.local_subflows.append(record)
    target.command_changed()
    return result, call
