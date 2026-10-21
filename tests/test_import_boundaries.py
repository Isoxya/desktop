# -*- coding: utf-8 -*-
"""Import boundaries keep the domain testable without GTK.

The rules are in REFACTOR_PLAN.md §2.1.  They are checked from the source tree
(no imports, so a broken GTK stack cannot hide a violation) and by importing
the headless domain in a subprocess where ``gi`` is unavailable.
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
            if not source.startswith("webstudio/actions/"):
                continue
            if source.startswith("webstudio/actions/runtime/"):
                # The runtime is allowed to drive Selenium/WebKit; the action
                # modules themselves stay free of those imports.
                continue
            if is_gtk_allowed(source) or source in ACTION_BROWSER_ALLOWED:
                continue
            names = module_level_imports(path)
            for root in ("webstudio.browser", "webstudio.ai"):
                if imports_prefix(names, root):
                    violations.append(f"{source} imports {root}")
        self.assertEqual(violations, [], "\n".join(violations))


class HelperImportTest(unittest.TestCase):
    def test_dialog_helpers_imports_name_real_helpers(self):
        helper = REPO_ROOT / "webstudio" / "ui" / "dialog_helpers.py"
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
                        or node.module != "webstudio.ui.dialog_helpers":
                    continue
                for alias in node.names:
                    if alias.name != "*" and alias.name not in defined:
                        missing.append(
                            f"{relative_path(path)}:{node.lineno} imports "
                            f"missing helper {alias.name}")
        self.assertEqual(missing, [], "\n".join(missing))


class HeadlessImportTest(unittest.TestCase):
    MODULES = (
        "webstudio",
        "webstudio.actions",
        "webstudio.actions.constants",
        "webstudio.actions.registry",
        "webstudio.actions.spec",
        "webstudio.actions.core_actions",
        "webstudio.actions.runtime.interpreter",
        "webstudio.actions.runtime.values",
        "webstudio.actions.runtime.conditions",
        "webstudio.actions.runtime.files",
        "webstudio.actions.runtime.vfs",
        "webstudio.actions.runtime.support",
        "webstudio.actions.runtime.process",
        "webstudio.actions.runtime.python_safety",
        "webstudio.variables",
        "webstudio.variables.containers",
        "webstudio.variables.names",
        "webstudio.variables.paging",
        "webstudio.variables.references",
        "webstudio.variables.tree",
        "webstudio.variables.types",
        "webstudio.project",
        "webstudio.project.chat_archive",
        "webstudio.project.persistence",
        "webstudio.app.application_state",
        "webstudio.app.events",
        "webstudio.app.paths",
        "webstudio.app.reset",
        "webstudio.app.timestamps",
        "webstudio.app.shortcut_registry",
        "webstudio.app.workers",
        "webstudio.secrets",
        "webstudio.secrets.env",
        "webstudio.secrets.libsecret",
        "webstudio.secrets.memory",
        "webstudio.secrets.redaction",
        "webstudio.secrets.store",
        "webstudio.secrets.values",
        "webstudio.settings.defaults",
        "webstudio.settings.storage",
        "webstudio.settings.ai_settings",
        "webstudio.settings.ui_preferences",
        "webstudio.settings.onboarding",
        "webstudio.command_engine",
        "webstudio.command_engine.builders",
        "webstudio.command_engine.checks",
        "webstudio.command_engine.definitions",
        "webstudio.command_engine.engine",
        "webstudio.command_engine.handlers",
        "webstudio.command_engine.help",
        "webstudio.command_engine.language",
        "webstudio.command_palette",
        "webstudio.command_palette.completions",
        "webstudio.command_palette.sources",
        "webstudio.command_palette.sources.actions",
        "webstudio.command_palette.sources.browser",
        "webstudio.command_palette.sources.project_settings",
        "webstudio.command_palette.sources.variables",
        "webstudio.project.subflows",
        "webstudio.app.session",
        "webstudio.cli",
        "webstudio.browser.selection",
        "webstudio.settings.encoding",
        "webstudio.ai",
        "webstudio.ai.attachments",
        "webstudio.ai.checkpoint",
        "webstudio.ai.client",
        "webstudio.ai.config",
        "webstudio.ai.prompts",
        "webstudio.ai.providers",
        "webstudio.ai.providers.base",
        "webstudio.ai.providers.anthropic",
        "webstudio.ai.providers.openai",
        "webstudio.ai.providers.registry",
        "webstudio.ai.agent",
        "webstudio.ai.agent.loop",
        "webstudio.ai.agent.prompts",
        "webstudio.ai.agent.tools",
        "webstudio.ai.agent.tools.actions",
        "webstudio.ai.agent.tools.browser",
        "webstudio.ai.agent.tools.commands",
        "webstudio.ai.agent.tools.common",
        "webstudio.ai.agent.tools.interaction",
        "webstudio.ai.agent.tools.project",
        "webstudio.ai.agent.tools.registry",
        "webstudio.ai.agent.tools.specs",
        "webstudio.ai.ui.markdown",
        "webstudio.actions.tree",
        "webstudio.utils.files",
        "webstudio.utils.text",
        "webstudio.browser",
        "webstudio.browser.compat",
        "webstudio.browser.profiles",
        "webstudio.browser.profiles.names",
        "webstudio.browser.profiles.paths",
        "webstudio.browser.profiles.archive",
        "webstudio.browser.profiles.library",
        "webstudio.browser.profiles.sync",
        "webstudio.browser.ui",
        "webstudio.browser.ui.frame_scripts",
        "webstudio.browser.ui.recorder_actions",
        "webstudio.projects",
        "webstudio.projects.library",
        "webstudio.ui",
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
