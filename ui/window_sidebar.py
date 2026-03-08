# -*- coding: utf-8 -*-
from gi.repository import Gtk, Adw
from webstudio.browser.embedded import create_browser_sidebar_widget

class WindowSidebarMixin:
    def on_var_sidebar_notify_show(self, split_view, pspec):
        if split_view.get_show_sidebar():
            self.var_sidebar_toggle_btn.set_icon_name("go-previous-symbolic")
        else:
            self.var_sidebar_toggle_btn.set_icon_name("go-next-symbolic")

    def on_browser_sidebar_notify_show(self, split_view, pspec):
        if split_view.get_show_sidebar():
            self.browser_sidebar_toggle_btn.set_icon_name("go-next-symbolic")
        else:
            self.browser_sidebar_toggle_btn.set_icon_name("go-previous-symbolic")

    def on_var_detach_toggle_clicked(self, button):
        if self.detached_var_window is None:
            self.main_split_view.set_sidebar(None)
            self.main_split_view.set_show_sidebar(False)

            self.detached_var_window = Adw.Window(transient_for=self)
            self.detached_var_window.set_default_size(400, 550)
            self.detached_var_window.set_title("Variables")
            self.detached_var_window.connect("close-request", lambda w: self.on_reattach_var_panel())

            detached_tb = Adw.ToolbarView()
            detached_hb = Adw.HeaderBar()
            detached_hb.set_title_widget(Gtk.Label(label="Variables"))
            detached_tb.add_top_bar(detached_hb)

            self.var_content_widget = self.create_variables_content_widget()
            self.var_detach_btn.set_icon_name("view-fullscreen-symbolic")
            self.var_detach_btn.set_tooltip_text("Reattach Panel back to Main Window")

            detached_tb.set_content(self.var_content_widget)
            self.detached_var_window.set_content(detached_tb)
            self.detached_var_window.present()
        else:
            self.on_reattach_var_panel()

    def on_reattach_var_panel(self):
        if self.detached_var_window is not None:
            self.detached_var_window.set_content(Gtk.Box())
            self.detached_var_window.destroy()
            self.detached_var_window = None

            self.var_content_widget = self.create_variables_content_widget()
            self.var_detach_btn.set_icon_name("view-restore-symbolic")
            self.var_detach_btn.set_tooltip_text("Detach Variables Panel into Separate Window")

            self.var_sidebar_toolbar.set_content(self.var_content_widget)
            self.main_split_view.set_sidebar(self.var_sidebar_toolbar)
            self.main_split_view.set_show_sidebar(True)
        return True

    def on_toggle_var_sidebar(self, button):
        if self.detached_var_window is not None:
            self.detached_var_window.present()
            return
        current_state = self.main_split_view.get_show_sidebar()
        self.main_split_view.set_show_sidebar(not current_state)

    def on_detach_toggle_clicked(self, button):
        if self.detached_browser_window is None:
            self.overlay_split_view.set_sidebar(None)
            self.overlay_split_view.set_show_sidebar(False)

            self.detached_browser_window = Adw.Window(transient_for=self)
            self.detached_browser_window.set_default_size(850, 650)
            self.detached_browser_window.set_title("Browser")
            self.detached_browser_window.connect("close-request", lambda w: self.on_reattach_panel())

            detached_tb = Adw.ToolbarView()
            detached_hb = Adw.HeaderBar()
            detached_hb.set_title_widget(Gtk.Label(label="Browser"))
            detached_tb.add_top_bar(detached_hb)

            self.detached_browser_content = create_browser_sidebar_widget(self)
            self.detach_btn.set_icon_name("view-fullscreen-symbolic")
            self.detach_btn.set_tooltip_text("Reattach Panel back to Main Window")

            detached_tb.set_content(self.detached_browser_content)
            self.detached_browser_window.set_content(detached_tb)
            self.detached_browser_window.present()
        else:
            self.on_reattach_panel()

    def on_reattach_panel(self):
        if self.detached_browser_window is not None:
            self.detached_browser_window.set_content(Gtk.Box())
            self.detached_browser_window.destroy()
            self.detached_browser_window = None

            self.browser_content_widget = create_browser_sidebar_widget(self)
            self.detach_btn.set_icon_name("view-restore-symbolic")
            self.detach_btn.set_tooltip_text("Detach Panel into Separate Window")

            self.sidebar_toolbar.set_content(self.browser_content_widget)
            self.overlay_split_view.set_sidebar(self.sidebar_toolbar)
            self.overlay_split_view.set_show_sidebar(True)
        return True

    def on_toggle_browser_sidebar(self, button):
        if self.detached_browser_window is not None:
            self.detached_browser_window.present()
            return
        current_state = self.overlay_split_view.get_show_sidebar()
        self.overlay_split_view.set_show_sidebar(not current_state)
