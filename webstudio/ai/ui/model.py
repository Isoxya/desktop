# -*- coding: utf-8 -*-
"""Calling the provider and streaming the model answer."""

import threading
import time
from urllib.parse import urlparse

from gi.repository import GLib

from webstudio.ai import rate_limit
from webstudio.ai import retry as ai_retry
from webstudio.ai.agent.prompts import build_system_prompt
from webstudio.ai.agent.tools.specs import tool_specs
from webstudio.ai.config import tool_calls_require_signatures
from webstudio.app.workers import start_daemon_thread
from webstudio.secrets import redact_value




class AIModelMixin:
    """Calls the provider and maintains the model status line."""

    @staticmethod
    def _ai_retryable_error(error, config=None):
        """Whether the configured policy retries this error."""
        policy = ai_retry.retry_config(config)
        return ai_retry.retryable_error(error, policy.codes)

    def _ai_config_summary(self):
        """The provider, model, and endpoint the chat is currently using."""
        from webstudio.ai import client as ai_module

        config = ai_module.normalize_config(
            getattr(self, "ai_config", None) or {})
        provider = str(config.get("provider") or ai_module.PROVIDER_OLLAMA)
        return (
            config,
            provider,
            ai_module.provider_label(provider),
            str(config.get("model") or "").strip(),
            str(config.get("url") or "").strip(),
        )

    @staticmethod
    def _ai_endpoint_name(url):
        text = str(url or "").strip()
        if not text:
            return ""
        parsed = urlparse(text if "://" in text else f"http://{text}")
        return parsed.netloc or text

    def _ai_model_wait_text(self, elapsed=0):
        """Say who is being contacted and which model is being waited on."""
        _, _, label, model, url = self._ai_config_summary()
        if not model:
            return (f"No model is selected for {label}. Choose a model in "
                    "AI settings before sending a message.")
        endpoint = self._ai_endpoint_name(url)
        where = f" at {endpoint}" if endpoint else ""
        if elapsed < 5:
            return f"Contacting {label}{where} for model “{model}”…"
        return (
            f"Still waiting for {label} model “{model}” after "
            f"{int(elapsed)}s.\n"
            "Check your connection and that the model name in AI settings "
            "is correct."
        )

    def _ai_model_answering_text(self):
        _, _, label, model, _ = self._ai_config_summary()
        if not model:
            return f"{label} is answering…"
        return f"{label} is answering with “{model}”…"

    def _ai_start_model_wait_status(self, reset=False):
        """Show a live status line while a model request is outstanding."""
        if not self._ai_chat_ready():
            return False
        if (reset
                or getattr(self, "_ai_status_phase", None) != "waiting"
                or getattr(self, "_ai_status_wait_started", None) is None):
            self._ai_status_wait_started = time.monotonic()
            self._ai_status_phase = "waiting"
        elapsed = int(
            time.monotonic() - self._ai_status_wait_started)
        self._set_ai_status(self._ai_model_wait_text(elapsed))
        self._ai_schedule_status_tick()
        return False

    def _ai_schedule_status_tick(self):
        if getattr(self, "_ai_status_timer_id", None) is not None:
            return
        self._ai_status_timer_id = GLib.timeout_add_seconds(
            1, self._ai_tick_model_status)

    def _ai_tick_model_status(self):
        self._ai_status_timer_id = None
        if (not getattr(self, "ai_busy", False)
                or getattr(self, "_ai_status_phase", None) != "waiting"
                or getattr(self, "_ai_status_wait_started", None) is None):
            return False
        elapsed = int(
            time.monotonic() - self._ai_status_wait_started)
        self._set_ai_status(self._ai_model_wait_text(elapsed))
        self._ai_schedule_status_tick()
        return False

    def _ai_stop_model_wait_status(self):
        timer_id = getattr(self, "_ai_status_timer_id", None)
        if timer_id is not None:
            try:
                GLib.source_remove(timer_id)
            except Exception:
                pass
        self._ai_status_timer_id = None
        self._ai_status_phase = None
        self._ai_status_wait_started = None

    def _ai_mark_model_answering(self):
        if getattr(self, "_ai_status_phase", None) != "waiting":
            return
        self._ai_status_phase = "streaming"
        self._set_ai_status(self._ai_model_answering_text())

    def _ai_describe_error(self, error):
        """Turn a provider error into a sentence that says what to check."""
        from webstudio.ai import client as ai_module

        _, provider, label, model, url = self._ai_config_summary()
        raw = str(error or "").strip() or "Unknown error."
        text = raw.lower()
        endpoint = self._ai_endpoint_name(url)
        if not model:
            hint = f"No model is selected for {label}."
        elif any(token in text for token in (
                "401", "403", "api key", "unauthorized",
                "permission denied", "invalid key")):
            hint = f"{label} rejected the API key. Check it in AI settings."
        elif "request too large" in text or "payload too large" in text:
            parsed = rate_limit.parse_request_too_large(raw)
            if parsed:
                requested = (f" This request needed about "
                             f"{parsed['requested']:,}."
                             if parsed["requested"] else "")
                hint = (
                    f"{label} rejects a single request larger than "
                    f"{parsed['limit']:,} tokens (prompt plus answer)."
                    f"{requested} Lower Max Tokens in AI Settings, shorten "
                    "the conversation, or use a model with a larger limit.")
            else:
                hint = (
                    f"{label} rejected the request as too large. Lower Max "
                    "Tokens in AI Settings or shorten the conversation.")
        elif any(token in text for token in (
                "404", "not found", "does not exist", "unknown model",
                "model_not_found")):
            hint = f"{label} could not find the model “{model}”."
            if provider == ai_module.PROVIDER_OLLAMA:
                hint += (f" Pull it with `ollama pull {model}` or check "
                         "the model name.")
            else:
                hint += " Check the model name in AI settings."
        elif any(token in text for token in (
                "could not reach", "connection refused", "connection error",
                "connection failed", "failed to connect",
                "failed to establish", "name or service not known",
                "network is unreachable", "offline", "connection reset",
                "connection aborted")):
            where = f" at {endpoint}" if endpoint else ""
            hint = (f"Could not connect to {label}{where}. Check your "
                    "network and that the server is running.")
        elif any(token in text for token in ("timed out", "timeout")):
            hint = (f"{label} did not respond in time. It may be offline "
                    "or the model may still be loading.")
        else:
            hint = f"{label} could not answer with model “{model}”."
        return f"{hint}\n\nDetails: {raw}"

    def _ai_show_run_status(self):
        run = getattr(self, "ai_run", None)
        if not isinstance(run, dict):
            return
        status = str(run.get("status") or "")
        pending = self._ai_pending_tool_messages()
        if (status == "question"
                or any(str(entry.get("status") or "") == "awaiting_answer"
                       for entry in pending)):
            self._ai_stop_model_wait_status()
            text = "Waiting for your answer…"
        elif (status == "approval"
                or any(str(entry.get("status") or "") == "awaiting_approval"
                       for entry in pending)):
            self._ai_stop_model_wait_status()
            text = "Waiting for approval…"
        elif status == "tools":
            self._ai_stop_model_wait_status()
            text = "Running the commands…"
        elif status == "interrupted":
            self._ai_stop_model_wait_status()
            text = "Continuing after an interruption…"
        elif status == "error":
            self._ai_stop_model_wait_status()
            text = (getattr(self, "_ai_status_text", "")
                    or "The model could not continue. Check the AI settings.")
        else:
            if getattr(self, "_ai_status_phase", None) == "streaming":
                text = self._ai_model_answering_text()
            else:
                self._ai_start_model_wait_status()
                return
        self._set_ai_status(text)

    def _ai_prepare_tool_calls(self, calls, run_id=None):
        """Save every call in a model reply before the first one runs.

        A crash between two calls in the same batch can then finish the batch
        instead of losing the calls that had not started yet.
        """
        if (run_id is not None
                and run_id != getattr(self, "_ai_run_id", None)):
            return
        for call in calls or []:
            if not isinstance(call, dict):
                continue
            name = str(call.get("name") or "").strip()
            arguments = call.get("arguments")
            if not isinstance(arguments, dict):
                arguments = {}
            arguments = redact_value(arguments)
            extra_content = call.get("extra_content")
            call_id = str(call.get("id") or "").strip()
            message = self._ai_pending_tool_message(call_id)
            if message is None:
                if not call_id or any(
                        str(entry.get("role") or "") == "tool"
                        and str(entry.get("id") or "") == call_id
                        for entry in (getattr(self, "ai_chat", None) or [])):
                    call_id = self._ai_new_tool_call_id(run_id)
                call["id"] = call_id
                message = self._ai_make_tool_message(
                    call_id, name, arguments, "pending", "", None,
                    extra_content=extra_content)
                message["run_id"] = str(run_id)
                message["summary"] = self._ai_tool_summary(message)
                self.ai_chat.append(message)
                self._add_ai_tool_message(message)
            else:
                message["name"] = name
                message["arguments"] = redact_value(arguments)
                if (isinstance(extra_content, dict) and extra_content
                        and not message.get("extra_content")):
                    message["extra_content"] = extra_content
                message["run_id"] = str(run_id)
                message["summary"] = self._ai_tool_summary(message)
                self._ai_update_tool_message(message)
        self._ai_mark_assistant_complete(run_id)
        self._ai_set_run_status("tools")
        self._ai_checkpoint(force=True)
        schedule = getattr(self, "_ai_schedule_context_meter", None)
        if callable(schedule):
            schedule()

    def _ai_call_model(self, config, messages, tool_definitions, on_chunk,
                       should_stop):
        """Ask for the next model reply, retrying a connection that never
        produced any text.

        A retry after some text would leave the half-written answer from the
        first attempt in the transcript.  Those runs are resumed through the
        saved state instead.
        """
        from webstudio.ai.agent import loop as agent_module
        from webstudio.ai import client as ai_module

        attempt = 0
        streamed = False
        policy = ai_retry.retry_config(config)

        def tracked_chunk(piece, whole):
            nonlocal streamed
            streamed = True
            on_chunk(piece, whole)

        # A message sent while the model was working becomes the next user
        # turn.  It is already in the saved chat; hand it to the provider
        # here so the running loop sees it without starting a second run.
        for entry in self._ai_take_pending_user_messages():
            text = str(entry.get("content") or "").strip()
            if text:
                messages.append({"role": "user", "content": text})

        GLib.idle_add(self._ai_start_model_wait_status, True)
        if not isinstance(config, dict):
            config = {}
        limit = rate_limit.effective_tokens_per_minute(config)
        limiter = rate_limit.limiter_for(config) if limit else None
        learned_fit = False
        learned_max = rate_limit.learned_max_tokens(config)
        if (learned_max
                and rate_limit.max_tokens_per_minute(config) <= 0):
            try:
                current_max = int(config.get("num_predict") or 0)
            except (TypeError, ValueError):
                current_max = 0
            if current_max <= 0 or current_max > learned_max:
                config["num_predict"] = learned_max
        size_attempts = 0

        while True:
            if should_stop is not None and should_stop():
                raise agent_module.AgentCancelled()
            cost = 0
            if limiter is not None:
                if not learned_fit:
                    fitted = rate_limit.fit_completion_to_budget(
                        config, messages, tool_definitions, limit)
                    if fitted is not None:
                        config["num_predict"] = fitted
                cost = rate_limit.request_cost(
                    config, messages, tool_definitions)
                if not limiter.wait(cost, limit, should_stop):
                    raise agent_module.AgentCancelled()
            try:
                result = ai_module.stream_chat(
                    config,
                    messages,
                    tools=tool_definitions,
                    on_chunk=tracked_chunk,
                    should_stop=should_stop,
                )
            except agent_module.AgentCancelled:
                raise
            except Exception as exc:
                if should_stop is not None and should_stop():
                    raise agent_module.AgentCancelled()
                if not streamed and size_attempts < 2:
                    fit = rate_limit.fit_after_request_too_large(
                        config, exc)
                    if fit is not None:
                        new_limit, new_max = fit
                        rate_limit.remember_request_fit(
                            config, new_limit, new_max)
                        config["num_predict"] = new_max
                        limit = new_limit
                        limiter = rate_limit.limiter_for(config)
                        learned_fit = True
                        size_attempts += 1
                        GLib.idle_add(
                            self._set_ai_status,
                            f"The provider allows {new_limit:,} tokens in "
                            f"one request. Reducing the answer limit to "
                            f"{new_max:,} and retrying…")
                        continue
                attempt += 1
                if (streamed or attempt > policy.attempts
                        or not self._ai_retryable_error(exc, config)):
                    raise
                # A dropped connection before any answer is not the user
                # stopping.  Give the provider the configured number of
                # spaced-out chances.
                time.sleep(ai_retry.retry_delay(attempt, config))
                continue
            if limiter is not None:
                actual = rate_limit.result_tokens(
                    messages, tool_definitions, result, config)
                limiter.record(actual)
            return result

    def _ai_start_worker(self, provider_messages, tools, run_id, cancel):
        from webstudio.ai.agent import loop as agent_module

        config = dict(getattr(self, "ai_config", None) or {})

        def call_model(messages, tool_definitions, on_chunk, should_stop):
            return self._ai_call_model(
                config, messages, tool_definitions, on_chunk, should_stop)

        def run_tool(call):
            return self._ai_run_tool(call, run_id, cancel)

        def queue_text(message, text):
            GLib.idle_add(self._ai_queue_agent_text, message, text, run_id)

        def prepare_calls(calls):
            self._ai_call_main(
                lambda: self._ai_prepare_tool_calls(calls, run_id))

        def work():
            error = None
            result = None
            try:
                result = agent_module.run_agent(
                    provider_messages,
                    tools,
                    call_model,
                    run_tool,
                    queue_text,
                    should_stop=cancel.is_set,
                    max_steps=config.get("max_rounds"),
                    round_delay=config.get("round_delay", 0),
                    on_tool_calls=prepare_calls,
                )
            except Exception as exc:
                error = str(exc)
            GLib.idle_add(self._ai_finish_agent, result, error, run_id)

        start_daemon_thread(work)

    def _ai_send_request(self, continue_turn=False):
        """Ask the project agent, off the main loop, and show its work."""
        # A new request takes precedence over an automatic summary that has
        # not finished yet: its transcript is about to change.
        cancel_compaction = getattr(
            self, "_ai_cancel_context_compaction", None)
        if callable(cancel_compaction):
            cancel_compaction(quiet=True)
        # A queued message is already in the conversation.  A fresh request
        # builds its provider messages from that conversation, so the queue
        # must not deliver the same message a second time.
        self._ai_clear_pending_user_messages()
        self._ai_stopped_kind = None
        if (self._ai_has_active_run()
                and not getattr(self, "ai_busy", False)):
            # A run saved by an interruption is already the user's task.  If
            # that run disappears before the resume callback runs, the new
            # message must still get a fresh request instead of being
            # swallowed by the recovery path.
            self._ai_force_send_after_resume = True
            self._ai_schedule_resume()
            return

        from webstudio.ai import client as ai_module

        run_id = getattr(self, "_ai_run_id", 0) + 1
        self._ai_run_id = run_id
        # A fresh user turn starts from whichever browser tab is visible now.
        self._ai_browser_anchor = None
        self.ai_busy = True
        # A fresh event belongs to this run.  A worker from an older run
        # keeps its own event, so starting a new run neither revives it nor
        # lets this run's stop button be mistaken for its own.
        cancel = threading.Event()
        self.ai_cancel = cancel
        self._ai_begin_run(run_id, "model")
        self._ai_update_send_button()
        self._ai_start_model_wait_status(reset=True)

        try:
            provider_messages = ai_module.build_agent_messages(
                self.ai_chat,
                build_system_prompt(self, self._ai_mode()),
                unsigned_tool_results_as_text=tool_calls_require_signatures(
                    self.ai_config))
            if continue_turn:
                provider_messages.append({
                    "role": "user",
                    "content": ("Continue the task from where it stopped. "
                                "Do not repeat work that is already done."),
                })
            tools = tool_specs(self._ai_mode())
            self._ai_checkpoint(force=True)
            self._ai_start_worker(provider_messages, tools, run_id, cancel)
        except Exception as exc:
            # Starting the worker is the last step.  If it fails, the chat
            # must return to the user instead of showing a permanent spinner;
            # the run stays saved so opening the chat can try again.
            self.ai_busy = False
            self._ai_set_run_status("interrupted", str(exc))
            self._set_ai_status(f"The agent could not start: {exc}")
            self._ai_update_send_button()
            self._ai_checkpoint(force=True)
