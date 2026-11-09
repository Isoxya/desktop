# -*- coding: utf-8 -*-
"""GTK smoke test, run only where a working GTK/WebKit stack exists.

Set ``WEBSTUDIO_GTK_TESTS=1`` in the Flatpak SDK (or on a desktop session) to
turn the skip into a real launch-import check.
"""

import os
import subprocess
import sys
import unittest

from tests.support import REPO_ROOT
from webstudio.icon_names import APP_ID


@unittest.skipUnless(
    os.environ.get("WEBSTUDIO_GTK_TESTS") == "1",
    "set WEBSTUDIO_GTK_TESTS=1 where GTK 4 and libadwaita are installed",
)
class GtkSmokeTest(unittest.TestCase):
    def _run(self, code):
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(REPO_ROOT)
        return subprocess.run(
            [sys.executable, "-c", code],
            cwd=REPO_ROOT, env=environment, capture_output=True, text=True,
            timeout=120,
        )

    def test_the_application_module_imports(self):
        result = self._run("import webstudio.main")
        self.assertEqual(result.returncode, 0,
                         result.stdout + result.stderr)

    def test_the_application_uses_its_id_as_the_program_name(self):
        # WebKit uses the program name as the Flatpak app id for its sandboxed
        # web processes.  A mismatch makes Flatpak reject the accessibility
        # name and kills the first browser tab.
        result = self._run(
            "import webstudio.main; from gi.repository import GLib; "
            "print(GLib.get_prgname())")
        self.assertEqual(result.returncode, 0,
                         result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), APP_ID)


if __name__ == "__main__":
    unittest.main()
