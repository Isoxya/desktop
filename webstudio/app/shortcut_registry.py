# -*- coding: utf-8 -*-
"""Every keyboard shortcut of the application, and how the user changed them.

The registry is plain data, so the window that carries a shortcut out, the
Settings page that edits it and the tests all read one list.  A shortcut is
written the way GTK writes accelerators, for example ``<Control>k`` or
``<Control><Shift>F5``, but the parsing here is independent of GTK so the
registry can be used and tested without a display.

Only the shortcuts the user changed are stored (in the ``shortcuts`` section
of the application settings).  A shortcut that was never touched follows the
default of the current release.  An empty list means "no key".
"""

from dataclasses import dataclass

from webstudio.settings.storage import read_app_settings, write_app_settings

SECTION = "shortcuts"

# ``global`` shortcuts work wherever the focus is, even in a text field.
# ``editor`` shortcuts leave the key to a focused text field first, so Ctrl+Z
# still undoes typing there instead of the project.
GLOBAL = "global"
EDITOR = "editor"

GROUPS = ("General", "Editing", "Running", "View")

_MODIFIERS = {
    "control": "<Control>", "ctrl": "<Control>", "primary": "<Control>",
    "ctl": "<Control>",
    "shift": "<Shift>",
    "alt": "<Alt>", "mod1": "<Alt>",
    "super": "<Super>", "mod4": "<Super>", "meta": "<Super>",
}
# The order a canonical accelerator lists its modifiers in.
_MODIFIER_ORDER = ("<Control>", "<Alt>", "<Shift>", "<Super>")

# Keys that type a character: alone (or with Shift only) they belong to a
# text field, so a shortcut may not be built from them.
_PRINTABLE_NAMES = frozenset((
    "space", "comma", "period", "slash", "backslash", "minus", "plus",
    "equal", "semicolon", "apostrophe", "grave", "bracketleft",
    "bracketright", "underscore", "colon", "quotedbl", "question",
    "exclam", "at", "numbersign", "dollar", "percent", "asciicircum",
    "ampersand", "asterisk", "parenleft", "parenright", "less", "greater",
    "bar", "braceleft", "braceright", "asciitilde",
))
_MODIFIER_KEYS = frozenset((
    "Control_L", "Control_R", "Shift_L", "Shift_R", "Alt_L", "Alt_R",
    "Super_L", "Super_R", "Meta_L", "Meta_R", "Hyper_L", "Hyper_R",
    "ISO_Level3_Shift", "ISO_Level5_Shift", "Caps_Lock", "Num_Lock",
    "Scroll_Lock",
))
# Escape closes dialogs and popups everywhere, so it cannot be assigned.
RESERVED_KEYS = frozenset(("Escape",))

_KEY_LABELS = {
    "Return": "Enter", "KP_Enter": "Enter", "comma": ",", "period": ".",
    "slash": "/", "backslash": "\\", "minus": "-", "plus": "+",
    "equal": "=", "semicolon": ";", "apostrophe": "'", "grave": "`",
    "bracketleft": "[", "bracketright": "]", "space": "Space",
    "BackSpace": "Backspace", "Prior": "Page Up", "Next": "Page Down",
    "ISO_Left_Tab": "Tab", "question": "?", "Delete": "Delete",
}


@dataclass(frozen=True)
class Shortcut:
    """One thing the keyboard can do."""

    id: str
    title: str
    group: str
    accels: tuple = ()
    scope: str = EDITOR
    description: str = ""


def _s(shortcut_id, title, group, accels, scope=EDITOR, description=""):
    if isinstance(accels, str):
        accels = (accels,) if accels else ()
    return Shortcut(shortcut_id, title, group, tuple(accels), scope,
                    description)


SHORTCUTS = (
    _s("command_palette", "Command palette", "General", "<Control>k", GLOBAL,
       "Search every command, action and setting by name"),
    _s("open_settings", "Open or close Settings", "General",
       "<Control>comma", GLOBAL),
    _s("show_shortcuts", "Show keyboard shortcuts", "General", "F1", GLOBAL,
       "Open the Settings page where shortcuts can be changed"),
    _s("open_projects", "Open the project manager", "General",
       "<Control>o", GLOBAL),
    _s("save", "Save the project", "General", "<Control>s", GLOBAL),
    _s("quit", "Quit WebStudio completely", "General", "<Control>q", GLOBAL,
       "Close every window and end the application, even when it is set to "
       "keep running in the background"),

    _s("undo", "Undo", "Editing", "<Control>z"),
    _s("redo", "Redo", "Editing", ("<Control>y", "<Control><Shift>z")),
    _s("copy_action", "Copy the focused action", "Editing", "<Control>c"),
    _s("paste_action", "Paste into the active workflow", "Editing",
       "<Control>v"),
    _s("add_action", "Add an action", "Editing", "<Control>n"),
    _s("delete_action", "Delete the focused action", "Editing", "Delete"),
    _s("toggle_breakpoint", "Toggle a breakpoint on the focused action",
       "Editing", "F9"),

    _s("run", "Run the automation (or continue when paused)", "Running",
       "F5", GLOBAL),
    _s("stop", "Stop the automation", "Running", "<Shift>F5", GLOBAL),
    _s("debug_over", "Step over (when paused)", "Running", "F10", GLOBAL),
    _s("debug_into", "Step into (when paused)", "Running", "F11", GLOBAL),
    _s("debug_out", "Step out (when paused)", "Running", "<Shift>F11",
       GLOBAL),
    _s("record", "Start or stop recording", "Running", "<Control><Shift>r",
       GLOBAL),
    _s("toggle_journal", "Show or hide the run journal", "Running",
       "<Control>j", GLOBAL),
    _s("toggle_history", "Show or hide the command history", "Running",
       "<Control>h", GLOBAL),

    _s("view_configure", "Configure view", "View", "<Alt>1", GLOBAL),
    _s("view_edit", "Edit view", "View", "<Alt>2", GLOBAL),
    _s("view_prompt", "Prompt view", "View", "<Alt>3", GLOBAL),
    _s("view_graph", "Graph view", "View", "<Alt>4", GLOBAL),
    _s("view_library", "Library view", "View", "<Alt>5", GLOBAL),
    _s("view_subflows", "Subflows view", "View", "<Alt>6", GLOBAL),
    _s("focus_prompt", "Go to the AI prompt", "View", "<Control>l", GLOBAL),
    _s("toggle_library", "Show or hide the Project Library", "View",
       "<Control>b", GLOBAL),
    _s("toggle_browser", "Show or hide the embedded browser", "View",
       "<Control><Shift>b", GLOBAL),
)

BY_ID = {shortcut.id: shortcut for shortcut in SHORTCUTS}


# -- accelerator strings ---------------------------------------------------- #

def parse_accel(text):
    """Split an accelerator into ``(modifiers, key)``, or ``None``.

    ``modifiers`` is a tuple of canonical tokens such as ``<Control>``.
    """
    text = str(text or "").strip()
    if not text:
        return None
    modifiers = []
    while text.startswith("<"):
        end = text.find(">")
        if end < 0:
            return None
        token = _MODIFIERS.get(text[1:end].strip().lower())
        if token is None:
            return None
        if token not in modifiers:
            modifiers.append(token)
        text = text[end + 1:]
    key = text.strip()
    if not key or "<" in key or ">" in key or any(
            char.isspace() for char in key):
        return None
    if len(key) == 1:
        key = key.lower()
    ordered = tuple(token for token in _MODIFIER_ORDER if token in modifiers)
    return ordered, key


def normalize_accel(text):
    """The one spelling of an accelerator that comparisons use, or ``None``."""
    parsed = parse_accel(text)
    if parsed is None:
        return None
    modifiers, key = parsed
    return "".join(modifiers) + key


def accel_from_parts(modifier_names, key):
    """Build the canonical accelerator from modifier tokens and a key name."""
    return normalize_accel("".join(modifier_names) + str(key))


def is_modifier_key(key):
    return key in _MODIFIER_KEYS


def accel_problem(accel):
    """Why ``accel`` cannot be a shortcut, or ``None`` when it can."""
    parsed = parse_accel(accel)
    if parsed is None:
        return "That is not a key combination."
    modifiers, key = parsed
    if key in RESERVED_KEYS:
        return "Esc always closes the dialog or popup, so it cannot be used."
    if key in _MODIFIER_KEYS:
        return "Press a key together with the modifier."
    printable = len(key) == 1 or key in _PRINTABLE_NAMES
    held = [m for m in modifiers if m != "<Shift>"]
    if printable and not held:
        return ("A letter, digit or symbol needs Ctrl, Alt or Super, or it "
                "would be typed into text fields instead.")
    return None


def accel_label(accel):
    """How a person reads an accelerator, for example ``Ctrl + Shift + R``."""
    parsed = parse_accel(accel)
    if parsed is None:
        return ""
    modifiers, key = parsed
    names = {"<Control>": "Ctrl", "<Alt>": "Alt", "<Shift>": "Shift",
             "<Super>": "Super"}
    parts = [names[token] for token in modifiers]
    label = _KEY_LABELS.get(key)
    if label is None:
        label = key.upper() if len(key) == 1 else key
    parts.append(label)
    return " + ".join(parts)


def accels_label(accels):
    """All accelerators of a shortcut, or ``Not set``."""
    labels = [accel_label(accel) for accel in accels if accel_label(accel)]
    return "  ·  ".join(labels) if labels else "Not set"


# -- the user's choices ----------------------------------------------------- #

_listeners = []
_cache = {"bindings": None}


def add_listener(callback):
    """Call ``callback()`` after any shortcut changed.

    A callback that returns ``False`` is dropped.
    """
    _listeners.append(callback)


def _notify():
    _cache["bindings"] = None
    for callback in list(_listeners):
        try:
            keep = callback()
        except Exception:
            keep = False
        if keep is False and callback in _listeners:
            _listeners.remove(callback)


def _stored_overrides():
    section = read_app_settings().get(SECTION)
    if not isinstance(section, dict):
        return {}
    overrides = {}
    for shortcut_id, accels in section.items():
        if shortcut_id not in BY_ID or not isinstance(accels, list):
            continue
        cleaned = []
        for accel in accels:
            normal = normalize_accel(accel)
            if normal and accel_problem(normal) is None \
                    and normal not in cleaned:
                cleaned.append(normal)
        overrides[shortcut_id] = tuple(cleaned)
    return overrides


def bindings():
    """``{shortcut id: tuple of accelerators}`` as the user has them now."""
    cached = _cache["bindings"]
    if cached is not None:
        return cached
    overrides = _stored_overrides()
    result = {}
    for shortcut in SHORTCUTS:
        if shortcut.id in overrides:
            result[shortcut.id] = overrides[shortcut.id]
        else:
            result[shortcut.id] = tuple(
                normalize_accel(accel) for accel in shortcut.accels)
    _cache["bindings"] = result
    return result


def reload():
    """Forget what was read, for example after the settings file changed."""
    _cache["bindings"] = None
    _notify()


def accels_for(shortcut_id):
    return bindings().get(shortcut_id, ())


def primary_label(shortcut_id):
    """The first key of a shortcut as a person reads it, or ``""``."""
    accels = accels_for(shortcut_id)
    return accel_label(accels[0]) if accels else ""


def is_customized(shortcut_id):
    return shortcut_id in _stored_overrides()


def lookup(scope=None):
    """``{accelerator: shortcut id}`` for one scope, or for every scope."""
    table = {}
    for shortcut_id, accels in bindings().items():
        if scope is not None and BY_ID[shortcut_id].scope != scope:
            continue
        for accel in accels:
            table.setdefault(accel, shortcut_id)
    return table


def conflicts(accel, exclude=None):
    """The ids of other shortcuts that already use ``accel``."""
    normal = normalize_accel(accel)
    if normal is None:
        return []
    return [
        shortcut_id for shortcut_id, accels in bindings().items()
        if shortcut_id != exclude and normal in accels
    ]


class ShortcutError(ValueError):
    """A shortcut could not be assigned."""


def _write(overrides):
    data = read_app_settings()
    if overrides:
        data[SECTION] = {key: list(value) for key, value in overrides.items()}
    else:
        data.pop(SECTION, None)
    ok = bool(write_app_settings(data))
    if ok:
        _notify()
    return ok


def assign(shortcut_id, accels, replace_conflicts=False):
    """Give ``shortcut_id`` these accelerators.

    An accelerator that another shortcut already has raises
    :class:`ShortcutError` unless ``replace_conflicts`` is set, in which case
    the other shortcut loses it.  Returns whether the setting was saved.
    """
    if shortcut_id not in BY_ID:
        raise ShortcutError(f"Unknown shortcut: {shortcut_id}")
    cleaned = []
    for accel in accels:
        normal = normalize_accel(accel)
        problem = accel_problem(normal) if normal else \
            "That is not a key combination."
        if problem:
            raise ShortcutError(problem)
        if normal not in cleaned:
            cleaned.append(normal)
    current = dict(bindings())
    taken = {}
    for accel in cleaned:
        for other in conflicts(accel, exclude=shortcut_id):
            taken.setdefault(other, []).append(accel)
    if taken and not replace_conflicts:
        names = ", ".join(BY_ID[other].title for other in taken)
        raise ShortcutError(f"Already used by: {names}")
    for other, lost in taken.items():
        current[other] = tuple(a for a in current[other] if a not in lost)
    current[shortcut_id] = tuple(cleaned)
    return _save_bindings(current)


def _save_bindings(current):
    """Store only the shortcuts that differ from their defaults."""
    overrides = {}
    for shortcut in SHORTCUTS:
        default = tuple(normalize_accel(a) for a in shortcut.accels)
        if tuple(current.get(shortcut.id, default)) != default:
            overrides[shortcut.id] = tuple(current[shortcut.id])
    return _write(overrides)


def reset(shortcut_id, replace_conflicts=True):
    """Put one shortcut back to its default keys."""
    shortcut = BY_ID[shortcut_id]
    return assign(shortcut_id, shortcut.accels,
                  replace_conflicts=replace_conflicts)


def reset_all():
    """Put every shortcut back to its default keys."""
    return _write({})


__all__ = [
    "BY_ID", "EDITOR", "GLOBAL", "GROUPS", "RESERVED_KEYS", "SECTION",
    "SHORTCUTS", "Shortcut", "ShortcutError", "accel_from_parts",
    "accel_label", "accel_problem", "accels_for", "accels_label",
    "add_listener", "assign", "bindings", "conflicts", "is_customized",
    "primary_label",
    "is_modifier_key", "lookup", "normalize_accel", "parse_accel", "reload",
    "reset", "reset_all",
]
