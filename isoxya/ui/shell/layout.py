# -*- coding: utf-8 -*-
"""Where the three workspace panels go for the current window width."""

from gi.repository import GLib


class WindowLayoutMixin:
    WIDTH_ACTIONS_AND_VARS = 790        # 470 + 320
    WIDTH_ACTIONS_AND_BROWSER = 990      # 470 + 520
    WIDTH_ALL_THREE = 1310               # 470 + 320 + 520

    # The browser panel is a full workspace: when it overlays, it takes the
    # whole window so the actions editor is fully replaced rather than left as
    # a sliver beside it.  An upper bound, not a requested width.
    OVERLAY_FULL_WIDTH = 2000

    # The variables list only ever needs its own narrow column.  When it
    # overlays it keeps that width, so it covers just the part of the actions
    # it needs to and the rest of the editor stays visible and usable.
    VAR_SIDEBAR_MIN_WIDTH = 320
    VAR_SIDEBAR_MAX_WIDTH = 320

    BROWSER_SIDEBAR_MIN_WIDTH = 520
    BROWSER_SIDEBAR_MAX_WIDTH = 1100
    ACTIONS_MIN_WIDTH = 470

    def _setup_panel_layout(self, main_split_view):
        """Wire up the signals the panel layout listens to.

        The layout is re-decided whenever the window is resized, whenever a
        panel is toggled, and whenever libadwaita changes a panel's
        visibility by itself -- clicking outside an overlay dismisses it.
        """
        # `notify::width` never fires on a Gtk.Window being resized, so the
        # width comes from `default-width`, which does notify -- though it
        # reports the *previous* width, so the decision is deferred to an
        # idle callback where the new allocation is already in place.
        self.connect("notify::default-width", self._on_window_width_changed)
        for split in (main_split_view, self.overlay_split_view):
            split.connect("notify::show-sidebar", self._on_panel_visibility_changed)

    def _on_window_width_changed(self, *_args):
        """Re-decide the panel layout once the new size has been allocated."""
        GLib.idle_add(self._apply_panel_layout, "resize")

    def _on_panel_visibility_changed(self, split, pspec):
        """Follow a panel whose visibility libadwaita changed on its own.

        Clicking outside an overlay dismisses it, so what the split view says
        is the truth about what is on screen.
        """
        if self._applying_panel_layout:
            return
        if split is getattr(self, "main_split_view", None):
            self._vars_shown = bool(split.get_show_sidebar())
        elif split is getattr(self, "overlay_split_view", None):
            self._browser_shown = bool(split.get_show_sidebar())
        self._apply_panel_layout("sync")

    def _apply_panel_layout(self, reason="sync"):
        """Place the two side panels for the width the window has right now.

        This is the only place that decides how the panels are arranged.  It
        is driven by two things: what the user asked for (which panels are
        open) and how much room the window has.

        * The **browser panel** sits beside the actions while there is room
          for both.  Below that it takes the window over and replaces the
          actions editor, since a sliver of editor beside a browser is
          useless to both.  A resize never closes it -- it only moves it, so
          a browser that was opened stays open when the window grows.
        * The **variables list** sits beside the actions while there is room
          for both, and only while the browser is not there as well.  With
          the browser open the list has to overlay the actions, and the user
          has to ask for that: opening the browser closes the list, and the
          list only comes back -- as an overlay -- when its own button is
          pressed again.  A resize that leaves the list without room hides it
          as well.
        """
        split = getattr(self, "main_split_view", None)
        browser_split = getattr(self, "overlay_split_view", None)
        if split is None or browser_split is None:
            return
        if self._applying_panel_layout:
            return
        self._applying_panel_layout = True
        try:
            self._place_panels(reason, split, browser_split)
        finally:
            self._applying_panel_layout = False

    def _place_panels(self, reason, split, browser_split):
        """Work out where each panel goes and put it there."""
        width = self.get_width()
        if width <= 0:
            return

        browser_shown = self._browser_shown
        vars_shown = self._vars_shown

        # The browser covers the actions when it cannot sit beside them.
        browser_beside = width >= self.WIDTH_ACTIONS_AND_BROWSER
        browser_overlays = browser_shown and not browser_beside

        # The variables list needs the actions to itself: it sits beside them
        # only while the browser is not taking that space as well.
        vars_beside = width >= self.WIDTH_ACTIONS_AND_VARS
        if browser_shown and browser_beside:
            vars_beside = width >= self.WIDTH_ALL_THREE

        # A resize that leaves the variables list without room hides it, so it
        # only comes back -- as an overlay -- when it is opened again.
        if reason == "resize" and vars_shown and not vars_beside:
            vars_shown = False

        # With the browser open only two panels fit side by side, so the
        # variables list closes and the browser takes its place.  The list
        # comes back as an overlay only when the user asks for it again.
        if browser_shown and browser_beside and not vars_beside \
                and not self._vars_overlay_requested:
            vars_shown = False

        # The browser has taken the whole window: the variables list would be
        # hidden behind it, so it steps aside.
        if browser_overlays and vars_shown:
            vars_shown = False

        if not vars_shown:
            self._vars_overlay_requested = False

        self._browser_shown = browser_shown
        self._vars_shown = vars_shown

        self._set_split_state(browser_split, browser_shown, browser_overlays)
        self._set_split_state(split, vars_shown, vars_shown and not vars_beside)

        self._sync_sidebar_back_buttons()

    def _set_split_state(self, split, shown, overlays):
        """Put a split view into the state the layout decided on.

        `collapsed` says how the panel is placed -- beside the content or on
        top of it -- and `show-sidebar` says whether it is there at all.

        Order matters: hiding an overlay must only hide the sidebar.  Leaving
        the collapsed state while hiding can briefly make the window fit a
        side-by-side panel at the narrow width, which forces the window wider
        and leaves it that way after the overlay is gone.  The layout is
        corrected on the next show instead, before the sidebar becomes
        visible.
        """
        show_sidebar = bool(shown)
        collapse = bool(overlays)
        if not show_sidebar:
            if bool(split.get_show_sidebar()):
                split.set_show_sidebar(False)
            return
        if bool(split.get_collapsed()) != collapse:
            split.set_collapsed(collapse)
        if not bool(split.get_show_sidebar()):
            split.set_show_sidebar(True)

    def _apply_panel_overlay_geometry(self):
        """Give each panel the width that suits its role in the current layout.

        Overlaying, the browser panel expands to the full window so it
        *replaces* the actions editor, while the variables list keeps its narrow
        width so it only covers the part of the editor it sits over.  Side by
        side, both keep their normal limits again.

        The browser also drops its minimum width while it overlays: it covers
        the actions rather than sitting beside them, so it has no business
        holding the window open at its own minimum.
        """
        browser = getattr(self, "overlay_split_view", None)
        if browser is not None:
            overlay = browser.get_collapsed()
            shown = browser.get_show_sidebar()
            if shown and not overlay:
                # Side by side: the browser needs its own width.
                browser.set_min_sidebar_width(self.BROWSER_SIDEBAR_MIN_WIDTH)
                browser.set_max_sidebar_width(float(self.BROWSER_SIDEBAR_MAX_WIDTH))
            else:
                # Overlaying or hidden: the panel covers the actions instead of
                # sitting beside them, so it has no business holding the
                # window open at its own minimum.
                browser.set_min_sidebar_width(0)
                browser.set_max_sidebar_width(float(
                    self.OVERLAY_FULL_WIDTH if overlay
                    else self.BROWSER_SIDEBAR_MAX_WIDTH))

        # The variables list is a narrow column either way: side by side it
        # takes its own width, and as an overlay it covers just that much of
        # the actions.  While overlaying or hidden it drops its minimum width:
        # a collapsed sidebar must never force the window to stay wide enough
        # for the editor and the variables list side by side.
        vars_split = getattr(self, "main_split_view", None)
        if vars_split is not None:
            overlay = vars_split.get_collapsed()
            shown = vars_split.get_show_sidebar()
            if shown and not overlay:
                vars_split.set_min_sidebar_width(
                    self.VAR_SIDEBAR_MIN_WIDTH)
            else:
                vars_split.set_min_sidebar_width(0)
            vars_split.set_max_sidebar_width(
                float(self.VAR_SIDEBAR_MAX_WIDTH))

    def _sync_sidebar_back_buttons(self):
        """Re-apply the per-panel overlay geometry and each panel-exit button.

        Both panels get the shaded exit button while they overlay the editor,
        and lose it again side by side, where the toolbar toggle already
        dismisses them and the header should stay uncluttered.
        """
        self._apply_panel_overlay_geometry()
        apply_browser_width = getattr(
            self, "_apply_browser_sidebar_width", None)
        if callable(apply_browser_width):
            apply_browser_width()
        for split, button in (
            (getattr(self, "overlay_split_view", None),
             getattr(self, "browser_sidebar_back_btn", None)),
            (getattr(self, "main_split_view", None),
             getattr(self, "var_sidebar_back_btn", None)),
        ):
            if split is not None and button is not None:
                button.set_visible(bool(split.get_collapsed()))
        sync_resize_handle = getattr(
            self, "_sync_browser_sidebar_resize_handle", None)
        if callable(sync_resize_handle):
            sync_resize_handle()
