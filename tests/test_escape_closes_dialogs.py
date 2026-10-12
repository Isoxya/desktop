# -*- coding: utf-8 -*-
"""Every dialog window must close on Escape, like a GNOME dialog does."""

import re
import unittest

from tests.support import REPO_ROOT

PACKAGE = REPO_ROOT / "webstudio"

# Windows that are meant to stay open when Esc is pressed: the import
# progress window cannot be dismissed, the detached panels hand Esc to the
# web page or panel inside them, and the tour owns Esc while it is showing.
NOT_DIALOGS = {
    "webstudio/projects/ui/import_project.py",
    "webstudio/ui/shell/sidebar.py",
    "webstudio/browser/headless.py",
    "webstudio/ui/onboarding.py",
}

CLASS_RE = re.compile(r"^class (\w+)\((?:Adw\.Window|Gtk\.Window)\b", re.M)
MODAL_RE = re.compile(
    r"^(\s+)(\w+) = Adw\.Window\(transient_for=.*modal=True\)\s*$", re.M)


class EscapeClosesDialogsTest(unittest.TestCase):
    def sources(self):
        for path in sorted(PACKAGE.rglob("*.py")):
            relative = path.relative_to(REPO_ROOT).as_posix()
            if relative in NOT_DIALOGS:
                continue
            yield relative, path.read_text(encoding="utf-8")

    def test_the_scan_finds_the_dialogs(self):
        classes = sum(len(CLASS_RE.findall(source))
                      for _path, source in self.sources())
        spots = sum(len(MODAL_RE.findall(source))
                    for _path, source in self.sources())
        self.assertGreaterEqual(classes, 10)
        self.assertGreaterEqual(spots, 5)

    def test_every_window_class_closes_on_escape(self):
        missing = []
        for relative, source in self.sources():
            for match in CLASS_RE.finditer(source):
                body = source[match.end():]
                nxt = re.search(r"^class ", body, re.M)
                body = body[:nxt.start()] if nxt else body
                if "close_on_escape(" not in body:
                    missing.append(f"{relative}: {match.group(1)}")
        self.assertEqual(missing, [])

    def test_every_modal_window_made_on_the_spot_closes_on_escape(self):
        missing = []
        for relative, source in self.sources():
            for match in MODAL_RE.finditer(source):
                name = match.group(2)
                following = source[match.end():].lstrip("\n").split("\n", 1)[0]
                if following.strip() != f"close_on_escape({name})":
                    missing.append(f"{relative}: {name}")
        self.assertEqual(missing, [])

    def test_the_helper_exists_and_leaves_inner_widgets_first(self):
        source = (PACKAGE / "ui" / "key_handling.py").read_text(
            encoding="utf-8")
        self.assertIn("def close_on_escape(window, guard=None)", source)
        # Bubble phase: a drop-down or search field keeps its own Escape.
        helper = source[source.index("def close_on_escape"):]
        self.assertNotIn("PropagationPhase.CAPTURE", helper)


if __name__ == "__main__":
    unittest.main()
