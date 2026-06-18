# -*- coding: utf-8 -*-
"""About page for the Settings window."""

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw

from webstudio import __version__
from webstudio.ui.dialog_helpers import _plain_row

APP_NAME = "WebStudio"
APP_ID = "com.github.allaeddineomc.webstudio"
APP_DESCRIPTION = "Web Automation & Scraping Studio"


class AboutPage:
    """Application identity and build information as a settings page."""

    def __init__(self, parent=None):
        self.parent = parent

    def build_page(self):
        page = Adw.PreferencesPage()

        hero = Adw.PreferencesGroup()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_halign(Gtk.Align.CENTER)
        box.set_margin_top(24)
        box.set_margin_bottom(18)

        icon = self._app_icon()
        icon.set_pixel_size(96)
        box.append(icon)

        name = Gtk.Label(label=APP_NAME)
        name.add_css_class("title-1")
        box.append(name)

        version = Gtk.Label(label=f"Version {__version__}")
        version.add_css_class("dim-label")
        box.append(version)

        description = Gtk.Label(label=APP_DESCRIPTION)
        description.set_wrap(True)
        description.set_justify(Gtk.Justification.CENTER)
        description.add_css_class("dim-label")
        box.append(description)

        hero.add(box)
        page.add(hero)

        details = Adw.PreferencesGroup()
        details.set_title("Application")
        details.add(_plain_row(title="Version", subtitle=__version__))
        details.add(_plain_row(title="Application ID", subtitle=APP_ID))
        details.add(_plain_row(
            title="Built with",
            subtitle="GTK 4, libadwaita, WebKitGTK and Selenium",
        ))
        page.add(details)

        return page

    def _app_icon(self):
        """Use the shipped icon from source, or the installed theme icon."""
        icon_path = (
            Path(__file__).resolve().parents[3]
            / "build-assets"
            / f"{APP_ID}.svg"
        )
        if icon_path.is_file():
            return Gtk.Image.new_from_file(str(icon_path))
        return Gtk.Image.new_from_icon_name(APP_ID)
