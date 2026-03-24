# -*- coding: utf-8 -*-
import os
import copy
import json
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, GdkPixbuf, Gio, GObject, Gdk

from webstudio.ui.actions_list import create_chip
from webstudio.ui.animation import enable_revealer_animation

# Register CSS Provider for hover-only trash buttons
_hover_css_provider = Gtk.CssProvider()
_hover_css_provider.load_from_data(b"""
    /* Hide delete button by default on variable rows */
    listbox row .variable-delete-btn {
        opacity: 0;
        transition: opacity 200ms ease-in-out;
    }

    /* Reveal delete button on row hover */
    listbox row:hover .variable-delete-btn {
        opacity: 1;
    }
""")
Gtk.StyleContext.add_provider_for_display(
    Gdk.Display.get_default(),
    _hover_css_provider,
    Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
)

# A folder variable can hold thousands of files; only the first N are listed in the sidebar.
MAX_FOLDER_ENTRIES = 100

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"}
VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".m4v"}
TEXT_EXTS = {".txt", ".md", ".json", ".py", ".html", ".css", ".js", ".csv", ".xml", ".ini", ".cfg", ".log"}


def style_nested_frame(frame, level):
    """Accent-tinted nesting, mirroring how the actions list renders blocks."""
    frame.add_css_class("var-nested")
    frame.add_css_class(f"var-nested-l{min(level, 6)}")
    frame.set_margin_start(14)
    frame.set_margin_top(2)
    frame.set_margin_bottom(6)


def add_type_chip(row, val, is_folder):
    """Attach a value-type chip matching the action-list chip language."""
    if is_folder:
        text, kind = "Folder", "variable"
    elif isinstance(val, bool):
        text, kind = "Boolean", "bool"
    elif isinstance(val, (int, float)):
        text, kind = "Number", "number"
    elif isinstance(val, str) and os.path.isfile(val):
        ext = os.path.splitext(val.lower())[1]
        if ext in IMAGE_EXTS:
            text = "Image"
        elif ext in VIDEO_EXTS:
            text = "Video"
        elif ext in TEXT_EXTS:
            text = "Text"
        else:
            text = "File"
        kind = "string"
    else:
        text, kind = "Text", "string"

    chip = create_chip(text, kind)
    chip.set_tooltip_text(text)
    chip.set_valign(Gtk.Align.CENTER)
    row.add_suffix(chip)


def resolve_path(root, segments):
    curr = root
    parent = None
    last_seg = None
    for seg in segments:
        parent = curr
        last_seg = seg
        if isinstance(curr, dict):
            curr = curr[seg]
        elif isinstance(curr, list):
            curr = curr[int(seg)]
        else:
            raise KeyError(f"Cannot traverse through non-container {curr}")
    return parent, last_seg, curr

def handle_drop_action(window, source_payload, target_segments, insert_below=False):
    # A locked project refuses moves; the guard lives here so no caller
    # (row drag, nested drag, future toolbar) can bypass it.
    if window.refuse_edit():
        return False
    try:
        source_segments = json.loads(source_payload)
    except Exception:
        return False

    if source_segments == target_segments:
        return False

    # Dropping a container inside itself (or one of its descendants) would
    # detach the whole subtree; refuse before touching anything.
    source_prefix = [str(s) for s in source_segments]
    if (len(source_prefix) < len(target_segments)
            and source_prefix == [str(s) for s in target_segments[:len(source_prefix)]]):
        return False

    # Work on a copy: a failed move must leave every variable exactly as it was.
    staged = copy.deepcopy(window.variables)

    try:
        src_parent, src_key, src_val = resolve_path(staged, source_segments)
        tgt_parent, tgt_key, tgt_val = resolve_path(staged, target_segments)
    except Exception as e:
        print(f"Drop path resolution failed: {e}")
        return False

    if not isinstance(src_parent, (dict, list)) or not isinstance(tgt_parent, (dict, list)):
        return False

    if isinstance(src_parent, dict):
        if src_key not in src_parent:
            return False
        del src_parent[src_key]
    elif isinstance(src_parent, list):
        try:
            src_parent.pop(int(src_key))
        except (IndexError, ValueError):
            return False
        if src_parent is tgt_parent:
            if isinstance(src_key, int) and isinstance(tgt_key, int) and src_key < tgt_key:
                tgt_key = max(0, tgt_key - 1)

    if isinstance(tgt_parent, dict):
        items = list(tgt_parent.items())
        new_items = []
        inserted = False
        for k, v in items:
            if k == tgt_key:
                if insert_below:
                    new_items.append((k, v))
                    final_key = str(src_key) if str(src_key) not in tgt_parent else "moved_item"
                    counter = 1
                    while final_key in tgt_parent:
                        final_key = f"moved_item_{counter}"
                        counter += 1
                    new_items.append((final_key, src_val))
                    inserted = True
                else:
                    final_key = str(src_key) if str(src_key) not in tgt_parent else "moved_item"
                    counter = 1
                    while final_key in tgt_parent:
                        final_key = f"moved_item_{counter}"
                        counter += 1
                    new_items.append((final_key, src_val))
                    new_items.append((k, v))
                    inserted = True
            else:
                new_items.append((k, v))
        if not inserted:
            final_key = str(src_key) if str(src_key) not in tgt_parent else "moved_item"
            counter = 1
            while final_key in tgt_parent:
                final_key = f"moved_item_{counter}"
                counter += 1
            new_items.append((final_key, src_val))

        tgt_parent.clear()
        for k, v in new_items:
            tgt_parent[k] = v

    elif isinstance(tgt_parent, list):
        idx = int(tgt_key)
        if insert_below:
            idx += 1
        idx = max(0, min(idx, len(tgt_parent)))
        tgt_parent.insert(idx, src_val)

    window.push_undo_state()
    window.variables = staged
    window.runtime_variables = copy.deepcopy(window.variables)
    window.rebuild_var_list(animate=True)
    window.save_app_state()
    return True

def handle_external_drop(window, files):
    if window.refuse_edit():
        return False
    pending = []
    reserved = set(window.variables.keys()) if isinstance(window.variables, dict) else set()

    for gfile in files:
        path = None
        if hasattr(gfile, "get_path"):
            path = gfile.get_path()
        elif isinstance(gfile, str):
            path = gfile.replace("file://", "")

        if not path or not os.path.exists(path):
            continue

        base_name = os.path.basename(path)
        var_name = "".join(c if c.isalnum() else "_" for c in base_name).lower()
        if not var_name or var_name[0].isdigit():
            var_name = f"var_{var_name}"

        base_var = var_name
        counter = 1
        while var_name in reserved:
            var_name = f"{base_var}_{counter}"
            counter += 1
        reserved.add(var_name)

        pending.append((var_name, path))

    if not pending:
        return False

    window.push_undo_state()
    for var_name, path in pending:
        window.variables[var_name] = path

    window.runtime_variables = copy.deepcopy(window.variables)
    window.rebuild_var_list(animate=True)
    window.save_app_state()
    return True

def populate_var_level(window, var_dict, list_box, level=0, path_prefix="", path_segments=None):
    if path_segments is None:
        path_segments = path_prefix.split(".") if path_prefix else []

    filter_txt = getattr(window, "var_filter_text", "").lower()
    locked = window.edits_locked()

    if not hasattr(window, "collapsed_vars"):
        window.collapsed_vars = set()

    # Attach safe external file drop target to the root list_box
    if level == 0 and not getattr(list_box, "_has_external_drop", False):
        try:
            file_list_gtype = Gdk.FileList.__gtype__
        except AttributeError:
            file_list_gtype = GObject.TYPE_STRING

        external_drop_target = Gtk.DropTarget.new(file_list_gtype, Gdk.DragAction.COPY | Gdk.DragAction.MOVE)
        
        def on_external_drop(target, value, x, y):
            files = []
            try:
                if hasattr(value, "get_files"):
                    files = value.get_files()
                elif isinstance(value, Gio.File):
                    files = [value]
                elif isinstance(value, list):
                    files = value
                elif isinstance(value, str):
                    files = [value]
            except Exception as e:
                print(f"External drop parsing error: {e}")
            
            if files:
                return handle_external_drop(window, files)
            return False

        external_drop_target.connect("drop", on_external_drop)
        list_box.add_controller(external_drop_target)
        list_box._has_external_drop = True

    items = list(var_dict.items() if isinstance(var_dict, dict) else enumerate(var_dict))

    image_exts = IMAGE_EXTS
    video_exts = VIDEO_EXTS
    text_exts = TEXT_EXTS

    for idx, (key, val) in enumerate(items):
        current_segments = path_segments + [key]
        full_path_str = ".".join(str(s) for s in current_segments)

        is_folder = isinstance(val, str) and os.path.exists(val) and os.path.isdir(val)

        # Folders start collapsed (listing them is the expensive part); so do top-level
        # containers the first time a project is shown.
        if not hasattr(window, "seen_var_paths"):
            window.seen_var_paths = set()
        if full_path_str not in window.seen_var_paths:
            window.seen_var_paths.add(full_path_str)
            if is_folder or (level == 0 and not hasattr(window, "_initialized_collapsed")):
                window.collapsed_vars.add(full_path_str)
        
        display_val = val
        if is_folder:
            try:
                entries = sorted(os.listdir(val))
                display_val = {}
                if full_path_str in window.collapsed_vars:
                    entries = []  # not shown, so don't build anything for it
                for entry in entries[:MAX_FOLDER_ENTRIES]:
                    display_val[entry] = os.path.join(val, entry)
                if len(entries) > MAX_FOLDER_ENTRIES:
                    display_val[f"... {len(entries) - MAX_FOLDER_ENTRIES} more items not shown"] = ""
            except Exception:
                display_val = {}

        if filter_txt and filter_txt not in str(key).lower() and filter_txt not in str(val).lower():
            if not isinstance(display_val, (dict, list)):
                continue

        row = Adw.ActionRow()
        row.set_use_markup(False)  # titles/previews are user data, not Pango markup
        row.set_title(str(key) if isinstance(var_dict, dict) else f"[{key}]")
        row.add_css_class("var-row")
        # Filled in for dict/list rows so the collapse button can drive a revealer
        # instead of rebuilding the whole variable tree.
        reveal_holder = {}

        # Value-type chip keeps the variables list visually consistent with the
        # coloured chips used all over the actions list.  Containers already name
        # their type in the subtitle, so they skip the chip.
        if not isinstance(val, (dict, list)):
            add_type_chip(row, val, is_folder)

        # Drag Handle using list-drag-handle-symbolic
        drag_handle = Gtk.Button(icon_name="list-drag-handle-symbolic")
        drag_handle.add_css_class("flat")
        drag_handle.add_css_class("drag-handle")
        drag_handle.set_valign(Gtk.Align.CENTER)
        drag_handle.set_tooltip_text("Drag to reorder or move")

        drag_source = Gtk.DragSource.new()
        drag_source.set_actions(Gdk.DragAction.MOVE)
        payload_json = json.dumps(current_segments)
        # On a locked project the handle stays visible (the list looks the
        # same) but starting a drag is refused.
        drag_source.connect("prepare", lambda source, x, y, p=payload_json: (
            None if window.edits_locked() else Gdk.ContentProvider.new_for_value(p)))
        drag_source.connect("drag-begin", lambda src, drag, r=row: r.add_css_class("dragging"))
        drag_source.connect("drag-end", lambda src, drag, delete_data, r=row: r.remove_css_class("dragging"))
        drag_handle.add_controller(drag_source)

        # Invisible Drop Target on top of the row for internal reordering/moving.
        # The `:drop(active)` CSS state drives the animated highlight.
        row_drop_target = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
        row_drop_target.connect("drop", lambda target, value, x, y, segs=current_segments: handle_drop_action(window, value, segs, insert_below=False))
        row_drop_target.connect("enter", lambda t, x, y: Gdk.DragAction.MOVE)
        row.add_controller(row_drop_target)

        subtitle_text = ""
        preview_widget = None

        if is_folder:
            folder_name = os.path.basename(val) or val
            is_collapsed = full_path_str in window.collapsed_vars
            try:
                item_count = len(os.listdir(val))
            except Exception:
                item_count = 0
            
            subtitle_text = f"{item_count} items"
            preview_widget = Gtk.Image.new_from_icon_name("folder-symbolic")
            preview_widget.set_pixel_size(24)

            row.set_activatable(True)
            row.connect("activated", lambda r, k=key, v=val, c=var_dict: window.open_edit_variable_dialog(k, v, c))

            collapse_btn = Gtk.Button(icon_name="pan-down-symbolic" if not is_collapsed else "pan-end-symbolic")
            collapse_btn.add_css_class("flat")
            collapse_btn.set_valign(Gtk.Align.CENTER)
            collapse_btn.connect("clicked", lambda b, p=full_path_str: window.toggle_var_collapse(p))
            row.add_suffix(collapse_btn)

        elif isinstance(val, str) and os.path.exists(val) and os.path.isfile(val):
            _, ext = os.path.splitext(val.lower())
            filename = os.path.basename(val)

            if ext in image_exts:
                subtitle_text = filename
                try:
                    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(val, 36, 36, True)
                    preview_widget = Gtk.Image.new_from_pixbuf(pixbuf)
                    preview_widget.add_css_class("image-thumbnail")
                except Exception:
                    preview_widget = Gtk.Image.new_from_icon_name("image-x-generic-symbolic")
                    preview_widget.set_pixel_size(24)

            elif ext in video_exts:
                subtitle_text = filename
                preview_widget = Gtk.Image.new_from_icon_name("video-x-generic-symbolic")
                preview_widget.set_pixel_size(24)

            elif ext in text_exts:
                try:
                    with open(val, "r", encoding="utf-8", errors="ignore") as f:
                        sample = f.read(50).replace("\n", " ").strip()
                    subtitle_text = f"{filename} — {sample}..." if sample else filename
                except Exception:
                    subtitle_text = filename
                preview_widget = Gtk.Image.new_from_icon_name("text-x-generic-symbolic")
                preview_widget.set_pixel_size(24)
            else:
                subtitle_text = filename
                try:
                    gfile = Gio.File.new_for_path(val)
                    file_info = gfile.query_info("standard::icon", Gio.FileQueryInfoFlags.NONE, None)
                    gicon = file_info.get_icon() if file_info else None
                    if gicon:
                        preview_widget = Gtk.Image.new_from_gicon(gicon)
                    else:
                        preview_widget = Gtk.Image.new_from_icon_name("text-x-generic-symbolic")
                except Exception:
                    preview_widget = Gtk.Image.new_from_icon_name("text-x-generic-symbolic")
                preview_widget.set_pixel_size(24)

            row.set_activatable(True)
            row.connect("activated", lambda r, k=key, v=val, c=var_dict: window.open_edit_variable_dialog(k, v, c))

        elif isinstance(val, (dict, list)):
            is_collapsed = full_path_str in window.collapsed_vars
            count_str = f"{len(val)} keys" if isinstance(val, dict) else f"{len(val)} items"
            subtitle_text = f"{'Dictionary' if isinstance(val, dict) else 'List'} ({count_str})"

            row.set_activatable(True)
            row.connect("activated", lambda r, k=key, v=val, c=var_dict: window.open_edit_variable_dialog(k, v, c))

            collapse_btn = Gtk.Button(icon_name="pan-down-symbolic" if not is_collapsed else "pan-end-symbolic")
            collapse_btn.add_css_class("flat")
            collapse_btn.set_valign(Gtk.Align.CENTER)
            reveal_holder["btn"] = collapse_btn
            collapse_btn.connect("clicked", lambda b, p=full_path_str, h=reveal_holder: window.toggle_var_collapse(p, h))
            row.add_suffix(collapse_btn)

            add_child_btn = Gtk.Button(icon_name="list-add-symbolic")
            add_child_btn.add_css_class("flat")
            add_child_btn.set_valign(Gtk.Align.CENTER)
            add_child_btn.set_tooltip_text("Add child item")
            if locked:
                add_child_btn.set_sensitive(False)
            add_child_btn.connect("clicked", lambda b, container=val: window.open_add_child_variable_dialog(container))
            row.add_suffix(add_child_btn)

        else:
            val_repr = str(val)
            if len(val_repr) > 60:
                val_repr = val_repr[:57] + "..."
            subtitle_text = val_repr
            row.set_activatable(True)
            row.connect("activated", lambda r, k=key, v=val, c=var_dict: window.open_edit_variable_dialog(k, v, c))

        row.set_subtitle(subtitle_text)

        # Position drag handle strictly as the left-most item before preview widget
        if preview_widget:
            prefix_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            prefix_box.set_valign(Gtk.Align.CENTER)
            prefix_box.append(drag_handle)
            prefix_box.append(preview_widget)
            row.add_prefix(prefix_box)
        else:
            row.add_prefix(drag_handle)

        # Delete works at every level now, matching the actions list.
        del_btn = Gtk.Button(icon_name="user-trash-symbolic")
        del_btn.add_css_class("flat")
        del_btn.add_css_class("error")
        del_btn.add_css_class("variable-delete-btn")  # hover-only visibility
        del_btn.set_valign(Gtk.Align.CENTER)
        del_btn.set_tooltip_text("Delete variable")
        if locked:
            del_btn.set_sensitive(False)
            del_btn.set_tooltip_text("Unlock the project to delete variables")
        del_btn.connect("clicked", lambda b, k=key, c=var_dict: window.delete_variable_item(c, k))
        row.add_suffix(del_btn)

        list_box.append(row)

        target_container = display_val if is_folder else val
        expanded = full_path_str not in window.collapsed_vars
        if isinstance(target_container, (dict, list)) and expanded:
            children_frame = Gtk.ListBox()
            style_nested_frame(children_frame, level + 1)
            populate_var_level(window, target_container, children_frame, level=level + 1, path_prefix="", path_segments=current_segments)

            if is_folder:
                # Folders are listed lazily, so reaching this point already meant a
                # rebuild; a revealer would not add anything here.
                list_box.append(children_frame)
            else:
                # Dictionary / list children are already built, so collapse and
                # expand can animate through a revealer instead of a rebuild.
                revealer = Gtk.Revealer()
                revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
                revealer.set_child(children_frame)
                enable_revealer_animation(revealer)
                revealer.set_reveal_child(True)
                reveal_holder["revealer"] = revealer
                list_box.append(revealer)

    if level == 0:
        window._initialized_collapsed = True
