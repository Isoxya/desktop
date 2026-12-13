# -*- coding: utf-8 -*-
"""Capability policy for saved, transient and nested actions."""

import unittest

from isoxya.ai.config import normalize_config
from isoxya.ai.runtime.action_policy import (
    ActionCapability, ActionPolicy, PolicyVerdict, capabilities_for_action,
)


def action(name, settings=None, **extra):
    data = {"type": name, "settings": dict(settings or {})}
    data.update(extra)
    return data


class ActionCapabilityTest(unittest.TestCase):
    def test_builtin_capabilities_are_derived_from_the_action(self):
        self.assertEqual(
            capabilities_for_action(action("Run_Shell_Command_Script")),
            frozenset({ActionCapability.SHELL}))
        self.assertIn(
            ActionCapability.CODE,
            capabilities_for_action(action("Run_Python_Code")))
        self.assertIn(
            ActionCapability.JAVASCRIPT,
            capabilities_for_action(action("Execute_JavaScript")))
        self.assertIn(
            ActionCapability.FILESYSTEM_WRITE,
            capabilities_for_action(action("Write_Text_File")))

    def test_api_credentials_are_only_added_when_used(self):
        plain = capabilities_for_action(action("API_Call"))
        self.assertEqual(plain, frozenset({ActionCapability.NETWORK}))
        authenticated = capabilities_for_action(action(
            "API_Call", {"token": "@session_token"}))
        self.assertIn(ActionCapability.CREDENTIALS, authenticated)
        inline = capabilities_for_action({
            "id": "api1", "name": "API_Call", "token": "@session_token",
        })
        self.assertIn(ActionCapability.CREDENTIALS, inline)

    def test_download_upload_and_ai_calls_combine_capabilities(self):
        self.assertEqual(
            capabilities_for_action(action("Save_Download")),
            frozenset({
                ActionCapability.FILESYSTEM_WRITE,
                ActionCapability.NETWORK,
            }))
        self.assertEqual(
            capabilities_for_action(action("Upload_File")),
            frozenset({
                ActionCapability.FILESYSTEM_READ,
                ActionCapability.NETWORK,
            }))
        self.assertEqual(
            capabilities_for_action(action("Prompt_AI")),
            frozenset({
                ActionCapability.NETWORK,
                ActionCapability.CREDENTIALS,
            }))

    def test_sqlite_execute_marks_writes_destructive(self):
        write = capabilities_for_action(action(
            "SQLite_Execute", {"query": "DELETE FROM users"}))
        self.assertIn(ActionCapability.DESTRUCTIVE, write)
        read = capabilities_for_action(action(
            "SQLite_Execute", {"query": "SELECT * FROM users"}))
        self.assertNotIn(ActionCapability.DESTRUCTIVE, read)


class ActionPolicyTest(unittest.TestCase):
    def setUp(self):
        self.policy = ActionPolicy()

    def test_dangerous_capabilities_are_denied_by_default(self):
        for name in (
                "Run_Shell_Command_Script", "Run_Python_Code", "API_Call",
                "Write_Text_File", "Execute_JavaScript"):
            result = self.policy.evaluate_action(action(name))
            self.assertEqual(
                result.verdict, PolicyVerdict.DENY, name)
        self.assertTrue(result.denied)

    def test_read_and_browser_read_actions_are_allowed(self):
        for name in ("Get_Page_Title", "Get_Current_URL", "File_Info"):
            self.assertEqual(
                self.policy.evaluate_action(action(name)).verdict,
                PolicyVerdict.ALLOW)

    def test_browser_writes_and_destructive_actions_ask(self):
        self.assertEqual(
            self.policy.evaluate_action(
                action("Press_Element", {"selector": "#submit"})).verdict,
            PolicyVerdict.ASK)
        self.assertEqual(
            self.policy.evaluate_action(
                action("Delete_All_Cookies")).verdict,
            PolicyVerdict.ASK)

    def test_enabling_a_capability_still_asks(self):
        policy = ActionPolicy.from_config({"ai_allow_shell": True})
        self.assertEqual(
            policy.evaluate_action(
                action("Run_Shell_Command_Script")).verdict,
            PolicyVerdict.ASK)

    def test_allowlist_overrides_browser_risk_but_not_denied_capability(self):
        policy = ActionPolicy(allowlist=frozenset({"Press_Element"}))
        self.assertEqual(
            policy.evaluate_action(
                action("Press_Element")).verdict,
            PolicyVerdict.ALLOW)
        denied = ActionPolicy(allowlist=frozenset(
            {"Run_Shell_Command_Script"}))
        self.assertEqual(
            denied.evaluate_action(
                action("Run_Shell_Command_Script")).verdict,
            PolicyVerdict.DENY)

    def test_denylist_wins_over_allowlist(self):
        policy = ActionPolicy(
            allowlist=frozenset({"Get_Page_Title"}),
            denylist=frozenset({"Get_Page_Title"}))
        self.assertEqual(
            policy.evaluate_action(action("Get_Page_Title")).verdict,
            PolicyVerdict.DENY)

    def test_nested_dangerous_child_denies_the_tree(self):
        tree = [{
            "type": "Action_Group",
            "children": [action("Run_Shell_Command_Script")],
        }]
        result = self.policy.check_tree(tree)
        self.assertEqual(result.verdict, PolicyVerdict.DENY)
        self.assertIn(ActionCapability.SHELL, result.capabilities)

    def test_subflow_capabilities_are_unioned(self):
        tree = [action("Call_Subflow", {"subflow": "login"})]
        result = self.policy.check_tree(
            tree, subflows={"login": [action("API_Call")]})
        self.assertEqual(result.verdict, PolicyVerdict.DENY)
        self.assertIn(ActionCapability.NETWORK, result.capabilities)

    def test_unresolved_subflow_and_cycles_are_denied(self):
        unresolved = self.policy.check_tree(
            [action("Call_Subflow", {"subflow": "missing"})])
        self.assertEqual(unresolved.verdict, PolicyVerdict.DENY)
        self.assertIn(ActionCapability.RECURSIVE, unresolved.denied)

        cycle = self.policy.check_tree(
            [action("Call_Subflow", {"id": "a"})],
            subflows={"a": [action("Call_Subflow", {"id": "a"})]})
        self.assertEqual(cycle.verdict, PolicyVerdict.DENY)
        self.assertIn("cycle", cycle.reason.lower())

    def test_transient_javascript_is_denied_until_enabled(self):
        tree = [action("Execute_JavaScript", {"script": "return 1"})]
        self.assertEqual(
            self.policy.check_tree(tree).verdict, PolicyVerdict.DENY)
        enabled = ActionPolicy.from_config({"ai_allow_javascript": True})
        self.assertEqual(
            enabled.check_tree(tree).verdict, PolicyVerdict.ASK)

    def test_sqlite_write_needs_both_code_and_approval(self):
        tree = [action("SQLite_Execute", {"query": "DELETE FROM users"})]
        self.assertEqual(
            self.policy.check_tree(tree).verdict, PolicyVerdict.DENY)
        enabled = ActionPolicy.from_config({"ai_allow_python": True})
        result = enabled.check_tree(tree)
        self.assertEqual(result.verdict, PolicyVerdict.ASK)
        self.assertIn(ActionCapability.DESTRUCTIVE, result.capabilities)

    def test_config_parses_comma_separated_names_and_depth(self):
        policy = ActionPolicy.from_config({
            "ai_action_allowlist": "Press_Element, Type_Text",
            "ai_action_denylist": "Delete_All_Cookies",
            "ai_action_max_depth": 4,
        })
        self.assertEqual(
            policy.allowlist, frozenset({"Press_Element", "Type_Text"}))
        self.assertEqual(policy.denylist, frozenset({"Delete_All_Cookies"}))
        self.assertEqual(policy.max_depth, 4)

    def test_settings_hint_is_concrete(self):
        self.assertEqual(
            self.policy.hint_for(ActionCapability.SHELL), "ai_allow_shell")
        self.assertEqual(
            self.policy.hint_for(ActionCapability.NETWORK), "ai_allow_api")

    def test_normalized_config_exposes_the_policy(self):
        config = normalize_config({
            "ai_allow_shell": "yes",
            "ai_action_allowlist": "Press_Element, Type_Text",
            "ai_action_denylist": ["Delete_All_Cookies"],
            "ai_action_max_depth": 5,
        })
        self.assertTrue(config["ai_allow_shell"])
        self.assertEqual(
            config["ai_action_allowlist"], ["Press_Element", "Type_Text"])
        self.assertEqual(
            config["ai_action_denylist"], ["Delete_All_Cookies"])
        self.assertEqual(config["ai_action_max_depth"], 5)
        policy = ActionPolicy.from_config(config)
        self.assertEqual(
            policy.evaluate_action(
                action("Run_Shell_Command_Script")).verdict,
            PolicyVerdict.ASK)


if __name__ == "__main__":
    unittest.main()
