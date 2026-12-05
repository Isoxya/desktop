# -*- coding: utf-8 -*-
"""The app's icon vocabulary.

Every icon the application draws is named here once.  The SVG files live in
``assets/icons/Isoxya`` and are installed with the package, so a missing
system icon theme cannot change or blank the app's own controls.

The values are still ordinary GTK icon names; only this module may spell them.
That keeps a feature from picking up a different glyph in another window.  This
module stays headless so domain modules (run status, settings destinations) can
name their icons without importing the UI package.
"""

from pathlib import Path

APP_ID = "io.github.isoxya.Isoxya"
BRAND_ICON = APP_ID

THEME_NAME = "Isoxya"
# A directory of icon themes: GTK looks for ``THEME_NAME`` inside it.
THEME_ROOT = Path(__file__).resolve().parent.parent / "assets" / "icons"
BUNDLED_ICON_DIR = THEME_ROOT / THEME_NAME

ICON_SUFFIX = "-symbolic"


class Icon:
    """One glyph per feature, not per widget."""

    # Navigation and panels
    BACK = "go-previous-symbolic"
    FORWARD = "go-next-symbolic"
    NEXT = FORWARD
    STEP_INTO = FORWARD
    UP = "go-up-symbolic"
    STEP_OUT = UP
    DOWN = "go-down-symbolic"
    STEP_OVER = DOWN
    COLLAPSED = "pan-end-symbolic"
    EXPANDED = "pan-down-symbolic"
    SIDEBAR = "sidebar-show-symbolic"
    DETACH = "windows-symbolic"
    CLOSE = "window-close-symbolic"
    MENU = "open-menu-symbolic"
    MORE = "view-more-symbolic"
    PROJECTS = "folder-open-symbolic"
    OVERVIEW = "view-grid-symbolic"
    SEARCH = "system-search-symbolic"

    # Lists, cards and documents
    LIST = "view-list-symbolic"
    ACTIONS = "camera-flash-symbolic"
    VARIABLES = "lang-variable-symbolic"
    JOURNAL = "list-symbolic"
    HISTORY = "org.gnome.Settings-secure-shell-symbolic"
    SUBFLOWS = "branch-arrow-symbolic"
    DETACHED = "caps-lock-symbolic"
    DRAG_HANDLE = "list-drag-handle-symbolic"
    EMPTY = "face-smile-symbolic"
    RECENT = "document-open-recent-symbolic"
    OPEN = "document-open-symbolic"
    NEW = "document-new-symbolic"
    SAVE = "document-save-symbolic"
    EDIT = "document-edit-symbolic"
    ADD = "list-add-symbolic"
    DELETE = "user-trash-symbolic"
    COPY = "edit-copy-symbolic"
    PASTE = "edit-paste-symbolic"
    SELECT = "edit-select-symbolic"
    SELECT_ALL = "edit-select-all-symbolic"
    UNDO = "edit-undo-symbolic"
    CLEAR = "edit-clear-symbolic"
    CLEAR_ALL = "edit-clear-all-symbolic"
    ADD_ABOVE = "orientation-landscape-symbolic"
    ADD_BELOW = "orientation-landscape-inverse-symbolic"
    SORT = "view-sort-ascending-symbolic"
    SHOW = "view-reveal-symbolic"
    HIDE = "view-conceal-symbolic"

    # Runs, recording and recovery
    RUN = "rocket-symbolic"
    PLAY = RUN
    CONTINUE = RUN
    PAUSE = "media-playback-pause-symbolic"
    STOP = "media-playback-stop-symbolic"
    RECORD = "media-record-symbolic"
    SKIP = "media-skip-forward-symbolic"
    REFRESH = "view-refresh-symbolic"
    SUCCESS = "object-select-symbolic"
    FAILURE = "dialog-error-symbolic"
    WARNING = "dialog-warning-symbolic"
    QUESTION = "dialog-question-symbolic"
    INFO = "dialog-information-symbolic"

    # Editing and the graph
    GRAPH = "api-symbolic"
    GRAPH_MOVE = "hand-simplified-symbolic"
    GRAPH_SELECT = "tab-icon-missing-symbolic"
    GRAPH_ARRANGE = "magic-wand-symbolic"
    ZOOM_OUT = "zoom-out-symbolic"
    ZOOM_FIT = "zoom-fit-best-symbolic"
    ZOOM_IN = "zoom-in-symbolic"

    # AI
    AI = "ai-slop-symbolic"
    AI_ASSISTANT = "starred-symbolic"
    AI_TOOL = "utilities-terminal-symbolic"
    BUILD = "applications-engineering-symbolic"
    SEND = "send-to-symbolic"

    # Settings, help and app identity
    # Project settings use the cogged wheel; app-wide settings keep the
    # standard preferences glyph so the two header buttons stay distinct.
    APP_SETTINGS = "preferences-system-symbolic"
    SETTINGS = "cogged-wheel-big-symbolic"
    ABOUT = "help-about-symbolic"
    SHORTCUTS = "input-keyboard-symbolic"
    EXTENSIONS = "application-x-addon-symbolic"
    PROFILE = "avatar-default-symbolic"
    PROFILE_MANAGER = "person-symbolic"
    PROFILE_LOCKED = "system-lock-screen-symbolic"
    LOCKED = "changes-prevent-symbolic"
    UNLOCKED = "changes-allow-symbolic"

    # Browser
    BROWSER = "web-browser-symbolic"
    GLOBE = "globe-symbolic"
    DISPLAY = "display-symbolic"
    CODE = "code-symbolic"
    TERMINAL = "utilities-terminal-symbolic"
    EYEDROPPER = "color-select-symbolic"
    CROSSHAIR = "crosshair-symbolic"

    # File values
    FILE_IMAGE = "image-x-generic-symbolic"
    FILE_VIDEO = "video-x-generic-symbolic"
    FILE_TEXT = "text-x-generic-symbolic"

    # App brand
    APP = BRAND_ICON


__all__ = [
    "APP_ID", "BRAND_ICON", "BUNDLED_ICON_DIR", "ICON_SUFFIX", "Icon",
    "THEME_NAME", "THEME_ROOT",
]
