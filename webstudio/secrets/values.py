# -*- coding: utf-8 -*-
"""Secret references, runtime secret strings, and project serialization.

A project keeps a :class:`SecretRef`: a key and optional label.  It never
keeps the value.  When a run starts, references are resolved into
:class:`SecretStr` values.  ``SecretStr`` is a string subclass because action
handlers should keep using ordinary string operations, but it carries the key
that produced it so reports and UI can mask it.
"""

from dataclasses import dataclass

from webstudio.secrets.store import get_secret

SECRET_MARKER = "__webstudio_secret__"


@dataclass(frozen=True)
class SecretRef:
    """A reference to a secret stored outside the project file."""

    key: str
    label: str = ""

    def __post_init__(self):
        key = str(self.key or "").strip()
        if not key:
            raise ValueError("A secret variable needs a secret name.")
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "label", str(self.label or ""))

    def to_data(self):
        data = {"key": self.key}
        if self.label:
            data["label"] = self.label
        return data

    def __str__(self):
        return "***"

    def __repr__(self):
        return f"SecretRef({self.key!r})"


class SecretStr(str):
    """A resolved secret value that remembers which reference produced it."""

    def __new__(cls, value, key="", label=""):
        item = super().__new__(cls, str(value))
        item.key = str(key or "")
        item.label = str(label or "")
        return item

    def __repr__(self):
        return "SecretStr('***')"

    def __reduce__(self):
        return (SecretStr, (str(self), self.key, self.label))

    def __deepcopy__(self, memo):
        return SecretStr(str(self), self.key, self.label)


def is_secret_ref(value):
    return isinstance(value, SecretRef)


def is_secret_value(value):
    return isinstance(value, SecretStr)


def is_secret(value):
    return isinstance(value, (SecretRef, SecretStr))


def secret_key(value):
    return str(getattr(value, "key", "") or "")


def secret_display(value):
    """What a UI may show for a value; secret values are always masked."""
    if is_secret(value):
        return "***"
    return str(value)


def contains_secret(value):
    """Whether a nested value holds a :class:`SecretRef` or ``SecretStr``."""
    if is_secret(value):
        return True
    if isinstance(value, dict):
        return any(contains_secret(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(contains_secret(item) for item in value)
    return False


def _reference_from_marker(marker):
    if isinstance(marker, str):
        return SecretRef(marker)
    if isinstance(marker, dict):
        key = marker.get("key")
        if isinstance(key, str) and key.strip():
            return SecretRef(key, marker.get("label") or "")
    return None


def encode_secret_values(value):
    """A JSON-safe copy where every secret is replaced by a reference marker.

    The returned data intentionally contains no secret value.  It is used for
    project files and durable journals; run reports use the redaction module
    instead because they do not need to resume a run.
    """
    if isinstance(value, (SecretRef, SecretStr)):
        key = secret_key(value)
        label = getattr(value, "label", "")
        if not key:
            # An unnamed SecretStr cannot be looked up again, but writing a
            # marker is still safer than serializing its value.
            return {SECRET_MARKER: {"key": "", "label": str(label or "")}}
        return {SECRET_MARKER: SecretRef(key, label).to_data()}
    if isinstance(value, dict):
        return {key: encode_secret_values(item)
                for key, item in value.items()}
    if isinstance(value, list):
        return [encode_secret_values(item) for item in value]
    if isinstance(value, tuple):
        return [encode_secret_values(item) for item in value]
    return value


def decode_secret_values(value):
    """Turn project/journal markers back into :class:`SecretRef` objects."""
    if isinstance(value, dict):
        marker = value.get(SECRET_MARKER)
        if marker is not None and len(value) == 1:
            reference = _reference_from_marker(marker)
            if reference is not None:
                return reference
        return {key: decode_secret_values(item)
                for key, item in value.items()}
    if isinstance(value, list):
        return [decode_secret_values(item) for item in value]
    return value


def resolve_secret_refs(value, store=None):
    """A copy of ``value`` with references resolved to secret strings.

    Missing secrets fail loudly instead of turning into an empty string or
    leaving a reference object for an action to use by mistake.
    """
    lookup = get_secret if store is None else store
    if isinstance(value, SecretRef):
        secret = (lookup.get(value.key)
                  if hasattr(lookup, "get") else lookup(value.key))
        if isinstance(secret, SecretStr):
            return secret
        return SecretStr(secret, value.key, value.label)
    if isinstance(value, SecretStr):
        return value
    if isinstance(value, dict):
        return {key: resolve_secret_refs(item, store)
                for key, item in value.items()}
    if isinstance(value, list):
        items = [resolve_secret_refs(item, store) for item in value]
        if hasattr(value, "item_names"):
            # Preserve the names of list items moved into this list; the
            # action runtime uses them when it moves an item back out.
            from webstudio.variables.containers import VariableList
            return VariableList(items, value.item_names)
        return items
    return value
