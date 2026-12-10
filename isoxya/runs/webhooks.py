# -*- coding: utf-8 -*-
"""The local HTTP listener for inbound webhook triggers.

The listener is deliberately small and headless.  It only accepts ``POST``
requests on ``/hooks/<secret>``, hands the body to an injected dispatcher, and
returns a short JSON response.  It binds to loopback by default: remote
services should use a tunnel or reverse proxy rather than exposing Isoxya's
process directly.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from isoxya.settings.triggers import WEBHOOK_HOST, WEBHOOK_PATH_PREFIX

MAX_WEBHOOK_BODY = 1024 * 1024


class _WebhookHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class _WebhookHandler(BaseHTTPRequestHandler):
    server_version = "IsoxyaWebhook/1"
    sys_version = ""

    def do_POST(self):
        path = urlsplit(self.path).path
        if not path.startswith(WEBHOOK_PATH_PREFIX):
            self._reply(404, {"error": "unknown webhook"})
            return
        token = path[len(WEBHOOK_PATH_PREFIX):]
        if not token or "/" in token:
            self._reply(404, {"error": "unknown webhook"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except (TypeError, ValueError):
            self._reply(411, {"error": "Content-Length is required"})
            return
        if length < 0:
            self._reply(400, {"error": "invalid Content-Length"})
            return
        if length > self.server.max_body:
            self._reply(413, {"error": "request body is too large"})
            return
        body = self.rfile.read(length) if length else b""
        headers = {str(key).lower(): str(value)
                   for key, value in self.headers.items()}
        try:
            status, payload = self.server.dispatch(token, body, headers)
        except Exception as exc:
            print(f"A webhook request failed: {exc}")
            self._reply(500, {"error": "internal error"})
            return
        self._reply(int(status), payload)

    def do_GET(self):
        self._reply(405, {"error": "use POST"})

    def do_PUT(self):
        self._reply(405, {"error": "use POST"})

    def do_DELETE(self):
        self._reply(405, {"error": "use POST"})

    def _reply(self, status, payload):
        data = json.dumps(payload or {}).encode("utf-8")
        self.send_response(int(status))
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except OSError:
            pass

    def log_message(self, _format, *_args):
        """The listener should not write a line per request to stderr."""


class WebhookListener:
    """A loopback HTTP server that dispatches webhook requests."""

    def __init__(self, port, dispatch, host=WEBHOOK_HOST,
                 max_body=MAX_WEBHOOK_BODY):
        self.host = str(host or WEBHOOK_HOST)
        self.port = int(port)
        self.dispatch = dispatch
        self.max_body = int(max_body)
        self._server = None
        self._thread = None

    @property
    def running(self):
        return self._server is not None and self._thread is not None \
            and self._thread.is_alive()

    @property
    def bound_port(self):
        if self._server is None:
            return self.port
        try:
            return int(self._server.server_address[1])
        except (IndexError, TypeError, ValueError):
            return self.port

    def start(self):
        """Bind and serve; raises ``OSError`` when the port is unavailable."""
        if self.running:
            return self
        server = _WebhookHTTPServer((self.host, self.port), _WebhookHandler)
        server.dispatch = self.dispatch
        server.max_body = self.max_body
        thread = threading.Thread(
            target=server.serve_forever, name="Isoxya-webhooks", daemon=True)
        self._server = server
        self._thread = thread
        thread.start()
        return self

    def stop(self):
        server, thread = self._server, self._thread
        self._server = None
        self._thread = None
        if server is None:
            return
        try:
            server.shutdown()
        except Exception:
            pass
        try:
            server.server_close()
        except Exception:
            pass
        if thread is not None:
            try:
                thread.join(timeout=2.0)
            except Exception:
                pass


__all__ = ["MAX_WEBHOOK_BODY", "WebhookListener"]
