# -*- coding: utf-8 -*-
import os
import sys

# Inside the Flatpak sandbox only the document portal can reach the user's
# files.  This must be set before ``gi`` loads GTK's repository.
os.environ.setdefault("GTK_USE_PORTAL", "1")

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib
from webstudio.ui.a11y import describe_icon_controls

class WebStudioApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id="com.github.allaeddineomc.webstudio")
        self._main_window = None
        self._project_manager_window = None
        # Dialogs are normal windows, so this covers them too: every icon-only
        # control gets its tooltip as its accessible name when it is shown.
        self.connect("window-added", self._on_window_added)

    def _on_window_added(self, _app, window):
        window.connect("map", self._on_window_mapped)

    @staticmethod
    def _on_window_mapped(window):
        # The window map can happen again after temporary hides.  The full
        # walk is a startup cost, so do it once, after the window is actually
        # visible; rebuilt rows call the row-level pass themselves.
        if getattr(window, "_a11y_pass_scheduled", False):
            return
        window._a11y_pass_scheduled = True

        def run_pass():
            window._a11y_pass_scheduled = False
            if not getattr(window, "_a11y_pass_done", False):
                window._a11y_pass_done = True
                describe_icon_controls(window)
            return GLib.SOURCE_REMOVE

        GLib.idle_add(run_pass)

    def _on_window_destroyed(self, window):
        if getattr(self, "_main_window", None) is window:
            self._main_window = None
            # Closing the editor ends that browser session.  Reopening a
            # project must not inherit the old temporary Incognito data.
            try:
                from webstudio.browser import profiles
                profiles.cleanup_incognito()
            except Exception as exc:
                print(f"Could not clean the Incognito session: {exc}")

    def _main_window_is_visible(self):
        window = getattr(self, "_main_window", None)
        return bool(window is not None and window.get_visible())

    def ensure_main_window(self):
        """Build the editor window on demand, after the manager is visible."""
        window = getattr(self, "_main_window", None)
        if window is not None:
            return window

        # Imported lazily as well: the editor's UI modules are the heavy part
        # of startup and are not needed to show the project manager.
        from webstudio.app.window import MyAppWindow

        window = MyAppWindow(application=self)
        self._main_window = window
        window.connect("destroy", self._on_window_destroyed)

        manager = getattr(self, "_project_manager_window", None)
        if manager is not None:
            manager.attach_parent_window(window)
        return window

    def _show_main_window(self):
        self.ensure_main_window().present()

    def return_to_project_manager(self, editor):
        """Replace a closing editor with the project manager.

        Closing the editor must not end the application: the manager is the
        root window, and only closing it quits.  Hide the editor before
        creating the manager so the manager is standalone rather than a
        transient child of the window that is about to disappear.
        """
        if getattr(self, "_main_window", None) is not editor:
            return
        try:
            editor.set_visible(False)
        except Exception:
            pass

        manager = getattr(self, "_project_manager_window", None)
        if manager is not None:
            try:
                manager.set_transient_for(None)
                manager.set_modal(False)
            except Exception:
                pass
        else:
            manager = self.open_project_manager()
        if manager is not None:
            # The editor is going away; the next project builds a fresh one.
            manager.attach_parent_window(None)
            try:
                manager.present()
            except Exception:
                pass
        editor.destroy()
        # Release the application reference now instead of relying on signal
        # order: the idle callback below must build a fresh editor rather than
        # reuse this one.
        self._on_window_destroyed(editor)
        # Pre-warm a fresh hidden editor so the next project opens quickly,
        # matching the startup path.
        GLib.idle_add(self._build_editor_in_background)

    def open_project_manager(self):
        """Open or raise the project manager as its own window."""
        existing = getattr(self, "_project_manager_window", None)
        if existing is not None:
            try:
                existing.present()
                return existing
            except Exception:
                self._project_manager_window = None

        main_window = getattr(self, "_main_window", None)

        # Imported here so the project manager's page modules are only loaded
        # when the user actually needs them.
        from webstudio.projects.ui.manager import ProjectsDialog

        manager = ProjectsDialog(
            main_window,
            on_project_opened=self._show_main_window,
            standalone=not (
                main_window is not None and main_window.get_visible()),
            application=self,
        )
        self._project_manager_window = manager
        manager.connect(
            "close-request", self._on_project_manager_close_request)
        manager.connect("destroy", self._on_project_manager_destroyed)
        manager.present()
        return manager

    def _on_project_manager_close_request(self, manager):
        # The manager borrows the editor's browser and run controls while a
        # project is playing.  Its own close handler has already refused this
        # close in that case; keep the reference intact even if another signal
        # handler is reached.
        pending = getattr(manager, "run_close_is_pending", None)
        if callable(pending) and pending():
            return True
        if getattr(self, "_project_manager_window", None) is manager:
            self._project_manager_window = None
        if getattr(self, "_editor_build_scheduled_for", None) is manager:
            self._editor_build_scheduled_for = None
        # Closing the startup manager without choosing a project exits the
        # application instead of leaving an empty hidden editor alive.
        if not self._main_window_is_visible():
            GLib.idle_add(self.quit)
        return False

    def _on_project_manager_destroyed(self, manager):
        if getattr(self, "_project_manager_window", None) is manager:
            self._project_manager_window = None
        if getattr(self, "_editor_build_scheduled_for", None) is manager:
            self._editor_build_scheduled_for = None
        # Destroying a manager without going through close-request is rare, but
        # must not leave an empty startup application running.
        if not self._main_window_is_visible():
            GLib.idle_add(self.quit)

    def do_activate(self):
        # Install the stylesheet before the manager is built.  The editor also
        # installs it, but the manager is now the first window on screen.
        from webstudio.ui.shell.styles import install_window_css
        install_window_css()

        # Reuse the existing window.  Two windows would edit the same project
        # file and silently overwrite each other's work.
        win = getattr(self, "_main_window", None)
        if win is not None and win.get_visible():
            win.present()
            return
        # Show the project manager immediately so the app opens quickly.
        self.open_project_manager()
        # Start building the editor in the background so it is ready when the
        # user opens a project, without freezing the manager.  GLib.idle_add
        # runs once the main loop can process events, keeping the manager
        # responsive while the heavy editor UI is constructed.
        GLib.idle_add(self._build_editor_in_background)

    def _build_editor_in_background(self):
        """Build the editor window on the idle loop.

        Returns False so GLib does not repeat the call.  The editor is built
        once and then kept alive; opening a project simply presents it.
        """
        self.ensure_main_window()
        return False

def main():
    # User provider manifests are runtime data.  Load them once here so the
    # importable provider registry stays deterministic for tests and tools.
    from webstudio.ai.providers import registry
    registry.reload_providers()
    app = WebStudioApp()
    return app.run(sys.argv)

if __name__ == "__main__":
    sys.exit(main())
