# -*- coding: utf-8 -*-
"""Browser and WebDriver settings form."""

import copy
import weakref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib

from isoxya.command_engine.builders import settings_command
from isoxya.projects.core.subflows import (
    SUBFLOW_TAB_SAME, normalize_subflow_resolution,
    normalize_subflow_tab_mode,
)
from isoxya.settings.defaults import DEFAULT_UI_PREFERENCES
from isoxya.settings.encoding import canonical_selector
from isoxya.settings.failure import (
    failure_max_retries, failure_retry_window, failure_wait,
    normalize_failure_behavior,
)
from isoxya.settings.success import (
    notify_on_failure, notify_on_success, normalize_success_behavior,
    success_max_restarts, success_restart_window,
)
from isoxya.settings.onboarding import (
    DONE, WELCOME, add_stage_listener, onboarding_done, set_onboarding_stage,
)
from isoxya.settings.project_resolution import (
    PROJECT_RESOLUTION_ERROR, format_project_resolution,
    normalize_project_resolution, parse_project_resolution,
    project_resolution, project_resolution_label,
)
from isoxya.ui.dialog_helpers import (
    _call_on_saved,
)
from isoxya.ui.shell.errors import report_status_error


class BrowserProfileConfigMixin:
    def _apply_config(self):
        """Persist the current widget values; returns True on success.

        Configure is command-backed.  Preferences is application-wide and
        keeps its direct save path.
        """
        if self.mode == self.MODE_PROJECT:
            return self._apply_project_config()
        new_config = self._collect_config()
        ok = _call_on_saved(self.on_saved, new_config, None) is not False
        live = self._live_config()
        if live is not None and live is not self.config_dict:
            self.config_dict = live
        return ok

    def _live_config(self):
        """The window's current config for this dialog's mode, if reachable."""
        parent = self.parent_window
        if parent is None:
            return None
        if self.mode == self.MODE_PROJECT:
            return getattr(parent, "webdriver_config", None)
        return getattr(parent, "default_webdriver_config", None)

    def _run_project_settings(self, settings, resolution_confirmed=False):
        """Apply project settings through ``settings\\set`` and re-sync.

        The re-sync is deferred to the idle loop.  A profile change can be
        started from inside a ``GtkDropDown`` popup: rebuilding that dropdown
        (and its internal ListView) synchronously while the activation signal
        is still running leaves GTK handling a destroyed list view, which
        crashes the process.  Letting the current event finish first keeps the
        widget tree intact.
        """
        runner = getattr(self.parent_window, "run_edit_command", None)
        if not callable(runner):
            return False
        line = settings_command(settings)
        context = {"from_settings_dialog": True}
        if resolution_confirmed:
            context["project_resolution_confirmed"] = True
        ok = runner(line, context=context)
        self._schedule_sync_from_window()
        return bool(ok)

    def on_resolution_applied(self, row):
        """Validate and apply a new project resolution from the entry row."""
        if getattr(self, "_loading", False):
            return
        from isoxya.browser.config import normalize_project_config

        live = normalize_project_config(self._live_config())
        old = project_resolution(live)
        old_label = project_resolution_label(live)
        parsed = parse_project_resolution(row.get_text())
        if parsed is None:
            row.set_text(old_label)
            report_status_error(
                self, PROJECT_RESOLUTION_ERROR,
                heading="Invalid Project Resolution")
            dialog = Adw.MessageDialog(
                transient_for=getattr(self, "parent_window", None) or self,
                heading="Invalid Project Resolution",
                body=PROJECT_RESOLUTION_ERROR,
            )
            dialog.add_response("ok", "OK")
            dialog.set_default_response("ok")
            dialog.set_close_response("ok")
            dialog.present()
            self._resolution_error_dialog = dialog
            return
        if parsed == old:
            row.set_text(project_resolution_label(live))
            return

        new_text = format_project_resolution(*parsed)
        parent = getattr(self, "parent_window", None) or self
        from isoxya.ui.shell.project_resolution_warning import (
            present_project_resolution_warning, project_hard_action_names,
        )

        names = project_hard_action_names(
            getattr(self, "parent_window", None))
        if names:
            if getattr(self, "_resolution_warning_open", False):
                row.set_text(old_label)
                return
            self._resolution_warning_open = True

            def finish(confirmed):
                self._resolution_warning_open = False
                if confirmed:
                    if not self._run_project_settings(
                            [("project_resolution", new_text)],
                            resolution_confirmed=True):
                        self._sync_from_window()
                else:
                    self._sync_from_window()

            present_project_resolution_warning(
                parent, old, parsed, names,
                lambda: finish(True), lambda: finish(False))
            return
        if not self._run_project_settings(
                [("project_resolution", new_text)]):
            self._sync_from_window()

    def _schedule_sync_from_window(self):
        """Coalesce a re-sync until the current GTK signal has finished."""
        if getattr(self, "_sync_from_window_id", None) is not None:
            return
        self._sync_from_window_id = GLib.idle_add(
            self._sync_from_window_idle)

    def _sync_from_window_idle(self):
        self._sync_from_window_id = None
        self._sync_from_window()
        return False

    def _watch_tour_stage(self, row):
        """Keep the tour switch in step with the saved tour stage.

        The tour finishes on its own, possibly while this page is cached in
        the Settings window, so the switch has to follow the stage live.
        """
        row_ref = weakref.ref(row)

        def on_stage(_stage):
            target = row_ref()
            if target is None:
                return False
            wanted = not onboarding_done()
            if target.get_active() != wanted:
                self._tour_syncing = True
                try:
                    target.set_active(wanted)
                finally:
                    self._tour_syncing = False
            return True

        add_stage_listener(on_stage)

    def _on_tour_toggled(self, row, _pspec=None):
        """Turning the tour on starts it everywhere; off stops it."""
        if getattr(self, "_tour_syncing", False):
            return
        editor = getattr(self, "parent_window", None)
        app = editor.get_application() if editor is not None else None
        if not row.get_active():
            stop = getattr(app, "stop_onboarding", None)
            if callable(stop):
                stop()
            else:
                set_onboarding_stage(DONE)
            return
        # The tour begins on the project manager, so Settings steps aside.
        settings = getattr(editor, "_settings_window", None)
        if settings is not None:
            try:
                settings.close()
            except Exception:
                pass
        start = getattr(app, "start_onboarding", None)
        if callable(start):
            start()
        else:
            set_onboarding_stage(WELCOME)

    def _apply_project_config(self):
        """Turn the changed project widgets into one ``settings\\set`` line."""
        if getattr(self, "_loading", False):
            return True
        from isoxya.browser.config import normalize_project_config

        live = normalize_project_config(self._live_config())
        settings = []

        profile = self._selected_profile_name()
        if (profile is not None
                and profile != self._live_profile_name(live)):
            settings.append(("profile", profile))

        selector_index = self.selector_dropdown.get_selected()
        selector = (self.selectors_list[selector_index]
                    if 0 <= selector_index < len(self.selectors_list)
                    else self.selectors_list[0])
        live_selector = (canonical_selector(
            live.get("default_selector")) or self.selectors_list[0])
        if selector != live_selector:
            settings.append(("default_selector", selector))

        failure_index = self.failure_row.get_selected()
        failure = (self.failure_values[failure_index]
                   if 0 <= failure_index < len(self.failure_values)
                   else self.failure_values[0])
        live_failure = normalize_failure_behavior(
            live.get("on_run_end_fail"))
        if failure != live_failure:
            settings.append(("on_run_end_fail", failure))

        retry_row = getattr(self, "failure_retry_count_row", None)
        if retry_row is not None:
            retries = int(retry_row.get_value())
            if retries != failure_max_retries(live):
                settings.append(("failure_max_retries", str(retries)))

        window_row = getattr(self, "failure_retry_window_row", None)
        if window_row is not None:
            window = int(window_row.get_value())
            if window != failure_retry_window(live):
                settings.append(("failure_retry_window", str(window)))

        wait_row = getattr(self, "failure_wait_row", None)
        if wait_row is not None:
            wait = int(wait_row.get_value())
            if wait != failure_wait(live):
                settings.append(("failure_wait", str(wait)))

        success_row = getattr(self, "success_row", None)
        if success_row is not None:
            success_index = success_row.get_selected()
            success = (self.success_values[success_index]
                       if 0 <= success_index < len(self.success_values)
                       else self.success_values[0])
            live_success = normalize_success_behavior(
                live.get("on_run_end_success"))
            if success != live_success:
                settings.append(("on_run_end_success", success))

        restart_row = getattr(self, "success_restart_count_row", None)
        if restart_row is not None:
            restarts = int(restart_row.get_value())
            if restarts != success_max_restarts(live):
                settings.append(("success_max_restarts", str(restarts)))

        restart_window_row = getattr(
            self, "success_restart_window_row", None)
        if restart_window_row is not None:
            restart_window = int(restart_window_row.get_value())
            if restart_window != success_restart_window(live):
                settings.append((
                    "success_restart_window", str(restart_window)))

        for key, row, getter in (
                ("notify_on_success", self.notify_on_success_row,
                 notify_on_success),
                ("notify_on_failure", self.notify_on_failure_row,
                 notify_on_failure)):
            active = bool(row.get_active())
            if active != getter(live):
                settings.append((key, "true" if active else "false"))

        # Execution limits and recovery options are application-wide
        # Preferences, not project settings, so they are absent here.
        if not settings:
            return True
        return self._run_project_settings(settings)

    def _sync_from_window(self):
        """Show the live project values after a command (or a refusal)."""
        from isoxya.browser.config import normalize_project_config

        parent = self.parent_window
        live = self._live_config()
        if self.mode == self.MODE_PROJECT and isinstance(live, dict):
            live = normalize_project_config(live)
        if isinstance(live, dict) and self.config_dict is not live:
            self.config_dict.clear()
            self.config_dict.update(copy.deepcopy(live))

        if self.mode == self.MODE_PROJECT:
            name_getter = getattr(parent, "project_name", None)
            if callable(name_getter):
                self.project_name = str(name_getter() or "")
                self._set_name_text(self.project_name)
                self.set_title(
                    f"Configure — Subflow: {self.project_name}"
                    if getattr(self, "is_subflow", False)
                    else f"Configure — {self.project_name}")
                self.project_path = str(
                    getattr(parent, "state_file_path", "") or "")
            locked_getter = getattr(parent, "edits_locked", None)
            locked = (bool(locked_getter()) if callable(locked_getter)
                      else bool(getattr(parent, "project_locked", False)))
            self._project_locked = locked
            self.sync_lock_switch(locked)

        self._loading = True
        try:
            if isinstance(live, dict):
                index = 0
                for position, browser in enumerate(self.available_browsers):
                    if self._same_browser(browser, live):
                        index = position
                        break
                else:
                    for position, browser in enumerate(self.available_browsers):
                        if (str(browser.get("name") or "")
                                == str(live.get("browser") or "")
                                and str(browser.get("type") or "")
                                == str(live.get("browser_type") or "")):
                            index = position
                            break
                if self.browser_dropdown.get_selected() != index:
                    self.browser_dropdown.set_selected(index)
            self.populate_profile_list()
            if getattr(self, "is_subflow", False):
                try:
                    self.subflow_tab_mode = (
                        normalize_subflow_tab_mode(getattr(
                            parent, "subflow_tab_mode", None))
                        or SUBFLOW_TAB_SAME)
                except Exception:
                    self.subflow_tab_mode = SUBFLOW_TAB_SAME
                self.subflow_tab_profile = str(
                    getattr(parent, "subflow_tab_profile", None) or "")
                try:
                    self.subflow_resolution = normalize_subflow_resolution(
                        getattr(parent, "subflow_resolution", None))
                except Exception:
                    self.subflow_resolution = None
                self._sync_subflow_resolution_row()
                mode_row = getattr(self, "subflow_tab_mode_row", None)
                if mode_row is not None:
                    try:
                        mode_index = self._subflow_tab_mode_values.index(
                            self.subflow_tab_mode)
                    except ValueError:
                        mode_index = 0
                    mode_row.set_selected(mode_index)
                self.populate_subflow_profile_list()
            selector = (canonical_selector(
                (live or {}).get("default_selector"))
                or self.selectors_list[0])
            try:
                self.selector_dropdown.set_selected(
                    self.selectors_list.index(selector))
            except ValueError:
                self.selector_dropdown.set_selected(0)
            resolution_row = getattr(self, "resolution_row", None)
            if resolution_row is not None:
                resolution_row.set_text(project_resolution_label(live))
            failure = normalize_failure_behavior(
                (live or {}).get("on_run_end_fail"))
            try:
                self.failure_row.set_selected(
                    self.failure_values.index(failure))
            except ValueError:
                self.failure_row.set_selected(0)
            self._sync_failure_retry_sensitivity()
            retry_row = getattr(self, "failure_retry_count_row", None)
            if retry_row is not None:
                retry_row.set_value(failure_max_retries(live))
            window_row = getattr(self, "failure_retry_window_row", None)
            if window_row is not None:
                window_row.set_value(failure_retry_window(live))
            wait_row = getattr(self, "failure_wait_row", None)
            if wait_row is not None:
                wait_row.set_value(failure_wait(live))
            success_row = getattr(self, "success_row", None)
            if success_row is not None:
                success = normalize_success_behavior(
                    (live or {}).get("on_run_end_success"))
                try:
                    success_row.set_selected(
                        self.success_values.index(success))
                except ValueError:
                    success_row.set_selected(0)
                self._sync_success_restart_sensitivity()
            restart_row = getattr(self, "success_restart_count_row", None)
            if restart_row is not None:
                restart_row.set_value(success_max_restarts(live))
            restart_window_row = getattr(
                self, "success_restart_window_row", None)
            if restart_window_row is not None:
                restart_window_row.set_value(success_restart_window(live))
            notify_success_row = getattr(
                self, "notify_on_success_row", None)
            if notify_success_row is not None:
                notify_success_row.set_active(notify_on_success(live))
            notify_failure_row = getattr(
                self, "notify_on_failure_row", None)
            if notify_failure_row is not None:
                notify_failure_row.set_active(notify_on_failure(live))
            if self.mode == self.MODE_APP:
                try:
                    self.max_loop_row.set_value(int(
                        (live or {}).get("max_loop_iterations", 10000)))
                except (TypeError, ValueError):
                    self.max_loop_row.set_value(10000)
                try:
                    self.run_timeout_row.set_value(int(
                        (live or {}).get("run_timeout", 0)))
                except (TypeError, ValueError):
                    self.run_timeout_row.set_value(0)
                self.run_journal_row.set_active(bool(
                    (live or {}).get("run_journal", False)))
                self.failure_snapshots_row.set_active(bool(
                    (live or {}).get("failure_snapshots", False)))
            ui_live = getattr(parent, "ui_preferences", None)
            thumbnail_switch = getattr(self, "thumbnail_switch", None)
            if thumbnail_switch is not None and isinstance(ui_live, dict):
                thumbnail_switch.set_active(bool(ui_live.get(
                    "show_variable_thumbnails",
                    DEFAULT_UI_PREFERENCES["show_variable_thumbnails"])))
            debug_switch = getattr(self, "debug_options_row", None)
            if debug_switch is not None and isinstance(ui_live, dict):
                debug_switch.set_active(bool(ui_live.get(
                    "debug_options",
                    DEFAULT_UI_PREFERENCES["debug_options"])))
            self._refresh_triggers_summary()
        finally:
            self._loading = False

    def _collect_config(self):
        """Write the application-wide widget choices back and return them.

        Browser, profile and selector widgets are project-only.  They are not
        part of Preferences, so this method deliberately ignores them even
        though the shared form class still constructs them.
        """
        cfg = self.config_dict
        cfg["max_loop_iterations"] = int(self.max_loop_row.get_value())
        cfg["run_timeout"] = int(self.run_timeout_row.get_value())
        cfg["run_journal"] = bool(self.run_journal_row.get_active())
        cfg["failure_snapshots"] = bool(
            self.failure_snapshots_row.get_active())
        # Return a snapshot, never the live dict: the save handler owns the live
        # one and must not have it mutated out from under it mid-write.
        return copy.deepcopy(cfg)

    def on_reset_settings_clicked(self, button):
        confirm_dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Restore Default Settings?",
            body="This resets AI, execution, recorder, and interface settings "
                 "and removes saved AI API keys. Projects, browser profiles, "
                 "recent projects, and custom provider files are kept."
        )
        confirm_dialog.add_response("cancel", "Cancel")
        confirm_dialog.add_response("restore", "Restore Settings")
        confirm_dialog.set_response_appearance(
            "restore", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_response(dialog, response_id):
            if response_id == "restore" and callable(self.on_reset_settings):
                self.on_reset_settings()
                self._sync_from_window()

        confirm_dialog.connect("response", on_response)
        confirm_dialog.present()

    def on_reset_clicked(self, button):
        confirm_dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Reset Application?",
            body="This permanently deletes all Isoxya data: imported "
                 "projects and their subflows, browser profiles, settings, "
                 "and saved secrets. A backup of your Isoxya data is saved "
                 "to Downloads first."
        )
        confirm_dialog.add_response("cancel", "Cancel")
        confirm_dialog.add_response("reset", "Reset Everything")
        confirm_dialog.set_response_appearance("reset", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_response(dialog, response_id):
            if response_id == "reset":
                self.on_reset()
                self.close()

        confirm_dialog.connect("response", on_response)
        confirm_dialog.present()
