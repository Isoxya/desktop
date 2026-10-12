# -*- coding: utf-8 -*-
"""Atomic graph scene construction.

Nothing here touches GTK.  A view builds a complete :class:`Scene` locally and
only applies it once every step has succeeded, so a layout failure can never
leave the level, layout and wires describing different graphs.
"""

from dataclasses import dataclass, field

from webstudio.actions.tree import ActionTreeError
from webstudio.graph import view_state as view_state_module
from webstudio.graph.index import build_index
from webstudio.graph.layout import layout_level
from webstudio.graph.level import build_level, find_container
from webstudio.graph.model import build_graph


class SceneError(ValueError):
    """The graph could not be built; the previous scene stays intact."""


@dataclass
class Scene:
    graph: object
    level: object
    layout: object
    positions: dict = field(default_factory=dict)
    variable_cards: list = field(default_factory=list)
    transient_tokens: list = field(default_factory=list)
    index: object = None
    container: str = ""


def build_scene(actions, variables, container="", expanded=(), view_state=None,
                wrap_width=None, registry=None, detached=(),
                variable_cards=False, expanded_cards=()):
    """Build a complete scene from a snapshot of the document."""
    try:
        from webstudio.variables import library
        registry = library.reconcile(actions, registry, variables)
        graph = build_graph(actions, variables, registry, detached=detached)
        while container and find_container(graph, container) is None:
            container = ""
        document = view_state if isinstance(view_state, dict) else {}
        extra_cards = view_state_module.cards_for(document, container)
        bindings = view_state_module.bindings_for(document, container)
        hidden_cards = view_state_module.hidden_cards_for(document, container)
        level = build_level(graph, container, frozenset(expanded),
                            extra_cards, bindings, hidden_cards=hidden_cards,
                            variable_cards=variable_cards,
                            expanded_cards=frozenset(expanded_cards))
        positions = view_state_module.positions_for(document)
        for card in extra_cards:
            if isinstance(card, dict) and card.get("id") is not None:
                positions[str(card["id"])] = [card.get("x", 0),
                                              card.get("y", 0)]
        kwargs = {"positions": positions}
        if wrap_width is not None:
            kwargs["wrap_width"] = wrap_width
        layout = layout_level(level, **kwargs)
        index = build_index(level, layout)
    except (ActionTreeError, RecursionError, KeyError, IndexError,
            TypeError, ValueError) as exc:
        raise SceneError(str(exc)) from exc
    return Scene(
        graph=graph, level=level, layout=layout, positions=positions,
        variable_cards=list(extra_cards),
        transient_tokens=list(getattr(level, "tokens", ())), index=index,
        container=container)
