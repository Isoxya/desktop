# -*- coding: utf-8 -*-
"""The AI providers, agent tools and chat view stay separate packages."""

import ast
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests.support import REPO_ROOT

from isoxya.ai.agent.loop import run_agent
from isoxya.ai.agent.prompts import build_system_prompt
from isoxya.ai.agent.tools.reads import _execute_help
from isoxya.ai.agent.tools.specs import tool_specs
from isoxya.ai.attachments import prepare_attachments
from isoxya.ai.client import build_agent_messages
from isoxya.ai.config import (
    PROVIDER_GOOGLE, PROVIDER_GROQ, PROVIDER_OLLAMA, normalize_config,
    provider_ids, provider_info, tool_calls_require_signatures,
)
from isoxya.ai.prompts import format_field_lines, parse_field_lines
from isoxya.ai.providers.base import (
    USER_AGENT, _request_headers, build_options, provider_endpoint_url,
)
from isoxya.ai.providers.openai import (
    openai_chat_request, openai_generate_request, openai_response_text,
)
from isoxya.secrets import MemorySecretStore, set_secret_store


class AIStructureTest(unittest.TestCase):
    def test_the_old_ai_modules_are_deleted(self):
        for relative in (
            "isoxya/ai.py",
            "isoxya/agent.py",
            "isoxya/agent_tools.py",
            "isoxya/ui/ai_panel.py",
            "isoxya/ai/browser_tools.py",
        ):
            self.assertFalse(
                (REPO_ROOT / relative).exists(), f"{relative} still exists")

    def test_each_ai_package_and_cluster_exists(self):
        for relative in (
            "isoxya/ai/__init__.py",
            "isoxya/ai/config.py",
            "isoxya/ai/client.py",
            "isoxya/ai/context.py",
            "isoxya/ai/transport.py",
            "isoxya/ai/attachments.py",
            "isoxya/ai/prompts.py",
            "isoxya/ai/providers/base.py",
            "isoxya/ai/providers/anthropic.py",
            "isoxya/ai/providers/openai.py",
            "isoxya/ai/providers/registry.py",
            "isoxya/ai/providers/manifests/ollama/provider.json",
            "isoxya/ai/providers/manifests/lmstudio/provider.json",
            "isoxya/ai/providers/manifests/openai/provider.json",
            "isoxya/ai/providers/manifests/anthropic/provider.json",
            "isoxya/ai/providers/manifests/google/provider.json",
            "isoxya/ai/providers/manifests/groq/provider.json",
            "isoxya/ai/providers/manifests/mistral/provider.json",
            "isoxya/ai/providers/manifests/xai/provider.json",
            "isoxya/ai/providers/manifests/deepseek/provider.json",
            "isoxya/ai/providers/manifests/cohere/provider.json",
            "isoxya/ai/providers/manifests/qwen/provider.json",
            "isoxya/ai/providers/manifests/moonshot/provider.json",
            "isoxya/ai/providers/manifests/zai/provider.json",
            "isoxya/ai/providers/manifests/perplexity/provider.json",
            "isoxya/ai/providers/manifests/meta/provider.json",
            "isoxya/ai/agent/loop.py",
            "isoxya/ai/agent/prompts.py",
            "isoxya/ai/agent/tools/common.py",
            "isoxya/ai/agent/tools/project.py",
            "isoxya/ai/agent/tools/actions.py",
            "isoxya/ai/agent/tools/commands.py",
            "isoxya/ai/agent/tools/browser.py",
            "isoxya/ai/agent/tools/interaction.py",
            "isoxya/ai/agent/tools/run.py",
            "isoxya/ai/agent/tools/registry.py",
            "isoxya/ai/agent/tools/specs.py",
            "isoxya/ui/ai/panel.py",
            "isoxya/ui/ai/chat_view.py",
            "isoxya/ui/ai/context.py",
            "isoxya/ui/ai/tools.py",
            "isoxya/ui/ai/approvals.py",
            "isoxya/ui/ai/editing.py",
            "isoxya/ui/ai/run.py",
            "isoxya/ui/ai/model.py",
            "isoxya/ui/ai/resume.py",
            "isoxya/ui/ai/tool_runner.py",
            "isoxya/ui/ai/transcript.py",
            "isoxya/ai/browser/interface.py",
        ):
            self.assertTrue(
                (REPO_ROOT / relative).is_file(), f"{relative} is missing")

    def test_ai_ui_is_composed_from_small_mixins(self):
        path = REPO_ROOT / "isoxya" / "ui" / "ai" / "panel.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        cls = next(node for node in tree.body
                   if isinstance(node, ast.ClassDef)
                   and node.name == "AIPanelMixin")
        bases = [base.id for base in cls.bases
                 if isinstance(base, ast.Name)]
        self.assertEqual(bases[0], "AICommonMixin")
        for name in (
            "AIChatViewMixin", "AIContextMixin", "AIEditingMixin",
            "AIToolsMixin", "AIApprovalsMixin", "AIRunMixin",
            "AIModelMixin", "AIResumeMixin", "AIToolRunnerMixin",
            "AITranscriptMixin",
        ):
            self.assertIn(name, bases)

    def test_stop_finishes_the_turn_without_waiting_for_the_worker(self):
        chat_view = (REPO_ROOT / "isoxya" / "ui" / "ai" / "chat_view.py").read_text(
            encoding="utf-8")
        resume = (REPO_ROOT / "isoxya" / "ui" / "ai" / "resume.py").read_text(
            encoding="utf-8")
        self.assertIn("self._ai_cancel_now()", chat_view)
        self.assertIn("def _ai_cancel_now", resume)
        self.assertIn("clear_cancel=False", resume)

    def test_the_context_ring_wraps_the_send_button(self):
        panel = (REPO_ROOT / "isoxya" / "ui" / "ai" /
                 "panel.py").read_text(encoding="utf-8")
        context = (REPO_ROOT / "isoxya" / "ui" / "ai" /
                   "context.py").read_text(encoding="utf-8")
        self.assertIn("ContextMeter(self.ai_send_btn)", panel)
        self.assertNotIn("ai_compact_btn", panel)
        self.assertIn("_AUTO_COMPACT_RATIO = 0.80", context)
        self.assertIn("_ai_schedule_auto_compact", context)

    def test_manual_compaction_uses_a_secondary_click_menu(self):
        panel = (REPO_ROOT / "isoxya" / "ui" / "ai" /
                 "panel.py").read_text(encoding="utf-8")
        chat_view = (REPO_ROOT / "isoxya" / "ui" / "ai" /
                     "chat_view.py").read_text(encoding="utf-8")
        self.assertIn("Gtk.GestureClick()", panel)
        self.assertIn("set_button(3)", panel)
        self.assertIn("Gtk.PropagationPhase.CAPTURE", panel)
        self.assertIn("Gtk.PositionType.TOP", panel)
        self.assertIn("Compact conversation now", panel)
        self.assertIn(
            "_ai_start_context_compaction(automatic=False)", panel)
        self.assertIn(
            "Right-click to compact the conversation.", chat_view)
        self.assertNotIn("ai_compact_btn", panel)

    def test_tool_staging_is_at_least_half_the_old_payload(self):
        """The hard cut must keep the per-round schema well below the old one."""
        build = len(json.dumps(tool_specs("build"), ensure_ascii=False))
        agent = len(json.dumps(tool_specs("agent"), ensure_ascii=False))
        self.assertLessEqual(build, 22_337 // 2)
        self.assertLessEqual(agent, 12_561 // 2)

    def test_removed_tool_names_do_not_come_back(self):
        """The hard cut must not leak an old tool into a prompt or test."""
        removed = [
            "test" + "_run",
            "browser" + "_action",
            "browser" + "_tab_action",
            "browser" + "_frame_action",
            "browser" + "_dialog",
            "browser" + "_download",
            "get" + "_action_catalog",
            "get" + "_command_help",
        ]
        roots = [REPO_ROOT / "isoxya", REPO_ROOT / "tests/ai",
                 REPO_ROOT / "tests/projects", REPO_ROOT / "docs"]
        allowed = {
            REPO_ROOT / "isoxya/ai/agent/tools/browser.py",
            REPO_ROOT / "isoxya/ai/agent/tools/browser_pass2.py",
            REPO_ROOT / "isoxya/ai/agent/tools/browser_read.py",
            REPO_ROOT / "docs/ai-harness-hardening-plan.md",
        }
        allowed_dirs = (REPO_ROOT / "isoxya/ai/browser",)
        hits = []
        for root in roots:
            for path in root.rglob("*"):
                if not path.is_file() or path.suffix not in (".py", ".md"):
                    continue
                if path in allowed or any(
                        path.is_relative_to(item) for item in allowed_dirs):
                    continue
                text = path.read_text(encoding="utf-8")
                for name in removed:
                    if re.search(r"\b" + re.escape(name) + r"\b", text):
                        hits.append(f"{path.relative_to(REPO_ROOT)}: {name}")
        self.assertEqual(hits, [])

    def test_ai_files_stay_readable(self):
        for path in (REPO_ROOT / "isoxya" / "ai").rglob("*.py"):
            lines = len(path.read_text(encoding="utf-8").splitlines())
            self.assertLess(lines, 700, f"{path} is {lines} lines")
        for path in (REPO_ROOT / "isoxya" / "ai" / "browser").rglob("*.py"):
            lines = len(path.read_text(encoding="utf-8").splitlines())
            self.assertLess(lines, 700, f"{path} is {lines} lines")


class BuildPromptTest(unittest.TestCase):
    def test_build_prompt_teaches_the_isoxya_workflow(self):
        prompt = build_system_prompt(
            SimpleNamespace(ai_config={}, is_running=False, project_locked=False),
            "build",
        )
        for phrase in (
            "Isoxya's project agent",
            "Probe, plan, then build one action at a time",
            "Do not guess a selector",
            "update_plan",
            "Never invent an action ID",
            "`project` is the symbol table and AST outline",
            "`inspect` reads one action, variable, file, or subflow",
            "`run_log` is the run log",
            "Use `Run_Python_Code` only when no catalog action or command",
            "Use subflows instead of copying",
            "`Return` sends a dictionary",
            "inspect kind=subflow",
            "subflows\\switch_to\\<name>",
            "subflows\\switch_back",
            "subflow_description=<text>",
            "- Mode: build",
            "Current context",
        ):
            self.assertIn(phrase, prompt)

    def test_mode_prompts_have_separate_overrides(self):
        window = SimpleNamespace(
            ai_config={
                "system_prompt_build": "CUSTOM BUILD PROMPT",
                "system_prompt_agent": "CUSTOM AGENT PROMPT",
            },
            is_running=False,
            project_locked=False,
        )
        build = build_system_prompt(window, "build")
        agent = build_system_prompt(window, "agent")
        self.assertTrue(build.startswith("CUSTOM BUILD PROMPT"))
        self.assertTrue(agent.startswith("CUSTOM AGENT PROMPT"))
        self.assertIn("# Current context", build)
        self.assertIn("# Current context", agent)
        self.assertNotIn("Isoxya's project agent", build)
        self.assertNotIn("Isoxya's web agent", agent)

    def test_preview_base_is_used_without_saving_an_override(self):
        prompt = build_system_prompt(
            SimpleNamespace(ai_config={}, is_running=False,
                            project_locked=False),
            "build",
            base="PREVIEW PROMPT",
        )
        self.assertTrue(prompt.startswith("PREVIEW PROMPT"))
        self.assertNotIn("Isoxya's project agent", prompt)
        self.assertIn("# Current context", prompt)

    def test_empty_override_uses_the_built_in_prompt(self):
        prompt = build_system_prompt(
            SimpleNamespace(
                ai_config={"system_prompt_build": "   "},
                is_running=False,
                project_locked=False,
            ),
            "build",
        )
        self.assertIn("Isoxya's project agent", prompt)

    def test_legacy_system_prompt_is_not_appended_to_mode_prompts(self):
        window = SimpleNamespace(
            ai_config={"system_prompt": "LEGACY INSTRUCTIONS"},
            is_running=False,
            project_locked=False,
        )
        self.assertNotIn(
            "LEGACY INSTRUCTIONS", build_system_prompt(window, "build"))
        self.assertNotIn(
            "LEGACY INSTRUCTIONS", build_system_prompt(window, "agent"))

    def test_agent_prompt_is_browser_only_and_waits_for_page_changes(self):
        prompt = build_system_prompt(
            SimpleNamespace(ai_config={}, is_running=False, project_locked=False),
            "agent",
        )
        for phrase in (
            "Isoxya's web agent",
            "You do not change the project",
            "browser_read` op=wait",
            "not_loading",
            "shadow_css",
            "actions\\execute",
            "Agent mode denies project writes",
            "Current context",
        ):
            self.assertIn(phrase, prompt)


class BrowserToolTest(unittest.TestCase):
    def test_selector_wait_states_match_their_names(self):
        from isoxya.ai.browser.wait_conditions import selector_matches

        counts = {"match_count": 2, "visible_count": 1, "clickable_count": 1}
        self.assertTrue(selector_matches({"state": "present"}, counts))
        self.assertTrue(selector_matches({"state": "visible"}, counts))
        self.assertTrue(selector_matches({"state": "clickable"}, counts))
        self.assertFalse(selector_matches({"state": "invisible"}, counts))
        self.assertTrue(selector_matches(
            {"state": "invisible"}, {"match_count": 0}))

    def test_wait_constants_match_between_tool_and_browser_layers(self):
        from isoxya.ai.agent.tools.common import (
            _BROWSER_WAIT_CONDITIONS, _BROWSER_WAIT_STATES,
        )
        from isoxya.ai.browser.wait_conditions import (
            WAIT_CONDITIONS, WAIT_STATES,
        )

        self.assertEqual(tuple(_BROWSER_WAIT_CONDITIONS),
                         tuple(WAIT_CONDITIONS))
        self.assertEqual(tuple(_BROWSER_WAIT_STATES), tuple(WAIT_STATES))

    def test_wait_preparation_validates_and_clamps(self):
        from isoxya.ai.agent.tools.browser import _prepare_browser_wait
        from isoxya.ai.agent.tools.common import ToolError

        ai_tools = SimpleNamespace(selector_by=lambda _value: "css selector")
        prepared = _prepare_browser_wait(
            {"condition": "time", "seconds": 2, "timeout": 100},
            {"tab_id": "tab-1"}, {"index": 0, "title": "Page"}, ai_tools)
        self.assertEqual(prepared["wait"]["timeout"], 60.0)
        self.assertEqual(prepared["wait"]["seconds"], 2.0)
        self.assertIn("Wait 2 seconds", prepared["summary"])
        with self.assertRaises(ToolError):
            _prepare_browser_wait(
                {"condition": "selector"}, {"tab_id": "tab-1"},
                {"index": 0, "title": "Page"}, ai_tools)
        with self.assertRaises(ToolError):
            _prepare_browser_wait(
                {"condition": "text", "text": ""}, {"tab_id": "tab-1"},
                {"index": 0, "title": "Page"}, ai_tools)

    def test_search_project_finds_actions_variables_and_settings(self):
        from isoxya.ai.agent.tools.project import _search_project

        window = SimpleNamespace(
            actions=[{
                "id": "a1",
                "name": "Press_Element",
                "locator_value": "#submit",
                "children": [],
            }],
            variables={"greeting": "hello world"},
            webdriver_config={"profile": "Work"},
            subflows=[],
        )
        by_type = _search_project(window, {"query": "press"})
        self.assertEqual(by_type["matches"][0]["kind"], "action")
        by_value = _search_project(window, {"query": "hello"})
        self.assertEqual(by_value["matches"][0]["kind"], "variable")
        by_setting = _search_project(window, {"query": "work"})
        self.assertEqual(by_setting["matches"][0]["kind"], "setting")

        from isoxya.secrets import SecretStr

        window.variables = {"auth": {"token": SecretStr("hunter2")}}
        hidden = _search_project(window, {"query": "hunter2"})
        self.assertEqual(hidden["matches"], [])


class AIProviderTest(unittest.TestCase):
    def setUp(self):
        # Requests now consult the keyring before the environment; isolate
        # these provider tests from anything the developer has saved.
        previous = set_secret_store(MemorySecretStore())
        self.addCleanup(set_secret_store, previous)

    def test_provider_defaults_replace_the_other_providers_url(self):
        config = normalize_config({
            "provider": PROVIDER_GOOGLE,
            "url": "https://api.groq.com/openai/v1",
        })
        self.assertEqual(config["provider"], PROVIDER_GOOGLE)
        self.assertEqual(
            config["url"],
            "https://generativelanguage.googleapis.com/v1beta/openai")
        self.assertEqual(provider_ids(), [
            "ollama", "lmstudio", "openai", "anthropic", "google", "groq",
            "mistral", "xai", "deepseek", "cohere", "qwen", "moonshot",
            "zai", "perplexity", "meta",
        ])

    def test_builtin_providers_are_manifest_driven(self):
        for provider in provider_ids():
            info = provider_info(provider)
            self.assertIn(info["protocol"], {"openai", "anthropic"})
            self.assertTrue(info["chat"]["path"])
            # ``openai`` and ``anthropic`` name the two generic protocol
            # adapters, not per-provider subclasses.
            if provider not in ("openai", "anthropic"):
                self.assertFalse(
                    (REPO_ROOT / "isoxya" / "ai" / "providers" /
                     f"{provider}.py").exists())

    def test_major_chat_providers_are_bundled(self):
        expected = {
            "ollama", "lmstudio", "openai", "anthropic", "google", "groq",
            "mistral", "xai", "deepseek", "cohere", "qwen", "moonshot",
            "zai", "perplexity", "meta",
        }
        self.assertEqual(set(provider_ids()), expected)
        for provider in expected:
            info = provider_info(provider)
            self.assertTrue(info["default_url"].startswith(("http://", "https://")))
            self.assertTrue(info["chat"]["path"])

    def test_bundled_provider_urls_match_their_official_apis(self):
        expected = {
            "lmstudio": "http://localhost:1234/v1",
            "openai": "https://api.openai.com/v1",
            "anthropic": "https://api.anthropic.com/v1",
            "google":
                "https://generativelanguage.googleapis.com/v1beta/openai",
            "groq": "https://api.groq.com/openai/v1",
            "mistral": "https://api.mistral.ai/v1",
            "xai": "https://api.x.ai/v1",
            "deepseek": "https://api.deepseek.com/v1",
            "cohere": "https://api.cohere.ai/compatibility/v1",
            "qwen":
                "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
            "moonshot": "https://api.moonshot.ai/v1",
            "zai": "https://api.z.ai/api/paas/v4",
            "perplexity": "https://api.perplexity.ai/orchestrator/v1",
            "meta": "https://api.meta.ai/v1",
        }
        for provider, url in expected.items():
            self.assertEqual(provider_info(provider)["default_url"], url)

    def test_lm_studio_is_a_local_openai_provider(self):
        info = provider_info("lmstudio")
        self.assertEqual(info["protocol"], "openai")
        self.assertEqual(info["default_url"], "http://localhost:1234/v1")
        self.assertFalse(info["api_key"])
        self.assertEqual(info["auth"]["type"], "none")
        self.assertEqual(info["models"]["path"], "/models")

    def test_anthropic_is_a_builtin_messages_provider(self):
        info = provider_info("anthropic")
        self.assertEqual(info["protocol"], "anthropic")
        self.assertEqual(info["default_url"], "https://api.anthropic.com/v1")
        self.assertEqual(info["chat"]["path"], "/messages")
        self.assertEqual(info["auth"],
                         {"type": "header", "name": "x-api-key"})
        self.assertEqual(info["headers"]["anthropic-version"], "2023-06-01")

    def test_groq_is_a_manifest_driven_openai_provider(self):
        info = provider_info(PROVIDER_GROQ)
        self.assertEqual(info["protocol"], "openai")
        self.assertEqual(info["default_url"], "https://api.groq.com/openai/v1")
        self.assertTrue(info["api_key"])
        self.assertEqual(info["api_key_env"], ["GROQ_API_KEY"])

    def test_round_delay_is_normalized_and_clamped(self):
        self.assertEqual(
            normalize_config({"round_delay": "2.5"})["round_delay"], 2.5)
        self.assertEqual(
            normalize_config({"round_delay": "-1"})["round_delay"], 0.0)
        self.assertEqual(
            normalize_config({"round_delay": "not-a-number"})["round_delay"],
            0.0)

    def test_retry_settings_are_normalized_and_clamped(self):
        config = normalize_config({
            "retry_attempts": "5",
            "retry_delay": "0.5",
            "retry_backoff": "1.5",
            "retry_max_delay": "12",
            "retry_on": "  timeout, 429  ",
        })
        self.assertEqual(config["retry_attempts"], 5)
        self.assertEqual(config["retry_delay"], 0.5)
        self.assertEqual(config["retry_backoff"], 1.5)
        self.assertEqual(config["retry_max_delay"], 12.0)
        self.assertEqual(config["retry_on"], "timeout, 429")

        clamped = normalize_config({
            "retry_attempts": "-3",
            "retry_delay": "-1",
            "retry_backoff": "0.2",
            "retry_max_delay": "-2",
        })
        self.assertEqual(clamped["retry_attempts"], 0)
        self.assertEqual(clamped["retry_delay"], 0.0)
        self.assertEqual(clamped["retry_backoff"], 1.0)
        self.assertEqual(clamped["retry_max_delay"], 0.0)

        defaults = normalize_config({})
        self.assertEqual(defaults["retry_attempts"], 3)
        self.assertGreater(defaults["retry_delay"], 0)
        self.assertGreaterEqual(defaults["retry_backoff"], 1.0)
        self.assertEqual(defaults["retry_on"], "")

    def test_round_delay_and_token_rate_are_normalized(self):
        config = normalize_config({
            "round_delay": "1.5",
            "max_tokens_per_minute": "6000",
        })
        self.assertEqual(config["round_delay"], 1.5)
        self.assertEqual(config["max_tokens_per_minute"], 6000)
        self.assertEqual(
            normalize_config({"max_tokens_per_minute": "-5"})[
                "max_tokens_per_minute"],
            0)

    def test_round_delay_and_token_limiter_reach_the_agent_loop(self):
        for relative in ("isoxya/ui/ai/model.py",
                         "isoxya/ui/ai/resume.py"):
            source = (REPO_ROOT / relative).read_text(encoding="utf-8")
            self.assertIn("round_delay=config.get(\"round_delay\", 0)",
                          source, relative)
        model = (REPO_ROOT / "isoxya" / "ui" / "ai" /
                 "model.py").read_text(encoding="utf-8")
        self.assertIn("rate_limit.request_cost", model)
        self.assertIn("limiter.wait(", model)
        self.assertIn("limiter.record(", model)

    def test_both_production_call_sites_wire_trace_and_run_context(self):
        for relative in ("isoxya/ui/ai/model.py",
                         "isoxya/ui/ai/resume.py"):
            source = (REPO_ROOT / relative).read_text(encoding="utf-8")
            for phrase in (
                "trace=trace",
                "policy=policy",
                "run_context=run_context",
                "_ai_new_trace(",
                "_ai_run_context(",
            ):
                self.assertIn(phrase, source, f"{relative}: {phrase}")
        resume = (REPO_ROOT / "isoxya" / "ui" / "ai" /
                  "resume.py").read_text(encoding="utf-8")
        self.assertIn("_ai_persist_trace(run_id)", resume)
        model = (REPO_ROOT / "isoxya" / "ui" / "ai" /
                 "model.py").read_text(encoding="utf-8")
        self.assertIn("TraceStore(", model)
        self.assertIn("trace_persist", model)

    def test_prompt_overrides_are_preserved_and_default_to_empty(self):
        config = normalize_config({
            "system_prompt": "legacy action prompt",
            "system_prompt_build": "custom build",
            "system_prompt_agent": None,
        })
        self.assertEqual(config["system_prompt"], "legacy action prompt")
        self.assertEqual(config["system_prompt_build"], "custom build")
        self.assertEqual(config["system_prompt_agent"], "")
        defaults = normalize_config({})
        self.assertEqual(defaults["system_prompt_build"], "")
        self.assertEqual(defaults["system_prompt_agent"], "")

    def test_ai_settings_expose_editable_mode_prompts(self):
        source = (
            REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
            "ai_provider.py").read_text(encoding="utf-8")
        editor = (
            REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
            "ai_prompt.py").read_text(encoding="utf-8")
        for phrase in (
            "Build Mode Prompt",
            "Agent Mode Prompt",
            "Default System Prompt",
            "_build_ai_actions_group",
            "_open_prompt_editor",
            "PromptEditorDialog",
            'cfg["system_prompt_build"]',
            'cfg["system_prompt_agent"]',
        ):
            self.assertIn(phrase, source)
        for phrase in (
            "Reset to Default", "on_save", "PromptEditorDialog",
        ):
            self.assertIn(phrase, editor)
        for phrase in ("Preview", "preview_builder", "Gtk.Stack"):
            self.assertNotIn(phrase, editor)
        self.assertNotIn("_prompt_preview", source)
        self.assertNotIn("build_system_prompt", source)

    def test_ai_settings_offer_custom_provider_json_import(self):
        source = (
            REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
            "ai_provider.py").read_text(encoding="utf-8")
        for phrase in (
            "_build_custom_provider_group",
            "Import Provider JSON",
            "Provider JSON Folder",
            "install_provider_manifest",
            "reload_providers",
            "provider_errors",
        ):
            self.assertIn(phrase, source)
        main_source = (
            REPO_ROOT / "isoxya" / "main.py").read_text(encoding="utf-8")
        self.assertIn("registry.reload_providers()", main_source)
        cli_source = (
            REPO_ROOT / "isoxya" / "cli.py").read_text(encoding="utf-8")
        self.assertIn("registry.reload_providers()", cli_source)
        from isoxya.ai.providers import registry

        self.assertIn("openai", registry.SUPPORTED_PROTOCOLS)
        self.assertIn("anthropic", registry.SUPPORTED_PROTOCOLS)
        self.assertNotIn("google", registry.SUPPORTED_PROTOCOLS)
        self.assertNotIn("ollama", registry.SUPPORTED_PROTOCOLS)

    def test_ai_settings_expose_the_action_style_retry_controls(self):
        source = (
            REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
            "ai_provider.py").read_text(encoding="utf-8")
        self.assertIn("_build_retry_group", source)
        for title in ("Retry Attempts", "Retry Delay (seconds)",
                      "Retry Backoff", "Retry Max Delay (seconds)",
                      "Retry On"):
            self.assertIn(title, source)
        for key in ("retry_attempts", "retry_delay", "retry_backoff",
                    "retry_max_delay", "retry_on"):
            self.assertIn(f'cfg["{key}"]', source)
        self.assertIn("Max Tokens per Minute", source)
        self.assertIn('cfg["max_tokens_per_minute"]', source)
        self.assertIn("_on_model_changed", source)
        self.assertIn("_apply_model_metadata", source)
        self.assertIn('cfg["model_metadata"]', source)
        self.assertIn("list_model_catalog", source)

    def test_groq_url_is_replaced_when_switching_providers(self):
        config = normalize_config({
            "provider": PROVIDER_GROQ,
            "url": "https://generativelanguage.googleapis.com/v1beta/openai",
        })
        self.assertEqual(config["provider"], PROVIDER_GROQ)
        self.assertEqual(config["url"], "https://api.groq.com/openai/v1")

    def test_an_explicit_url_is_not_rewritten_for_an_old_endpoint(self):
        config = normalize_config({
            "provider": PROVIDER_GOOGLE,
            "url": "http://localhost:11434",
        })
        self.assertEqual(config["url"], "http://localhost:11434")

    def test_manifest_endpoints_drive_ollama_and_google_urls(self):
        ollama = normalize_config({"provider": PROVIDER_OLLAMA})
        self.assertEqual(
            provider_endpoint_url(
                ollama, provider_info(PROVIDER_OLLAMA), "chat"),
            "http://localhost:11434/v1/chat/completions")
        google = normalize_config({"provider": PROVIDER_GOOGLE})
        self.assertEqual(
            provider_endpoint_url(
                google, provider_info(PROVIDER_GOOGLE), "generate"),
            "https://generativelanguage.googleapis.com/v1beta/openai/"
            "chat/completions")
        self.assertEqual(
            provider_endpoint_url(
                normalize_config({
                    "provider": PROVIDER_GROQ,
                    "model": "qwen/qwen3.8-27b",
                }),
                provider_info(PROVIDER_GROQ), "model",
                model="qwen/qwen3.8-27b"),
            "https://api.groq.com/openai/v1/models/qwen/qwen3.8-27b")

    def test_google_and_ollama_use_the_openai_chat_shape(self):
        google = normalize_config({
            "provider": PROVIDER_GOOGLE,
            "model": "gemini-3.8-flash",
            "api_key": "google-key",
        })
        _cfg, url, request = openai_chat_request(
            google, provider_info(PROVIDER_GOOGLE),
            [{"role": "user", "content": "hello"}], None, False)
        self.assertEqual(
            url,
            "https://generativelanguage.googleapis.com/v1beta/openai/"
            "chat/completions")
        self.assertEqual(
            request.get_header("Authorization"), "Bearer google-key")

        ollama = normalize_config({
            "provider": PROVIDER_OLLAMA,
            "model": "llama3.2",
        })
        _cfg, url, request = openai_chat_request(
            ollama, provider_info(PROVIDER_OLLAMA),
            [{"role": "user", "content": "hello"}], None, False)
        self.assertEqual(
            url, "http://localhost:11434/v1/chat/completions")
        self.assertIsNone(request.get_header("Authorization"))

    def test_requests_identify_isoxya_to_cloudflare(self):
        headers = _request_headers({
            "provider": PROVIDER_GROQ,
            "api_key": "test-key",
        })
        self.assertEqual(headers["User-Agent"], USER_AGENT)
        self.assertTrue(USER_AGENT.startswith("Isoxya/"))

    def test_groq_api_key_can_come_from_the_environment(self):
        with patch.dict(os.environ, {"GROQ_API_KEY": "env-key"}):
            headers = _request_headers(
                {"provider": PROVIDER_GROQ}, stream=False)
        self.assertEqual(headers["Authorization"], "Bearer env-key")

    def test_missing_groq_key_names_the_provider(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "Groq API key"):
                _request_headers({"provider": PROVIDER_GROQ}, stream=False)

    def test_openai_request_uses_manifest_endpoint_and_bearer_key(self):
        config = normalize_config({
            "provider": PROVIDER_GROQ,
            "model": "llama-3.3-70b-versatile",
            "api_key": "groq-key",
            "temperature": "0.2",
            "num_predict": "128",
        })
        cfg, url, request = openai_chat_request(
            config, provider_info(PROVIDER_GROQ),
            [{"role": "user", "content": "hello"}], None, False)
        self.assertEqual(url, "https://api.groq.com/openai/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer groq-key")
        body = json.loads(request.data)
        self.assertEqual(body["model"], "llama-3.3-70b-versatile")
        self.assertEqual(body["temperature"], 0.2)
        self.assertEqual(body["max_tokens"], 128)
        self.assertNotIn("top_k", body)
        self.assertNotIn("seed", body)

    def test_openai_tool_history_uses_string_arguments_and_call_ids(self):
        config = normalize_config({
            "provider": PROVIDER_GROQ,
            "model": "llama-3.3-70b-versatile",
            "api_key": "groq-key",
        })
        _cfg, _url, request = openai_chat_request(
            config, provider_info(PROVIDER_GROQ),
            [
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "thought",
                            "arguments": {"text": "look"},
                        },
                    }],
                },
                {
                    "role": "tool",
                    "tool_name": "thought",
                    "id": "call_1",
                    "content": "noted",
                },
            ],
            None,
            False,
        )
        messages = json.loads(request.data)["messages"]
        self.assertEqual(
            messages[0]["tool_calls"][0]["function"]["arguments"],
            '{"text":"look"}')
        self.assertEqual(messages[1]["tool_call_id"], "call_1")
        self.assertNotIn("id", messages[1])
        self.assertNotIn("tool_name", messages[1])

    def test_openai_generate_request_keeps_system_and_images(self):
        config = normalize_config({
            "provider": PROVIDER_GROQ,
            "model": "llama-3.3-70b-versatile",
            "api_key": "groq-key",
        })
        cfg, url, request = openai_generate_request(
            config, provider_info(PROVIDER_GROQ), "look",
            [("image/png", "abc")], "be brief", False)
        body = json.loads(request.data)
        self.assertEqual(body["messages"][0],
                         {"role": "system", "content": "be brief"})
        self.assertEqual(
            body["messages"][1]["content"][1]["image_url"]["url"],
            "data:image/png;base64,abc")
        self.assertEqual(
            url, "https://api.groq.com/openai/v1/chat/completions")

    def test_anthropic_manifest_builds_a_messages_request(self):
        from isoxya.ai.providers.anthropic import anthropic_chat_request

        config = normalize_config({
            "provider": "anthropic",
            "model": "claude-test",
            "api_key": "anthropic-key",
        })
        _cfg, url, request = anthropic_chat_request(
            config, provider_info("anthropic"),
            [
                {"role": "system", "content": "be brief"},
                {"role": "user", "content": "hello"},
            ],
            None,
            False,
        )
        self.assertEqual(url, "https://api.anthropic.com/v1/messages")
        self.assertEqual(request.headers.get("X-api-key"), "anthropic-key")
        self.assertEqual(
            request.headers.get("Anthropic-version"), "2023-06-01")
        body = json.loads(request.data)
        self.assertEqual(body["system"], "be brief")
        self.assertEqual(body["max_tokens"], 4096)

    def test_a_manifest_can_rename_the_openai_system_role(self):
        config = normalize_config({
            "provider": "cohere",
            "model": "command-a-plus-05-2026",
            "api_key": "cohere-key",
        })
        _cfg, _url, request = openai_chat_request(
            config, provider_info("cohere"),
            [
                {"role": "system", "content": "be brief"},
                {"role": "user", "content": "hello"},
            ],
            None,
            False,
        )
        messages = json.loads(request.data)["messages"]
        self.assertEqual(messages[0]["role"], "developer")
        self.assertEqual(messages[1]["role"], "user")

    def test_openai_response_text_reads_chat_completions(self):
        answer = openai_response_text({
            "choices": [{"message": {"content": "hello"}}],
        })
        self.assertEqual(answer, "hello")

    def test_old_native_roots_are_not_rewritten(self):
        for old in (
                "https://generativelanguage.googleapis.com/v1",
                "https://generativelanguage.googleapis.com/v1beta",
                "http://192.0.2.10:11434",
        ):
            with self.subTest(url=old):
                self.assertEqual(
                    normalize_config({"url": old})["url"], old)

    def test_a_custom_google_url_is_kept(self):
        config = normalize_config({
            "provider": PROVIDER_GOOGLE,
            "url": "https://example.test/v1beta",
        })
        self.assertEqual(config["url"], "https://example.test/v1beta")

    def test_a_custom_ollama_path_is_kept(self):
        config = normalize_config({
            "provider": PROVIDER_OLLAMA,
            "url": "https://example.test/ollama",
        })
        self.assertEqual(config["url"], "https://example.test/ollama")

    def test_options_are_typed_and_unknown_options_are_dropped(self):
        options = build_options({
            "temperature": "0.5",
            "top_k": "40",
            "unknown": "ignored",
            "top_p": "",
        })
        self.assertEqual(options, {"temperature": 0.5, "top_k": 40})

    def test_field_lines_round_trip(self):
        fields = [{"name": "title", "hint": "the title"},
                  {"name": "body", "hint": ""}]
        text = format_field_lines(fields)
        self.assertEqual(parse_field_lines(text), fields)

    def test_literal_attachments_become_prompt_sections(self):
        images, sections = prepare_attachments(["A literal note"])
        self.assertEqual(images, [])
        self.assertEqual(sections, [("attachment", "A literal note")])

    def test_path_strings_are_literal_not_read(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "note.txt"
            path.write_text("hello", encoding="utf-8")
            images, sections = prepare_attachments([str(path)])
        self.assertEqual(images, [])
        self.assertEqual(sections, [("attachment", str(path))])

    def test_file_values_are_read_lazily(self):
        from isoxya.variables import FileValue

        images, sections = prepare_attachments([
            FileValue.from_text("note.txt", "hello")])
        self.assertEqual(images, [])
        self.assertEqual(sections, [("note.txt", "hello")])


class AgentLoopTest(unittest.TestCase):
    def test_round_delay_waits_between_rounds_but_not_before_the_first(self):
        messages = []

        def call_model(provider_messages, tools, on_chunk, should_stop):
            if not any(message.get("role") == "tool"
                       for message in provider_messages):
                return {
                    "content": "",
                    "tool_calls": [{
                        "id": "call-1",
                        "name": "thought",
                        "arguments": {"text": "look"},
                    }],
                }
            return {"content": "finished", "tool_calls": []}

        with patch("isoxya.ai.agent.loop.time.sleep") as sleep:
            result = run_agent(
                messages, [], call_model, lambda call: "noted",
                lambda _message, _text: None, round_delay=1.0)
        self.assertEqual(result["content"], "finished")
        self.assertGreater(sleep.call_count, 0)
        self.assertAlmostEqual(
            sum(call.args[0] for call in sleep.call_args_list), 1.0,
            places=2)

    def test_round_delay_is_interrupted_by_stop(self):
        messages = []
        stop = {"value": False}

        def call_model(provider_messages, tools, on_chunk, should_stop):
            return {
                "content": "",
                "tool_calls": [{
                    "id": "call-1",
                    "name": "thought",
                    "arguments": {"text": "look"},
                }],
            }

        def run_tool(_call):
            stop["value"] = True
            return "noted"

        with patch("isoxya.ai.agent.loop.time.sleep"):
            result = run_agent(
                messages, [], call_model, run_tool,
                lambda _message, _text: None,
                should_stop=lambda: stop["value"], round_delay=5.0)
        self.assertTrue(result["cancelled"])

    def test_a_final_answer_ends_the_loop(self):
        messages = []
        seen = []

        def call_model(provider_messages, tools, on_chunk, should_stop):
            seen.append(list(provider_messages))
            on_chunk("done", "done")
            return {"content": "done", "tool_calls": []}

        result = run_agent(
            messages, [], call_model, lambda call: "",
            lambda _message, _text: None)
        self.assertEqual(result["content"], "done")
        self.assertFalse(result["cancelled"])
        self.assertEqual(messages[-1]["content"], "done")
        self.assertEqual(len(seen), 1)

    def test_a_final_answer_streams_even_without_provider_chunks(self):
        shown = []

        def call_model(provider_messages, tools, on_chunk, should_stop):
            return {"content": "finished", "tool_calls": []}

        run_agent(
            [], [], call_model, lambda call: "",
            lambda _message, text: shown.append(text))
        self.assertEqual(shown, ["finished"])

    def test_final_round_content_streams_even_if_a_tool_call_comes_back(self):
        shown = []
        calls = []

        def call_model(provider_messages, tools, on_chunk, should_stop):
            return {
                "content": "answer",
                "tool_calls": [{
                    "id": "call-1",
                    "name": "thought",
                    "arguments": {"text": "look"},
                }],
            }

        result = run_agent(
            [], [], call_model, lambda call: calls.append(call) or "noted",
            lambda _message, text: shown.append(text), max_steps=1)
        self.assertEqual(shown, ["answer"])
        self.assertEqual(result["content"], "answer")
        self.assertEqual(calls, [])

    def test_a_tool_call_is_run_and_sent_back(self):
        messages = []
        calls = []

        def call_model(provider_messages, tools, on_chunk, should_stop):
            if not any(message.get("role") == "tool"
                       for message in provider_messages):
                return {
                    "content": "",
                    "tool_calls": [{
                        "id": "call-1",
                        "name": "thought",
                        "arguments": {"text": "look"},
                    }],
                }
            return {"content": "finished", "tool_calls": []}

        def run_tool(call):
            calls.append(call)
            return {"ok": True, "content": "noted"}

        result = run_agent(
            messages, [], call_model, run_tool,
            lambda _message, _text: None)
        self.assertEqual(result["content"], "finished")
        self.assertEqual([call["name"] for call in calls], ["thought"])
        self.assertEqual(messages[-2]["role"], "tool")
        self.assertEqual(messages[-2]["content"], "noted")

    def test_tool_call_provider_metadata_survives_the_replay(self):
        messages = []
        extra_content = {
            "google": {"thought_signature": "signed-thought"},
        }

        def call_model(provider_messages, tools, on_chunk, should_stop):
            if not any(message.get("role") == "tool"
                       for message in provider_messages):
                return {
                    "content": "",
                    "tool_calls": [{
                        "id": "call-1",
                        "name": "thought",
                        "arguments": {"text": "look"},
                        "extra_content": extra_content,
                    }],
                }
            return {"content": "finished", "tool_calls": []}

        run_agent(
            messages, [], call_model, lambda call: "noted",
            lambda _message, _text: None)

        assistant = next(
            message for message in messages
            if message.get("role") == "assistant"
            and message.get("tool_calls"))
        self.assertEqual(
            assistant["tool_calls"][0]["extra_content"], extra_content)

    def test_agent_messages_keep_saved_tool_metadata(self):
        saved_chat = [{
            "role": "tool",
            "id": "call-1",
            "name": "thought",
            "arguments": {"text": "look"},
            "content": "noted",
            "status": "done",
            "extra_content": {
                "google": {"thought_signature": "signed-thought"},
            },
        }]
        messages = build_agent_messages(
            saved_chat, unsigned_tool_results_as_text=True)
        tool_call = messages[0]["tool_calls"][0]
        self.assertEqual(tool_call["extra_content"], {
            "google": {"thought_signature": "signed-thought"},
        })

    def test_old_unsigned_tool_results_can_be_replayed_as_text(self):
        saved_chat = [{
            "role": "tool",
            "id": "call-1",
            "name": "thought",
            "arguments": {"text": "look"},
            "content": "noted",
            "status": "done",
        }]
        messages = build_agent_messages(
            saved_chat, unsigned_tool_results_as_text=True)
        self.assertEqual(messages, [{
            "role": "user",
            "content": "Result from the earlier thought tool call:\nnoted",
        }])

    def test_only_gemini_3_and_newer_require_tool_signatures(self):
        self.assertTrue(tool_calls_require_signatures({
            "provider": PROVIDER_GOOGLE,
            "model": "gemini-3.7-flash",
        }))
        self.assertTrue(tool_calls_require_signatures({
            "provider": "custom",
            "model": "google/gemini-3.7-flash",
        }))
        self.assertFalse(tool_calls_require_signatures({
            "provider": PROVIDER_GROQ,
            "model": "llama-3.3-70b-versatile",
        }))

    def test_agent_mode_only_offers_browser_and_conversation_tools(self):
        names = {spec["function"]["name"] for spec in tool_specs("agent")}
        self.assertEqual(names, {
            "ask_user", "thought", "help", "run_command", "browser_read",
        })
        build_names = {spec["function"]["name"]
                       for spec in tool_specs("build")}
        self.assertEqual(build_names, {
            "thought", "ask_user", "update_plan", "project", "inspect",
            "help", "run_log", "run_command", "browser_read",
        })

    def test_tool_specs_are_reused_per_mode(self):
        self.assertIs(tool_specs("agent"), tool_specs("agent"))
        self.assertIs(tool_specs("build"), tool_specs("build"))
        self.assertIsNot(tool_specs("agent"), tool_specs("build"))

    def test_help_lists_command_groups(self):
        result = _execute_help(None, {})
        groups = {item["group"] for item in result["commands"]}
        self.assertIn("actions", groups)
        self.assertIn("run", groups)
        self.assertTrue(all(item.get("group") for item in result["commands"]))

    def test_browser_tools_include_waits_pointer_actions_and_selectors(self):
        specs = {spec["function"]["name"]: spec
                 for spec in tool_specs("agent")}
        browser = specs["browser_read"]["function"]["parameters"]
        props = browser["properties"]
        self.assertEqual(
            props["op"]["enum"],
            ["dom", "text", "url", "wait", "tabs", "frames", "dialog",
             "downloads", "screenshot"])
        self.assertIn("selector", props["condition"]["enum"])
        self.assertIn("time", props["condition"]["enum"])
        self.assertIn("invisible", props["state"]["enum"])
        for strategy in ("shadow_css", "shadow_text", "id", "name",
                         "class_name", "tag_name", "link_text",
                         "partial_link_text"):
            self.assertIn(strategy, props["selector_type"]["enum"])
        for parameter in ("selector", "selector_type", "condition",
                          "state", "timeout", "seconds", "region", "wait"):
            self.assertIn(parameter, props)
        self.assertEqual(props["region"]["enum"], ["visible", "full"])
        command = specs["run_command"]["function"]["parameters"]
        self.assertIn("commands", command["properties"])
        self.assertEqual(command["required"], ["commands"])


if __name__ == "__main__":
    unittest.main()
