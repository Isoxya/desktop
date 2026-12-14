# -*- coding: utf-8 -*-
"""Docking and controlling the embedded browser's developer tools."""

from gi.repository import Adw, GLib


class BrowserDevtoolsMixin:
    def _track_browser_inspector(self, inspector):
        """Connect once to the signals that control where the inspector lives."""
        if inspector is None:
            return
        tracked = getattr(self, "_tracked_browser_inspectors", None)
        if tracked is None:
            tracked = set()
            self._tracked_browser_inspectors = tracked
        try:
            if inspector in tracked:
                return
            tracked.add(inspector)
            inspector.connect("attach", self._on_browser_inspector_attach)
            inspector.connect("detach", self._on_browser_inspector_detach)
            inspector.connect(
                "open-window", self._on_browser_inspector_open_window)
            inspector.connect("closed", self._on_browser_inspector_closed)
        except Exception:
            pass

    def _on_browser_inspector_attach(self, inspector):
        if getattr(inspector, "uses_native_window", False):
            self._hide_browser_devtools()
            return True
        self._schedule_browser_inspector_embed(inspector)
        return True

    def _on_browser_inspector_detach(self, inspector):
        if getattr(inspector, "uses_native_window", False):
            self._hide_browser_devtools()
            return True
        self._schedule_browser_inspector_embed(inspector)
        return True

    def _on_browser_inspector_open_window(self, inspector):
        # WebKit's separate inspector window is suppressed and the view is
        # docked in the browser panel.  CDP has no dockable view, so its
        # native window is left alone.
        if getattr(inspector, "uses_native_window", False):
            self._hide_browser_devtools()
            return True
        self._schedule_browser_inspector_embed(inspector)
        return True

    def _on_browser_inspector_closed(self, inspector):
        if inspector is not getattr(self, "_devtools_inspector", None):
            return
        self._cancel_browser_inspector_embed()
        view = getattr(self, "_devtools_view", None)
        self._devtools_view = None
        if view is not None:
            parent = view.get_parent()
            if parent is not None:
                try:
                    parent.remove(view)
                except Exception:
                    try:
                        view.unparent()
                    except Exception:
                        pass
        self._devtools_inspector = None
        self._devtools_open = False
        self._hide_browser_devtools()
        self._sync_browser_devtools_button()

    def _embed_browser_inspector(self, inspector):
        """Put the inspector view in the browser pane at any window size."""
        if not getattr(self, "_devtools_open", False):
            return False
        if inspector is not getattr(self, "_devtools_inspector", None):
            return False
        if getattr(inspector, "uses_native_window", False):
            # CDP opens DevTools in its own native window; there is no
            # widget to dock in the browser pane.
            self._hide_browser_devtools()
            return False
        container = getattr(self, "browser_devtools_container", None)
        pane = getattr(self, "browser_devtools_pane", None)
        if container is None or pane is None:
            return False
        try:
            view = inspector.get_web_view()
        except Exception:
            view = None
        if view is None:
            return True
        try:
            child = container.get_first_child()
            while child is not None:
                next_child = child.get_next_sibling()
                if child is not view:
                    container.remove(child)
                child = next_child
            if view.get_parent() is not container:
                if view.get_parent() is not None:
                    view.unparent()
                container.append(view)
            view.set_hexpand(True)
            view.set_vexpand(True)
            view.set_visible(True)
            self._devtools_view = view
            self._show_browser_devtools_pane()
        except Exception as exc:
            print(f"Error embedding developer tools: {exc}")
        return False

    def _schedule_browser_inspector_embed(self, inspector):
        self._cancel_browser_inspector_embed()
        if self._embed_browser_inspector(inspector):
            self._devtools_embed_source = GLib.timeout_add(
                50, self._poll_browser_inspector_embed, inspector)

    def _poll_browser_inspector_embed(self, inspector):
        self._devtools_embed_source = None
        if (not getattr(self, "_devtools_open", False)
                or inspector is not getattr(
                    self, "_devtools_inspector", None)):
            return False
        if self._embed_browser_inspector(inspector):
            self._devtools_embed_source = GLib.timeout_add(
                50, self._poll_browser_inspector_embed, inspector)
        return False

    def _cancel_browser_inspector_embed(self):
        source = getattr(self, "_devtools_embed_source", None)
        if source is not None:
            try:
                GLib.source_remove(source)
            except Exception:
                pass
            self._devtools_embed_source = None

    def _show_browser_devtools_pane(self):
        pane = getattr(self, "browser_devtools_pane", None)
        container = getattr(self, "browser_devtools_container", None)
        if pane is None or container is None:
            return
        if pane.get_end_child() is not container:
            try:
                pane.set_end_child(container)
            except Exception:
                pass
        if not getattr(self, "_devtools_pane_position_handler", None):
            self._devtools_pane_position_handler = pane.connect(
                "notify::position", self._on_browser_devtools_pane_moved)
        self._cancel_browser_devtools_position()
        self._position_browser_devtools_pane()
        container.set_visible(True)

    def _position_browser_devtools_pane(self):
        self._devtools_pane_position_source = None
        pane = getattr(self, "browser_devtools_pane", None)
        container = getattr(self, "browser_devtools_container", None)
        if pane is None or container is None:
            return False
        if pane.get_end_child() is not container:
            return False
        height = pane.get_height()
        if height <= 0:
            self._devtools_pane_position_source = GLib.timeout_add(
                50, self._position_browser_devtools_pane)
            return False
        minimum = 200
        desired = max(minimum, getattr(self, "_devtools_pane_size", minimum))
        size = min(desired, max(minimum, height - 120))
        pane.set_position(max(0, height - size))
        return False

    def _on_browser_devtools_pane_moved(self, pane, _pspec):
        container = getattr(self, "browser_devtools_container", None)
        if container is None or not container.get_visible():
            return
        if pane.get_end_child() is not container:
            return
        height = pane.get_height()
        if height <= 0:
            return
        size = height - pane.get_position()
        if size > 0:
            self._devtools_pane_size = max(200, size)

    def _cancel_browser_devtools_position(self):
        source = getattr(self, "_devtools_pane_position_source", None)
        if source is not None:
            try:
                GLib.source_remove(source)
            except Exception:
                pass
            self._devtools_pane_position_source = None

    def _hide_browser_devtools(self):
        self._cancel_browser_devtools_position()
        pane = getattr(self, "browser_devtools_pane", None)
        container = getattr(self, "browser_devtools_container", None)
        if pane is None or container is None:
            return
        height = pane.get_height()
        if height > 0:
            size = height - pane.get_position()
            if size > 0:
                self._devtools_pane_size = max(200, size)
        container.set_visible(False)

    def _sync_browser_devtools_button(self):
        button = getattr(self, "browser_devtools_btn", None)
        if button is None:
            return
        opened = bool(getattr(self, "_devtools_open", False))
        try:
            button.set_active(opened)
        except Exception:
            pass
        button.set_tooltip_text(
            "Close Developer Tools (Web Inspector)" if opened
            else "Open Developer Tools (Web Inspector)")

    def _open_browser_devtools(self, inspector):
        self._track_browser_inspector(inspector)
        self._devtools_inspector = inspector
        self._devtools_open = True
        self._sync_browser_devtools_button()
        try:
            inspector.show()
        except Exception as exc:
            self._devtools_open = False
            self._devtools_inspector = None
            self._sync_browser_devtools_button()
            print(f"Error opening developer tools: {exc}")
            return
        if getattr(inspector, "uses_native_window", False):
            self._hide_browser_devtools()
        else:
            self._schedule_browser_inspector_embed(inspector)
        self.log_browser_message("Opened developer tools (Web Inspector)")

    def _close_browser_devtools(self):
        inspector = getattr(self, "_devtools_inspector", None)
        self._cancel_browser_inspector_embed()
        self._devtools_open = False
        self._sync_browser_devtools_button()
        self._hide_browser_devtools()
        if inspector is None:
            return
        try:
            inspector.close()
        except Exception as exc:
            print(f"Error closing developer tools: {exc}")
            return
        self.log_browser_message("Closed developer tools (Web Inspector)")

    def on_browser_devtools_clicked(self, button):
        web_view = getattr(self, "web_view", None)
        if web_view is None or not hasattr(web_view, "get_inspector"):
            try:
                button.set_active(False)
            except Exception:
                pass
            toast = Adw.Toast.new(
                "Developer Tools are only available in the embedded browser.")
            self.toast_overlay.add_toast(toast)
            return
        try:
            inspector = web_view.get_inspector()
        except Exception as exc:
            try:
                button.set_active(False)
            except Exception:
                pass
            print(f"Error opening developer tools: {exc}")
            return
        if inspector is None:
            try:
                button.set_active(False)
            except Exception:
                pass
            return
        opened = bool(getattr(self, "_devtools_open", False))
        if opened and inspector is getattr(
                self, "_devtools_inspector", None):
            self._close_browser_devtools()
            return
        if opened:
            self._close_browser_devtools()
        self._open_browser_devtools(inspector)
