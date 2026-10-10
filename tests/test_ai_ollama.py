# -*- coding: utf-8 -*-
"""Ollama's native model metadata, used to fill in the context window."""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from webstudio.ai.client import describe_model
from webstudio.ai.config import normalize_config
from webstudio.ai.providers.openai import _openai_context_window


class _OllamaShowHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}")
        self.server.requests.append((self.path, payload))
        body = json.dumps({
            "model_info": {
                "gemma4.context_length": 131072,
                "general.architecture": "gemma4",
            },
            "details": {
                "family": "gemma4",
                "parameter_size": "8.0B",
                "quantization_level": "Q4_K_M",
            },
        }).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class OllamaDetailsTest(unittest.TestCase):
    def test_the_native_show_route_supplies_the_context_window(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _OllamaShowHandler)
        server.daemon_threads = True
        server.requests = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)

        config = normalize_config({
            "provider": "ollama",
            "url": f"http://127.0.0.1:{server.server_port}/v1",
            "model": "gemma4:e4b",
            "timeout": 5,
        })
        details = describe_model(config)
        self.assertEqual(details["context_window"], 131072)
        self.assertEqual(details["family"], "gemma4")
        self.assertEqual(details["parameter_size"], "8.0B")
        self.assertEqual(server.requests, [(
            "/api/show", {"model": "gemma4:e4b"})])

    def test_context_lengths_are_read_from_architecture_keys(self):
        self.assertEqual(_openai_context_window({
            "gemma3.context_length": 32768,
            "other.context_length": "65536",
            "not_context": 1,
        }), 65536)
        self.assertEqual(_openai_context_window({}), None)


if __name__ == "__main__":
    unittest.main()
