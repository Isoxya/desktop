# -*- coding: utf-8 -*-
"""Groq/OpenAI-compatible streaming, including tool-call argument deltas."""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from webstudio.ai.client import list_models, run_prompt
from webstudio.ai.config import normalize_config, provider_info
from webstudio.ai.providers.openai import (
    openai_chat_request, stream_openai_chat,
)


class _GroqStreamHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self):
        chunks = [
            {"choices": [{"delta": {"content": "Hel"}}]},
            {"choices": [{"delta": {"content": "lo"}}]},
            {"choices": [{"delta": {"tool_calls": [{
                "index": 0,
                "id": "call_1",
                "function": {"name": "thought", "arguments": '{"text":'},
            }]}}]},
            {"choices": [{"delta": {"tool_calls": [{
                "index": 0,
                "function": {"arguments": '"look"}'},
            }]}}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
        ]
        payload = b"".join(
            b"data: " + json.dumps(chunk).encode("utf-8") + b"\n\n"
            for chunk in chunks
        ) + b"data: [DONE]\n\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)
        self.wfile.flush()

    def log_message(self, *_args):
        pass


class _GroqPromptHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        body = json.dumps({
            "data": [{"id": "llama-3.3-70b-versatile"}, {"id": "other"}],
        }).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        body = json.dumps({
            "choices": [{"message": {"content": "answer"}}],
        }).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


class OpenAIStreamTest(unittest.TestCase):
    def test_client_lists_models_and_runs_a_prompt(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _GroqPromptHandler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)

        config = normalize_config({
            "provider": "groq",
            "url": f"http://127.0.0.1:{server.server_port}",
            "model": "llama-3.3-70b-versatile",
            "api_key": "test-key",
            "timeout": 5,
        })
        self.assertEqual(
            list_models(config), ["llama-3.3-70b-versatile", "other"])
        self.assertEqual(run_prompt(config, "hello"), "answer")

    def test_stream_collects_text_and_fragmented_tool_arguments(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _GroqStreamHandler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)

        config = normalize_config({
            "provider": "groq",
            "url": f"http://127.0.0.1:{server.server_port}",
            "model": "llama-3.3-70b-versatile",
            "api_key": "test-key",
            "timeout": 5,
        })
        cfg, url, request = openai_chat_request(
            config, provider_info("groq"),
            [{"role": "user", "content": "hello"}], None, True)
        pieces = []
        result = stream_openai_chat(
            cfg, url, request,
            lambda piece, _whole: pieces.append(piece),
            lambda: False,
        )
        self.assertEqual("".join(pieces), "Hello")
        self.assertEqual(result["content"], "Hello")
        self.assertEqual(result["done_reason"], "tool_calls")
        self.assertEqual(result["tool_calls"], [{
            "id": "call_1",
            "name": "thought",
            "arguments": {"text": "look"},
        }])


if __name__ == "__main__":
    unittest.main()
