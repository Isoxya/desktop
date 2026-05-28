# -*- coding: utf-8 -*-
"""Gemini's final SSE event ends the turn even if the socket stays open."""

import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from webstudio.ai.providers.google import _stream_google_chat


class _FinishHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self):
        payload = (
            b'data: {"candidates":[{"content":{"parts":[{"text":"hello"}]},'
            b'"finishReason":"STOP"}]}\n\n'
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        # Deliberately promise more bytes than we send.  A correct client
        # stops on finishReason instead of waiting for the promised EOF.
        self.send_header("Content-Length", str(len(payload) + 1000))
        self.end_headers()
        self.wfile.write(payload)
        self.wfile.flush()
        time.sleep(5)

    def log_message(self, *_args):
        pass


class GoogleStreamTest(unittest.TestCase):
    def test_finish_reason_ends_the_stream_without_waiting_for_eof(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _FinishHandler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)

        url = f"http://127.0.0.1:{server.server_port}/"
        request = urllib.request.Request(
            url, data=b"{}", headers={"Accept": "text/event-stream"},
            method="POST")
        started = time.monotonic()
        result = _stream_google_chat(
            {"timeout": 5}, url, request, None, lambda: False)
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertEqual(result["content"], "hello")
        self.assertEqual(result["done_reason"], "stop")


if __name__ == "__main__":
    unittest.main()
