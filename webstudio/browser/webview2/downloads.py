# -*- coding: utf-8 -*-
"""Browser-managed downloads for WebView2 through CDP events."""

import os
import re
import shutil
import tempfile
import time

from webstudio.browser.compat import DownloadException, TimeoutException


_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._ ()-]+")


def _safe_filename(name):
    text = os.path.basename(str(name or "").replace("\\", "/")).strip()
    text = _UNSAFE_NAME.sub("_", text).strip(" .")
    return text or "download"


def _unique_path(directory, name):
    stem, suffix = os.path.splitext(_safe_filename(name))
    candidate = os.path.join(directory, stem + suffix)
    counter = 2
    while os.path.exists(candidate):
        candidate = os.path.join(directory, "%s (%d)%s" % (stem, counter, suffix))
        counter += 1
    return candidate


class WebView2DownloadMixin:

    def _download_state(self):
        state = getattr(self, "_downloads", None)
        if state is None:
            state = {
                "records": [],
                "sequence": 0,
                "directory": None,
                "temporary": None,
                "configured": {},
            }
            self._downloads = state
        return state

    def set_download_directory(self, path):
        state = self._download_state()
        state["directory"] = (
            os.path.abspath(os.path.expanduser(str(path))) if path else None
        )
        for host in list(getattr(self, "_views", {}).values()):
            try:
                self._configure_download_host(host)
            except Exception:
                pass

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

    def _configure_download_host(self, host):
        state = self._download_state()
        directory = self._download_directory_main()
        cdp = self._cdp(host)
        if state["configured"].get(id(host)) == (directory, cdp):
            return True
        configured = False
        try:
            cdp.call("Browser.setDownloadBehavior", {
                "behavior": "allow",
                "downloadPath": directory,
                "eventsEnabled": True,
            })
            configured = True
        except Exception:
            try:
                cdp.call("Page.setDownloadBehavior", {
                    "behavior": "allow",
                    "downloadPath": directory,
                })
                configured = True
            except Exception:
                configured = False
        if not configured:
            return False
        # Reconfiguring a tab for another directory must not leave the old
        # Browser/Page event handlers registered alongside the new ones.
        for subscription in getattr(
                host, "_ws_download_subscriptions", []) or []:
            try:
                subscription.close()
            except Exception:
                pass
        subscriptions = []
        for event_name in (
                "Browser.downloadWillBegin", "Browser.downloadProgress",
                "Page.downloadWillBegin", "Page.downloadProgress"):
            try:
                subscriptions.append(cdp.subscribe(
                    event_name,
                    lambda payload, name=event_name, h=host:
                    self._on_download_event(h, name, payload),
                ))
            except Exception:
                pass
        host._ws_download_subscriptions = subscriptions
        state["configured"][id(host)] = (directory, cdp)
        return True

    def _prepare_downloads(self, host):
        return self._configure_download_host(host)

    def _record_for_guid(self, guid):
        for record in self._download_state()["records"]:
            if record.get("guid") == guid:
                return record
        return None

    def _on_download_event(self, host, event_name, payload):
        payload = payload or {}
        guid = str(payload.get("guid") or "")
        if not guid:
            return
        state = self._download_state()
        record = self._record_for_guid(guid)
        if event_name.endswith("downloadWillBegin"):
            if record is not None:
                return
            directory = self._download_directory_main()
            name = _safe_filename(
                payload.get("suggestedFilename") or "download")
            state["sequence"] += 1
            record = {
                "id": state["sequence"],
                "guid": guid,
                "name": name,
                "path": _unique_path(directory, name),
                "url": str(payload.get("url") or ""),
                "mime": "",
                "status": "pending",
                "error": None,
                "size": 0,
                "claimed": False,
                "host": host,
            }
            state["records"].append(record)
            return

        if record is None:
            directory = self._download_directory_main()
            state["sequence"] += 1
            record = {
                "id": state["sequence"],
                "guid": guid,
                "name": "download",
                "path": _unique_path(directory, "download"),
                "url": "",
                "mime": "",
                "status": "pending",
                "error": None,
                "size": 0,
                "claimed": False,
                "host": host,
            }
            state["records"].append(record)

        try:
            record["size"] = int(payload.get("receivedBytes") or 0)
        except (TypeError, ValueError):
            pass
        status = str(payload.get("state") or "")
        if status == "completed":
            path = self._resolve_completed_path(record, payload)
            record["path"] = path
            record["name"] = _safe_filename(
                os.path.basename(path) or record.get("name") or "download")
            record["status"] = "finished"
            try:
                record["size"] = os.path.getsize(path)
            except OSError:
                pass
        elif status == "canceled":
            record["status"] = "failed"
            record["error"] = "The browser download was cancelled."

    def _resolve_completed_path(self, record, payload):
        candidates = []
        file_path = payload.get("filePath")
        if file_path:
            candidates.append(str(file_path))
        candidates.append(str(record.get("path") or ""))
        for candidate in candidates:
            if candidate and os.path.isfile(candidate):
                return candidate
        directory = self._download_directory_main()
        wanted = str(record.get("name") or "").lower()
        try:
            files = [
                entry.path for entry in os.scandir(directory)
                if entry.is_file() and not entry.name.endswith(".crdownload")
            ]
        except OSError:
            files = []
        if not files:
            return str(record.get("path") or "")
        matching = [
            path for path in files
            if os.path.basename(path).lower() == wanted
            or os.path.basename(path).lower().startswith(
                os.path.splitext(wanted)[0])
        ]
        pool = matching or files
        return max(pool, key=lambda path: os.path.getmtime(path))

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
        return [
            self._public_download(record)
            for record in self._download_state()["records"]
        ]

    def _find_download(self, target):
        records = self._download_state()["records"]
        wanted = target.get("id") if isinstance(target, dict) else target
        for record in records:
            if record is target:
                return record
            try:
                if int(wanted) == int(record.get("id")):
                    return record
            except (TypeError, ValueError):
                continue
        return None

    def wait_for_download(self, timeout=60.0):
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
        record = self._find_download(target)
        if record is None:
            raise DownloadException(
                "That download is not managed by this browser.")
        if record.get("status") == "failed":
            raise DownloadException(
                record.get("error") or "The browser download failed.")
        if record.get("status") != "finished":
            raise DownloadException(
                "The browser download has not finished yet.")
        source = record.get("path")
        if not source or not os.path.isfile(source):
            raise DownloadException(
                "The downloaded file is no longer available (%s)." % source)
        destination = os.path.abspath(os.path.expanduser(str(destination)))
        if os.path.isdir(destination):
            destination = os.path.join(destination, record["name"])
        parent = os.path.dirname(destination)
        if parent:
            os.makedirs(parent, exist_ok=True)
        if os.path.realpath(source) != os.path.realpath(destination):
            shutil.copy2(source, destination)
        return destination

    def consume_download(self, target):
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
        state = getattr(self, "_downloads", None)
        if not state:
            return
        for host in list(getattr(self, "_views", {}).values()):
            for subscription in getattr(
                    host, "_ws_download_subscriptions", []) or []:
                try:
                    subscription.close()
                except Exception:
                    pass
            host._ws_download_subscriptions = []
        state["configured"].clear()

    def cancel_downloads(self):
        state = self._download_state()
        for record in state["records"]:
            if record.get("status") != "pending":
                continue
            host = record.get("host")
            guid = record.get("guid")
            if host is not None and guid:
                try:
                    cdp = host.cdp
                except Exception:
                    cdp = None
                if cdp is not None:
                    for method in ("Browser.cancelDownload",
                                   "Page.cancelDownload"):
                        try:
                            cdp.call(method, {"guid": guid})
                            break
                        except Exception:
                            continue
            record["status"] = "failed"
            record["error"] = "The download was cancelled."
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


__all__ = ["WebView2DownloadMixin"]
