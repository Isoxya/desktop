# -*- coding: utf-8 -*-
"""File-input uploads for the embedded browser.

The page still owns the file input.  WebKit emits ``run-file-chooser`` when
the input is clicked; while an automation upload is pending, the handler
selects the one approved path instead of opening a dialog.  Outside an
automation upload the signal falls through, so a person can use the normal
file picker in the embedded browser.
"""

import os
import time

from webstudio.browser.builtin.common import (
    FileUploadException, JOB_TIMEOUT,
)
from webstudio.browser.builtin.script import _wrap


class BuiltinUploadMixin:

    def _install_file_chooser(self, view):
        """Intercept file choosers for automation uploads on one view."""
        if getattr(view, "_ws_file_chooser_handler", None) is not None:
            return

        def _on_file_chooser(_view, request):
            pending = getattr(view, "_ws_upload_pending", None)
            if pending is None:
                # A manual browser upload must keep its normal GTK dialog.
                return False
            try:
                path = pending.get("path")
                if not path or not os.path.isfile(path):
                    raise FileUploadException(
                        "The upload file is no longer available: %s" % (path,))
                request.select_files([path])
                pending["selected"] = True
            except Exception as exc:
                pending["error"] = exc
                try:
                    request.cancel()
                except Exception:
                    pass
            finally:
                pending["done"] = True
            return True

        handler = view.connect("run-file-chooser", _on_file_chooser)
        view._ws_file_chooser_handler = handler

    def upload_file(self, element, path):
        """Select one local file for a page ``<input type=file>``.

        ``path`` must already have been resolved by the caller to an approved
        run or project asset.  The driver never accepts a path from the page.
        """
        element = self._as_element(element)
        file_path = os.path.realpath(os.path.expanduser(str(path or "")))
        if not file_path or not os.path.isfile(file_path):
            raise FileUploadException(
                "The upload file does not exist: %s" % (path,))
        if not os.access(file_path, os.R_OK):
            raise FileUploadException(
                "The upload file is not readable: %s" % (file_path,))

        def job():
            _handle, view = self._view_main(element._handle, missing="stale")
            self._install_file_chooser(view)
            pending = {
                "path": file_path,
                "selected": False,
                "error": None,
                "done": False,
            }
            view._ws_upload_pending = pending
            body = (
                "var el = wsGet(%s);\n"
                "if (!wsIsFile(el))\n"
                "  wsErr('fileUpload', 'Element is not a file input.');\n"
                "if (!wsEnabled(el))\n"
                "  wsErr('fileUpload', 'The file input is disabled.');\n"
                "el.click();\n"
                "return {ok: true};"
            ) % element._token_json()
            try:
                self._run_on(view, _wrap(body), None, "upload file")
                if not pending.get("done"):
                    self._pump(
                        pending, ("done",), min(JOB_TIMEOUT, 15.0),
                        "upload file")
            finally:
                if getattr(view, "_ws_upload_pending", None) is pending:
                    view._ws_upload_pending = None
            if pending.get("error") is not None:
                exc = pending["error"]
                raise FileUploadException(
                    "The browser could not select the upload file: %s" % (exc,))
            if not pending.get("selected"):
                raise FileUploadException(
                    "The page did not open a file chooser for this input.")
            # WebKit applies the selected file after the chooser handler
            # returns.  Wait for the input to receive it so the next action
            # cannot race the browser's asynchronous file assignment.
            check = (
                "var el = wsGet(%s);\n"
                "return {ok: el.files ? el.files.length : 0};"
            ) % element._token_json()
            deadline = time.monotonic() + min(JOB_TIMEOUT, 10.0)
            while True:
                try:
                    count = self._run_on(
                        view, _wrap(check), 2.0, "verify upload")
                except Exception:
                    count = 0
                if count:
                    return True
                if time.monotonic() >= deadline:
                    raise FileUploadException(
                        "WebKit did not attach the selected file to the input.")
                self.pump_main(0.02)

        return self._submit(job, "upload file")
