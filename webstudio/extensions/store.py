# -*- coding: utf-8 -*-
"""The extensions installed on this machine.

Installing copies the extension's file into the application data folder; the
actions it provides are registered while it is installed and enabled.  A file
that cannot be read does not stop the others from loading: it is kept in
``problems`` so the Settings page can say what is wrong with it.
"""

import json
import os

from webstudio.actions import registry
from webstudio.app.paths import app_data_dir
from webstudio.extensions.manifest import (
    ExtensionError, parse_extension,
)
from webstudio.extensions.runtime import make_run
from webstudio.utils.files import atomic_copy_file, atomic_write_text

EXTENSION_SUFFIX = ".webstudio"


def extensions_dir():
    return os.path.join(app_data_dir(), "extensions")


def state_path():
    return os.path.join(app_data_dir(), "extensions.json")


class ExtensionStore:
    def __init__(self, directory=None, state=None):
        self.directory = directory or extensions_dir()
        self.state = state or state_path()
        self.extensions = {}
        self.problems = []

    # -- what is installed --------------------------------------------------- #
    def _disabled(self):
        try:
            with open(self.state, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return set()
        names = data.get("disabled") if isinstance(data, dict) else None
        return {str(item) for item in names or []}

    def _save_disabled(self, disabled):
        atomic_write_text(
            self.state, json.dumps({"disabled": sorted(disabled)}, indent=2))

    def _file(self, extension_id):
        return os.path.join(self.directory, extension_id + EXTENSION_SUFFIX)

    def listed(self):
        """The installed extensions, by name."""
        return sorted(self.extensions.values(),
                      key=lambda item: item.name.lower())

    # -- registering ------------------------------------------------------------ #
    def _register(self, extension):
        for action in extension.actions:
            registry.register_extension_action(
                action.spec, make_run(action.record), extension.id,
                action.title)

    def _unregister(self, extension_id):
        registry.unregister_extension(extension_id)

    def load_all(self):
        """Read every installed file and register the enabled ones."""
        for extension_id in list(self.extensions):
            self._unregister(extension_id)
        self.extensions = {}
        self.problems = []
        try:
            names = sorted(os.listdir(self.directory))
        except OSError:
            return self.extensions
        disabled = self._disabled()
        for name in names:
            if not name.endswith(EXTENSION_SUFFIX):
                continue
            path = os.path.join(self.directory, name)
            try:
                extension = parse_extension(path)
                if extension.id + EXTENSION_SUFFIX != name:
                    raise ExtensionError(
                        f'The file is named "{name}" but holds the '
                        f'extension "{extension.id}".')
                extension.enabled = extension.id not in disabled
                if extension.enabled:
                    self._register(extension)
            except (ExtensionError, ValueError) as exc:
                self.problems.append((name, str(exc)))
                continue
            self.extensions[extension.id] = extension
        return self.extensions

    # -- changing what is installed ---------------------------------------------- #
    def install(self, source):
        """Add an extension from a ``.webstudio`` file.

        Returns ``(extension, previous)``; ``previous`` is the version it
        replaced, if there was one.  Nothing changes when the file is refused.
        """
        source = os.path.abspath(os.path.expanduser(str(source or "")))
        if not os.path.isfile(source):
            raise ExtensionError("The file does not exist.")
        extension = parse_extension(source)
        previous = self.extensions.get(extension.id)
        if previous is not None:
            self._unregister(extension.id)
        destination = self._file(extension.id)
        try:
            atomic_copy_file(source, destination)
        except OSError as exc:
            if previous is not None and previous.enabled:
                self._register(previous)
            raise ExtensionError(f"Could not install it: {exc}") from exc
        extension.path = destination
        disabled = self._disabled()
        # Installing is choosing to use it, even if it was turned off before.
        if extension.id in disabled:
            disabled.discard(extension.id)
            self._save_disabled(disabled)
        extension.enabled = True
        self._register(extension)
        self.extensions[extension.id] = extension
        self.problems = [item for item in self.problems
                         if item[0] != extension.id + EXTENSION_SUFFIX]
        return extension, previous

    def remove(self, extension_id):
        """Uninstall an extension and delete its file."""
        extension = self.extensions.pop(extension_id, None)
        self._unregister(extension_id)
        try:
            os.remove(self._file(extension_id))
        except FileNotFoundError:
            pass
        disabled = self._disabled()
        if extension_id in disabled:
            disabled.discard(extension_id)
            self._save_disabled(disabled)
        return extension

    def set_enabled(self, extension_id, enabled):
        """Turn an installed extension's actions on or off."""
        extension = self.extensions.get(extension_id)
        if extension is None:
            raise ExtensionError("That extension is not installed.")
        if bool(enabled) == extension.enabled:
            return extension
        if enabled:
            self._register(extension)
        else:
            self._unregister(extension_id)
        extension.enabled = bool(enabled)
        disabled = self._disabled()
        (disabled.discard if enabled else disabled.add)(extension_id)
        self._save_disabled(disabled)
        return extension


_STORE = None


def get_store():
    """The store for this machine, created on first use."""
    global _STORE
    if _STORE is None:
        _STORE = ExtensionStore()
    return _STORE


def load_installed():
    """Register the installed extensions' actions.  Call once at startup."""
    return get_store().load_all()
