# -*- coding: utf-8 -*-
"""The extension catalog: parsing, caching, checksums, and downloads."""

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from isoxya.extensions.catalog import (
    CATALOG_RAW_BASE, CATALOG_URL, CatalogEntry, CatalogError,
    download_extension, fetch_catalog, load_cached_catalog, parse_catalog,
)
from isoxya.extensions.manifest import ExtensionError, parse_extension
from isoxya.extensions.store import ExtensionStore


class FakeResponse:
    def __init__(self, data, content_type="application/json", length=None):
        self.data = data
        self.headers = {"Content-Type": content_type}
        if length is not None:
            self.headers["Content-Length"] = str(length)
        self.closed = False

    def read(self, amount=-1):
        if amount is None or amount < 0:
            return self.data
        return self.data[:amount]

    def close(self):
        self.closed = True


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = self.directory.name
        self.cache = os.path.join(self.root, "cache.json")

    def payload(self, **changes):
        entry = {
            "id": "acme",
            "name": "ACME Tools",
            "version": "1.2.0",
            "author": "Ann",
            "description": "Helpers for the web.",
            "file": "extensions/acme/acme-1.2.0.isy",
            "sha256": "a" * 64,
            "homepage": "https://example.com/acme",
            "isoxya_version": "26.12.10",
            "license": "GPL-3.0-or-later",
            "size": 123,
        }
        entry.update(changes)
        return {
            "schema": 1,
            "name": "Isoxya Extension Store",
            "repository": "https://github.com/Isoxya/extensions",
            "branch": "main",
            "updated": "2026-12-09",
            "extensions": [entry],
        }

    def parsed_entry(self, **changes):
        return parse_catalog(self.payload(**changes)).entries[0]

    def extension_bytes(self):
        from tests.actions.test_extensions import write
        path = write(os.path.join(self.root, "source.isy"))
        return Path(path).read_bytes()

    # -- parsing -------------------------------------------------------------- #
    def test_a_valid_catalog_becomes_entries(self):
        catalog = parse_catalog(self.payload())
        self.assertEqual(catalog.version, 1)
        self.assertGreater(catalog.updated_at, 0)
        entry = catalog.entries[0]
        self.assertIsInstance(entry, CatalogEntry)
        self.assertEqual(
            (entry.id, entry.name, entry.version, entry.author),
            ("acme", "ACME Tools", "1.2.0", "Ann"))
        self.assertEqual(entry.license, "GPL-3.0-or-later")
        self.assertEqual(entry.isoxya_version, "26.12.10")
        self.assertEqual(entry.size, 123)

    def test_the_download_url_is_built_from_the_official_repository(self):
        entry = self.parsed_entry()
        self.assertEqual(
            entry.download_url,
            f"{CATALOG_RAW_BASE}/extensions/acme/acme-1.2.0.isy")

    def test_the_catalog_url_is_the_official_index(self):
        self.assertEqual(
            CATALOG_URL,
            "https://raw.githubusercontent.com/Isoxya/extensions/main/index.json")

    def test_a_catalog_from_another_repository_is_refused(self):
        value = self.payload()
        value["repository"] = "https://github.com/someone/elsewhere"
        with self.assertRaises(CatalogError):
            parse_catalog(value)
        value = self.payload()
        del value["repository"]
        with self.assertRaises(CatalogError):
            parse_catalog(value)

    def test_malformed_json_is_refused(self):
        for value in ("not json", "[]", 42):
            with self.assertRaises(CatalogError, msg=repr(value)):
                parse_catalog(value)

    def test_duplicate_ids_are_refused(self):
        value = self.payload()
        value["extensions"].append(dict(value["extensions"][0]))
        with self.assertRaises(CatalogError):
            parse_catalog(value)

    def test_required_fields_are_checked(self):
        for key in ("id", "name", "version", "file", "sha256", "size"):
            value = self.payload()
            del value["extensions"][0][key]
            with self.assertRaises(CatalogError, msg=key):
                parse_catalog(value)

    def test_unsupported_catalog_schema_is_refused(self):
        value = self.payload()
        value["schema"] = 2
        with self.assertRaises(CatalogError):
            parse_catalog(value)

    def test_the_file_must_be_an_extension_below_extensions(self):
        for value in (
                "../acme.isy",
                "extensions/../acme.isy",
                "extensions/acme/../../../etc/passwd",
                "extensions/acme/acme.txt",
                "other/acme/acme.isy"):
            with self.assertRaises(CatalogError, msg=value):
                self.parsed_entry(file=value)

    def test_checksum_must_be_a_sha256_hash(self):
        for checksum in (None, "", "abc", "g" * 64):
            value = self.payload()
            if checksum is None:
                del value["extensions"][0]["sha256"]
            else:
                value["extensions"][0]["sha256"] = checksum
            with self.assertRaises(CatalogError, msg=repr(checksum)):
                parse_catalog(value)

    def test_the_size_must_be_a_positive_whole_number(self):
        for size in (0, -1, 1.5, True, "many"):
            with self.assertRaises(CatalogError, msg=repr(size)):
                self.parsed_entry(size=size)

    def test_the_isoxya_version_uses_the_date_scheme(self):
        for version in ("26.12.10", ""):
            self.parsed_entry(isoxya_version=version)
        with self.assertRaises(CatalogError):
            self.parsed_entry(isoxya_version="1.0.0")

    # -- fetching and caching -------------------------------------------------- #
    def test_a_file_catalog_is_cached_and_used_offline(self):
        source = Path(self.root, "catalog.json")
        source.write_text(json.dumps(self.payload()), encoding="utf-8")
        catalog = fetch_catalog(source.as_uri(), cache=self.cache)
        self.assertFalse(catalog.cached)
        self.assertEqual(catalog.entries[0].name, "ACME Tools")
        self.assertTrue(os.path.isfile(self.cache))

        source.unlink()
        cached = fetch_catalog(source.as_uri(), cache=self.cache)
        self.assertTrue(cached.cached)
        self.assertEqual(cached.entries[0].id, "acme")
        self.assertGreater(cached.updated_at, 0)

    def test_a_malformed_new_catalog_does_not_fall_back_to_the_cache(self):
        source = Path(self.root, "catalog.json")
        source.write_text(json.dumps(self.payload()), encoding="utf-8")
        fetch_catalog(source.as_uri(), cache=self.cache)
        source.write_text("not a catalog", encoding="utf-8")
        with self.assertRaises(CatalogError):
            fetch_catalog(source.as_uri(), cache=self.cache)

    def test_an_oversized_catalog_is_refused(self):
        response = FakeResponse(b"x" * 11)
        with mock.patch(
                "isoxya.extensions.catalog.MAX_CATALOG_BYTES", 10):
            with self.assertRaises(CatalogError):
                fetch_catalog(
                    "https://example.com/catalog.json",
                    cache=self.cache,
                    opener=lambda *_args, **_kwargs: response)
        self.assertTrue(response.closed)

    def test_a_wrong_content_type_is_refused(self):
        response = FakeResponse(
            json.dumps(self.payload()).encode("utf-8"),
            content_type="text/html")
        with self.assertRaises(CatalogError):
            fetch_catalog(
                "https://example.com/catalog.json",
                cache=self.cache,
                opener=lambda *_args, **_kwargs: response)

    def test_remote_http_catalogs_are_refused(self):
        def opener(*_args, **_kwargs):
            raise AssertionError("an insecure catalog must not be fetched")

        with self.assertRaises(CatalogError):
            fetch_catalog(
                "http://example.com/catalog.json",
                cache=self.cache, opener=opener)

    def test_a_corrupt_cache_is_ignored(self):
        Path(self.cache).write_text("not json", encoding="utf-8")
        self.assertIsNone(load_cached_catalog(self.cache))

    # -- downloads ------------------------------------------------------------- #
    def entry_for(self, data, **changes):
        value = {
            "id": "acme",
            "name": "ACME Tools",
            "version": "1.2.0",
            "author": "Ann",
            "description": "Helpers.",
            "download_url": "https://example.com/acme.isy",
            "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data),
        }
        value.update(changes)
        return CatalogEntry(**value)

    def test_a_verified_download_is_parsed_before_it_is_written(self):
        data = self.extension_bytes()
        entry = self.entry_for(data)
        destination = os.path.join(self.root, "downloaded.isy")
        written = download_extension(
            entry, destination,
            opener=lambda *_args, **_kwargs: FakeResponse(
                data, content_type="application/zip"))
        self.assertEqual(written, destination)
        self.assertEqual(
            parse_extension(destination).id, "acme")

    def test_a_wrong_checksum_is_refused_before_parsing(self):
        data = self.extension_bytes()
        entry = self.entry_for(data, sha256="b" * 64)
        destination = os.path.join(self.root, "downloaded.isy")
        with self.assertRaises(CatalogError):
            download_extension(
                entry, destination,
                opener=lambda *_args, **_kwargs: FakeResponse(data))
        self.assertFalse(os.path.exists(destination))

    def test_a_size_mismatch_is_refused(self):
        data = self.extension_bytes()
        entry = self.entry_for(data, size=len(data) + 1)
        destination = os.path.join(self.root, "downloaded.isy")
        with self.assertRaises(CatalogError):
            download_extension(
                entry, destination,
                opener=lambda *_args, **_kwargs: FakeResponse(data))
        self.assertFalse(os.path.exists(destination))

    def test_the_download_size_limit_is_enforced(self):
        data = b"x" * 20
        entry = self.entry_for(data)
        with self.assertRaises(CatalogError):
            download_extension(
                entry, os.path.join(self.root, "downloaded.isy"),
                opener=lambda *_args, **_kwargs: FakeResponse(data),
                max_bytes=10)

    def test_a_corrupt_but_checksum_valid_file_leaves_the_store_alone(self):
        from isoxya.actions import registry
        from tests.actions.test_extensions import write

        write(os.path.join(self.root, "source.isy"))
        store = ExtensionStore(
            os.path.join(self.root, "installed"),
            os.path.join(self.root, "state.json"))
        self.addCleanup(lambda: registry.unregister_extension("acme"))
        store.install(os.path.join(self.root, "source.isy"))
        before = [item.id for item in store.listed()]

        bad_data = b"not a zip"
        entry = self.entry_for(bad_data)
        destination = os.path.join(self.root, "downloaded.isy")
        with self.assertRaises(ExtensionError):
            download_extension(
                entry, destination,
                opener=lambda *_args, **_kwargs: FakeResponse(bad_data))
        self.assertFalse(os.path.exists(destination))
        self.assertEqual([item.id for item in store.listed()], before)

    def test_remote_http_downloads_are_refused(self):
        entry = self.entry_for(b"x", download_url="http://example.com/x.isy")
        with self.assertRaises(CatalogError):
            download_extension(
                entry, os.path.join(self.root, "x.isy"),
                opener=lambda *_args, **_kwargs: FakeResponse(b"x"))


if __name__ == "__main__":
    unittest.main()
