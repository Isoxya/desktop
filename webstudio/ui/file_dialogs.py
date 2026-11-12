# -*- coding: utf-8 -*-
"""One place for every file chooser in the application.

Inside the Flatpak sandbox the host file chooser is the only picker that can
reach files outside the sandbox.  GTK uses the document portal automatically
when ``GTK_USE_PORTAL`` is set, which ``main.py`` does before GTK is imported.

Keeping every chooser here also means filters, initial names and cancellation
behaviour cannot drift between call sites.  A cancelled chooser never calls
back; a real failure calls ``on_error`` when one is supplied.
"""

import os
import time

import gi

gi.require_version("Gtk", "4.0")

from gi.repository import Gio, GLib, Gtk

# xdg-desktop-portal 1.22 and newer can expose documents at /run/flatpak/doc,
# while older clients and some sandboxes use $XDG_RUNTIME_DIR/doc.  A document
# may also be reachable through the app-specific by-app/<app-id> view.
_FLATPAK_DOC_ROOT = "/run/flatpak/doc"


def _unique(values):
    result = []
    for value in values:
        if value and value not in result:
            result.append(value)
    return result


def _document_roots():
    """The document-portal mount points this process may be able to use."""
    roots = []
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if not runtime:
        try:
            runtime = GLib.get_user_runtime_dir()
        except Exception:  # pragma: no cover - defensive
            runtime = ""
    if runtime:
        roots.append(os.path.join(runtime, "doc"))
    roots.append(_FLATPAK_DOC_ROOT)
    return _unique(roots)


def _document_suffix(path):
    for root in _document_roots():
        if path == root:
            return ""
        prefix = root.rstrip("/") + "/"
        if path.startswith(prefix):
            return path[len(prefix):]
    return None


def _document_candidates(path):
    """Equivalent paths for *path* under the known document-portal roots."""
    suffix = _document_suffix(path)
    if suffix is None:
        return []
    app_id = os.environ.get("FLATPAK_ID", "").strip()
    candidates = []
    for root in _document_roots():
        candidates.append(os.path.join(root, suffix))
        if not app_id:
            continue
        app_prefix = "by-app/" + app_id
        if suffix == app_prefix:
            candidates.append(root)
        elif suffix.startswith(app_prefix + "/"):
            candidates.append(os.path.join(
                root, suffix[len(app_prefix) + 1:]))
        else:
            candidates.append(os.path.join(root, "by-app", app_id, suffix))
    return _unique(candidates)


def resolve_picked_path(path, require_exists=True, retry=True):
    """Return a readable equivalent of a document-portal path.

    GTK may hand back a path rooted at ``$XDG_RUNTIME_DIR/doc`` while the
    running sandbox only mounts ``/run/flatpak/doc`` (or the reverse), and a
    document may be reachable only through ``by-app/<app-id>``.  Try those
    forms.  The document FUSE mount can also appear a moment after the portal
    response, so wait briefly before giving up.  Non-portal paths are returned
    unchanged.
    """
    if not path:
        return path
    candidates = _document_candidates(path)
    if not candidates:
        return path

    if not require_exists:
        for candidate in candidates:
            if os.path.exists(candidate):
                return candidate
        return path

    attempts = 12 if retry else 1
    for attempt in range(attempts):
        for candidate in candidates:
            if os.path.exists(candidate):
                return candidate
        if attempt + 1 < attempts:
            time.sleep(0.025)
    return path


def filter_spec(name, patterns):
    """A named pattern filter, e.g. ``filter_spec("Images", ["*.png"])``."""
    file_filter = Gtk.FileFilter()
    file_filter.set_name(name)
    for pattern in patterns:
        file_filter.add_pattern(pattern)
    return file_filter


def project_filter(name="WebStudio Projects (*.webstudio)"):
    return filter_spec(name, ["*.webstudio"])


def _is_filter(value):
    return isinstance(value, Gtk.FileFilter)


def _coerce_filters(filters):
    """Turn the accepted ``filters`` shapes into a list store and default.

    Accepted shapes:
    - ``None`` for no filters,
    - one ``Gtk.FileFilter``,
    - a list/tuple of ``Gtk.FileFilter`` objects,
    - the ``(default_filter, list_store)`` pair that older helpers return,
    - a ``Gio.ListStore`` of ``Gtk.FileFilter``.
    """
    if filters is None:
        return None, None
    if isinstance(filters, Gio.ListStore):
        default = filters.get_item(0) if filters.get_n_items() else None
        return filters, default
    if _is_filter(filters):
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(filters)
        return store, filters
    if isinstance(filters, (list, tuple)):
        items = list(filters)
        if len(items) == 2 and _is_filter(items[0]) and isinstance(
                items[1], Gio.ListStore):
            return items[1], items[0]
        store = Gio.ListStore.new(Gtk.FileFilter)
        default = None
        for item in items:
            if _is_filter(item):
                store.append(item)
                default = default or item
        if store.get_n_items() == 0:
            return None, None
        return store, default
    return None, None


def _apply_common(dialog, title, filters, initial_name=None):
    if title:
        dialog.set_title(str(title))
    store, default = _coerce_filters(filters)
    if store is not None:
        dialog.set_filters(store)
        if default is not None:
            dialog.set_default_filter(default)
    if initial_name:
        dialog.set_initial_name(str(initial_name))
    return dialog


def _finish(result, finish, on_picked, on_error, multiple=False,
            require_exists=False):
    """Read a finished chooser, staying silent on cancellation."""
    try:
        value = finish(result)
    except GLib.Error as exc:
        if _is_cancelled(exc):
            return None
        _report(exc, on_error)
        return None
    except Exception as exc:  # pragma: no cover - defensive
        _report(exc, on_error)
        return None

    if multiple:
        paths = []
        if value is not None:
            for index in range(value.get_n_items()):
                item = value.get_item(index)
                path = item.get_path() if item is not None else None
                if path:
                    paths.append(resolve_picked_path(
                        path, require_exists=require_exists))
        if paths and on_picked is not None:
            on_picked(paths)
        return paths

    path = value.get_path() if value is not None else None
    if path:
        path = resolve_picked_path(path, require_exists=require_exists)
        if on_picked is not None:
            on_picked(path)
    return path


def _is_cancelled(error):
    try:
        return error.matches(Gtk.DialogError.quark(), Gtk.DialogError.DISMISSED)
    except Exception:  # pragma: no cover - very old GTK
        message = str(error).lower()
        return "dismissed" in message or "cancel" in message


def _report(error, on_error):
    if on_error is not None:
        on_error(error)
    else:
        print(f"File chooser failed: {error}")


def open_file(parent, title, filters=None, initial_name=None,
              on_picked=None, on_error=None):
    """Ask for one existing file; ``on_picked(path)`` receives the path."""
    dialog = _apply_common(
        Gtk.FileDialog.new(), title, filters, initial_name)
    dialog.open(
        parent, None,
        lambda dlg, result: _finish(
            result, dlg.open_finish, on_picked, on_error,
            require_exists=True))
    return dialog


def save_file(parent, title, filters=None, initial_name=None,
              on_picked=None, on_error=None):
    """Ask where to save; ``on_picked(path)`` receives the destination."""
    dialog = _apply_common(
        Gtk.FileDialog.new(), title, filters, initial_name)
    dialog.save(
        parent, None,
        lambda dlg, result: _finish(
            result, dlg.save_finish, on_picked, on_error))
    return dialog


def select_folder(parent, title, initial_name=None,
                  on_picked=None, on_error=None):
    """Ask for one folder; ``on_picked(path)`` receives the path."""
    dialog = _apply_common(Gtk.FileDialog.new(), title, None, initial_name)
    dialog.select_folder(
        parent, None,
        lambda dlg, result: _finish(
            result, dlg.select_folder_finish, on_picked, on_error,
            require_exists=True))
    return dialog
