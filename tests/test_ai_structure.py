# -*- coding: utf-8 -*-
"""The AI providers, agent tools and chat view stay separate packages."""

import ast
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests.support import REPO_ROOT

from webstudio.ai.agent.loop import run_agent
from webstudio.ai.agent.prompts import build_system_prompt
from webstudio.ai.agent.tools.specs import tool_specs
from webstudio.ai.attachments import prepare_attachments
from webstudio.ai.config import (
    PROVIDER_GOOGLE, PROVIDER_GROQ, PROVIDER_OLLAMA, normalize_config,
    provider_ids, provider_info,
)
from webstudio.ai.prompts import format_field_lines, parse_field_lines
from webstudio.ai.providers.base import (
    USER_AGENT, _request_headers, build_options, provider_endpoint_url,
)
from webstudio.ai.providers.google import _google_generation_config
from webstudio.ai.providers.openai import (
    openai_chat_request, openai_generate_request, openai_response_text,
)


class AIStructureTest(unittest.TestCase):
    def test_the_old_ai_modules_are_deleted(self):
        for relative in (
            "webstudio/ai.py",
            "webstudio/agent.py",
            "webstudio/agent_tools.py",
            "webstudio/ui/ai_panel.py",
            "webstudio/browser/ai_tools.py",
        ):
            self.assertFalse(
                (REPO_ROOT / relative).exists(), f"{relative} still exists")

    def test_each_ai_package_and_cluster_exists(self):
        for relative in (
            "webstudio/ai/__init__.py",
            "webstudio/ai/config.py",
            "webstudio/ai/client.py",
            "webstudio/ai/transport.py",
            "webstudio/ai/attachments.py",
            "webstudio/ai/prompts.py",
            "webstudio/ai/providers/base.py",
            "webstudio/ai/providers/google.py",
            "webstudio/ai/providers/ollama.py",
            "webstudio/ai/providers/openai.py",
            "webstudio/ai/providers/registry.py",
            "webstudio/ai/providers/manifests/ollama/provider.json",
            "webstudio/ai/providers/manifests/google/provider.json",
            "webstudio/ai/providers/manifests/groq/provider.json",
            "webstudio/ai/agent/loop.py",
            "webstudio/ai/agent/prompts.py",
            "webstudio/ai/agent/tools/common.py",
            "webstudio/ai/agent/tools/project.py",
            "webstudio/ai/agent/tools/actions.py",
            "webstudio/ai/agent/tools/commands.py",
            "webstudio/ai/agent/tools/browser.py",
            "webstudio/ai/agent/tools/interaction.py",
            "webstudio/ai/agent/tools/registry.py",
            "webstudio/ai/agent/tools/specs.py",
            "webstudio/ai/ui/panel.py",
            "webstudio/ai/ui/chat_view.py",
            "webstudio/ai/ui/tools.py",
            "webstudio/ai/ui/approvals.py",
            "webstudio/ai/ui/editing.py",
            "webstudio/ai/ui/run.py",
            "webstudio/ai/ui/model.py",
            "webstudio/ai/ui/resume.py",
            "webstudio/ai/ui/tool_runner.py",
            "webstudio/ai/ui/transcript.py",
            "webstudio/browser/ai/interface.py",
        ):
            self.assertTrue(
                (REPO_ROOT / relative).is_file(), f"{relative} is missing")

    def test_ai_ui_is_composed_from_small_mixins(self):
        path = REPO_ROOT / "webstudio" / "ai" / "ui" / "panel.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        cls = next(node for node in tree.body
                   if isinstance(node, ast.ClassDef)
                   and node.name == "AIPanelMixin")
        bases = [base.id for base in cls.bases
                 if isinstance(base, ast.Name)]
        self.assertEqual(bases[0], "AICommonMixin")
        for name in (
            "AIChatViewMixin", "AIEditingMixin", "AIToolsMixin",
            "AIApprovalsMixin", "AIRunMixin", "AIModelMixin",
            "AIResumeMixin", "AIToolRunnerMixin", "AITranscriptMixin",
        ):
            self.assertIn(name, bases)

    def test_stop_finishes_the_turn_without_waiting_for_the_worker(self):
        chat_view = (REPO_ROOT / "webstudio" / "ai" / "ui" / "chat_view.py").read_text(
            encoding="utf-8")
        resume = (REPO_ROOT / "webstudio" / "ai" / "ui" / "resume.py").read_text(
            encoding="utf-8")
        self.assertIn("self._ai_cancel_now()", chat_view)
        self.assertIn("def _ai_cancel_now", resume)
        self.assertIn("clear_cancel=False", resume)

    def test_ai_files_stay_readable(self):
        for path in (REPO_ROOT / "webstudio" / "ai").rglob("*.py"):
            lines = len(path.read_text(encoding="utf-8").splitlines())
            self.assertLess(lines, 700, f"{path} is {lines} lines")
        for path in (REPO_ROOT / "webstudio" / "browser" / "ai").rglob("*.py"):
            lines = len(path.read_text(encoding="utf-8").splitlines())
            self.assertLess(lines, 700, f"{path} is {lines} lines")


class BuildPromptTest(unittest.TestCase):
    def test_build_prompt_requires_discovery_and_guards_python(self):
        prompt = build_system_prompt(
            SimpleNamespace(ai_config={}, is_running=False, project_locked=False),
            "build",
        )
        for phrase in (
            "Before you write or run anything, discover the target",
            "Never invent CSS selectors",
            "After every run_command that changes the project",
            "project_overview",
            "Run_Python_Code is highly not recommended",
            "no catalog action or command",
            "Use subflows instead of copying",
            "Return action",
            "get_subflow",
            "list_subflows",
            "get_subflow_documentation",
            "subflows\\switch_to\\<name>",
            "subflows\\switch_back",
            "subflow_description=<text>",
        ):
            self.assertIn(phrase, prompt)


class AIProviderTest(unittest.TestCase):
    def test_provider_defaults_replace_the_other_providers_url(self):
        config = normalize_config({
            "provider": PROVIDER_GOOGLE,
            "url": "http://localhost:11434",
        })
        self.assertEqual(config["provider"], PROVIDER_GOOGLE)
        self.assertEqual(
            config["url"],
            "https://generativelanguage.googleapis.com/v1beta")
        self.assertEqual(
            provider_ids(), [PROVIDER_OLLAMA, PROVIDER_GOOGLE, PROVIDER_GROQ])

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

    def test_groq_url_is_replaced_when_switching_providers(self):
        config = normalize_config({
            "provider": PROVIDER_GROQ,
            "url": "http://localhost:11434",
        })
        self.assertEqual(config["provider"], PROVIDER_GROQ)
        self.assertEqual(config["url"], "https://api.groq.com/openai/v1")

    def test_manifest_endpoints_drive_ollama_and_google_urls(self):
        ollama = normalize_config({"provider": PROVIDER_OLLAMA})
        self.assertEqual(
            provider_endpoint_url(
                ollama, provider_info(PROVIDER_OLLAMA), "chat"),
            "http://localhost:11434/api/chat")
        google = normalize_config({"provider": PROVIDER_GOOGLE})
        self.assertEqual(
            provider_endpoint_url(
                google, provider_info(PROVIDER_GOOGLE), "generate",
                model="models/gemini-3.8-flash"),
            "https://generativelanguage.googleapis.com/v1beta/"
            "models/gemini-3.8-flash:generateContent")

    def test_requests_identify_webstudio_to_cloudflare(self):
        headers = _request_headers({
            "provider": PROVIDER_GROQ,
            "api_key": "test-key",
        })
        self.assertEqual(headers["User-Agent"], USER_AGENT)
        self.assertTrue(USER_AGENT.startswith("WebStudio/"))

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

    def test_openai_response_text_reads_chat_completions(self):
        answer = openai_response_text({
            "choices": [{"message": {"content": "hello"}}],
        })
        self.assertEqual(answer, "hello")

    def test_the_old_google_v1_url_is_migrated_to_v1beta(self):
        config = normalize_config({
            "provider": PROVIDER_GOOGLE,
            "url": "https://generativelanguage.googleapis.com/v1",
        })
        self.assertEqual(
            config["url"],
            "https://generativelanguage.googleapis.com/v1beta")

    def test_a_custom_google_v1beta_url_is_kept(self):
        config = normalize_config({
            "provider": PROVIDER_GOOGLE,
            "url": "https://example.test/v1beta",
        })
        self.assertEqual(config["url"], "https://example.test/v1beta")

    def test_options_are_typed_and_unknown_options_are_dropped(self):
        options = build_options({
            "temperature": "0.5",
            "num_ctx": "4096",
            "unknown": "ignored",
            "top_p": "",
        })
        self.assertEqual(options, {"temperature": 0.5, "num_ctx": 4096})

    def test_google_generation_config_uses_typed_options(self):
        config = normalize_config({
            "provider": PROVIDER_GOOGLE,
            "temperature": "0.2",
            "num_predict": "256",
            "top_k": "40",
        })
        generation = _google_generation_config(config)
        self.assertEqual(generation["temperature"], 0.2)
        self.assertEqual(generation["maxOutputTokens"], 256)
        self.assertEqual(generation["topK"], 40)

    def test_gemini_38_uses_the_fast_thinking_level_by_default(self):
        config = normalize_config({
            "provider": PROVIDER_GOOGLE,
            "model": "gemini-3.8-flash",
        })
        generation = _google_generation_config(config)
        self.assertEqual(
            generation["thinkingConfig"], {"thinkingLevel": "low"})

    def test_gemini_thinking_level_can_be_automatic(self):
        config = normalize_config({
            "provider": PROVIDER_GOOGLE,
            "model": "gemini-3.8-flash",
            "thinking_level": "auto",
        })
        generation = _google_generation_config(config)
        self.assertNotIn("thinkingConfig", generation)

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
        from webstudio.variables import FileValue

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

        with patch("webstudio.ai.agent.loop.time.sleep") as sleep:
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

        with patch("webstudio.ai.agent.loop.time.sleep"):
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

    def test_agent_mode_only_offers_browser_and_conversation_tools(self):
        names = {spec["function"]["name"] for spec in tool_specs("agent")}
        self.assertEqual(names, {
            "ask_user", "thought", "browser_tabs", "browser_dom",
            "browser_visible", "browser_url", "browser_action",
            "browser_tab_action",
        })
        build_names = {spec["function"]["name"]
                       for spec in tool_specs("build")}
        self.assertIn("run_command", build_names)
        self.assertIn("project_overview", build_names)
        self.assertIn("get_subflow", build_names)
        self.assertIn("list_subflows", build_names)
        self.assertIn("get_subflow_documentation", build_names)
        self.assertNotIn("get_subflow", names)
        self.assertNotIn("list_subflows", names)

    def test_tool_specs_are_reused_per_mode(self):
        self.assertIs(tool_specs("agent"), tool_specs("agent"))
        self.assertIs(tool_specs("build"), tool_specs("build"))
        self.assertIsNot(tool_specs("agent"), tool_specs("build"))


if __name__ == "__main__":
    unittest.main()
