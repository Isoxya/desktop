# -*- coding: utf-8 -*-
"""The virtual filesystem, its disk bridges, and the data actions."""

import json
import os
import queue
import tempfile
import unittest
from pathlib import Path

from webstudio.actions.registry import new_action
from webstudio.actions.runtime.execution.errors import ActionError
from webstudio.actions.runtime.interpreter import execute_actions
from webstudio.actions.runtime.vfs import home_path, virtual_path
from webstudio.variables import FileValue


class FakeWindow:
    def __init__(self):
        self.webdriver_config = {}
        self.default_webdriver_config = {"max_loop_iterations": 1000}
        self.ui_queue = queue.Queue()
        self.active_driver = None
        self.active_process = None
        self.stop_requested = False

    def check_pause_and_stop(self):
        return self.stop_requested


def make(action_name, **settings):
    action = new_action(action_name)
    action.update(settings)
    return action


class VfsTest(unittest.TestCase):
    def setUp(self):
        self.window = FakeWindow()
        self.variables = {}

    def run_actions(self, actions):
        execute_actions(self.window, actions, self.variables, None)
        return self.variables

    def test_virtual_paths_cannot_escape_the_run(self):
        self.assertEqual(virtual_path("out/a.txt"), "vfs:///out/a.txt")
        with self.assertRaises(ValueError):
            virtual_path("../outside")

    def test_home_paths_are_rooted_at_home(self):
        home = os.path.expanduser("~")
        self.assertEqual(home_path("/"), home)
        self.assertEqual(home_path("/Documents/report.csv"),
                         os.path.join(home, "Documents", "report.csv"))
        self.assertEqual(home_path("/etc/passwd"),
                         os.path.join(home, "etc", "passwd"))

    def test_write_append_and_describe_file_values(self):
        self.run_actions([
            make("Write_Text_File", path="a.txt", content="hello"),
            make("Append_Text_File", variable="@file", content=" world"),
            make("File_Info", variable="@file", save_to="info"),
        ])
        self.assertIsInstance(self.variables["file"], FileValue)
        self.assertEqual(self.variables["file"].name, "a.txt")
        self.assertEqual(self.variables["file"].text(), "hello world")
        self.assertEqual(self.variables["info"]["size"], 11)
        self.assertEqual(self.variables["info"]["type"], "file")
        self.assertNotIn("path", self.variables["info"])

    def test_binary_round_trip(self):
        self.run_actions([
            make("Write_Binary_File", path="data.bin",
                 content="aGVsbG8="),
            make("File_Info", variable="@file", save_to="info"),
        ])
        self.assertEqual(self.variables["file"].read_bytes(), b"hello")
        self.assertEqual(self.variables["info"]["size"], 5)

    def test_load_from_disk_imports_a_file(self):
        with tempfile.TemporaryDirectory(dir=os.path.expanduser("~")) as home:
            source = os.path.join(home, "note.txt")
            Path(source).write_text("hello", encoding="utf-8")
            relative = os.path.relpath(source, os.path.expanduser("~"))
            self.run_actions([
                make("Load_from_Disk", path="/" + relative,
                     load_as="File", save_to="imported"),
                make("File_Info", variable="@imported", save_to="info"),
            ])
        self.assertIsInstance(self.variables["imported"], FileValue)
        self.assertEqual(self.variables["imported"].text(), "hello")
        self.assertEqual(self.variables["info"]["size"], 5)

    def test_save_to_disk_creates_nested_files_and_never_overwrites(self):
        with tempfile.TemporaryDirectory(dir=os.path.expanduser("~")) as home:
            relative = os.path.relpath(home, os.path.expanduser("~"))
            destination = "/" + relative + "/nested/report.txt"
            with self.assertRaises(ActionError):
                self.run_actions([
                    make("Write_Text_File", path="report.txt", content="one"),
                    make("Save_to_Disk", variable="@file",
                         path=destination),
                    make("Save_to_Disk", variable="@file",
                         path=destination),
                ])
            target = os.path.join(home, "nested", "report.txt")
            self.assertEqual(Path(target).read_text(encoding="utf-8"), "one")

    def test_save_to_disk_folders_use_keys_and_scalar_policy(self):
        with tempfile.TemporaryDirectory(dir=os.path.expanduser("~")) as home:
            relative = os.path.relpath(home, os.path.expanduser("~"))
            self.variables["folder"] = {
                "notes.txt": FileValue.from_text("notes.txt", "hello"),
                "meta": {"count": 2, "title": "Report"},
                "items": [1, 2],
                "empty": None,
                "plain": "text",
            }
            self.run_actions([
                make("Save_to_Disk", variable="@folder",
                     path="/" + relative + "/export"),
            ])
            root = os.path.join(home, "export")
            self.assertEqual(
                Path(root, "notes.txt").read_text(encoding="utf-8"), "hello")
            self.assertEqual(
                Path(root, "meta", "title.txt").read_text(encoding="utf-8"),
                "Report")
            self.assertEqual(
                json.loads(Path(root, "meta", "count.json").read_text()),
                2)
            self.assertEqual(
                json.loads(Path(root, "items.json").read_text()), [1, 2])
            self.assertEqual(
                json.loads(Path(root, "empty.json").read_text()), None)
            self.assertEqual(
                Path(root, "plain.txt").read_text(encoding="utf-8"), "text")

    def test_file_value_name_cannot_escape_a_destination_folder(self):
        with tempfile.TemporaryDirectory(dir=os.path.expanduser("~")) as home:
            relative = os.path.relpath(home, os.path.expanduser("~"))
            self.variables["file"] = FileValue.from_text(
                "../escape.txt", "safe")
            self.run_actions([
                make("Save_to_Disk", variable="@file",
                     path="/" + relative + "/export/"),
            ])
            self.assertEqual(
                Path(os.path.join(home, "export", "escape.txt")).read_text(
                    encoding="utf-8"),
                "safe")
            self.assertFalse(Path(os.path.join(home, "escape.txt")).exists())

    def test_folder_export_detects_generated_name_collisions(self):
        with tempfile.TemporaryDirectory(dir=os.path.expanduser("~")) as home:
            relative = os.path.relpath(home, os.path.expanduser("~"))
            self.variables["folder"] = {
                "same": "text",
                "same.txt": FileValue.from_text("same.txt", "file"),
            }
            with self.assertRaises(ActionError):
                self.run_actions([
                    make("Save_to_Disk", variable="@folder",
                         path="/" + relative + "/export"),
                ])
            self.assertFalse(
                Path(os.path.join(home, "export", "same.txt")).exists())

    def test_export_can_rename_or_skip_an_existing_file(self):
        with tempfile.TemporaryDirectory(dir=os.path.expanduser("~")) as home:
            relative = os.path.relpath(home, os.path.expanduser("~"))
            destination = "/" + relative + "/report.txt"
            self.run_actions([
                make("Write_Text_File", path="report.txt", content="one"),
                make("Save_to_Disk", variable="@file", path=destination),
                make("Save_to_Disk", variable="@file", path=destination,
                     on_exists="Rename"),
                make("Save_to_Disk", variable="@file", path=destination,
                     on_exists="Skip"),
            ])
            self.assertTrue(Path(
                os.path.join(home, "report.txt")).is_file())
            self.assertTrue(Path(
                os.path.join(home, "report (2).txt")).is_file())
            self.assertFalse(Path(
                os.path.join(home, "report (3).txt")).exists())

    def test_save_formats_produce_file_values(self):
        with tempfile.TemporaryDirectory(dir=os.path.expanduser("~")) as home:
            relative = os.path.relpath(home, os.path.expanduser("~"))
            self.variables["data"] = {"name": "Ada"}
            self.run_actions([
                make("Save_as_JSON", variable="@data", save_to="json_file"),
                make("Save_as_CSV", variable="@data", save_to="csv_file"),
                make("Save_to_Disk", variable="@json_file",
                     path="/" + relative + "/report.json"),
                make("Save_to_Disk", variable="@csv_file",
                     path="/" + relative + "/report.csv"),
            ])
            self.assertIsInstance(self.variables["json_file"], FileValue)
            self.assertIsInstance(self.variables["csv_file"], FileValue)
            self.assertEqual(
                Path(os.path.join(home, "report.json")).read_text(
                    encoding="utf-8"),
                '{\n    "name": "Ada"\n}')
            self.assertEqual(
                Path(os.path.join(home, "report.csv")).read_text(
                    encoding="utf-8"),
                "name\nAda\n")


class VariableFileActionTest(unittest.TestCase):
    def setUp(self):
        self.window = FakeWindow()
        self.variables = {}

    def run_actions(self, actions):
        execute_actions(self.window, actions, self.variables, None)

    def test_copy_shares_file_values_and_deep_copies_containers(self):
        file_value = FileValue.from_text("notes.txt", "hello")
        self.variables["folder"] = {"notes.txt": file_value, "count": 2}
        self.run_actions([
            make("Copy_Variable", source="@folder", destination="@backup"),
        ])
        self.assertIsNot(self.variables["backup"], self.variables["folder"])
        self.assertIs(self.variables["backup"]["notes.txt"], file_value)
        self.assertEqual(self.variables["backup"]["notes.txt"].text(), "hello")

    def test_copy_and_move_file_values(self):
        file_value = FileValue.from_text("notes.txt", "hello")
        self.variables["notes"] = file_value
        self.run_actions([
            make("Copy_Variable", source="@notes", destination="@copy"),
            make("Move_Variable", source="@copy", destination="@moved"),
        ])
        self.assertIs(self.variables["notes"], file_value)
        self.assertNotIn("copy", self.variables)
        self.assertIs(self.variables["moved"], file_value)
        self.assertEqual(self.variables["moved"].text(), "hello")

    def test_move_inside_the_same_list(self):
        self.variables["items"] = ["a", "b", "c"]
        self.run_actions([
            make("Move_Variable", source="@items[0]", destination="@items[2]"),
        ])
        self.assertEqual(self.variables["items"], ["b", "c", "a"])

    def test_move_to_an_invalid_negative_index_keeps_the_source(self):
        self.variables["items"] = ["a", "b", "c"]
        with self.assertRaises(ActionError):
            self.run_actions([
                make("Move_Variable", source="@items[0]",
                     destination="@items[-9]"),
            ])
        self.assertEqual(self.variables["items"], ["a", "b", "c"])

    def test_move_to_a_missing_list_index_keeps_the_source(self):
        self.variables["source"] = ["a", "b"]
        self.variables["destination"] = ["c"]
        with self.assertRaises(ActionError):
            self.run_actions([
                make("Move_Variable", source="@source[0]",
                     destination="@destination[4]"),
            ])
        self.assertEqual(self.variables["source"], ["a", "b"])
        self.assertEqual(self.variables["destination"], ["c"])

    def test_move_into_itself_is_refused_without_changing_the_source(self):
        self.variables["folder"] = {"a": 1}
        with self.assertRaises(ActionError):
            self.run_actions([
                make("Move_Variable", source="@folder",
                     destination="@folder[c]"),
            ])
        self.assertEqual(self.variables["folder"], {"a": 1})

    def test_legacy_delete_file_writes_back_to_a_migrated_variable(self):
        file_value = FileValue.from_text("notes.txt", "hello")
        self.variables["file"] = file_value
        self.run_actions([
            make("Delete_File", path="@file"),
        ])
        self.assertNotIn("file", self.variables)

    def test_legacy_delete_file_removes_multiple_list_items(self):
        self.variables["items"] = [
            FileValue.from_text("one.txt", "one"),
            FileValue.from_text("two.txt", "two"),
        ]
        self.run_actions([
            make("Delete_File", path="@items[0]"),
            make("Delete_File", path="@items[0]"),
        ])
        self.assertEqual(self.variables["items"], [])

    def test_delete_removes_files_and_container_items(self):
        file_value = FileValue.from_text("notes.txt", "hello")
        self.variables["file"] = file_value
        self.variables["items"] = ["a", file_value]
        self.variables["folder"] = {"notes.txt": file_value, "count": 2}
        self.run_actions([
            make("Delete_Variable", variable="@file"),
            make("Delete_Variable", variable="@items[1]"),
            make("Delete_Variable", variable="@folder[notes.txt]"),
        ])
        self.assertNotIn("file", self.variables)
        self.assertEqual(self.variables["items"], ["a"])
        self.assertEqual(self.variables["folder"], {"count": 2})


class DataActionTest(unittest.TestCase):
    def setUp(self):
        self.window = FakeWindow()
        self.variables = {}

    def run_actions(self, actions):
        execute_actions(self.window, actions, self.variables, None)

    def test_json_and_csv_parsing(self):
        self.run_actions([
            make("Parse_JSON", source='{"users": [{"name": "Ada"}]}',
                 path="users[0].name", save_to="name"),
            make("Parse_CSV", source="name,role\nAda,admin\n",
                 save_to="rows"),
        ])
        self.assertEqual(self.variables["name"], "Ada")
        self.assertEqual(self.variables["rows"],
                         [{"name": "Ada", "role": "admin"}])

    def test_string_list_and_dictionary_operations(self):
        self.variables["items"] = ["b", "a", "b"]
        self.variables["data"] = {"a": 1}
        self.run_actions([
            make("String_Operation", operation="Replace", text="a-b",
                 search="-", replace="/", save_to="text"),
            make("String_Operation", operation="Split", text="a,b",
                 search=",", separator=",", save_to="parts"),
            make("List_Operation", list="@items", operation="Unique",
                 save_to="unique"),
            make("List_Operation", list="@items", operation="Sort",
                 save_to="sorted"),
            make("Dictionary_Operation", dictionary="@data",
                 operation="Keys", save_to="keys"),
        ])
        self.assertEqual(self.variables["text"], "a/b")
        self.assertEqual(self.variables["parts"], ["a", "b"])
        self.assertEqual(self.variables["unique"], ["b", "a"])
        self.assertEqual(self.variables["sorted"], ["a", "b", "b"])
        self.assertEqual(self.variables["keys"], ["a"])

    def test_dates_and_paths(self):
        self.run_actions([
            make("Date_Time", operation="Parse", value="2026-11-04",
                 save_to="parsed"),
            make("Date_Time", operation="Format", value="2026-11-04",
                 output_format="%d/%m/%Y", save_to="formatted"),
            make("Date_Time", operation="Add", value="2026-11-04",
                 amount=2, unit="days", save_to="added"),
            make("Path_Operation", operation="Extension",
                 path="reports/a.csv", save_to="ext"),
        ])
        self.assertEqual(self.variables["parsed"], "2026-11-04T00:00:00")
        self.assertEqual(self.variables["formatted"], "04/11/2026")
        self.assertEqual(self.variables["added"], "2026-11-06T00:00:00")
        self.assertEqual(self.variables["ext"], ".csv")


class SqliteActionTest(unittest.TestCase):
    def test_query_and_execute(self):
        window = FakeWindow()
        variables = {}
        execute_actions(window, [
            make("SQLite_Execute", database="test.db",
                 sql="CREATE TABLE items (name TEXT)"),
            make("SQLite_Execute", database="test.db",
                 sql="INSERT INTO items (name) VALUES (?)",
                 parameters='["Ada"]', save_to="inserted"),
            make("SQLite_Query", database="test.db",
                 sql="SELECT name FROM items", save_to="rows"),
        ], variables, None)
        self.assertEqual(variables["inserted"]["rows_affected"], 1)
        self.assertEqual(variables["rows"], [{"name": "Ada"}])

    def test_database_file_value_round_trip(self):
        window = FakeWindow()
        variables = {}
        execute_actions(window, [
            make("SQLite_Execute", database="", database_name="test.db",
                 sql="CREATE TABLE items (name TEXT)",
                 save_database_to="@db"),
            make("SQLite_Execute", database="@db",
                 sql="INSERT INTO items (name) VALUES (?)",
                 parameters='["Ada"]', save_database_to="@db",
                 save_to="inserted"),
            make("SQLite_Query", database="@db",
                 sql="SELECT name FROM items", save_database_to="@db",
                 save_to="rows"),
        ], variables, None)
        self.assertIsInstance(variables["db"], FileValue)
        self.assertEqual(variables["inserted"]["rows_affected"], 1)
        self.assertEqual(variables["rows"], [{"name": "Ada"}])
        self.assertGreater(variables["db"].size, 0)


if __name__ == "__main__":
    unittest.main()
