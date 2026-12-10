# -*- coding: utf-8 -*-
"""Composition root for the browser/WebDriver settings form."""

from gi.repository import Adw

from isoxya.ui.settings.forms.browser_profile.actions import (
    BrowserProfileActionsMixin,
)
from isoxya.ui.settings.forms.browser_profile.automatic_runs import (
    AutomaticRunsMixin,
)
from isoxya.ui.settings.forms.browser_profile.config import (
    BrowserProfileConfigMixin,
)
from isoxya.ui.settings.forms.browser_profile.layout import (
    BrowserProfileLayoutMixin,
)
from isoxya.ui.settings.forms.browser_profile.name import BrowserProfileNameMixin
from isoxya.ui.settings.forms.browser_profile.profiles import (
    BrowserProfileProfilesMixin,
)
from isoxya.ui.settings.forms.browser_profile.subflow_call import (
    SubflowCallMixin,
)


class WebDriverConfigDialog(
        BrowserProfileLayoutMixin, SubflowCallMixin, AutomaticRunsMixin,
        BrowserProfileProfilesMixin, BrowserProfileNameMixin,
        BrowserProfileConfigMixin, BrowserProfileActionsMixin, Adw.Window):
    # Sentinel entries in the profile dropdown: they open a flow instead of
    # selecting a profile.  The selector itself only lists imported .wsp
    # profiles from the profile library.
    NEW_PROFILE_ITEM = "New Profile…"
    IMPORT_FILE_ITEM = "Import from File…"
    SENTINEL_ITEMS = (NEW_PROFILE_ITEM, IMPORT_FILE_ITEM)

    # In "app" mode it edits application-wide execution and UI preferences;
    # in "project" mode it edits the open project's browser/profile choices
    # and can rename or lock that project.
    MODE_APP = "app"
    MODE_PROJECT = "project"
