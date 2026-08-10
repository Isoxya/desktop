# -*- coding: utf-8 -*-
"""Turning file values, dictionaries and literals into prompt attachments."""

import base64
import mimetypes

from webstudio.ai.config import IMAGE_EXTS, MAX_FOLDER_FILES, MAX_TEXT_CHARS
from webstudio.variables import FileValue


def _read_text(value):
    try:
        data = value.read_bytes()
    except OSError:
        return ""
    return data.decode("utf-8", errors="replace")[:MAX_TEXT_CHARS]


def _flatten(values):
    for value in values or []:
        if isinstance(value, (list, tuple)):
            yield from _flatten(value)
        else:
            yield value


def _image_mime(name, data):
    """The MIME type of an image, from its name and then its contents."""
    guessed = mimetypes.guess_type(name)[0]
    if guessed and guessed.startswith("image/"):
        return guessed
    head = data[:16]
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


def _add_attachment(value, images, sections):
    """Attach one file value: an image as an image, everything else as text."""
    name = value.name or "attachment"
    extension = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if extension in IMAGE_EXTS:
        try:
            data = value.read_bytes()
        except OSError:
            return
        images.append((_image_mime(name, data),
                       base64.b64encode(data).decode("ascii")))
        return
    sections.append((name, _read_text(value)))


def _walk(value, images, sections, state):
    if value is None:
        return
    if isinstance(value, FileValue):
        if state["files"] >= MAX_FOLDER_FILES:
            return
        state["files"] += 1
        _add_attachment(value, images, sections)
        return
    if isinstance(value, dict):
        for child in value.values():
            _walk(child, images, sections, state)
        return
    if isinstance(value, (list, tuple)):
        for child in value:
            _walk(child, images, sections, state)
        return
    text = str(value)
    if text:
        sections.append(("attachment", text[:MAX_TEXT_CHARS]))


def prepare_attachments(values):
    """Split attached values into images and readable text sections.

    Returns ``(images, sections)``: the images are ``(mime_type, base64)``
    pairs for a vision capable model, and the sections are ``(name, text)``
    pairs appended to the prompt.  File values are read lazily; dictionaries
    and lists are walked.  A scalar value is attached as literal text, never
    as a filesystem path.
    """
    images = []
    sections = []
    state = {"files": 0}
    for value in _flatten(values):
        _walk(value, images, sections, state)
        if state["files"] >= MAX_FOLDER_FILES:
            break
    return images, sections
