# -*- coding: utf-8 -*-
"""Anthropic-compatible requests, model listing and streaming."""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from webstudio.ai.client import (
    describe_model, list_model_catalog, list_models, run_prompt, stream_chat,
)
from webstudio.ai.config import normalize_config
from webstudio.ai.providers import registry
from webstudio.ai.providers.anthropic import anthropic_chat_request

PROVIDER_ID = "anthropic-test"


class _AnthropicHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, payload, content_type="application/json"):
        body = payload if isinstance(payload, bytes) else json.dumps(
            payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def do_GET(self):
        self.server.last_headers = dict(self.headers)
        if self.path == "/v1/models":
            self._send({
                "data": [
                    {
                        "id": "claude-test",
                        "display_name": "Claude Test",
                        "context_window": 200000,
                        "max_output_tokens": 8192,
                    },
                    {"id": "claude-other"},
                ],
                "has_more": False,
            })
            return
        if self.path.startswith("/v1/models/"):
            model = self.path.rsplit("/", 1)[-1]
            self._send({
                "id": model,
                "display_name": "Claude Test",
                "context_window": 200000,
                "max_output_tokens": 8192,
            })
            return
        self.send_error(404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        self.server.last_payload = body
        self.server.last_headers = dict(self.headers)
        if body.get("stream"):
            events = [
                ("message_start", {
                    "type": "message_start",
                    "message": {"usage": {
                        "input_tokens": 10, "output_tokens": 0}},
                }),
                ("content_block_start", {
                    "type": "content_block_start",
                    "index": 0,
                    "content_block": {"type": "text", "text": ""},
                }),
                ("content_block_delta", {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": "Hel"},
                }),
                ("content_block_delta", {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": "lo"},
                }),
                ("content_block_stop", {
                    "type": "content_block_stop", "index": 0}),
                ("content_block_start", {
                    "type": "content_block_start",
                    "index": 1,
                    "content_block": {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "thought",
                        "input": {},
                    },
                }),
                ("content_block_delta", {
                    "type": "content_block_delta",
                    "index": 1,
                    "delta": {
                        "type": "input_json_delta",
                        "partial_json": '{"text":',
                    },
                }),
                ("content_block_delta", {
                    "type": "content_block_delta",
                    "index": 1,
                    "delta": {
                        "type": "input_json_delta",
                        "partial_json": '"look"}',
                    },
                }),
                ("content_block_stop", {
                    "type": "content_block_stop", "index": 1}),
                ("message_delta", {
                    "type": "message_delta",
                    "delta": {"stop_reason": "tool_use"},
                    "usage": {"output_tokens": 7},
                }),
                ("message_stop", {"type": "message_stop"}),
            ]
            payload = b"".join(
                b"event: " + name.encode("utf-8") + b"\n"
                b"data: " + json.dumps(data).encode("utf-8") + b"\n\n"
                for name, data in events
            )
            self._send(payload, "text/event-stream")
            return
        self._send({
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "content": [{"type": "text", "text": "answer"}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 3, "output_tokens": 1},
        })


class AnthropicProviderTest(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _AnthropicHandler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.server_close)

        self.base_url = f"http://127.0.0.1:{self.server.server_port}/v1"
        self.info = {
            "id": PROVIDER_ID,
            "label": "Anthropic Test",
            "protocol": "anthropic",
            "default_url": self.base_url,
            "api_key": True,
            "api_key_env": [],
            "auth": {"type": "header", "name": "x-api-key"},
            "headers": {"anthropic-version": "2023-06-01"},
            "models": {"path": "/models"},
            "model": {"path": "/models/{model}"},
            "chat": {"path": "/messages"},
            "generate": {"path": "/messages"},
            "default_max_tokens": 512,
            "options": {},
        }
        registry.PROVIDERS[PROVIDER_ID] = self.info
        self.addCleanup(registry.PROVIDERS.pop, PROVIDER_ID, None)

        self.config = normalize_config({
            "provider": PROVIDER_ID,
            "url": self.base_url,
            "api_key": "test-key",
            "model": "claude-test",
            "num_predict": 256,
            "temperature": 0.2,
            "top_p": 0.9,
            "top_k": 40,
            "timeout": 5,
        })

    def test_client_lists_models_describes_one_and_runs_a_prompt(self):
        self.assertEqual(
            list_models(self.config), ["claude-test", "claude-other"])
        catalog = list_model_catalog(self.config)
        self.assertEqual(catalog[0]["context_window"], 200000)
        self.assertEqual(catalog[0]["max_output_tokens"], 8192)
        self.assertEqual(catalog[0]["name"], "Claude Test")

        details = describe_model(self.config)
        self.assertEqual(details["context_window"], 200000)
        self.assertEqual(details["max_output_tokens"], 8192)

        self.assertEqual(run_prompt(self.config, "hello"), "answer")
        payload = self.server.last_payload
        self.assertEqual(payload["model"], "claude-test")
        self.assertEqual(payload["max_tokens"], 256)
        self.assertEqual(payload["temperature"], 0.2)
        self.assertEqual(payload["top_p"], 0.9)
        self.assertEqual(payload["top_k"], 40)
        self.assertEqual(payload["messages"], [{
            "role": "user",
            "content": [{"type": "text", "text": "hello"}],
        }])
        self.assertEqual(self.server.last_headers["X-Api-Key"], "test-key")
        self.assertEqual(
            self.server.last_headers["Anthropic-Version"], "2023-06-01")

    def test_chat_request_uses_system_tools_and_tool_results(self):
        messages = [
            {"role": "system", "content": "be brief"},
            {"role": "user", "content": "hello"},
            {
                "role": "assistant",
                "content": "looking",
                "tool_calls": [{
                    "id": "toolu_1",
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
                "id": "toolu_1",
                "content": "noted",
            },
        ]
        tools = [{
            "type": "function",
            "function": {
                "name": "thought",
                "description": "Record a thought.",
                "parameters": {
                    "type": "object",
                    "properties": {"text": {"type": "string"}},
                },
            },
        }]

        _cfg, url, request = anthropic_chat_request(
            self.config, self.info, messages, tools, stream=False)
        body = json.loads(request.data)

        self.assertEqual(url, self.base_url + "/messages")
        self.assertEqual(body["system"], "be brief")
        self.assertEqual(body["max_tokens"], 256)
        self.assertEqual(body["messages"], [
            {
                "role": "user",
                "content": [{"type": "text", "text": "hello"}],
            },
            {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "looking"},
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "thought",
                        "input": {"text": "look"},
                    },
                ],
            },
            {
                "role": "user",
                "content": [{
                    "type": "tool_result",
                    "tool_use_id": "toolu_1",
                    "content": "noted",
                }],
            },
        ])
        self.assertEqual(body["tools"], [{
            "name": "thought",
            "description": "Record a thought.",
            "input_schema": {
                "type": "object",
                "properties": {"text": {"type": "string"}},
            },
        }])
        self.assertEqual(request.headers.get("X-api-key"), "test-key")

    def test_chat_stream_collects_text_tool_arguments_and_usage(self):
        pieces = []
        result = stream_chat(
            self.config,
            [{"role": "user", "content": "hello"}],
            tools=[{
                "type": "function",
                "function": {
                    "name": "thought",
                    "parameters": {"type": "object", "properties": {}},
                },
            }],
            on_chunk=lambda piece, _whole: pieces.append(piece),
        )

        self.assertEqual(pieces, ["Hel", "lo"])
        self.assertEqual(result["content"], "Hello")
        self.assertEqual(result["done_reason"], "tool_use")
        self.assertEqual(result["tool_calls"], [{
            "id": "toolu_1",
            "name": "thought",
            "arguments": {"text": "look"},
        }])
        self.assertEqual(result["usage"], {
            "prompt_tokens": 10,
            "completion_tokens": 7,
            "total_tokens": 17,
        })
        self.assertTrue(self.server.last_payload["stream"])

    def test_default_max_tokens_is_used_when_the_setting_is_unlimited(self):
        config = dict(self.config)
        config["num_predict"] = -1
        _cfg, _url, request = anthropic_chat_request(
            config, self.info, [{"role": "user", "content": "hello"}])
        self.assertEqual(json.loads(request.data)["max_tokens"], 512)


if __name__ == "__main__":
    unittest.main()
