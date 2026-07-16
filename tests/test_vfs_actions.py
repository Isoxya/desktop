# -*- coding: utf-8 -*-
"""The virtual filesystem, its disk bridges, and the data actions."""

import os
import queue
import tempfile
import unittest
from pathlib import Path

from webstudio.actions.registry import new_action
from webstudio.actions.runtime.execution.errors import ActionError
from webstudio.actions.runtime.interpreter import execute_actions
from webstudio.actions.runtime.vfs import home_path, is_virtual, virtual_path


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

    def test_write_copy_list_move_and_delete(self):
        self.run_actions([
            make("Write_Text_File", path="out/a.txt", content="hello"),
            make("Append_Text_File", path="out/a.txt", content=" world"),
            make("Copy_File", source="out/a.txt", destination="out/b.txt"),
            make("List_Folder", folder="out", save_to="items"),
            make("File_Info", path="out/a.txt", save_to="info"),
            make("Create_Folder", path="archive"),
            make("Move_File", source="out/b.txt", destination="archive/b.txt"),
            make("Delete_File", path="out/a.txt"),
            make("Path_Operation", operation="Join", path="out",
                 join_name="c.txt", save_to="joined"),
        ])
        self.assertEqual(self.variables["items"],
                         ["vfs:///out/a.txt", "vfs:///out/b.txt"])
        self.assertEqual(self.variables["info"]["size"], 11)
        self.assertTrue(self.variables["info"]["is_file"])
        self.assertEqual(self.variables["joined"], "vfs:///out/c.txt")

    def test_binary_round_trip(self):
        self.run_actions([
            make("Write_Binary_File", path="data.bin",
                 content="aGVsbG8="),
            make("File_Info", path="data.bin", save_to="info"),
        ])
        self.assertEqual(self.variables["info"]["size"], 5)

    def test_save_to_disk_creates_folders_and_never_overwrites(self):
        with tempfile.TemporaryDirectory(dir=os.path.expanduser("~")) as home:
            relative = os.path.relpath(home, os.path.expanduser("~"))
            destination = "/" + relative + "/nested/report.txt"
            self.variables["report"] = "vfs:///report.txt"
            with self.assertRaises(ActionError):
                self.run_actions([
                    make("Write_Text_File", path="report.txt", content="one"),
                    make("Save_to_Disk", variable="@report",
                         path=destination),
                    make("Save_to_Disk", variable="@report",
                         path=destination),
                ])
            target = os.path.join(home, "nested", "report.txt")
            self.assertEqual(Path(target).read_text(encoding="utf-8"), "one")

    def test_editing_a_project_asset_uses_a_run_copy(self):
        with tempfile.TemporaryDirectory(dir=os.path.expanduser("~")) as home:
            relative = os.path.relpath(home, os.path.expanduser("~"))
            asset = os.path.join(home, "asset.txt")
            Path(asset).write_text("old", encoding="utf-8")
            self.variables["asset"] = asset
            self.run_actions([
                make("Write_Text_File", path="@asset", content="new"),
                make("Append_Text_File", path="@asset", content="!"),
                make("Save_to_Disk", variable="@asset",
                     path="/" + relative + "/edited.txt"),
            ])
            self.assertEqual(Path(asset).read_text(encoding="utf-8"), "old")
            self.assertEqual(
                Path(os.path.join(home, "edited.txt")).read_text(
                    encoding="utf-8"),
                "new!")

    def test_load_from_disk_imports_a_file(self):
        with tempfile.TemporaryDirectory(dir=os.path.expanduser("~")) as home:
            source = os.path.join(home, "note.txt")
            Path(source).write_text("hello", encoding="utf-8")
            relative = os.path.relpath(source, os.path.expanduser("~"))
            self.run_actions([
                make("Load_from_Disk", path="/" + relative,
                     load_as="File", save_to="imported"),
                make("File_Info", path="@imported", save_to="info"),
            ])
        self.assertTrue(is_virtual(self.variables["imported"]))
        self.assertEqual(self.variables["info"]["size"], 5)

    def test_save_formats_and_export(self):
        with tempfile.TemporaryDirectory(dir=os.path.expanduser("~")) as home:
            relative = os.path.relpath(home, os.path.expanduser("~"))
            self.variables["data"] = {"name": "Ada"}
            self.run_actions([
                make("Save_as_JSON", variable="@data", path="out/report",
                     save_to="json_path"),
                make("Save_as_CSV", variable="@data", path="out/report",
                     save_to="csv_path"),
                make("Save_to_Disk", variable="@json_path",
                     path="/" + relative + "/report.json"),
                make("Save_to_Disk", variable="@csv_path",
                     path="/" + relative + "/report.csv"),
            ])
            self.assertEqual(
                Path(os.path.join(home, "report.json")).read_text(
                    encoding="utf-8"),
                '{\n    "name": "Ada"\n}')
            self.assertEqual(
                Path(os.path.join(home, "report.csv")).read_text(
                    encoding="utf-8"),
                "name\nAda\n")

    def test_export_can_rename_or_skip_an_existing_file(self):
        with tempfile.TemporaryDirectory(dir=os.path.expanduser("~")) as home:
            relative = os.path.relpath(home, os.path.expanduser("~"))
            destination = "/" + relative + "/report.txt"
            self.variables["report"] = "vfs:///report.txt"
            self.run_actions([
                make("Write_Text_File", path="report.txt", content="one"),
                make("Save_to_Disk", variable="@report", path=destination),
                make("Save_to_Disk", variable="@report", path=destination,
                     on_exists="Rename"),
                make("Save_to_Disk", variable="@report", path=destination,
                     on_exists="Skip"),
            ])
            self.assertTrue(Path(
                os.path.join(home, "report.txt")).is_file())
            self.assertTrue(Path(
                os.path.join(home, "report (2).txt")).is_file())
            self.assertFalse(Path(
                os.path.join(home, "report (3).txt")).exists())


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


if __name__ == "__main__":
    unittest.main()
