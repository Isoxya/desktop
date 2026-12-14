# -*- coding: utf-8 -*-
import os
import sys

# Inside the Flatpak sandbox only the document portal can reach the user's
# files.  This must be set before ``gi`` loads GTK's repository.
if sys.platform.startswith("linux"):
    os.environ.setdefault("GTK_USE_PORTAL", "1")

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib

from isoxya.ui.a11y import describe_icon_controls
from isoxya.ui.icons import APP_ID, install_icon_theme

# WebKit derives the ID for its sandboxed web processes from the program name.
# Flatpak rejects a sandbox accessibility name that does not match the app ID,
# which kills the first browser tab inside an installed Flatpak.  Set this
# before any module can initialise WebKit.
GLib.set_prgname(APP_ID)


class IsoxyaApp(Adw.Application):
    def __init__(self):
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_OPEN,
        )
        self._main_window = None
        self._project_manager_window = None
        # Running with no window, so the application can be brought back at
        # once; ``_held`` is the hold that keeps the process alive meanwhile.
        self._background = False
        self._held = False
        self._quitting = False
        self._notified_background = False
        # What the "still running" notice last said, and the registry
        # subscription that keeps it true while there is no window.
        self._background_notice = None
        self._unfollow_runs = None
        self._trigger_service = None
        self._trigger_library_watcher = None
        self._add_background_actions()
        # Flows announce themselves when no window is in front.
        from isoxya.ui.run.notifier import RunNotifier
        from isoxya.ui.run.scheduler import shared_registry
        self.run_notifier = RunNotifier(self, shared_registry())
        # Dialogs are normal windows, so this covers them too: every icon-only
        # control gets its tooltip as its accessible name when it is shown.
        self.connect("window-added", self._on_window_added)

    # -- running in the background -------------------------------------------- #
    def _dispatch_to_main_loop(self, callback):
        """Run a tray-thread callback on the GTK main loop."""
        GLib.idle_add(callback)

    # -- automatic runs --------------------------------------------------- #
    def _start_trigger_service(self):
        """Build the application-wide trigger service after the manager."""
        if self._trigger_service is not None:
            return False
        from isoxya.platform.notifications import (
            background_preference_supported,
        )
        from isoxya.projects import library as project_library
        from isoxya.projects.core import load_project_config
        from isoxya.projects.recent import visible_projects
        from isoxya.runs.launch import read_project
        from isoxya.runs.triggers import TriggerService
        from isoxya.runs.webhooks import WebhookListener
        from isoxya.settings.defaults import DEFAULT_PROJECT_CONFIG
        from isoxya.settings.project_automation import is_project_enabled
        from isoxya.settings.ui_preferences import (
            background_mode_enabled, load_ui_preferences, webhook_port,
        )
        from isoxya.ui.library_monitor import DirectoryWatcher
        from isoxya.ui.run.scheduler import GLibScheduler, shared_registry
        from isoxya.ui.run.trigger_watchers import GioFileChangeWatcher

        def live_preferences():
            """Apply a just-toggled preference before its disk write lands."""
            window = getattr(self, "_main_window", None)
            state = getattr(window, "application_state", None)
            live = getattr(state, "ui_preferences", None)
            if isinstance(live, dict):
                return live
            return load_ui_preferences()

        def background_allowed():
            return background_preference_supported(
                background_mode_enabled(live_preferences()))

        def port():
            return webhook_port(live_preferences())

        service = None
        try:
            service = TriggerService(
                shared_registry(),
                GLibScheduler(),
                visible_projects,
                lambda path: load_project_config(path, DEFAULT_PROJECT_CONFIG),
                is_enabled=is_project_enabled,
                watcher_factory=GioFileChangeWatcher,
                state_loader=read_project,
                webhook_factory=WebhookListener,
                webhook_port=port,
                background_allowed=background_allowed,
                dispatch=GLib.idle_add,
                report_error=self._report_trigger_error,
            )
            service.start()
        except Exception as exc:
            if service is not None:
                try:
                    service.stop()
                except Exception:
                    pass
            self._trigger_service = None
            self._report_trigger_error(
                f"Could not start automatic runs: {exc}")
            return False
        self._trigger_service = service
        # Saving a project changes its triggers without the editor necessarily
        # being the source of the file event; the directory monitor also
        # catches imports and files copied into the library.
        try:
            self._trigger_library_watcher = DirectoryWatcher(
                project_library.projects_dir(),
                self.refresh_project_triggers)
        except Exception as exc:
            self._report_trigger_error(
                f"Could not watch the project library for automatic runs: "
                f"{exc}")
        return False

    def refresh_project_triggers(self):
        """Re-arm automatic runs after a project, setting or file change."""
        service = getattr(self, "_trigger_service", None)
        if service is None:
            return
        try:
            service.refresh()
        except Exception as exc:
            self._report_trigger_error(
                f"Could not reload automatic runs: {exc}")

    def _report_trigger_error(self, message):
        """Report a broken trigger without stopping the other triggers."""
        from isoxya.ui.shell.errors import show_error_toast

        for window in self.get_windows():
            if window.get_visible():
                show_error_toast(window, message)
                return
        notifier = getattr(self, "run_notifier", None)
        announce = getattr(notifier, "announce_automatic_run_error", None)
        if callable(announce):
            try:
                if announce(message):
                    return
            except Exception as exc:
                print(f"Could not announce an automatic-run error: {exc}")
        print(f"Automatic run: {message}")

    def _add_background_actions(self):
        """The two things the "still running" notification can do."""
        show = Gio.SimpleAction.new("show", None)
        show.connect("activate", lambda *_a: self.activate())
        self.add_action(show)
        quit_action = Gio.SimpleAction.new("quit-completely", None)
        quit_action.connect("activate", lambda *_a: self.quit_completely())
        self.add_action(quit_action)
        # Ctrl+Q for the windows that do not carry the editor's own shortcuts.
        self.set_accels_for_action("app.quit-completely", ["<Control>q"])

    def _background_enabled(self):
        """Whether closing the last window should leave the app running.

        A preference toggled a moment ago may still be waiting to be written,
        so it is written first.
        """
        from isoxya.platform.notifications import (
            background_preference_supported,
        )
        from isoxya.settings.ui_preferences import (
            background_mode_enabled, load_ui_preferences,
        )

        window = getattr(self, "_main_window", None)
        flush = getattr(window, "_flush_ui_preferences_now", None)
        if callable(flush):
            try:
                flush()
            except Exception as exc:
                print(f"Could not save the preferences first: {exc}")
        try:
            return background_preference_supported(
                background_mode_enabled(load_ui_preferences()))
        except Exception as exc:
            print(f"Could not read the background preference: {exc}")
            return False

    @staticmethod
    def _background_portal_enabled():
        """Whether this platform uses the freedesktop background portal."""
        from isoxya.platform.notifications import background_mode
        return background_mode() == "portal"

    def background_mode_changed(self, enabled):
        """The preference was switched: ask the desktop while the user is
        looking, so a permission question appears in context."""
        if enabled and self._background_portal_enabled():
            from isoxya.ui import background_portal
            background_portal.request_background()
        # Automatic runs are gated by this preference.  Turning it off stops
        # timers and the webhook listener; turning it on arms them again.
        refresh_triggers = getattr(self, "refresh_project_triggers", None)
        if callable(refresh_triggers):
            refresh_triggers()
        editor = getattr(self, "_main_window", None)
        refresh = getattr(editor, "refresh_project_settings", None)
        if callable(refresh):
            refresh()

    def _leave_application(self):
        """Nothing is left to show: end, or keep running without a window."""
        if self._quitting or not self._background_enabled():
            self.quit()
        else:
            self._enter_background()
        return False

    def _enter_background(self):
        """Keep the process alive with no window open."""
        if self._background:
            return
        # Start the Windows tray before hiding everything.  If it cannot be
        # shown, quitting is safer than leaving a windowless process the user
        # has no way to reach.
        if not self._background_portal_enabled():
            try:
                from isoxya.platform.notifications import get_native_notifier
                notifier = get_native_notifier(self)
                if notifier is None or not notifier.show():
                    print("Could not start background mode; quitting.")
                    self.quit()
                    return
            except Exception as exc:
                print(f"Could not start background mode: {exc}")
                self.quit()
                return
        # A hidden editor (the pre-built one) holds a whole browser engine;
        # nothing needs it until the next project is opened.
        editor = getattr(self, "_main_window", None)
        if editor is not None and not editor.get_visible():
            editor.destroy()
            self._on_window_destroyed(editor)
        if not self._held:
            self.hold()
            self._held = True
        self._background = True
        if self._background_portal_enabled():
            try:
                from isoxya.ui import background_portal
                background_portal.request_background()
                background_portal.set_status("Running in the background")
            except Exception as exc:
                print(f"Could not tell the desktop about the background: {exc}")
        self._notify_background()
        self._follow_runs_in_background()

    def _follow_runs_in_background(self):
        """Keep the notice and the desktop status true as flows run, finish
        or need attention while no window is open."""
        from isoxya.ui.run.scheduler import shared_registry

        if self._unfollow_runs is not None:
            return
        self._unfollow_runs = shared_registry().subscribe(
            lambda _path, _session: self._notify_background())

    def _leave_background(self):
        """A window is wanted again: stop being a windowless process."""
        if not self._background:
            return
        self._background = False
        self._background_notice = None
        if self._unfollow_runs is not None:
            self._unfollow_runs()
            self._unfollow_runs = None
        if self._held:
            self.release()
            self._held = False
        notifier = getattr(self, "run_notifier", None)
        if notifier is not None:
            try:
                notifier.withdraw_all()
            except Exception as exc:
                print(f"Could not withdraw the flow notices: {exc}")
        try:
            self.withdraw_notification("background")
        except Exception as exc:
            print(f"Could not withdraw the background notice: {exc}")
        if self._background_portal_enabled():
            try:
                from isoxya.ui import background_portal
                background_portal.set_status("")
            except Exception as exc:
                print(f"Could not clear the background status: {exc}")
        else:
            try:
                from isoxya.platform.notifications import get_native_notifier
                notifier = get_native_notifier(self)
                if notifier is not None:
                    notifier.hide()
            except Exception as exc:
                print(f"Could not hide the Isoxya tray icon: {exc}")

    def _runs_summary(self):
        from isoxya.runs.summary import summarize
        from isoxya.ui.run.scheduler import shared_registry

        return summarize(shared_registry().all())

    def _notify_background(self):
        """Say that the application is still running, how to get it back or
        end it, and what its flows are doing.  Said again only when that
        changes."""
        from isoxya.platform.notifications import (
            get_native_notifier, native_notifications_available,
            notifications_available,
        )

        # A single Windows tray icon can carry only one balloon.  Leave a
        # flow's own notice (with its Stop/Retry/Skip menu) in place until it
        # is withdrawn; the background summary comes back afterwards.
        if native_notifications_available():
            notifier = getattr(self, "run_notifier", None)
            has_active = getattr(notifier, "has_active_notice", None)
            if callable(has_active) and has_active():
                self._background_notice = None
                return

        summary = self._runs_summary()
        body = ("It stays in the background after you closed it. Open it "
                "again from your apps, or quit it here.")
        if summary.total:
            body = f"{summary.text().capitalize()}. {body}"
        key = (body, bool(summary.attention))
        if key == self._background_notice:
            return
        self._background_notice = key
        self._notified_background = True
        if native_notifications_available():
            try:
                notifier = get_native_notifier(self)
                if notifier is not None:
                    notifier.notify(
                        "background", "Isoxya is still running", body,
                        urgent=bool(summary.attention))
            except Exception as exc:
                print(f"Could not show the background notice: {exc}")
        elif notifications_available():
            note = Gio.Notification.new("Isoxya is still running")
            note.set_body(body)
            note.set_priority(
                Gio.NotificationPriority.NORMAL if summary.attention
                else Gio.NotificationPriority.LOW)
            note.set_default_action("app.show")
            note.add_button("Open", "app.show")
            note.add_button("Quit", "app.quit-completely")
            try:
                self.send_notification("background", note)
            except Exception as exc:
                print(f"Could not show the background notice: {exc}")
        if self._background_portal_enabled():
            try:
                from isoxya.ui import background_portal
                background_portal.set_status(
                    summary.text().capitalize() if summary.total
                    else "Running in the background")
            except Exception as exc:
                print(f"Could not update the background status: {exc}")

    def quit_completely(self):
        """End the application whatever the background preference says.

        An open editor is closed through its own flow, so a project with
        unsaved changes is asked about first.
        """
        self._quitting = True
        editor = getattr(self, "_main_window", None)
        if editor is not None and editor.get_visible():
            editor.close()
            return
        # No editor to ask through: ask here, over the project manager.
        manager = getattr(self, "_project_manager_window", None)
        if self.confirm_closing(manager, self.quit):
            return
        self.quit()

    def cancel_quit(self):
        """The user changed their mind while the editor asked about saving."""
        self._quitting = False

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
            self._close_editor_owned_windows(window)
            self._main_window = None
            # Closing the editor ends that browser session.  Reopening a
            # project must not inherit the old temporary Incognito data.
            try:
                from isoxya.browser import profiles
                profiles.cleanup_incognito()
            except Exception as exc:
                print(f"Could not clean the Incognito session: {exc}")

    @staticmethod
    def _close_editor_owned_windows(editor):
        """Close independent windows that only make sense with the editor.

        Settings and the detached panels are top-level windows now, so they
        are not transient children that GTK destroys automatically.  Their
        content still belongs to the editor, so close them explicitly.
        """
        for attribute in (
                "_settings_window", "detached_browser_window",
                "detached_var_window"):
            window = getattr(editor, attribute, None)
            if window is None:
                continue
            try:
                window.destroy()
            except Exception as exc:
                print(f"Could not close the editor window {attribute}: {exc}")
            try:
                setattr(editor, attribute, None)
            except Exception:
                pass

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
        from isoxya.ui.shell.window import MyAppWindow

        window = MyAppWindow(application=self)
        self._main_window = window
        window.connect("destroy", self._on_window_destroyed)

        manager = getattr(self, "_project_manager_window", None)
        if manager is not None:
            manager.attach_parent_window(window)
        return window

    def _show_main_window(self):
        editor = self.ensure_main_window()
        editor.present()
        from isoxya.settings.onboarding import EDITOR, onboarding_stage
        from isoxya.ui.view_tutorials import show_view_tutorial

        if onboarding_stage() == EDITOR:
            GLib.idle_add(self._maybe_show_editor_onboarding, editor)
        else:
            GLib.idle_add(show_view_tutorial, editor, "actions")

    def _other_windows_open(self, editor):
        """Whether a window of its own is open besides the editor.

        The project manager counts, and so does any other application window
        that is not part of the editor.  Settings and the detached panels are
        independent top-level windows, but they belong to the editor and are
        closed with it, so they do not count.
        """
        manager = getattr(self, "_project_manager_window", None)
        if (manager is not None and manager is not editor
                and manager.get_visible()):
            return True
        for window in self.get_windows():
            if window is editor or window is manager:
                continue
            if not window.get_visible():
                continue
            if getattr(window, "_isoxya_editor_owned", None) is editor:
                continue
            if window.get_transient_for() is editor:
                continue
            return True
        return False

    def closing_would_end_runs(self, window):
        """Whether closing ``window`` would end the application while flows
        are still running.  With the background preference on they carry on,
        so closing is fine; otherwise the user is asked first."""
        from isoxya.ui.run.scheduler import shared_registry

        if not shared_registry().active():
            return False
        if self._other_windows_open(window):
            return False
        return not self._background_enabled()

    @staticmethod
    def _window_run_in_progress(window):
        """Whether ``window`` (the editor) is hosting a run right now."""
        checker = getattr(window, "_run_in_progress", None)
        if not callable(checker):
            return False
        try:
            return bool(checker())
        except Exception:
            return False

    def confirm_closing(self, window, proceed):
        """Ask before a close that would stop flows that are still running.

        Returns ``True`` when a question was put to the user: ``proceed`` is
        then called, after the flows are stopped, if they agree.  Returns
        ``False`` when nothing needs asking and the close can go ahead.

        Quitting stops the flows whatever the background preference says.
        Closing the last window stops them only when the application would
        end; with the preference on, they carry on.
        """
        from isoxya.ui.run.confirm import ask_stop_runs
        from isoxya.ui.run.scheduler import shared_registry

        registry = shared_registry()
        running = registry.active()
        editor_run = self._window_run_in_progress(window)
        count = len(running) + (1 if editor_run else 0)
        if not count:
            return False
        if not self._quitting and not self.closing_would_end_runs(window):
            return False

        def stop_and_go():
            registry.stop_all()
            if editor_run:
                # The editor's run ends on its own thread; close only once it
                # has let go of the browser.
                window.stop_run_then(proceed)
            else:
                proceed()

        ask_stop_runs(
            window, count,
            "Stop and Quit" if self._quitting else "Stop and Close",
            stop_and_go, self.cancel_quit)
        return True

    def do_shutdown(self):
        """Release hidden browsers, timers and the webhook listener."""
        from isoxya.ui.run.scheduler import shared_registry

        service = getattr(self, "_trigger_service", None)
        if service is not None:
            try:
                service.stop()
            except Exception as exc:
                print(f"Could not stop automatic runs: {exc}")
        watcher = getattr(self, "_trigger_library_watcher", None)
        if watcher is not None:
            try:
                watcher.stop()
            except Exception as exc:
                print(f"Could not stop the project library watcher: {exc}")
        try:
            shared_registry().stop_all()
        except Exception as exc:
            print(f"Could not stop the running flows: {exc}")
        notifier = getattr(self, "_native_notifier", None)
        if notifier is not None:
            try:
                notifier.stop()
            except Exception as exc:
                print(f"Could not stop the Isoxya tray icon: {exc}")
        Adw.Application.do_shutdown(self)

    def close_editor(self, editor):
        """Close the editor.

        With no other window open there is nothing left to show, so the
        application ends.  With one open (the project manager, for example)
        the editor is replaced by it instead.
        """
        if getattr(self, "_main_window", None) is not editor:
            return
        if self._other_windows_open(editor) and not self._quitting:
            self.return_to_project_manager(editor)
            return
        editor.destroy()
        # Closing the editor ends its browser session, like the other path.
        self._on_window_destroyed(editor)
        GLib.idle_add(self._leave_application)

    def return_to_project_manager(self, editor):
        """Replace a closing editor with the project manager.

        Used when other windows are still open, so the application carries on
        with the manager as its root window.  Hide the editor before creating
        the manager so it becomes the primary window rather than staying
        behind the editor that is about to disappear.
        """
        if getattr(self, "_main_window", None) is not editor:
            return
        try:
            editor.set_visible(False)
        except Exception:
            pass

        manager = getattr(self, "_project_manager_window", None)
        if manager is None:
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
        from isoxya.ui.projects.manager import ProjectsDialog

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
        if getattr(self, "_project_manager_window", None) is manager:
            self._project_manager_window = None
        if getattr(self, "_editor_build_scheduled_for", None) is manager:
            self._editor_build_scheduled_for = None
        # Closing the startup manager without choosing a project ends the
        # application (or sends it to the background) instead of leaving an
        # empty hidden editor alive.
        if not self._main_window_is_visible():
            GLib.idle_add(self._leave_application)
        return False

    def _on_project_manager_destroyed(self, manager):
        if getattr(self, "_project_manager_window", None) is manager:
            self._project_manager_window = None
        if getattr(self, "_editor_build_scheduled_for", None) is manager:
            self._editor_build_scheduled_for = None
        # Destroying a manager without going through close-request is rare, but
        # must not leave an empty startup application running.
        if not self._main_window_is_visible() and not self._background:
            GLib.idle_add(self._leave_application)

    def do_open(self, files, n_files, hint):
        """Open project files passed by the desktop or a file association."""
        paths = []
        for index in range(min(int(n_files or 0), len(files))):
            try:
                path = files[index].get_path()
            except Exception:
                path = None
            if path:
                paths.append(path)
        self.open_paths(paths)

    def get_is_active(self):
        """Whether the application already has a window open.

        ``GApplication`` does not expose ``get_is_active`` through the
        PyGObject versions we ship, so use the GTK window list instead.
        """
        try:
            return bool(self.get_windows())
        except Exception:
            return False

    def open_paths(self, paths):
        """Bring the application forward and open the first path, if any."""
        if self.get_is_active():
            self.do_activate()
        else:
            self.activate()
        paths = [str(path) for path in paths if path]
        if paths:
            GLib.idle_add(self._open_startup_files, paths)
        return False

    def _open_startup_files(self, paths):
        """Load the first file from a desktop launch once startup settles."""
        editor = self.ensure_main_window()
        editor.request_open_project(
            paths[0], on_loaded=self._show_main_window)
        return False

    def do_activate(self):
        # Select the bundled icon theme before any window is built.
        install_icon_theme()
        # Install the stylesheet before the manager is built.  The editor also
        # installs it, but the manager is now the first window on screen.
        from isoxya.ui.shell.styles import install_window_css
        install_window_css()
        # Opened again while running in the background.
        self._leave_background()

        # Reuse the existing window.  Two windows would edit the same project
        # file and silently overwrite each other's work.
        win = getattr(self, "_main_window", None)
        if win is not None and win.get_visible():
            win.present()
            return
        # Show the project manager immediately so the app opens quickly.
        self.open_project_manager()
        # A first run starts the tour over the manager, the app's first real
        # screen.  It is scheduled on idle so the manager is mapped.
        GLib.idle_add(self._show_onboarding_on_manager)
        # Start building the editor in the background so it is ready when the
        # user opens a project, without freezing the manager.  GLib.idle_add
        # runs once the main loop can process events, keeping the manager
        # responsive while the heavy editor UI is constructed.
        GLib.idle_add(self._build_editor_in_background)
        # Automatic runs belong to the application, not to the manager.  Start
        # them after the first window can paint, and keep them alive when the
        # manager is closed.
        GLib.idle_add(self._start_trigger_service)

    def _build_editor_in_background(self):
        """Build the editor window on the idle loop.

        Returns False so GLib does not repeat the call.  The editor is built
        once and then kept alive; opening a project simply presents it.
        """
        self.ensure_main_window()
        return False

    def _show_onboarding_on_manager(self):
        """Show the welcome and project tour over the project manager."""
        from isoxya.settings.onboarding import (
            MANAGER, WELCOME, onboarding_stage,
        )

        stage = onboarding_stage()
        if stage not in (WELCOME, MANAGER):
            return False
        manager = getattr(self, "_project_manager_window", None)
        if manager is None:
            return False
        manager.start_interface_tour(
            include_welcome=(stage == WELCOME),
            on_finish=self._on_manager_tour_finished,
            on_skip=self._skip_onboarding,
        )
        return False

    def _on_manager_tour_finished(self):
        """Carry on to the editor: now if it is open, else when it opens."""
        from isoxya.settings.onboarding import EDITOR, set_onboarding_stage

        set_onboarding_stage(EDITOR)
        editor = getattr(self, "_main_window", None)
        if editor is not None and editor.get_visible():
            editor.present()
            GLib.idle_add(self._maybe_show_editor_onboarding, editor)

    def _maybe_show_editor_onboarding(self, editor):
        """Show the editor button tour when the editor is first opened."""
        from isoxya.settings.onboarding import EDITOR, onboarding_stage

        if onboarding_stage() != EDITOR:
            return False
        editor.start_interface_tour(
            on_finish=lambda: self._on_editor_tour_finished(editor),
            on_skip=self._skip_onboarding,
        )
        return False

    def _on_editor_tour_finished(self, editor):
        """End the tour; the views explain themselves as they are opened."""
        from isoxya.settings.onboarding import DONE, set_onboarding_stage
        from isoxya.ui.view_tutorials import show_view_tutorial

        set_onboarding_stage(DONE)
        # The editor is already showing Edit, so its tutorial comes first.
        GLib.idle_add(show_view_tutorial, editor, "actions")

    @staticmethod
    def _skip_onboarding():
        """Skipping ends the tour and every view tutorial with it."""
        from isoxya.settings.onboarding import (
            DONE, mark_all_views_seen, set_onboarding_stage,
        )

        set_onboarding_stage(DONE)
        mark_all_views_seen()

    def start_onboarding(self):
        """Turn the tour on: restart it from the welcome over the manager."""
        from isoxya.settings.onboarding import (
            WELCOME, reset_views, set_onboarding_stage,
        )

        self._dismiss_tours()
        reset_views()
        set_onboarding_stage(WELCOME)
        manager = self.open_project_manager()
        GLib.idle_add(self._show_onboarding_on_manager)
        return manager

    def stop_onboarding(self):
        """Turn the tour off and take down any tour that is showing."""
        self._skip_onboarding()
        self._dismiss_tours()

    def _dismiss_tours(self):
        """Close every tour overlay without recording a stage."""
        windows = [
            getattr(self, "_project_manager_window", None),
            getattr(self, "_main_window", None),
        ]
        windows.append(getattr(windows[1], "_settings_window", None))
        for window in windows:
            tour = getattr(window, "_interface_tour", None)
            if tour is not None and not tour._closed:
                tour._close(None)


def _load_extensions():
    """Register the actions of the installed extensions.

    A problem with one must not stop the application from starting; the
    Extensions page reports it.
    """
    try:
        from isoxya.extensions.store import load_installed
        load_installed()
    except Exception as exc:
        print(f"Could not load the installed extensions: {exc}")


def main():
    from isoxya.app.logging import configure_logging

    configure_logging()
    # Windows has no application-id activation like GApplication gets from
    # D-Bus, so guard the GUI with a session-wide mutex before doing the rest
    # of the startup work.  On Linux this is a no-op.
    from isoxya.platform.single_instance import SingleInstance

    instance = SingleInstance()
    if not instance.acquire():
        # A second Windows launch hands its file arguments to the first one.
        # On Linux GApplication already does this through D-Bus.  Ignore
        # GTK/GApplication switches so they are not mistaken for project files.
        arguments = [
            argument for argument in sys.argv[1:]
            if not argument.startswith("-")
        ]
        instance.forward(arguments)
        print("Isoxya is already running.", file=sys.stderr)
        return 0
    try:
        # User provider manifests are runtime data.  Load them once here so the
        # importable provider registry stays deterministic for tests and tools.
        from isoxya.ai.providers import registry
        registry.reload_providers()
        _load_extensions()
        app = IsoxyaApp()
        instance.listen(
            app.open_paths,
            schedule=lambda callback, paths: GLib.idle_add(callback, paths))
        return app.run(sys.argv)
    finally:
        instance.release()

if __name__ == "__main__":
    sys.exit(main())
