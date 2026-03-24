# -*- coding: utf-8 -*-
from gi.repository import Gtk, Adw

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

            # Move the *existing* variables widget across instead of building a
            # fresh one: this keeps the populated list, the search text, the
            # selected type and the scroll position intact.
            self.var_sidebar_toolbar.set_content(None)
            self.var_detach_btn.set_icon_name("view-fullscreen-symbolic")
            self.var_detach_btn.set_tooltip_text("Reattach Panel back to Main Window")

            detached_tb.set_content(self.var_content_widget)
            self.detached_var_toolbar = detached_tb
            self.detached_var_window.set_content(detached_tb)
            self.detached_var_window.present()
        else:
            self.on_reattach_var_panel()

    def on_reattach_var_panel(self):
        if self.detached_var_window is not None:
            # Release the panel from the detached toolbar before re-homing it;
            # Adw.ToolbarView.set_content refuses an already-parented widget.
            self.detached_var_toolbar.set_content(None)
            self.detached_var_toolbar = None

            self.detached_var_window.destroy()
            self.detached_var_window = None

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
            self.detached_browser_window = Adw.Window(transient_for=self)
            self.detached_browser_window.set_default_size(850, 650)
            self.detached_browser_window.set_title("Browser")
            self.detached_browser_window.connect("close-request", lambda w: self.on_reattach_panel())

            detached_tb = Adw.ToolbarView()
            detached_hb = Adw.HeaderBar()
            # Closing the window reattaches the panel, which is exactly what the
            # reattach button already does. Hide the redundant close button so
            # there is a single, unambiguous way back.
            detached_hb.set_show_end_title_buttons(False)
            # Back / forward / address bar / actions move into the detached header.
            self.populate_browser_header(detached_hb)
            detached_tb.add_top_bar(detached_hb)

            # Move the live browser content (tabs, web views, log, status bar)
            # into the detached window. Rebuilding it here used to discard every
            # open tab, so detaching/reattaching looked like a browser reset.
            self.sidebar_toolbar.set_content(None)
            self.detach_btn.set_icon_name("view-fullscreen-symbolic")
            self.detach_btn.set_tooltip_text("Reattach Panel back to Main Window")

            detached_tb.set_content(self.browser_content_widget)
            self.detached_browser_toolbar = detached_tb
            self.detached_browser_window.set_content(detached_tb)

            # The toolbar has already left the sidebar header, so collapsing the
            # sidebar here is silent (nothing wide is left to squeeze).
            self.overlay_split_view.set_sidebar(None)
            self.overlay_split_view.set_show_sidebar(False)

            self.detached_browser_window.present()
        else:
            self.on_reattach_panel()

    def on_reattach_panel(self):
        if self.detached_browser_window is not None:
            # Reclaim the live browser content from the detached toolbar before
            # it is destroyed, so tabs and web views survive the round trip.
            self.detached_browser_toolbar.set_content(None)
            self.detached_browser_toolbar = None
            self.sidebar_toolbar.set_content(self.browser_content_widget)

            # Hand the shared nav toolbar back to the attached sidebar header
            # *before* the detached window goes away. It must be released by
            # the header bar that owns it (set_title_widget(None)) rather than
            # with a bare unparent(): destroying a window from inside one of
            # its own signals is deferred, and the old header bar's cleanup
            # would later pull the toolbar back out of the main window, leaving
            # the browser header empty.
            self.populate_browser_header(self.sidebar_header)

            self.detached_browser_window.destroy()
            self.detached_browser_window = None

            self.overlay_split_view.set_sidebar(self.sidebar_toolbar)
            self.overlay_split_view.set_show_sidebar(True)

            self.detach_btn.set_icon_name("view-restore-symbolic")
            self.detach_btn.set_tooltip_text("Detach Panel into Separate Window")
        return True

    def on_toggle_browser_sidebar(self, button):
        if self.detached_browser_window is not None:
            self.detached_browser_window.present()
            return
        current_state = self.overlay_split_view.get_show_sidebar()
        self.overlay_split_view.set_show_sidebar(not current_state)
