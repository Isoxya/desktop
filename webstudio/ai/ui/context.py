# -*- coding: utf-8 -*-
"""The context ring and automatic compaction of a long conversation."""

import math
import threading
import time

import cairo
from gi.repository import GLib, Gtk

from webstudio.ai import client as ai_module
from webstudio.ai import context as context_module
from webstudio.ai.agent.prompts import build_system_prompt
from webstudio.ai.agent.tools.specs import tool_specs
from webstudio.ai.config import normalize_config, tool_calls_require_signatures
from webstudio.app.workers import start_daemon_thread


class ContextRing(Gtk.DrawingArea):
    """A thin ring that fills as the model's context gets used."""

    def __init__(self):
        super().__init__()
        self.add_css_class("ai-context-ring")
        self.set_can_target(False)
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_halign(Gtk.Align.FILL)
        self.set_valign(Gtk.Align.FILL)
        self._fraction = 0.0
        self._known = False
        self.set_draw_func(self._draw)

    def set_usage(self, used, window, fraction=0.0, known=False):
        """Remember how full the context is and redraw the ring."""
        self._fraction = max(0.0, min(1.0, float(fraction or 0.0)))
        self._known = bool(known)
        for name in ("warning", "full"):
            self.remove_css_class(name)
        if self._known:
            if self._fraction >= 0.95:
                self.add_css_class("full")
            elif self._fraction >= 0.80:
                self.add_css_class("warning")
        self.queue_draw()

    def _ring_color(self):
        try:
            return self.get_color()
        except Exception:
            from gi.repository import Gdk

            color = Gdk.RGBA()
            color.parse("#3584e4")
            return color

    def _draw(self, _area, cr, width, height):
        """Draw the track and the filled part around the button."""
        line = 3.0
        center_x = width / 2.0
        center_y = height / 2.0
        radius = max(
            1.0, min(width, height) / 2.0 - line / 2.0)
        color = self._ring_color()

        cr.set_line_width(line)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_source_rgba(
            float(color.red), float(color.green), float(color.blue), 0.18)
        if self._known:
            cr.set_dash([])
        else:
            # A dashed track means the model has not published its window.
            cr.set_dash([2.0, 3.0])
        cr.arc(center_x, center_y, radius, 0.0, math.tau)
        cr.stroke()
        cr.set_dash([])

        if not self._known or self._fraction <= 0:
            return
        cr.set_source_rgba(
            float(color.red), float(color.green), float(color.blue), 1.0)
        start = -math.pi / 2.0
        cr.arc(
            center_x, center_y, radius, start,
            start + math.tau * self._fraction)
        cr.stroke()


class ContextMeter(Gtk.Overlay):
    """A round button with a context ring drawn around it."""

    def __init__(self, button):
        super().__init__()
        self.button = button
        button.set_margin_start(4)
        button.set_margin_end(4)
        button.set_margin_top(4)
        button.set_margin_bottom(4)
        self.ring = ContextRing()
        self.set_child(button)
        self.add_overlay(self.ring)

    def set_usage(self, used, window, fraction=0.0, known=False):
        self.ring.set_usage(used, window, fraction, known)


class AIContextMixin:
    """Keeps the context meter current and compacts the conversation."""

    _CONTEXT_UPDATE_MS = 250
    _AUTO_COMPACT_RATIO = 0.80

    def _ai_compaction_active(self):
        return bool(getattr(self, "_ai_compact_in_progress", False))

    def _ai_context_snapshot(self):
        """The prompt and tools the next model request would receive."""
        config = normalize_config(getattr(self, "ai_config", None) or {})
        messages = ai_module.build_agent_messages(
            list(getattr(self, "ai_chat", None) or []),
            build_system_prompt(self, self._ai_mode()),
            unsigned_tool_results_as_text=tool_calls_require_signatures(
                config))
        return config, messages, tool_specs(self._ai_mode())

    def _ai_context_tooltip(self):
        stats = getattr(self, "_ai_context_stats", None) or {}
        if not stats:
            return ""
        if stats.get("error"):
            return "The context for the next request could not be measured."
        used = int(stats.get("used") or 0)
        window = int(stats.get("window") or 0)
        if window > 0:
            ratio = float(stats.get("ratio", stats.get("fraction", 0.0)))
            percent = round(ratio * 100)
            return (
                f"Context for the next request: {used:,} / "
                f"{window:,} tokens ({percent}%)."
                "\nOlder messages compact automatically above 80%.")
        config = normalize_config(getattr(self, "ai_config", None) or {})
        key = self._ai_context_metadata_key(config)
        if key in getattr(self, "_ai_context_metadata_pending", set()):
            window_note = "Checking the selected model's context window…"
        elif getattr(
                self, "_ai_context_metadata_problem", {}).get(
                    key) == "temporary":
            window_note = "Could not read the context window from the provider."
        else:
            window_note = (
                "The selected provider does not report this model's "
                "context window.")
        return (
            f"Estimated context for the next request: {used:,} tokens."
            f"\n{window_note}"
            "\nAutomatic compaction needs a known context window.")

    def _ai_refresh_compaction_controls(self):
        """Re-enable the controls that compaction temporarily disables."""
        update_send = getattr(self, "_ai_update_send_button", None)
        if callable(update_send):
            update_send()

    @staticmethod
    def _ai_context_metadata_key(config):
        return (
            str(config.get("provider") or ""),
            str(config.get("url") or ""),
            str(config.get("model") or ""),
        )

    def _ai_request_context_window(self, config):
        """Ask the provider once for a selected model's missing window."""
        if (not config.get("model")
                or context_module.context_window(config)):
            return
        if (getattr(self, "ai_busy", False)
                or getattr(self, "is_running", False)):
            return
        pending = getattr(self, "_ai_context_metadata_pending", None)
        if pending is None:
            pending = set()
            self._ai_context_metadata_pending = pending
        retries = getattr(self, "_ai_context_metadata_retry", None)
        if retries is None:
            retries = {}
            self._ai_context_metadata_retry = retries
        key = self._ai_context_metadata_key(config)
        if (key in pending
                or time.monotonic() < retries.get(key, 0.0)):
            return
        pending.add(key)
        probe = dict(config)
        try:
            timeout = float(probe.get("timeout") or 15)
        except (TypeError, ValueError):
            timeout = 15.0
        # A metadata probe must never hold a thread for the full chat timeout.
        probe["timeout"] = max(1.0, min(timeout, 15.0))

        def work():
            transient = False
            try:
                metadata = ai_module.describe_model(probe, key[2])
            except Exception:
                metadata = {}
                transient = True
            GLib.idle_add(
                self._ai_finish_context_metadata, key, metadata, transient)

        try:
            start_daemon_thread(work)
        except Exception:
            pending.discard(key)
            retries[key] = time.monotonic() + 60.0

    def _ai_finish_context_metadata(self, key, metadata, transient=False):
        """Store a discovered context window and repaint the ring."""
        pending = getattr(self, "_ai_context_metadata_pending", None)
        if pending is not None:
            pending.discard(key)
        problems = getattr(self, "_ai_context_metadata_problem", None)
        if problems is None:
            problems = {}
            self._ai_context_metadata_problem = problems
        if (not isinstance(metadata, dict)
                or not metadata.get("context_window")):
            problems[key] = "temporary" if transient else "unavailable"
            retries = getattr(self, "_ai_context_metadata_retry", None)
            if retries is None:
                retries = {}
                self._ai_context_metadata_retry = retries
            # Retry a temporary network failure sooner than a provider that
            # answered but simply has no context metadata to report.
            retries[key] = time.monotonic() + (60.0 if transient else 300.0)
            return False
        problems.pop(key, None)
        config = getattr(self, "ai_config", None)
        if not isinstance(config, dict):
            return False
        if self._ai_context_metadata_key(
                normalize_config(config)) != key:
            return False
        model = key[2]
        records = config.get("model_metadata")
        if not isinstance(records, dict):
            records = {}
            config["model_metadata"] = records
        existing = records.get(model)
        merged = dict(existing) if isinstance(existing, dict) else {}
        merged.update(metadata)
        records[model] = merged
        state = getattr(self, "application_state", None)
        if state is not None:
            try:
                state.save_ai_config(config)
            except Exception:
                pass
        self._ai_update_context_meter()
        return False

    def _ai_context_cache_key(self, config):
        """What the measured prompt size depends on, apart from the tail."""
        chat = getattr(self, "ai_chat", None) or []
        return (
            self._ai_context_metadata_key(config),
            self._ai_mode(),
            len(chat),
            id(chat[-1]) if chat else None,
        )

    @staticmethod
    def _ai_tail_chars(chat):
        """The length of the last message, the only one that grows."""
        last = chat[-1] if chat else None
        if not isinstance(last, dict):
            return 0
        return len(str(last.get("content") or ""))

    def _ai_streaming_usage(self, config):
        """The usage for a growing answer without measuring everything again.

        While an answer streams, only its own text changes.  The prompt size
        measured for the conversation so far is reused and adjusted by the
        change in that last message, so a tick costs the same however long
        the conversation is.  Returns ``None`` when a full measurement is
        needed: nothing streams, or the conversation changed shape.
        """
        cached = getattr(self, "_ai_context_cache", None)
        if cached is None or not getattr(self, "ai_busy", False):
            return None
        try:
            key, used, tail = cached
            if key != self._ai_context_cache_key(config):
                return None
            chat = getattr(self, "ai_chat", None) or []
            delta = context_module.chars_to_tokens(
                self._ai_tail_chars(chat) - tail)
            return context_module.usage_from_tokens(used + delta, config)
        except Exception:
            return None

    def _ai_remember_context_usage(self, config, stats):
        """Keep a full measurement so streaming ticks can build on it."""
        try:
            self._ai_context_cache = (
                self._ai_context_cache_key(config), stats["used"],
                self._ai_tail_chars(getattr(self, "ai_chat", None) or []))
        except Exception:
            self._ai_context_cache = None

    def _ai_update_context_meter(self):
        """Measure the next request and paint the ring around the button."""
        meter = getattr(self, "_ai_context_meter", None)
        if meter is None or not self._ai_chat_ready():
            return False
        config = None
        try:
            config = normalize_config(getattr(self, "ai_config", None) or {})
            stats = self._ai_streaming_usage(config)
            if stats is None:
                config, messages, tools = self._ai_context_snapshot()
                stats = context_module.context_usage(messages, tools, config)
                self._ai_remember_context_usage(config, stats)
        except Exception as exc:
            config = None
            self._ai_context_cache = None
            stats = {
                "used": 0,
                "window": 0,
                "fraction": 0.0,
                "ratio": 0.0,
                "known": False,
                "error": str(exc),
            }
        self._ai_context_stats = stats
        meter.set_usage(
            stats["used"], stats["window"],
            stats["fraction"], stats["known"])
        self._ai_update_send_button()
        if config is not None:
            self._ai_schedule_auto_compact(stats)
            if not stats.get("known"):
                self._ai_request_context_window(config)
        return False

    def _ai_schedule_context_meter(self):
        """Coalesce updates while an answer is still streaming in."""
        if not self._ai_chat_ready():
            return
        if getattr(self, "_ai_context_timer_id", None) is not None:
            return
        self._ai_context_timer_id = GLib.timeout_add(
            self._CONTEXT_UPDATE_MS, self._ai_flush_context_meter)

    def _ai_flush_context_meter(self):
        self._ai_context_timer_id = None
        self._ai_update_context_meter()
        return False

    def _ai_cancel_context_compaction(self, quiet=True):
        """Stop a summary that belongs to a conversation being replaced."""
        cancel = getattr(self, "_ai_compact_cancel", None)
        if cancel is not None:
            cancel.set()
        self._ai_compact_cancel = None
        self._ai_compact_in_progress = False
        self._ai_compact_generation = (
            getattr(self, "_ai_compact_generation", 0) + 1)
        pending_id = getattr(self, "_ai_auto_compact_id", None)
        if pending_id is not None:
            try:
                GLib.source_remove(pending_id)
            except Exception:
                pass
            self._ai_auto_compact_id = None
        self._ai_auto_compact_signature = None
        if not quiet and self._ai_chat_ready():
            self._ai_update_send_button()

    def _ai_chat_signature(self):
        """A compact identity for the transcript an automatic pass saw."""
        chat = list(getattr(self, "ai_chat", None) or [])
        return (len(chat), context_module.message_tokens(chat))

    def _ai_schedule_auto_compact(self, stats=None):
        """Defer automatic compaction so a send can start first."""
        if not isinstance(stats, dict):
            stats = getattr(self, "_ai_context_stats", None) or {}
        if not stats.get("known"):
            return
        try:
            ratio = float(stats.get("ratio") or 0.0)
        except (TypeError, ValueError):
            ratio = 0.0
        if ratio < self._AUTO_COMPACT_RATIO:
            self._ai_auto_compact_signature = None
            return
        if self._ai_compaction_active():
            return
        if (getattr(self, "ai_busy", False)
                or getattr(self, "is_running", False)):
            return
        if getattr(self, "_ai_auto_compact_id", None) is not None:
            return
        self._ai_auto_compact_id = GLib.idle_add(
            self._ai_flush_auto_compact)

    def _ai_flush_auto_compact(self):
        self._ai_auto_compact_id = None
        self._ai_maybe_auto_compact()
        return False

    def _ai_maybe_auto_compact(self, stats=None):
        """Compact once the next request fills four fifths of the window."""
        if self._ai_compaction_active():
            return False
        if not isinstance(stats, dict):
            stats = getattr(self, "_ai_context_stats", None) or {}
        if not stats.get("known"):
            return False
        try:
            ratio = float(stats.get("ratio") or 0.0)
        except (TypeError, ValueError):
            ratio = 0.0
        if ratio < self._AUTO_COMPACT_RATIO:
            self._ai_auto_compact_signature = None
            return False
        if (getattr(self, "ai_busy", False)
                or getattr(self, "is_running", False)):
            return False
        # Replacing the transcript would throw away a message being edited.
        for parts in getattr(self, "ai_rows", {}).values():
            if parts.get("view") is not None:
                return False
        if not getattr(self, "ai_chat", None):
            return False
        signature = self._ai_chat_signature()
        if signature == getattr(self, "_ai_auto_compact_signature", None):
            return False
        return self._ai_start_context_compaction(automatic=True)

    def _ai_start_context_compaction(self, automatic=False):
        """Summarize the older part of the conversation in the background."""
        if self._ai_compaction_active():
            return False
        if getattr(self, "ai_busy", False):
            if not automatic:
                self._set_ai_status(
                    "Wait for the answer to finish before compacting.")
            return False
        if getattr(self, "is_running", False):
            if not automatic:
                self._set_ai_status(
                    "Stop the running automation before compacting.")
            return False
        source_chat = getattr(self, "ai_chat", None) or []
        if not source_chat:
            return False
        if automatic:
            # Remember the transcript this pass saw so a context that stays
            # high does not start the same summary over and over.
            self._ai_auto_compact_signature = self._ai_chat_signature()

        config = dict(getattr(self, "ai_config", None) or {})
        source_snapshot = list(source_chat)
        keep = context_module.keep_tokens_for(normalize_config(config))
        older, _recent = context_module.split_for_compaction(
            source_chat, keep)
        if not older:
            if context_module.message_tokens(source_chat) > keep:
                self._set_ai_status(
                    "The newest message is larger than the recent-message "
                    "budget, so compacting would not remove it. Edit or "
                    "delete that message first.")
            else:
                self._set_ai_status(
                    "The conversation is already compact enough to fit "
                    "in the selected model's context.")
            self._ai_update_send_button()
            return False

        self._ai_compact_generation = (
            getattr(self, "_ai_compact_generation", 0) + 1)
        generation = self._ai_compact_generation
        cancel = threading.Event()
        self._ai_compact_cancel = cancel
        self._ai_compact_in_progress = True
        self._ai_update_send_button()
        self._set_ai_status("Summarizing older messages to free context…")

        def work():
            summary = None
            error = None
            try:
                summary = context_module.summarize_conversation(
                    config, source_snapshot, cancel.is_set, keep_tokens=keep)
            except context_module.CompactionCancelled:
                pass
            except context_module.CompactionNotNeeded:
                pass
            except Exception as exc:
                error = str(exc)
            GLib.idle_add(
                self._ai_finish_context_compaction,
                summary, error, generation, source_chat, keep)

        try:
            start_daemon_thread(work)
        except Exception as exc:
            self._ai_finish_context_compaction(
                None, str(exc), generation, source_chat, keep)
            return False
        return True

    def _ai_finish_context_compaction(self, summary, error, generation,
                                      source_chat, keep_tokens=None):
        """Apply a finished summary, unless its conversation has gone away."""
        if generation != getattr(self, "_ai_compact_generation", None):
            return False
        self._ai_compact_cancel = None
        self._ai_compact_in_progress = False
        if getattr(self, "is_running", False) or getattr(self, "ai_busy", False):
            # A run or answer started while the summary was in flight.  Its
            # transcript is now active, so do not replace it underneath.
            self._ai_auto_compact_signature = None
            self._set_ai_status(
                "Compaction finished, but the project or AI is busy. "
                "Try again when it stops.")
            self._ai_refresh_compaction_controls()
            return False
        if source_chat is not getattr(self, "ai_chat", None):
            self._ai_auto_compact_signature = None
            self._ai_refresh_compaction_controls()
            return False
        if error:
            # Let the next context update try again after a transient failure.
            self._ai_auto_compact_signature = None
            self._set_ai_status(
                "Could not compact the conversation.\n\n"
                + self._ai_describe_error(error))
            self._ai_refresh_compaction_controls()
            return False
        if not summary:
            self._ai_auto_compact_signature = None
            self._set_ai_status(
                "The conversation is already compact enough to fit "
                "in the selected model's context.")
            self._ai_refresh_compaction_controls()
            return False

        if keep_tokens is None:
            config = normalize_config(getattr(self, "ai_config", None) or {})
            keep_tokens = context_module.keep_tokens_for(config)
        candidate, recent = context_module.compacted_chat(
            summary,
            source_chat,
            keep_tokens=keep_tokens,
            when=self._ai_now(),
            message_id=self._ai_new_message_id(),
        )
        if (context_module.message_tokens(candidate)
                >= context_module.message_tokens(source_chat)):
            self._set_ai_status(
                "The conversation is already compact enough to fit "
                "in the selected model's context.")
            self._ai_refresh_compaction_controls()
            return False

        # Replacing the transcript invalidates a saved retry/continue state:
        # the messages it would resume from are no longer in the chat.
        reset = getattr(self, "_ai_reset_for_transcript_change", None)
        if callable(reset):
            reset()
        self.ai_chat = candidate
        self._ai_auto_compact_signature = self._ai_chat_signature()
        self.render_ai_chat()
        summarized = len(source_chat) - len(recent)
        self._set_ai_status(
            f"Compacted the conversation: {summarized} messages "
            f"summarized, {len(recent)} kept in full.")
        self._ai_checkpoint(force=True)
        return False
