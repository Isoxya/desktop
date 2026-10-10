# -*- coding: utf-8 -*-
"""AI provider, model and request settings form."""

import copy
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, GLib

from webstudio.app.workers import start_daemon_thread
from webstudio.settings.ui.forms.ai_prompt import PromptEditorDialog
from webstudio.settings.ui.forms.ai_provider_keys import AIProviderKeyMixin
from webstudio.ui.dialog_helpers import _call_on_saved
from webstudio.ui.shell.errors import report_status_error


class AISettingsDialog(AIProviderKeyMixin, Adw.Window):
    """Provider, model and request options for the AI actions.

    The settings are application-wide: every project uses the provider that
    is configured here.  Changes are applied the moment they are made, the
    same way the other settings pages behave.
    """

    # Shown in the model dropdown when the provider has not been asked yet.
    NO_MODELS_LABEL = "No models yet — press Fetch Models"

    def __init__(self, parent, config_dict, on_saved, host=None):
        super().__init__(transient_for=parent, modal=True)
        self.parent_window = parent
        # The window the page is actually shown in.  The dialog itself is
        # never presented, so anything that has to appear on top (an error
        # message) belongs to the host, not to this window.
        self.host = host
        self.config_dict = config_dict
        self.on_saved = on_saved
        self._loading = False
        self._model_names = []
        self._model_metadata = {}
        self._model_details_pending = set()
        self._model_details_missing = set()
        self._model_generation = 0
        self._last_provider = ""
        self._prompt_overrides = {"build": "", "agent": ""}
        self._init_api_key_state()

        self.set_default_size(560, 680)
        self.set_title("AI Settings")

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        page = Adw.PreferencesPage()
        self.page = page
        toolbar_view.set_content(page)

        self._build_provider_group(page)
        self._build_custom_provider_group(page)
        self._build_options_group(page)
        self._build_agent_group(page)
        self._build_retry_group(page)
        self._build_prompt_group(page)
        self._build_ai_actions_group(page)

        self._apply_to_widgets()

    # -- layout ---------------------------------------------------------------- #
    def _spin_row(self, title, lower, upper, step, digits=0):
        """A spin row for one numeric request option."""
        adjustment = Gtk.Adjustment(
            value=lower, lower=lower, upper=upper,
            step_increment=step, page_increment=step * 10,
        )
        row = Adw.SpinRow(adjustment=adjustment, digits=digits, numeric=True,
                          valign=Gtk.Align.CENTER)
        row.set_title(title)
        row.set_snap_to_ticks(digits == 0)
        return row

    def _build_provider_group(self, page):
        from webstudio.ai.config import PROVIDERS, provider_ids

        group = Adw.PreferencesGroup()
        group.set_title("Provider")
        group.set_description(
            "Where the prompts are sent. Local providers keep prompts on "
            "this machine; hosted providers send them to their API.")

        self.provider_ids = provider_ids()
        labels = [PROVIDERS[p]["label"] for p in self.provider_ids]
        self.provider_row = Adw.ComboRow()
        self.provider_row.set_title("Provider")
        self.provider_row.set_model(Gtk.StringList.new(labels))
        self.provider_row.connect("notify::selected", self._on_provider_changed)
        group.add(self.provider_row)

        self.url_row = Adw.EntryRow()
        self.url_row.set_title("Server URL")
        self.url_row.set_tooltip_text("The address of the AI server")
        self.url_row.connect("changed", lambda *_: self._on_setting_changed())
        group.add(self.url_row)

        self.api_key_row = Adw.PasswordEntryRow()
        self.api_key_row.set_title("API Key")
        self.api_key_row.set_tooltip_text(
            "The API key for the selected hosted provider. Stored securely "
            "in the operating-system keyring.")
        self.api_key_row.connect("changed", self._on_api_key_changed)
        # Adw.EntryRow emits "apply" when editing finishes, before a focused
        # window closes.  Flush then so a key typed just before closing is
        # not lost while the debounce is still pending.
        self.api_key_row.connect("apply", self._flush_api_key)
        self.connect("destroy", self._flush_api_key)
        group.add(self.api_key_row)

        self.model_row = Adw.ComboRow()
        self.model_row.set_title("Model")
        self.model_row.connect("notify::selected", self._on_model_changed)
        group.add(self.model_row)

        self.fetch_btn = Gtk.Button(label="Fetch Models")
        self.fetch_btn.set_valign(Gtk.Align.CENTER)
        self.fetch_btn.add_css_class("flat")
        self.fetch_btn.set_tooltip_text("Ask the provider which models it has")
        self.fetch_btn.connect("clicked", self.on_fetch_models)
        self.model_row.add_suffix(self.fetch_btn)

        page.add(group)

    def _build_custom_provider_group(self, page):
        """Offer JSON manifests for OpenAI- and Anthropic-compatible APIs."""
        from webstudio.ai.providers import registry
        group = Adw.PreferencesGroup()
        group.set_title("Custom Providers")
        group.set_description(
            "Add an OpenAI- or Anthropic-compatible service from a JSON "
            "manifest. You can import a file here or place one in the "
            "provider folder and press Reload.")
        self.import_provider_row = Adw.ActionRow()
        self.import_provider_row.set_title("Import Provider JSON…")
        self.import_provider_row.set_subtitle(
            "OpenAI-compatible or Anthropic-compatible manifest")
        self.import_provider_row.set_activatable(True)
        self.import_provider_row.set_tooltip_text(
            "Choose a .json provider manifest. It is validated and copied "
            "into the provider folder.")
        import_icon = Gtk.Image.new_from_icon_name(
            "document-open-symbolic")
        import_icon.set_valign(Gtk.Align.CENTER)
        self.import_provider_row.add_suffix(import_icon)
        self.import_provider_row.connect(
            "activated", lambda *_: self._import_provider_json())
        group.add(self.import_provider_row)
        self.provider_folder_row = Adw.ActionRow()
        self.provider_folder_row.set_title("Provider JSON Folder")
        self.provider_folder_row.set_subtitle(
            str(registry.user_provider_dir()))
        self.provider_folder_row.set_activatable(True)
        self.provider_folder_row.set_tooltip_text(
            "Open the folder that holds your provider manifests")
        self.provider_folder_row.connect(
            "activated", lambda *_: self._open_provider_folder())
        reload_button = Gtk.Button.new_from_icon_name(
            "view-refresh-symbolic")
        reload_button.set_valign(Gtk.Align.CENTER)
        reload_button.add_css_class("flat")
        reload_button.set_tooltip_text(
            "Reload provider manifests from this folder")
        reload_button.connect("clicked", self._reload_custom_providers)
        self.provider_folder_row.add_suffix(reload_button)
        group.add(self.provider_folder_row)
        self.provider_errors_row = Adw.ActionRow()
        self.provider_errors_row.set_title("Provider JSON Errors")
        self.provider_errors_row.set_visible(False)
        group.add(self.provider_errors_row)
        page.add(group)
        self._refresh_provider_errors()

    def _refresh_provider_errors(self):
        from webstudio.ai.providers import registry
        errors = registry.provider_errors()
        self.provider_errors_row.set_visible(bool(errors))
        if not errors:
            return
        if len(errors) == 1:
            self.provider_errors_row.set_subtitle(errors[0][:240])
        else:
            self.provider_errors_row.set_subtitle(
                f"{len(errors)} files were skipped")
        self.provider_errors_row.set_tooltip_text("\n\n".join(errors))

    def _open_provider_folder(self):
        from gi.repository import Gio
        from webstudio.ai.providers import registry
        try:
            folder = registry.ensure_user_provider_dir()
            Gio.AppInfo.launch_default_for_uri(
                Gio.File.new_for_path(str(folder)).get_uri(), None)
        except Exception as exc:
            self._show_error("Could Not Open Provider Folder", str(exc))

    def _import_provider_json(self):
        from webstudio.ui import file_dialogs
        file_filter = file_dialogs.filter_spec(
            "Provider JSON (*.json)", ["*.json"])
        self._provider_file_dialog = file_dialogs.open_file(
            self._transient_for(),
            "Import Provider JSON",
            file_filter,
            on_picked=self._add_provider_json,
            on_error=lambda exc: self._show_error(
                "Could Not Import Provider", str(exc)),
        )
        return self._provider_file_dialog

    def _add_provider_json(self, path):
        from webstudio.ai.providers import registry
        try:
            info = registry.install_provider_manifest(path)
        except Exception as exc:
            self._show_error("Could Not Add Provider", str(exc))
            return
        self._refresh_provider_choices(select=info["id"])
        self._refresh_provider_errors()
        self.provider_folder_row.set_subtitle(
            str(registry.user_provider_dir()))
        self.import_provider_row.set_subtitle(
            f"Added {info.get('label') or info['id']} from "
            f"{os.path.basename(str(path))}")

    def _reload_custom_providers(self, _button=None):
        from webstudio.ai.providers import registry
        before = set(self.provider_ids)
        try:
            registry.reload_providers()
        except Exception as exc:
            self._show_error("Could Not Reload Providers", str(exc))
            return
        added = [p for p in registry.provider_ids() if p not in before]
        self._refresh_provider_choices(select=added[-1] if added else None)
        self._refresh_provider_errors()
        self.provider_folder_row.set_subtitle(
            str(registry.user_provider_dir()))

    def _refresh_provider_choices(self, select=None):
        """Rebuild the provider dropdown after the registry changed."""
        from webstudio.ai.config import PROVIDERS, provider_ids
        ids = provider_ids()
        if not ids:
            return
        previous = self._current_provider()
        target = str(select or previous)
        if target not in ids:
            target = ids[0]
        if target != previous:
            self._flush_api_key()
        was_loading = self._loading
        self._loading = True
        try:
            self.provider_ids = ids
            self.provider_row.set_model(Gtk.StringList.new([
                str(PROVIDERS[p].get("label") or p) for p in ids
            ]))
            self.provider_row.set_selected(ids.index(target))
            self._last_provider = target
            if target != previous:
                # Switching to a newly added or fallback provider must not
                # keep the old service's URL, but it should show the key that
                # already belongs to the target provider.
                self.url_row.set_text("")
                self.api_key_row.set_text(self._api_key_for(target))
            self._sync_provider_widgets()
            self._clear_model_choices()
        finally:
            self._loading = was_loading
        if not was_loading:
            self._apply_config()

    def _build_options_group(self, page):
        group = Adw.PreferencesGroup()
        group.set_title("Request Options")
        group.set_description("Sent to the provider with every request.")

        self.temperature_row = self._spin_row("Temperature", 0.0, 2.0, 0.05, digits=2)
        self.top_p_row = self._spin_row("Top P", 0.0, 1.0, 0.05, digits=2)
        self.top_k_row = self._spin_row("Top K", 1, 1000, 1, digits=0)
        self.num_predict_row = self._spin_row("Max Tokens", -1, 1048576, 128, digits=0)
        self.timeout_row = self._spin_row("Timeout (seconds)", 5, 3600, 5, digits=0)

        for row in (self.temperature_row, self.top_p_row, self.top_k_row,
                    self.num_predict_row, self.timeout_row):
            row.connect("notify::value", lambda *_: self._on_setting_changed())
            group.add(row)

        page.add(group)

    def _build_agent_group(self, page):
        group = Adw.PreferencesGroup()
        group.set_title("Agent")
        group.set_description(
            "How the agent loops between model replies and tool calls.")

        self.max_rounds_row = self._spin_row(
            "Max Rounds", 0, 10000, 1, digits=0)
        self.max_rounds_row.set_subtitle("0 means unlimited")
        self.max_rounds_row.set_tooltip_text(
            "Maximum model/tool rounds before the agent must summarize. "
            "0 means unlimited.")
        self.max_rounds_row.connect(
            "notify::value", lambda *_: self._on_setting_changed())
        group.add(self.max_rounds_row)

        self.round_delay_row = self._spin_row(
            "Round Delay (seconds)", 0, 600, 0.5, digits=1)
        self.round_delay_row.set_subtitle(
            "Wait before each new model round")
        self.round_delay_row.set_tooltip_text(
            "Spaces out model requests in the agent loop. Increase this on "
            "free API tiers that rate-limit rapid requests. The first "
            "request is not delayed.")
        self.round_delay_row.connect(
            "notify::value", lambda *_: self._on_setting_changed())
        group.add(self.round_delay_row)

        self.max_tokens_per_minute_row = self._spin_row(
            "Max Tokens per Minute", 0, 10_000_000, 1000, digits=0)
        self.max_tokens_per_minute_row.set_subtitle(
            "0 disables the app-side limiter")
        self.max_tokens_per_minute_row.set_tooltip_text(
            "Keep prompt and answer tokens below your provider's per-minute "
            "cap. The agent reserves room before each model request, then "
            "waits when the last 60 seconds are too full. Set this a little "
            "below the provider's published limit.")
        self.max_tokens_per_minute_row.connect(
            "notify::value", lambda *_: self._on_setting_changed())
        group.add(self.max_tokens_per_minute_row)

        page.add(group)

    def _build_retry_group(self, page):
        """The same optional retry controls every action exposes."""
        group = Adw.PreferencesGroup()
        group.set_title("Retry")
        group.set_description(
            "Automatically retry a model request after a transient failure. "
            "A completed tool call is never repeated by these retries.")

        expander = Adw.ExpanderRow()
        expander.set_title("Retry (optional)")
        expander.set_subtitle(
            "Automatically retry this model request after a transient "
            "failure")
        expander.set_expanded(False)
        self.retry_expander = expander

        self.retry_attempts_row = self._spin_row(
            "Retry Attempts", 0, 100, 1, digits=0)
        self.retry_attempts_row.set_subtitle(
            "Extra requests after the first failure; 0 disables retries")
        self.retry_attempts_row.set_tooltip_text(
            "Extra requests after the first failure; this is not the total "
            "number of requests. 0 disables automatic retries.")
        self.retry_delay_row = self._spin_row(
            "Retry Delay (seconds)", 0, 3600, 0.5, digits=1)
        self.retry_delay_row.set_subtitle(
            "Wait before the first retry")
        self.retry_delay_row.set_tooltip_text(
            "Seconds to wait before the first retry. Later retries multiply "
            "this by the backoff and are capped by Retry Max Delay.")
        self.retry_backoff_row = self._spin_row(
            "Retry Backoff", 1, 10, 0.1, digits=1)
        self.retry_backoff_row.set_subtitle(
            "Multiplier applied after each failed attempt")
        self.retry_backoff_row.set_tooltip_text(
            "Multiplier applied to Retry Delay after each failed attempt. "
            "2 doubles the wait each time; the minimum is 1.")
        self.retry_max_delay_row = self._spin_row(
            "Retry Max Delay (seconds)", 0, 3600, 1, digits=0)
        self.retry_max_delay_row.set_subtitle(
            "Upper limit for any single wait")
        self.retry_max_delay_row.set_tooltip_text(
            "Upper limit in seconds for any single wait between attempts.")

        for row in (self.retry_attempts_row, self.retry_delay_row,
                    self.retry_backoff_row, self.retry_max_delay_row):
            row.connect("notify::value", lambda *_: self._on_setting_changed())
            expander.add_row(row)

        self.retry_on_row = Adw.EntryRow()
        self.retry_on_row.set_title("Retry On")
        self.retry_on_row.set_tooltip_text(
            "Comma-separated words or glob patterns matched against the "
            "error, e.g. timeout, http 5*, 429. Leave empty to retry every "
            "transient error.")
        self.retry_on_row.connect(
            "changed", lambda *_: self._on_setting_changed())
        expander.add_row(self.retry_on_row)

        group.add(expander)
        page.add(group)

    def _build_prompt_group(self, page):
        group = Adw.PreferencesGroup()
        group.set_title("Prompts")
        group.set_description(
            "The instructions each mode starts with. The current project and "
            "browser state is appended automatically. Leave a prompt at its "
            "default to receive app updates.")

        self.prompt_rows = {}
        for mode, title, description in (
                ("build", "Build Mode Prompt",
                 "Instructions for creating and editing the project."),
                ("agent", "Agent Mode Prompt",
                 "Instructions for working directly in the browser.")):
            row = Adw.ActionRow()
            row.set_title(title)
            row.set_subtitle(description)
            row.set_activatable(True)
            row.set_tooltip_text(f"Edit the {title.lower()}")
            icon = Gtk.Image.new_from_icon_name("document-edit-symbolic")
            icon.set_valign(Gtk.Align.CENTER)
            row.add_suffix(icon)
            row.connect(
                "activated",
                lambda *_args, mode=mode: self._open_prompt_editor(mode))
            group.add(row)
            self.prompt_rows[mode] = row

        page.add(group)

    def _build_ai_actions_group(self, page):
        group = Adw.PreferencesGroup()
        group.set_title("AI Actions")
        group.set_description(
            "The default system prompt for Prompt_AI and "
            "Extract_Fields_with_AI. An action's own system prompt takes "
            "precedence. Build and Agent mode use the prompts above.")

        self.system_prompt_row = Adw.EntryRow()
        self.system_prompt_row.set_title("Default System Prompt")
        self.system_prompt_row.set_tooltip_text(
            "Instructions that frame Prompt_AI and Extract_Fields_with_AI, "
            "e.g. 'Answer in one sentence.'")
        self.system_prompt_row.connect(
            "changed", lambda *_: self._on_setting_changed())
        group.add(self.system_prompt_row)

        page.add(group)

    # -- prompts --------------------------------------------------------------- #
    @staticmethod
    def _prompt_default(mode):
        from webstudio.ai.agent.default_prompts import (
            DEFAULT_AGENT_PROMPT, DEFAULT_BUILD_PROMPT,
        )

        return (DEFAULT_AGENT_PROMPT if mode == "agent"
                else DEFAULT_BUILD_PROMPT)

    def _sync_prompt_overrides(self):
        cfg = self.config_dict or {}
        self._prompt_overrides = {
            "build": str(cfg.get("system_prompt_build") or ""),
            "agent": str(cfg.get("system_prompt_agent") or ""),
        }
        self._refresh_prompt_rows()

    def _refresh_prompt_rows(self):
        for mode, row in self.prompt_rows.items():
            customized = bool(
                str(self._prompt_overrides.get(mode) or "").strip())
            if mode == "build":
                detail = "Instructions for creating and editing the project."
            else:
                detail = "Instructions for working directly in the browser."
            state = "Customized" if customized else "Default"
            row.set_subtitle(f"{state} — {detail}")

    def _open_prompt_editor(self, mode):
        mode = "agent" if str(mode).lower() == "agent" else "build"
        default = self._prompt_default(mode)
        current = self._prompt_overrides.get(mode) or default
        dialog = PromptEditorDialog(
            self._transient_for(),
            mode,
            current,
            default,
            lambda saved: self._save_prompt(mode, saved),
        )
        self._prompt_dialog = dialog
        dialog.present()
        return dialog

    def _save_prompt(self, mode, text):
        self._prompt_overrides[mode] = str(text or "")
        self._refresh_prompt_rows()
        self._apply_config()

    def build_page(self):
        """The settings page, reusable by the Settings window."""
        return self.page

    # -- values ---------------------------------------------------------------- #
    def _apply_to_widgets(self):
        """Show the stored config in the widgets."""
        cfg = self.config_dict or {}
        self._loading = True
        try:
            provider = str(cfg.get("provider") or "")
            if provider in self.provider_ids:
                self.provider_row.set_selected(self.provider_ids.index(provider))
            self.url_row.set_text(str(cfg.get("url") or ""))
            active = self._current_provider()
            self._last_provider = active
            self.api_key_row.set_text(self._api_key_for(
                active, str(cfg.get("api_key") or "")))
            self.system_prompt_row.set_text(str(cfg.get("system_prompt") or ""))
            self._sync_prompt_overrides()
            for row, key in ((self.temperature_row, "temperature"),
                             (self.top_p_row, "top_p"),
                             (self.top_k_row, "top_k"),
                             (self.num_predict_row, "num_predict"),
                             (self.timeout_row, "timeout")):
                try:
                    row.set_value(float(cfg.get(key) or 0))
                except (TypeError, ValueError):
                    pass

            from webstudio.ai.config import DEFAULT_AI_CONFIG
            rounds = cfg.get("max_rounds")
            if rounds is None:
                rounds = DEFAULT_AI_CONFIG["max_rounds"]
            try:
                self.max_rounds_row.set_value(int(rounds))
            except (TypeError, ValueError):
                self.max_rounds_row.set_value(
                    int(DEFAULT_AI_CONFIG["max_rounds"]))

            delay = cfg.get("round_delay")
            if delay is None:
                delay = DEFAULT_AI_CONFIG["round_delay"]
            try:
                self.round_delay_row.set_value(float(delay))
            except (TypeError, ValueError):
                self.round_delay_row.set_value(
                    float(DEFAULT_AI_CONFIG["round_delay"]))

            per_minute = cfg.get("max_tokens_per_minute")
            if per_minute is None:
                per_minute = DEFAULT_AI_CONFIG["max_tokens_per_minute"]
            try:
                self.max_tokens_per_minute_row.set_value(float(per_minute))
            except (TypeError, ValueError):
                self.max_tokens_per_minute_row.set_value(
                    float(DEFAULT_AI_CONFIG["max_tokens_per_minute"]))

            for row, key in (
                    (self.retry_attempts_row, "retry_attempts"),
                    (self.retry_delay_row, "retry_delay"),
                    (self.retry_backoff_row, "retry_backoff"),
                    (self.retry_max_delay_row, "retry_max_delay")):
                value = cfg.get(key)
                if value is None:
                    value = DEFAULT_AI_CONFIG[key]
                try:
                    row.set_value(float(value))
                except (TypeError, ValueError):
                    row.set_value(float(DEFAULT_AI_CONFIG[key]))
            self.retry_on_row.set_text(str(cfg.get("retry_on") or ""))

            self._sync_provider_widgets()
            self._last_provider = self._current_provider()
            self._set_model_choices(
                cfg.get("available_models") or [],
                str(cfg.get("model") or ""),
                cfg.get("model_metadata") or {})
        finally:
            self._loading = False

    def _current_provider(self):
        idx = self.provider_row.get_selected()
        if 0 <= idx < len(self.provider_ids):
            return self.provider_ids[idx]
        return ""

    def _sync_provider_widgets(self):
        """Show the URL and options that belong to the selected provider."""
        from webstudio.ai.config import PROVIDERS, provider_info

        provider = self._current_provider()
        info = provider_info(provider) or PROVIDERS.get(provider, {})
        current_url = self.url_row.get_text().strip()
        defaults = {
            str(item.get("default_url") or "")
            for item in PROVIDERS.values()
        }
        if not current_url or current_url in defaults:
            self.url_row.set_text(str(info.get("default_url") or ""))

        options = info.get("options") or {}
        self.api_key_row.set_visible(bool(info.get("api_key")))
        self.api_key_row.set_title(
            str(info.get("api_key_label") or "API Key"))
        self.api_key_row.set_tooltip_text(str(
            info.get("api_key_tooltip")
            or "The API key for the selected provider. Stored securely in "
               "the operating-system keyring."))
        self.top_k_row.set_visible(bool(options.get("top_k", False)))
        self.num_predict_row.set_visible(
            bool(options.get("max_tokens", True)))
        self.url_row.set_title(str(info.get("url_label") or "Server URL"))
        self.url_row.set_tooltip_text(str(
            info.get("url_tooltip") or "The address of the AI server"))

    def _clear_model_choices(self):
        was_loading = self._loading
        self._loading = True
        self._model_generation += 1
        self._model_details_pending.clear()
        self._model_details_missing.clear()
        try:
            self._model_names = []
            self._model_metadata = {}
            self.model_row.set_model(
                Gtk.StringList.new([self.NO_MODELS_LABEL]))
            self.model_row.set_selected(0)
        finally:
            self._loading = was_loading

    def _on_provider_changed(self, *_args):
        if getattr(self, "_loading", False):
            return
        provider = self._current_provider()
        previous = getattr(self, "_last_provider", "")
        if provider != previous:
            # The row still shows the previous provider's key until it is
            # loaded below, so flush it under that provider first.
            self._flush_api_key()
            self._clear_model_choices()
            self._last_provider = provider
            was_loading = self._loading
            self._loading = True
            try:
                self.api_key_row.set_text(self._api_key_for(provider))
            finally:
                self._loading = was_loading
        self._sync_provider_widgets()
        self._on_setting_changed()

    def _set_model_choices(self, models, selected="", metadata=None):
        """Fill the model dropdown, keeping the current choice selected.

        ``models`` may be names or catalog entries that also carry the
        provider's answer limits and sampling values.
        """
        current = str(selected or "")
        names = []
        details = {}
        source_metadata = metadata if isinstance(metadata, dict) else {}
        for entry in models or []:
            if isinstance(entry, dict):
                text = str(entry.get("id") or entry.get("name") or "").strip()
                item = dict(entry)
            else:
                text = str(entry or "").strip()
                stored = source_metadata.get(text)
                item = dict(stored) if isinstance(stored, dict) else {}
            if not text or text in names:
                continue
            names.append(text)
            details[text] = item
        if current and current not in names:
            names.insert(0, current)
            stored = source_metadata.get(current)
            details[current] = dict(stored) if isinstance(stored, dict) else {}

        was_loading = self._loading
        self._loading = True
        try:
            self._model_names = names
            self._model_metadata = details
            self.model_row.set_model(
                Gtk.StringList.new(names if names else [self.NO_MODELS_LABEL]))
            try:
                self.model_row.set_selected(names.index(current))
            except ValueError:
                self.model_row.set_selected(0)
        finally:
            self._loading = was_loading
        # Rebuilding the list silences the dropdown's own notification, so the
        # new choice is stored here instead.
        if not was_loading:
            selected_meta = self._model_metadata.get(self._selected_model())
            if selected_meta:
                self._apply_model_metadata(selected_meta)
            self._apply_config()
            if (self._selected_model()
                    and self._metadata_needs_details(selected_meta)):
                self._request_model_details(self._selected_model())

    def _apply_model_metadata(self, metadata):
        """Copy the provider's published limits into the request options."""
        if not isinstance(metadata, dict):
            return False
        changed = False
        was_loading = self._loading
        self._loading = True
        try:
            def integer(key, row, lower, upper):
                nonlocal changed
                value = metadata.get(key)
                if value is None:
                    return
                try:
                    number = int(value)
                except (TypeError, ValueError):
                    return
                row.set_value(max(lower, min(upper, number)))
                changed = True

            def decimal(key, row, lower, upper):
                nonlocal changed
                value = metadata.get(key)
                if value is None:
                    return
                try:
                    number = float(value)
                except (TypeError, ValueError):
                    return
                row.set_value(max(lower, min(upper, number)))
                changed = True

            if self.num_predict_row.get_visible():
                integer("max_output_tokens", self.num_predict_row, 1, 1048576)
            if self.temperature_row.get_visible():
                decimal("temperature", self.temperature_row, 0.0, 2.0)
            if self.top_p_row.get_visible():
                decimal("top_p", self.top_p_row, 0.0, 1.0)
            if self.top_k_row.get_visible():
                integer("top_k", self.top_k_row, 1, 1000)
            if self.max_tokens_per_minute_row.get_visible():
                integer(
                    "max_tokens_per_minute",
                    self.max_tokens_per_minute_row, 0, 10_000_000)
        finally:
            self._loading = was_loading
        return changed

    def _on_model_changed(self, *_args):
        """Apply the selected model's own request limits."""
        if getattr(self, "_loading", False):
            return
        model = self._selected_model()
        metadata = self._model_metadata.get(model)
        if metadata:
            self._apply_model_metadata(metadata)
        self._on_setting_changed()
        if model and self._metadata_needs_details(metadata):
            self._request_model_details(model)

    def _request_model_details(self, model):
        """Ask the provider for one model's limits, off the UI thread."""
        from webstudio.ai.client import describe_model

        model = str(model or "").strip()
        if (not model
                or model in self._model_details_pending
                or model in self._model_details_missing):
            return
        generation = self._model_generation
        config = self._collect_config(include_api_key=True)
        self._model_details_pending.add(model)

        def work():
            try:
                metadata = describe_model(config, model)
            except Exception:
                metadata = {}
            GLib.idle_add(
                self._finish_model_details, model, metadata, generation)

        start_daemon_thread(work)

    def _finish_model_details(self, model, metadata, generation):
        if generation != self._model_generation:
            return False
        self._model_details_pending.discard(model)
        if not isinstance(metadata, dict) or not metadata:
            self._model_details_missing.add(model)
            return False
        if model not in self._model_names:
            return False
        self._model_metadata[model] = dict(metadata)
        if self._selected_model() == model:
            self._apply_model_metadata(metadata)
            self._apply_config()
        return False

    def _selected_model(self):
        idx = self.model_row.get_selected()
        if 0 <= idx < len(self._model_names):
            return self._model_names[idx]
        return ""

    @staticmethod
    def _metadata_needs_details(metadata):
        """Whether the list entry lacks a limit the provider may know."""
        if not isinstance(metadata, dict):
            return True
        # The context ring needs the window even when other limits are known.
        return not metadata.get("context_window")

    def _collect_config(self, include_api_key=False):
        """Write the widget choices back into the config dict and return it.

        The saved configuration never carries the API key; it belongs in the
        keyring.  Requests made directly from the dialog (Fetch Models and
        model details) can ask for a snapshot that includes the current field.
        """
        cfg = self.config_dict
        if self.provider_ids:
            idx = self.provider_row.get_selected()
            if 0 <= idx < len(self.provider_ids):
                cfg["provider"] = self.provider_ids[idx]
        cfg["url"] = self.url_row.get_text().strip()
        cfg["api_key"] = ""
        cfg["model"] = self._selected_model()
        cfg["available_models"] = list(self._model_names)
        cfg["model_metadata"] = copy.deepcopy(self._model_metadata)
        cfg["system_prompt"] = self.system_prompt_row.get_text()
        cfg["system_prompt_build"] = self._prompt_overrides.get("build", "")
        cfg["system_prompt_agent"] = self._prompt_overrides.get("agent", "")
        cfg.pop("format", None)
        cfg["temperature"] = round(self.temperature_row.get_value(), 3)
        cfg["top_p"] = round(self.top_p_row.get_value(), 3)
        cfg["top_k"] = int(self.top_k_row.get_value())
        cfg["num_predict"] = int(self.num_predict_row.get_value())
        cfg["timeout"] = int(self.timeout_row.get_value())
        cfg["max_rounds"] = int(self.max_rounds_row.get_value())
        cfg["round_delay"] = round(
            float(self.round_delay_row.get_value()), 2)
        cfg["max_tokens_per_minute"] = int(
            self.max_tokens_per_minute_row.get_value())
        cfg["retry_attempts"] = int(self.retry_attempts_row.get_value())
        cfg["retry_delay"] = round(
            float(self.retry_delay_row.get_value()), 2)
        cfg["retry_backoff"] = round(
            float(self.retry_backoff_row.get_value()), 2)
        cfg["retry_max_delay"] = round(
            float(self.retry_max_delay_row.get_value()), 2)
        cfg["retry_on"] = self.retry_on_row.get_text().strip()
        # Return a snapshot, never the live dict: the save handler owns the
        # live one and must not have it mutated out from under it mid-write.
        snapshot = copy.deepcopy(cfg)
        if include_api_key:
            snapshot["api_key"] = self.api_key_row.get_text().strip()
        return snapshot

    # -- saving ---------------------------------------------------------------- #
    def _live_config(self):
        """The window's current AI config for this dialog, if reachable."""
        parent = self.parent_window
        if parent is None:
            return None
        return getattr(parent, "ai_config", None)

    def _apply_config(self):
        """Persist the current widget values; returns True on success."""
        new_config = self._collect_config()
        ok = _call_on_saved(self.on_saved, new_config, None) is not False
        live = self._live_config()
        if live is not None and live is not self.config_dict:
            self.config_dict = live
        self._sync_prompt_overrides()
        return ok

    def _on_setting_changed(self, *_args):
        if getattr(self, "_loading", False):
            return
        self._apply_config()

    # -- models ---------------------------------------------------------------- #
    def on_fetch_models(self, button):
        """Ask the provider which models it has, without freezing the window."""
        from webstudio.ai.config import provider_info
        from webstudio.ai.client import list_model_catalog

        if not self.url_row.get_text().strip():
            self._show_error("No Server URL",
                             "Enter the address of the AI server first.")
            return

        # A key typed just before this click may still be waiting for the
        # debounce; write it now so the request can use the keyring.
        self._flush_api_key()
        config = self._collect_config(include_api_key=True)
        info = provider_info(config.get("provider"))
        if (info.get("api_key") and not config.get("api_key")
                and not any(os.environ.get(name)
                            for name in info.get("api_key_env") or [])):
            label = str(info.get("label") or "provider")
            self._show_error(
                "No API Key",
                f"Enter the {label} API key first.")
            return
        button.set_sensitive(False)
        button.set_label("Fetching…")
        generation = self._model_generation

        def work():
            try:
                models = list_model_catalog(config)
                error = None
            except Exception as exc:
                models, error = [], str(exc)
            GLib.idle_add(
                self._finish_fetch, models, error, button, generation)

        start_daemon_thread(work)

    def _finish_fetch(self, models, error, button, generation=None):
        button.set_sensitive(True)
        button.set_label("Fetch Models")
        if generation is not None and generation != self._model_generation:
            return False
        if error:
            self._show_error("Could Not Fetch Models", error)
            return False
        first = ""
        for item in models or []:
            if isinstance(item, dict):
                first = str(item.get("id") or item.get("name") or "").strip()
            else:
                first = str(item or "").strip()
            if first:
                break
        if not first:
            self._show_error(
                "No Models Found",
                f"{self.url_row.get_text().strip()} did not report any models.")
            return False
        current = self._selected_model()
        self._set_model_choices(models, current or first)
        return False

    def _show_error(self, heading, body):
        report_status_error(
            getattr(self, "parent_window", None) or self, body, heading=heading)
        dialog = Adw.MessageDialog(transient_for=self._transient_for(),
                                   heading=heading, body=body)
        dialog.add_response("ok", "OK")
        dialog.set_default_response("ok")
        dialog.set_close_response("ok")
        dialog.present()
        self._error_dialog = dialog
        return dialog

    def _transient_for(self):
        """The window an error or prompt dialog should belong to.

        The AI settings page lives inside the Settings window, which is the
        one on screen; this window is never presented itself.
        """
        host = getattr(self, "host", None)
        if host is not None:
            return host
        return getattr(self, "parent_window", None) or self
