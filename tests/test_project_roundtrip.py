# -*- coding: utf-8 -*-
"""Project files must survive a save/load round-trip and old formats."""

import copy
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from tests.support import FIXTURES
from webstudio import variables as variable_module
from webstudio.actions.tree import ensure_action_ids
from webstudio.project import (
    StateLoadError, is_safe_project_name, load_app_state, load_project_actions,
    load_project_config, save_app_state, strip_project_extension,
)
from webstudio.browser.config import normalize_project_config
from webstudio.project.archive import asset_root, is_archive, read_archive
from webstudio.project.asset_copy import internalize_assets
from webstudio.settings.defaults import DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG
from webstudio.settings.execution import strip_execution_settings


def _default_variables():
    return variable_module.as_variable_lists(copy.deepcopy(DEFAULT_VARIABLES))


PROJECT_CONFIG = normalize_project_config(
    strip_execution_settings(DEFAULT_WEBDRIVER_CONFIG))


class ProjectRoundTripTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = os.path.join(self.directory.name, "project.webstudio")

    def test_save_then_load_preserves_every_field(self):
        actions = [
            {
                "id": "action-1",
                "name": "Action_Group",
                "children": [
                    {"id": "action-2", "name": "Open_URL",
                     "url": "https://example.com"},
                ],
            },
            {"id": "action-3", "name": "Set_Variable",
             "assignment": "count = 2"},
        ]
        variables = _default_variables()
        variables["nested"] = variable_module.VariableList(
            [{"deep": True}], item_names=["renamed"])

        self.assertTrue(save_app_state(
            self.path, actions, variables, DEFAULT_WEBDRIVER_CONFIG,
            locked=True))

        loaded_actions, loaded_vars, config, locked, chat = load_app_state(
            self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)

        self.assertEqual(loaded_actions, actions)
        self.assertEqual(loaded_vars, variables)
        self.assertEqual(loaded_vars["nested"].item_names, ["renamed"])
        self.assertEqual(config, PROJECT_CONFIG)
        self.assertNotIn("max_loop_iterations", config)
        self.assertNotIn("run_timeout", config)
        self.assertNotIn("run_journal", config)
        self.assertNotIn("failure_snapshots", config)
        self.assertTrue(locked)
        self.assertEqual(chat, [])

    def test_missing_file_returns_defaults(self):
        actions, variables, config, locked, chat = load_app_state(
            self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
        self.assertEqual(actions, [])
        self.assertEqual(variables, _default_variables())
        self.assertEqual(config, PROJECT_CONFIG)
        self.assertFalse(locked)
        self.assertEqual(chat, [])

    def test_load_project_config_reads_only_the_archive_settings(self):
        config = dict(DEFAULT_WEBDRIVER_CONFIG, profile="Work")
        self.assertTrue(save_app_state(
            self.path, [], {}, config))
        expected = normalize_project_config(strip_execution_settings(config))
        self.assertEqual(
            load_project_config(self.path, DEFAULT_WEBDRIVER_CONFIG), expected)
        self.assertEqual(
            load_project_config(
                os.path.join(self.directory.name, "missing.webstudio"),
                DEFAULT_WEBDRIVER_CONFIG),
            PROJECT_CONFIG)

    def test_load_project_config_reads_a_legacy_json_project(self):
        legacy = os.path.join(self.directory.name, "legacy.json")
        config = dict(DEFAULT_WEBDRIVER_CONFIG, profile="Legacy")
        Path(legacy).write_text(
            json.dumps({"webdriver_config": config}), encoding="utf-8")
        self.assertEqual(
            load_project_config(legacy, DEFAULT_WEBDRIVER_CONFIG),
            normalize_project_config(strip_execution_settings(config)))

    def test_load_project_actions_reads_only_the_archive_actions(self):
        actions = [{"id": "a1", "name": "Open_URL",
                    "url": "https://example.com"}]
        self.assertTrue(save_app_state(
            self.path, actions, {}, DEFAULT_WEBDRIVER_CONFIG))
        self.assertEqual(load_project_actions(self.path), actions)
        self.assertEqual(
            load_project_actions(
                os.path.join(self.directory.name, "missing.webstudio")),
            [])

    def test_load_project_actions_reads_a_legacy_json_project(self):
        legacy = os.path.join(self.directory.name, "legacy.json")
        actions = [{"id": "a1", "name": "Open_URL",
                    "url": "https://example.com"}]
        Path(legacy).write_text(
            json.dumps({"actions": actions}), encoding="utf-8")
        self.assertEqual(load_project_actions(legacy), actions)

    def test_previous_contents_are_kept_as_backup(self):
        first = [{"id": "a", "name": "Open_URL", "url": "https://one.example"}]
        second = [{"id": "a", "name": "Open_URL", "url": "https://two.example"}]
        save_app_state(self.path, first, {}, DEFAULT_WEBDRIVER_CONFIG)
        first_payload = Path(self.path).read_bytes()
        save_app_state(self.path, second, {}, DEFAULT_WEBDRIVER_CONFIG)
        backup = Path(self.path + ".bak")
        self.assertTrue(backup.exists())
        self.assertEqual(backup.read_bytes(), first_payload)

    def test_new_saves_are_zip_archives(self):
        self.assertTrue(save_app_state(
            self.path, [], {}, DEFAULT_WEBDRIVER_CONFIG))
        self.assertTrue(is_archive(self.path))
        data, manifest = read_archive(self.path)
        self.assertEqual(manifest["format"], "webstudio-project")
        self.assertEqual(data["actions"], [])

    def test_file_and_folder_variables_are_copied_and_rewritten(self):
        with tempfile.TemporaryDirectory() as directory:
            source_file = Path(directory) / "notes.txt"
            source_file.write_text("hello", encoding="utf-8")
            source_folder = Path(directory) / "data"
            source_folder.mkdir()
            (source_folder / "item.txt").write_text("item", encoding="utf-8")
            variables = {
                "file": str(source_file),
                "folder": str(source_folder),
                "ordinary": "not a path",
            }
            self.assertTrue(save_app_state(
                self.path, [], variables, DEFAULT_WEBDRIVER_CONFIG))
            _actions, loaded, _config, _locked, _chat = load_app_state(
                self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
            self.assertNotEqual(loaded["file"], str(source_file))
            self.assertTrue(os.path.isfile(loaded["file"]))
            self.assertEqual(Path(loaded["file"]).read_text(encoding="utf-8"),
                             "hello")
            self.assertTrue(os.path.isdir(loaded["folder"]))
            self.assertEqual(
                Path(loaded["folder"], "item.txt").read_text(encoding="utf-8"),
                "item")
            self.assertEqual(loaded["ordinary"], "not a path")

    def test_chosen_asset_is_cached_then_embedded(self):
        source = Path(self.directory.name) / "notes.txt"
        source.write_text("hello", encoding="utf-8")
        cache = Path(asset_root(self.path))
        self.addCleanup(shutil.rmtree, cache, True)

        variables = internalize_assets({"notes": str(source)}, self.path)
        cached = Path(variables["notes"])
        self.assertTrue(cached.is_relative_to(cache))
        self.assertNotEqual(cached, source)

        # The save reads the project's copy, not the location the user picked.
        source.unlink()
        self.assertTrue(save_app_state(
            self.path, [], variables, DEFAULT_WEBDRIVER_CONFIG))
        with zipfile.ZipFile(self.path) as archive:
            self.assertTrue(any(
                name.startswith("assets/") and name.endswith("/notes.txt")
                for name in archive.namelist()))

        _actions, loaded, _config, _locked, _chat = load_app_state(
            self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
        self.assertEqual(Path(loaded["notes"]).read_text(encoding="utf-8"),
                         "hello")

    def test_second_save_updates_only_project_members(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "data"
            source.mkdir()
            (source / "item.txt").write_text("item", encoding="utf-8")
            variables = {"folder": str(source)}
            first = [{"id": "a", "name": "Open_URL",
                      "url": "https://one.example"}]
            second = [{"id": "a", "name": "Open_URL",
                       "url": "https://two.example"}]
            self.assertTrue(save_app_state(
                self.path, first, variables, DEFAULT_WEBDRIVER_CONFIG))
            with zipfile.ZipFile(self.path) as archive:
                asset_infos = {
                    name: (archive.getinfo(name).file_size,
                           archive.getinfo(name).CRC)
                    for name in archive.namelist()
                    if name.startswith("assets/")
                }
                self.assertEqual(archive.namelist().count("project.json"), 1)

            self.assertTrue(save_app_state(
                self.path, second, variables, DEFAULT_WEBDRIVER_CONFIG))
            with zipfile.ZipFile(self.path) as archive:
                names = archive.namelist()
                # The new project/manifest are appended; the 1 GB of assets
                # is not rewritten or recompressed.
                self.assertEqual(names.count("project.json"), 2)
                self.assertEqual(names.count("manifest.json"), 2)
                for name, (size, crc) in asset_infos.items():
                    self.assertEqual(archive.getinfo(name).file_size, size)
                    self.assertEqual(archive.getinfo(name).CRC, crc)

            data, manifest = read_archive(self.path)
            self.assertEqual(data["actions"], second)
            self.assertTrue(manifest["assets"])

    def test_loaded_asset_paths_keep_their_archive_tokens(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "data"
            source.mkdir()
            (source / "item.txt").write_text("item", encoding="utf-8")
            self.assertTrue(save_app_state(
                self.path, [], {"folder": str(source)},
                DEFAULT_WEBDRIVER_CONFIG))
            with zipfile.ZipFile(self.path) as archive:
                first = json.loads(archive.read("project.json"))
            first_token = first["variables"]["folder"]

            _actions, loaded, _config, _locked, _chat = load_app_state(
                self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
            self.assertNotEqual(loaded["folder"], str(source))
            self.assertTrue(save_app_state(
                self.path, [], loaded, DEFAULT_WEBDRIVER_CONFIG))

            with zipfile.ZipFile(self.path) as archive:
                names = archive.namelist()
                second = json.loads(archive.read("project.json"))
                asset_names = [
                    name for name in names if name.startswith("assets/")
                ]
            self.assertEqual(second["variables"]["folder"], first_token)
            self.assertEqual(len(asset_names), len(set(asset_names)))
            self.assertEqual(names.count("project.json"), 2)

    def test_changed_folder_assets_rebuild_the_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "data"
            source.mkdir()
            (source / "one.txt").write_text("one", encoding="utf-8")
            variables = {"folder": str(source)}
            self.assertTrue(save_app_state(
                self.path, [], variables, DEFAULT_WEBDRIVER_CONFIG))

            (source / "one.txt").unlink()
            (source / "two.txt").write_text("two", encoding="utf-8")
            self.assertTrue(save_app_state(
                self.path, [], variables, DEFAULT_WEBDRIVER_CONFIG))

            with zipfile.ZipFile(self.path) as archive:
                names = archive.namelist()
                self.assertEqual(names.count("project.json"), 1)
            data, _manifest = read_archive(self.path)
            restored = data["variables"]["folder"]
            self.assertEqual(sorted(os.listdir(restored)), ["two.txt"])

    def test_file_and_folder_input_defaults_are_copied(self):
        with tempfile.TemporaryDirectory() as directory:
            source_file = Path(directory) / "input.txt"
            source_file.write_text("input", encoding="utf-8")
            inputs = [{
                "name": "source", "type": "file", "required": False,
                "default": str(source_file), "description": "",
            }]
            self.assertTrue(save_app_state(
                self.path, [], {}, DEFAULT_WEBDRIVER_CONFIG,
                project_inputs=inputs))
            loaded = load_app_state(
                self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG,
                include_project=True)
            restored = loaded[5][0]["default"]
            self.assertNotEqual(restored, str(source_file))
            self.assertTrue(os.path.isfile(restored))
            self.assertEqual(Path(restored).read_text(encoding="utf-8"),
                             "input")

    def test_legacy_plain_json_still_loads(self):
        Path(self.path).write_text(json.dumps({
            "schema_version": 2,
            "actions": [{"id": "a", "name": "Open_URL",
                         "url": "https://legacy.example"}],
            "variables": {"kept": "yes"},
            "webdriver_config": {},
        }), encoding="utf-8")
        actions, variables, _config, _locked, _chat = load_app_state(
            self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
        self.assertEqual(actions[0]["url"], "https://legacy.example")
        self.assertEqual(variables["kept"], "yes")

    def test_invalid_json_is_reported_not_replaced(self):
        Path(self.path).write_text("{not json", encoding="utf-8")
        with self.assertRaises(StateLoadError):
            load_app_state(self.path, DEFAULT_VARIABLES,
                           DEFAULT_WEBDRIVER_CONFIG)

    def test_non_object_project_is_reported(self):
        Path(self.path).write_text("[]", encoding="utf-8")
        with self.assertRaises(StateLoadError):
            load_app_state(self.path, DEFAULT_VARIABLES,
                           DEFAULT_WEBDRIVER_CONFIG)

    def test_block_without_children_gets_a_list(self):
        Path(self.path).write_text(json.dumps({
            "actions": [{"name": "Action_Group"}],
            "variables": {},
            "webdriver_config": {},
        }), encoding="utf-8")
        actions, *_ = load_app_state(
            self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
        self.assertEqual(actions[0]["children"], [])
        self.assertTrue(actions[0]["id"])

    def test_chat_is_validated_and_pending_tools_are_closed(self):
        Path(self.path).write_text(json.dumps({
            "actions": [],
            "variables": {},
            "webdriver_config": {},
            "chat": [
                "not a message",
                {"role": "user", "content": ""},
                {"role": "assistant", "content": "Hello"},
                {"role": "tool", "name": "run_command", "status": "running",
                 "arguments": {}},
            ],
        }), encoding="utf-8")
        _actions, _variables, _config, _locked, chat = load_app_state(
            self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
        self.assertEqual([message["role"] for message in chat],
                         ["assistant", "tool"])
        self.assertEqual(chat[1]["status"], "cancelled")


class LegacyProjectTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = os.path.join(self.directory.name, "legacy.webstudio")
        Path(self.path).write_bytes(
            (FIXTURES / "legacy_project.webstudio").read_bytes())

    def test_old_names_and_spellings_migrate_on_load(self):
        actions, variables, _config, locked, chat = load_app_state(
            self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)

        group = actions[0]
        self.assertEqual(group["name"], "Action_Group")
        self.assertIsInstance(group["children"], list)
        self.assertEqual(group["children"][0]["name"], "Save_as_JSON")
        self.assertEqual(group["children"][0]["variable"], "@data")

        legacy = actions[1]
        self.assertEqual(legacy["name"], "Get_List_Item_by_Index")
        self.assertTrue(legacy["id"])

        self.assertEqual(variables["data"], {"name": "Alice", "role": "admin"})
        self.assertEqual(variables["items"], ["first", "second"])
        self.assertTrue(locked)
        self.assertEqual([message["role"] for message in chat],
                         ["assistant", "tool"])
        self.assertEqual(chat[1]["status"], "cancelled")
        ensure_action_ids(actions)  # idempotent for already-migrated actions

    def test_migrated_project_saves_and_loads_again(self):
        actions, variables, config, locked, _chat = load_app_state(
            self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
        out = os.path.join(self.directory.name, "saved.webstudio")
        self.assertTrue(save_app_state(
            out, actions, variables, config, locked=locked))
        again = load_app_state(out, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
        self.assertEqual(again[0], actions)
        self.assertEqual(again[1], variables)


class ProjectNameTest(unittest.TestCase):
    def test_safe_names(self):
        for name in ("project", "my project", "release-1.2"):
            self.assertTrue(is_safe_project_name(name), name)
        for name in ("", ".", "..", " leading", "trailing ", ".hidden",
                     "a/b", "a\\b", "../escape"):
            self.assertFalse(is_safe_project_name(name), name)

    def test_extension_is_stripped_once(self):
        self.assertEqual(strip_project_extension("a.webstudio"), "a")
        self.assertEqual(strip_project_extension("a.webstudio.webstudio"),
                         "a.webstudio")
        self.assertEqual(strip_project_extension("a"), "a")


if __name__ == "__main__":
    unittest.main()
