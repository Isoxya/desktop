# -*- coding: utf-8 -*-
"""Subflows from the Graph view: pulling actions out into one, and looking
after the ones a project has."""

import gi

gi.require_version("Gtk", "4.0")

from gi.repository import GLib

from webstudio.graph import subflow_ops
from webstudio.graph.edit import GraphEditError
from webstudio.project.local_subflows import is_local
from webstudio.project.subflows import find_subflow


class GraphSubflows:
    """The subflow half of :class:`~webstudio.ui.graph.view.GraphView`."""

    # -- what a card is --------------------------------------------------------- #
    def _subflow_of(self, card):
        """The subflow a call card runs, or ``None``."""
        if not card.calls:
            return None
        return find_subflow(self.host.subflows, card.calls)

    def picked_ids(self, card):
        """The cards an action on ``card`` applies to: the picked ones when
        it is among them, otherwise just it."""
        if card.id in self.selection and len(self.selection) > 1:
            return [cid for cid in self.layout.order
                    if cid in self.selection
                    and self.level.cards[cid].movable]
        return [card.id]

    # -- extracting ------------------------------------------------------------- #
    def extract_picked(self, card):
        """Ask for a name, then move the picked actions into a subflow."""
        self.host.extract_to_subflow(
            self.picked_ids(card),
            on_done=lambda call: GLib.idle_add(
                self._select_new, call.get("id")))

    def _select_new(self, action_id):
        if action_id:
            self.select(action_id, reveal=True)
        return False

    # -- looking after them --------------------------------------------------------- #
    def delete_unused_subflows(self):
        try:
            count = subflow_ops.delete_unused(self.target)
        except GraphEditError as exc:
            self._toast(exc)
            return
        self._toast(f"Removed {count} unused subflow"
                    f"{'s' if count != 1 else ''}.")

    # -- menu entries ------------------------------------------------------------------ #
    def call_menu_items(self, card):
        """Entries for a card that calls a subflow."""
        subflow = self._subflow_of(card)
        if subflow is None:
            return []
        name = str(subflow.get("name") or "")
        if is_local(subflow):
            return [("Rename Subflow…", lambda: self.host.rename_subflow(name))]
        return []

    def canvas_subflow_items(self):
        """Entries on empty canvas: this project's subflows."""
        records = list(self.target.local_subflows)
        items = [("New Subflow…", self.host.new_subflow)]
        items += [(f"Open Subflow: {record['name']}",
                  lambda n=record["name"]: self.host.open_local_subflow(n))
                 for record in records]
        spare = subflow_ops.unused(self.target)
        if spare:
            items.append((
                f"Delete Unused Subflows ({len(spare)})",
                self.delete_unused_subflows))
        return items

    def extract_menu_items(self, card):
        if not (card.movable and card.action is not None
                and card.kind != "note"):
            return []
        count = len(self.picked_ids(card))
        label = ("Extract to Subflow…" if count == 1
                 else f"Extract {count} Cards to Subflow…")
        return [(label, lambda: self.extract_picked(card))]
