# -*- coding: utf-8 -*-
"""GNOME Settings-style application settings window."""

import copy
import weakref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw

from webstudio.browser.ui.profile_manager import ProfileManagerDialog
from webstudio.projects.ui.manager import ProjectsDialog
from webstudio.settings.ui.forms.ai_provider import AISettingsDialog
from webstudio.settings.ui.forms.browser_profile import WebDriverConfigDialog
from webstudio.settings.ui.pages.about import AboutPage
from webstudio.settings.ui.pages.shortcuts import KeyboardShortcutsDialog
from webstudio.settings.ui.pages.subflows import SubflowsPage
from webstudio.ui.a11y import describe_icon_controls


class SettingsWindow(Adw.Window):
    """A GNOME Settings-style window: sidebar on the left, page on the right.

    Each sidebar entry mirrors a header-menu item and shows the *same* content
    the corresponding dialog would show, by reusing that dialog's page builder
    rather than duplicating the widgets.  Pages are built on first use and the
    settings window does not keep a registry of dialog instances alive.
    """

    # (id, sidebar title, subtitle, icon name)
    DESTINATIONS = [
        ("project_manager", "Project Manager", "Create, import and open projects",
         "folder-symbolic"),
        ("project_settings", "Project Settings", "Settings for the open project",
         "document-properties-symbolic"),
        ("subflows", "Subflows", "Project files reused as subflows by every project",
         "view-list-symbolic"),
        ("profile_manager", "Profile Manager", "Imported browser profiles",
         "avatar-default-symbolic"),
        ("preferences", "Preferences",
         "Execution, variables and debugging defaults",
         "preferences-system-symbolic"),
        ("ai_settings", "AI Settings", "Provider, model and request options",
         "chat-message-new-symbolic"),
        ("shortcuts", "Keyboard Shortcuts", "Keys for common actions",
         "input-keyboard-symbolic"),
        ("about", "About", "Version and application information",
         "help-about-symbolic"),
    ]

    def __init__(self, parent, initial="project_manager"):
        super().__init__(transient_for=parent, modal=False)
        self.parent_window = parent
        self.set_default_size(940, 680)
        self.set_title("Settings")
        self._pages = {}
        self._rows = {}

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
        self.set_content(split)

        self._setup_convergence()
        self.select(initial)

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
        self.back_btn = Gtk.Button(icon_name="go-previous-symbolic")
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

        row = self._rows[dest_id]
        self.sidebar_list.select_row(row)
        self.window_title.set_title(row.get_title())
        self.window_title.set_subtitle("")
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
        self.window_title.set_title(row.get_title())
        self.window_title.set_subtitle("")
        self.content_stack.set_visible_child_name(dest_id)
        # Collapsed, selecting a row on the overlay list should reveal the pane.
        if self.split_view.get_collapsed():
            self.split_view.set_show_content(True)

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
        status.set_icon_name("dialog-error-symbolic")
        status.set_title("Unavailable")
        status.set_description(message)
        return self._wrap(status)

    def _dest_project_manager(self):
        dlg = ProjectsDialog(self.parent_window, on_project_opened=self.close)
        return self._wrap(dlg.build_page(), dlg.build_bottom_bar())

    def _dest_profile_manager(self):
        dlg = ProfileManagerDialog(self.parent_window)
        dlg.set_transient_for(self)
        return self._wrap(dlg.build_page(), dlg.build_bottom_bar())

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
        return self._wrap(dlg.build_page())

    def _dest_subflows(self):
        page = SubflowsPage(self.parent_window, self)
        self._subflows_page = page
        return self._wrap(page.build_page(), page.build_bottom_bar())

    def refresh_subflows(self):
        """Redraw the subflow page after a command changed the list."""
        page = getattr(self, "_subflows_page", None)
        if page is not None:
            page.refresh()

    def _dest_project_settings(self):
        win = self.parent_window
        proj_name = win.project_name()
        dlg = WebDriverConfigDialog(
            parent=win,
            # A copy: the dialog must not change the live project until its
            # command has gone through the command engine.
            config_dict=copy.deepcopy(win.webdriver_config),
            on_saved=win.on_project_settings_saved,
            mode=WebDriverConfigDialog.MODE_PROJECT,
            project_name=proj_name,
            project_locked=win.edits_locked(),
            on_lock_toggle=lambda button: win.on_toggle_project_lock_clicked(
                button, use_command=True),
            title=f"Project Settings — {proj_name}",
        )
        # The page holds the form alive through its signal handlers; keeping a
        # weak reference here lets the lock button update the switch without
        # pinning a whole dialog window after the page is gone.
        win._project_settings_ref = weakref.ref(dlg)
        return self._wrap(dlg.build_page())

    def refresh_project_settings(self):
        """Rebuild the Project Settings page (e.g. after a rename)."""
        old = self._pages.pop("project_settings", None)
        if old is not None:
            self.content_stack.remove(old)
        if self.content_stack.get_visible_child_name() == "project_settings":
            self.select("project_settings")
