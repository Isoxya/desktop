# -*- coding: utf-8 -*-
"""About page for the Settings window."""

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw

from isoxya import __version__
from isoxya.ui.dialog_helpers import _plain_row
from isoxya.ui.icons import APP_ID, Icon

APP_NAME = "Isoxya"
APP_DESCRIPTION = "Web Automation & Scraping Studio"

LICENSE_NAME = "GNU General Public License v3.0 or later"
LICENSE_SPDX = "GPL-3.0-or-later"
LICENSE_URL = "https://www.gnu.org/licenses/gpl-3.0.html"
LICENSE_FILE = "COPYING"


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
            subtitle="GTK 4, libadwaita and WebKitGTK",
        ))
        page.add(details)

        license_group = Adw.PreferencesGroup()
        license_group.set_title("License")
        license_group.set_description(
            "Isoxya is free software, released under the GNU General "
            "Public License version 3 or later.")
        license_group.add(_plain_row(
            title="License",
            subtitle=f"{LICENSE_NAME} ({LICENSE_SPDX})",
        ))
        license_row = _plain_row(
            title="License Text",
            subtitle="View the full license in this window",
        )
        license_row.set_activatable(True)
        license_row.connect(
            "activated", lambda *_args: self._show_license_text())
        license_group.add(license_row)
        website_row = _plain_row(
            title="License Website",
            subtitle="www.gnu.org/licenses/gpl-3.0.html",
        )
        website_row.add_suffix(Gtk.LinkButton(
            uri=LICENSE_URL, label="Open"))
        license_group.add(website_row)
        page.add(license_group)

        return page

    def _license_text(self):
        """The bundled GPL text, or an empty string if it is missing."""
        path = (Path(__file__).resolve().parents[4]
                / "assets" / "build-assets" / LICENSE_FILE)
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""

    def _show_license_text(self):
        """Open the full license in a scrollable dialog."""
        dialog = self._build_license_dialog()
        self._license_dialog = dialog
        dialog.connect(
            "closed", lambda *_args: setattr(self, "_license_dialog", None))
        if self.parent is not None:
            dialog.present(self.parent)
        else:
            dialog.present()

    def _build_license_dialog(self):
        """Build the scrollable license viewer without showing it."""
        dialog = Adw.Dialog()
        dialog.set_title("GNU General Public License v3.0")
        dialog.set_content_width(760)
        dialog.set_content_height(700)
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())

        text = self._license_text()
        if text:
            view = Gtk.TextView()
            view.set_editable(False)
            view.set_cursor_visible(False)
            view.set_monospace(True)
            view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            view.set_left_margin(18)
            view.set_right_margin(18)
            view.set_top_margin(18)
            view.set_bottom_margin(18)
            view.get_buffer().set_text(text)
            scrolled = Gtk.ScrolledWindow()
            scrolled.set_child(view)
            scrolled.set_vexpand(True)
            scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            toolbar.set_content(scrolled)
        else:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.set_margin_top(24)
            box.set_margin_bottom(24)
            box.set_margin_start(24)
            box.set_margin_end(24)
            message = Gtk.Label(
                label="Isoxya is released under "
                      f"{LICENSE_NAME} ({LICENSE_SPDX}).")
            message.set_wrap(True)
            message.set_xalign(0.0)
            box.append(message)
            box.append(Gtk.LinkButton(uri=LICENSE_URL,
                                      label="Read the license online"))
            toolbar.set_content(box)

        dialog.set_child(toolbar)
        return dialog

    def _app_icon(self):
        """Use the shipped icon from source, or the installed theme icon."""
        icon_path = (
            Path(__file__).resolve().parents[4]
            / "assets" / "build-assets"
            / f"{APP_ID}.svg"
        )
        if icon_path.is_file():
            return Gtk.Image.new_from_file(str(icon_path))
        return Gtk.Image.new_from_icon_name(Icon.APP)
