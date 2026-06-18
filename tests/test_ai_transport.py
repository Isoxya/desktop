# -*- coding: utf-8 -*-
"""The AI transport must not make Stop wait for a socket."""

import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from webstudio.ai.transport import RequestCancelled, cancellable_urlopen


class _SlowHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        # Accept the connection but never send response headers.  urlopen is
        # blocked here, exactly like an unreachable or loading provider.
        time.sleep(5)

    def log_message(self, *_args):
        pass


class _QuickHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = b'{"ok": true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


class CancellableTransportTest(unittest.TestCase):
    def _server(self, handler):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        return server

    def test_stop_interrupts_a_connection_that_never_answers(self):
        server = self._server(_SlowHandler)
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        stopped = threading.Event()
        timer = threading.Timer(0.1, stopped.set)
        timer.start()
        started = time.monotonic()
        try:
            with self.assertRaises(RequestCancelled):
                cancellable_urlopen(
                    request, timeout=5, should_stop=stopped.is_set)
        finally:
            timer.cancel()
        self.assertLess(time.monotonic() - started, 2.0)

    def test_normal_response_still_reads(self):
        server = self._server(_QuickHandler)
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with cancellable_urlopen(
                request, timeout=5, should_stop=lambda: False) as response:
            self.assertEqual(response.read(), b'{"ok": true}')


if __name__ == "__main__":
    unittest.main()
