# -*- coding: utf-8 -*-
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Gdk, GObject

from webstudio.command_engine.language import SEPARATOR, escape_piece
from webstudio.actions.constants import CHIP_COLORS
from webstudio.actions.registry import (
    SINGLE_ELEMENT_ACTIONS, action_parameters,
)
from webstudio.settings.ui_preferences import debug_options_enabled
from webstudio.ui.a11y import describe_icon_controls
from webstudio.ui.animation import enable_revealer_animation
from webstudio.ui.dnd import attach_drag_handle, attach_row_drop_target

# Rows that share the oversized-chip look.  Comment_Note is the old name of
# Action_Group, kept here so a project that has not been migrated still looks
# right while it is open.
ORGANIZATION_ACTIONS = ("Action_Group", "Comment", "Comment_Note")


def create_chip(text, val_type):
    label = Gtk.Label(label=text)
    label.set_ellipsize(3)
    label.set_max_width_chars(25)
    
    if val_type == "variable":
        label.add_css_class("chip-blue")
        label.set_tooltip_text(f"Variable: {text}")
    elif val_type == "bool":
        label.add_css_class("chip-red")
        label.set_tooltip_text(f"Boolean: {text}")
    elif val_type == "number":
        label.add_css_class("chip-yellow")
        label.set_tooltip_text(f"Number: {text}")
    else:
        label.add_css_class("chip-green")
        label.set_tooltip_text(f"String: {text}")
    return label

def get_val_type(val_str):
    if not val_str:
        return "string"
    val_str_clean = str(val_str).strip()
    if val_str_clean.startswith("@"):
        return "variable"
    if val_str_clean.lower() in ["true", "false"]:
        return "bool"
    try:
        if "." in val_str_clean:
            float(val_str_clean)
        else:
            int(val_str_clean)
        return "number"
    except ValueError:
        pass
    return "string"

def populate_action_level(window_self, action_list, container, level):
    single_element_actions = SINGLE_ELEMENT_ACTIONS

    for index, action_obj in enumerate(action_list):
        item_wrapper = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        
        if level > 0:
            margin_left = level * 16
            item_wrapper.set_margin_start(margin_left)
            item_wrapper.set_margin_top(4)
            item_wrapper.set_margin_bottom(4)
            item_wrapper.set_margin_end(8)

            # Fixed depth classes avoid building and loading a CSS provider for
            # every nested row on every rebuild.
            item_wrapper.add_css_class(
                f"action-depth-{min(level, 7)}")

        main_row_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row_box.add_css_class("action-row")
        name = action_obj["name"]
        missing_subflow = False
        if name == "Call_Subflow":
            from webstudio.project.subflows import find_subflow

            reference = str(action_obj.get("subflow") or "").strip()
            missing_subflow = bool(
                reference and find_subflow(
                    getattr(window_self, "subflows", None) or [],
                    reference) is None)
            if missing_subflow:
                row_box.add_css_class("missing-subflow")
        if name in ORGANIZATION_ACTIONS:
            row_box.add_css_class("action-group-row")
            color = str(action_obj.get("color") or "blue").strip().lower()
            if color not in CHIP_COLORS:
                color = "blue"
            row_box.add_css_class(f"action-group-{color}")
        row_box.set_valign(Gtk.Align.CENTER)

        if not window_self.is_running:
            def make_prepare(obj, lst):
                return lambda: window_self.handle_drag_prepare(obj, lst)

            drag_handle = attach_drag_handle(
                row_box, make_prepare(action_obj, action_list),
                "Drag to reorder or nest action")
            row_box.append(drag_handle)

            def make_drop_handler(obj, lst):
                def on_drop(value, place):
                    if place == "inside":
                        return window_self.handle_drop_center(obj, value)
                    if place == "under":
                        return window_self.handle_drop_below(lst, obj, value)
                    return window_self.handle_drop_above(lst, obj, value)
                return on_drop

            attach_row_drop_target(
                row_box,
                GObject.TYPE_PYOBJECT,
                action_obj.get("children") is not None,
                make_drop_handler(action_obj, action_list),
                drop_widget=main_row_container,
                y_offset=row_box.get_margin_top(),
            )

        reveal_holder = {}

        info_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        info_box.set_hexpand(True)
        info_box.set_valign(Gtk.Align.CENTER)

        if not window_self.is_running:
            click_gesture = Gtk.GestureClick.new()
            def make_click_handler(obj):
                return lambda _gesture, _n_press, x, y: (setattr(window_self, 'last_focused_action', obj), window_self.open_edit_dialog(obj))
            click_gesture.connect("pressed", make_click_handler(action_obj))
            info_box.add_controller(click_gesture)
            info_box.set_cursor(Gdk.Cursor.new_from_name("pointer"))

        title_text = name
        if name in ORGANIZATION_ACTIONS:
            # The heading is more useful than the action name.  Keep it on
            # one line and expose the full text in the tooltip.
            group_text = " ".join(
                str(action_obj.get("note") or "").splitlines()).strip()
            title_text = group_text or (
                "Comment" if name == "Comment" else "Action Group")
        base_title = title_text
        if action_obj is window_self.current_running_action:
            title_text = "⚡ [RUNNING] " + title_text

        title_lbl = Gtk.Label(label=title_text)
        title_lbl.set_halign(Gtk.Align.START)
        if name in ORGANIZATION_ACTIONS:
            title_lbl.set_ellipsize(3)
            title_lbl.set_max_width_chars(60)
            title_lbl.set_tooltip_text(str(action_obj.get("note") or ""))
        title_lbl.add_css_class("heading")
        rows = getattr(window_self, "action_row_widgets", None)
        if rows is not None:
            rows[id(action_obj)] = (
                item_wrapper, row_box, title_lbl, base_title)
            labels = getattr(window_self, "action_row_labels", None)
            if labels is not None:
                labels[id(item_wrapper)] = (title_lbl, base_title)
        title_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title_row.set_halign(Gtk.Align.START)
        action_id = str(action_obj.get("id") or "")
        if action_id:
            id_btn = Gtk.Button(label=action_id)
            id_btn.add_css_class("flat")
            id_btn.add_css_class("action-id")
            id_btn.set_valign(Gtk.Align.CENTER)
            id_btn.set_tooltip_text("Action id. Click to copy it for the command palette")
            id_btn.connect("clicked", lambda b, i=action_id: window_self.copy_action_id(i))
            title_row.append(id_btn)
        title_row.append(title_lbl)
        info_box.append(title_row)

        chips_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        chips_box.set_halign(Gtk.Align.START)

        if name in ORGANIZATION_ACTIONS:
            # The heading is the title; a chip would repeat it.
            pass
        elif name == "Run_Python_Code":
            code_text = action_obj.get("code", "")
            first_line = code_text.splitlines()[0] if code_text else "pass"
            if len(first_line) > 35:
                first_line = first_line[:32] + "..."
            chips_box.append(create_chip(f"Code: {first_line}", "string"))
        elif name in ("Execute_JavaScript", "Execute_Async_JavaScript"):
            js_text = action_obj.get("code", "")
            first_line = js_text.splitlines()[0] if js_text else "console.log();"
            if len(first_line) > 35:
                first_line = first_line[:32] + "..."
            label = "async JS" if name == "Execute_Async_JavaScript" else "JS"
            chips_box.append(create_chip(f"{label}: {first_line}", "string"))
        elif name == "Run_Shell_Command_Script":
            cmd = action_obj.get("command", "")
            dest = action_obj.get("save_to", "shell_output")
            chips_box.append(create_chip(cmd, "string"))
            chips_box.append(create_chip(f"Save: @{dest}", "variable"))
        elif name == "RegEx_Match_Extract":
            pat = action_obj.get("pattern", "")
            dest = action_obj.get("save_to", "regex_match")
            chips_box.append(create_chip(f"Pattern: {pat}", "string"))
            chips_box.append(create_chip(f"Save: @{dest}", "variable"))
        elif name == "User_Prompt_Ask_for_User_Input":
            prompt_q = action_obj.get("question", "")
            dest = action_obj.get("save_to", "user_input")
            chips_box.append(create_chip(f"Prompt: {prompt_q}", "string"))
            chips_box.append(create_chip(f"Save: @{dest}", "variable"))
        elif name == "Try_Catch":
            dest = action_obj.get("save_to", "error_message")
            chips_box.append(create_chip(f"Catch Save: @{dest}", "variable"))
            code_dest = action_obj.get("save_error_code", "")
            if code_dest:
                chips_box.append(create_chip(f"Code: @{code_dest}", "variable"))
        elif name == "Catch_Block":
            code_filter = action_obj.get("error_code", "")
            pattern = action_obj.get("message_pattern", "")
            if code_filter:
                chips_box.append(create_chip(f"Codes: {code_filter}", "string"))
            if pattern:
                chips_box.append(create_chip(f"Message: {pattern}", "string"))
        elif name == "API_Call":
            method = action_obj.get("method", "GET")
            url = action_obj.get("url", "")
            dest_var = action_obj.get("save_to", "api_response")
            chips_box.append(create_chip(method, "string"))
            chips_box.append(create_chip(url, get_val_type(url)))
            chips_box.append(create_chip(f"Save: @{dest_var}", "variable"))
        elif name == "Prompt_AI":
            provider = action_obj.get("provider", "")
            model = action_obj.get("model", "")
            dest_var = action_obj.get("save_to", "ai_response")
            files = action_obj.get("files") or []
            chips_box.append(create_chip(provider or "AI", "string"))
            if model:
                chips_box.append(create_chip(model, "string"))
            if files:
                chips_box.append(create_chip(f"{len(files)} attached", "string"))
            chips_box.append(create_chip(f"Save: @{dest_var}", "variable"))
        elif name == "Extract_Fields_with_AI":
            provider = action_obj.get("provider", "")
            model = action_obj.get("model", "")
            dest_var = action_obj.get("save_to", "ai_fields")
            fields = action_obj.get("fields") or []
            source = action_obj.get("source", "page")
            source_labels = {
                "page": "Page text", "html": "Page HTML",
                "shot": "Screenshot", "variable": "Variable",
            }
            chips_box.append(create_chip(provider or "AI", "string"))
            if model:
                chips_box.append(create_chip(model, "string"))
            chips_box.append(create_chip(source_labels.get(source, source), "string"))
            chips_box.append(create_chip(f"{len(fields)} fields", "string"))
            chips_box.append(create_chip(f"Save: @{dest_var}", "variable"))
        elif name == "Call_Subflow":
            reference = str(action_obj.get("subflow") or "subflow")
            chips_box.append(create_chip(reference, "variable"))
            if missing_subflow:
                chips_box.append(create_chip("Missing subflow", "bool"))
            destination = str(action_obj.get("save_to") or "").strip()
            if destination:
                chips_box.append(create_chip(
                    f"Output: @{destination.lstrip('@')}", "variable"))
        elif name == "Set_Variable":
            param = action_obj.get("assignment", "")
            chips_box.append(create_chip(param, "string"))
        elif name in (
                "Save_Variable", "Save_Dictionary_as_JSON",
                "Save_as_JSON", "Save_as_CSV"):
            variable = action_obj.get("variable") or action_obj.get("dictionary", "")
            if name == "Save_as_CSV":
                file_format = "CSV"
            elif name == "Save_as_JSON":
                file_format = "JSON"
            else:
                file_format = action_obj.get("format", "JSON")
            file_path = action_obj.get("path", "")
            chips_box.append(create_chip(
                f"Variable: {variable}", get_val_type(variable)))
            chips_box.append(create_chip(file_format, "string"))
            chips_box.append(create_chip(
                f"File: {file_path}", get_val_type(file_path)))
        elif name == "Open_File":
            file_path = action_obj.get("path", "")
            dest_var = action_obj.get("save_to", "file_content")
            chips_box.append(create_chip(
                f"File: {file_path}", get_val_type(file_path)))
            chips_box.append(create_chip(
                f"Save: @{str(dest_var).lstrip('@')}", "variable"))
        elif name == "Delete_Variable":
            var_name = action_obj.get("variable", "")
            chips_box.append(create_chip(f"Delete: @{var_name.lstrip('@')}", "variable"))
        elif name == "Math_Operation":
            param = action_obj.get("assignment", "")
            if "=" in param:
                parts = [p.strip() for p in param.split("=", 1)]
                tvar = parts[0].lstrip("@")
                chips_box.append(create_chip(f"Var: @{tvar}", "variable"))
                expr = parts[1]
                for op in ["+", "-", "*"]:
                    if f" {op} " in expr:
                        sub = [x.strip() for x in expr.split(op, 1)]
                        chips_box.append(create_chip(sub[0], get_val_type(sub[0])))
                        chips_box.append(create_chip(op, "string"))
                        chips_box.append(create_chip(sub[1], get_val_type(sub[1])))
                        break
        elif name in ["If_Condition", "While_Loop"]:
            param = action_obj.get("condition", "")
            for op in ["==", "!=", ">=", "<=", ">", "<"]:
                if op in param:
                    parts = [p.strip() for p in param.split(op, 1)]
                    chips_box.append(create_chip("@" + parts[0].lstrip("@"), "variable"))
                    chips_box.append(create_chip(op, "string"))
                    val_clean = parts[1].strip("'\"")
                    chips_box.append(create_chip(val_clean, get_val_type(val_clean)))
                    break
        elif name == "Repeat_Loop":
            p = action_obj.get("count", "5")
            chips_box.append(create_chip(p, get_val_type(p)))
        elif name == "Break":
            chips_box.append(create_chip("Exit Loop / Block", "string"))
        elif name == "Drag_and_Drop_Element":
            src = action_obj.get("source_value", "")
            tgt = action_obj.get("target_value", "")
            chips_box.append(create_chip(f"From: {src}", get_val_type(src)))
            chips_box.append(create_chip(f"To: {tgt}", get_val_type(tgt)))
        elif name in single_element_actions:
            sel = action_obj.get("locator_value", "")
            chips_box.append(create_chip(f"{action_obj.get('locator_strategy', 'XPath')}: {sel}", get_val_type(sel)))
            
            if name in ["Type_Text", "Press_Key", "Select_Dropdown_Option", "Upload_File"]:
                ext = action_obj.get("text", "")
                chips_box.append(create_chip(ext, get_val_type(ext)))
            elif name in ("Get_Element_Text", "Extract_Table_Data"):
                ext = action_obj.get("save_to", "scraped_text")
                chips_box.append(create_chip(f"Save: @{ext}", "variable"))
            elif name == "Get_Element_Attribute":
                attr = action_obj.get("attribute", "href")
                ext = action_obj.get("save_to", "scraped_attr")
                chips_box.append(create_chip(f"Attr: {attr}", "string"))
                chips_box.append(create_chip(f"Save: @{ext}", "variable"))
            elif name == "Save_Element_to_Disk":
                attr = action_obj.get("attribute", "src")
                filename = action_obj.get("folder", "file.jpg")
                chips_box.append(create_chip(f"Attr: {attr}", "string"))
                chips_box.append(create_chip(f"File: {filename}", "string"))
        elif name in ("Get_Page_Title", "Get_Current_URL"):
            chips_box.append(create_chip(f"Save: @{str(action_obj.get('save_to', '')).lstrip('@')}", "variable"))
        else:
            # Whatever the action takes first is what is shown.
            settings = action_parameters(name)
            p = action_obj.get(settings[0][0], "") if settings else ""
            if p:
                chips_box.append(create_chip(p, get_val_type(p)))

        info_box.append(chips_box)
        row_box.append(info_box)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        btn_box.set_valign(Gtk.Align.CENTER)

        # Breakpoints are run-time state, not part of the project, so they
        # stay available while the workflow is running and while it is locked.
        # The whole control disappears when Debug Options is off.
        if debug_options_enabled(
                getattr(window_self, "ui_preferences", None)):
            action_id = str(action_obj.get("id") or "")
            breakpoint_btn = Gtk.ToggleButton(
                icon_name="media-record-symbolic")
            breakpoint_btn.add_css_class("flat")
            breakpoint_btn.add_css_class("breakpoint-toggle")
            breakpoint_btn.set_valign(Gtk.Align.CENTER)
            breakpoint_btn.set_focus_on_click(False)
            breakpoint_btn.set_active(
                bool(action_id and action_id in
                     getattr(window_self, "breakpoints", set())))
            breakpoint_btn.set_tooltip_text(
                "Remove breakpoint" if breakpoint_btn.get_active()
                else "Pause before this action")
            breakpoint_btn.connect(
                "toggled",
                lambda button, obj=action_obj, ident=action_id:
                window_self.toggle_breakpoint(obj, ident, button))
            btn_box.append(breakpoint_btn)

        # Locked projects keep their rows readable, but the buttons that would
        # change the automation are visibly inert (handlers refuse as well).
        locked = window_self.edits_locked()

        if not window_self.is_running:
            if action_obj.get("children") is not None:
                is_collapsed = action_obj.get("collapsed", False)
                collapse_btn = Gtk.Button(icon_name="pan-down-symbolic" if not is_collapsed else "pan-end-symbolic")
                collapse_btn.add_css_class("flat")
                collapse_btn.set_tooltip_text("Collapse/Expand section")
                reveal_holder["btn"] = collapse_btn
                collapse_btn.connect("clicked", lambda b, obj=action_obj, h=reveal_holder: window_self.toggle_collapse(obj, h))
                btn_box.append(collapse_btn)

                add_child_btn = Gtk.Button(icon_name="list-add-symbolic")
                add_child_btn.add_css_class("flat")
                add_child_btn.set_tooltip_text("Add nested action")
                if locked:
                    add_child_btn.set_sensitive(False)
                def make_add_child_handler(obj):
                    return lambda b: (setattr(window_self, 'last_focused_action', obj), window_self.add_child_to_block(obj))
                add_child_btn.connect("clicked", make_add_child_handler(action_obj))
                btn_box.append(add_child_btn)

            # Copy, paste and delete only appear while the row is hovered.
            # The revealer collapses them to zero width so the row does not
            # reserve space for them when the pointer is elsewhere.
            hover_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            hover_btns.set_valign(Gtk.Align.CENTER)

            copy_btn = Gtk.Button(icon_name="edit-copy-symbolic")
            copy_btn.add_css_class("flat")
            copy_btn.set_tooltip_text("Copy Action")
            def copy_action(button, obj=action_obj):
                window_self.last_focused_action = obj
                action_id = str(obj.get("id") or "")
                if not action_id:
                    return
                line = SEPARATOR.join(
                    ("edit", "copy_to_clipboard", action_id))
                window_self.run_edit_command(line)
            copy_btn.connect("clicked", copy_action)
            hover_btns.append(copy_btn)

            paste_btn = Gtk.Button(icon_name="edit-paste-symbolic")
            paste_btn.add_css_class("flat")
            paste_btn.set_tooltip_text("Paste Action")
            def make_paste_handler(obj, lst):
                def _paste(b):
                    window_self.last_focused_action = obj
                    target_list = obj.get("children")
                    if not isinstance(target_list, list):
                        target_list = lst
                    context = {"target_list": target_list}
                    if obj.get("children") is not None:
                        context["expand"] = obj
                    window_self.run_edit_command(
                        "edit\\paste", context=context)
                return _paste
            paste_btn.connect("clicked", make_paste_handler(action_obj, action_list))
            if locked:
                paste_btn.set_sensitive(False)
                paste_btn.set_tooltip_text("Unlock the project to paste")
            hover_btns.append(paste_btn)

            del_btn = Gtk.Button(icon_name="user-trash-symbolic")
            del_btn.add_css_class("flat")
            del_btn.add_css_class("error")
            del_btn.set_tooltip_text("Delete Action")
            if locked:
                del_btn.set_sensitive(False)
            del_btn.connect("clicked", lambda b, lst=action_list, obj=action_obj: window_self.delete_action(lst, obj))
            hover_btns.append(del_btn)

            hover_revealer = Gtk.Revealer()
            hover_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_LEFT)
            hover_revealer.set_transition_duration(160)
            hover_revealer.set_reveal_child(False)
            hover_revealer.set_valign(Gtk.Align.CENTER)
            hover_revealer.set_child(hover_btns)
            btn_box.append(hover_revealer)

            hover = Gtk.EventControllerMotion()
            hover.connect("enter", lambda *_, r=hover_revealer: r.set_reveal_child(True))
            hover.connect("leave", lambda *_, r=hover_revealer: r.set_reveal_child(False))
            row_box.add_controller(hover)

        if action_obj is window_self.current_running_action:
            row_box.add_css_class("running-action")
            window_self.current_running_widget = item_wrapper

        if getattr(window_self, "flash_action", None) is action_obj:
            row_box.add_css_class("ws-flash")
            window_self.flash_action = None

        row_box.append(btn_box)
        main_row_container.append(row_box)

        item_wrapper.append(main_row_container)
        # The row's icon buttons are built after the window was shown, so
        # they need their accessible names here rather than at map time.
        describe_icon_controls(item_wrapper)
        container.append(item_wrapper)

        # Nested blocks live in a revealer so collapse/expand animates without
        # rebuilding (and therefore re-animating) the whole list.
        if action_obj.get("children") is not None:
            children_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            reveal_holder["children_container"] = children_container
            reveal_holder["level"] = level + 1

            revealer = Gtk.Revealer()
            revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
            revealer.set_child(children_container)

            collapsed = action_obj.get("collapsed", False)
            if window_self.is_running and id(action_obj) in getattr(window_self, "running_ancestors", ()):
                collapsed = False

            # A collapsed block only builds its rows the first time it opens.
            # Large workflows can keep thousands of hidden actions without
            # creating thousands of widgets during an ordinary rebuild.
            if not collapsed:
                populate_action_level(
                    window_self, action_obj["children"], children_container,
                    level + 1)
                reveal_holder["built"] = True
            else:
                reveal_holder["built"] = False

            enable_revealer_animation(revealer)
            revealer.set_reveal_child(not collapsed)
            reveal_holder["revealer"] = revealer
            container.append(revealer)
