# -*- coding: utf-8 -*-
"""Composition root for the browser/WebDriver settings form."""

from gi.repository import Adw

from webstudio.settings.ui.forms.browser_profile.actions import (
    BrowserProfileActionsMixin,
)
from webstudio.settings.ui.forms.browser_profile.config import (
    BrowserProfileConfigMixin,
)
from webstudio.settings.ui.forms.browser_profile.layout import (
    BrowserProfileLayoutMixin,
)
from webstudio.settings.ui.forms.browser_profile.name import BrowserProfileNameMixin
from webstudio.settings.ui.forms.browser_profile.profiles import (
    BrowserProfileProfilesMixin,
)


class WebDriverConfigDialog(
        BrowserProfileLayoutMixin, BrowserProfileProfilesMixin,
        BrowserProfileNameMixin, BrowserProfileConfigMixin,
        BrowserProfileActionsMixin, Adw.Window):
    # Sentinel entries in the profile dropdown: they open a flow instead of
    # selecting a profile.  The selector itself only lists imported .wsp
    # profiles from the profile library.
    NEW_PROFILE_ITEM = "New Profile…"
    IMPORT_BROWSER_ITEM = "Import from Browser…"
    IMPORT_FILE_ITEM = "Import from File…"
    SENTINEL_ITEMS = (NEW_PROFILE_ITEM, IMPORT_BROWSER_ITEM,
                      IMPORT_FILE_ITEM)

    # The dialog serves two jobs.  In "app" mode it edits the application-wide
    # defaults new projects inherit from; in "project" mode it edits only the
    # currently open project and can rename or lock it.
    MODE_APP = "app"
    MODE_PROJECT = "project"
