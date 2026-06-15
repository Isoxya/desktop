# -*- coding: utf-8 -*-
import copy
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, Gdk, GObject

from webstudio.actions.catalog import SINGLE_ELEMENT_ACTIONS, action_parameters
from webstudio.ui.animation import enable_revealer_animation
from webstudio.utils.helpers import strip_action_ids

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

            alpha_bg = min(0.04 + (level * 0.04), 0.25)
            alpha_border = min(0.4 + (level * 0.1), 1.0)
            
            css_string = f"""
            * {{
                border-left: {min(3 + level, 7)}px solid alpha(@accent_color, {alpha_border});
                background-color: alpha(@accent_color, {alpha_bg});
                border-radius: 6px;
            }}
            """
            provider = Gtk.CssProvider()
            provider.load_from_data(css_string.encode('utf-8'))
            item_wrapper.get_style_context().add_provider(provider, Gtk.STYLE_PROVIDER_PRIORITY_FALLBACK)
        
        item_wrapper.set_margin_end(8)

        main_row_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        if not window_self.is_running:
            above_drop = Gtk.DropTarget.new(GObject.TYPE_PYOBJECT, Gdk.DragAction.MOVE)
            def make_drop_above(lst, obj):
                return lambda target, value, x, y: window_self.handle_drop_above(lst, obj, value)
            above_drop.connect("drop", make_drop_above(action_list, action_obj))
            
            above_box = Gtk.Box()
            above_box.add_css_class("drop-line")
            above_box.add_controller(above_drop)
            main_row_container.append(above_box)

        row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row_box.add_css_class("action-row")
        row_box.set_margin_top(8)
        row_box.set_margin_bottom(8)
        row_box.set_margin_start(10)
        row_box.set_margin_end(10)
        row_box.set_valign(Gtk.Align.CENTER)

        if not window_self.is_running:
            drag_handle = Gtk.Button(icon_name="list-drag-handle-symbolic")
            drag_handle.add_css_class("flat")
            drag_handle.add_css_class("drag-handle")
            drag_handle.set_tooltip_text("Drag to reorder or nest action")
            drag_handle.set_cursor(Gdk.Cursor.new_from_name("grab"))

            drag_source = Gtk.DragSource.new()
            drag_source.set_actions(Gdk.DragAction.MOVE)

            def make_prepare(obj, lst):
                return lambda source, x, y: window_self.handle_drag_prepare(obj, lst)

            drag_source.connect("prepare", make_prepare(action_obj, action_list))
            drag_source.connect("drag-begin", lambda src, drag, r=row_box: r.add_css_class("dragging"))
            drag_source.connect("drag-end", lambda src, drag, delete_data, r=row_box: r.remove_css_class("dragging"))
            drag_handle.add_controller(drag_source)
            row_box.append(drag_handle)

        reveal_holder = {}

        info_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        info_box.set_hexpand(True)
        info_box.set_valign(Gtk.Align.CENTER)

        if not window_self.is_running:
            click_gesture = Gtk.GestureClick.new()
            def make_click_handler(obj):
                return lambda gesture, n_press, x, y: (setattr(window_self, 'last_focused_action', obj), window_self.open_edit_dialog(obj))
            click_gesture.connect("pressed", make_click_handler(action_obj))
            info_box.add_controller(click_gesture)
            info_box.set_cursor(Gdk.Cursor.new_from_name("pointer"))

        title_text = action_obj["name"]
        if action_obj is window_self.current_running_action:
            title_text = "⚡ [RUNNING] " + title_text
        
        title_lbl = Gtk.Label(label=title_text)
        title_lbl.set_halign(Gtk.Align.START)
        title_lbl.add_css_class("heading")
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

        name = action_obj["name"]
        
        if name == "Comment_Note":
            txt = action_obj.get("note", "")
            if len(txt) > 35:
                txt = txt[:32] + "..."
            chips_box.append(create_chip(f"Note: {txt}", "string"))
        elif name == "Run_Python_Code":
            code_text = action_obj.get("code", "")
            first_line = code_text.splitlines()[0] if code_text else "pass"
            if len(first_line) > 35:
                first_line = first_line[:32] + "..."
            chips_box.append(create_chip(f"Code: {first_line}", "string"))
        elif name == "Execute_JavaScript":
            js_text = action_obj.get("code", "")
            first_line = js_text.splitlines()[0] if js_text else "console.log();"
            if len(first_line) > 35:
                first_line = first_line[:32] + "..."
            chips_box.append(create_chip(f"JS: {first_line}", "string"))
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
        elif name == "Get_List_Item_by_Index":
            lst_var = action_obj.get("list", "")
            idx_val = action_obj.get("index", "")
            dest_var = action_obj.get("save_to", "")
            chips_box.append(create_chip(f"List: {lst_var}", get_val_type(lst_var)))
            chips_box.append(create_chip(f"Index: {idx_val}", get_val_type(idx_val)))
            chips_box.append(create_chip(f"Save: @{dest_var}", "variable"))
        elif name == "Get_Dictionary_Item":
            dict_var = action_obj.get("dictionary", "")
            key_val = action_obj.get("key", "")
            dest_var = action_obj.get("save_to", "")
            chips_box.append(create_chip(f"Dict: {dict_var}", get_val_type(dict_var)))
            chips_box.append(create_chip(f"Key: {key_val}", get_val_type(key_val)))
            chips_box.append(create_chip(f"Save: @{dest_var}", "variable"))
        elif name == "Update_List_Item_by_Index":
            lst_var = action_obj.get("list", "")
            idx_val = action_obj.get("index", "")
            new_val = action_obj.get("value", "")
            chips_box.append(create_chip(f"List: {lst_var}", get_val_type(lst_var)))
            chips_box.append(create_chip(f"Index: {idx_val}", get_val_type(idx_val)))
            chips_box.append(create_chip(f"New: {new_val}", get_val_type(new_val)))
        elif name == "Update_Dictionary_Item":
            dict_var = action_obj.get("dictionary", "")
            key_val = action_obj.get("key", "")
            new_val = action_obj.get("value", "")
            chips_box.append(create_chip(f"Dict: {dict_var}", get_val_type(dict_var)))
            chips_box.append(create_chip(f"Key: {key_val}", get_val_type(key_val)))
            chips_box.append(create_chip(f"New: {new_val}", get_val_type(new_val)))
        elif name == "Save_Dictionary_as_JSON":
            dict_var = action_obj.get("dictionary", "")
            file_path = action_obj.get("path", "")
            chips_box.append(create_chip(f"Dict: {dict_var}", get_val_type(dict_var)))
            chips_box.append(create_chip(f"File: {file_path}", "string"))
        elif name == "Delete_Variable":
            var_name = action_obj.get("variable", "")
            chips_box.append(create_chip(f"Delete: @{var_name.lstrip('@')}", "variable"))
        elif name == "Math_Operation":
            param = action_obj.get("assignment", "")
            if "=" in param:
                parts = [p.strip() for p in param.split("=", 1)]
                tvar = parts[0]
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

            copy_btn = Gtk.Button(icon_name="edit-copy-symbolic")
            copy_btn.add_css_class("flat")
            copy_btn.set_tooltip_text("Copy Action")
            copy_btn.connect("clicked", lambda b, obj=action_obj: (setattr(window_self, 'clipboard_action', copy.deepcopy(obj)), setattr(window_self, 'last_focused_action', obj), window_self.toast_overlay.add_toast(Adw.Toast.new("Action copied to clipboard."))))
            btn_box.append(copy_btn)

            paste_btn = Gtk.Button(icon_name="edit-paste-symbolic")
            paste_btn.add_css_class("flat")
            paste_btn.set_tooltip_text("Paste Action")
            def make_direct_paste(obj, lst):
                def _paste(b):
                    if window_self.refuse_edit():
                        return
                    if not window_self.clipboard_action:
                        return
                    window_self.push_undo_state()
                    pasted = copy.deepcopy(window_self.clipboard_action)
                    strip_action_ids(pasted)
                    if obj.get("children") is not None:
                        obj["children"].append(pasted)
                        obj["collapsed"] = False  # reveal where the paste landed
                    else:
                        lst.append(pasted)
                    window_self.flash_action = pasted
                    window_self.rebuild_list_box()
                    window_self.save_app_state()
                    window_self.toast_overlay.add_toast(Adw.Toast.new("Action pasted successfully!"))
                return _paste
            paste_btn.connect("clicked", make_direct_paste(action_obj, action_list))
            if locked:
                paste_btn.set_sensitive(False)
                paste_btn.set_tooltip_text("Unlock the project to paste")
            btn_box.append(paste_btn)

            del_btn = Gtk.Button(icon_name="user-trash-symbolic")
            del_btn.add_css_class("flat")
            del_btn.set_tooltip_text("Delete Action")
            if locked:
                del_btn.set_sensitive(False)
            del_btn.connect("clicked", lambda b, lst=action_list, obj=action_obj: window_self.remove_action(lst, obj))
            btn_box.append(del_btn)

            if action_obj.get("children") is not None:
                center_drop = Gtk.DropTarget.new(GObject.TYPE_PYOBJECT, Gdk.DragAction.MOVE)
                def make_drop_center(target_obj):
                    return lambda target, value, x, y: window_self.handle_drop_center(target_obj, value)
                center_drop.connect("drop", make_drop_center(action_obj))
                row_box.add_controller(center_drop)

        if action_obj is window_self.current_running_action:
            row_box.add_css_class("running-action")
            window_self.current_running_widget = item_wrapper

        if getattr(window_self, "flash_action", None) is action_obj:
            row_box.add_css_class("ws-flash")
            window_self.flash_action = None

        row_box.append(btn_box)
        main_row_container.append(row_box)

        if not window_self.is_running:
            below_drop = Gtk.DropTarget.new(GObject.TYPE_PYOBJECT, Gdk.DragAction.MOVE)
            def make_drop_below(lst, obj):
                return lambda target, value, x, y: window_self.handle_drop_below(lst, obj, value)
            below_drop.connect("drop", make_drop_below(action_list, action_obj))

            below_box = Gtk.Box()
            below_box.add_css_class("drop-line")
            below_box.add_controller(below_drop)
            main_row_container.append(below_box)

        item_wrapper.append(main_row_container)
        container.append(item_wrapper)

        # Nested blocks live in a revealer so collapse/expand animates without
        # rebuilding (and therefore re-animating) the whole list.
        if action_obj.get("children") is not None:
            children_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            populate_action_level(window_self, action_obj["children"], children_container, level + 1)

            revealer = Gtk.Revealer()
            revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
            revealer.set_child(children_container)

            collapsed = action_obj.get("collapsed", False)
            if window_self.is_running and id(action_obj) in getattr(window_self, "running_ancestors", ()):
                collapsed = False

            enable_revealer_animation(revealer)
            revealer.set_reveal_child(not collapsed)
            reveal_holder["revealer"] = revealer
            container.append(revealer)
