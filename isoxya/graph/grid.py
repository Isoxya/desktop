# -*- coding: utf-8 -*-
"""Pack actions into at most four columns, counting branch contents.

An If is drawn with each of its paths beside it.  Those inner actions are
action columns too, so a row must reserve room for them: an If with three
actions in one path takes four columns and leaves no room for another card
on that row.  The same packing is used by the layout and by the automatic
variable cards, so their columns line up.
"""

ACTION_COLUMNS = 4


def unit_span(unit, columns=ACTION_COLUMNS):
    """How many action columns a unit needs, including inline paths."""
    lane_span = 0
    for _pin, lane in getattr(unit, "branches", ()):
        lane_span = max(lane_span,
                        sum(unit_span(inner, columns) for inner in lane))
    return 1 + lane_span


def pack(units, columns=ACTION_COLUMNS):
    """Rows of ``(unit, column)``, wrapping before a row passes ``columns``.

    A unit wider than a whole row gets a row of its own; such a row can
    still be wider than the grid when its paths are nested deeper than the
    available columns, but the common case never draws more than four
    actions across.
    """
    rows = []
    row = []
    column = 0
    for unit in units:
        span = max(1, unit_span(unit, columns))
        if row and column + span > columns:
            rows.append(row)
            row = []
            column = 0
        row.append((unit, column))
        column += span
    if row:
        rows.append(row)
    return rows


def action_grid(units, columns=ACTION_COLUMNS):
    """Map every card, including branch contents, to ``(row, column)``."""
    result = {}
    for row, packed in enumerate(pack(units, columns)):
        for unit, column in packed:
            _place_unit(unit, row, column, columns, result)
    return result


def _place_unit(unit, row, column, columns, result):
    result[unit.card.id] = (row, column)
    for _pin, lane in getattr(unit, "branches", ()):
        cursor = column + 1
        for inner in lane:
            _place_unit(inner, row, cursor, columns, result)
            cursor += max(1, unit_span(inner, columns))
