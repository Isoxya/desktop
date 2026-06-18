# -*- coding: utf-8 -*-
"""AI provider, model and request settings form."""

import copy
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, GLib

from webstudio.app.workers import start_daemon_thread
from webstudio.ui.dialog_helpers import _call_on_saved


class AISettingsDialog(Adw.Window):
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
        self._last_provider = ""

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
        self._build_options_group(page)
        self._build_agent_group(page)
        self._build_prompt_group(page)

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
            "The API key for the selected hosted provider. Stored in the "
            "application settings.")
        self.api_key_row.connect("changed", lambda *_: self._on_setting_changed())
        group.add(self.api_key_row)

        self.model_row = Adw.ComboRow()
        self.model_row.set_title("Model")
        self.model_row.connect("notify::selected", self._on_setting_changed)
        group.add(self.model_row)

        self.fetch_btn = Gtk.Button(label="Fetch Models")
        self.fetch_btn.set_valign(Gtk.Align.CENTER)
        self.fetch_btn.add_css_class("flat")
        self.fetch_btn.set_tooltip_text("Ask the provider which models it has")
        self.fetch_btn.connect("clicked", self.on_fetch_models)
        self.model_row.add_suffix(self.fetch_btn)

        page.add(group)

    def _build_options_group(self, page):
        group = Adw.PreferencesGroup()
        group.set_title("Request Options")
        group.set_description(
            "Sent to the provider with every request. Agent tool calls use "
            "at least 8192 tokens of context.")
        self.options_group = group

        self.temperature_row = self._spin_row("Temperature", 0.0, 2.0, 0.05, digits=2)
        self.top_p_row = self._spin_row("Top P", 0.0, 1.0, 0.05, digits=2)
        self.top_k_row = self._spin_row("Top K", 1, 1000, 1, digits=0)
        self.num_ctx_row = self._spin_row("Context Size", 256, 1048576, 256, digits=0)
        self.num_predict_row = self._spin_row("Max Tokens", -1, 1048576, 128, digits=0)
        self.repeat_penalty_row = self._spin_row("Repeat Penalty", 0.0, 2.0, 0.05, digits=2)
        self.seed_row = self._spin_row("Seed", -1, 2147483647, 1, digits=0)
        self.timeout_row = self._spin_row("Timeout (seconds)", 5, 3600, 5, digits=0)

        for row in (self.temperature_row, self.top_p_row, self.top_k_row,
                    self.num_ctx_row, self.num_predict_row,
                    self.repeat_penalty_row, self.seed_row, self.timeout_row):
            row.connect("notify::value", lambda *_: self._on_setting_changed())
            group.add(row)

        self.thinking_values = ("auto", "low", "medium", "high")
        self.thinking_row = Adw.ComboRow()
        self.thinking_row.set_title("Thinking Level")
        self.thinking_row.set_tooltip_text(
            "How much Gemini reasons before answering. Low is the fastest; "
            "Medium and High can improve complex answers. Automatic uses the "
            "provider's default. Applies to Gemini 3.8 Flash and Gemini 4.")
        self.thinking_row.set_model(Gtk.StringList.new([
            "Automatic", "Low (fastest)", "Medium", "High (most thorough)",
        ]))
        self.thinking_row.connect(
            "notify::selected", lambda *_: self._on_setting_changed())
        group.add(self.thinking_row)

        self.keep_alive_row = Adw.EntryRow()
        self.keep_alive_row.set_title("Keep Alive")
        self.keep_alive_row.set_tooltip_text(
            "How long the model stays loaded, e.g. 5m. Empty uses the provider's own default.")
        self.keep_alive_row.connect("changed", lambda *_: self._on_setting_changed())
        group.add(self.keep_alive_row)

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

        page.add(group)

    def _build_prompt_group(self, page):
        group = Adw.PreferencesGroup()
        group.set_title("Prompt")
        group.set_description("Sent along with every prompt.")

        self.system_prompt_row = Adw.EntryRow()
        self.system_prompt_row.set_title("System Prompt")
        self.system_prompt_row.set_tooltip_text(
            "Instructions that frame every prompt, e.g. 'Answer in one sentence.'")
        self.system_prompt_row.connect("changed", lambda *_: self._on_setting_changed())
        group.add(self.system_prompt_row)

        page.add(group)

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
            self.api_key_row.set_text(str(cfg.get("api_key") or ""))
            self.keep_alive_row.set_text(str(cfg.get("keep_alive") or ""))
            self.system_prompt_row.set_text(str(cfg.get("system_prompt") or ""))
            level = str(cfg.get("thinking_level") or "low").strip().lower()
            try:
                self.thinking_row.set_selected(
                    self.thinking_values.index(level))
            except ValueError:
                self.thinking_row.set_selected(1)

            for row, key in ((self.temperature_row, "temperature"),
                             (self.top_p_row, "top_p"),
                             (self.top_k_row, "top_k"),
                             (self.num_ctx_row, "num_ctx"),
                             (self.num_predict_row, "num_predict"),
                             (self.repeat_penalty_row, "repeat_penalty"),
                             (self.seed_row, "seed"),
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

            self._sync_provider_widgets()
            self._last_provider = self._current_provider()
            self._set_model_choices(cfg.get("available_models") or [],
                                    str(cfg.get("model") or ""))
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
            or "The API key for the selected provider. Stored in the "
               "application settings."))
        self.keep_alive_row.set_visible(bool(options.get("keep_alive")))
        self.num_ctx_row.set_visible(bool(options.get("num_ctx")))
        self.repeat_penalty_row.set_visible(
            bool(options.get("repeat_penalty")))
        self.top_k_row.set_visible(bool(options.get("top_k", True)))
        self.seed_row.set_visible(bool(options.get("seed", True)))
        self.num_predict_row.set_visible(
            bool(options.get("max_tokens", True)))
        self.thinking_row.set_visible(bool(options.get("thinking_level")))
        self.url_row.set_title(str(info.get("url_label") or "Server URL"))
        self.url_row.set_tooltip_text(str(
            info.get("url_tooltip") or "The address of the AI server"))
        description = "Sent to the provider with every request."
        if options.get("num_ctx"):
            description += (
                " Agent tool calls use at least 8192 tokens of context.")
        self.options_group.set_description(description)

    def _clear_model_choices(self):
        was_loading = self._loading
        self._loading = True
        try:
            self._model_names = []
            self.model_row.set_model(
                Gtk.StringList.new([self.NO_MODELS_LABEL]))
            self.model_row.set_selected(0)
        finally:
            self._loading = was_loading

    def _on_provider_changed(self, *_args):
        if getattr(self, "_loading", False):
            return
        provider = self._current_provider()
        self._sync_provider_widgets()
        if provider != getattr(self, "_last_provider", ""):
            self._clear_model_choices()
            self._last_provider = provider
        self._on_setting_changed()

    def _set_model_choices(self, names, selected=""):
        """Fill the model dropdown, keeping the current choice selected."""
        models = []
        for name in names or []:
            text = str(name)
            if text and text not in models:
                models.append(text)
        current = str(selected or "")
        if current and current not in models:
            models.insert(0, current)

        was_loading = self._loading
        self._loading = True
        try:
            self._model_names = models
            self.model_row.set_model(
                Gtk.StringList.new(models if models else [self.NO_MODELS_LABEL]))
            try:
                self.model_row.set_selected(models.index(current))
            except ValueError:
                self.model_row.set_selected(0)
        finally:
            self._loading = was_loading
        # Rebuilding the list silences the dropdown's own notification, so the
        # new choice is stored here instead.
        if not was_loading:
            self._apply_config()

    def _selected_model(self):
        idx = self.model_row.get_selected()
        if 0 <= idx < len(self._model_names):
            return self._model_names[idx]
        return ""

    def _collect_config(self):
        """Write the widget choices back into the config dict and return it."""
        cfg = self.config_dict
        if self.provider_ids:
            idx = self.provider_row.get_selected()
            if 0 <= idx < len(self.provider_ids):
                cfg["provider"] = self.provider_ids[idx]
        cfg["url"] = self.url_row.get_text().strip()
        cfg["api_key"] = self.api_key_row.get_text().strip()
        cfg["model"] = self._selected_model()
        cfg["available_models"] = list(self._model_names)
        cfg["system_prompt"] = self.system_prompt_row.get_text()
        cfg.pop("format", None)
        cfg["keep_alive"] = self.keep_alive_row.get_text().strip()
        cfg["temperature"] = round(self.temperature_row.get_value(), 3)
        cfg["top_p"] = round(self.top_p_row.get_value(), 3)
        cfg["top_k"] = int(self.top_k_row.get_value())
        cfg["num_ctx"] = int(self.num_ctx_row.get_value())
        cfg["num_predict"] = int(self.num_predict_row.get_value())
        cfg["repeat_penalty"] = round(self.repeat_penalty_row.get_value(), 3)
        cfg["seed"] = int(self.seed_row.get_value())
        cfg["timeout"] = int(self.timeout_row.get_value())
        cfg["max_rounds"] = int(self.max_rounds_row.get_value())
        cfg["round_delay"] = round(
            float(self.round_delay_row.get_value()), 2)
        idx = self.thinking_row.get_selected()
        if 0 <= idx < len(self.thinking_values):
            cfg["thinking_level"] = self.thinking_values[idx]
        # Return a snapshot, never the live dict: the save handler owns the
        # live one and must not have it mutated out from under it mid-write.
        return copy.deepcopy(cfg)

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
        return ok

    def _on_setting_changed(self, *_args):
        if getattr(self, "_loading", False):
            return
        self._apply_config()

    # -- models ---------------------------------------------------------------- #
    def on_fetch_models(self, button):
        """Ask the provider which models it has, without freezing the window."""
        from webstudio.ai.config import provider_info
        from webstudio.ai.client import list_models

        if not self.url_row.get_text().strip():
            self._show_error("No Server URL",
                             "Enter the address of the AI server first.")
            return

        config = self._collect_config()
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

        def work():
            try:
                models = list_models(config)
                error = None
            except Exception as exc:
                models, error = [], str(exc)
            GLib.idle_add(self._finish_fetch, models, error, button)

        start_daemon_thread(work)

    def _finish_fetch(self, models, error, button):
        button.set_sensitive(True)
        button.set_label("Fetch Models")
        if error:
            self._show_error("Could Not Fetch Models", error)
            return False
        if not models:
            self._show_error(
                "No Models Found",
                f"{self.url_row.get_text().strip()} did not report any models.")
            return False
        current = self._selected_model()
        self._set_model_choices(models, current or models[0])
        return False

    def _show_error(self, heading, body):
        dialog = Adw.MessageDialog(transient_for=self._transient_for(),
                                   heading=heading, body=body)
        dialog.add_response("ok", "OK")
        dialog.set_default_response("ok")
        dialog.set_close_response("ok")
        dialog.present()
        self._error_dialog = dialog
        return dialog

    def _transient_for(self):
        """The window an error dialog should belong to.

        The AI settings page lives inside the Settings window, which is the
        one on screen; this window is never presented itself.
        """
        host = getattr(self, "host", None)
        return host if host is not None else self
