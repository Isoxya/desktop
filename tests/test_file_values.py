# -*- coding: utf-8 -*-
"""Lazy file values and their blob sources."""

import hashlib
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from webstudio.variables.file_value import (
    BlobCache, BlobIntegrityError, BlobMissingError, BlobRef, BlobResolver,
    FileValue, MemoryBlob, PathBlobSource, ProjectBlobStore, decode_file_values,
    encode_file_values, is_file_descriptor,
)


class FileValueTest(unittest.TestCase):
    def test_value_is_a_lazy_handle(self):
        value = FileValue.from_text("notes.txt", "hello")
        self.assertEqual(value.name, "notes.txt")
        self.assertEqual(value.size, 5)
        self.assertEqual(value.blob_id,
                         hashlib.sha256(b"hello").hexdigest())
        self.assertTrue(value.is_loaded)
        self.assertEqual(value.text(), "hello")
        with value.open() as handle:
            self.assertEqual(handle.read(), b"hello")

    def test_replace_makes_a_new_immutable_value(self):
        first = FileValue.from_text("notes.txt", "one")
        second = first.replace(b"two", name="other.txt")
        self.assertNotEqual(first.blob_id, second.blob_id)
        self.assertEqual(first.text(), "one")
        self.assertEqual(second.text(), "two")
        self.assertEqual(second.name, "other.txt")

        with self.assertRaises(AttributeError):
            first.name = "changed"

    def test_deepcopy_shares_the_immutable_handle(self):
        import copy

        value = FileValue.from_text("notes.txt", "hello")
        clone = copy.deepcopy({"file": value})
        self.assertIs(clone["file"], value)

    def test_missing_blob_is_an_explicit_error(self):
        value = FileValue("missing.txt", BlobRef("a" * 64), 3)
        with self.assertRaises(BlobMissingError):
            value.read_bytes()

    def test_hash_is_verified_on_read(self):
        source = MemoryBlob({"a" * 64: b"wrong"})
        value = FileValue("notes.txt", BlobRef("a" * 64, source), 5)
        with self.assertRaises(BlobIntegrityError):
            value.read_bytes()

    def test_size_is_verified_on_read(self):
        value = FileValue.from_text("notes.txt", "hello")
        shortened = FileValue(value.name, value.blob, 3)
        with self.assertRaises(BlobIntegrityError):
            shortened.read_bytes()


class BlobSourceTest(unittest.TestCase):
    def test_resolver_tries_sources_in_order(self):
        memory = MemoryBlob()
        blob_id = memory.put(b"memory")
        missing = MemoryBlob()
        resolver = BlobResolver(missing, memory)
        self.assertTrue(resolver.exists(blob_id))
        self.assertEqual(resolver.read(blob_id), b"memory")
        with self.assertRaises(BlobMissingError):
            resolver.read("b" * 64)

    def test_cache_stores_flat_content_addressed_files(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = BlobCache(directory)
            blob_id = cache.put(b"cached")
            self.assertTrue(cache.exists(blob_id))
            self.assertEqual(Path(cache.path_for(blob_id)).read_bytes(), b"cached")
            self.assertEqual(cache.read(blob_id), b"cached")
            self.assertEqual(os.listdir(directory), [blob_id])

    def test_path_source_is_for_migration_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "note.txt"
            path.write_text("hello", encoding="utf-8")
            source = PathBlobSource()
            value = FileValue.from_path("note.txt", path, source)
            self.assertEqual(value.text(), "hello")
            self.assertFalse(value.is_loaded)
            path.write_text("changed", encoding="utf-8")
            with self.assertRaises(BlobIntegrityError):
                value.read_bytes()

    def test_project_store_reads_flat_members_on_demand(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.webstudio"
            data = b"archived"
            blob_id = hashlib.sha256(data).hexdigest()
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.json", "{}")
                archive.writestr(f"files/{blob_id}", data)
            value = FileValue(
                "archived.txt", BlobRef(blob_id, ProjectBlobStore(path)), len(data))
            self.assertFalse(value.is_loaded)
            self.assertEqual(value.read_bytes(), data)

            with value.open() as handle:
                self.assertEqual(handle.read(), data)


class DescriptorTest(unittest.TestCase):
    def test_descriptor_round_trip_is_nested_and_byte_free(self):
        file_value = FileValue.from_text("january.pdf", "hello")
        variables = {
            "invoices": {
                "2026": {
                    "january.pdf": file_value,
                    "amounts": [120.0, 80.0],
                }
            }
        }
        encoded = encode_file_values(variables)
        text = json.dumps(encoded)
        self.assertNotIn("hello", text)
        self.assertTrue(is_file_descriptor(
            encoded["invoices"]["2026"]["january.pdf"]))

        decoded = decode_file_values(encoded, file_value.blob.source)
        restored = decoded["invoices"]["2026"]["january.pdf"]
        self.assertIsInstance(restored, FileValue)
        self.assertEqual(restored.text(), "hello")

    def test_encoding_reuses_containers_without_file_values(self):
        actions = [{"id": "a", "name": "Open_URL", "children": []}]
        chat = [{"role": "user", "content": "hi"}]
        self.assertIs(encode_file_values(actions), actions)
        self.assertIs(encode_file_values(chat), chat)

        mixed = {
            "actions": actions,
            "file": FileValue.from_text("a.txt", "a"),
        }
        encoded = encode_file_values(mixed)
        self.assertIsNot(encoded, mixed)
        self.assertIs(encoded["actions"], actions)
        self.assertTrue(is_file_descriptor(encoded["file"]))

    def test_invalid_descriptor_is_rejected(self):
        with self.assertRaises(ValueError):
            FileValue.from_descriptor({"__webstudio_file__": {"size": 1}})
        with self.assertRaises(ValueError):
            FileValue.from_descriptor({"__webstudio_file__": {"blob": "x"}})


if __name__ == "__main__":
    unittest.main()
