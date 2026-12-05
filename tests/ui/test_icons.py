# -*- coding: utf-8 -*-
"""The app's icon names are centralised and their SVGs ship with it."""

import re
import unittest

from tests.support import REPO_ROOT
from isoxya.ui import icons

RAW_ICON = re.compile(r"""(['"])([a-z0-9-]+-symbolic)\1""")


class BundledIconTest(unittest.TestCase):
    def test_every_app_icon_is_bundled_and_every_bundled_icon_is_named(self):
        files = {
            path.stem
            for path in icons.BUNDLED_ICON_DIR.rglob("*.svg")
            if path.stem.endswith(icons.ICON_SUFFIX)
        }
        named = {
            value
            for value in vars(icons.Icon).values()
            if isinstance(value, str) and value.endswith(icons.ICON_SUFFIX)
        }
        self.assertTrue(named)
        self.assertEqual(named - files, set())
        self.assertEqual(files - named, set())

    def test_app_settings_and_project_settings_use_distinct_glyphs(self):
        self.assertNotEqual(
            icons.Icon.APP_SETTINGS, icons.Icon.SETTINGS)

    def test_project_settings_use_the_cog_glyph(self):
        self.assertEqual(
            icons.Icon.APP_SETTINGS, "preferences-system-symbolic")
        self.assertEqual(
            icons.Icon.SETTINGS, "cogged-wheel-big-symbolic")

    def test_feature_glyphs(self):
        expected = {
            "AI": "ai-slop-symbolic",
            "GRAPH": "api-symbolic",
            "GRAPH_MOVE": "hand-simplified-symbolic",
            "GRAPH_SELECT": "tab-icon-missing-symbolic",
            "GRAPH_ARRANGE": "magic-wand-symbolic",
            "PROFILE_MANAGER": "person-symbolic",
            "PROJECTS": "folder-open-symbolic",
            "SUBFLOWS": "branch-arrow-symbolic",
            "RUN": "rocket-symbolic",
            "VARIABLES": "lang-variable-symbolic",
            "DETACH": "windows-symbolic",
            "DETACHED": "caps-lock-symbolic",
            "ACTIONS": "camera-flash-symbolic",
            "JOURNAL": "list-symbolic",
            "HISTORY": "org.gnome.Settings-secure-shell-symbolic",
            "CODE": "code-symbolic",
            "GLOBE": "globe-symbolic",
            "CROSSHAIR": "crosshair-symbolic",
        }
        for name, value in expected.items():
            self.assertEqual(getattr(icons.Icon, name), value, name)

    def test_the_brand_icon_is_bundled(self):
        path = (
            icons.BUNDLED_ICON_DIR
            / "scalable"
            / "apps"
            / f"{icons.BRAND_ICON}.svg"
        )
        self.assertTrue(path.is_file(), path)

    def test_only_the_icon_module_spells_icon_names(self):
        offenders = []
        for path in (REPO_ROOT / "isoxya").rglob("*.py"):
            if path == REPO_ROOT / "isoxya" / "icon_names.py":
                continue
            for number, line in enumerate(
                    path.read_text(encoding="utf-8").splitlines(), 1):
                if RAW_ICON.search(line):
                    offenders.append(f"{path.relative_to(REPO_ROOT)}:{number}")
        self.assertEqual(offenders, [])

    def test_theme_uses_the_bundled_app_theme_and_adwaita_fallback(self):
        text = (icons.BUNDLED_ICON_DIR / "index.theme").read_text(
            encoding="utf-8")
        self.assertIn(f"Name={icons.THEME_NAME}", text)
        self.assertIn("Inherits=Adwaita", text)
        for directory in re.findall(r"^\[([^]]+)\]$", text, re.MULTILINE):
            if directory == "Icon Theme":
                continue
            self.assertTrue((icons.BUNDLED_ICON_DIR / directory).is_dir())

    def test_the_icon_licenses_ship_with_the_svgs(self):
        for name in (
                "COPYING", "COPYING_LGPL", "COPYING_CCBYSA3",
                "COPYING_LGPL2.1", "COPYING_GPL2", "NOTICE"):
            self.assertTrue((icons.BUNDLED_ICON_DIR / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
