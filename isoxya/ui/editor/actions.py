# -*- coding: utf-8 -*-
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk, Gdk, GObject

from isoxya.command_engine.language import SEPARATOR
from isoxya.actions.constants import CHIP_COLORS
from isoxya.actions.registry import (
    SINGLE_ELEMENT_ACTIONS, action_parameters,
)
from isoxya.actions.tree import is_out_of_tree
from isoxya.settings.ui_preferences import debug_options_enabled
from isoxya.ui.a11y import describe_icon_controls
from isoxya.ui.editor.action_pages import build_action_list
from isoxya.ui.animation import enable_revealer_animation
from isoxya.ui.dnd import attach_drag_handle, attach_row_drop_target
from isoxya.ui.list_row_icon import row_icon

from isoxya.ui.icons import Icon

# Rows that share the oversized-chip look.
ORGANIZATION_ACTIONS = ("Action_Group", "Comment")


def create_chip(text, val_type):
    # Action values are not always strings: Wait.seconds and Repeat.count
    # arrive as numbers, and switch/condition widgets pass their raw value.
    text = "" if text is None else str(text)
    transient = "__value_" in text
    if transient:
        # Generated transient names are only meaningful to the registry.
        text = text.replace("__value_", "transient value ")
    label = Gtk.Label(label=text)
    label.set_ellipsize(3)
    label.set_max_width_chars(25)

    if val_type == "variable":
        label.add_css_class("chip-blue")
        label.set_tooltip_text(
            "Transient value. Click its circle on the graph to promote it."
            if transient else f"Variable: {text}")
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

def populate_action_level(window_self, action_list, container, level,
                          only=None, indices=None,
                          include_out_of_tree=False, register_rows=True,
                          allow_drop=True):
    """Build rows of ``action_list`` into ``container``.

    ``only`` builds that one action; ``indices`` builds just those positions
    (the paged lists in :mod:`action_pages` use it); by default every action
    is built.  ``register_rows``
    is off for rows shown elsewhere (the library), so they never stand in for
    the workflow list's own rows.  ``allow_drop`` is off there too: the panel
    is the drop surface, not the cards inside it.
    """
    single_element_actions = SINGLE_ELEMENT_ACTIONS

    if indices is None:
        positions = enumerate(action_list)
    else:
        positions = ((index, action_list[index]) for index in indices)
    for index, action_obj in positions:
        if only is not None and action_obj is not only:
            continue
        if is_out_of_tree(action_obj) and not include_out_of_tree:
            continue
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
        if not register_rows:
            row_box.add_css_class("library-card")
        # The status icon replaces the drag handle while a run is active.
        # Keep it in every row but hidden, so moving the highlight between
        # rows only toggles visibility instead of rebuilding the list.
        running_icon = Gtk.Image.new_from_icon_name(Icon.RUN)
        running_icon.add_css_class("running-action-icon")
        running_icon.set_valign(Gtk.Align.CENTER)
        running_icon.set_tooltip_text("Currently running")
        running_icon.set_visible(False)
        row_box.append(running_icon)
        row_box._ws_running_icon = running_icon
        name = action_obj["name"]
        running_action = getattr(window_self, "current_running_action", None)
        running_id = str((running_action or {}).get("id") or "")
        running_here = action_obj is running_action or (
            bool(running_id)
            and str(action_obj.get("id") or "") == running_id)
        missing_subflow = False
        if name == "Call_Subflow":
            from isoxya.projects.core.subflows import find_subflow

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

            icon_holder = {}

            def make_icon():
                return row_icon(
                    icon_holder.get("title", ""),
                    dark=Adw.StyleManager.get_default().get_dark(),
                    chip=icon_holder.get("chip", ""))

            drag_handle = attach_drag_handle(
                row_box, make_prepare(action_obj, action_list),
                "Drag to reorder or nest action", make_icon)
            row_box.append(drag_handle)

            def make_drop_handler(obj, lst):
                def on_drop(value, place):
                    if place == "inside":
                        return window_self.handle_drop_center(obj, value)
                    if place == "under":
                        return window_self.handle_drop_below(lst, obj, value)
                    return window_self.handle_drop_above(lst, obj, value)
                return on_drop

            if allow_drop:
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
        if not window_self.is_running:
            icon_holder["title"] = title_text
            icon_holder["chip"] = str(action_obj.get("id") or "")
        if running_here:
            title_text = "⚡ [RUNNING] " + title_text

        title_lbl = Gtk.Label(label=title_text)
        title_lbl.set_halign(Gtk.Align.START)
        if name in ORGANIZATION_ACTIONS:
            title_lbl.set_ellipsize(3)
            title_lbl.set_max_width_chars(60)
            title_lbl.set_tooltip_text(str(action_obj.get("note") or ""))
        title_lbl.add_css_class("heading")
        rows = (getattr(window_self, "action_row_widgets", None)
                if register_rows else None)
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
        elif name == "RegEx":
            operation = action_obj.get("operation", "Extract group")
            pat = action_obj.get("pattern", "")
            dest = action_obj.get("save_to", "regex_result")
            chips_box.append(create_chip(operation, "string"))
            if operation != "Escape":
                chips_box.append(create_chip(f"Pattern: {pat}", "string"))
            chips_box.append(create_chip(f"Save: @{dest}", "variable"))
        elif name == "Ask_User":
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
        elif name in ("Save_as_JSON", "Save_as_CSV"):
            variable = action_obj.get("variable") or ""
            file_format = "CSV" if name == "Save_as_CSV" else "JSON"
            chips_box.append(create_chip(
                f"Variable: {variable}", get_val_type(variable)))
            chips_box.append(create_chip(file_format, "string"))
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
        elif name == "Drag_and_Drop_Coordinates":
            src = f"{action_obj.get('source_x', 0)}, {action_obj.get('source_y', 0)}"
            tgt = f"{action_obj.get('target_x', 0)}, {action_obj.get('target_y', 0)}"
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
            elif name == "Get_Elements":
                ext = action_obj.get("save_to", "elements")
                chips_box.append(create_chip(f"Save: @{ext}", "variable"))
            elif name == "Get_Element_Attribute":
                attr = action_obj.get("attribute", "href")
                ext = action_obj.get("save_to", "scraped_attr")
                chips_box.append(create_chip(f"Attr: {attr}", "string"))
                chips_box.append(create_chip(f"Save: @{ext}", "variable"))
            elif name == "Save_Element":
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
                icon_name=Icon.RECORD)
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
                collapse_btn = Gtk.Button(icon_name=Icon.EXPANDED if not is_collapsed else Icon.COLLAPSED)
                collapse_btn.add_css_class("flat")
                collapse_btn.set_tooltip_text("Collapse/Expand section")
                reveal_holder["btn"] = collapse_btn
                collapse_btn.connect("clicked", lambda b, obj=action_obj, h=reveal_holder: window_self.toggle_collapse(obj, h))
                btn_box.append(collapse_btn)

                add_child_btn = Gtk.Button(icon_name=Icon.ADD)
                add_child_btn.add_css_class("flat")
                add_child_btn.set_tooltip_text("Add nested action")
                if locked:
                    add_child_btn.set_sensitive(False)
                def make_add_child_handler(obj):
                    return lambda b: (setattr(window_self, 'last_focused_action', obj), window_self.add_child_to_block(obj))
                add_child_btn.connect("clicked", make_add_child_handler(action_obj))
                btn_box.append(add_child_btn)

            # Hover controls are one full-size Delete button and a three-dot
            # menu. The menu owns Add Above, Add Below, Copy and Paste, and
            # every item closes over this row's action and action list, so a
            # click cannot fall through to a previously hovered row. Delete
            # stays outside the menu and also captures its own row directly.
            hover_btns = Gtk.Box(
                orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            hover_btns.set_valign(Gtk.Align.CENTER)

            def delete_row_action(_button=None, obj=action_obj,
                                  lst=action_list):
                window_self.last_focused_action = obj
                window_self.delete_action(lst, obj)

            del_btn = Gtk.Button(icon_name=Icon.DELETE)
            del_btn.add_css_class("flat")
            del_btn.add_css_class("error")
            del_btn.set_tooltip_text("Delete Action")
            if locked:
                del_btn.set_sensitive(False)
            del_btn.connect("clicked", delete_row_action)
            hover_btns.append(del_btn)

            more_btn = Gtk.MenuButton(icon_name=Icon.MORE)
            more_btn.add_css_class("flat")
            more_btn.set_tooltip_text("More Action Controls")
            more_btn.set_valign(Gtk.Align.CENTER)

            menu = Gtk.Popover()
            menu_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            menu_box.set_margin_top(6)
            menu_box.set_margin_bottom(6)
            menu_box.set_margin_start(6)
            menu_box.set_margin_end(6)
            menu.set_child(menu_box)
            more_btn.set_popover(menu)

            # Everything a row's menu uses is bound here, as its own default
            # argument: this function is defined once per row inside a loop,
            # and a name looked up later would find the last row's.
            def add_menu_item(icon, text, callback, sensitive=True,
                              box=menu_box, popover=menu):
                item = Gtk.Button()
                item.add_css_class("flat")
                item.add_css_class("action-menu-item")
                item.set_halign(Gtk.Align.FILL)
                item.set_sensitive(sensitive)
                content = Gtk.Box(
                    orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                content.append(Gtk.Image.new_from_icon_name(icon))
                label = Gtk.Label(label=text)
                label.set_xalign(0)
                label.set_hexpand(True)
                content.append(label)
                item.set_child(content)

                def activate(_button):
                    popover.popdown()
                    callback()

                item.connect("clicked", activate)
                box.append(item)
                return item

            def add_above_row_action(obj=action_obj, lst=action_list):
                window_self.last_focused_action = obj
                window_self.add_action_above(lst, obj)

            def add_below_row_action(obj=action_obj, lst=action_list):
                window_self.last_focused_action = obj
                window_self.add_action_below(lst, obj)

            def copy_row_action(obj=action_obj):
                window_self.last_focused_action = obj
                # Rows normally have ids, but a hand-built project may not.
                # Reassign missing or duplicate ids before resolving the copy
                # target so the command can never copy a different action.
                from isoxya.actions.tree import ensure_action_ids
                ensure_action_ids(getattr(window_self, "actions", []))
                action_id = str(obj.get("id") or "")
                if not action_id:
                    return
                line = SEPARATOR.join(
                    ("edit", "copy_to_clipboard", action_id))
                window_self.run_edit_command(line)

            def extract_row_action(obj=action_obj):
                window_self.last_focused_action = obj
                from isoxya.actions.tree import ensure_action_ids
                ensure_action_ids(getattr(window_self, "actions", []))
                action_id = str(obj.get("id") or "")
                if action_id:
                    window_self.extract_to_subflow([action_id])

            def pop_out_row_action(obj=action_obj):
                window_self.last_focused_action = obj
                from isoxya.actions.tree import ensure_action_ids
                ensure_action_ids(getattr(window_self, "actions", []))
                action_id = str(obj.get("id") or "")
                if not action_id:
                    return
                # Keep the current graph arrangement; removing the action
                # from the sequence must not reflow unrelated cards.
                freeze = getattr(
                    getattr(window_self, "graph_view", None),
                    "freeze_layout", None)
                if callable(freeze):
                    freeze()
                window_self.run_edit_command(
                    SEPARATOR.join(("actions", "pop", action_id)))

            def open_subflow_row_action(obj=action_obj):
                name = str(obj.get("subflow") or "")
                if not window_self.open_subflow(name):
                    window_self._subflow_toast(
                        f"There is no subflow called \u201c{name}\u201d.")

            def paste_row_action(obj=action_obj, lst=action_list):
                window_self.last_focused_action = obj
                target_list = obj.get("children")
                if not isinstance(target_list, list):
                    target_list = lst
                context = {"target_list": target_list}
                if obj.get("children") is not None:
                    context["expand"] = obj
                window_self.run_edit_command("edit\\paste", context=context)

            def fill_menu(*_args, box=menu_box, add=add_menu_item,
                          is_locked=locked, row_action=action_obj,
                          above=add_above_row_action,
                          below=add_below_row_action,
                          copy_row=copy_row_action,
                          paste_row=paste_row_action,
                          extract_row=extract_row_action,
                          open_row=open_subflow_row_action,
                          pop_out_row=pop_out_row_action):
                # Four buttons per row are the single largest cost of building
                # a long list, and almost no row's menu is ever opened, so the
                # items are built the first time the menu is about to show.
                if box.get_first_child() is not None:
                    return
                add(Icon.ADD_ABOVE, "Add Action Above",
                    above, sensitive=not is_locked)
                add(Icon.ADD_BELOW,
                    "Add Action Below", below, sensitive=not is_locked)
                add(Icon.COPY, "Copy Action", copy_row)
                paste_item = add(Icon.PASTE, "Paste Action",
                                 paste_row, sensitive=not is_locked)
                if is_locked:
                    paste_item.set_tooltip_text("Unlock the project to paste")
                if row_action.get("name") == "Call_Subflow":
                    add(Icon.FORWARD, "Open Subflow", open_row)
                add(Icon.SUBFLOWS, "Extract to Subflow\u2026",
                    extract_row, sensitive=not is_locked)
                if not is_out_of_tree(row_action):
                    add(Icon.DETACHED,
                        "Pop Out of Execution Order", pop_out_row,
                        sensitive=not is_locked)

            more_btn.set_create_popup_func(fill_menu)
            more_btn.fill_menu = fill_menu
            hover_btns.append(more_btn)

            hover_revealer = Gtk.Revealer()
            hover_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_LEFT)
            hover_revealer.set_transition_duration(160)
            hover_revealer.set_reveal_child(False)
            hover_revealer.set_valign(Gtk.Align.CENTER)
            hover_revealer.set_child(hover_btns)
            btn_box.append(hover_revealer)

            hovered = {"value": False}

            def update_hover_reveal(state=hovered, revealer=hover_revealer,
                                    popover=menu):
                reveal = (state["value"] or popover.get_visible())
                revealer.set_reveal_child(reveal)

            hover = Gtk.EventControllerMotion()

            def on_hover_enter(*_args, state=hovered, revealer=hover_revealer):
                state["value"] = True
                revealer.set_reveal_child(True)

            def on_hover_leave(*_args, state=hovered, revealer=hover_revealer,
                               popover=menu):
                state["value"] = False
                revealer.set_reveal_child(
                    state["value"] or popover.get_visible())

            hover.connect("enter", on_hover_enter)
            hover.connect("leave", on_hover_leave)
            row_box.add_controller(hover)

            # Keep the button visible while its menu is open, even though
            # the pointer has left the row to click a menu item.
            menu.connect("map", lambda *_args, update=update_hover_reveal:
                         update())
            menu.connect("closed", lambda *_args, update=update_hover_reveal:
                         update())

        if running_here:
            row_box.add_css_class("running-action")
            running_icon.set_visible(True)
            window_self.current_running_widget = row_box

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
            containers = getattr(window_self, "action_children_widgets", None)
            if containers is not None:
                containers[id(action_obj)] = children_container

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
                build_action_list(
                    window_self, action_obj["children"], children_container,
                    level + 1, owner_id=str(action_obj.get("id") or ""),
                    allow_drop=allow_drop)
                reveal_holder["built"] = True
            else:
                reveal_holder["built"] = False

            enable_revealer_animation(revealer)
            revealer.set_reveal_child(not collapsed)
            reveal_holder["revealer"] = revealer
            container.append(revealer)
