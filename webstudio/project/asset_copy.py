# -*- coding: utf-8 -*-
"""Copy file and folder values into the project before they are saved.

A file or folder variable is still a string path while the project is open.
Copying it into the project's private asset cache as soon as it is chosen means
the project owns its copy immediately: the user can move or delete the original
without breaking the current session.
"""

import hashlib
import os
import shutil

from webstudio.project.archive import ASSET_KEY, asset_root
from webstudio.secrets import is_secret
from webstudio.utils.files import atomic_copy_file, clone_file


def _expanded(path):
    return os.path.abspath(os.path.expanduser(str(path or "")))


def _protected(path):
    """Never copy a whole filesystem or a parent of the home directory."""
    home = _expanded("~")
    root = _expanded(os.sep)
    return path == root or path == home or home.startswith(path + os.sep)


def _inside(path, root):
    return path == root or path.startswith(root + os.sep)


def _destination(source, root):
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()[:16]
    base = os.path.basename(source.rstrip(os.sep)) or "asset"
    return os.path.join(root, "assets", digest, base)


def _remove(destination):
    """Clear a file or folder so the source can replace it."""
    if os.path.islink(destination) or os.path.isfile(destination):
        try:
            os.remove(destination)
        except OSError:
            pass
    elif os.path.isdir(destination):
        shutil.rmtree(destination, ignore_errors=True)


def internalize_asset(path, project_path):
    """Copy one existing file/folder into ``project_path``'s asset cache.

    Paths already inside the cache and paths that could not be copied safely
    are returned unchanged.  The returned path is what the project should use
    from then on.
    """
    source = _expanded(path)
    if not project_path or not (os.path.isfile(source) or os.path.isdir(source)):
        return path
    if _protected(source):
        return path

    root = _expanded(asset_root(project_path))
    if _inside(source, root):
        return source
    if _inside(root, source):
        # Copying a folder that contains the cache would recursively copy the
        # copy.  The cache is an implementation detail, not project content.
        return path

    destination = _destination(source, root)
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    _remove(destination)
    if os.path.isdir(source):
        shutil.copytree(source, destination, copy_function=clone_file)
    else:
        atomic_copy_file(source, destination)
    return destination


def internalize_assets(value, project_path):
    """Replace every existing file/folder path in ``value`` with its project copy."""
    if not project_path:
        return value

    def visit(node):
        if is_secret(node):
            return node
        if isinstance(node, dict):
            if ASSET_KEY in node and node.get("kind") in ("file", "folder"):
                return node
            return {key: visit(item) for key, item in node.items()}
        if isinstance(node, list):
            return [visit(item) for item in node]
        if not isinstance(node, str):
            return node
        text = node.strip()
        if not text:
            return node
        return internalize_asset(text, project_path)

    return visit(value)


__all__ = ["internalize_asset", "internalize_assets"]
