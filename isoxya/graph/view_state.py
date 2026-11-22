# -*- coding: utf-8 -*-
"""Validation and collection of the graph's view state.

View state is cosmetic.  Bad entries are dropped with one warning each and
never make a project unopenable.  Transient ``graph_pos`` and ``collapsed``
keys on actions are collected here and removed from the semantic action tree.
"""

import copy
import logging

from isoxya.graph.geometry import finite_number, finite_point, finite_scale

LOG = logging.getLogger(__name__)

MAX_CARDS_PER_LEVEL = 500
MAX_BINDINGS_PER_LEVEL = 2000
MAX_VIEWPORTS = 200


def empty_document():
    """A fresh view state for one document."""
    return {
        "actions": {"positions": {}, "collapsed": []},
        "graph": {"variable_cards": {}, "port_bindings": {},
                  "hidden_cards": {}, "viewports": {}, "expanded": {}},
    }


def _clean_id(value):
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _clean_level(value):
    """A level id; the main level is the empty string."""
    if isinstance(value, str):
        return value.strip()
    if value is None:
        return ""
    return None


def _clean_name(value):
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _clean_paths(value):
    if not isinstance(value, (list, tuple)):
        return []
    return [item for item in value if isinstance(item, str) and item]


def clean_card(raw, variables=None, warn=None):
    """Normalize one variable card, or return ``None`` when unusable."""
    if not isinstance(raw, dict):
        return None
    card_id = _clean_id(raw.get("id"))
    name = _clean_name(raw.get("variable"))
    point = finite_point(raw.get("position", (raw.get("x"), raw.get("y"))))
    if card_id is None or name is None or point is None:
        if warn is not None:
            warn("dropped an invalid variable card")
        return None
    if variables is not None and name not in variables:
        if warn is not None:
            warn(f"dropped a card for unknown variable '{name}'")
        return None
    return {
        "id": card_id,
        "variable": name,
        "x": point[0],
        "y": point[1],
        "expanded_paths": _clean_paths(raw.get("expanded_paths", ())),
    }


def _clean_card_map(raw, variables, warn):
    if not isinstance(raw, dict):
        return {}
    cleaned = {}
    seen = set()
    for level_id, cards in raw.items():
        level = _clean_level(level_id)
        if level is None or not isinstance(cards, (list, tuple)):
            continue
        kept = []
        for item in cards[:MAX_CARDS_PER_LEVEL]:
            card = clean_card(item, variables, warn)
            if card is None or card["id"] in seen:
                if card is not None and warn is not None:
                    warn("dropped a duplicate variable card id")
                continue
            seen.add(card["id"])
            kept.append(card)
        if kept:
            cleaned[level] = kept
    return cleaned


def _clean_hidden_cards(raw, warn):
    """Primary cards the view has removed, keyed by level id."""
    if not isinstance(raw, dict):
        return {}
    cleaned = {}
    seen = set()
    for level_id, values in raw.items():
        level = _clean_level(level_id)
        if level is None or not isinstance(values, (list, tuple)):
            continue
        kept = []
        for item in values[:MAX_CARDS_PER_LEVEL]:
            card_id = _clean_id(item)
            if card_id is None or card_id in seen:
                if card_id is not None and warn is not None:
                    warn("dropped a duplicate hidden card id")
                continue
            seen.add(card_id)
            kept.append(card_id)
        if kept:
            cleaned[level] = kept
    return cleaned


def _clean_bindings(raw, cards_by_level, variables, warn):
    if not isinstance(raw, dict):
        return {}
    cleaned = {}
    for level_id, entries in raw.items():
        level = _clean_level(level_id)
        if level is None or not isinstance(entries, dict):
            continue
        known = {card["id"]: card["variable"]
                 for card in cards_by_level.get(level, ())}
        kept = {}
        for key, card_id in list(entries.items())[:MAX_BINDINGS_PER_LEVEL]:
            port_key = _clean_id(key)
            target = _clean_id(card_id)
            variable = known.get(target) if target is not None else None
            if variable is None and target is not None \
                    and target.startswith("v:") and len(target) > 2:
                # A wire can also be bound to the primary card, which is built
                # from the registry rather than saved in ``variable_cards``.
                variable = target[2:]
            if (port_key is None or target is None or variable is None
                    or (variables is not None and variable not in variables)):
                if warn is not None:
                    warn("dropped a port binding with no card or variable")
                continue
            kept[port_key] = target
        if kept:
            cleaned[level] = kept
    return cleaned


def _clean_viewports(raw, warn):
    if not isinstance(raw, dict):
        return {}
    cleaned = {}
    for level_id, entry in list(raw.items())[:MAX_VIEWPORTS]:
        level = _clean_level(level_id)
        if level is None or not isinstance(entry, (list, tuple)) \
                or len(entry) != 3:
            continue
        scale = finite_scale(entry[0])
        tx = finite_number(entry[1])
        ty = finite_number(entry[2])
        if scale is None or tx is None or ty is None:
            if warn is not None:
                warn("dropped a non-finite graph viewport")
            continue
        cleaned[level] = [scale, tx, ty]
    return cleaned


def _clean_expanded(raw, warn):
    if not isinstance(raw, dict):
        return {}
    cleaned = {}
    for level_id, paths in raw.items():
        level = _clean_level(level_id)
        if level is None:
            continue
        values = _clean_paths(paths)
        if values:
            cleaned[level] = values
    return cleaned


def clean_document(raw, variables=None, warn=None):
    """Return a normalized ``view_state`` document.

    ``variables`` is an optional iterable of known variable names.  It is
    passed by the registry after variable metadata has been normalized.
    """
    document = empty_document()
    if not isinstance(raw, dict):
        return document

    def note(message):
        LOG.debug("view_state: %s", message)
        if warn is not None:
            warn(message)

    actions = raw.get("actions")
    if isinstance(actions, dict):
        positions = actions.get("positions")
        if isinstance(positions, dict):
            for action_id, point in positions.items():
                key = _clean_id(action_id)
                value = finite_point(point)
                if key is None or value is None:
                    note("dropped an invalid action position")
                    continue
                document["actions"]["positions"][key] = [value[0], value[1]]
        collapsed = actions.get("collapsed")
        if isinstance(collapsed, (list, tuple, set)):
            document["actions"]["collapsed"] = [
                key for key in (_clean_id(item) for item in collapsed)
                if key is not None]

    graph = raw.get("graph")
    if isinstance(graph, dict):
        cards = _clean_card_map(
            graph.get("variable_cards"), variables, note)
        document["graph"]["variable_cards"] = cards
        document["graph"]["hidden_cards"] = _clean_hidden_cards(
            graph.get("hidden_cards"), note)
        document["graph"]["port_bindings"] = _clean_bindings(
            graph.get("port_bindings"), cards, variables, note)
        document["graph"]["viewports"] = _clean_viewports(
            graph.get("viewports"), note)
        document["graph"]["expanded"] = _clean_expanded(
            graph.get("expanded"), note)
    return document


def collect_action_view_state(actions, view_state=None, warn=None):
    """Move ``graph_pos`` and ``collapsed`` out of ``actions``.

    The action dictionaries are changed in place.  Invalid positions are
    removed; valid ones land in ``view_state['actions']['positions']``.
    """
    state = view_state if isinstance(view_state, dict) else empty_document()
    actions_section = state.setdefault("actions", {})
    positions = actions_section.setdefault("positions", {})
    collapsed = actions_section.setdefault("collapsed", [])
    if not isinstance(positions, dict):
        positions = actions_section["positions"] = {}
    if not isinstance(collapsed, list):
        collapsed = actions_section["collapsed"] = []

    def note(message):
        LOG.debug("view_state: %s", message)
        if warn is not None:
            warn(message)

    stack = list(actions or [])
    while stack:
        action = stack.pop()
        if not isinstance(action, dict):
            continue
        action_id = _clean_id(action.get("id"))
        if "graph_pos" in action:
            value = finite_point(action.pop("graph_pos"))
            if action_id is not None and value is not None:
                positions[action_id] = [value[0], value[1]]
            else:
                note("dropped an invalid graph_pos")
        if action.pop("collapsed", False):
            if action_id is not None and action_id not in collapsed:
                collapsed.append(action_id)
        children = action.get("children")
        if isinstance(children, list):
            stack.extend(children)
    return state


def positions_for(document):
    """The action positions of the main document."""
    if not isinstance(document, dict):
        return {}
    actions = document.get("actions")
    return dict(actions.get("positions", {})) if isinstance(actions, dict) else {}


def collapsed_for(document):
    """The collapsed action ids of the main document."""
    if not isinstance(document, dict):
        return []
    actions = document.get("actions")
    values = actions.get("collapsed", []) if isinstance(actions, dict) else []
    return list(values) if isinstance(values, list) else []


def graph_section(document):
    if not isinstance(document, dict):
        return empty_document()["graph"]
    graph = document.get("graph")
    return graph if isinstance(graph, dict) else empty_document()["graph"]


def cards_for(document, level=""):
    cards = graph_section(document).get("variable_cards", {})
    values = cards.get(str(level), []) if isinstance(cards, dict) else []
    return list(values) if isinstance(values, list) else []


def hidden_cards_for(document, level=""):
    hidden = graph_section(document).get("hidden_cards", {})
    values = hidden.get(str(level), []) if isinstance(hidden, dict) else []
    return list(values) if isinstance(values, list) else []


def bindings_for(document, level=""):
    bindings = graph_section(document).get("port_bindings", {})
    values = bindings.get(str(level), {}) if isinstance(bindings, dict) else {}
    return dict(values) if isinstance(values, dict) else {}


def viewport_for(document, level=""):
    viewports = graph_section(document).get("viewports", {})
    values = viewports.get(str(level)) if isinstance(viewports, dict) else None
    return list(values) if isinstance(values, (list, tuple)) and len(values) == 3 else None


def expanded_for(document, level=""):
    expanded = graph_section(document).get("expanded", {})
    values = expanded.get(str(level), []) if isinstance(expanded, dict) else []
    return list(values) if isinstance(values, list) else []


def copy_state(document):
    """A deep copy suitable for undo snapshots."""
    return copy.deepcopy(document) if isinstance(document, dict) else empty_document()


def rename_variable(document, old, new):
    """Rename cosmetic references after a variable command renames it."""
    if not isinstance(document, dict) or not old or not new or old == new:
        return
    graph = document.get("graph")
    if not isinstance(graph, dict):
        return
    import json
    positions = document.get("actions", {}).get("positions")
    if isinstance(positions, dict):
        prefix = f"token:{old}:"
        for key in list(positions):
            if isinstance(key, str) and key.startswith(prefix):
                positions[f"token:{new}:" + key[len(prefix):]] = \
                    positions.pop(key)
    cards = graph.get("variable_cards")
    if isinstance(cards, dict):
        for entries in cards.values():
            if not isinstance(entries, list):
                continue
            for card in entries:
                if isinstance(card, dict) and card.get("variable") == old:
                    card["variable"] = new
    bindings = graph.get("port_bindings")
    if not isinstance(bindings, dict):
        return
    for level, entries in bindings.items():
        if not isinstance(entries, dict):
            continue
        renamed = {}
        for key, target in entries.items():
            if isinstance(key, str) and key.startswith("wire:"):
                try:
                    parts = json.loads(key[5:])
                except (TypeError, ValueError):
                    parts = None
                if isinstance(parts, list) and len(parts) == 5 \
                        and parts[1] == old:
                    parts[1] = new
                    key = "wire:" + json.dumps(
                        parts, separators=(",", ":"))
            elif isinstance(key, str):
                prefix = "in:" if key.startswith("in:") else (
                    "out:" if key.startswith("out:") else "")
                if prefix:
                    rest = key[len(prefix):]
                    root, separator, path = rest.partition(":")
                    if root == old:
                        key = prefix + new + separator + path
            if target == "v:" + old:
                target = "v:" + new
            renamed[key] = target
        bindings[level] = renamed
