# -*- coding: utf-8 -*-
"""Project files must survive a save/load round-trip."""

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

from isoxya import variables as variable_module
from isoxya.project import (
    StateLoadError, is_safe_project_name, load_app_state, load_project_actions,
    load_project_config, save_app_state, strip_project_extension,
)
from isoxya.browser.config import normalize_project_config
from isoxya.project.archive import (
    LEGACY_ARCHIVE_FORMAT, is_archive, read_archive, read_project_json,
)
from isoxya.project.schema import SCHEMA_VERSION
from isoxya.variables import (
    FileValue, ProjectBlobStore, file_from_path,
)
from isoxya.variables import registry as variable_registry
from isoxya.settings.defaults import DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG
from isoxya.settings.execution import strip_execution_settings


def _default_variables():
    return variable_module.as_variable_lists(copy.deepcopy(DEFAULT_VARIABLES))


def _stored_variable(data, name):
    """Read one value from either the current records or an old dictionary."""
    section = data["variables"]
    if isinstance(section, list):
        for record in section:
            if record.get("name") == name and "value" in record:
                return record["value"]
        raise KeyError(name)
    return section[name]


PROJECT_CONFIG = normalize_project_config(
    strip_execution_settings(DEFAULT_WEBDRIVER_CONFIG))


class ProjectRoundTripTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = os.path.join(self.directory.name, "project.isy")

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
                os.path.join(self.directory.name, "missing.isy"),
                DEFAULT_WEBDRIVER_CONFIG),
            PROJECT_CONFIG)

    def test_load_project_actions_reads_only_the_archive_actions(self):
        actions = [{"id": "a1", "name": "Open_URL",
                    "url": "https://example.com"}]
        self.assertTrue(save_app_state(
            self.path, actions, {}, DEFAULT_WEBDRIVER_CONFIG))
        self.assertEqual(load_project_actions(self.path), actions)
        self.assertEqual(
            load_project_actions(
                os.path.join(self.directory.name, "missing.isy")),
            [])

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
        self.assertEqual(manifest["format"], "isoxya-project")
        self.assertEqual(data["actions"], [])

    def test_a_renamed_legacy_archive_still_opens(self):
        self.assertTrue(save_app_state(
            self.path, [], {}, DEFAULT_WEBDRIVER_CONFIG))
        with zipfile.ZipFile(self.path) as archive:
            project = archive.read("project.json")
            manifest = json.loads(archive.read("manifest.json"))
        manifest["format"] = LEGACY_ARCHIVE_FORMAT
        with zipfile.ZipFile(self.path, "w") as archive:
            archive.writestr("manifest.json", json.dumps(manifest))
            archive.writestr("project.json", project)

        self.assertEqual(read_project_json(self.path)["actions"], [])
        data, loaded_manifest = read_archive(self.path)
        self.assertEqual(data["actions"], [])
        self.assertEqual(loaded_manifest["format"], LEGACY_ARCHIVE_FORMAT)

    def test_variables_and_metadata_share_one_section(self):
        meta = [
            variable_registry.Variable("count", type="integer").to_storage(),
        ]
        self.assertTrue(save_app_state(
            self.path, [], {"count": 2}, DEFAULT_WEBDRIVER_CONFIG,
            variable_meta=meta))
        data = read_project_json(self.path)
        self.assertEqual(data["schema_version"], SCHEMA_VERSION)
        self.assertNotIn("variable_meta", data)
        self.assertNotIn("variable_names", data)
        self.assertEqual(data["variables"], [{
            "name": "count", "scope": "project", "kind": "declared",
            "type": "integer", "value": 2,
        }])

    def test_list_item_names_are_stored_with_their_value(self):
        variables = {
            "items": variable_module.VariableList([1, 2], ["first", "second"]),
        }
        self.assertTrue(save_app_state(
            self.path, [], variables, DEFAULT_WEBDRIVER_CONFIG))
        data = read_project_json(self.path)
        record = data["variables"][0]
        self.assertEqual(record["value"], [1, 2])
        self.assertEqual(
            record["list_names"], {"": ["first", "second"]})
        _actions, loaded, _config, _locked, _chat = load_app_state(
            self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
        self.assertEqual(loaded["items"].item_names, ["first", "second"])

    def test_legacy_metadata_is_migrated_to_variable_records(self):
        old = {
            "schema_version": 1,
            "actions": [],
            "variables": {"items": [1, 2]},
            "variable_meta": [{
                "name": "items", "scope": "project", "kind": "declared",
                "type": "list", "has_initial": True,
            }],
            "variable_names": {"items": ["first", "second"]},
        }
        manifest = {
            "format": "isoxya-project", "version": 1,
            "schema_version": 1, "files": [],
        }
        with zipfile.ZipFile(self.path, "w") as archive:
            archive.writestr("manifest.json", json.dumps(manifest))
            archive.writestr("project.json", json.dumps(old))

        loaded_state = load_app_state(
            self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG,
            include_view_state=True)
        actions, loaded = loaded_state[0], loaded_state[1]
        registry = loaded_state[-1]
        self.assertEqual(loaded["items"].item_names, ["first", "second"])

        self.assertTrue(save_app_state(
            self.path, actions, loaded, DEFAULT_WEBDRIVER_CONFIG,
            variable_meta=[item.to_storage() for item in registry]))
        migrated = read_project_json(self.path)
        self.assertEqual(migrated["schema_version"], SCHEMA_VERSION)
        self.assertNotIn("variable_meta", migrated)
        self.assertNotIn("variable_names", migrated)
        self.assertEqual(migrated["variables"][0]["type"], "list")
        self.assertEqual(
            migrated["variables"][0]["list_names"],
            {"": ["first", "second"]})

    def test_a_stale_declared_registry_entry_does_not_survive_a_save(self):
        meta = [
            variable_registry.Variable("a", has_initial=True).to_storage(),
            variable_registry.Variable("b", has_initial=True).to_storage(),
        ]
        self.assertTrue(save_app_state(
            self.path, [], {"b": "kept"}, DEFAULT_WEBDRIVER_CONFIG,
            variable_meta=meta))
        data = read_project_json(self.path)
        self.assertEqual(
            [record["name"] for record in data["variables"]], ["b"])
        _actions, loaded, _config, _locked, _chat = load_app_state(
            self.path, {}, DEFAULT_WEBDRIVER_CONFIG)
        self.assertEqual(loaded, {"b": "kept"})

    def test_text_that_looks_like_a_path_stays_text(self):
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
            self.assertFalse(any(name.startswith("files/") for name in names))

            _actions, loaded, _config, _locked, _chat = load_app_state(
                self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
            self.assertEqual(loaded["file"], str(source_file))
            self.assertEqual(loaded["folder"], str(source_folder))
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
        self.assertIsInstance(_stored_variable(data, "file"), FileValue)
        self.assertEqual(_stored_variable(data, "file").text(), "one")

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
        self.assertEqual(_stored_variable(data, "file").text(), "one")

    def test_path_input_default_is_rejected_before_writing(self):
        inputs = [{
            "name": "source", "type": "file", "required": False,
            "default": os.path.join(self.directory.name, "file.txt"),
            "description": "",
        }]
        output = StringIO()
        with redirect_stdout(output):
            saved = save_app_state(
                self.path, [], {}, DEFAULT_WEBDRIVER_CONFIG,
                project_inputs=inputs)
        self.assertFalse(saved)
        self.assertIn("source", output.getvalue())
        self.assertIn("path default", output.getvalue())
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
        self.assertEqual(_stored_variable(data, "file").text(), "two")
        self.assertEqual(len(manifest["files"]), 1)
        with zipfile.ZipFile(self.path) as archive:
            members = [name for name in archive.namelist()
                       if name.startswith("files/")]
        self.assertEqual(len(members), 2)

    def test_file_and_folder_input_defaults_are_preserved(self):
        inputs = [
            {
                "name": "source", "type": "file", "required": False,
                "default": FileValue.from_text("input.txt", "input"),
                "description": "",
            },
            {
                "name": "files", "type": "folder", "required": False,
                "default": {
                    "child.txt": FileValue.from_text("child.txt", "child"),
                },
                "description": "",
            },
            {
                "name": "text", "type": "text", "required": False,
                "default": "plain text", "description": "",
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
        self.assertEqual(restored[1]["default"]["child.txt"].text(), "child")
        self.assertEqual(restored[2]["default"], "plain text")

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
        self.assertEqual(_stored_variable(data, "file").text(), "one")

    def test_repeated_save_reuses_the_archive_index(self):
        from isoxya.project import archive as project_archive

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
        from isoxya.project import archive as project_archive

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

    def test_archive_version_must_be_one(self):
        with zipfile.ZipFile(self.path, "w") as archive:
            archive.writestr("manifest.json", json.dumps({
                "format": "isoxya-project", "version": 2,
            }))
            archive.writestr("project.json", json.dumps({
                "schema_version": 1, "actions": [], "variables": {},
                "webdriver_config": {},
            }))
        with self.assertRaisesRegex(ValueError, "archive version"):
            read_archive(self.path)

    def test_archive_manifest_is_required(self):
        with zipfile.ZipFile(self.path, "w") as archive:
            archive.writestr("project.json", json.dumps({
                "schema_version": 1, "actions": [], "variables": {},
                "webdriver_config": {},
            }))
        with self.assertRaisesRegex(ValueError, "manifest"):
            read_archive(self.path)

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

    def test_chat_is_validated_and_pending_tools_are_closed(self):
        self.assertTrue(save_app_state(
            self.path, [], {}, DEFAULT_WEBDRIVER_CONFIG, chat=[
                "not a message",
                {"role": "user", "content": ""},
                {"role": "assistant", "content": "Hello"},
                {"role": "tool", "name": "run_command", "status": "running",
                 "arguments": {}},
            ]))
        _actions, _variables, _config, _locked, chat = load_app_state(
            self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
        self.assertEqual([message["role"] for message in chat],
                         ["assistant", "tool"])
        self.assertEqual(chat[1]["status"], "cancelled")


class ProjectNameTest(unittest.TestCase):
    def test_safe_names(self):
        for name in ("project", "my project", "release-1.2"):
            self.assertTrue(is_safe_project_name(name), name)
        for name in ("", ".", "..", " leading", "trailing ", ".hidden",
                     "a/b", "a\\b", "../escape"):
            self.assertFalse(is_safe_project_name(name), name)

    def test_extension_is_stripped_once(self):
        self.assertEqual(strip_project_extension("a.isy"), "a")
        self.assertEqual(strip_project_extension("a.isy.isy"),
                         "a.isy")
        self.assertEqual(strip_project_extension("a"), "a")


if __name__ == "__main__":
    unittest.main()
