# -*- coding: utf-8 -*-
"""Helpers shared by the WebKit and CDP browser driver mixins.

These helpers have identical behavior for both backends; keeping one copy
avoids the two drivers drifting apart when download, cookie or main-loop
handling changes.
"""

import os
import re
import shutil
import tempfile
import threading
import time

from gi.repository import GLib

from isoxya.browser.builtin.common import JOB_TIMEOUT
from isoxya.browser.builtin.jobs import _Job, _run_job
from isoxya.browser.builtin.script import _decode, _wrap, _wrap_async
from isoxya.browser.compat import (
    DownloadException, TimeoutException, WebDriverException,
)

_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._ ()-]+")


# -- downloads --

def _safe_filename(name):
    """A basename that cannot escape the staging directory."""
    text = os.path.basename(str(name or "").replace("\\", "/")).strip()
    text = _UNSAFE_NAME.sub("_", text).strip(" .")
    return text or "download"

def _unique_path(directory, name):
    """A free path in ``directory``, keeping the original extension."""
    stem, suffix = os.path.splitext(_safe_filename(name))
    candidate = os.path.join(directory, stem + suffix)
    counter = 2
    while os.path.exists(candidate):
        candidate = os.path.join(directory, "%s (%d)%s" % (stem, counter, suffix))
        counter += 1
    return candidate



class DownloadHelpersMixin:

    def _download_directory_main(self):
        state = self._download_state()
        directory = state.get("directory")
        if not directory:
            directory = state.get("temporary")
            if not directory:
                directory = tempfile.mkdtemp(prefix="isoxya-downloads-")
                state["temporary"] = directory
            state["directory"] = directory
        os.makedirs(directory, exist_ok=True)
        return directory
    @staticmethod
    def _public_download(record):
        return {
            "id": int(record.get("id") or 0),
            "name": str(record.get("name") or "download"),
            "path": str(record.get("path") or ""),
            "url": str(record.get("url") or ""),
            "mime": str(record.get("mime") or ""),
            "status": str(record.get("status") or "pending"),
            "error": record.get("error"),
            "size": int(record.get("size") or 0),
        }
    def wait_for_download(self, timeout=60.0):
        """Wait for the next finished download and return its metadata."""
        timeout = max(0.0, float(timeout))
        deadline = time.monotonic() + timeout
        state = self._download_state()
        while True:
            if getattr(self.window, "stop_requested", False):
                self.cancel_downloads()
                raise TimeoutException(
                    "Stopped by user while waiting for a browser download.")
            for record in state["records"]:
                if record.get("claimed"):
                    continue
                if record.get("status") == "finished":
                    record["claimed"] = True
                    return self._public_download(record)
                if record.get("status") == "failed":
                    record["claimed"] = True
                    raise DownloadException(
                        record.get("error") or "The browser download failed.")
            if time.monotonic() >= deadline:
                self.cancel_downloads()
                raise TimeoutException(
                    "No browser download finished within %.1fs" % timeout)
            self.pump_main(min(0.05, max(0.0, deadline - time.monotonic())))
    def consume_download(self, target):
        """Remove a download's staging file after the action copied it."""
        record = self._find_download(target)
        if record is None:
            return
        path = record.get("path")
        records = self._download_state()["records"]
        try:
            records.remove(record)
        except ValueError:
            pass
        try:
            if path and os.path.isfile(path):
                os.remove(path)
        except OSError:
            pass
    def _cleanup_download_files(self):
        state = self._download_state()
        for record in state["records"]:
            path = record.get("path")
            try:
                if path and os.path.isfile(path):
                    os.remove(path)
            except OSError:
                pass
        state["records"] = []
        temporary = state.get("temporary")
        if temporary:
            try:
                shutil.rmtree(temporary, ignore_errors=True)
            except Exception:
                pass
            state["temporary"] = None



class MainLoopHelpersMixin:

    def _submit(self, fn, label="operation", timeout=None, interruptible=True):
        if self._closed:
            raise WebDriverException("The built-in browser session is closed (driver.quit() was called).")
        if interruptible and getattr(self.window, "stop_requested", False):
            raise TimeoutException("Stopped by user before %s" % label)
        if timeout is None:
            timeout = JOB_TIMEOUT
        if threading.current_thread() is threading.main_thread():
            # Already on the GTK main thread: run inline instead of deadlocking
            # against our own idle callback.
            return fn()
        job = _Job(fn, label, interruptible)
        GLib.idle_add(_run_job, job)
        deadline = time.monotonic() + timeout
        while not job.event.wait(0.02):
            if job.interruptible and getattr(self.window, "stop_requested", False):
                job.abandoned = True
                raise TimeoutException("Stopped by user while %s" % label)
            if time.monotonic() > deadline:
                job.abandoned = True
                raise TimeoutException("Timed out after %.0fs while %s" % (timeout, label))
        if job.error is not None:
            raise job.error
        return job.result
    def pump_main(self, seconds=0.2):
        """Iterate the GTK main loop for a moment.

        Polling loops (``WebDriverWait``-style) that run on the main thread
        have to keep the loop moving or page timers, loads and dialog signals
        never fire.  On the worker thread this is only a short pause: GTK and
        WebKit may be touched from the main loop alone.
        """
        if threading.current_thread() is not threading.main_thread():
            time.sleep(float(seconds))
            return
        ctx = self._main_context()
        deadline = time.monotonic() + max(0.0, float(seconds))
        while time.monotonic() < deadline:
            if getattr(self.window, "stop_requested", False):
                return
            if ctx.pending():
                ctx.iteration(False)
            else:
                time.sleep(0.005)
    def _js(self, body, label="JavaScript", timeout=None):
        return self._js_on(self._current_handle, body, label, timeout)
    def _js_async(self, body, label="async JavaScript", timeout=None,
                  args_json="[]", frame_path=None):
        return self._js_async_on(
            self._current_handle, body, label, timeout,
            args_json=args_json, frame_path=frame_path)
    def implicitly_wait(self, seconds):
        try:
            self._implicit_wait = float(seconds)
        except (TypeError, ValueError):
            self._implicit_wait = 0.0
    def set_page_load_timeout(self, seconds):
        self._page_load_timeout = seconds
    def _ensure_visible_main(self):
        pw = self.window
        detached = getattr(pw, "detached_browser_window", None)
        if detached is not None:
            try:
                detached.present()
            except Exception:
                pass
            return
        split = getattr(pw, "overlay_split_view", None)
        if split is not None:
            try:
                if not split.get_show_sidebar():
                    split.set_show_sidebar(True)
            except Exception:
                pass



class CookieHelpersMixin:

    @staticmethod
    def _cookie_matches_host(cookie, host):
        domain = str(cookie.get("domain") or "").lstrip(".").lower()
        host = str(host or "").lower()
        if not domain or not host:
            return False
        return host == domain or host.endswith("." + domain)
    def get_cookie(self, name):
        for cookie in self.get_cookies():
            if cookie.get("name") == name:
                return cookie
        return None
