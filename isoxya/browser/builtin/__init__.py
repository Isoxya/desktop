# -*- coding: utf-8 -*-
"""Built-in WebKitGTK WebDriver implementation."""

from isoxya.browser.builtin.common import (
    ALERT_TTL_S, DIALOG_GRACE_MS, DIALOG_MAX_HOLD_MS, HAS_WEBKIT,
    JOB_TIMEOUT, NAV_TIMEOUT, WebKit, _CLICK_SEQ, _CONTEXT_SEQ, _FLAG_KEYS,
    _HOVER_SEQ, _KEY_TABLE, _MOD_FLAGS, _MOD_PUA,
    DownloadException, FileUploadException, JavascriptException,
    LoadFailureException, UnsupportedFeatureException,
)
from isoxya.browser.builtin.dialogs import (
    BuiltinAlert, DialogBroker, _DialogRecord,
)
from isoxya.browser.builtin.downloads import BuiltinDownloadMixin
from isoxya.browser.builtin.driver import BuiltinBrowserDriver
from isoxya.browser.builtin.element import BuiltinElement, SwitchTo, _enc_arg
from isoxya.browser.builtin.factory import create_builtin_driver
from isoxya.browser.builtin.uploads import BuiltinUploadMixin
from isoxya.browser.builtin.jobs import _Job, _run_job
from isoxya.browser.builtin.script import (
    _decode, _wrap, javascript_to_python,
)

__all__ = [
    "ALERT_TTL_S", "BuiltinAlert", "BuiltinBrowserDriver", "BuiltinElement",
    "DIALOG_GRACE_MS", "DIALOG_MAX_HOLD_MS", "DialogBroker",
    "BuiltinDownloadMixin", "BuiltinUploadMixin", "DownloadException",
    "FileUploadException", "HAS_WEBKIT", "JOB_TIMEOUT", "JavascriptException",
    "LoadFailureException", "NAV_TIMEOUT", "SwitchTo",
    "UnsupportedFeatureException", "WebKit", "_CLICK_SEQ", "_CONTEXT_SEQ",
    "_DialogRecord", "_FLAG_KEYS", "_HOVER_SEQ", "_Job", "_KEY_TABLE",
    "_MOD_FLAGS", "_MOD_PUA", "_decode", "_enc_arg", "_run_job", "_wrap",
    "create_builtin_driver", "javascript_to_python",
]
