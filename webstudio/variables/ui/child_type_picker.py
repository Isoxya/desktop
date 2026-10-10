# -*- coding: utf-8 -*-
"""Dialog that asks which type a new container child should have."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw

from webstudio.ui.key_handling import close_on_escape
from webstudio import variables as variable_module


class ChildTypePickerDialog(Adw.Window):
    def __init__(self, parent, container, on_type_chosen):
        super().__init__(transient_for=parent, modal=True)
        close_on_escape(self)
        self.set_default_size(360, 260)
        self.set_title("Select Child Variable Type")

        tb = Adw.ToolbarView()
        self.set_content(tb)
        hb = Adw.HeaderBar()
        tb.add_top_bar(hb)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_margin_top(20)
        box.set_margin_bottom(20)
        box.set_margin_start(20)
        box.set_margin_end(20)

        lbl = Gtk.Label(label="Choose type for new child item:")
        lbl.set_halign(Gtk.Align.START)
        box.append(lbl)

        self.dropdown = Gtk.DropDown.new(
            Gtk.StringList.new(list(variable_module.TYPE_MENU_LABELS)),
            None
        )
        self.dropdown.set_selected(0)
        box.append(self.dropdown)

        btn = Gtk.Button(label="Continue")
        btn.add_css_class("suggested-action")
        btn.add_css_class("pill")
        btn.set_margin_top(12)
        btn.connect("clicked", lambda b: [self.close(), on_type_chosen(self.dropdown.get_selected())])
        box.append(btn)

        tb.set_content(box)
