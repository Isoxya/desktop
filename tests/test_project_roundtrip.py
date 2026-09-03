# -*- coding: utf-8 -*-
"""Project files must survive a save/load round-trip and old formats."""

import copy
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from tests.support import FIXTURES
from webstudio import variables as variable_module
from webstudio.actions.tree import ensure_action_ids
from webstudio.project import (
    StateLoadError, is_safe_project_name, load_app_state, load_project_actions,
    load_project_config, save_app_state, strip_project_extension,
)
from webstudio.browser.config import normalize_project_config
from webstudio.project.archive import is_archive, read_archive
from webstudio.variables import (
    FileValue, ProjectBlobStore, file_from_path, folder_from_path,
)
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

    def test_file_and_folder_paths_are_migrated_to_values(self):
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
                "relative_word": "data",
            }
            self.assertTrue(save_app_state(
                self.path, [], variables, DEFAULT_WEBDRIVER_CONFIG))
            with zipfile.ZipFile(self.path) as archive:
                names = archive.namelist()
            self.assertFalse(any(name.startswith("assets/") for name in names))
            self.assertTrue(any(name.startswith("files/") for name in names))

            _actions, loaded, _config, _locked, _chat = load_app_state(
                self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
            self.assertIsInstance(loaded["file"], FileValue)
            self.assertEqual(loaded["file"].text(), "hello")
            self.assertIsInstance(loaded["folder"], dict)
            self.assertIsInstance(loaded["folder"]["item.txt"], FileValue)
            self.assertEqual(loaded["folder"]["item.txt"].text(), "item")
            self.assertEqual(loaded["ordinary"], "not a path")
            self.assertEqual(loaded["relative_word"], "data")

    def test_chosen_file_is_cached_then_embedded(self):
        source = Path(self.directory.name) / "notes.txt"
        source.write_text("hello", encoding="utf-8")
        value = file_from_path(source)
        source.unlink()

        self.assertTrue(save_app_state(
            self.path, [], {"notes": value}, DEFAULT_WEBDRIVER_CONFIG))
        with zipfile.ZipFile(self.path) as archive:
            members = [
                name for name in archive.namelist()
                if name.startswith("files/")
            ]
        self.assertEqual(len(members), 1)
        self.assertEqual(members[0], "files/" + value.blob_id)

        _actions, loaded, _config, _locked, _chat = load_app_state(
            self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
        self.assertIsInstance(loaded["notes"], FileValue)
        self.assertEqual(loaded["notes"].text(), "hello")

    def test_opening_does_not_read_file_members(self):
        self.assertTrue(save_app_state(
            self.path, [], {"file": FileValue.from_text("one.txt", "one")},
            DEFAULT_WEBDRIVER_CONFIG))
        with mock.patch.object(
                ProjectBlobStore, "open",
                side_effect=AssertionError("blob was read while opening")):
            data, _manifest = read_archive(self.path)
        self.assertIsInstance(data["variables"]["file"], FileValue)
        self.assertEqual(data["variables"]["file"].text(), "one")

    def test_unchanged_file_members_are_not_read_during_save(self):
        self.assertTrue(save_app_state(
            self.path, [], {"file": FileValue.from_text("one.txt", "one")},
            DEFAULT_WEBDRIVER_CONFIG))
        _actions, loaded, _config, _locked, _chat = load_app_state(
            self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
        with mock.patch.object(
                ProjectBlobStore, "open",
                side_effect=AssertionError("blob was read during save")), \
                mock.patch.object(
                    ProjectBlobStore, "read",
                    side_effect=AssertionError("blob was read during save")):
            self.assertTrue(save_app_state(
                self.path, [], loaded, DEFAULT_WEBDRIVER_CONFIG))
        data, _manifest = read_archive(self.path)
        self.assertEqual(data["variables"]["file"].text(), "one")

    def test_missing_legacy_asset_reports_the_member(self):
        token = {
            "__webstudio_asset__": "assets/lost.txt",
            "kind": "file",
        }
        with zipfile.ZipFile(self.path, "w") as archive:
            archive.writestr("project.json", json.dumps({
                "schema_version": 6,
                "actions": [],
                "variables": {"file": token},
                "webdriver_config": {},
            }))
        with self.assertRaisesRegex(ValueError, "assets/lost.txt"):
            read_archive(self.path)

    def test_missing_input_file_is_reported_before_writing(self):
        missing = os.path.join(self.directory.name, "missing.txt")
        inputs = [{
            "name": "source", "type": "file", "required": False,
            "default": missing, "description": "",
        }]
        output = StringIO()
        with redirect_stdout(output):
            saved = save_app_state(
                self.path, [], {}, DEFAULT_WEBDRIVER_CONFIG,
                project_inputs=inputs)
        self.assertFalse(saved)
        self.assertIn("source", output.getvalue())
        self.assertIn(missing, output.getvalue())
        self.assertFalse(os.path.exists(self.path))

    def test_second_save_appends_project_members_without_rewriting_files(self):
        value = FileValue.from_text("item.txt", "item")
        first = [{"id": "a", "name": "Open_URL",
                  "url": "https://one.example"}]
        second = [{"id": "a", "name": "Open_URL",
                   "url": "https://two.example"}]
        self.assertTrue(save_app_state(
            self.path, first, {"file": value}, DEFAULT_WEBDRIVER_CONFIG))
        with zipfile.ZipFile(self.path) as archive:
            file_infos = {
                name: (archive.getinfo(name).file_size,
                       archive.getinfo(name).CRC)
                for name in archive.namelist()
                if name.startswith("files/")
            }
            self.assertEqual(archive.namelist().count("project.json"), 1)

        self.assertTrue(save_app_state(
            self.path, second, {"file": value}, DEFAULT_WEBDRIVER_CONFIG))
        with zipfile.ZipFile(self.path) as archive:
            names = archive.namelist()
            self.assertEqual(names.count("project.json"), 2)
            self.assertEqual(names.count("manifest.json"), 2)
            self.assertEqual(len([n for n in names if n.startswith("files/")]),
                             len(file_infos))
            for name, (size, crc) in file_infos.items():
                self.assertEqual(archive.getinfo(name).file_size, size)
                self.assertEqual(archive.getinfo(name).CRC, crc)

        data, manifest = read_archive(self.path)
        self.assertEqual(data["actions"], second)
        self.assertTrue(manifest["files"])

    def test_changed_file_is_added_on_the_next_save(self):
        self.assertTrue(save_app_state(
            self.path, [], {"file": FileValue.from_text("one.txt", "one")},
            DEFAULT_WEBDRIVER_CONFIG))
        self.assertTrue(save_app_state(
            self.path, [], {"file": FileValue.from_text("one.txt", "two")},
            DEFAULT_WEBDRIVER_CONFIG))
        data, manifest = read_archive(self.path)
        self.assertEqual(data["variables"]["file"].text(), "two")
        self.assertEqual(len(manifest["files"]), 1)
        with zipfile.ZipFile(self.path) as archive:
            members = [name for name in archive.namelist()
                       if name.startswith("files/")]
        self.assertEqual(len(members), 2)

    def test_file_and_folder_input_defaults_are_migrated(self):
        with tempfile.TemporaryDirectory() as directory:
            source_file = Path(directory) / "input.txt"
            source_file.write_text("input", encoding="utf-8")
            source_folder = Path(directory) / "folder"
            source_folder.mkdir()
            (source_folder / "child.txt").write_text("child", encoding="utf-8")
            inputs = [
                {
                    "name": "source", "type": "file", "required": False,
                    "default": str(source_file), "description": "",
                },
                {
                    "name": "files", "type": "folder", "required": False,
                    "default": str(source_folder), "description": "",
                },
                {
                    "name": "text", "type": "text", "required": False,
                    "default": str(source_file), "description": "",
                },
            ]
            self.assertTrue(save_app_state(
                self.path, [], {}, DEFAULT_WEBDRIVER_CONFIG,
                project_inputs=inputs))
            loaded = load_app_state(
                self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG,
                include_project=True)
            restored = loaded[5]
            self.assertIsInstance(restored[0]["default"], FileValue)
            self.assertEqual(restored[0]["default"].text(), "input")
            self.assertIsInstance(restored[1]["default"], dict)
            self.assertEqual(restored[1]["default"]["child.txt"].text(),
                             "child")
            self.assertEqual(restored[2]["default"], str(source_file))

    def test_loaded_file_values_reuse_flat_archive_members(self):
        self.assertTrue(save_app_state(
            self.path, [], {"file": FileValue.from_text("one.txt", "one")},
            DEFAULT_WEBDRIVER_CONFIG))
        _actions, loaded, _config, _locked, _chat = load_app_state(
            self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
        self.assertTrue(save_app_state(
            self.path, [], loaded, DEFAULT_WEBDRIVER_CONFIG))
        with zipfile.ZipFile(self.path) as archive:
            names = archive.namelist()
            self.assertEqual(
                len([name for name in names if name.startswith("files/")]), 1)
            self.assertEqual(names.count("project.json"), 2)
        data, _manifest = read_archive(self.path)
        self.assertEqual(data["variables"]["file"].text(), "one")

    def test_repeated_save_reuses_the_archive_index(self):
        from webstudio.project import archive as project_archive

        value = FileValue.from_text("item.txt", "item")
        self.assertTrue(save_app_state(
            self.path, [], {"file": value}, DEFAULT_WEBDRIVER_CONFIG))
        with mock.patch.object(
                project_archive, "_existing_members",
                wraps=project_archive._existing_members) as reader:
            self.assertTrue(save_app_state(
                self.path, [], {"file": value}, DEFAULT_WEBDRIVER_CONFIG))
        self.assertEqual(reader.call_count, 0)

    def test_archive_index_is_discarded_when_the_file_changes(self):
        from webstudio.project import archive as project_archive

        value = FileValue.from_text("item.txt", "item")
        self.assertTrue(save_app_state(
            self.path, [], {"file": value}, DEFAULT_WEBDRIVER_CONFIG))
        # Simulate another writer replacing the archive between saves.
        with zipfile.ZipFile(self.path, "a") as archive:
            archive.writestr("external.txt", "changed")
        with mock.patch.object(
                project_archive, "_existing_members",
                wraps=project_archive._existing_members) as reader:
            self.assertTrue(save_app_state(
                self.path, [], {"file": value}, DEFAULT_WEBDRIVER_CONFIG))
        self.assertEqual(reader.call_count, 1)

    def test_save_does_not_mutate_the_caller_state(self):
        actions = [{"id": "a", "name": "Open_URL",
                    "url": "https://example.com"}]
        variables = {
            "nested": {"items": [1, 2]},
            "file": FileValue.from_text("a.txt", "a"),
        }
        inputs = [{
            "name": "source", "type": "dictionary", "required": False,
            "default": {"child": FileValue.from_text("b.txt", "b")},
            "description": "",
        }]
        original_actions = copy.deepcopy(actions)
        original_variables = copy.deepcopy(variables)
        original_inputs = copy.deepcopy(inputs)
        self.assertTrue(save_app_state(
            self.path, actions, variables, DEFAULT_WEBDRIVER_CONFIG,
            project_inputs=inputs))
        self.assertEqual(actions, original_actions)
        self.assertEqual(variables, original_variables)
        self.assertEqual(inputs, original_inputs)
        self.assertIsInstance(inputs[0]["default"]["child"], FileValue)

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
