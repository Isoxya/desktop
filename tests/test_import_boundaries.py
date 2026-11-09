# -*- coding: utf-8 -*-
"""Import boundaries keep the domain testable without GTK.

The rules are checked from the source tree (no imports, so a broken GTK stack
cannot hide a violation) and by importing the headless domain in a subprocess
where ``gi`` is unavailable.
"""

import ast
import os
import subprocess
import sys
import unittest

from tests.support import (
    ACTION_BROWSER_ALLOWED, REPO_ROOT, UI_IMPORT_ROOTS, imported_modules,
    imports_prefix, is_gtk_allowed, module_level_imports, python_files,
    relative_path,
)


class ImportBoundaryTest(unittest.TestCase):
    def test_gtk_is_confined_to_ui_files(self):
        violations = []
        for path in python_files():
            names = imported_modules(path)
            if imports_prefix(names, "gi") and not is_gtk_allowed(
                    relative_path(path)):
                violations.append(f"{relative_path(path)} imports gi")
        self.assertEqual(violations, [], "\n".join(violations))

    def test_domain_modules_do_not_import_ui(self):
        violations = []
        for path in python_files():
            source = relative_path(path)
            if is_gtk_allowed(source):
                continue
            names = imported_modules(path)
            for root in UI_IMPORT_ROOTS:
                if imports_prefix(names, root):
                    violations.append(f"{source} imports {root}")
        self.assertEqual(violations, [], "\n".join(violations))

    def test_action_modules_do_not_import_browser_or_ai_at_import_time(self):
        violations = []
        for path in python_files():
            source = relative_path(path)
            if not source.startswith("isoxya/actions/"):
                continue
            if source.startswith("isoxya/actions/runtime/"):
                # The runtime is allowed to drive Selenium/WebKit; the action
                # modules themselves stay free of those imports.
                continue
            if is_gtk_allowed(source) or source in ACTION_BROWSER_ALLOWED:
                continue
            names = module_level_imports(path)
            for root in ("isoxya.browser", "isoxya.ai"):
                if imports_prefix(names, root):
                    violations.append(f"{source} imports {root}")
        self.assertEqual(violations, [], "\n".join(violations))


class HelperImportTest(unittest.TestCase):
    def test_dialog_helpers_imports_name_real_helpers(self):
        helper = REPO_ROOT / "isoxya" / "ui" / "dialog_helpers.py"
        tree = ast.parse(helper.read_text(encoding="utf-8"))
        defined = set()
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                defined.add(node.name)
            elif isinstance(node, ast.Assign):
                defined.update(
                    target.id for target in node.targets
                    if isinstance(target, ast.Name))
            elif isinstance(node, ast.AnnAssign) \
                    and isinstance(node.target, ast.Name):
                defined.add(node.target.id)

        missing = []
        for path in python_files():
            if path == helper:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.ImportFrom) \
                        or node.module != "isoxya.ui.dialog_helpers":
                    continue
                for alias in node.names:
                    if alias.name != "*" and alias.name not in defined:
                        missing.append(
                            f"{relative_path(path)}:{node.lineno} imports "
                            f"missing helper {alias.name}")
        self.assertEqual(missing, [], "\n".join(missing))


class HeadlessImportTest(unittest.TestCase):
    MODULES = (
        "isoxya",
        "isoxya.actions",
        "isoxya.actions.constants",
        "isoxya.actions.registry",
        "isoxya.actions.spec",
        "isoxya.actions.core_actions",
        "isoxya.actions.runtime.interpreter",
        "isoxya.actions.runtime.values",
        "isoxya.actions.runtime.conditions",
        "isoxya.actions.runtime.files",
        "isoxya.actions.runtime.vfs",
        "isoxya.actions.runtime.support",
        "isoxya.actions.runtime.process",
        "isoxya.actions.runtime.python_safety",
        "isoxya.variables",
        "isoxya.variables.containers",
        "isoxya.variables.names",
        "isoxya.variables.paging",
        "isoxya.variables.references",
        "isoxya.variables.tree",
        "isoxya.variables.types",
        "isoxya.project",
        "isoxya.project.chat_archive",
        "isoxya.project.persistence",
        "isoxya.app.application_state",
        "isoxya.app.events",
        "isoxya.app.paths",
        "isoxya.app.reset",
        "isoxya.app.timestamps",
        "isoxya.app.shortcut_registry",
        "isoxya.app.workers",
        "isoxya.secrets",
        "isoxya.secrets.env",
        "isoxya.secrets.libsecret",
        "isoxya.secrets.memory",
        "isoxya.secrets.redaction",
        "isoxya.secrets.store",
        "isoxya.secrets.values",
        "isoxya.settings.defaults",
        "isoxya.settings.storage",
        "isoxya.settings.ai_settings",
        "isoxya.settings.ui_preferences",
        "isoxya.settings.onboarding",
        "isoxya.command_engine",
        "isoxya.command_engine.builders",
        "isoxya.command_engine.checks",
        "isoxya.command_engine.definitions",
        "isoxya.command_engine.engine",
        "isoxya.command_engine.handlers",
        "isoxya.command_engine.help",
        "isoxya.command_engine.language",
        "isoxya.command_palette",
        "isoxya.command_palette.completions",
        "isoxya.command_palette.sources",
        "isoxya.command_palette.sources.actions",
        "isoxya.command_palette.sources.browser",
        "isoxya.command_palette.sources.project_settings",
        "isoxya.command_palette.sources.variables",
        "isoxya.project.subflows",
        "isoxya.app.session",
        "isoxya.cli",
        "isoxya.browser.selection",
        "isoxya.settings.encoding",
        "isoxya.ai",
        "isoxya.ai.attachments",
        "isoxya.ai.checkpoint",
        "isoxya.ai.client",
        "isoxya.ai.config",
        "isoxya.ai.prompts",
        "isoxya.ai.providers",
        "isoxya.ai.providers.base",
        "isoxya.ai.providers.anthropic",
        "isoxya.ai.providers.openai",
        "isoxya.ai.providers.registry",
        "isoxya.ai.agent",
        "isoxya.ai.agent.loop",
        "isoxya.ai.agent.prompts",
        "isoxya.ai.agent.tools",
        "isoxya.ai.agent.tools.actions",
        "isoxya.ai.agent.tools.browser",
        "isoxya.ai.agent.tools.commands",
        "isoxya.ai.agent.tools.common",
        "isoxya.ai.agent.tools.interaction",
        "isoxya.ai.agent.tools.project",
        "isoxya.ai.agent.tools.registry",
        "isoxya.ai.agent.tools.specs",
        "isoxya.ai.ui.markdown",
        "isoxya.actions.tree",
        "isoxya.utils.files",
        "isoxya.utils.text",
        "isoxya.browser",
        "isoxya.browser.compat",
        "isoxya.browser.profiles",
        "isoxya.browser.profiles.names",
        "isoxya.browser.profiles.paths",
        "isoxya.browser.profiles.archive",
        "isoxya.browser.profiles.library",
        "isoxya.browser.profiles.sync",
        "isoxya.browser.ui",
        "isoxya.browser.ui.frame_scripts",
        "isoxya.browser.ui.recorder_actions",
        "isoxya.projects",
        "isoxya.projects.library",
        "isoxya.ui",
    )

    def test_domain_imports_with_gi_blocked(self):
        script = (
            "import sys\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "sys.modules['gi'] = None\n"
            "sys.modules['gi.repository'] = None\n"
            f"for name in {self.MODULES!r}:\n"
            "    __import__(name)\n"
            "print('ok')\n"
        )
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(REPO_ROOT)
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=REPO_ROOT, env=environment, capture_output=True, text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0,
                         result.stdout + result.stderr)
        self.assertIn("ok", result.stdout)


if __name__ == "__main__":
    unittest.main()
