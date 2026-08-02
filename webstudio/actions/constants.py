# -*- coding: utf-8 -*-
"""Words, aliases and migrations shared by action specs."""

from typing import Any

ACTION_NAME_ALIASES = {
    "Comment_Note": "Action_Group",
    # Separate browser windows are gone; the built-in browser uses tabs.
    "Open_New_Window": "Open_New_Tab",
    "Save_Dictionary_as_JSON": "Save_as_JSON",
    "Return_Value": "Return",
}

# The chip colors the Organization actions may use.  Keep these in the order
# the editor and the command palette should offer them.
CHIP_COLORS = (
    "blue", "green", "red", "yellow", "purple", "orange", "pink", "teal",
)

CHIP_COLOR_LABELS = {
    "blue": "Blue", "green": "Green", "red": "Red", "yellow": "Yellow",
    "purple": "Purple", "orange": "Orange", "pink": "Pink", "teal": "Teal",
}

# --------------------------------------------------------------------------- #


LOCATOR_STRATEGIES = (
    "XPath", "CSS Selector", "Shadow CSS", "Shadow Text", "ID",
    "Class Name", "Name", "Tag Name", "Link Text", "Partial Link Text",
)

DRAG_LOCATOR_STRATEGIES = (
    "XPath", "CSS Selector", "Shadow CSS", "Shadow Text", "ID",
    "Class Name", "Name", "Tag Name",
)

HTTP_METHODS = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS")

KEY_NAMES = (
    "ENTER", "TAB", "ESCAPE", "ARROW_UP", "ARROW_DOWN", "ARROW_LEFT",
    "ARROW_RIGHT", "BACKSPACE", "DELETE", "HOME", "END", "PAGE_UP",
    "PAGE_DOWN", "SPACE",
    "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F10", "F11", "F12",
)

FOLDER_SORT_FIELDS = ("Name", "Size", "Modification Time")
FOLDER_SORT_ORDERS = ("Ascending (Not Reversed)", "Descending (Reversed)")

EXTRACT_SOURCES = ("page", "html", "shot", "variable")

SAVE_VARIABLE_FORMATS = ("JSON", "CSV")

DOWNLOAD_ATTRIBUTES = ("src", "href", "data-src", "data-href")

ATTRIBUTE_SUGGESTIONS = (
    "href", "src", "id", "class", "name", "value", "type", "alt", "title",
    "data-*", "style",
)


# Legacy spellings, migrated when an old project is read.
def _upgrade_sort_field(value: Any) -> Any:
    words = {
        "name": "Name",
        "size": "Size",
        "modified": "Modification Time",
        "modification time": "Modification Time",
    }
    text = str(value or "").strip()
    return words.get(text.lower(), text)


def _upgrade_sort_order(value: Any) -> Any:
    words = {
        "ascending": "Ascending (Not Reversed)",
        "asc": "Ascending (Not Reversed)",
        "not reversed": "Ascending (Not Reversed)",
        "ascending (not reversed)": "Ascending (Not Reversed)",
        "descending": "Descending (Reversed)",
        "desc": "Descending (Reversed)",
        "reversed": "Descending (Reversed)",
        "descending (reversed)": "Descending (Reversed)",
    }
    text = str(value or "").strip()
    return words.get(text.lower(), text)




def ai_provider_options() -> list:
    """The providers the AI settings know, read lazily to avoid a cycle."""
    try:
        from webstudio.ai.config import PROVIDERS
    except Exception:
        return []
    return list(PROVIDERS.keys())


def ai_provider_labels() -> dict:
    """The readable names of the AI providers, read lazily."""
    try:
        from webstudio.ai.config import PROVIDERS
    except Exception:
        return {}
    return {key: str(info.get("label") or key)
            for key, info in PROVIDERS.items()}
