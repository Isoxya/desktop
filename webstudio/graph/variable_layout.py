# -*- coding: utf-8 -*-
"""Automatic variable-card instances for short value wires."""

from webstudio.graph.grid import action_grid


def _action_grid(level):
    """Where every action card, including path contents, sits in the grid."""
    return action_grid(level.units)


def _first_variable_card(builder, name):
    primary = builder.level.cards.get(f"v:{name}")
    if primary is not None:
        return primary
    for card in builder.level.cards.values():
        if card.kind == "variable" and card.variable == name:
            return card
    return None


def add_auto_variable_cards(builder, cards):
    """Give each row a variable column before, between and after actions.

    A writer's value goes in the column after its action and a reader looks
    left to the column before its action.  When two adjacent actions share a
    value, both ends land in the same column and use one card.  Instances
    are created per row and column, not per action, so an action that uses
    many values does not grow a tall private stack underneath itself.
    """
    level = builder.level
    grid = _action_grid(level)
    builder.action_grid = grid
    groups = {}
    for edge in builder.graph.data_edges:
        name = str(edge.root or "")
        if name not in cards:
            continue
        for node_id, side in ((edge.src, "in"), (edge.dst, "out")):
            anchor = level.owner.get(node_id, "")
            position = grid.get(anchor)
            if position is None:
                continue
            row, column = position
            if side == "in":
                column += 1
            groups.setdefault((row, column, name), set()).add(anchor)

    grouped_names = {name for _row, _column, name in groups}
    for name, card in cards.items():
        if card is None or name in grouped_names:
            continue
        # Nothing in this level uses the variable.  Keep its overview card
        # in the first variable column instead of a separate tall sidebar.
        card.grid_row = 0
        card.grid_col = 0

    for name in sorted({key[2] for key in groups}):
        first = _first_variable_card(builder, name)
        keys = sorted((key for key in groups if key[2] == name),
                      key=lambda key: (key[0], key[1]))
        for index, (row, column, _name) in enumerate(keys):
            if index == 0 and first is not None:
                chosen = first
            else:
                card_id = f"auto:{name}:r{row}:c{column}"
                suffix = 2
                while card_id in level.cards:
                    card_id = f"auto:{name}:r{row}:c{column}:{suffix}"
                    suffix += 1
                chosen = builder.variable_card(card_id, name)
                chosen.auto = True
            chosen.grid_row = row
            chosen.grid_col = column
            builder.auto_cards[(name, row, column)] = chosen.id
    return builder.auto_cards
