# -*- coding: utf-8 -*-
"""UX-02: import failures are reported, cancellations stay quiet."""

import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from tests.support import RecordingToastOverlay
from webstudio.projects.importing import ProjectImporter, SubflowImporter


def _write_archive(path, data=None):
    payload = dict(data if data is not None else {
        "actions": [], "variables": {},
    })
    payload.setdefault("schema_version", 1)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("manifest.json", json.dumps({
            "format": "webstudio-project", "version": 1,
        }))
        archive.writestr("project.json", json.dumps(payload))


class ProjectImportTest(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self._temporary.name)
        self.toast = RecordingToastOverlay()
        self.errors = []

    def tearDown(self):
        self._temporary.cleanup()

    def _importer(self, **kwargs):
        return ProjectImporter(
            parent_window=None,
            dialog_parent=None,
            on_done=lambda *_: None,
            on_error=lambda heading, body: self.errors.append((heading, body)),
            toast=self.toast.add_toast,
            library_dir=str(self.directory),
            **kwargs,
        )

    def test_corrupt_project_import_shows_toast(self):
        corrupt = self.directory / "broken.webstudio"
        corrupt.write_text("this is not a project", encoding="utf-8")

        self._importer().start_with_path(str(corrupt))

        self.assertTrue(self.toast.toasts)
        self.assertTrue(self.errors)

    def test_cancel_import_does_not_toast(self):
        valid = self.directory / "fine.webstudio"
        _write_archive(valid)

        # A cancelled replace confirmation never calls back into the importer.
        self._importer(confirm=lambda *_args: None).start_with_path(str(valid))

        self.assertEqual(self.toast.toasts, [])
        self.assertEqual(self.errors, [])


class SubflowImportTest(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self._temporary.name)
        self.toast = RecordingToastOverlay()
        self.errors = []
        self.imported = []

    def tearDown(self):
        self._temporary.cleanup()

    def test_corrupt_subflow_import_shows_toast(self):
        corrupt = self.directory / "broken.webstudio"
        corrupt.write_bytes(b"PK\x03\x04 truncated")

        SubflowImporter(
            toast=self.toast.add_toast,
            on_error=lambda heading, body: self.errors.append((heading, body)),
            on_imported=self.imported.append,
        ).start(str(corrupt))

        self.assertTrue(self.toast.toasts)
        self.assertTrue(self.errors)
        self.assertEqual(self.imported, [])


if __name__ == "__main__":
    unittest.main()
