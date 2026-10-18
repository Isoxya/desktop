# -*- coding: utf-8 -*-
"""The browser panel: its toolbar, address bar, profile switcher and log."""

from gi.repository import Gtk, Adw

from webstudio.app.timestamps import log_timestamp

from webstudio.browser.ui.embedded import create_browser_sidebar_widget
from webstudio.ui.shell.errors import report_status_error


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
        self.browser_sidebar_back_btn = Gtk.Button(icon_name="edit-undo-symbolic")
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

        # The embedded browser panel lives in the right slot.
        self.sidebar_stack = Gtk.Stack()
        self.sidebar_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.sidebar_stack.set_transition_duration(150)
        self.sidebar_stack.add_named(self.sidebar_toolbar, "browser")
        self.overlay_split_view.set_sidebar(self.sidebar_stack)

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
                    self.back_btn = Gtk.Button(icon_name="go-previous-symbolic")
                    self.back_btn.set_tooltip_text("Go Back")
                    self.back_btn.connect("clicked", self.on_browser_back)
                elif btn_name == "forward_btn":
                    self.forward_btn = Gtk.Button(icon_name="go-next-symbolic")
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

        for btn_name in ["detach_btn", "browser_devtools_btn", "browser_overview_btn"]:
            if not hasattr(self, btn_name):
                if btn_name == "detach_btn":
                    self.detach_btn = Gtk.Button(icon_name="focus-top-bar-symbolic")
                    self.detach_btn.set_tooltip_text("Detach Panel into Separate Window")
                    self.detach_btn.connect("clicked", self.on_detach_toggle_clicked)
                elif btn_name == "browser_devtools_btn":
                    self.browser_devtools_btn = Gtk.Button(icon_name="utilities-terminal-symbolic")
                    self.browser_devtools_btn.set_tooltip_text("Toggle Developer Tools (Web Inspector)")
                    self.browser_devtools_btn.connect("clicked", self.on_browser_devtools_clicked)
                elif btn_name == "browser_overview_btn":
                    self.browser_overview_btn = Gtk.Button(icon_name="view-grid-symbolic")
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
        from webstudio.browser import profiles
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

        from webstudio.browser import profiles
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
                check = Gtk.Image.new_from_icon_name("object-select-symbolic")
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
        from webstudio.browser import profiles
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

    def on_browser_expand_log_clicked(self, button):
        current_vis = self.browser_log_revealer.get_reveal_child()
        self.browser_log_revealer.set_reveal_child(not current_vis)
        if not current_vis:
            self.browser_expand_log_btn.set_icon_name("go-down-symbolic")
            self.browser_expand_log_btn.set_tooltip_text("Collapse Log")
        else:
            self.browser_expand_log_btn.set_icon_name("go-up-symbolic")
            self.browser_expand_log_btn.set_tooltip_text("Expand Log")

    def log_browser_message(self, msg):
        full_line = log_timestamp() + msg
        end_iter = self.browser_log_buffer.get_end_iter()
        self.browser_log_buffer.insert(end_iter, full_line + "\n")
        first_line = msg.splitlines()[0] if msg else ""
        self.browser_status_lbl.set_text(first_line)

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
        # Only the visible tab drives the address bar and back/forward buttons.
        if web_view is not getattr(self, "web_view", None):
            return
        uri = web_view.get_uri()
        if uri:
            self.url_entry.set_text(uri)
        self.update_browser_nav_buttons()

    def on_web_load_changed(self, web_view, load_event):
        try:
            from gi.repository import WebKit
            is_active = web_view is getattr(self, "web_view", None)
            if load_event == WebKit.LoadEvent.STARTED:
                if is_active:
                    self.browser_status_lbl.set_text("Loading page...")
            elif load_event == WebKit.LoadEvent.COMMITTED:
                # Every new document starts with capture disabled.  Re-arm as
                # soon as the document exists instead of waiting for FINISHED,
                # which can be delayed by slow or long-polling subresources.
                if (is_active
                        and (getattr(self, "is_recording", False)
                             or getattr(self, "eyedropper_active", False))):
                    self._apply_browser_capture_mode(web_view)
            elif load_event == WebKit.LoadEvent.FINISHED:
                if is_active:
                    self.browser_status_lbl.set_text("Page load complete")
                    self.update_browser_nav_buttons()
                if (is_active
                        and (getattr(self, "is_recording", False)
                             or getattr(self, "eyedropper_active", False))):
                    self._apply_browser_capture_mode(web_view)
                # Manual browsing mutates the active built-in profile
                # (cookies, logins, site storage).  Snapshot it back over its
                # archive once the page settles, so those changes are kept
                # even if the app is killed later.  Never during a run: the
                # automation owns the profile until it finishes.
                if (not self.is_running
                        and not getattr(self, "_shutting_down", False)):
                    self._schedule_profile_autosave()
        except Exception as e:
            print(f"Error handling load-changed: {e}")
