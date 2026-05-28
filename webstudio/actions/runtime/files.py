# -*- coding: utf-8 -*-
"""Reading, writing and downloading files for actions."""

import base64
import csv
import io
import json
import os
import tempfile
import urllib.request

from webstudio.actions.runtime.values import resolve_path

_TEXT_BOMS = (
    (b"\x00\x00\xfe\xff", "utf-32"),
    (b"\xff\xfe\x00\x00", "utf-32"),
    (b"\xef\xbb\xbf", "utf-8-sig"),
    (b"\xff\xfe", "utf-16"),
    (b"\xfe\xff", "utf-16"),
)
_TEXT_CONTROLS = "\n\r\t\f\b"


def read_file_content(path):
    """Read a file as text when possible, otherwise as base64 text.

    Returns ``(content, is_text)``.  UTF BOMs are honoured, and a byte stream
    without NULs that decodes as UTF-8 and contains no binary control
    characters is treated as text.  Everything else is base64 encoded.
    """
    with open(path, "rb") as handle:
        data = handle.read()

    for bom, encoding in _TEXT_BOMS:
        if data.startswith(bom):
            try:
                return data.decode(encoding), True
            except UnicodeDecodeError:
                break

    if b"\x00" not in data:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = None
        if text is not None and not any(
                ord(char) < 32 and char not in _TEXT_CONTROLS
                for char in text):
            return text, True

    return base64.b64encode(data).decode("ascii"), False

def csv_cell(value):
    """Turn one variable value into a CSV cell without losing nested data."""
    if value is None:
        return ""
    if isinstance(value, (dict, list, tuple, set, frozenset)):
        if isinstance(value, (set, frozenset)):
            value = list(value)
        return json.dumps(value, ensure_ascii=False, default=str)
    return value

def csv_rows(value):
    """Write the common variable shapes as rows with a useful header.

    Dictionaries become columns.  A list of dictionaries becomes a table with
    a header; a list of rows is written as-is; any other value is one cell.
    """
    if isinstance(value, dict):
        if not value:
            return []
        keys = list(value.keys())
        values = list(value.values())
        if values and all(isinstance(item, (list, tuple)) for item in values) \
                and len({len(item) for item in values}) == 1:
            return (
                [[csv_cell(key) for key in keys]] +
                [[csv_cell(cell) for cell in row] for row in zip(*values)]
            )
        return [
            [csv_cell(key) for key in keys],
            [csv_cell(item) for item in values],
        ]

    if isinstance(value, (list, tuple, set, frozenset)):
        items = list(value)
        if not items:
            return []
        if all(isinstance(item, dict) for item in items):
            keys = []
            for item in items:
                for key in item:
                    if key not in keys:
                        keys.append(key)
            return (
                [[csv_cell(key) for key in keys]] +
                [[csv_cell(item.get(key)) for key in keys] for item in items]
            )
        if all(isinstance(item, (list, tuple)) for item in items):
            return [[csv_cell(cell) for cell in row] for row in items]
        return [[csv_cell(item)] for item in items]

    return [[csv_cell(value)]]

def csv_text(value):
    """Serialize any workflow variable as CSV text."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerows(csv_rows(value))
    return buffer.getvalue()

def save_variable_path(raw_path, file_format, runtime_vars, parent_window):
    """Resolve the destination and add the format's extension when missing."""
    resolved = resolve_path(raw_path or "data", runtime_vars, parent_window)
    if not resolved:
        resolved = "data"
    file_path = os.path.expanduser(str(resolved))
    if file_path.endswith(os.sep):
        raise IsADirectoryError(
            f"'{file_path}' is a directory, not a file")
    root, extension = os.path.splitext(file_path)
    if not extension:
        file_path += ".csv" if file_format == "CSV" else ".json"
    return file_path

def download(url, dest_path, parent_window=None):
    if getattr(parent_window, "stop_requested", False):
        raise RuntimeError("Stopped by user.")
    req = urllib.request.Request(url, headers={"User-Agent": "WebStudio/1.0"})
    directory = os.path.dirname(os.path.abspath(dest_path))
    os.makedirs(directory, exist_ok=True)
    # Download to a temp file first so a failed download never truncates an
    # existing file at the destination.
    fd, tmp_path = tempfile.mkstemp(prefix=".webstudio-dl-", suffix=".part", dir=directory)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp, os.fdopen(fd, "wb") as f:
            while True:
                if getattr(parent_window, "stop_requested", False):
                    raise RuntimeError("Stopped by user.")
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                f.write(chunk)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, dest_path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
