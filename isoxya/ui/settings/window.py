# -*- coding: utf-8 -*-
"""GNOME Settings-style application settings window."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw

from isoxya.ui.browser.profile_manager import ProfileManagerDialog
from isoxya.ui.settings.forms.ai_provider import AISettingsDialog
from isoxya.ui.settings.forms.browser_profile import WebDriverConfigDialog
from isoxya.settings.destinations import (
    DEFAULT_DESTINATION as _DEFAULT_DESTINATION,
    DESTINATIONS as _SETTINGS_DESTINATIONS,
)
from isoxya.ui.settings.pages.about import AboutPage
from isoxya.ui.settings.pages.recorder import RecorderPage
from isoxya.ui.settings.pages.shortcuts import KeyboardShortcutsDialog
from isoxya.ui.key_handling import ShortcutController, close_on_escape
from isoxya.ui.settings.pages.extensions import ExtensionsPage
from isoxya.ui.a11y import describe_icon_controls

from isoxya.ui.icons import Icon


class SettingsWindow(Adw.Window):
    """A GNOME Settings-style window: sidebar on the left, page on the right.

    Each sidebar entry is an application settings area and reuses that
    dialog's page builder rather than duplicating the widgets.  Pages are built
    on first use; the AI page keeps its builder alive only so a key typed just
    before closing can be flushed to the keyring.
    """

    # (id, sidebar title, subtitle, icon name)
    DESTINATIONS = list(_SETTINGS_DESTINATIONS)

    def __init__(self, parent, initial=_DEFAULT_DESTINATION):
        # Settings is an independent top-level window: it can go behind the
        # editor, on another workspace, or on another monitor.  It still
        # belongs to the editor's lifecycle, so it closes with that window.
        super().__init__()
        self.parent_window = parent
        self._isoxya_editor_owned = parent
        if parent is not None:
            application = getattr(parent, "get_application", lambda: None)()
            if application is not None:
                try:
                    self.set_application(application)
                except Exception:
                    pass
            try:
                self.set_destroy_with_parent(True)
            except Exception:
                pass
        self.set_default_size(940, 680)
        self.set_title("Settings")
        self._pages = {}
        self._rows = {}
        self._current_dest = initial

        # GNOME Settings has no title bar: just a sidebar on the left and the
        # selected pane on the right, each with its own inline heading.
        split = Adw.NavigationSplitView()
        split.set_min_sidebar_width(230)
        split.set_max_sidebar_width(300)
        # show-content decides both which pane is on screen and which header
        # bar owns the window controls, so it is part of the split view's
        # identity here, not a late adjustment.
        split.set_show_content(False)
        self.split_view = split

        split.set_sidebar(self._build_sidebar())
        split.set_content(self._build_content())
        # The tour dims the sidebar and content together.
        self.root_overlay = Gtk.Overlay()
        self.root_overlay.set_child(split)
        self.set_content(self.root_overlay)

        self._setup_convergence()
        self.select(initial)

        # Esc leaves Settings, unless a tutorial is showing: that Esc skips it.
        close_on_escape(
            self, guard=lambda: getattr(self, "_interface_tour", None) is None)
        # The key that opens Settings closes it again, and F1 goes to the
        # page where the shortcuts can be changed.
        self.shortcut_controller = ShortcutController(self, {
            "open_settings": lambda window: window.close(),
            "show_shortcuts": lambda window: window.select("shortcuts"),
        })

    # -- convergence ----------------------------------------------------------- #
    # Width (px) below which the two panes stop sharing the window.  Sized from
    # the panes themselves: the sidebar wants up to 300 px and a settings page
    # needs roughly 400 px to stay usable, so below this the sidebar overlays.
    CONVERGENCE_BREAKPOINT = 700

    def _setup_convergence(self):
        """Overlay the sidebar on a narrow window instead of squeezing the pane.

        Side by side, a narrow window leaves the settings page an unusable
        sliver beside the list.  Collapsing turns the sidebar into the whole
        window, exactly like GNOME Settings on a phone.
        """
        try:
            condition = Adw.BreakpointCondition.parse(
                f"max-width: {self.CONVERGENCE_BREAKPOINT}px"
            )
            breakpoint = Adw.Breakpoint.new(condition)
            breakpoint.add_setter(self.split_view, "collapsed", True)
            self.add_breakpoint(breakpoint)
        except Exception as exc:
            # Convergence is a nicety: never let it stop the window from opening.
            print(f"Could not install the settings convergence breakpoint: {exc}")
            return

        self.split_view.connect("notify::collapsed", self._on_collapsed_changed)
        # show-content flips whenever a destination is chosen or backed out of,
        # and both the duplicate-back-button and window-control decisions hang
        # off it, so watch it too.
        self.split_view.connect("notify::show-content", lambda *_: self._sync_back_button())
        self._sync_back_button()

    def _on_collapsed_changed(self, split_view, _pspec):
        """Return to the list when the window widens back out.

        Collapsed, the content replaces the list, so widening should leave the
        list showing again rather than a pane with no visible way back.
        """
        if not split_view.get_collapsed():
            split_view.set_show_content(False)
        self._sync_back_button()

    def _sync_back_button(self):
        """Keep a single back button, and always offer a way to close.

        Collapsed, ``Adw.NavigationSplitView`` already draws its own back
        button over the content pane, so packing a second one there would show
        two identical arrows -- ours is only for the case libadwaita leaves
        bare, and is removed the moment theirs appears.  Widened back out there
        is no back step at all, so neither is shown.
        """
        button = getattr(self, "back_btn", None)
        split = getattr(self, "split_view", None)
        if button is None or split is None:
            return
        collapsed = bool(split.get_collapsed())
        # libadwaita shows its own back button when collapsed *and* the content
        # pane is up, which is exactly when ours would be a duplicate.
        libadwaita_has_one = collapsed and bool(split.get_show_content())
        button.set_visible(collapsed and not libadwaita_has_one)
        self._sync_sidebar_title_buttons()

    def _sync_sidebar_title_buttons(self):
        """Draw the close button on whichever header bar is currently on screen.

        Only one pane is visible at a time when collapsed, so the sidebar
        header owns the window controls exactly when the sidebar is showing.
        Side by side the content pane owns them, as it always did.
        """
        header = getattr(self, "sidebar_header", None)
        split = getattr(self, "split_view", None)
        if header is None or split is None:
            return
        sidebar_is_showing = not (
            split.get_collapsed() and split.get_show_content()
        )
        header.set_show_end_title_buttons(sidebar_is_showing)

    # -- layout ---------------------------------------------------------------- #
    def _build_sidebar(self):
        nav_page = Adw.NavigationPage()
        nav_page.set_title("Settings")

        toolbar = Adw.ToolbarView()
        self.sidebar_header = Adw.HeaderBar()
        # No start buttons (no back target), but the close button must live
        # here as well as on the content pane: while collapsed with no
        # destination chosen this pane is the whole window, so it is the only
        # title bar on screen and hiding the controls would leave no way out.
        self.sidebar_header.set_show_start_title_buttons(False)
        self.sidebar_header.set_show_end_title_buttons(True)
        self.sidebar_header.set_title_widget(
            Adw.WindowTitle(title="Settings", subtitle="")
        )
        self._sync_sidebar_title_buttons()
        toolbar.add_top_bar(self.sidebar_header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        # A search field, like GNOME Settings, to filter the sidebar entries.
        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Search")
        self.search_entry.set_margin_top(6)
        self.search_entry.set_margin_bottom(6)
        self.search_entry.set_margin_start(12)
        self.search_entry.set_margin_end(12)
        self.search_entry.connect("search-changed", self._on_search_changed)
        body.append(self.search_entry)

        self.sidebar_list = Gtk.ListBox()
        self.sidebar_list.add_css_class("navigation-sidebar")
        self.sidebar_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.sidebar_list.set_filter_func(self._sidebar_filter)
        self.sidebar_list.connect("row-selected", self._on_row_selected)

        for dest_id, title, subtitle, icon in self.DESTINATIONS:
            row = Adw.ActionRow()
            row.set_title(title)
            # The description lives in a tooltip, keeping the sidebar compact
            # and the header free of a subtitle line.
            row.set_tooltip_text(subtitle)
            row.set_activatable(True)
            icon_widget = Gtk.Image.new_from_icon_name(icon)
            row.add_prefix(icon_widget)
            row._dest_id = dest_id
            self._rows[dest_id] = row
            self.sidebar_list.append(row)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_vexpand(True)
        scrolled.set_child(self.sidebar_list)
        body.append(scrolled)

        toolbar.set_content(body)
        nav_page.set_child(toolbar)
        return nav_page

    def _build_content(self):
        self.content_stack = Gtk.Stack()
        self.content_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)

        toolbar = Adw.ToolbarView()
        self.content_header = Adw.HeaderBar()
        # The window's only title bar, so keep the window controls here.
        self.content_header.set_show_start_title_buttons(False)
        self.content_header.set_show_end_title_buttons(True)

        # While the sidebar overlays, this is the way back to the destination
        # list.  Hidden side by side, where the list is always on screen.
        self.back_btn = Gtk.Button(icon_name=Icon.BACK)
        self.back_btn.set_tooltip_text("Back to Settings")
        self.back_btn.add_css_class("flat")
        self.back_btn.connect(
            "clicked", lambda *_: self.split_view.set_show_content(False)
        )
        self.back_btn.set_visible(False)
        self.content_header.pack_start(self.back_btn)

        self.window_title = Adw.WindowTitle(title="Settings", subtitle="")
        self.content_header.set_title_widget(self.window_title)
        toolbar.add_top_bar(self.content_header)
        toolbar.set_content(self.content_stack)

        nav_page = Adw.NavigationPage()
        nav_page.set_title("Settings")
        nav_page.set_child(toolbar)
        return nav_page

    def _on_search_changed(self, entry):
        self.sidebar_list.invalidate_filter()

    def _sidebar_filter(self, row):
        text = getattr(self, "search_entry", None)
        query = (text.get_text() if text is not None else "").strip().lower()
        if not query:
            return True
        # Subtitles now live in tooltips, so search those too.
        haystack = "%s %s" % (row.get_title() or "",
                              row.get_tooltip_text() or "")
        return query in haystack.lower()

    # -- navigation ------------------------------------------------------------ #
    def select(self, dest_id):
        """Show ``dest_id`` in the content pane, building it on first use."""
        if dest_id not in self._rows:
            dest_id = self.DESTINATIONS[0][0]

        page = self._pages.get(dest_id)
        if page is None:
            page = self._build_destination(dest_id)
            self._pages[dest_id] = page
            self.content_stack.add_named(page, dest_id)
            # Pages are built on first use, after the window was shown.
            describe_icon_controls(page)

        self._current_dest = dest_id
        row = self._rows[dest_id]
        self.sidebar_list.select_row(row)
        self._sync_header_title(row.get_title(), page)
        self.content_stack.set_visible_child_name(dest_id)
        # Collapsed, the sidebar overlays the pane, so choosing a destination
        # has to move the content into view.
        if self.split_view.get_collapsed():
            self.split_view.set_show_content(True)
        return page

    def _on_row_selected(self, _listbox, row):
        if row is None:
            return
        dest_id = getattr(row, "_dest_id", None)
        if dest_id is None:
            return
        page = self._pages.get(dest_id)
        if page is None:
            self.select(dest_id)
            return
        self._current_dest = dest_id
        self._sync_header_title(row.get_title(), page)
        self.content_stack.set_visible_child_name(dest_id)
        # Collapsed, selecting a row on the overlay list should reveal the pane.
        if self.split_view.get_collapsed():
            self.split_view.set_show_content(True)

    def discard_pending_api_key(self):
        """Drop an unflushed AI key before settings are reset."""
        dialog = getattr(self, "_ai_settings_dialog", None)
        if dialog is None:
            return
        discard = getattr(dialog, "_discard_api_key_changes", None)
        if callable(discard):
            discard()

    def reload_pages(self):
        """Rebuild every page after application settings changed beneath it."""
        current = getattr(self, "_current_dest", self.DESTINATIONS[0][0])
        self.discard_pending_api_key()
        dialog = getattr(self, "_ai_settings_dialog", None)
        self._ai_settings_dialog = None
        if dialog is not None:
            try:
                dialog.destroy()
            except Exception as exc:
                print(f"Could not close the AI settings page: {exc}")
        for page in list(self._pages.values()):
            self.content_stack.remove(page)
        self._pages.clear()
        self._extensions_page = None
        self.select(current)
        return False

    def _sync_header_title(self, title, page):
        """Use a page's own switcher in the header bar when it has one."""
        self.window_title.set_title(title)
        self.window_title.set_subtitle("")
        widget = getattr(page, "header_widget", None)
        if widget is None:
            widget = self.window_title
        if self.content_header.get_title_widget() is not widget:
            self.content_header.set_title_widget(widget)

    # -- destination builders --------------------------------------------------- #
    def _build_destination(self, dest_id):
        """Wrap the matching dialog's page in a toolbar view."""
        builder = getattr(self, f"_dest_{dest_id}", None)
        if builder is None:
            return self._error_page("This section is unavailable.")
        return builder()

    def _wrap(self, page, bottom_bar=None):
        # The source dialog already put the page inside its own window; detach
        # it so this ToolbarView can adopt it (GTK widgets have one parent).
        parent = page.get_parent()
        if parent is not None:
            if isinstance(parent, Adw.ToolbarView):
                parent.set_content(None)
            elif isinstance(parent, Gtk.ScrolledWindow):
                parent.set_child(None)
            else:
                parent.remove(page)

        box = Adw.ToolbarView()
        box.set_content(page)
        if bottom_bar is not None:
            bar_parent = bottom_bar.get_parent()
            if bar_parent is not None:
                bar_parent.remove(bottom_bar)
            box.add_bottom_bar(bottom_bar)
        return box

    def _error_page(self, message):
        status = Adw.StatusPage()
        status.set_icon_name(Icon.FAILURE)
        status.set_title("Unavailable")
        status.set_description(message)
        return self._wrap(status)

    def _dest_profile_manager(self):
        dlg = ProfileManagerDialog(self.parent_window)
        dlg.set_transient_for(self)
        return self._wrap(dlg.build_page(), dlg.build_bottom_bar())

    def _dest_recorder(self):
        page = RecorderPage(self.parent_window, self)
        return self._wrap(page.build_page(), page.build_bottom_bar())

    def _dest_shortcuts(self):
        dlg = KeyboardShortcutsDialog(self.parent_window)
        return self._wrap(dlg.build_page())

    def _dest_about(self):
        return self._wrap(AboutPage(self).build_page())

    def _dest_preferences(self):
        win = self.parent_window
        dlg = WebDriverConfigDialog(
            parent=win,
            config_dict=win.default_webdriver_config,
            on_saved=win.on_app_settings_saved,
            on_reset=win.reset_app_data,
            on_reset_settings=win.reset_app_settings,
            mode=WebDriverConfigDialog.MODE_APP,
            title="Preferences",
            ui_config=win.ui_preferences,
            on_ui_saved=win.on_ui_preferences_saved,
        )
        return self._wrap(dlg.build_page())

    def _dest_ai_settings(self):
        win = self.parent_window
        dlg = AISettingsDialog(
            parent=win,
            config_dict=win.ai_config,
            on_saved=win.on_ai_settings_saved,
            host=self,
        )
        # Keep the builder alive so a key typed just before closing is flushed
        # even when the entry never emitted its "apply" signal.
        self._ai_settings_dialog = dlg
        self.connect("destroy", lambda *_: dlg._flush_api_key())
        return self._wrap(dlg.build_page())

    def _dest_extensions(self):
        page = ExtensionsPage(self.parent_window, self)
        self._extensions_page = page
        wrapped = self._wrap(page.build_page(), page.build_bottom_bar())
        wrapped.header_widget = page.header_widget
        return wrapped
