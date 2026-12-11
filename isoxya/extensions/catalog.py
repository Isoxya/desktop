# -*- coding: utf-8 -*-
"""The remote extension catalog and its downloads.

The catalog is ordinary JSON; this module is headless so the Settings page can
stay a thin GTK layer.  Network access goes through ``urllib`` and every
download is checked against the catalog's size and SHA-256 before the existing
extension parser sees it.
"""

import hashlib
import json
import os
import re
import tempfile
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass

from isoxya import __version__
from isoxya.app.paths import app_cache_dir
from isoxya.extensions.manifest import ExtensionError, ID_RE, parse_extension
from isoxya.utils.files import atomic_write_text, fsync_dir

SUPPORTED_CATALOG_VERSION = 1
CATALOG_URL = (
    "https://raw.githubusercontent.com/Isoxya/extensions/main/index.json")
CATALOG_RAW_BASE = (
    "https://raw.githubusercontent.com/Isoxya/extensions/main")
CATALOG_REPOSITORY = "https://github.com/Isoxya/extensions"
CATALOG_BRANCH = "main"
CACHE_FILENAME = "extension_catalog.json"

MAX_CATALOG_BYTES = 2 * 1024 * 1024
MAX_EXTENSION_BYTES = 100 * 1024 * 1024
HTTP_TIMEOUT = 10

_ALLOWED_CONTENT_TYPES = frozenset({
    "application/json", "application/octet-stream", "text/json", "text/plain",
})
_FILE_PATTERN = re.compile(
    r"^extensions/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\.isy$")
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_DATE_VERSION_RE = re.compile(r"^\d{2}\.\d{2}\.\d{2}$")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class CatalogError(ValueError):
    """The catalog or a downloaded extension cannot be used."""


@dataclass(frozen=True)
class CatalogEntry:
    """One extension offered by the official catalog."""

    id: str
    name: str
    version: str
    author: str
    description: str
    download_url: str
    sha256: str
    homepage: str = ""
    isoxya_version: str = ""
    license: str = ""
    size: int = 0

    def matches(self, query):
        """Whether the entry matches a case-insensitive search phrase."""
        words = str(query or "").casefold().split()
        if not words:
            return True
        haystack = " ".join((
            self.id, self.name, self.author, self.description,
        )).casefold()
        return all(word in haystack for word in words)


@dataclass
class Catalog:
    """A validated catalog and, when applicable, its cache state."""

    version: int
    entries: tuple
    updated_at: float = 0.0
    cached: bool = False


def _text(value, label, *, required=False, limit=4000):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise CatalogError(f"The {label} must be text.")
    text = value.strip()
    if required and not text:
        raise CatalogError(f"The catalog entry has no {label}.")
    if len(text) > limit:
        raise CatalogError(f"The {label} is longer than {limit} characters.")
    return text


def _required(item, key, label, limit=4000):
    return _text(item.get(key), label, required=True, limit=limit)


def _whole_size(value):
    if value in (None, ""):
        return 0
    if isinstance(value, bool):
        raise CatalogError("The extension size must be a whole number.")
    if isinstance(value, float) and not value.is_integer():
        raise CatalogError("The extension size must be a whole number.")
    try:
        size = int(value)
    except (TypeError, ValueError) as exc:
        raise CatalogError(
            "The extension size must be a whole number.") from exc
    if size < 0:
        raise CatalogError("The extension size cannot be negative.")
    if size > MAX_EXTENSION_BYTES:
        raise CatalogError(
            f"An extension may not be larger than {MAX_EXTENSION_BYTES} bytes.")
    return size


def _catalog_entry(item):
    if not isinstance(item, dict):
        raise CatalogError("Each catalog entry must be an object.")
    extension_id = _required(item, "id", "id", limit=40)
    if not ID_RE.match(extension_id):
        raise CatalogError(
            f'"{extension_id}" cannot be an extension id: use 2 to 40 '
            "lowercase letters, digits and underscores, starting with a "
            "letter.")
    relative_file = _required(item, "file", "file", limit=512)
    if (not _FILE_PATTERN.match(relative_file)
            or any(part in (".", "..") for part in relative_file.split("/"))):
        raise CatalogError(
            f'The file path for "{extension_id}" must be under extensions/.')
    checksum = _required(item, "sha256", "sha256", limit=64).lower()
    if not _SHA256_RE.match(checksum):
        raise CatalogError(
            f'The checksum for "{extension_id}" is not a SHA-256 hash.')
    size = _whole_size(item.get("size"))
    if size <= 0:
        raise CatalogError(
            f'The catalog entry for "{extension_id}" has no valid size.')
    isoxya_version = _text(
        item.get("isoxya_version"), "isoxya_version", limit=40)
    if isoxya_version and not _DATE_VERSION_RE.match(isoxya_version):
        raise CatalogError(
            f'The Isoxya version for "{extension_id}" must use YY.MM.DD.')
    return CatalogEntry(
        id=extension_id,
        name=_required(item, "name", "name", limit=80),
        version=_required(item, "version", "version", limit=40),
        author=_text(item.get("author"), "author", limit=120),
        description=_text(item.get("description"), "description", limit=2000),
        download_url=f"{CATALOG_RAW_BASE}/{relative_file}",
        sha256=checksum,
        homepage=_text(item.get("homepage"), "homepage", limit=2048),
        isoxya_version=isoxya_version,
        license=_text(item.get("license"), "license", limit=80),
        size=size,
    )


def parse_catalog(payload):
    """Validate a catalog document and return a :class:`Catalog`."""
    if isinstance(payload, (bytes, bytearray)):
        try:
            payload = payload.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CatalogError("The catalog is not valid UTF-8.") from exc
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except (TypeError, ValueError) as exc:
            raise CatalogError("The catalog is not valid JSON.") from exc
    if not isinstance(payload, dict):
        raise CatalogError("The catalog must be a JSON object.")

    version = payload.get("schema")
    if isinstance(version, bool) or version != SUPPORTED_CATALOG_VERSION:
        raise CatalogError(
            "This catalog version is not supported. Update Isoxya to use it.")
    repository = _text(payload.get("repository"), "repository", limit=2048)
    if repository.rstrip("/") != CATALOG_REPOSITORY:
        raise CatalogError("The catalog is not the official Isoxya extension "
                           "store.")
    values = payload.get("extensions")
    if not isinstance(values, list):
        raise CatalogError("The catalog must contain an extensions list.")

    entries = []
    seen = set()
    for value in values:
        entry = _catalog_entry(value)
        key = entry.id.casefold()
        if key in seen:
            raise CatalogError(
                f'The catalog lists "{entry.id}" more than once.')
        seen.add(key)
        entries.append(entry)

    updated_at = payload.get("updated_at", 0)
    if not updated_at:
        updated_at = payload.get("updated", "")
    if isinstance(updated_at, bool):
        updated_at = 0
    try:
        updated_at = float(updated_at)
    except (TypeError, ValueError):
        try:
            updated_at = time.mktime(time.strptime(
                str(updated_at)[:10], "%Y-%m-%d"))
        except (OverflowError, ValueError):
            updated_at = 0.0
    if updated_at < 0:
        updated_at = 0.0
    return Catalog(SUPPORTED_CATALOG_VERSION, tuple(entries), updated_at)


def _check_source_url(url):
    """Accept HTTPS, local files, and loopback HTTP test servers only."""
    text = str(url or "").strip()
    if not text:
        raise CatalogError("No extension URL was provided.")
    parsed = urllib.parse.urlsplit(text)
    if parsed.scheme == "file":
        if parsed.path and os.path.isabs(parsed.path):
            return text
        raise CatalogError("A file URL must name an absolute path.")
    if parsed.scheme == "https":
        if parsed.hostname:
            return text
        raise CatalogError("The URL has no host.")
    if parsed.scheme == "http" and parsed.hostname in _LOOPBACK_HOSTS:
        return text
    raise CatalogError(
        "Extension catalogs and downloads must use HTTPS. Local files and "
        "loopback test servers are also allowed.")


def cache_path():
    """The last validated catalog, kept in the disposable cache directory."""
    return os.path.join(app_cache_dir(), CACHE_FILENAME)


def _cache_file(cache):
    return os.fspath(cache) if cache is not None else cache_path()


def _content_length(response):
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    try:
        value = headers.get("Content-Length")
        if value is None:
            return None
        length = int(value)
    except (TypeError, ValueError, AttributeError):
        return None
    return length if length >= 0 else None


def _check_content_type(response):
    headers = getattr(response, "headers", None)
    if headers is None:
        return
    value = headers.get("Content-Type", "")
    kind = str(value).split(";", 1)[0].strip().lower()
    if kind and kind not in _ALLOWED_CONTENT_TYPES:
        raise CatalogError(
            f"The catalog server returned {kind} instead of JSON.")


def _read_url(url, *, timeout, opener, limit, kind):
    _check_source_url(url)
    request = urllib.request.Request(
        url, headers={"User-Agent": f"Isoxya/{__version__}"})
    open_url = opener or urllib.request.urlopen
    response = open_url(request, timeout=timeout)
    try:
        if kind == "catalog":
            _check_content_type(response)
        length = _content_length(response)
        if length is not None and length > limit:
            raise CatalogError(
                f"The {kind} is larger than the {limit}-byte limit.")
        data = response.read(limit + 1)
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            close()
    if len(data) > limit:
        raise CatalogError(
            f"The {kind} is larger than the {limit}-byte limit.")
    return data


def _relative_file(entry):
    prefix = f"{CATALOG_RAW_BASE}/"
    if entry.download_url.startswith(prefix):
        return entry.download_url[len(prefix):]
    return urllib.parse.urlsplit(entry.download_url).path.lstrip("/")


def _write_cache(cache, catalog):
    payload = {
        "schema": catalog.version,
        "name": "Isoxya Extension Store",
        "repository": CATALOG_REPOSITORY,
        "branch": CATALOG_BRANCH,
        "updated_at": catalog.updated_at,
        "extensions": [
            {
                "id": entry.id,
                "name": entry.name,
                "version": entry.version,
                "author": entry.author,
                "description": entry.description,
                "file": _relative_file(entry),
                "sha256": entry.sha256,
                "homepage": entry.homepage,
                "isoxya_version": entry.isoxya_version,
                "license": entry.license,
                "size": entry.size,
            }
            for entry in catalog.entries
        ],
    }
    try:
        atomic_write_text(cache, json.dumps(payload, indent=2))
    except OSError as exc:
        # A cache is disposable: a full disk must not break a valid fetch.
        print(f"Could not cache the extension catalog: {exc}")


def load_cached_catalog(cache=None):
    """The last validated catalog, or ``None`` when there is no usable one."""
    path = _cache_file(cache)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            catalog = parse_catalog(handle.read())
    except (OSError, ValueError, CatalogError):
        return None
    catalog.cached = True
    return catalog


def fetch_catalog(url=CATALOG_URL, timeout=HTTP_TIMEOUT, cache=None, opener=None):
    """Fetch and validate the official catalog, or fall back to the cache.

    A malformed or oversized response is an error even when a cache exists: the
    cache is for being offline, not for silently accepting a hostile catalog.
    """
    url = _check_source_url(url)
    path = _cache_file(cache)
    try:
        payload = _read_url(
            url, timeout=timeout, opener=opener,
            limit=MAX_CATALOG_BYTES, kind="catalog")
    except CatalogError:
        raise
    except Exception as exc:
        cached = load_cached_catalog(path)
        if cached is not None:
            return cached
        raise CatalogError(
            f"Could not load the extension catalog: {exc}") from exc

    catalog = parse_catalog(payload)
    _write_cache(path, catalog)
    return catalog


def download_extension(entry, destination, *, timeout=HTTP_TIMEOUT,
                       opener=None, max_bytes=MAX_EXTENSION_BYTES):
    """Download, verify, and parse one catalog entry.

    The file is written to a temporary sibling first and only moved to
    ``destination`` after the checksum and extension parser both accept it.
    """
    if not isinstance(entry, CatalogEntry):
        raise CatalogError("The catalog entry is not valid.")
    if entry.size > max_bytes:
        raise CatalogError(
            f'"{entry.name}" is larger than the {max_bytes}-byte limit.')
    destination = os.path.abspath(os.path.expanduser(os.fspath(destination)))
    directory = os.path.dirname(destination) or os.getcwd()
    os.makedirs(directory, exist_ok=True)
    try:
        data = _read_url(
            entry.download_url, timeout=timeout, opener=opener,
            limit=min(max_bytes, entry.size or max_bytes), kind="extension")
    except CatalogError:
        raise
    except Exception as exc:
        raise CatalogError(
            f'Could not download "{entry.name}": {exc}') from exc

    if entry.size and len(data) != entry.size:
        raise CatalogError(
            f'"{entry.name}" is {len(data)} bytes, not the {entry.size} '
            "bytes the catalog says.")
    checksum = hashlib.sha256(data).hexdigest()
    if checksum != entry.sha256.lower():
        raise CatalogError(
            f'The downloaded file for "{entry.name}" does not match the '
            "catalog checksum.")

    handle = None
    temporary = None
    try:
        handle, temporary = tempfile.mkstemp(
            prefix=".isoxya-store-", suffix=".part", dir=directory)
        with os.fdopen(handle, "wb") as stream:
            handle = None
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        # The existing parser is the last gate: a checksum-valid file can still
        # be a project, a broken archive, or an extension this build cannot run.
        parse_extension(temporary)
        os.replace(temporary, destination)
        temporary = None
        fsync_dir(directory)
        return destination
    except Exception:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        raise
    finally:
        if handle is not None:
            os.close(handle)


__all__ = [
    "CACHE_FILENAME", "CATALOG_BRANCH", "CATALOG_RAW_BASE",
    "CATALOG_REPOSITORY", "CATALOG_URL", "Catalog", "CatalogEntry",
    "CatalogError", "HTTP_TIMEOUT", "MAX_CATALOG_BYTES",
    "MAX_EXTENSION_BYTES", "SUPPORTED_CATALOG_VERSION", "cache_path",
    "download_extension", "fetch_catalog", "load_cached_catalog",
    "parse_catalog",
]
