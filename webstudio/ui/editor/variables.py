# -*- coding: utf-8 -*-
import os
import json
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, GdkPixbuf, Gio, GObject, Gdk

from webstudio.command_engine.builders import (
    variable_add_command, variable_move_command, variable_parent_command,
)
from webstudio import variables as variable_module
from webstudio.settings.ui_preferences import variable_thumbnails_enabled
from webstudio.ui.editor.actions import create_chip
from webstudio.ui.a11y import describe_icon_controls
from webstudio.ui.animation import enable_revealer_animation
from webstudio.ui.dnd import attach_drag_handle, attach_row_drop_target
from webstudio.utils.text import natural_sort_key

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
    elif variable_module.is_secret(val):
        text, kind = "Secret", "variable"
    elif isinstance(val, bool):
        text, kind = "Boolean", "bool"
    elif isinstance(val, int):
        text, kind = "Whole number", "number"
    elif isinstance(val, float):
        text, kind = "Decimal number", "number"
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


def handle_drop_action(window, source_payload, target_segments, place="above"):
    # A locked project refuses moves; the command engine repeats the guard so
    # no caller can bypass it.
    if window.refuse_edit():
        return False
    try:
        source_segments = json.loads(source_payload)
    except Exception:
        # A file drag can arrive as a URI string on a row that accepts text.
        return handle_external_drop(window, source_payload)
    if not isinstance(source_segments, list):
        return handle_external_drop(window, source_payload)

    if source_segments == target_segments:
        return False

    source_ref = variable_module.format_path(source_segments)
    target_ref = variable_module.format_path(target_segments)
    place = str(place or "above").lower()
    if place in ("inside", "parent"):
        line = variable_parent_command(source_ref, target_ref)
    elif place in ("under", "below"):
        line = variable_move_command(source_ref, target_ref, "under")
    else:
        line = variable_move_command(source_ref, target_ref, "above")
    return window.run_variable_command(line)


def _drop_items(value):
    """The files and URI strings carried by one external drop value."""
    if value is None:
        return []
    if hasattr(value, "get_files"):
        try:
            return list(value.get_files())
        except Exception:
            return []
    if isinstance(value, Gio.File):
        return [value]
    if isinstance(value, str):
        # A file drop may arrive as a text/uri-list payload.
        return [line.strip() for line in value.splitlines()
                if line.strip() and not line.lstrip().startswith("#")]
    if isinstance(value, (list, tuple, set)):
        items = []
        for item in value:
            items.extend(_drop_items(item))
        return items
    return [value]


def _drop_path(item):
    """The local path behind a dropped file or URI, or None."""
    if isinstance(item, Gio.File):
        try:
            return item.get_path()
        except Exception:
            return None
    text = str(item or "").strip()
    if not text:
        return None
    if text.startswith("file:") or "://" in text:
        try:
            return Gio.File.new_for_uri(text).get_path()
        except Exception:
            return None
    return text


def handle_external_drop(window, files):
    """Add dropped files and folders as file/folder variables."""
    if getattr(window, "is_running", False) or window.refuse_edit():
        return False

    variables = getattr(window, "variables", None)
    reserved = set(variables.keys()) if isinstance(variables, dict) else set()
    added = False

    for item in _drop_items(files):
        path = _drop_path(item)
        if not path:
            continue
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.exists(path):
            continue

        is_folder = os.path.isdir(path)
        var_name = variable_module.name_from_path(
            path, "folder" if is_folder else "file")

        base_var = var_name
        counter = 1
        while var_name in reserved:
            var_name = f"{base_var}_{counter}"
            counter += 1
        reserved.add(var_name)

        added = window.run_variable_command(
            variable_add_command(
                var_name, "folder" if is_folder else "file",
                path, path=var_name)) or added
    return added


def populate_var_level(window, var_dict, list_box, level=0, path_prefix="", path_segments=None):
    if path_segments is None:
        path_segments = path_prefix.split(".") if path_prefix else []

    filter_txt = getattr(window, "var_filter_text", "").lower()
    locked = window.edits_locked()
    show_thumbnails = variable_thumbnails_enabled(
        getattr(window, "ui_preferences", None))

    if not hasattr(window, "collapsed_vars"):
        window.collapsed_vars = set()

    items = list(var_dict.items() if isinstance(var_dict, dict) else enumerate(var_dict))

    image_exts = IMAGE_EXTS
    video_exts = VIDEO_EXTS
    text_exts = TEXT_EXTS

    for idx, (key, val) in enumerate(items):
        current_segments = path_segments + [key]
        full_path_str = ".".join(str(s) for s in current_segments)

        is_secret_val = variable_module.is_secret(val)
        is_folder = (not is_secret_val and isinstance(val, str)
                     and os.path.exists(val) and os.path.isdir(val))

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
                entries = sorted(os.listdir(val), key=natural_sort_key)
                display_val = {}
                if full_path_str in window.collapsed_vars:
                    entries = []  # not shown, so don't build anything for it
                for entry in entries[:MAX_FOLDER_ENTRIES]:
                    display_val[entry] = os.path.join(val, entry)
                if len(entries) > MAX_FOLDER_ENTRIES:
                    display_val[f"... {len(entries) - MAX_FOLDER_ENTRIES} more items not shown"] = ""
            except Exception:
                display_val = {}

        shown_val = variable_module.secret_display(val)
        if filter_txt and filter_txt not in str(key).lower() and filter_txt not in shown_val.lower():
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

        # The drag handle and the drop zones are shared with the actions list.
        # Run mode is read-only, so the reorder handle is not built there.
        run_mode = getattr(window, "is_running", False)
        payload_json = json.dumps(current_segments)

        def prepare_variable_drag():
            # On a locked project the handle stays visible (the list looks the
            # same) but starting a drag is refused.
            if window.edits_locked():
                return None
            return Gdk.ContentProvider.new_for_value(payload_json)

        drag_handle = None
        if not run_mode:
            drag_handle = attach_drag_handle(
                row, prepare_variable_drag, "Drag to reorder or move")

        def make_drop_handler(segments):
            return lambda value, place: handle_drop_action(
                window, value, segments, place)

        attach_row_drop_target(
            row,
            GObject.TYPE_STRING,
            isinstance(val, (dict, list)),
            make_drop_handler(current_segments),
        )

        subtitle_text = ""
        preview_widget = None

        if is_secret_val:
            subtitle_text = "Stored in the OS keyring"
            row.set_activatable(True)
            row.connect("activated", lambda r, k=key, v=val, c=var_dict, s=path_segments: window.open_edit_variable_dialog(k, v, c, s))

        elif is_folder:
            is_collapsed = full_path_str in window.collapsed_vars
            try:
                item_count = len(os.listdir(val))
            except Exception:
                item_count = 0
            
            subtitle_text = f"{item_count} items"
            if show_thumbnails:
                preview_widget = Gtk.Image.new_from_icon_name("folder-symbolic")
                preview_widget.set_pixel_size(24)

            row.set_activatable(True)
            row.connect("activated", lambda r, k=key, v=val, c=var_dict, s=path_segments: window.open_edit_variable_dialog(k, v, c, s))

            collapse_btn = Gtk.Button(icon_name="pan-down-symbolic" if not is_collapsed else "pan-end-symbolic")
            collapse_btn.add_css_class("flat")
            collapse_btn.set_valign(Gtk.Align.CENTER)
            collapse_btn.set_tooltip_text("Collapse/Expand section")
            collapse_btn.connect("clicked", lambda b, p=full_path_str: window.toggle_var_collapse(p))
            row.add_suffix(collapse_btn)

        elif isinstance(val, str) and os.path.exists(val) and os.path.isfile(val):
            _, ext = os.path.splitext(val.lower())
            filename = os.path.basename(val)

            if ext in image_exts:
                subtitle_text = filename
                if show_thumbnails:
                    try:
                        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                            val, 36, 36, True)
                        preview_widget = Gtk.Image.new_from_pixbuf(pixbuf)
                        preview_widget.add_css_class("image-thumbnail")
                    except Exception:
                        preview_widget = Gtk.Image.new_from_icon_name(
                            "image-x-generic-symbolic")
                        preview_widget.set_pixel_size(24)

            elif ext in video_exts:
                subtitle_text = filename
                if show_thumbnails:
                    preview_widget = Gtk.Image.new_from_icon_name(
                        "video-x-generic-symbolic")
                    preview_widget.set_pixel_size(24)

            elif ext in text_exts:
                try:
                    with open(val, "r", encoding="utf-8", errors="ignore") as f:
                        sample = f.read(50).replace("\n", " ").strip()
                    subtitle_text = f"{filename} — {sample}..." if sample else filename
                except Exception:
                    subtitle_text = filename
                if show_thumbnails:
                    preview_widget = Gtk.Image.new_from_icon_name(
                        "text-x-generic-symbolic")
                    preview_widget.set_pixel_size(24)
            else:
                subtitle_text = filename
                if show_thumbnails:
                    try:
                        gfile = Gio.File.new_for_path(val)
                        file_info = gfile.query_info(
                            "standard::icon", Gio.FileQueryInfoFlags.NONE, None)
                        gicon = file_info.get_icon() if file_info else None
                        if gicon:
                            preview_widget = Gtk.Image.new_from_gicon(gicon)
                        else:
                            preview_widget = Gtk.Image.new_from_icon_name(
                                "text-x-generic-symbolic")
                    except Exception:
                        preview_widget = Gtk.Image.new_from_icon_name(
                            "text-x-generic-symbolic")
                    preview_widget.set_pixel_size(24)

            row.set_activatable(True)
            row.connect("activated", lambda r, k=key, v=val, c=var_dict, s=path_segments: window.open_edit_variable_dialog(k, v, c, s))

        elif isinstance(val, (dict, list)):
            is_collapsed = full_path_str in window.collapsed_vars
            count_str = f"{len(val)} keys" if isinstance(val, dict) else f"{len(val)} items"
            subtitle_text = f"{'Dictionary' if isinstance(val, dict) else 'List'} ({count_str})"

            row.set_activatable(True)
            row.connect("activated", lambda r, k=key, v=val, c=var_dict, s=path_segments: window.open_edit_variable_dialog(k, v, c, s))

            collapse_btn = Gtk.Button(icon_name="pan-down-symbolic" if not is_collapsed else "pan-end-symbolic")
            collapse_btn.add_css_class("flat")
            collapse_btn.set_valign(Gtk.Align.CENTER)
            collapse_btn.set_tooltip_text("Collapse/Expand section")
            reveal_holder["btn"] = collapse_btn
            collapse_btn.connect("clicked", lambda b, p=full_path_str, h=reveal_holder: window.toggle_var_collapse(p, h))
            row.add_suffix(collapse_btn)

            add_child_btn = Gtk.Button(icon_name="list-add-symbolic")
            add_child_btn.add_css_class("flat")
            add_child_btn.set_valign(Gtk.Align.CENTER)
            add_child_btn.set_tooltip_text("Add child item")
            if locked:
                add_child_btn.set_sensitive(False)
            add_child_btn.connect("clicked", lambda b, container=val, s=current_segments: window.open_add_child_variable_dialog(container, s))
            row.add_suffix(add_child_btn)

        else:
            val_repr = variable_module.secret_display(val)
            if len(val_repr) > 60:
                val_repr = val_repr[:57] + "..."
            subtitle_text = val_repr
            row.set_activatable(True)
            row.connect("activated", lambda r, k=key, v=val, c=var_dict, s=path_segments: window.open_edit_variable_dialog(k, v, c, s))

        row.set_subtitle(subtitle_text)

        # Position drag handle strictly as the left-most item before preview
        # widget.  In run mode there is no handle, but previews stay visible.
        if preview_widget:
            prefix_box = Gtk.Box(
                orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            prefix_box.set_valign(Gtk.Align.CENTER)
            if drag_handle is not None:
                prefix_box.append(drag_handle)
            prefix_box.append(preview_widget)
            row.add_prefix(prefix_box)
        elif drag_handle is not None:
            row.add_prefix(drag_handle)

        # Delete works at every level in edit mode, matching the actions list.
        # Run mode is read-only for project variables, so the trash control is
        # not built at all; there is nothing to reveal on hover.
        if not run_mode:
            del_btn = Gtk.Button(icon_name="user-trash-symbolic")
            del_btn.add_css_class("flat")
            del_btn.add_css_class("error")
            # hover-only visibility
            del_btn.add_css_class("variable-delete-btn")
            del_btn.set_valign(Gtk.Align.CENTER)
            del_btn.set_tooltip_text("Delete variable")
            if locked:
                del_btn.set_sensitive(False)
                del_btn.set_tooltip_text(
                    "Unlock the project to delete variables")
            del_btn.connect(
                "clicked",
                lambda b, k=key, c=var_dict, s=path_segments:
                window.delete_variable_item(c, k, s))

            # A revealer collapses to zero width while hidden, so the trash
            # button never reserves space in the row.  Hovering the row slides
            # it in.
            del_revealer = Gtk.Revealer()
            del_revealer.set_transition_type(
                Gtk.RevealerTransitionType.SLIDE_LEFT)
            del_revealer.set_transition_duration(160)
            del_revealer.set_reveal_child(False)
            del_revealer.set_valign(Gtk.Align.CENTER)
            del_revealer.set_child(del_btn)
            row.add_suffix(del_revealer)

            hover = Gtk.EventControllerMotion()
            hover.connect(
                "enter", lambda *_, r=del_revealer: r.set_reveal_child(True))
            hover.connect(
                "leave", lambda *_, r=del_revealer: r.set_reveal_child(False))
            row.add_controller(hover)

        describe_icon_controls(row)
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
