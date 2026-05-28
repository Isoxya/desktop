# -*- coding: utf-8 -*-
"""Turning paths, folders and literals into prompt attachments."""

import base64
import mimetypes
import os

from webstudio.utils.text import natural_sort_key
from webstudio.ai.config import IMAGE_EXTS, MAX_FOLDER_FILES, MAX_TEXT_CHARS


def _read_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read(MAX_TEXT_CHARS)
    except OSError:
        return ""

def _flatten(values):
    for value in values or []:
        if isinstance(value, (list, tuple)):
            yield from _flatten(value)
        else:
            yield value

def _folder_files(folder):
    try:
        names = sorted(os.listdir(folder), key=natural_sort_key)
    except OSError:
        return []
    files = []
    for name in names[:MAX_FOLDER_FILES]:
        child = os.path.join(folder, name)
        if os.path.isfile(child):
            files.append(child)
    return files

def _image_mime(path):
    """The MIME type of an image, from its name and then its contents."""
    guessed = mimetypes.guess_type(path)[0]
    if guessed and guessed.startswith("image/"):
        return guessed
    try:
        with open(path, "rb") as handle:
            head = handle.read(16)
    except OSError:
        return "image/png"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"GIF8"):
        return "image/gif"
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith(b"BM"):
        return "image/bmp"
    return "image/png"

def _add_attachment(path, images, sections):
    """Attach one file: an image goes to the model as an image, the rest as text."""
    ext = os.path.splitext(path.lower())[1]
    name = os.path.basename(path)
    if ext in IMAGE_EXTS:
        try:
            with open(path, "rb") as handle:
                data = base64.b64encode(handle.read()).decode("ascii")
        except OSError:
            return
        images.append((_image_mime(path), data))
        return
    sections.append((name, _read_text(path)))

def prepare_attachments(values):
    """Split the attached values into images and readable text sections.

    Returns ``(images, sections)``: the images are ``(mime_type, base64)``
    pairs for a vision capable model, the sections are ``(name, text)`` pairs
    that are appended to the prompt.  A value that is not a path on disk is
    attached as literal text, so a variable holding a note works too.
    """
    images = []
    sections = []
    for value in _flatten(values):
        if value is None:
            continue
        text = str(value)
        if not text:
            continue
        if os.path.isdir(text):
            for child in _folder_files(text):
                _add_attachment(child, images, sections)
            continue
        if os.path.isfile(text):
            _add_attachment(text, images, sections)
            continue
        sections.append((os.path.basename(text) or "attachment", text))
    return images, sections
