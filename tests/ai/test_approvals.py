# -*- coding: utf-8 -*-
"""Command/action/selector approvals bound to an arguments hash."""

import unittest

from isoxya.ai.runtime.approvals import (
    ApprovalDecision, ApprovalPolicy, ApprovalRequest, ApprovalService,
    request_for_prepared,
)


def request(*, command="actions\\add", action_id="actions/click",
            selector="#submit", risk="write", capabilities=(),
            arguments=None, run_id="run-1", args_hash=""):
    return ApprovalRequest.build(
        command=command,
        action_id=action_id,
        selector=selector,
        risk=risk,
        capabilities=capabilities,
        arguments=arguments if arguments is not None else {
            "commands": ["actions\\add\\Click\\selector=#submit"],
        },
        run_id=run_id,
        args_hash=args_hash,
    )


class ApprovalServiceTest(unittest.TestCase):
    def test_defaults_ask_for_writes_and_executes(self):
        service = ApprovalService()
        self.assertEqual(
            service.decide(request(risk="read")),
            ApprovalDecision.ALLOW_ONCE)
        self.assertEqual(
            service.decide(request(risk="write")),
            ApprovalDecision.ASK)
        self.assertEqual(
            service.decide(request(risk="execute")),
            ApprovalDecision.ASK)
        self.assertEqual(
            service.decide(request(risk="browser")),
            ApprovalDecision.ASK)
        self.assertEqual(
            service.decide(request(risk="destructive")),
            ApprovalDecision.ASK)

    def test_a_denied_capability_cannot_auto_approve(self):
        service = ApprovalService(ApprovalPolicy(
            denied_capabilities=frozenset({"shell"})))
        self.assertEqual(
            service.decide(request(capabilities=("shell",))),
            ApprovalDecision.DENY)

    def test_allow_run_is_bound_to_the_arguments_hash(self):
        service = ApprovalService()
        first = request()
        self.assertTrue(service.remember(first, ApprovalDecision.ALLOW_RUN))
        self.assertEqual(
            service.decide(first), ApprovalDecision.ALLOW_RUN)
        changed = request(arguments={"commands": ["actions\\add"]})
        self.assertEqual(
            service.decide(changed), ApprovalDecision.ASK)
        self.assertTrue(service.arguments_changed(first, changed.arguments))

    def test_allow_command_reuses_the_command_key_but_not_a_new_selector(self):
        service = ApprovalService()
        first = request(selector="#submit")
        self.assertTrue(service.remember(
            first, ApprovalDecision.ALLOW_COMMAND))
        self.assertEqual(
            service.decide(request(selector="#submit", arguments={})),
            ApprovalDecision.ALLOW_COMMAND)
        self.assertEqual(
            service.decide(request(selector="#other")),
            ApprovalDecision.ASK)

    def test_last_matching_rule_wins(self):
        service = ApprovalService()
        first = request()
        service.remember(first, ApprovalDecision.ALLOW_COMMAND)
        service.remember(first, ApprovalDecision.DENY)
        self.assertEqual(service.decide(first), ApprovalDecision.DENY)

    def test_destructive_actions_never_become_reusable_allowances(self):
        service = ApprovalService()
        destructive = request(risk="destructive")
        self.assertFalse(service.remember(
            destructive, ApprovalDecision.ALLOW_COMMAND))
        self.assertEqual(
            service.decide(destructive), ApprovalDecision.ASK)

    def test_revoke_and_clear(self):
        service = ApprovalService()
        first = request(selector="#submit")
        second = request(selector="#other")
        service.remember(first, ApprovalDecision.ALLOW_COMMAND)
        service.remember(second, ApprovalDecision.ALLOW_COMMAND)
        self.assertEqual(service.revoke(selector="#submit"), 1)
        self.assertEqual(service.decide(first), ApprovalDecision.ASK)
        self.assertEqual(
            service.decide(second), ApprovalDecision.ALLOW_COMMAND)
        self.assertEqual(service.clear(), 1)
        self.assertEqual(service.rules, ())

    def test_revalidate_rejects_changed_arguments(self):
        service = ApprovalService()
        prepared = request()
        self.assertIs(service.revalidate(prepared), prepared)
        with self.assertRaises(ValueError):
            service.revalidate(prepared, {"commands": ["different"]})


class PreparedRequestTest(unittest.TestCase):
    def test_command_write_uses_the_command_as_its_identity(self):
        prepared = {
            "tool": "run_command",
            "kind": "write",
            "command_id": "actions\\add",
        }
        arguments = {"commands": ["actions\\add\\Click"]}
        mapped = request_for_prepared(prepared, arguments, run_id="run-2")
        self.assertEqual(mapped.key.command, "run_command")
        self.assertEqual(mapped.key.action_id, "actions\\add")
        self.assertEqual(mapped.risk.value, "write")
        self.assertEqual(mapped.capabilities, frozenset())
        self.assertEqual(mapped.run_id, "run-2")
        self.assertNotEqual(mapped.arguments_hash, "")

    def test_batch_write_falls_back_to_a_stable_action(self):
        prepared = {
            "tool": "run_command",
            "kind": "write",
            "commands": [{"command_id": "actions\\add"}],
        }
        mapped = request_for_prepared(prepared, {}, run_id="run-1")
        self.assertEqual(mapped.key.action_id, "batch")

    def test_run_uses_the_command_and_destructive_capability(self):
        prepared = {
            "tool": "run_command",
            "kind": "do",
            "command_id": "run\\action",
            "risk": "destructive",
            "capabilities": ["destructive"],
            "destructive": True,
        }
        mapped = request_for_prepared(
            prepared, {"commands": ["run\\action\\abc123"]}, run_id="run-1")
        self.assertEqual(mapped.key.command, "run_command")
        self.assertEqual(mapped.key.action_id, "run\\action")
        self.assertEqual(mapped.risk.value, "destructive")
        self.assertTrue(mapped.destructive)
        self.assertIn("destructive", mapped.capabilities)

    def test_execute_capabilities_drive_the_request(self):
        prepared = {
            "tool": "run_command",
            "kind": "do",
            "command_id": "actions\\execute",
            "risk": "execute",
            "commands": [{
                "command_id": "actions\\execute",
                "selector": "#result",
                "capabilities": ["javascript"],
            }],
        }
        mapped = request_for_prepared(
            prepared, {"commands": [
                "actions\\execute\\Execute_JavaScript\\script=1 + 1",
            ]})
        self.assertEqual(mapped.risk.value, "execute")
        self.assertEqual(mapped.key.action_id, "actions\\execute")
        self.assertEqual(mapped.key.selector, "#result")
        self.assertIn("javascript", mapped.capabilities)

    def test_selector_is_part_of_the_approval_key(self):
        prepared = {
            "tool": "run_command",
            "kind": "do",
            "command_id": "actions\\execute",
            "commands": [{
                "command_id": "actions\\execute",
                "selector": "#submit",
                "capabilities": [],
            }],
        }
        mapped = request_for_prepared(
            prepared, {"commands": [
                "actions\\execute\\Press_Element\\selector=#submit",
            ]})
        self.assertEqual(mapped.key.action_id, "actions\\execute")
        self.assertEqual(mapped.key.selector, "#submit")

    def test_switch_tab_does_not_claim_the_javascript_capability(self):
        prepared = {
            "tool": "run_command",
            "kind": "do",
            "command_id": "actions\\execute",
            "commands": [{
                "command_id": "actions\\execute",
                "capabilities": [],
            }],
        }
        mapped = request_for_prepared(
            prepared, {"commands": [
                "actions\\execute\\Switch_Tab\\index=1",
            ]})
        self.assertEqual(mapped.risk.value, "execute")
        self.assertNotIn("javascript", mapped.capabilities)


if __name__ == "__main__":
    unittest.main()
