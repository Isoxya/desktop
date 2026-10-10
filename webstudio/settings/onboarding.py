# -*- coding: utf-8 -*-
"""How far the first-run interface tour has reached.

The tour is spread across real screens, so it cannot be a single dialog:
the manager introduces projects and the editor shows where its buttons are.
Only the stage is stored; the tour itself is rebuilt from the live window when
that stage is reached.

Every view (Configure, Edit, Prompt, the library, the browser and Settings)
also gets a short tutorial the first time it is opened.  The views that have
had theirs are stored next to the stage.
"""

from webstudio.settings.storage import read_app_settings, write_app_settings

SECTION = "onboarding"
STAGE_KEY = "stage"
VIEWS_KEY = "views_seen"

WELCOME = "welcome"
MANAGER = "manager"
EDITOR = "editor"
DONE = "done"

STAGES = (WELCOME, MANAGER, EDITOR, DONE)

# The views that explain themselves the first time they are opened.
VIEWS = ("configure", "actions", "graph", "ai", "library", "browser",
         "settings")

_listeners = []


def add_stage_listener(callback):
    """Call ``callback(stage)`` whenever the stage changes.

    A callback that returns ``False`` is dropped, so a widget that is gone can
    unsubscribe itself the next time it is notified.
    """
    _listeners.append(callback)


def _notify(stage):
    for callback in list(_listeners):
        try:
            keep = callback(stage)
        except Exception:
            keep = False
        if keep is False and callback in _listeners:
            _listeners.remove(callback)


def onboarding_stage():
    """The next part of the tour, or ``welcome`` for a new installation."""
    section = read_app_settings().get(SECTION)
    stage = section.get(STAGE_KEY) if isinstance(section, dict) else None
    if stage == "settings":
        # The tour used to end with a settings stage; it is a view tutorial now.
        return DONE
    return stage if stage in STAGES else WELCOME


def set_onboarding_stage(stage):
    """Remember the next tour stage, keeping the other settings sections."""
    if stage not in STAGES:
        raise ValueError(f"Unknown onboarding stage: {stage}")
    data = read_app_settings()
    section = data.get(SECTION)
    if not isinstance(section, dict):
        section = {}
    if section.get(STAGE_KEY) == stage:
        return True
    section[STAGE_KEY] = stage
    data[SECTION] = section
    try:
        saved = bool(write_app_settings(data))
    except Exception:
        return False
    if saved:
        _notify(stage)
    return saved


def _section_with(update):
    data = read_app_settings()
    section = data.get(SECTION)
    if not isinstance(section, dict):
        section = {}
    update(section)
    data[SECTION] = section
    try:
        return bool(write_app_settings(data))
    except Exception:
        return False


def views_seen():
    """The views that have already shown their tutorial."""
    section = read_app_settings().get(SECTION)
    seen = section.get(VIEWS_KEY) if isinstance(section, dict) else None
    if not isinstance(seen, list):
        return []
    return [view for view in VIEWS if view in seen]


def view_seen(view):
    return view in views_seen()


def mark_view_seen(view):
    """Remember that ``view`` has shown its tutorial."""
    if view not in VIEWS:
        raise ValueError(f"Unknown view: {view}")
    if view_seen(view):
        return True
    return _section_with(lambda section: section.__setitem__(
        VIEWS_KEY, sorted(set(views_seen()) | {view})))


def mark_all_views_seen():
    """Skip every remaining view tutorial."""
    return _section_with(
        lambda section: section.__setitem__(VIEWS_KEY, list(VIEWS)))


def reset_views():
    """Make every view show its tutorial again."""
    return _section_with(
        lambda section: section.__setitem__(VIEWS_KEY, []))


def onboarding_done():
    """Whether the user has finished or skipped the tour."""
    return onboarding_stage() == DONE


__all__ = [
    "DONE", "EDITOR", "MANAGER", "STAGES", "STAGE_KEY", "VIEWS", "VIEWS_KEY",
    "WELCOME", "add_stage_listener", "mark_all_views_seen", "mark_view_seen",
    "onboarding_done", "onboarding_stage", "reset_views",
    "set_onboarding_stage", "view_seen", "views_seen",
]
