# -*- coding: utf-8 -*-
"""Build the action schema snapshot used as a characterization test.

Everything the app knows about an action is in the snapshot: its position in
the catalog, group, summary, kind, block role, and every parameter.  The
refactor must reproduce this exactly, including order, while deleting the
hand-maintained duplicate of the catalog list.
"""

from webstudio.actions.constants import ACTION_NAME_ALIASES
from webstudio.actions.registry import (
    ACTION_CATALOG, ACTION_GROUPS, ACTION_SPECS, BLOCK_ACTIONS,
    SINGLE_ELEMENT_ACTIONS,
)


def _value(value):
    """A JSON-safe, deterministic form of a spec value."""
    if isinstance(value, type):
        return value.__name__
    if hasattr(value, "value") and type(value).__name__ == "ParamType":
        return value.value
    if callable(value):
        return {"callable": getattr(value, "__name__", "callable")}
    if isinstance(value, (list, tuple)):
        return [_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _value(item) for key, item in value.items()}
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return repr(value)


def _dynamic(value):
    """Resolve a callable option list; keep the marker for a broken one."""
    if not callable(value):
        return _value(value)
    try:
        return _value(value())
    except Exception as exc:  # noqa: BLE001 - a snapshot must record failure
        return {"callable": getattr(value, "__name__", "callable"),
                "error": type(exc).__name__}


def _param(param):
    return {
        "key": param.key,
        "label": param.label,
        "type": _value(param.type),
        "options": _dynamic(param.options),
        "options_from": param.options_from,
        "required": param.required,
        "default": _value(param.default),
        "accepts": _value(param.accepts),
        "ref_prefix": param.ref_prefix,
        "project_default": param.project_default,
        "aliases": _value(param.aliases),
        "upgrade": _value(param.upgrade),
        "placeholder": param.placeholder,
        "help": param.help,
        "advanced": param.advanced,
        "danger": param.danger,
        "section": param.section,
        "widget": param.widget,
        "visible_when": _value(param.visible_when),
        "option_labels": _dynamic(param.option_labels),
        "empty_label": param.empty_label,
        "allows_variable": param.allows_variable,
    }


def _spec(spec):
    return {
        "name": spec.name,
        "group": spec.group,
        "summary": spec.summary,
        "kind": spec.kind,
        "block_role": spec.block_role,
        "danger": spec.danger,
        "notes": spec.notes,
        "is_block": spec.is_block,
        "params": [_param(param) for param in spec.params],
    }


def build_schema_snapshot():
    return {
        "aliases": dict(sorted(ACTION_NAME_ALIASES.items())),
        "catalog": [
            {
                "group": group,
                "actions": [[name, summary] for name, summary in entries],
            }
            for group, entries in ACTION_CATALOG.items()
        ],
        "groups": dict(ACTION_GROUPS),
        "blocks": list(BLOCK_ACTIONS),
        "single_element_actions": list(SINGLE_ELEMENT_ACTIONS),
        "specs": [_spec(spec) for spec in ACTION_SPECS],
    }
