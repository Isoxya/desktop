# -*- coding: utf-8 -*-
"""User-added provider manifests, including static protocol headers."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.support import REPO_ROOT
from webstudio.ai.providers import registry
from webstudio.ai.providers.base import _request_headers
from webstudio.app import paths as app_paths


class CustomProviderRegistryTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)

    def _write(self, name, **overrides):
        data = {
            "id": "custom-openai",
            "label": "Custom OpenAI",
            "order": 40,
            "protocol": "openai",
            "default_url": "https://example.test/v1",
            "api_key": True,
            "api_key_env": ["CUSTOM_API_KEY"],
            "auth": {"type": "bearer"},
            "models": {"path": "/models"},
            "chat": {"path": "/chat/completions"},
            "generate": {"path": "/chat/completions"},
        }
        data.update(overrides)
        path = self.root / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_user_manifests_extend_the_builtin_provider_list(self):
        first = self._write("one.json", id="custom-openai", order=2000)
        second = self._write(
            "two.json", **{
                "id": "custom-anthropic",
                "label": "Custom Anthropic",
                "order": 2001,
                "protocol": "anthropic",
                "default_url": "https://anthropic.example/v1",
                "auth": {"type": "header", "name": "x-api-key"},
            })

        providers, errors = registry.load_providers([first, second])

        self.assertEqual(errors, [])
        self.assertIn("custom-openai", providers)
        self.assertIn("custom-anthropic", providers)
        self.assertEqual(providers["custom-anthropic"]["protocol"],
                         "anthropic")
        self.assertEqual(
            list(providers)[-2:], ["custom-openai", "custom-anthropic"])

    def test_invalid_user_manifests_are_reported_and_skipped(self):
        bad_json = self.root / "bad.json"
        bad_json.write_text("{not json", encoding="utf-8")
        duplicate = self._write("duplicate.json", id="groq")
        bad_protocol = self._write("protocol.json", protocol="cohere")
        bad_id = self._write("id.json", id="bad id")
        bad_url = self._write("url.json", default_url="ftp://example.test")

        providers, errors = registry.load_providers([
            bad_json, duplicate, bad_protocol, bad_id, bad_url])

        self.assertIn("groq", providers)
        self.assertFalse(any(
            str(info.get("_manifest", "")).endswith("duplicate.json")
            for info in providers.values()))
        self.assertEqual(len(errors), 5)
        self.assertTrue(any("duplicate provider id" in error
                            for error in errors))
        self.assertTrue(any("unsupported protocol" in error
                            for error in errors))
        self.assertTrue(any("'id' may only contain" in error
                            for error in errors))
        self.assertTrue(any("http:// or https://" in error
                            for error in errors))

    def test_anthropic_headers_are_added_without_overriding_auth(self):
        info = {
            "id": "custom-anthropic",
            "label": "Custom Anthropic",
            "protocol": "anthropic",
            "api_key": True,
            "auth": {"type": "header", "name": "x-api-key"},
            "headers": {
                "x-api-key": "must-not-replace-auth",
                "X-Custom": "yes",
            },
        }
        with patch("webstudio.ai.providers.base.provider_info",
                   return_value=info):
            headers = _request_headers(
                {"provider": "custom-anthropic", "api_key": "secret"})
        self.assertEqual(headers["x-api-key"], "secret")
        self.assertEqual(headers["anthropic-version"], "2023-06-01")
        self.assertEqual(headers["X-Custom"], "yes")

    def test_install_copies_a_valid_manifest_to_the_requested_folder(self):
        source = self._write("source.json", id="installed-provider")
        destination = self.root / "providers"

        info = registry.install_provider_manifest(
            source, directory=destination)

        target = destination / "installed-provider.json"
        self.assertTrue(target.is_file())
        self.assertEqual(info["id"], "installed-provider")
        self.assertEqual(info["_manifest"], str(target))
        saved = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(saved["id"], "installed-provider")
        self.assertNotIn("_manifest", saved)

    def test_install_rejects_a_builtin_id_and_invalid_files(self):
        builtin = self._write("builtin.json", id="groq")
        with self.assertRaisesRegex(RuntimeError, "built-in provider id"):
            registry.install_provider_manifest(
                builtin, directory=self.root / "providers")

        invalid = self.root / "invalid.json"
        invalid.write_text("[]", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "must contain an object"):
            registry.install_provider_manifest(
                invalid, directory=self.root / "providers")

    def test_user_provider_directory_follows_xdg_config_home(self):
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": self.folder.name}), \
                patch.object(app_paths, "IS_WINDOWS", False):
            self.assertEqual(
                registry.user_provider_dir(),
                self.root / "webstudio" / "ai_providers")

    def test_import_keeps_user_manifests_out_until_the_app_reloads(self):
        provider_dir = self.root / "webstudio" / "ai_providers"
        provider_dir.mkdir(parents=True)
        self._write("custom.json", id="subprocess-custom")
        (provider_dir / "custom.json").write_text(
            (self.root / "custom.json").read_text(encoding="utf-8"),
            encoding="utf-8")
        environment = dict(os.environ)
        environment["XDG_CONFIG_HOME"] = self.folder.name
        environment["PYTHONPATH"] = str(REPO_ROOT)
        code = (
            "import sys;"
            f"sys.path.insert(0, {str(REPO_ROOT)!r});"
            "from webstudio.app import paths as app_paths;"
            "app_paths.IS_WINDOWS = False;"
            "from webstudio.ai.providers import registry;"
            "print(','.join(registry.provider_ids()));"
            "registry.reload_providers();"
            "print(','.join(registry.provider_ids()))"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=REPO_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        builtin_line, reloaded_line = result.stdout.strip().splitlines()[:2]
        self.assertNotIn("subprocess-custom", builtin_line)
        self.assertIn("subprocess-custom", reloaded_line)


if __name__ == "__main__":
    unittest.main()
