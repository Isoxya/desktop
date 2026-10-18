# -*- coding: utf-8 -*-
"""Making an extension file from a project's own subflows.

Authoring an extension is ordinary editing: make the subflows in a project
(select cards in the Graph and extract them), then choose which of them to
publish.  The file that results is checked by reading it back exactly as an
installation would.
"""

import copy
import os
import re
import tempfile

from webstudio.extensions.manifest import (
    ACTION_ID_RE, ID_RE, ExtensionError, parse_extension,
)
from webstudio.project import save_app_state
from webstudio.utils.files import atomic_copy_file


def slug(name, fallback="extension"):
    """``acme_tools`` from ``ACME Tools!``."""
    text = re.sub(r"[^0-9a-z]+", "_", str(name or "").lower()).strip("_")
    if not text or not text[0].isalpha():
        text = (fallback + "_" + text).strip("_")
    return text[:40].rstrip("_") or fallback


def action_id(name, taken=()):
    """``Fill_login`` from ``Fill login``, never one in ``taken``."""
    words = re.sub(r"[^0-9A-Za-z]+", " ", str(name or "")).split()
    text = "_".join(word[:1].upper() + word[1:] for word in words) or "Action"
    if not text[0].isalpha():
        text = "A_" + text
    text = text[:56]
    candidate, counter = text, 2
    lowered = {item.lower() for item in taken}
    while candidate.lower() in lowered:
        candidate = f"{text}_{counter}"
        counter += 1
    return candidate


def build_section(name, version, author, description, records):
    """The ``extension`` section that publishes ``records`` as actions."""
    extension_id = slug(name)
    if not ID_RE.match(extension_id):
        raise ExtensionError("Give the extension a name made of letters.")
    entries, taken = [], []
    for record in records:
        key = action_id(record["name"], taken)
        taken.append(key)
        entries.append({
            "id": key, "title": record["name"],
            "summary": str(record.get("subflow_description") or
                           record["name"]),
            "subflow": record["name"]})
        if not ACTION_ID_RE.match(key):
            raise ExtensionError(f'"{record["name"]}" cannot be an action.')
    return {
        "id": extension_id, "name": " ".join(str(name).split()),
        "version": str(version or "").strip(),
        "author": str(author or "").strip(),
        "description": str(description or "").strip(),
        "actions": entries}


def write_extension(path, name, version, author, description, records):
    """Write an extension holding ``records`` (subflow records) to ``path``.

    Nothing is written when the result would not load.
    """
    if not records:
        raise ExtensionError("Choose at least one subflow to publish.")
    section = build_section(name, version, author, description, records)
    chosen = [copy.deepcopy(record) for record in records]
    with tempfile.TemporaryDirectory() as scratch:
        draft = os.path.join(scratch, section["id"] + ".webstudio")
        if not save_app_state(draft, [], {}, {}, local_subflows=chosen,
                              extension=section):
            raise ExtensionError("The extension could not be written.")
        extension = parse_extension(draft)
        atomic_copy_file(draft, path)
    return extension
