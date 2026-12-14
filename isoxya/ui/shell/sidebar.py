# -*- coding: utf-8 -*-
from gi.repository import Adw

from isoxya.ui.icons import Icon

class WindowSidebarMixin:
    # Icons for the two panel toggles.  The variables panel keeps the
    # leftward sidebar glyph; the embedded browser uses a web glyph, so both
    # read as "this panel" rather than a stray navigation arrow.  They stay
    # constant across open/closed, because the button is a toggle, not a
    # directional control.
    VAR_SIDEBAR_ICON = Icon.SIDEBAR
    BROWSER_SIDEBAR_ICON = Icon.BROWSER

    def on_var_sidebar_notify_show(self, split_view, pspec):
        self.var_sidebar_toggle_btn.set_icon_name(self.VAR_SIDEBAR_ICON)

    def on_browser_sidebar_notify_show(self, split_view, pspec):
        self.browser_sidebar_toggle_btn.set_icon_name(self.BROWSER_SIDEBAR_ICON)
        if split_view.get_show_sidebar():
            # The tab view starts empty until its profile is known.  Showing
            # the editor's browser must never leave it as an empty shell.
            seed = getattr(self, "_seed_browser_tab", None)
            if callable(seed):
                seed()

    def _prepare_detached_window(self, window):
        """Make a panel its own window without making it a transient child.

        The window can be moved behind the editor, to another workspace, or
        to another monitor.  It still belongs to the editor for lifecycle
        purposes, so closing the editor closes the panel with it.
        """
        application = getattr(self, "get_application", lambda: None)()
        if application is not None:
            try:
                window.set_application(application)
            except Exception:
                pass
        try:
            window.set_modal(False)
        except Exception:
            pass
        try:
            window.set_destroy_with_parent(True)
        except Exception:
            pass
        window._isoxya_editor_owned = self
        return window

    def on_var_detach_toggle_clicked(self, button):
        if self.detached_var_window is None:
            self.main_split_view.set_sidebar(None)
            self.main_split_view.set_show_sidebar(False)

            self.detached_var_window = self._prepare_detached_window(
                Adw.Window())
            self.detached_var_window.set_default_size(400, 550)
            self.detached_var_window.set_title("Project Library")
            self.detached_var_window.connect("close-request", lambda _w: self.on_reattach_var_panel())

            detached_tb = Adw.ToolbarView()
            detached_hb = Adw.HeaderBar()
            # The switcher goes with the panel into its own window.
            self.var_sidebar_header.set_title_widget(None)
            detached_hb.set_title_widget(self.library_switcher)
            detached_hb.set_show_end_title_buttons(False)
            # Move the detach button to the detached header
            parent = self.var_detach_btn.get_parent()
            if parent is not None:
                parent.remove(self.var_detach_btn)
            detached_hb.pack_end(self.var_detach_btn)
            detached_tb.add_top_bar(detached_hb)
            self._detached_var_header = detached_hb

            # Move the *existing* variables widget across instead of building a
            # fresh one: this keeps the populated list, the search text, the
            # selected type and the scroll position intact.
            self.var_sidebar_toolbar.set_content(None)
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
            # The switcher comes back to the panel's own header.
            self._detached_var_header.set_title_widget(None)
            self._detached_var_header = None
            self.var_sidebar_header.set_title_widget(self.library_switcher)

            self.detached_var_window.destroy()
            self.detached_var_window = None

            # Move the detach button back to the attached header
            parent = self.var_detach_btn.get_parent()
            if parent is not None:
                parent.remove(self.var_detach_btn)
            self.var_sidebar_header.pack_end(self.var_detach_btn)
            self.var_detach_btn.set_icon_name(Icon.DETACH)
            self.var_detach_btn.set_tooltip_text(
                "Detach Project Library into Separate Window")

            self.var_sidebar_toolbar.set_content(self.var_content_widget)
            self.main_split_view.set_sidebar(self.var_sidebar_toolbar)
            self.main_split_view.set_show_sidebar(True)
        return True

    def on_toggle_var_sidebar(self, button):
        if self.detached_var_window is not None:
            self.detached_var_window.present()
            return
        split = getattr(self, "main_split_view", None)
        if split is None:
            return
        if self._vars_shown:
            self._vars_shown = False
            self._vars_overlay_requested = False
            self._apply_panel_layout("toggle")
            return
        # The browser has taken the whole window over, so there is nothing
        # left for the variables list to overlay -- it would be hidden behind
        # the browser.  The browser steps aside for it instead.
        if self._browser_shown and self.get_width() < self.WIDTH_ACTIONS_AND_BROWSER:
            self._browser_shown = False
        # Otherwise the list comes up beside the actions when there is room
        # for it, and as an overlay over them when there is not.
        self._vars_shown = True
        # With the browser open there is room for two panels only, so the
        # list has to overlay the actions.  Remember that the user asked for
        # it, or the layout would close it again right away.
        self._vars_overlay_requested = (
            self._browser_shown
            and self.get_width() < self.WIDTH_ALL_THREE
        )
        self._apply_panel_layout("toggle")
        self._schedule_view_tutorial("library")

    def on_detach_toggle_clicked(self, button):
        if self.detached_browser_window is None:
            seed = getattr(self, "_seed_browser_tab", None)
            if callable(seed):
                seed()
            self.detached_browser_window = self._prepare_detached_window(
                Adw.Window())
            self.detached_browser_window.set_default_size(850, 650)
            self.detached_browser_window.set_title("")
            self.detached_browser_window.connect("close-request", lambda _w: self.on_reattach_panel())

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
            self.detach_btn.set_icon_name(Icon.DETACH)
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

            stack = getattr(self, "sidebar_stack", None)
            if stack is not None:
                # The browser is back, so it takes the slot again.
                stack.set_visible_child_name("browser")
                self.overlay_split_view.set_sidebar(stack)
            else:
                self.overlay_split_view.set_sidebar(
                    getattr(self, "browser_sidebar_overlay",
                            self.sidebar_toolbar))
            self.overlay_split_view.set_show_sidebar(True)

            self.detach_btn.set_icon_name(Icon.DETACH)
            self.detach_btn.set_tooltip_text("Detach Panel into Separate Window")
        return True

    def on_toggle_browser_sidebar(self, button):
        if self.detached_browser_window is not None:
            seed = getattr(self, "_seed_browser_tab", None)
            if callable(seed):
                seed()
            self.detached_browser_window.present()
            return
        stack = getattr(self, "sidebar_stack", None)
        showing_browser = (stack is not None
                           and stack.get_visible_child_name() == "browser"
                           and self.overlay_split_view.get_show_sidebar())
        if showing_browser:
            self._browser_shown = False
            self._apply_panel_layout("toggle")
            return
        # Opening the browser and only two panels can be shown: the variables
        # panel must close so the browser can take its place.  Pressing the
        # variables button afterwards brings it back as an overlay.
        self._browser_shown = True
        if self.get_width() < self.WIDTH_ALL_THREE:
            self._vars_shown = False
            self._vars_overlay_requested = False
        if stack is not None:
            if self.overlay_split_view.get_sidebar() is not stack:
                self.overlay_split_view.set_sidebar(stack)
            stack.set_visible_child_name("browser")
        self._apply_panel_layout("toggle")
        self._schedule_view_tutorial("browser")
        return

    def _show_panel(self, name):
        """Put one of the panels in the slot on the right and show it."""
        stack = getattr(self, "sidebar_stack", None)
        if stack is None:
            return
        if self.overlay_split_view.get_sidebar() is not stack:
            # The slot was emptied when the browser was detached.
            self.overlay_split_view.set_sidebar(stack)
        # When opening the browser and only two panels can be shown, the
        # variables panel must close so the browser can take its place.
        if name == "browser":
            seed = getattr(self, "_seed_browser_tab", None)
            if callable(seed):
                seed()
            if self.get_width() < self.WIDTH_ALL_THREE:
                self._vars_shown = False
                self._vars_overlay_requested = False
        stack.set_visible_child_name(name)
        self._browser_shown = True
        self._apply_panel_layout("toggle")
        if name == "browser":
            self._schedule_view_tutorial("browser")
