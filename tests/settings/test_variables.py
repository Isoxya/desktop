# -*- coding: utf-8 -*-
"""The variable domain model is headless and must keep its exact behavior."""

import unittest

from isoxya import variables as v


class VariableNameTest(unittest.TestCase):
    def test_spaces_become_underscores(self):
        self.assertEqual(v.normalize_name("  My  Name "), "My_Name")
        self.assertEqual(v.normalize_name("count"), "count")

    def test_name_problems(self):
        self.assertEqual(v.name_problem("my name"), "")
        self.assertTrue(v.name_problem(""))
        self.assertTrue(v.name_problem("a.b"))
        self.assertTrue(v.name_problem("a/b"))
        self.assertTrue(v.name_problem("a\\b"))

    def test_file_paths_become_variable_names(self):
        self.assertEqual(v.name_from_path("/tmp/My File.txt"),
                         "my_file_txt")
        self.assertEqual(v.name_from_path("/tmp/2026 Report"),
                         "var_2026_report")
        self.assertEqual(v.name_from_path("/tmp/.hidden"), "_hidden")
        self.assertEqual(v.name_from_path("/"), "file")
        self.assertEqual(v.name_from_path("/", "folder"), "folder")


class VariableTypeLabelTest(unittest.TestCase):
    def test_numeric_types_have_unambiguous_menu_labels(self):
        labels = dict(zip(v.FILE_TYPE_MENU, v.TYPE_MENU_LABELS))
        self.assertEqual(labels["integer"], "Whole number")
        self.assertEqual(labels["float"], "Decimal number")
        self.assertEqual(v.BY_NAME["integer"].label, "Whole number")
        self.assertEqual(v.BY_NAME["float"].label, "Decimal number")

    def test_menu_positions_match_named_types(self):
        file_value = v.FileValue.from_text("notes.txt", "hello")
        self.assertEqual(v.type_from_menu(v.menu_index_for_value(file_value)),
                         "file")
        self.assertEqual(v.type_from_menu(v.menu_index_for_value({})),
                         "dictionary")
        self.assertEqual(v.type_from_menu(v.menu_index_for_value(True)),
                         "boolean")

    def test_menu_positions_follow_accepted_value_classes(self):
        self.assertEqual(
            v.type_from_menu(v.menu_index_for_types((list,))), "list")
        self.assertEqual(
            v.type_from_menu(v.menu_index_for_types((dict,))), "dictionary")
        self.assertEqual(
            v.type_from_menu(v.menu_index_for_types((int, float))), "integer")
        self.assertEqual(
            v.type_from_menu(v.menu_index_for_types((bool,))), "boolean")
        self.assertEqual(
            v.type_from_menu(v.menu_index_for_types((v.FileValue,))), "file")
        self.assertEqual(
            v.type_from_menu(v.menu_index_for_types(None)), "string")

    def test_type_labels_read_from_values_and_classes(self):
        self.assertEqual(v.type_label(1), "Whole number")
        self.assertEqual(v.type_label(1.5), "Decimal number")
        self.assertEqual(v.type_label(True), "True or false")
        self.assertEqual(v.type_class_label(int), "Whole number")
        self.assertEqual(v.type_class_label(float), "Decimal number")
        file_value = v.FileValue.from_text("notes.txt", "hello")
        self.assertEqual(v.type_label(file_value), "File")
        self.assertEqual(v.type_class_label(v.FileValue), "File")
        self.assertEqual(v.describe(file_value), "notes.txt (5 bytes)")

    def test_file_values_are_not_parsed_as_text(self):
        file_value = v.FileValue.from_text("notes.txt", "hello")
        with self.assertRaises(v.VariableError):
            v.parse_like("new text", file_value)

    def test_numeric_parse_errors_use_menu_labels(self):
        with self.assertRaises(v.VariableError) as raised:
            v.parse_value("integer", "many")
        self.assertIn("whole number", str(raised.exception))
        with self.assertRaises(v.VariableError) as raised:
            v.parse_value("float", "many")
        self.assertIn("decimal number", str(raised.exception))


class PathTest(unittest.TestCase):
    def test_dotted_and_bracketed_paths(self):
        self.assertEqual(v.path_parts("@data.users[0].name"),
                         ["data", "users", 0, "name"])
        self.assertEqual(v.path_parts('@data["first name"]'),
                         ["data", "first name"])

    def test_dynamic_subscripts_stay_references(self):
        parts = v.reference_parts("@items[@i]")
        self.assertEqual(parts[0], "items")
        self.assertIsInstance(parts[1], v.VariableRef)
        self.assertEqual(parts[1].expression, "@i")

    def test_quoted_subscript_is_literal(self):
        parts = v.reference_parts('@data["@key"]')
        self.assertEqual(parts, ["data", "@key"])

    def test_reference_span_covers_nested_subscripts(self):
        text = "x @items[@i].name y"
        self.assertEqual(v.reference_span(text, 2), text.index(" y"))
        self.assertEqual(v.reference_span(text, 0), 0)

    def test_format_path_round_trips(self):
        parts = ["data", "users", 0, "first name"]
        self.assertEqual(v.format_path(parts), "data[users][0]['first name']")
        self.assertEqual(v.path_parts(v.format_path(parts)), parts)

    def test_creation_target(self):
        self.assertEqual(v.creation_target("@data.a.b"),
                         (["data", "a"], "b", False))
        self.assertEqual(v.creation_target("@items[]"),
                         (["items"], None, True))
        with self.assertRaises(v.VariableError):
            v.creation_target("@[]")


class VariableTreeTest(unittest.TestCase):
    def test_find_variable_by_path_short_name_and_list_index(self):
        variables = {"cfg": {"email": "a@b.c"}, "items": ["first"]}
        parent, key, value = v.find_variable(variables, "@cfg.email")
        self.assertIs(parent, variables["cfg"])
        self.assertEqual((key, value), ("email", "a@b.c"))

        _parent, _key, short = v.find_variable(variables, "email")
        self.assertEqual(short, "a@b.c")

        _parent, key, value = v.find_variable(variables, "items[0]")
        self.assertEqual((key, value), (0, "first"))

        with self.assertRaises(v.VariablePathError):
            v.find_variable(variables, "missing")

    def test_variable_add_target_chooses_a_dictionary_key_or_list_end(self):
        variables = {"cfg": {}, "items": []}
        container, key, is_list, parts = v.variable_add_target(
            variables, "cfg.email")
        self.assertIs(container, variables["cfg"])
        self.assertEqual((key, is_list, parts), ("email", False, ["cfg"]))

        container, key, is_list, parts = v.variable_add_target(
            variables, "items[]")
        self.assertIs(container, variables["items"])
        self.assertEqual((key, is_list, parts), (0, True, ["items"]))

        variables["cfg"]["email"] = "taken"
        with self.assertRaises(v.VariablePathError):
            v.variable_add_target(variables, "cfg.email")


class VariableListTest(unittest.TestCase):
    def test_item_names_follow_inserts_and_removals(self):
        items = v.VariableList(["a", "b"], item_names=["first", "second"])
        v.insert_list_item(items, 1, "x", "named")
        self.assertEqual(items, ["a", "x", "b"])
        self.assertEqual(items.item_names, ["first", "named", "second"])

        value, name = v.pop_list_item(items, 1)
        self.assertEqual((value, name), ("x", "named"))
        self.assertEqual(items.item_names, ["first", "second"])

    def test_copy_keeps_names(self):
        items = v.VariableList(["a"], item_names=["named"])
        clone = items.copy()
        self.assertEqual(clone, ["a"])
        self.assertEqual(clone.item_names, ["named"])

    def test_list_names_round_trip_through_plain_json(self):
        value = {
            "items": v.VariableList(["a", "b"], item_names=[None, "second"]),
        }
        names = v.list_names(value)
        self.assertEqual(names, {"items": [None, "second"]})

        rebuilt = v.as_variable_lists(
            {"items": ["a", "b"]}, names)
        self.assertEqual(rebuilt["items"].item_names, [None, "second"])

    def test_walk_path_to_and_holds_value(self):
        child = {"deep": True}
        value = {"data": {"child": child}, "items": ["x"]}
        self.assertEqual(v.path_to(value, child), ["data", "child"])
        self.assertTrue(v.holds_value(value, child))
        self.assertFalse(v.holds_value(value, {"other": True}))
        self.assertEqual(
            [path for path, _ in v.walk(value)],
            ["data", "data[child]", "data[child][deep]", "items", "items[0]"])


if __name__ == "__main__":
    unittest.main()
