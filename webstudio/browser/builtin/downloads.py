# -*- coding: utf-8 -*-
"""Browser-managed downloads for the embedded WebKit browser.

WebKit emits ``download-started`` on the :class:`WebKit.NetworkSession` that
owns the page.  The handler here gives each download a staging path and keeps
enough metadata for the action layer to wait for it, copy it into the run's
virtual filesystem, and report what happened.
"""

import os
import re
import shutil
import tempfile
import time
import urllib.parse

from webstudio.browser.builtin.common import (
    DownloadException, TimeoutException,
)

_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._ ()-]+")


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


class BuiltinDownloadMixin:

    def _download_state(self):
        state = getattr(self, "_ws_downloads", None)
        if state is None:
            state = {
                "records": [],
                "sequence": 0,
                "sessions": {},
                "directory": None,
                "temporary": None,
            }
            self._ws_downloads = state
        return state

    def set_download_directory(self, path):
        """Set the staging directory used by future browser downloads.

        The action layer points this at a run-scoped ``__downloads__`` folder
        so a page can never choose an arbitrary local destination.  If it is
        never set, the driver creates a private temporary directory.
        """
        state = self._download_state()
        state["directory"] = os.path.abspath(
            os.path.expanduser(str(path))) if path else None

    def _download_directory_main(self):
        state = self._download_state()
        directory = state.get("directory")
        if not directory:
            directory = state.get("temporary")
            if not directory:
                directory = tempfile.mkdtemp(prefix="webstudio-downloads-")
                state["temporary"] = directory
            state["directory"] = directory
        os.makedirs(directory, exist_ok=True)
        return directory

    def _hook_downloads(self, view):
        """Connect the profile's network session to this driver once."""
        try:
            session = view.get_network_session()
        except Exception:
            return
        if session is None:
            return
        state = self._download_state()
        key = id(session)
        if key in state["sessions"]:
            return
        try:
            session.connect("download-started", self._on_download_started)
        except Exception:
            return
        # Keep a reference so the id cannot be reused while the connection is
        # alive, and so the session is not garbage-collected first.
        state["sessions"][key] = session

    def _on_download_started(self, _session, download):
        # WebKit's default NetworkSession is process-wide.  Older drivers in
        # the same process may still have their handler connected even after
        # their browser panel was closed, so only the driver that owns the
        # initiating view may claim the transfer.
        try:
            owner = download.get_web_view()
        except Exception:
            owner = None
        if owner is not None and not any(
                view is owner for view in getattr(self, "_views", {}).values()):
            return None
        state = self._download_state()
        directory = self._download_directory_main()
        name = "download"
        url = ""
        mime = ""
        try:
            response = download.get_response()
            if response is not None:
                name = response.get_suggested_filename() or name
                mime = response.get_mime_type() or ""
                # WebKit does not always derive the name from
                # Content-Disposition, so read it directly as a fallback.
                headers = response.get_http_headers()
                if headers is not None:
                    try:
                        _ok, _disposition, params = (
                            headers.get_content_disposition())
                        name = (params or {}).get("filename") or name
                    except Exception:
                        pass
                if name == "download":
                    uri = response.get_uri() or ""
                    name = os.path.basename(
                        urllib.parse.urlparse(uri).path) or name
        except Exception:
            pass
        try:
            request = download.get_request()
            if request is not None:
                url = request.get_uri() or ""
        except Exception:
            pass
        path = _unique_path(directory, name)
        state["sequence"] += 1
        record = {
            "id": state["sequence"],
            "name": _safe_filename(name),
            "path": path,
            "url": str(url),
            "mime": str(mime),
            "status": "pending",
            "error": None,
            "size": 0,
            "claimed": False,
            "download": download,
        }
        try:
            download.set_allow_overwrite(True)
            download.set_destination(path)
        except Exception as exc:
            record["status"] = "failed"
            record["error"] = "Could not choose a download destination: %s" % (
                getattr(exc, "message", exc),)
        state["records"].append(record)
        try:
            download.connect("decide-destination", self._on_download_decide)
            download.connect("finished", self._on_download_finished)
            download.connect("failed", self._on_download_failed)
        except Exception:
            pass
        return True

    def _on_download_decide(self, download, suggested_filename=None, *_args):
        """Route the transfer to WebKit's suggested filename.

        ``download-started`` is emitted before WebKit has a response, so the
        filename from Content-Disposition is not available there.  The
        ``decide-destination`` signal arrives before data is written.  The
        original staging path is kept as a fallback in case WebKit has already
        opened it when the destination changes.
        """
        record = None
        for candidate in self._download_state()["records"]:
            if candidate.get("download") is download:
                record = candidate
                break
        if record is None:
            return True
        name = _safe_filename(suggested_filename or record.get("name"))
        old_path = record.get("path")
        try:
            response = download.get_response()
            if response is not None:
                record["mime"] = response.get_mime_type() or record.get("mime")
        except Exception:
            pass
        if name:
            if record.get("status") == "finished":
                # The transfer can finish before this signal is dispatched.
                # Rename the completed file instead of changing a destination
                # that is no longer being written.
                if old_path and os.path.isfile(old_path) \
                        and _safe_filename(os.path.basename(old_path)) != name:
                    target = _unique_path(os.path.dirname(old_path), name)
                    try:
                        os.replace(old_path, target)
                        record["path"] = target
                    except OSError:
                        pass
                record["name"] = name
                record["desired_name"] = name
                return True
            directory = os.path.dirname(old_path or "")
            path = _unique_path(directory, name)
            try:
                download.set_destination(path)
            except Exception:
                return True
            record.setdefault("staging_path", old_path)
            record["name"] = name
            record["desired_name"] = name
            record["path"] = path
        return True

    def _on_download_finished(self, download, *_args):
        for record in self._download_state()["records"]:
            if record.get("download") is not download:
                continue
            if record.get("status") != "pending":
                return
            candidates = []
            try:
                candidates.append(download.get_destination() or "")
            except Exception:
                pass
            candidates.append(record.get("path", ""))
            candidates.append(record.get("staging_path", ""))
            actual = ""
            for candidate in candidates:
                if candidate and os.path.isfile(candidate):
                    if not actual or os.path.getsize(candidate) > os.path.getsize(actual):
                        actual = candidate
            desired = record.get("desired_name") or record.get("name")
            path = actual
            if actual and desired:
                if _safe_filename(os.path.basename(actual)) != desired:
                    target = _unique_path(
                        os.path.dirname(actual), desired)
                    try:
                        os.replace(actual, target)
                        path = target
                    except OSError:
                        path = actual
            record["path"] = path
            record["name"] = _safe_filename(
                os.path.basename(path) or desired or "download")
            record["status"] = "finished"
            try:
                record["size"] = os.path.getsize(path)
            except OSError:
                record["size"] = 0
            return

    def _on_download_failed(self, download, error=None, *_args):
        for record in self._download_state()["records"]:
            if record.get("download") is not download:
                continue
            record["status"] = "failed"
            record["error"] = str(
                getattr(error, "message", error) or "The browser download failed.")
            return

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

    def downloads(self):
        """Metadata for downloads seen by this driver, without GObject values."""
        return [self._public_download(record)
                for record in self._download_state()["records"]]

    def _find_download(self, target):
        records = self._download_state()["records"]
        if isinstance(target, dict):
            wanted = target.get("id")
        else:
            wanted = target
        for record in records:
            if record.get("download") is target:
                return record
            try:
                if int(wanted) == int(record.get("id")):
                    return record
            except (TypeError, ValueError):
                continue
        return None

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

    def save_download(self, target, destination):
        """Copy a finished download to ``destination`` (a real path)."""
        record = self._find_download(target)
        if record is None:
            raise DownloadException("That download is not managed by this browser.")
        if record.get("status") == "failed":
            raise DownloadException(
                record.get("error") or "The browser download failed.")
        if record.get("status") != "finished":
            raise DownloadException("The browser download has not finished yet.")
        source = record.get("path")
        if not source or not os.path.isfile(source):
            raise DownloadException(
                "The downloaded file is no longer available (%s)." % source)
        destination = os.path.abspath(os.path.expanduser(str(destination)))
        if os.path.isdir(destination):
            destination = os.path.join(destination, record["name"])
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        if os.path.realpath(source) != os.path.realpath(destination):
            shutil.copy2(source, destination)
        return destination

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

    def _unhook_downloads(self):
        """Disconnect this driver from shared network sessions."""
        state = getattr(self, "_ws_downloads", None)
        if not state:
            return
        for session in list(state.get("sessions", {}).values()):
            try:
                session.disconnect_by_func(self._on_download_started)
            except Exception:
                pass
        state["sessions"].clear()

    def cancel_downloads(self):
        """Cancel pending transfers and remove their staging files."""
        state = self._download_state()
        for record in state["records"]:
            if record.get("status") != "pending":
                continue
            download = record.get("download")
            try:
                download.cancel()
            except Exception:
                pass
            record["status"] = "cancelled"
        self._cleanup_download_files()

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
