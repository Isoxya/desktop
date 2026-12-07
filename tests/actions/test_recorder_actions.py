# -*- coding: utf-8 -*-
"""Iframe-aware recorder/eyedropper payloads and frame switch actions."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.support import REPO_ROOT, require_gtk
from isoxya.ui.browser import frame_scripts
from isoxya.ui.browser.recorder_actions import (
    drop_empty_frame_switches,
    flatten_actions,
    format_frame_path,
    frame_switch_actions,
    normalize_frame_path,
    parse_coordinate_axis_payload,
    parse_coordinate_move_payload,
    parse_coordinate_pick_payload,
    parse_eyedropper_payload,
    parse_recorded_event,
    wrap_action_with_frame,
)


@require_gtk
class RecorderPreferencesPageTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = os.path.join(self.directory.name, "app_settings.json")
        from isoxya.settings import storage
        self.patch = patch.object(storage, "APP_SETTINGS_PATH", self.path)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_toggling_a_recorder_filter_saves_an_app_preference(self):
        from isoxya.settings.recorder_preferences import (
            save_recorder_ignore_actions,
        )
        from isoxya.ui.settings.pages.recorder import RecorderPage

        class Parent:
            def __init__(self):
                self.commands = []

            def run_edit_command(self, *args, **kwargs):
                self.commands.append((args, kwargs))

        # Start from an explicit "record everything" list so this test covers
        # direct persistence rather than the installation defaults.
        save_recorder_ignore_actions([])
        parent = Parent()
        page = RecorderPage(parent)
        page.build_page()

        page.recorder_ignored["Press_Key"].set_active(True)
        page.recorder_ignored["Type_Text"].set_active(True)

        data = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertEqual(
            data["recorder_preferences"]["ignore_actions"],
            ["Press_Key", "Type_Text"])
        self.assertEqual(parent.commands, [])

        page.recorder_ignored["Press_Key"].set_active(False)
        data = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertEqual(
            data["recorder_preferences"]["ignore_actions"], ["Type_Text"])

    def test_page_starts_with_the_installation_filters(self):
        from isoxya.ui.settings.pages.recorder import RecorderPage

        class Parent:
            pass

        page = RecorderPage(Parent())
        page.build_page()
        for name in ("Hover_Coordinates", "Hover_Over_Element",
                     "Scroll_by_Pixels"):
            self.assertTrue(page.recorder_ignored[name].get_active(), name)

        page.recorder_ignored["Hover_Over_Element"].set_active(False)
        data = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertEqual(
            data["recorder_preferences"]["ignore_actions"],
            ["Hover_Coordinates", "Scroll_by_Pixels"])

    def test_page_lists_every_coordinate_action(self):
        from isoxya.ui.settings.pages.recorder import RecorderPage

        class Parent:
            pass

        page = RecorderPage(Parent())
        page.build_page()
        for name in ("Click_Coordinates", "Hover_Coordinates", "Press_Keys",
                     "Drag_and_Drop_Coordinates"):
            self.assertIn(name, page.recorder_ignored)
        self.assertTrue(
            page.recorder_ignored["Hover_Coordinates"].get_active())


class RecorderActionsTest(unittest.TestCase):
    def test_frame_path_uses_a_name_or_an_index(self):
        path = normalize_frame_path([
            {"index": 0, "name": ""},
            {"index": 2, "name": "checkout"},
        ])
        self.assertEqual(path, [
            {"index": 0, "name": ""},
            {"index": 2, "name": "checkout"},
        ])
        self.assertEqual(format_frame_path(path), "0 > checkout")

    def test_numeric_frame_names_use_the_index(self):
        path = normalize_frame_path([{"index": 3, "name": "3"}])
        self.assertEqual(format_frame_path(path), "3")

    def test_invalid_frame_steps_are_ignored(self):
        self.assertEqual(normalize_frame_path(None), [])
        self.assertEqual(normalize_frame_path(["0"]), [])
        self.assertEqual(normalize_frame_path([{"index": "bad"}]), [])
        self.assertEqual(
            normalize_frame_path([{"index": -1, "name": "  "}]), [])

    def test_wrap_action_brackets_the_element_action(self):
        action = {"name": "Press_Element", "locator_value": "//button"}
        path = [{"index": 0, "name": ""}, {"index": 1, "name": "inner"}]
        wrapped = wrap_action_with_frame(action, path)
        self.assertEqual([item["name"] for item in wrapped], [
            "Switch_to_Frame",
            "Switch_to_Frame",
            "Press_Element",
            "Switch_to_Parent_Frame",
            "Switch_to_Parent_Frame",
        ])
        self.assertEqual(wrapped[0]["frame"], "0")
        self.assertEqual(wrapped[1]["frame"], "inner")
        self.assertEqual(wrapped[2], action)

    def test_no_frame_path_leaves_the_action_alone(self):
        action = {"name": "Scroll_by_Pixels", "x": 10, "y": 20}
        self.assertEqual(wrap_action_with_frame(action, []), [action])
        self.assertEqual(frame_switch_actions([], enter=True), [])

    def test_flatten_actions_accepts_frame_wrapped_batches(self):
        action = {"name": "Press_Element", "locator_value": "//button"}
        path = [{"index": 0, "name": ""}]
        wrapped = wrap_action_with_frame(action, path)
        flat = flatten_actions([wrapped, [action], None, "ignored"])
        self.assertEqual([item["name"] for item in flat], [
            "Switch_to_Frame",
            "Press_Element",
            "Switch_to_Parent_Frame",
            "Press_Element",
        ])

    def test_empty_frame_switch_pairs_are_dropped(self):
        enter = {"name": "Switch_to_Frame", "frame": "0"}
        exit = {"name": "Switch_to_Parent_Frame"}
        action = {"name": "Press_Element", "locator_value": "//button"}

        self.assertEqual(
            drop_empty_frame_switches([enter, exit, action]), [action])
        self.assertEqual(
            drop_empty_frame_switches([enter, exit, enter, exit]), [])
        self.assertEqual(
            drop_empty_frame_switches([enter, action, exit]), [enter, action, exit])

    def test_nested_empty_frame_paths_are_dropped(self):
        outer_enter = {"name": "Switch_to_Frame", "frame": "outer"}
        inner_enter = {"name": "Switch_to_Frame", "frame": "inner"}
        inner_exit = {"name": "Switch_to_Parent_Frame"}
        outer_exit = {"name": "Switch_to_Parent_Frame"}
        action = {"name": "Press_Element", "locator_value": "//button"}

        self.assertEqual(
            drop_empty_frame_switches(
                [outer_enter, inner_enter, inner_exit, outer_exit]),
            [])
        self.assertEqual(
            drop_empty_frame_switches(
                [outer_enter, inner_enter, action, inner_exit, outer_exit]),
            [outer_enter, inner_enter, action, inner_exit, outer_exit])

    def test_parse_recorded_event_reads_json_objects(self):
        raw = json.dumps({"type": "click", "selector": "#go",
                          "frame_path": [{"index": 0, "name": ""}]})
        data = parse_recorded_event(raw)
        self.assertEqual(data["type"], "click")
        self.assertEqual(data["frame_path"], [{"index": 0, "name": ""}])
        self.assertIsNone(parse_recorded_event("not json"))

    def test_parse_eyedropper_json_payload(self):
        raw = json.dumps({
            "locator": "//*[@id='go']",
            "by": "XPath",
            "frame_path": [{"index": 1, "name": "checkout"}],
        })
        locator, method, path = parse_eyedropper_payload(raw)
        self.assertEqual(locator, "//*[@id='go']")
        self.assertEqual(method, "XPath")
        self.assertEqual(path, [{"index": 1, "name": "checkout"}])

    def test_parse_eyedropper_double_encoded_payload(self):
        double = json.dumps(json.dumps({"locator": "//*[@id='double']"}))
        self.assertEqual(parse_eyedropper_payload(double)[0],
                         "//*[@id='double']")

    def test_parse_eyedropper_ignores_non_objects(self):
        locator, method, path = parse_eyedropper_payload(
            "//*[@id='plain']", "CSS Selector")
        self.assertEqual(locator, "")
        self.assertEqual(method, "CSS Selector")
        self.assertEqual(path, [])

    def test_parse_coordinate_pick_payload(self):
        raw = json.dumps({
            "axis": "y",
            "value": 45,
            "x": 123.6,
            "y": 45.2,
            "frame_path": [{"index": 0, "name": "canvas"}],
        })
        x, y, axis, path = parse_coordinate_pick_payload(raw)
        self.assertEqual((x, y, axis), (124, 45, "Y"))
        self.assertEqual(path, [{"index": 0, "name": "canvas"}])

    def test_parse_coordinate_pick_payload_defaults_and_rejects_bad_values(self):
        x, y, axis, path = parse_coordinate_pick_payload(
            json.dumps({"x": 12, "y": 34}), "y")
        self.assertEqual((x, y, axis, path), (12, 34, "Y", []))
        self.assertEqual(
            parse_coordinate_pick_payload(json.dumps({
                "x": 1, "y": 2, "axis": "diagonal"})), (1, 2, "X", []))
        self.assertIsNone(parse_coordinate_pick_payload("not json"))
        self.assertIsNone(parse_coordinate_pick_payload(
            json.dumps({"x": "bad", "y": 2})))

    def test_parse_coordinate_move_payload(self):
        raw = json.dumps({
            "type": "move",
            "axis": "y",
            "x": 123.6,
            "y": 45.2,
            "viewport_width": 1024,
            "viewport_height": 720,
        })
        self.assertEqual(
            parse_coordinate_move_payload(raw), (124, 45, "Y", 1024.0, 720.0))
        self.assertEqual(
            parse_coordinate_move_payload(json.dumps({
                "type": "move", "x": 1, "y": 2})),
            (1, 2, "X", 0.0, 0.0))
        self.assertIsNone(parse_coordinate_move_payload(
            json.dumps({"x": 1, "y": 2})))
        self.assertIsNone(parse_coordinate_move_payload("not json"))

    def test_parse_coordinate_axis_payload(self):
        self.assertEqual(
            parse_coordinate_axis_payload(
                json.dumps({"type": "axis", "axis": "y"})), "Y")
        self.assertEqual(
            parse_coordinate_axis_payload(
                json.dumps({"type": "axis", "axis": "X"})), "X")
        self.assertIsNone(parse_coordinate_axis_payload(
            json.dumps({"type": "axis", "axis": "diagonal"})))
        self.assertIsNone(parse_coordinate_axis_payload(
            json.dumps({"x": 1, "y": 2})))
        self.assertIsNone(parse_coordinate_axis_payload("not json"))

    def test_coordinate_overlay_only_shows_x_and_y(self):
        from isoxya.ui.browser.coordinate_overlay import (
            BrowserCoordinateOverlayMixin,
            coordinate_overlay_field_texts,
            map_coordinate_to_overlay,
        )
        texts = coordinate_overlay_field_texts(270, 410)
        self.assertEqual(texts, {"x": "X:270.0", "y": "Y:410.0"})
        for removed in ("P:", "Xv", "Yv", "Prs", "Size"):
            self.assertNotIn(removed, " ".join(texts.values()))
        self.assertEqual(
            map_coordinate_to_overlay(
                512, 360, 1024, 720, 10, 20, 512, 360),
            (266.0, 200.0))
        self.assertEqual(
            map_coordinate_to_overlay(10, 20, 0, 0, 4, 5, 100, 200),
            (14.0, 25.0))

        class Canvas:
            queued = 0

            def queue_draw(self):
                self.queued += 1

        class Label:
            def __init__(self):
                self.classes = set()

            def add_css_class(self, name):
                self.classes.add(name)

            def remove_css_class(self, name):
                self.classes.discard(name)

        class Overlay(BrowserCoordinateOverlayMixin):
            pass

        overlay = Overlay()
        overlay.coordinate_picker_overlay_active = True
        overlay.coordinate_picker_overlay_canvas = Canvas()
        overlay.coordinate_picker_overlay_labels = {
            "x": Label(), "y": Label()}
        overlay._sync_coordinate_picker_overlay_axis("Y")
        self.assertNotIn(
            "coordinate-picker-overlay-cell-active",
            overlay.coordinate_picker_overlay_labels["x"].classes)
        self.assertIn(
            "coordinate-picker-overlay-cell-active",
            overlay.coordinate_picker_overlay_labels["y"].classes)
        overlay.on_coordinate_picker_overlay_motion(None, 256.5, 144.25)
        self.assertEqual(
            overlay.coordinate_picker_overlay_widget_point,
            (256.5, 144.25))
        self.assertEqual(
            overlay._coordinate_picker_overlay_draw_point(800, 600),
            (256.5, 144.25))
        self.assertEqual(overlay.coordinate_picker_overlay_canvas.queued, 1)

    def test_apply_mode_javascript_quotes_the_selector(self):
        js = frame_scripts.apply_mode_js(True, False, 'CSS "Selector"')
        self.assertIn("recorder: true", js)
        self.assertIn("eyedropper: false", js)
        self.assertIn("flush: true", js)
        self.assertIn(json.dumps('CSS "Selector"'), js)
        self.assertIn("window.__isoxyaApplyMode", js)
        quiet = frame_scripts.apply_mode_js(False, False, "XPath", flush=False)
        self.assertIn("flush: false", quiet)

    def test_apply_mode_javascript_keeps_the_eyedropper_selector_separate(self):
        js = frame_scripts.apply_mode_js(
            True, True, "XPath", eyedropper_method="CSS Selector")
        self.assertIn(json.dumps("XPath"), js)
        self.assertIn(f"eyedropper_method: {json.dumps('CSS Selector')}", js)
        self.assertIn("__eyedropperBy", frame_scripts.FRAME_SCRIPT)
        self.assertIn("var method = window.__eyedropperBy", frame_scripts.FRAME_SCRIPT)

    def test_apply_mode_javascript_carries_coordinate_recording(self):
        js = frame_scripts.apply_mode_js(True, False, coordinates=True)
        self.assertIn("coordinates: true", js)
        self.assertIn("__isoxyaCoordinates", frame_scripts.FRAME_SCRIPT)
        self.assertIn("__isoxyaCoordinates", js)

    def test_apply_mode_javascript_carries_coordinate_picker_state(self):
        js = frame_scripts.apply_mode_js(
            False, False, coordinate_picker=True, coordinate_picker_axis="y")
        self.assertIn("coordinate_picker: true", js)
        self.assertIn(f"coordinate_picker_axis: {json.dumps('Y')}", js)
        self.assertIn("__coordinatePickerEnabled", frame_scripts.FRAME_SCRIPT)
        self.assertIn("__coordinatePickerAxis", frame_scripts.FRAME_SCRIPT)
        invalid = frame_scripts.apply_mode_js(
            False, False, coordinate_picker_axis="sideways")
        self.assertIn(f"coordinate_picker_axis: {json.dumps('X')}", invalid)

    def test_frame_script_carries_the_iframe_bridge(self):
        for marker in (
            "__isoxyaFrameBridge",
            "__isoxyaApplyMode",
            "__isoxyaReady",
            "getFramePath",
            "frame_path",
            "recorderHandler",
            "xpathHandler",
            "coordinateHandler",
            "flush: true",
            "__isoxyaRecorderDiscardPending",
            "__isoxyaEnsureEyedropperStyle",
        ):
            self.assertIn(marker, frame_scripts.FRAME_SCRIPT)

    def test_frame_script_restores_eyedropper_highlight_at_pointer(self):
        script = frame_scripts.FRAME_SCRIPT
        self.assertIn("pointerX", script)
        self.assertIn("pointerY", script)
        self.assertIn("document.addEventListener('mousemove'", script)
        self.assertIn("document.elementFromPoint(pointerX, pointerY)", script)
        self.assertIn("highlightAtPointer()", script)

    def test_frame_script_captures_viewport_coordinates(self):
        script = frame_scripts.FRAME_SCRIPT
        for marker in (
            "__isoxyaCoordinatePickerInjected",
            "postNative('coordinateHandler'",
            "Math.round(Number(e.clientX) || 0)",
            "Math.round(Number(e.clientY) || 0)",
            "axis: axis",
            "value: axis === 'Y' ? y : x",
            "&& !window.__coordinatePickerEnabled",
            "__isoxyaCoordinatePickerSetActive",
            "__isoxya_coordinate_picker_style",
            "isoxya-coordinate-picking",
            "cursor: crosshair !important",
            "type: 'move'",
            "viewport_width: window.innerWidth || 0",
            "viewport_height: window.innerHeight || 0",
            "reportCoordinatePickerMove",
            "setCoordinatePickerAxis",
            "e.code === 'KeyX'",
            "e.code === 'KeyY'",
            "type: 'axis'",
        ):
            self.assertIn(marker, script)
        self.assertNotIn("data:image/svg+xml", script)
        self.assertNotIn("__isoxya_coordinate_picker_ui", script)
        self.assertNotIn("__isoxyaCoordinatePointer", script)

    def test_frame_script_supports_new_event_types(self):
        for marker in (
            "type: 'dblclick'",
            "type: 'contextmenu'",
            "type: 'hover'",
            "type: 'dragstart'",
            "type: 'drop'",
            "type: 'fileinput'",
        ):
            self.assertIn(marker, frame_scripts.FRAME_SCRIPT)

    def test_frame_script_records_file_input(self):
        self.assertIn("target.tagName === 'INPUT' && target.type === 'file'",
                      frame_scripts.FRAME_SCRIPT)

    def test_frame_script_excludes_file_input_from_input_handler(self):
        # The 'input' event listener must skip file inputs so they are not
        # recorded as Type_Text; file inputs are handled by mousedown → fileinput.
        script = frame_scripts.FRAME_SCRIPT
        input_handler_start = script.index("document.addEventListener('input'")
        input_handler_end = script.index("}, true);", input_handler_start)
        input_handler = script[input_handler_start:input_handler_end]
        self.assertIn("target.type === 'file'", input_handler)
        self.assertIn("return;", input_handler)

    def test_frame_script_excludes_file_input_from_change_handler(self):
        # The 'change' event listener must skip file inputs so they are not
        # flushed as Type_Text; file inputs are handled by mousedown → fileinput.
        script = frame_scripts.FRAME_SCRIPT
        change_handler_start = script.index("document.addEventListener('change'")
        change_handler_end = script.index("}, true);", change_handler_start)
        change_handler = script[change_handler_start:change_handler_end]
        self.assertIn("target.type === 'file'", change_handler)
        self.assertIn("return;", change_handler)

    def test_frame_script_tracks_drag_source(self):
        self.assertIn("dragSource", frame_scripts.FRAME_SCRIPT)
        self.assertIn("drag_source", frame_scripts.FRAME_SCRIPT)

    def test_frame_script_records_coordinate_mode_keys(self):
        script = frame_scripts.FRAME_SCRIPT
        for marker in (
            "keyBuffer",
            "flushKeyBuffer",
            "appendKeyText",
            "printableKey",
            "type: 'keytext'",
            "coordinates: true",
            "document.addEventListener('compositionend'",
            "document.addEventListener('paste'",
        ):
            self.assertIn(marker, script)

        recorder_path = REPO_ROOT / "isoxya" / "ui" / "browser" / "recorder.py"
        source = recorder_path.read_text(encoding="utf-8")
        self.assertIn('data.get("type") in ("type", "keytext")', source)
        self.assertIn('data.get("coordinates") is True', source)
        event_path = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                      "recorder_event.py")
        event_source = event_path.read_text(encoding="utf-8")
        self.assertIn('ev_type == "keytext"', event_source)
        self.assertIn('"name": "Press_Keys"', event_source)
        self.assertIn('"send_as": "Text"', event_source)

    def test_tabs_install_a_user_script_in_every_frame(self):
        tabs_path = REPO_ROOT / "isoxya" / "ui" / "browser" / "tabs.py"
        source = tabs_path.read_text(encoding="utf-8")
        self.assertIn("FRAME_SCRIPT", source)
        self.assertIn("WebKit.UserScript.new", source)
        self.assertIn("UserContentInjectedFrames.ALL_FRAMES", source)
        self.assertIn("UserScriptInjectionTime.END", source)
        self.assertIn("content_manager.add_script(frame_script)", source)
        self.assertIn("flush=False", source)

    def test_committed_loads_reapply_capture_mode(self):
        panel_path = REPO_ROOT / "isoxya" / "ui" / "browser" / "panel.py"
        source = panel_path.read_text(encoding="utf-8")
        committed = source.index("LoadEvent.COMMITTED")
        finished = source.index("LoadEvent.FINISHED", committed)
        self.assertIn("_apply_browser_capture_mode",
                      source[committed:finished])

    def test_recorder_uses_frame_switches_and_ignores_stale_events(self):
        recorder_path = REPO_ROOT / "isoxya" / "ui" / "browser" / "recorder.py"
        source = recorder_path.read_text(encoding="utf-8")
        self.assertIn("wrap_action_with_frame", source)
        self.assertIn("flatten_actions", source)
        self.assertIn("drop_empty_frame_switches", source)
        self.assertIn("parse_recorded_event", source)
        self.assertIn("_apply_browser_capture_mode", source)
        self.assertIn("active_browser_tool", source)
        self.assertIn("BROWSER_TOOL_RECORDER", source)
        self.assertIn("is_flush", source)
        self.assertIn("frame_path", source)
        self.assertIn("_queue_recorded_action", source)
        self.assertIn("_flush_recorded_events", source)
        self.assertIn("_locator_probe_cache", source)
        self.assertIn("RECORD_BATCH_MS", source)
        self.assertIn("GLib.timeout_add", source)
        self.assertIn("RECORDER_PROBE_TIMEOUT", source)

    def test_recorder_handles_new_event_types(self):
        recorder_path = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                         "recorder_event.py")
        source = recorder_path.read_text(encoding="utf-8")
        self.assertIn('"Double_Click_Element"', source)
        self.assertIn('"Right_Click_Element"', source)
        self.assertIn('"Hover_Over_Element"', source)
        self.assertIn('"Drag_and_Drop_Element"', source)
        self.assertIn('"Upload_File"', source)
        self.assertIn("ev_type == \"dblclick\"", source)
        self.assertIn("ev_type == \"contextmenu\"", source)
        self.assertIn("ev_type == \"hover\"", source)
        self.assertIn("ev_type == \"dragstart\"", source)
        self.assertIn("ev_type == \"drop\"", source)
        self.assertIn('"select", "check", "fileinput"', source)


if __name__ == "__main__":
    unittest.main()
