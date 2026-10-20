# -*- coding: utf-8 -*-
"""Naming a hidden value is safe, atomic and undoable."""

import unittest

from webstudio.graph import view_state as vs
from webstudio.graph import wiring
from webstudio.variables import registry as reg


class FakeTarget:
    def __init__(self, actions, registry):
        self.actions = actions
        self.variable_meta = registry
        self.variables = {}
        self.view_state = vs.empty_document()
        self.undos = 0

    def push_undo_state(self):
        self.undos += 1

    def command_changed(self, variables=False):
        pass


class HiddenValueTest(unittest.TestCase):
    def _hidden(self):
        actions = [
            {"id": "a1", "name": "Set_Variable",
             "assignment": "__value_1 = 1"},
            {"id": "a2", "name": "Set_Variable",
             "assignment": "second = @__value_1"},
        ]
        registry = [reg.Variable("__value_1", hidden=True, generated=True,
                                 type="string")]
        return FakeTarget(actions, registry), actions

    def test_promotion_rewrites_every_reference_and_makes_a_card(self):
        target, actions = self._hidden()
        variable = wiring.promote_hidden(
            target, "__value_1", "result", (12, 34))
        self.assertEqual(variable.name, "result")
        self.assertFalse(variable.hidden)
        self.assertFalse(variable.generated)
        self.assertEqual(actions[0]["assignment"], "result = 1")
        self.assertEqual(actions[1]["assignment"], "second = @result")
        cards = vs.cards_for(target.view_state)
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["variable"], "result")
        self.assertEqual((cards[0]["x"], cards[0]["y"]), (12, 34))
        self.assertEqual(target.undos, 1)

    def test_code_references_refuse_a_rename(self):
        target, actions = self._hidden()
        actions.append({"id": "a3", "name": "Run_Python_Code",
                        "code": "print('@__value_1')"})
        with self.assertRaises(wiring.WiringError):
            wiring.promote_hidden(target, "__value_1", "result")

    def test_orphans_are_cleaned(self):
        target, actions = self._hidden()
        for action in actions:
            action["assignment"] = ""
        self.assertEqual(wiring.cleanup_orphans(target), ["__value_1"])
        self.assertEqual(target.variable_meta, [])


if __name__ == "__main__":
    unittest.main()
