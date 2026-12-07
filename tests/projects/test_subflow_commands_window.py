# -*- coding: utf-8 -*-
"""Subflows through the palette's command engine and the AI's tools, on the
real editor window.  Opt in with ISOXYA_GTK_TESTS=1."""

import json
import os
import tempfile
import unittest

from tests.support import require_gtk
from tests.graph.test_graph_view import _run_in_window, _spin


@unittest.skipUnless(os.environ.get("ISOXYA_GTK_TESTS") == "1",
                     "opt-in GTK test")
class SubflowCommandWindowTest(unittest.TestCase):
    @require_gtk
    def test_palette_and_agent_work_with_a_projects_subflows(self):
        with tempfile.TemporaryDirectory() as directory:
            _run_in_window(lambda window: self._checks(window, directory))

    def _checks(self, window, directory):
        from isoxya.actions.tree import ensure_action_ids
        from isoxya.ai.agent.tools.registry import (
            execute_tool, prepare_tool,
        )
        from isoxya.app.session import command_target
        from isoxya.command_engine.engine import carry_out

        window.state_file_path = os.path.join(directory, "p.isy")
        target = command_target(window)

        def line(text):
            message = carry_out(target, text)
            _spin(250)
            return message

        window.actions[:] = [
            {"name": "Set_Variable", "assignment": "a = 2"},
            {"name": "Math_Operation", "assignment": "b = @a + 1"}]
        ensure_action_ids(window.actions)
        window.rebuild_list_box()
        _spin(300)
        main_actions = window.actions

        # Make one, open it, build inside it, describe it, come back.
        self.assertIn("Made the subflow", line(r"subflows\new\Helper"))
        self.assertEqual([r["name"] for r in window.local_subflows],
                         ["Helper"])
        self.assertIn("Opened", line(r"subflows\switch_to\Helper"))
        self.assertEqual(window.active_local_subflow, "Helper")
        line(r"actions\add\Set_Variable\assignment=x = 1")
        self.assertEqual([a["name"] for a in window.actions],
                         ["Set_Variable"])
        self.assertEqual(len(main_actions), 2)
        line(r"settings\set\subflow_description=Does the thing")
        self.assertEqual(window.subflow_description, "Does the thing")
        self.assertIn("Returned", line(r"subflows\switch_back"))
        self.assertIs(window.actions, main_actions)
        record = window.local_subflows[0]
        self.assertEqual(len(record["actions"]), 1)
        self.assertEqual(record["subflow_description"], "Does the thing")

        # The project can call it, and the palette lists it for opening.
        line(r"actions\add\Call_Subflow\subflow=Helper")
        self.assertEqual(window.actions[-1]["name"], "Call_Subflow")
        from isoxya.ui.palette.sources.subflows import (
            subflow_choice_entries,
        )
        entries = subflow_choice_entries(window, "")
        self.assertEqual([e[0] for e in entries], ["Helper"])
        self.assertEqual(entries[0][1], "Does the thing")

        # Move actions into a subflow, rename it, undo it.
        message = line(r"subflows\extract\Calc\a1\a2")
        self.assertIn("Passed in", message)
        self.assertEqual([r["name"] for r in window.local_subflows],
                         ["Helper", "Calc"])
        self.assertIn("1 call updated", line(r"subflows\rename\Calc\Maths"))
        self.assertEqual(window.actions[0]["subflow"], "Maths")
        line(r"edit\undo")
        line(r"edit\undo")
        self.assertEqual([r["name"] for r in window.local_subflows],
                         ["Helper"])
        self.assertEqual([a["name"] for a in window.actions[:2]],
                         ["Set_Variable", "Math_Operation"])

        # The agent reads them and may change them with the same commands.
        prepared = prepare_tool(
            window, "inspect", {"kind": "subflow", "op": "list"})
        listing = json.loads(execute_tool(window, prepared)["content"])
        self.assertEqual(
            [(s["name"], s["storage"]) for s in listing["subflows"]],
            [("Helper", "project")])
        prepared = prepare_tool(
            window, "run_command", {"commands": [r"subflows\new\FromAgent"]})
        self.assertEqual(prepared["kind"], "write")
        result = execute_tool(window, prepared)
        self.assertTrue(result["ok"], result["content"])
        _spin(250)
        self.assertEqual([r["name"] for r in window.local_subflows],
                         ["Helper", "FromAgent"])
        prepared = prepare_tool(
            window, "run_command",
            {"commands": [r"subflows\switch_to\FromAgent",
                          r"actions\add\Set_Variable\assignment=z = 1",
                          r"subflows\switch_back"]})
        result = execute_tool(window, prepared)
        self.assertTrue(result["ok"], result["content"])
        _spin(300)
        self.assertEqual(window.active_local_subflow, "")
        agent_record = window.local_subflows[1]
        self.assertEqual(len(agent_record["actions"]), 1)
        prepared = prepare_tool(
            window, "inspect",
            {"kind": "subflow", "op": "documentation", "id": "FromAgent"})
        info = json.loads(execute_tool(window, prepared)["content"])
        self.assertEqual(info["storage"], "project")

        # A locked project cannot be changed by the agent, but can be read.
        window.project_locked = True
        from isoxya.ai.agent.tools.common import ToolError
        with self.assertRaises(ToolError):
            prepare_tool(window, "run_command",
                         {"commands": [r"subflows\delete\FromAgent"]})
            execute_tool(window, prepare_tool(
                window, "run_command",
                {"commands": [r"subflows\delete\FromAgent"]}))
        window.project_locked = False


if __name__ == "__main__":
    unittest.main()
