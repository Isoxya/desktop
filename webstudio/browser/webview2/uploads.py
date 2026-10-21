# -*- coding: utf-8 -*-
"""File-input uploads for the WebView2 CDP driver."""

import os

from webstudio.browser.builtin.script import _JS_HELPERS
from webstudio.browser.compat import FileUploadException


class WebView2UploadMixin:

    def _element_object_id(self, host, element):
        cdp = self._cdp(host)
        # Runtime.evaluate does not share WebKit's page-side helper scope, so
        # include the token helpers in this expression before resolving the
        # element to a CDP object id.
        expression = (
            "(function() {\n%s\nreturn wsGet(%s);\n})()"
            % (_JS_HELPERS, element._token_json())
        )
        params = {
            "expression": expression,
            "returnByValue": False,
            "objectGroup": "webstudio-upload",
        }
        try:
            result = cdp.call("Runtime.evaluate", params)
        except Exception as exc:
            raise FileUploadException(
                "The file input could not be resolved: %s" % (exc,)) from exc
        details = result.get("exceptionDetails")
        if details:
            message = details.get("text") or "Element is no longer available"
            exception = details.get("exception") or {}
            raise FileUploadException(
                str(exception.get("description") or message))
        remote = result.get("result") or {}
        object_id = remote.get("objectId")
        if not object_id:
            raise FileUploadException(
                "The file input could not be resolved to a DOM node.")
        return object_id

    def upload_file(self, element, path):
        """Select one local file for a page ``<input type=file>``."""
        element = self._as_element(element)
        file_path = os.path.realpath(os.path.expanduser(str(path or "")))
        if not file_path or not os.path.isfile(file_path):
            raise FileUploadException(
                "The upload file does not exist: %s" % (path,))
        if not os.access(file_path, os.R_OK):
            raise FileUploadException(
                "The upload file is not readable: %s" % (file_path,))

        def job():
            _handle, host = self._view_main(element._handle, missing="stale")
            cdp = self._cdp(host)
            object_id = self._element_object_id(host, element)
            try:
                try:
                    cdp.call("DOM.setFileInputFiles", {
                        "files": [file_path],
                        "objectId": object_id,
                    })
                except Exception as exc:
                    raise FileUploadException(
                        "The browser could not select the upload file: %s"
                        % (exc,)) from exc
            finally:
                try:
                    cdp.call("Runtime.releaseObject", {
                        "objectId": object_id,
                    })
                except Exception:
                    pass
            try:
                count = self._js_on(
                    element._handle,
                    "var el = wsGet(%s);\n"
                    "return {ok: el.files ? el.files.length : 0};"
                    % element._token_json(),
                    "verify upload",
                )
            except Exception as exc:
                raise FileUploadException(
                    "Could not verify the selected upload file: %s"
                    % (exc,)) from exc
            if not count:
                raise FileUploadException(
                    "WebView2 did not attach the selected file to the input.")
            return True

        return self._submit(job, "upload file")


__all__ = ["WebView2UploadMixin"]
