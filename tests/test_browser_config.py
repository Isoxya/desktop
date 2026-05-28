# -*- coding: utf-8 -*-
"""Browser identity is shared without importing the WebKit driver."""

import unittest

from tests.support import PACKAGE_ROOT, imported_modules, imports_prefix
from webstudio.browser.config import (
    BROWSER_LABEL, BROWSER_NAME, BROWSER_TYPE, BUILTIN_TOKEN, is_builtin_config,
)


class BrowserConfigTest(unittest.TestCase):
    def test_builtin_config_recognizes_both_spellings(self):
        self.assertTrue(is_builtin_config({"browser_type": "builtin"}))
        self.assertTrue(is_builtin_config({"browser": "Builtin"}))
        self.assertFalse(is_builtin_config({"browser": "Chrome"}))
        self.assertFalse(is_builtin_config(None))

    def test_constants_are_the_public_identity(self):
        self.assertEqual(BROWSER_NAME, "Builtin")
        self.assertEqual(BROWSER_TYPE, "builtin")
        self.assertEqual(BROWSER_LABEL, "Built-in Browser")
        self.assertEqual(BUILTIN_TOKEN, "webstudio")

    def test_profile_library_does_not_import_the_webkit_driver(self):
        names = set()
        for path in sorted((PACKAGE_ROOT / "browser" / "profiles").glob("*.py")):
            names |= imported_modules(path)
        self.assertFalse(
            imports_prefix(names, "webstudio.browser.builtin"),
            "browser/profiles/ must use browser/config.py, not builtin.py")


if __name__ == "__main__":
    unittest.main()
