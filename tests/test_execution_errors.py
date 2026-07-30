# -*- coding: utf-8 -*-
"""Structured action errors keep the details Catch blocks rely on."""

import unittest

from webstudio.actions.runtime.execution.errors import (
    ActionError, as_action_error, error_code, matches_error_filter,
)
from webstudio.browser import compat


class ActionErrorTest(unittest.TestCase):
    def test_a_builtin_exception_keeps_action_and_cause(self):
        cause = IndexError("bad index")
        error = as_action_error(
            cause, {"name": "Get_Item", "id": "act-1"}, 3)
        self.assertIsInstance(error, ActionError)
        self.assertEqual(error.code, "index_out_of_range")
        self.assertEqual(error.message, "bad index")
        self.assertEqual(error.action_id, "act-1")
        self.assertEqual(error.action_name, "Get_Item")
        self.assertEqual(error.details["action"], "Get_Item")
        self.assertEqual(error.details["action_id"], "act-1")
        self.assertEqual(error.details["index"], 3)
        self.assertIs(error.cause, cause)
        self.assertIs(error.__cause__, cause)

    def test_an_existing_action_error_is_not_wrapped_again(self):
        error = ActionError("already structured", code="http_status")
        self.assertIs(as_action_error(error), error)

    def test_unknown_exceptions_get_a_stable_default_code(self):
        error = as_action_error(Exception("plain"))
        self.assertEqual(error.code, "action_error")
        self.assertFalse(error.retryable)

    def test_builtin_browser_failures_have_specific_codes(self):
        cases = (
            (compat.JavascriptException("bad script"), "javascript_error"),
            (compat.LoadFailureException("offline"), "load_failed"),
            (compat.InvalidSelectorException("bad xpath"), "invalid_selector"),
            (compat.NoSuchFrameException("gone"), "no_such_frame"),
            (compat.NoSuchWindowException("gone"), "no_such_window"),
            (compat.NoAlertPresentException("none"), "no_alert"),
            (compat.UnexpectedTagNameException("not a select"), "unexpected_tag"),
            (compat.FileUploadException("blocked"), "file_upload_blocked"),
            (compat.DownloadException("failed"), "download_failed"),
            (compat.UnsupportedFeatureException("missing"), "unsupported_feature"),
            (compat.StaleElementReferenceException("old"), "stale_element"),
        )
        for exc, expected in cases:
            with self.subTest(exc=type(exc).__name__):
                self.assertEqual(error_code(exc), expected)
                self.assertEqual(as_action_error(exc).code, expected)

    def test_load_failures_are_retryable(self):
        error = as_action_error(compat.LoadFailureException("offline"))
        self.assertTrue(error.retryable)


class ErrorFilterTest(unittest.TestCase):
    def test_empty_filters_match_everything(self):
        error = ActionError("boom", code="timeout")
        self.assertTrue(matches_error_filter(error))
        self.assertTrue(matches_error_filter(error, "", ""))

    def test_code_patterns_are_comma_separated_globs(self):
        error = ActionError("boom", code="http_status")
        self.assertTrue(matches_error_filter(error, "timeout, http_*"))
        self.assertFalse(matches_error_filter(error, "timeout"))

    def test_message_pattern_is_a_regular_expression(self):
        error = ActionError("Element was not clickable")
        self.assertTrue(matches_error_filter(error, "", "click"))
        self.assertFalse(matches_error_filter(error, "", "timeout"))

    def test_an_invalid_message_pattern_is_reported(self):
        error = ActionError("boom")
        with self.assertRaises(ValueError):
            matches_error_filter(error, "", "[")


if __name__ == "__main__":
    unittest.main()
