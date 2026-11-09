# -*- coding: utf-8 -*-
"""Cancellable HTTP streaming for the AI providers.

``urllib.request.urlopen`` blocks while it connects and while it waits for the
first bytes of a response.  A stop click must not wait for that timeout, so the
opening call runs on a small daemon thread and a watcher closes the response
as soon as the caller's stop event is set.
"""

import socket
import threading
import urllib.request


class RequestCancelled(Exception):
    """Raised when the user stopped an AI request before it finished."""


class CancellableResponse:
    """A response that is closed as soon as ``should_stop`` becomes true."""

    def __init__(self, response, should_stop=None):
        self._response = response
        self._watcher_stop = threading.Event()
        self._watcher = None
        if should_stop is not None:
            self._watcher = threading.Thread(
                target=self._watch,
                args=(should_stop,),
                name="ai-http-cancel",
                daemon=True,
            )
            self._watcher.start()

    def _watch(self, should_stop):
        while not self._watcher_stop.wait(0.1):
            try:
                if should_stop():
                    _close_response(self._response)
                    return
            except Exception:
                return

    def __enter__(self):
        return self

    def __exit__(self, _exc_type, exc, tb):
        self.close()
        return False

    def __iter__(self):
        return iter(self._response)

    def __getattr__(self, name):
        return getattr(self._response, name)

    def close(self):
        self._watcher_stop.set()
        _close_response(self._response)


def cancellable_urlopen(request, timeout, should_stop=None):
    """Open ``request`` without making a stop click wait for the socket.

    The actual ``urlopen`` runs on a daemon thread.  The caller waits in short
    slices, so a stop is noticed while a server is still unreachable.  Once the
    response exists, a watcher closes it if the user stops during the stream.
    """
    if should_stop is None:
        return CancellableResponse(
            urllib.request.urlopen(request, timeout=timeout))

    if should_stop():
        raise RequestCancelled()

    done = threading.Event()
    abandoned = threading.Event()
    outcome = {}

    def open_request():
        try:
            response = urllib.request.urlopen(request, timeout=timeout)
        except BaseException as exc:  # noqa: BLE001 - handed to the caller
            outcome["error"] = exc
        else:
            if abandoned.is_set():
                _close_response(response)
            else:
                outcome["response"] = response
        finally:
            done.set()

    thread = threading.Thread(
        target=open_request,
        name="ai-http-open",
        daemon=True,
    )
    thread.start()

    while not done.wait(0.05):
        if should_stop():
            abandoned.set()
            raise RequestCancelled()

    error = outcome.get("error")
    if error is not None:
        raise error

    response = outcome.get("response")
    if response is None:
        # The opener noticed the stop and closed the response instead of
        # handing it back.
        raise RequestCancelled()

    if should_stop():
        abandoned.set()
        _close_response(response)
        raise RequestCancelled()

    return CancellableResponse(response, should_stop)


def _close_response(response):
    """Close the response and, when possible, shut down its socket."""
    try:
        fp = getattr(response, "fp", None)
        raw = getattr(fp, "raw", None)
        sock = getattr(raw, "_sock", None) or getattr(raw, "socket", None)
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
    except Exception:
        pass
    try:
        response.close()
    except Exception:
        pass


__all__ = ["CancellableResponse", "RequestCancelled", "cancellable_urlopen"]
