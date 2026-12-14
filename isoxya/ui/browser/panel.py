# -*- coding: utf-8 -*-
"""The browser panel: its toolbar, address bar, profile switcher and log."""

from gi.repository import Gtk, Adw

from isoxya.app.helpers import command_timestamp

from isoxya.ui.browser.embedded import create_browser_sidebar_widget
from isoxya.ui.browser.sidebar_geometry import (
    browser_sidebar_fraction, browser_sidebar_max_width,
    clamp_browser_sidebar_width,
)
from isoxya.ui.shell.bottom_console import (
    BottomConsoleRow, scroll_console_to_bottom,
)
from isoxya.ui.shell.errors import report_status_error

from isoxya.ui.icons import Icon


class BrowserPanelMixin:
    def setup_browser_sidebar(self):
        self.sidebar_toolbar = Adw.ToolbarView()
        self.sidebar_header = Adw.HeaderBar()

        # When the panel overlays the actions it replaces the editor, so it
        # needs its own way back.  Deliberately NOT a back arrow: the browser
        # toolbar already has web back/forward buttons pointing the same way,
        # and a second identical glyph would read as the same control.  An undo
        # arrow reads as "return to the previous view" without echoing web
        # navigation, and the shaded pill marks it as the panel-level action.
        #
        # Built before `populate_browser_header` because that is what packs it,
        # immediately left of the profile avatar.
        self.browser_sidebar_back_btn = Gtk.Button(icon_name=Icon.BACK)
        self.browser_sidebar_back_btn.set_tooltip_text("Return to the Actions Editor")
        self.browser_sidebar_back_btn.add_css_class("panel-exit")
        self.browser_sidebar_back_btn.connect(
            "clicked", self.on_browser_sidebar_back_clicked
        )
        self.browser_sidebar_back_btn.set_visible(False)

        # Navigation (back / forward / address bar) and the browser actions live
        # in the panel header bar; the tabbed browser itself sits below it.
        self.populate_browser_header(self.sidebar_header)
        self.sidebar_toolbar.add_top_bar(self.sidebar_header)

        self.browser_content_widget = create_browser_sidebar_widget(self)
        self.sidebar_toolbar.set_content(self.browser_content_widget)

        # The browser keeps a pixel width for this session.  Dragging only
        # moves a guide line; release commits the width through
        # OverlaySplitView's width fraction, leaving the layout to decide
        # side-by-side versus overlay from the window width.
        self._browser_sidebar_width = float(
            self.BROWSER_SIDEBAR_MIN_WIDTH)
        self._browser_sidebar_resize_start_width = None
        self._browser_sidebar_resize_max_width = None
        self._browser_sidebar_preview_x = None

        self.browser_resize_handle = Gtk.Box()
        self.browser_resize_handle.add_css_class("browser-resize-handle")
        self.browser_resize_handle.set_size_request(6, -1)
        self.browser_resize_handle.set_halign(Gtk.Align.START)
        self.browser_resize_handle.set_valign(Gtk.Align.FILL)
        self.browser_resize_handle.set_can_target(True)
        self.browser_resize_handle.set_cursor_from_name("col-resize")
        self.browser_resize_handle.set_tooltip_text(
            "Drag to resize the Browser Panel")
        self.browser_resize_handle.set_visible(False)

        self.browser_resize_drag = Gtk.GestureDrag()
        self.browser_resize_drag.set_button(1)
        self.browser_resize_drag.set_propagation_phase(
            Gtk.PropagationPhase.CAPTURE)
        self.browser_resize_drag.connect(
            "drag-begin", self._on_browser_sidebar_resize_begin)
        self.browser_resize_drag.connect(
            "drag-update", self._on_browser_sidebar_resize_update)
        self.browser_resize_drag.connect(
            "drag-end", self._on_browser_sidebar_resize_end)
        self.browser_resize_drag.connect(
            "cancel", self._on_browser_sidebar_resize_cancel)
        self.browser_resize_handle.add_controller(self.browser_resize_drag)

        # A full-window guide line tracks the pointer without resizing the
        # web view on every motion event.  The width is committed on release.
        self.browser_resize_preview = Gtk.DrawingArea()
        self.browser_resize_preview.add_css_class("browser-resize-preview")
        self.browser_resize_preview.set_hexpand(True)
        self.browser_resize_preview.set_vexpand(True)
        self.browser_resize_preview.set_halign(Gtk.Align.FILL)
        self.browser_resize_preview.set_valign(Gtk.Align.FILL)
        self.browser_resize_preview.set_can_target(False)
        self.browser_resize_preview.set_draw_func(
            self._draw_browser_resize_preview)
        self.browser_resize_preview.set_visible(False)
        window_overlay = getattr(self, "window_overlay", None)
        if window_overlay is not None:
            window_overlay.add_overlay(self.browser_resize_preview)

        # The handle sits over the sidebar's leading edge.  Keeping it inside
        # the attached stack means it disappears with the panel when detached.
        self.browser_sidebar_overlay = Gtk.Overlay()
        self.browser_sidebar_overlay.set_hexpand(True)
        self.browser_sidebar_overlay.set_vexpand(True)
        self.browser_sidebar_overlay.set_child(self.sidebar_toolbar)
        self.browser_sidebar_overlay.add_overlay(self.browser_resize_handle)

        # The embedded browser panel lives in the right slot.
        self.sidebar_stack = Gtk.Stack()
        self.sidebar_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.sidebar_stack.set_transition_duration(150)
        self.sidebar_stack.add_named(self.browser_sidebar_overlay, "browser")
        self.overlay_split_view.set_sidebar(self.sidebar_stack)

    def _browser_content_min_width(self):
        """Keep the actions editor and variables list out of the drag range."""
        main = getattr(self, "main_split_view", None)
        minimum = 0.0
        if main is not None:
            try:
                minimum = float(main.measure(
                    Gtk.Orientation.HORIZONTAL, -1)[0])
            except Exception:
                minimum = 0.0
        return max(float(self.ACTIONS_MIN_WIDTH), minimum)

    def _apply_browser_sidebar_width(self):
        """Reapply the remembered pixel width for the current window width."""
        split = getattr(self, "overlay_split_view", None)
        if split is None:
            return
        width = split.get_width()
        if width <= 0:
            width = self.get_width()
        if width <= 0:
            return
        target = getattr(
            self, "_browser_sidebar_width", self.BROWSER_SIDEBAR_MIN_WIDTH)
        split.set_sidebar_width_fraction(
            browser_sidebar_fraction(target, width))

    def _sync_browser_sidebar_resize_handle(self):
        """Only show the handle where there is an actual vertical seam."""
        split = getattr(self, "overlay_split_view", None)
        handle = getattr(self, "browser_resize_handle", None)
        if split is None or handle is None:
            return
        handle.set_visible(
            bool(split.get_show_sidebar())
            and not bool(split.get_collapsed()))

    def _draw_browser_resize_preview(self, area, cr, width, height):
        x = getattr(self, "_browser_sidebar_preview_x", None)
        if x is None:
            return
        try:
            color = area.get_color()
        except Exception:
            from gi.repository import Gdk
            color = Gdk.RGBA()
            color.parse("#3584e4")
        cr.set_source_rgba(
            float(color.red), float(color.green), float(color.blue), 0.9)
        line = max(0.0, min(float(width) - 2.0, float(x)))
        cr.rectangle(line, 0.0, 2.0, float(height))
        cr.fill()

    def _show_browser_resize_preview(self, x):
        x = float(round(float(x)))
        preview = getattr(self, "browser_resize_preview", None)
        already_visible = bool(
            preview is not None and preview.get_visible())
        if already_visible and self._browser_sidebar_preview_x == x:
            return
        self._browser_sidebar_preview_x = x
        if preview is None:
            return
        if not already_visible:
            preview.set_visible(True)
        preview.queue_draw()

    def _browser_sidebar_resize_target(self, offset_x):
        start_width = getattr(
            self, "_browser_sidebar_resize_start_width", None)
        max_width = getattr(self, "_browser_sidebar_resize_max_width", None)
        split = getattr(self, "overlay_split_view", None)
        if start_width is None or max_width is None or split is None:
            return None
        width = split.get_width()
        if width <= 0:
            width = self.get_width()
        if width <= 0:
            return None
        target = clamp_browser_sidebar_width(
            start_width - offset_x, max_width, self.BROWSER_SIDEBAR_MIN_WIDTH)
        return target, float(width) - float(target)

    def _finish_browser_sidebar_resize(self):
        self._browser_sidebar_resize_start_width = None
        self._browser_sidebar_resize_max_width = None
        self._browser_sidebar_preview_x = None
        preview = getattr(self, "browser_resize_preview", None)
        if preview is not None:
            preview.set_visible(False)

    def _on_browser_sidebar_resize_begin(self, gesture, start_x, start_y):
        split = getattr(self, "overlay_split_view", None)
        stack = getattr(self, "sidebar_stack", None)
        if (split is None or stack is None or split.get_collapsed()
                or not split.get_show_sidebar()):
            self._browser_sidebar_resize_start_width = None
            return
        width = split.get_width()
        if width <= 0:
            width = self.get_width()
        if width <= 0:
            self._browser_sidebar_resize_start_width = None
            return
        start_width = stack.get_width()
        if start_width <= 0:
            start_width = getattr(
                self, "_browser_sidebar_width", self.BROWSER_SIDEBAR_MIN_WIDTH)
        self._browser_sidebar_resize_start_width = float(start_width)
        self._browser_sidebar_resize_max_width = browser_sidebar_max_width(
            width, self._browser_content_min_width(),
            self.BROWSER_SIDEBAR_MIN_WIDTH, self.BROWSER_SIDEBAR_MAX_WIDTH)
        self._show_browser_resize_preview(width - start_width)

    def _on_browser_sidebar_resize_update(self, gesture, offset_x, offset_y):
        position = self._browser_sidebar_resize_target(offset_x)
        if position is None:
            return
        self._show_browser_resize_preview(position[1])

    def _on_browser_sidebar_resize_end(self, gesture, offset_x, offset_y):
        position = self._browser_sidebar_resize_target(offset_x)
        self._finish_browser_sidebar_resize()
        if position is None:
            return
        self._browser_sidebar_width = position[0]
        self._apply_browser_sidebar_width()

    def _on_browser_sidebar_resize_cancel(self, *_args):
        self._finish_browser_sidebar_resize()

    def build_browser_nav(self):
        """Create the shared browser navigation/actions toolbar."""
        nav_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        return nav_box

    def populate_browser_header(self, header_bar):
        """Place the shared browser navigation into `header_bar`.

        The navigation is built once and moved between the attached sidebar
        header and the detached window header, so it is never duplicated.
        The active built-in profile avatar sits at the start.

        The navigation is packed as an ordinary expanding child rather than set
        as the *title widget*.  A header bar reserves symmetrical space either
        side of a centred title widget, which left a gap beyond the trailing
        buttons; packed, the navigation simply runs to the edge.
        """
        header_bar.add_css_class("browser-chrome")
        if not hasattr(self, "browser_nav_box"):
            self.browser_nav_box = self.build_browser_nav()
        else:
            owner = getattr(self, "_browser_nav_owner", None)
            if owner is not None and owner is not header_bar:
                # It was the previous header's title widget *and* a packed
                # child at different times, so clear whichever holds it.
                owner.set_title_widget(None)
                parent = self.browser_nav_box.get_parent()
                if parent is not None:
                    parent.remove(self.browser_nav_box)
            elif self.browser_nav_box.get_parent() is not None and owner is not header_bar:
                self.browser_nav_box.unparent()

        # The header keeps no centred title widget, so nothing reserves space
        # beyond the trailing buttons.  Everything is packed from the start, in
        # the order it should read: exit button, avatar, then the navigation
        # expanding into the remaining width.
        header_bar.set_title_widget(None)

        if not hasattr(self, "browser_profile_btn"):
            self.browser_profile_btn = self.build_browser_profile_button()
        owner = getattr(self, "_browser_profile_owner", None)
        if owner is not None and owner is not header_bar:
            try:
                owner.remove(self.browser_profile_btn)
            except Exception:
                parent = self.browser_profile_btn.get_parent()
                if parent is not None:
                    parent.remove(self.browser_profile_btn)
        # The panel-exit button sits immediately left of the avatar, so it is
        # repacked here rather than once at build time: this runs on every
        # attach/detach, and the two must not drift apart.
        #
        # It belongs to the attached sidebar only.  A detached browser window
        # is not overlaying anything -- there is no actions editor behind it to
        # return to -- so the button is kept out of the detached header.
        exit_btn = getattr(self, "browser_sidebar_back_btn", None)
        if exit_btn is not None:
            btn_owner = getattr(self, "_browser_exit_owner", None)
            belongs_here = header_bar is getattr(self, "sidebar_header", None)
            if btn_owner is not None and (btn_owner is not header_bar or not belongs_here):
                try:
                    btn_owner.remove(exit_btn)
                except Exception:
                    parent = exit_btn.get_parent()
                    if parent is not None:
                        try:
                            parent.remove(exit_btn)
                        except Exception:
                            pass
                if btn_owner is header_bar:
                    self._browser_exit_owner = None
            if belongs_here:
                ep = exit_btn.get_parent()
                if ep is header_bar:
                    pass
                elif ep is not None:
                    try:
                        ep.remove(exit_btn)
                    except Exception:
                        pass
                else:
                    try:
                        header_bar.pack_start(exit_btn)
                        self._browser_exit_owner = header_bar
                    except Exception:
                        pass
        header_bar.set_title_widget(None)
        if not hasattr(self, "browser_profile_btn"):
            self.browser_profile_btn = self.build_browser_profile_button()
        p = self.browser_profile_btn.get_parent()
        if p is header_bar:
            pass
        elif p is not None:
            try:
                p.remove(self.browser_profile_btn)
            except Exception:
                pass
        else:
            try:
                header_bar.pack_start(self.browser_profile_btn)
            except Exception:
                pass
        self._browser_profile_owner = header_bar

        for btn_name in ["back_btn", "forward_btn"]:
            if not hasattr(self, btn_name):
                if btn_name == "back_btn":
                    self.back_btn = Gtk.Button(icon_name=Icon.BACK)
                    self.back_btn.set_tooltip_text("Go Back")
                    self.back_btn.connect("clicked", self.on_browser_back)
                elif btn_name == "forward_btn":
                    self.forward_btn = Gtk.Button(icon_name=Icon.FORWARD)
                    self.forward_btn.set_tooltip_text("Go Forward")
                    self.forward_btn.connect("clicked", self.on_browser_forward)
            btn = getattr(self, btn_name)
            p = btn.get_parent()
            if p is header_bar:
                continue
            if p is not None:
                try:
                    p.remove(btn)
                except Exception:
                    pass
            try:
                header_bar.pack_start(btn)
            except Exception:
                pass

        if not hasattr(self, "url_entry"):
            self.url_entry = Gtk.Entry()
            self.url_entry.set_placeholder_text("Enter URL and press Enter...")
            self.url_entry.connect("activate", self.on_url_activated)
        else:
            p = self.url_entry.get_parent()
            if p is not None and p is not header_bar:
                try:
                    p.remove(self.url_entry)
                except Exception:
                    pass
        self.url_entry.set_hexpand(True)
        self.url_entry.set_halign(Gtk.Align.FILL)
        try:
            header_bar.set_title_widget(self.url_entry)
        except Exception:
            pass

        for btn_name in ["detach_btn", "browser_overview_btn"]:
            if not hasattr(self, btn_name):
                if btn_name == "detach_btn":
                    self.detach_btn = Gtk.Button(icon_name=Icon.DETACH)
                    self.detach_btn.set_tooltip_text("Detach Panel into Separate Window")
                    self.detach_btn.connect("clicked", self.on_detach_toggle_clicked)
                elif btn_name == "browser_overview_btn":
                    self.browser_overview_btn = Gtk.Button(icon_name=Icon.OVERVIEW)
                    self.browser_overview_btn.set_tooltip_text("Manage Tabs (Overview)")
                    self.browser_overview_btn.connect("clicked", self.on_browser_overview_clicked)
            btn = getattr(self, btn_name)
            p = btn.get_parent()
            if p is header_bar:
                continue
            if p is not None:
                try:
                    p.remove(btn)
                except Exception:
                    pass
            try:
                header_bar.pack_end(btn)
            except Exception:
                pass

        self._browser_nav_owner = header_bar

    def build_browser_profile_button(self):
        """A header button showing the active built-in profile.

        Pressing it drops a menu of the bundled profiles for a quick switch,
        so the panel profile can be changed without opening Settings.  The
        avatar mirrors the letters used in the profile manager.
        """
        button = Gtk.MenuButton()
        button.set_tooltip_text("Switch Built-in Browser Profile")
        button.add_css_class("flat")

        avatar = Adw.Avatar()
        avatar.set_size(24)
        avatar.set_show_initials(True)
        avatar.set_valign(Gtk.Align.CENTER)
        button.set_child(avatar)
        self.browser_profile_avatar = avatar

        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(6)
        box.set_margin_end(6)
        self.browser_profile_menu_box = box
        popover.set_child(box)
        button.set_popover(popover)

        # Build the menu lazily, on the way down: rebuilding it while it is
        # open would tear down the very button the user is pressing, which
        # swallowed the click and made the menu look broken.
        popover.connect("show", lambda *_: self._rebuild_browser_profile_menu())
        self._browser_profile_menu_stale = True

        self.refresh_browser_profile_button()
        return button

    def refresh_browser_profile_button(self):
        """Sync the avatar with the profile the active tab actually uses.

        Reading the configured profile here is not enough: the avatar once
        showed ``youcan`` while the only tab still ran on ``Default``.  The
        active view is the source of truth; the configured value is only a
        fallback before the first tab exists.

        Deliberately does *not* touch the menu rows; the menu is rebuilt when
        the popover is next opened, so an open popover is never disturbed.
        """
        avatar = getattr(self, "browser_profile_avatar", None)
        if avatar is None:
            return
        from isoxya.browser import profiles
        configured = self.builtin_profile_name()
        active = self.active_browser_profile_name()
        current = (active or getattr(self, "_applied_builtin_profile", None)
                   or configured or profiles.DEFAULT_PROFILE)
        avatar.set_text(current)
        btn = getattr(self, "browser_profile_btn", None)
        if btn is not None:
            if active and configured and active != configured:
                btn.set_tooltip_text(
                    f"Configured profile: {configured}\n"
                    f"Active tab profile: {active}\n"
                    "The next profile switch will rebuild the tabs.")
            else:
                btn.set_tooltip_text(
                    f"Built-in Browser Profile: {current}\n"
                    "Click to switch profiles")
        self._browser_profile_menu_stale = True

    def _rebuild_browser_profile_menu(self):
        """Fill the popover with the current built-in profile list."""
        box = getattr(self, "browser_profile_menu_box", None)
        if box is None:
            return
        popover = None
        btn = getattr(self, "browser_profile_btn", None)
        if btn is not None:
            popover = btn.get_popover()
        if not self._browser_profile_menu_stale:
            return
        self._browser_profile_menu_stale = False

        from isoxya.browser import profiles
        current = (self.active_browser_profile_name()
                   or self.builtin_profile_name())

        # Drop the previous menu; it is rebuilt from the live library so a
        # newly imported profile appears without reopening the app.
        child = box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt

        try:
            names = [r["name"] for r in
                     profiles.list_profile_choices(profiles.BUILTIN_TOKEN)]
        except Exception as exc:
            print(f"Could not list built-in profiles for the header menu: {exc}")
            names = []
        if profiles.DEFAULT_PROFILE not in names:
            # Keep the permanent Incognito entry on top; Default follows it.
            index = 1 if names and profiles.is_incognito(names[0]) else 0
            names.insert(index, profiles.DEFAULT_PROFILE)
        if current not in names and current:
            # An unknown active profile still follows the permanent entry.
            index = 1 if names and profiles.is_incognito(names[0]) else 0
            names.insert(index, current)

        header = Gtk.Label(label="Built-in Browser Profile")
        header.add_css_class("dim-label")
        header.set_halign(Gtk.Align.START)
        header.set_margin_bottom(2)
        box.append(header)

        for name in names:
            row = Gtk.Button()
            row.add_css_class("flat")
            row.set_halign(Gtk.Align.FILL)
            inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            av = Adw.Avatar()
            av.set_size(24)
            av.set_show_initials(True)
            av.set_text(name)
            inner.append(av)
            label = Gtk.Label(label=name)
            label.set_halign(Gtk.Align.START)
            label.set_hexpand(True)
            inner.append(label)
            if name == current:
                check = Gtk.Image.new_from_icon_name(Icon.SUCCESS)
                inner.append(check)
            row.set_child(inner)
            # Close the popover first, so the switch never happens while the
            # menu is mid-interaction.
            row.connect("clicked",
                        lambda b, n=name, p=popover: self._pick_browser_profile(n, p))
            box.append(row)

    def _pick_browser_profile(self, name, popover):
        """Handle a menu click: close the menu, then switch the profile."""
        if popover is not None:
            popover.popdown()
        self.on_browser_profile_selected(name)

    def on_browser_profile_selected(self, name):
        """Switch the built-in profile straight from the header menu."""
        from isoxya.browser import profiles
        if not name:
            return
        target = profiles.sanitize_profile_name(name)
        active = self.active_browser_profile_name()
        # The configured value is not proof that the tab uses it.  A cold start
        # used to leave the first tab on Default while the config said youcan,
        # and this early return then made the mismatch impossible to fix.
        if target == self.builtin_profile_name() and target == active:
            return
        if self.is_running:
            self._show_browser_profile_busy()
            return
        if self.refuse_edit():
            return
        cfg = getattr(self, "webdriver_config", None)
        if not isinstance(cfg, dict):
            return
        cfg["builtin_profile"] = target
        if not self._sync_applied_builtin_profile(force=True):
            # _sync restored the config to the profile the open tab still uses.
            self.save_app_state()
            return
        self.save_app_state()

    def _show_browser_profile_busy(self):
        """Tell the user a profile cannot be swapped mid-run."""
        body = ("Stop the running automation before switching the browser "
                "profile, so a run is never split across two profiles.")
        report_status_error(self, body, heading="Automation Running")
        dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Automation Running",
            body=body,
        )
        dialog.add_response("ok", "OK")
        dialog.set_default_response("ok")
        dialog.set_close_response("ok")
        dialog.present()

    def on_browser_log_clicked(self, button):
        """Show or hide the browser log in the editor's bottom panels."""
        revealer = getattr(self, "browser_log_revealer", None)
        if revealer is None:
            return
        showing = not revealer.get_reveal_child()
        revealer.set_reveal_child(showing)
        log_button = getattr(self, "browser_log_btn", button)
        if log_button is not None:
            log_button.set_tooltip_text(
                "Hide Browser Log" if showing else "Show Browser Log")

    def on_browser_expand_log_clicked(self, button):
        """Compatibility alias for the moved status-bar button."""
        self.on_browser_log_clicked(button)

    def _set_browser_status_text(self, text):
        """Push browser activity into the one shared status area."""
        value = str(text or "").strip()
        label = getattr(self, "command_status_label", None)
        if label is not None:
            label.set_text(value)
            label.set_tooltip_text(
                value or "Commands and browser activity appear here.")
            if value:
                label.remove_css_class("dim-label")
            else:
                label.add_css_class("dim-label")
        log_status = getattr(self, "browser_log_status_label", None)
        if log_status is not None:
            log_status.set_text(value or "No browser activity")

    def log_browser_message(self, msg):
        text = str(msg or "")
        first_line = text.splitlines()[0] if text else ""
        self._set_browser_status_text(first_line)
        list_box = getattr(self, "browser_log_list", None)
        if list_box is None:
            return
        row_text = " ".join(
            line.strip() for line in text.splitlines() if line.strip())
        entry = {
            "time": command_timestamp(),
            "text": row_text,
            "message": "",
        }
        list_box.append(BottomConsoleRow(entry))
        scroll_console_to_bottom(
            getattr(self, "browser_log_scrolled", None))

    def on_browser_back(self, button):
        web_view = getattr(self, "web_view", None)
        if web_view is not None and web_view.can_go_back():
            web_view.go_back()

    def on_browser_forward(self, button):
        web_view = getattr(self, "web_view", None)
        if web_view is not None and web_view.can_go_forward():
            web_view.go_forward()

    def on_browser_sidebar_back_clicked(self, _button):
        """Leave the overlay, or close it in whichever window owns the panel."""
        host = getattr(self, "_browser_panel_host", None)
        if host is not None:
            toggle = getattr(host, "on_toggle_browser_panel", None)
            if callable(toggle):
                toggle()
                return
        self.overlay_split_view.set_show_sidebar(False)

    def on_url_activated(self, entry):
        url = entry.get_text().strip()
        if url:
            if not url.startswith("http://") and not url.startswith("https://"):
                url = "https://" + url
            web_view = getattr(self, "web_view", None)
            if web_view is not None:
                web_view.load_uri(url)

                if self.is_recording and not self.edits_locked():
                    self._append_recorded_action(
                        {"name": "Open_URL", "url": url,
                         "children": None, "collapsed": False},
                        f"Recorded navigation to {url}")

    def on_web_uri_changed(self, web_view, pspec):
        # A background tab still has a URL worth remembering, even though only
        # the visible tab drives the address bar and back/forward buttons.
        remember = getattr(self, "_remember_browser_session", None)
        if callable(remember):
            remember()
        if web_view is not getattr(self, "web_view", None):
            return
        uri = web_view.get_uri()
        if uri:
            self.url_entry.set_text(uri)
        self.update_browser_nav_buttons()

    def on_web_load_changed(self, web_view, load_event):
        try:
            from isoxya.browser.cdp.events import LoadEvent
            is_active = web_view is getattr(self, "web_view", None)
            is_webkit = hasattr(web_view, "get_user_content_manager")
            if load_event == LoadEvent.STARTED:
                if is_active:
                    self._set_browser_status_text("Loading page...")
            elif load_event == LoadEvent.COMMITTED:
                # Every new document starts with capture disabled.  Re-arm as
                # soon as the document exists instead of waiting for FINISHED,
                # which can be delayed by slow or long-polling subresources.
                if (is_active
                        and (getattr(self, "is_recording", False)
                             or getattr(self, "eyedropper_active", False)
                             or getattr(self, "coordinate_picker_active", False))):
                    self._apply_browser_capture_mode(web_view)
            elif load_event == LoadEvent.FINISHED:
                if is_active:
                    self._set_browser_status_text("Page load complete")
                    self.update_browser_nav_buttons()
                # Re-apply the panel's viewport choice once the document exists.
                # This also covers a view created before its tab had a size.
                apply_viewport = getattr(
                    self, "_apply_browser_viewport_to_view", None)
                if callable(apply_viewport):
                    apply_viewport(web_view)
                if (is_active
                        and (getattr(self, "is_recording", False)
                             or getattr(self, "eyedropper_active", False)
                             or getattr(self, "coordinate_picker_active", False))):
                    self._apply_browser_capture_mode(web_view)
                # The saved URL is only a placeholder until the real document
                # commits.  Do not let it mask a later navigation.
                uri = None
                try:
                    uri = web_view.get_uri()
                except Exception:
                    pass
                if uri and str(uri).strip().lower() != "about:blank":
                    try:
                        web_view._ws_restored_url = None
                    except Exception:
                        pass
                remember = getattr(self, "_remember_browser_session", None)
                if callable(remember):
                    remember()
                # Manual browsing mutates the active built-in profile
                # (cookies, logins, site storage).  Snapshot it back over its
                # archive once the page settles, so those changes are kept
                # even if the app is killed later.  Never during a run: the
                # automation owns the profile until it finishes.
                if (is_webkit and not self.is_running
                        and not getattr(self, "_shutting_down", False)):
                    self._schedule_profile_autosave()
        except Exception as e:
            print(f"Error handling load-changed: {e}")
