# -*- coding: utf-8 -*-
import os
import json
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, GdkPixbuf, Gio, GLib, GObject, Gdk

from webstudio.command_engine.builders import (
    variable_move_command, variable_parent_command,
)
from webstudio import variables as variable_module
from webstudio.settings.ui_preferences import variable_thumbnails_enabled
from webstudio.ui.editor.actions import create_chip
from webstudio.ui.editor import previews
from webstudio.variables.paging import (
    page_slice, should_collapse_container,
)
from webstudio.ui.a11y import describe_icon_controls
from webstudio.ui.animation import enable_revealer_animation
from webstudio.ui.dnd import attach_drag_handle, drop_place, set_drop_zone
from webstudio.ui.list_row_icon import row_icon

from webstudio.ui.icons import Icon

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"}
VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".m4v"}
TEXT_EXTS = {".txt", ".md", ".json", ".py", ".html", ".css", ".js", ".csv", ".xml", ".ini", ".cfg", ".log"}

# Preview work is keyed by the content id, so a rebuild after an unrelated
# variable change does not read the same blob again.  Image decoding happens on
# the shared worker pool in ``previews`` so a large photo cannot freeze the UI.


def _load_thumbnail(value):
    """Decode a file value into the 36 px preview used by the sidebar."""
    data = value.read_bytes()
    stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data))
    return GdkPixbuf.Pixbuf.new_from_stream_at_scale(
        stream, 36, 36, True, None)


def _load_text_preview(value):
    """Read the short first-line preview shown under a text file name."""
    with value.open() as handle:
        return handle.read(50).decode(
            "utf-8", "ignore").replace("\n", " ").strip()


def _apply_thumbnail(image, pixbuf):
    """Apply a decoded thumbnail to a widget that is still in the window."""
    if pixbuf is None or image.get_root() is None:
        return
    image.set_from_pixbuf(pixbuf)


def _finish_thumbnail(key, future):
    """Hand a decoded thumbnail back to the main loop."""
    pixbuf, waiters = previews.finish(key, future)
    for image in waiters:
        _apply_thumbnail(image, pixbuf)
    return GLib.SOURCE_REMOVE


def _request_thumbnail(image, value):
    """Show a thumbnail once a worker has read and decoded the blob.

    The image widget starts with a generic icon.  Repeated requests for the
    same blob while a decode is in flight share that decode, and callbacks for
    rows that a rebuild has already removed are ignored.
    """
    key = ("thumb", value.blob.blob_id)
    cached = previews.request(
        key, image, lambda value=value: _load_thumbnail(value),
        lambda name, future: GLib.idle_add(_finish_thumbnail, name, future))
    if cached is not previews.MISSING and cached is not None:
        image.set_from_pixbuf(cached)


def style_nested_frame(frame, level):
    """Accent-tinted nesting, mirroring how the actions list renders blocks."""
    frame.add_css_class("var-nested")
    frame.add_css_class(f"var-nested-l{min(level, 6)}")
    frame.set_margin_start(14)
    frame.set_margin_end(2)
    frame.set_margin_top(2)
    frame.set_margin_bottom(6)


def variable_entry(card=False):
    """One variable and, when it is a container, its expanding children.

    The entry is a list of its own so an ``Adw.ActionRow`` stays a direct
    child of a list box, and the container's children grow inside the same
    card as its header instead of appearing as a separate panel below it.
    """
    entry = Gtk.ListBox()
    entry.set_selection_mode(Gtk.SelectionMode.NONE)
    entry.set_show_separators(False)
    entry.set_hexpand(True)
    entry.add_css_class("var-entry")
    if card:
        entry.add_css_class("library-card")
        entry.add_css_class("var-card")
    return entry


def _variable_drop_entries(list_box):
    entries = getattr(list_box, "_var_drop_entries", None)
    if entries is None:
        entries = []
        list_box._var_drop_entries = entries
    return entries


def register_variable_drop(list_box, row, on_drop, can_hold=False):
    """Remember a visible row for the list's one drop target."""
    _variable_drop_entries(list_box).append(
        (row, on_drop, bool(can_hold)))


def _resolve_variable_drop(list_box, y):
    """The row and zone under ``y``, or None for an empty list."""
    entries = [
        (row, handler, can_hold)
        for row, handler, can_hold in _variable_drop_entries(list_box)
        if row.get_parent() is not None
    ]
    if not entries:
        return None
    spans = []
    for row, handler, can_hold in entries:
        try:
            ok, rect = row.compute_bounds(list_box)
        except Exception:
            ok = False
        if ok:
            top = float(rect.origin.y)
            bottom = float(rect.origin.y + rect.size.height)
            spans.append((top, bottom, row, handler, can_hold))
    if not spans:
        row, handler, _can_hold = entries[-1]
        return row, handler, "under"
    spans.sort(key=lambda span: span[0])
    if y <= spans[0][0]:
        return spans[0][2], spans[0][3], "above"
    for index, (top, bottom, row, handler, can_hold) in enumerate(spans):
        if top <= y <= bottom:
            return row, handler, drop_place(can_hold, y - top, bottom - top)
        if index + 1 < len(spans):
            next_top = spans[index + 1][0]
            if bottom < y < next_top:
                if y - bottom <= next_top - y:
                    return row, handler, "under"
                next_row = spans[index + 1][2]
                next_handler = spans[index + 1][3]
                return next_row, next_handler, "above"
    last = spans[-1]
    return last[2], last[3], "under"


def install_variable_list_drop(list_box):
    """Use one drop target for the whole list.

    A target on every row left the small gaps between cards, and the empty
    space after the last card, with no destination at all.  One target per
    list resolves the nearest row from the pointer position instead, so a
    drop under the last variable always reaches ``variables\\move_under``.
    """
    if getattr(list_box, "_var_list_drop", None) is not None:
        return

    drop = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
    list_box._var_drop_row = None

    def show_zone(y):
        result = _resolve_variable_drop(list_box, y)
        previous = getattr(list_box, "_var_drop_row", None)
        row = result[0] if result else None
        if previous is not None and previous is not row:
            set_drop_zone(previous, None)
        list_box._var_drop_row = row
        if result is not None:
            set_drop_zone(row, result[2])
        return result

    def on_motion(_target, _x, y):
        show_zone(y)
        return Gdk.DragAction.MOVE

    def on_leave(_target, *_args):
        row = getattr(list_box, "_var_drop_row", None)
        if row is not None:
            set_drop_zone(row, None)
        list_box._var_drop_row = None

    def on_drop(_target, value, _x, y):
        result = show_zone(y)
        on_leave(_target)
        if result is None:
            return False
        _row, handler, place = result
        return handler(value, place)

    drop.connect("motion", on_motion)
    drop.connect("enter", on_motion)
    drop.connect("leave", on_leave)
    drop.connect("drop", on_drop)
    list_box.add_controller(drop)
    list_box._var_list_drop = drop


def add_type_chip(row, val):
    """Attach a value-type chip matching the action-list chip language."""
    if isinstance(val, variable_module.FileValue):
        ext = os.path.splitext(val.name.lower())[1]
        if ext in IMAGE_EXTS:
            text = "Image"
        elif ext in VIDEO_EXTS:
            text = "Video"
        elif ext in TEXT_EXTS:
            text = "Text"
        else:
            text = "File"
        kind = "string"
    elif variable_module.is_secret(val):
        text, kind = "Secret", "variable"
    elif isinstance(val, bool):
        text, kind = "Boolean", "bool"
    elif isinstance(val, int):
        text, kind = "Whole number", "number"
    elif isinstance(val, float):
        text, kind = "Decimal number", "number"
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
    """Add dropped files as FileValues and folders as dictionaries."""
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
        var_name = variable_module.name_from_path(path, "files")

        base_var = var_name
        counter = 1
        while var_name in reserved:
            var_name = f"{base_var}_{counter}"
            counter += 1
        reserved.add(var_name)

        if is_folder:
            value = variable_module.folder_from_path(path)
            type_name = "dictionary"
        else:
            value = variable_module.file_from_path(path)
            type_name = "file"
        added = window.run_variable_insert(
            var_name, type_name, value) or added
    return added


# Building one row per item freezes the sidebar for a large dictionary or list.
# Show a page at a time and keep the rest behind a "Show more" row.
VAR_PAGE_SIZE = 50


def _container_items(container):
    if isinstance(container, dict):
        return list(container.items())
    return list(enumerate(container))


def _add_show_more_row(window, items, container, list_box, level,
                       path_segments, shown):
    """Add a row that appends the next page of a large container."""
    remaining = len(items) - shown
    row = Adw.ActionRow()
    row.set_use_markup(False)
    row.set_title(
        f"Show {min(remaining, VAR_PAGE_SIZE)} more ({remaining} remaining)")
    row.set_activatable(True)
    row.add_css_class("var-row")
    row.add_css_class("action-row")
    entry = variable_entry(card=(level == 0))

    def show_more(*_args):
        parent = entry.get_parent()
        if isinstance(parent, Gtk.ListBoxRow):
            list_box.remove(parent)
        elif parent is not None:
            parent.remove(entry)
        populate_var_level(
            window, container, list_box, level=level, path_prefix="",
            path_segments=path_segments, shown=shown, items=items)

    row.connect("activated", show_more)
    entry.append(row)
    list_box.append(entry)


def _transient_entry(window, segments):
    """The transient registry entry for a top-level row, if it has one."""
    if len(segments) != 1:
        return None
    from webstudio.variables import registry as variable_registry
    entry = variable_registry.find(
        getattr(window, "variable_meta", None) or [], str(segments[0]))
    return entry if entry is not None and entry.transient else None


def _nearest_declared_target(window, segments, place):
    """The real variable a drop on a transient row should move beside."""
    if len(segments) != 1:
        return None
    source = getattr(window, "_var_source", None)
    if not callable(source):
        return None
    try:
        names = list(source())
    except Exception:
        return None
    try:
        index = names.index(str(segments[0]))
    except ValueError:
        return None
    if str(place or "").lower() == "under":
        searches = ((range(index + 1, len(names)), "above"),
                    (range(index - 1, -1, -1), "under"))
    else:
        searches = ((range(index - 1, -1, -1), "under"),
                    (range(index + 1, len(names)), "above"))
    for positions, target_place in searches:
        for position in positions:
            candidate = names[position]
            if _transient_entry(window, [candidate]) is None:
                return [candidate], target_place
    return None


def _add_transient_row(window, name, full_path, list_box):
    """Show a transient value as a read-only row with a Promote command."""
    row = Adw.ActionRow()
    row.set_use_markup(False)
    row.set_title(str(name))
    row.set_subtitle("Transient value")
    row.add_css_class("var-row")
    row.add_css_class("action-row")
    entry = variable_entry(card=True)
    row_widgets = getattr(window, "var_row_widgets", None)
    if row_widgets is not None:
        row_widgets[full_path] = row
    transient_drop = None
    if (not getattr(window, "is_running", False)
            and not getattr(window, "variable_select_mode", False)):
        def on_transient_drop(value, place, at=[name]):
            target = _nearest_declared_target(window, at, place)
            if target is None:
                return False
            segments, target_place = target
            return handle_drop_action(
                window, value, segments, target_place)

        transient_drop = on_transient_drop
    tag = Gtk.Label(label="Transient")
    tag.add_css_class("chip-blue")
    tag.set_valign(Gtk.Align.CENTER)
    row.add_suffix(tag)
    promote = Gtk.Button(label="Promote")
    promote.add_css_class("flat")
    promote.set_valign(Gtk.Align.CENTER)
    promote.set_tooltip_text("Make this value a normal reusable variable")
    promote.connect(
        "clicked", lambda *_:
        getattr(window, "promote_transient", lambda name: None)(name))
    row.add_suffix(promote)
    entry.append(row)
    list_box.append(entry)
    if transient_drop is not None:
        # A transient row cannot be a destination itself, but a drop on it
        # should still land beside the nearest real variable instead of
        # doing nothing.
        register_variable_drop(list_box, row, transient_drop)


def populate_var_children(window, holder):
    """Build a container's first page the first time it is expanded."""
    if holder.get("populated"):
        return
    holder["populated"] = True
    populate_var_level(
        window, holder["container"], holder["frame"],
        level=holder["level"], path_prefix="",
        path_segments=holder["segments"])


def populate_var_level(window, var_dict, list_box, level=0, path_prefix="",
                       path_segments=None, shown=0, items=None):
    if path_segments is None:
        path_segments = path_prefix.split(".") if path_prefix else []

    filter_txt = getattr(window, "var_filter_text", "").lower()
    locked = window.edits_locked()
    select_mode = bool(getattr(window, "variable_select_mode", False))
    top_level_only = bool(getattr(window, "variable_top_level_only", False))
    show_thumbnails = variable_thumbnails_enabled(
        getattr(window, "ui_preferences", None))

    if not hasattr(window, "collapsed_vars"):
        window.collapsed_vars = set()

    if items is None:
        items = _container_items(var_dict)
    install_variable_list_drop(list_box)
    if shown == 0:
        _variable_drop_entries(list_box).clear()
    # A search must scan the whole container to keep the empty state and the
    # match set exactly as they were before paging.
    page, end = page_slice(items, shown, 0 if filter_txt else VAR_PAGE_SIZE)

    image_exts = IMAGE_EXTS
    video_exts = VIDEO_EXTS
    text_exts = TEXT_EXTS

    for idx, (key, val) in enumerate(page, start=shown):
        current_segments = path_segments + [key]
        full_path_str = variable_module.format_path(current_segments)
        transient = _transient_entry(window, current_segments)
        if transient is not None:
            if filter_txt and filter_txt not in str(key).lower():
                continue
            _add_transient_row(window, key, full_path_str, list_box)
            continue

        is_secret_val = variable_module.is_secret(val)
        is_file = isinstance(val, variable_module.FileValue)

        # Containers start collapsed the first time a project is shown.
        if not hasattr(window, "seen_var_paths"):
            window.seen_var_paths = set()
        if full_path_str not in window.seen_var_paths:
            window.seen_var_paths.add(full_path_str)
            first_render = (level == 0
                            and not hasattr(window, "_initialized_collapsed"))
            # Big nested containers also start closed; otherwise opening
            # one folder would build every row below it at once.
            if should_collapse_container(val, first_render):
                window.collapsed_vars.add(full_path_str)

        display_val = val
        shown_val = (variable_module.describe(val) if is_file
                     else variable_module.secret_display(val))
        if filter_txt and filter_txt not in str(key).lower() and filter_txt not in shown_val.lower():
            if not isinstance(display_val, (dict, list)):
                continue

        row = Adw.ActionRow()
        row.set_use_markup(False)  # titles/previews are user data, not Pango markup
        row.set_title(str(key) if isinstance(var_dict, dict) else f"[{key}]")
        row.add_css_class("var-row")
        row.add_css_class("action-row")
        entry = variable_entry(card=(level == 0))
        row_widgets = getattr(window, "var_row_widgets", None)
        if row_widgets is not None:
            row_widgets[full_path_str] = row
        # Filled in for dict/list rows so the collapse button can drive a revealer
        # instead of rebuilding the whole variable tree.
        reveal_holder = {}

        # Value-type chip keeps the variables list visually consistent with the
        # coloured chips used all over the actions list.  Containers already name
        # their type in the subtitle, so they skip the chip.
        if not isinstance(val, (dict, list)):
            add_type_chip(row, val)

        # The drag handle and the drop zones are shared with the actions list.
        # Run mode and the picker's selection mode are read-only, so the
        # reorder handle is not built there.
        run_mode = getattr(window, "is_running", False) or select_mode
        payload_json = json.dumps(current_segments)

        def prepare_variable_drag():
            # On a locked project the handle stays visible (the list looks the
            # same) but starting a drag is refused.
            if window.edits_locked():
                return None
            value = GObject.Value(GObject.TYPE_STRING, payload_json)
            return Gdk.ContentProvider.new_for_value(value)

        drag_handle = None
        if not run_mode:
            def make_variable_icon():
                return row_icon(
                    str(key), shown_val if isinstance(shown_val, str) else "",
                    Adw.StyleManager.get_default().get_dark())

            drag_handle = attach_drag_handle(
                row, prepare_variable_drag, "Drag to reorder or move",
                make_variable_icon)

        def make_drop_handler(segments):
            return lambda value, place: handle_drop_action(
                window, value, segments, place)

        drop_handler = (make_drop_handler(current_segments)
                        if not select_mode else None)

        subtitle_text = ""
        preview_widget = None

        if is_secret_val:
            subtitle_text = "Stored in the OS keyring"
            row.set_activatable(True)
            row.connect("activated", lambda r, k=key, v=val, c=var_dict, s=path_segments: window.open_edit_variable_dialog(k, v, c, s))

        elif is_file:
            _, ext = os.path.splitext(val.name.lower())
            filename = val.name
            subtitle_text = f"{filename} · {val.size} bytes"

            if ext in image_exts:
                if show_thumbnails:
                    # Decode off the UI thread; the generic icon stays until
                    # the worker hands back a scaled pixbuf.
                    preview_widget = Gtk.Image.new_from_icon_name(
                        Icon.FILE_IMAGE)
                    preview_widget.set_pixel_size(24)
                    preview_widget.add_css_class("image-thumbnail")
                    _request_thumbnail(preview_widget, val)
            elif ext in video_exts:
                if show_thumbnails:
                    preview_widget = Gtk.Image.new_from_icon_name(
                        Icon.FILE_VIDEO)
                    preview_widget.set_pixel_size(24)
            elif ext in text_exts:
                sample = previews.cached(
                    ("text", val.blob.blob_id),
                    lambda value=val: _load_text_preview(value))
                if sample:
                    subtitle_text = f"{filename} — {sample}..."
                if show_thumbnails:
                    preview_widget = Gtk.Image.new_from_icon_name(
                        Icon.FILE_TEXT)
                    preview_widget.set_pixel_size(24)
            elif show_thumbnails:
                preview_widget = Gtk.Image.new_from_icon_name(
                    Icon.FILE_TEXT)
                preview_widget.set_pixel_size(24)

            row.set_activatable(True)
            row.connect("activated", lambda r, k=key, v=val, c=var_dict, s=path_segments: window.open_edit_variable_dialog(k, v, c, s))

        elif isinstance(val, (dict, list)):
            is_collapsed = full_path_str in window.collapsed_vars
            count_str = f"{len(val)} keys" if isinstance(val, dict) else f"{len(val)} items"
            subtitle_text = f"{'Dictionary' if isinstance(val, dict) else 'List'} ({count_str})"

            row.set_activatable(True)
            row.connect("activated", lambda r, k=key, v=val, c=var_dict, s=path_segments: window.open_edit_variable_dialog(k, v, c, s))

            if not top_level_only:
                collapse_btn = Gtk.Button(icon_name=Icon.EXPANDED if not is_collapsed else Icon.COLLAPSED)
                collapse_btn.add_css_class("flat")
                collapse_btn.set_valign(Gtk.Align.CENTER)
                collapse_btn.set_tooltip_text("Collapse/Expand section")
                reveal_holder["btn"] = collapse_btn
                collapse_btn.connect("clicked", lambda b, p=full_path_str, h=reveal_holder: window.toggle_var_collapse(p, h))
                row.add_suffix(collapse_btn)

            if not select_mode and not top_level_only:
                add_child_btn = Gtk.Button(icon_name=Icon.ADD)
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
            del_btn = Gtk.Button(icon_name=Icon.DELETE)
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

        configure_row = getattr(window, "configure_variable_row", None)
        if callable(configure_row):
            configure_row(row, full_path_str, display_val)

        describe_icon_controls(row)
        entry.append(row)

        target_container = display_val
        if isinstance(target_container, (dict, list)) and not top_level_only:
            # Search should reveal matching descendants instead of leaving them
            # hidden inside a collapsed container.
            expanded = bool(filter_txt) or (
                full_path_str not in window.collapsed_vars)
            children_frame = Gtk.ListBox()
            style_nested_frame(children_frame, level + 1)

            revealer = Gtk.Revealer()
            revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
            revealer.set_child(children_frame)
            enable_revealer_animation(revealer)
            revealer.set_reveal_child(expanded)
            reveal_holder["revealer"] = revealer
            reveal_holder["frame"] = children_frame
            reveal_holder["container"] = target_container
            reveal_holder["segments"] = current_segments
            reveal_holder["level"] = level + 1
            reveal_holder["populated"] = False
            if expanded:
                populate_var_children(window, reveal_holder)
            entry.append(revealer)

        list_box.append(entry)
        if drop_handler is not None:
            register_variable_drop(
                list_box, row, drop_handler,
                can_hold=isinstance(val, (dict, list)))

    if end < len(items):
        _add_show_more_row(
            window, items, var_dict, list_box, level, path_segments, end)

    if level == 0:
        window._initialized_collapsed = True
