# AI Agent Reliability & Status Bar Plan

This plan fixes the AI chat's rough edges and the shared status bar without
changing the project format. Each change is paired with an anti-regression
test so a later refactor cannot quietly bring the bug back.

## Goals

1. **AI failures are recoverable**
   - Show a **Retry** button at the bottom of the conversation after a
     failure, and a **Continue** button whenever the AI is idle (including
     after a normal answer or a user stop). The control lives only in the AI
     view and scrolls with the messages.
   - Retry transient failures automatically more than once, with a small
     backoff, and leave the run resumable when retries are exhausted.
   - Keep non-retryable failures (bad model, rejected key) resumable too, so
     the user can fix AI Settings and press Retry without rebuilding the chat.

2. **Editing and deleting truncate the conversation**
   - Deleting a message removes it **and every message after it**.
   - Saving an edited message removes everything after it, then regenerates
     the assistant response from the edited message.
   - Identity is used to find the message so two identical texts cannot
     delete the wrong turn.

3. **Tool cards name the tool correctly**
   - The response row header shows the real tool name (e.g. `read_file`)
     instead of the literal word `Tool`.
   - The response card no longer repeats the tool name inside the bubble; the
     header already carries it.
   - The call row keeps the AI header and names the requested tool in its
     card.

4. **Stable identity**
   - Avatars use a deterministic color seed derived from the sender name
     instead of an icon-only avatar whose color changes per render.
   - The user's chat name and avatar come from the OS account (GECOS/full
     name, falling back to the login name), not the literal `User`.

5. **AI status moves to the status bar**
   - The conversation no longer creates status rows.
   - AI status text is written to the shared status bar; the command label
     returns when the AI is idle and no automation is running.
   - Short status text is centred. Long status text scrolls horizontally like
     a TV news ticker when it does not fit.

6. **Neutral status bar outside run mode**
   - Leaving run mode (stop, finish, project switch) clears failed/success/
     stopped tinting and restores neutral styling/text.
   - AI errors do not tint the automation status bar.

7. **Subflow settings icon**
   - Replace the missing `branch-arrow-symbolic` icon with an icon that ships
     with the Adwaita theme (`view-list-symbolic`).

8. **Retry settings match the action editor**
   - AI Settings gets an optional **Retry** expander with the same controls
     every action has: attempts, delay, backoff, maximum delay and an error
     filter.
   - These values drive both automatic model retries and the retry budget
     shown in the status bar.

9. **Provider token-rate limits are respected**
   - AI Settings gets a **Max Tokens per Minute** control. The agent estimates
     the prompt and reserves room for the answer, then waits for the sliding
     one-minute window before a request that would cross the cap.
   - Provider-reported usage replaces the estimate when it is larger, so the
     window cannot drift below real usage.
   - A provider that rejects one request as too large (HTTP 413) is not
     treated as a transient rate limit. The agent reads the published limit
     and requested size, shrinks the answer limit, records the learned values
     for this provider/model, and retries immediately. The first request is
     therefore recovered automatically instead of surfacing a size failure.
   - The existing **Round Delay** keeps working for ordinary spacing between
     agent rounds; the two limits add together when both are active.
   - The Retry/Continue button scrolls with the conversation and clicking it
     preserves the reader's scroll position. Streaming text only follows when
     the reader is already near the bottom.

10. **Model settings come from the provider**
    - Selecting a model applies the provider's published maximum answer
      tokens, plus recommended sampling values when supplied.
    - Model metadata is cached in the AI config, so reopening settings keeps
      the limits without another network request.
    - "Fetch Models" uses each provider's OpenAI-compatible catalog and fills
      in details a model list omits.

11. **The agent can inspect the last run**
    - A read-only `get_execution_journal` tool returns the most recent
      finished run: status, timing, action paths, completed/skipped states,
      the failed action and its error details.
    - The agent can page a long timeline and then use the existing project
      tools to correlate a failed path with the action settings that caused
      it.
    - The live run is never exposed. If no finished journal exists, or a run
      is still active, the tool explains why it cannot answer yet.

## Implementation

### New headless helpers (easy to test)

- `webstudio/ai/transcript_edit.py`
  - `message_index(messages, message)` — identity lookup.
  - `truncate_messages(messages, message, include=False)` — mutate the list in
    place and return how many entries were removed.
- `webstudio/ai/labels.py`
  - `os_user_name()` — GECOS first field → login name → `User`.
  - `sender_name(role, message=None)` — OS name for user, tool name for a tool
    response, `AI` otherwise.
  - `avatar_text(role, message=None)` — stable color seed for `Adw.Avatar`.
- `webstudio/ai/retry.py`
  - `RetryConfig`, `retry_config()`, `retryable_error()`, `retry_delay()`,
    `should_retry()` — the same optional retry settings as an action.
- `webstudio/ai/rate_limit.py`
  - Conservative prompt/answer token estimates.
  - `TokenRateLimiter` sliding 60-second window, shared per provider/model.
  - `max_tokens_per_minute()` and `request_cost()` helpers.
  - `parse_request_too_large()`, `fit_after_request_too_large()` and
    `fit_completion_to_budget()` turn a 413 into a safe answer limit.
  - Learned per-provider limits are kept in process memory rather than
    silently rewriting the saved user settings.
- `webstudio/ui/shell/marquee.py`
  - Pure offset math: distance, pause, speed, restart at the end.
- `webstudio/ai/agent/tools/journal.py`
  - `_execution_journal()` reads the in-memory journal snapshot (or the
    restored document snapshot), sorts action paths, adds the failed entry,
    and pages long timelines within the tool-result size limit.
- `webstudio/actions/runtime/execution/journal.py`
  - `view_snapshot()` now carries the run ID, action count, next index and
    timestamps so the agent tool and restored journals retain enough
    context without including variable snapshots.

### AI UI

- `chat_view.py`
  - `_set_ai_status()` writes to `status_label` and stores `_ai_status_text`;
    it no longer appends a row.
  - Names/avatars use `webstudio.ai.labels`.
  - `_sync_status_bar_mode` (runner) shows run/AI status or command status.
- `editing.py`
  - Delete → truncate from the message (inclusive), reset run state, rerender.
  - Save edit → truncate after the message, reset run state, rerender, then
    start a fresh request for a user message (and for an edited assistant
    message continue the turn).
- `tools.py`
  - Tool response header uses the tool name; response card hides its name.
- `resume.py` / `model.py`
  - Retry policy comes from `webstudio.ai.retry` and the user's AI Settings.
  - Exhausted/non-retryable failures keep `ai_run` active and show Retry.
  - A user stop shows Continue. Both live at the bottom of the AI log, so
    they scroll with the conversation.
  - Clicking Retry/Continue restores the previous scroll offset; streaming
    answer text only follows when the reader is near the bottom.
  - `model.py` reserves the estimated prompt/answer cost in the shared token
    window before each request and tops it up with provider usage afterward.
  - A 413 response is fitted to the provider's reported limit, recorded as a
    learned limit, and retried before the error reaches the Retry button.
- `settings/ui/forms/ai_provider.py`
  - Added the action-style Retry expander (attempts, delay, backoff, maximum
    delay, error filter) and Max Tokens per Minute to the Agent group.
  - Model selection applies cached provider metadata (context, maximum
    output, sampling values) and stores `model_metadata` with the config.
  - Fetch Models uses the provider catalogs; missing per-model limits are
    requested on a worker thread and applied when they arrive.
- `ai/client.py` and `ai/providers/*`
  - `list_model_catalog()` and `describe_model()` expose each provider's
    limits from its OpenAI-compatible model objects.
  - Streaming results now carry provider usage metadata when available.
- `status_bar.py`
  - Wrap run/AI status labels in a marquee viewport, centred when short.
  - Clear tint and restore neutral text on `_exit_run_mode`.

### Tests (`tests/test_ai_agent_regressions.py`, `tests/test_ai_journal_tool.py`)

- Truncation keeps the edited message, removes everything after it, and works
  with duplicate texts.
- Delete includes the message itself.
- Sender/tool labels and OS user fallbacks.
- Retry policy: transient errors retry, permanent errors do not, delays are
  capped and increase; custom AI Settings values and `Retry On` filters are
  honoured.
- Token limiter: estimates include prompts and tool definitions, the window
  frees old usage, stop interrupts a wait, and per-provider limiters are
  shared.
- Request-too-large recovery: Groq-style 413 text is parsed, the answer limit
  is reduced to fit, learned limits are reused, and unrelated 413s are left
  alone.
- Model metadata: OpenAI-compatible catalog parsing keeps output limits;
  config normalization clamps stored metadata.
- Model selection in GTK applies the cached limits to Max Tokens and sampling
  rows.
- Round delay still waits between rounds and is interrupted by Stop.
- Marquee: no scrolling when it fits; starts after the pause; reaches the end;
  loops back.
- Source checks: no chat status row creation, delete/edit call truncation,
  Retry/Continue button in the AI panel, `_exit_run_mode` clears the outcome,
  status text is centred, the subflow icon is installed, and the AI settings
  page contains the retry and token-rate controls.
- GTK checks: status text lives in the status bar, the Retry/Continue row
  stays at the bottom of the log, scroll restoration works, and model calls
  record token usage.
- Execution journal tool: failed runs expose their timeline and error, the
  restored document snapshot works without a live journal, long timelines
  page cleanly, and missing/running journals are explained instead of
  exposed.

## Verification

- `python3 -m unittest tests.test_ai_journal_tool tests.test_ai_agent_regressions tests.test_ai_rate_limit -v`
- Existing AI/status suites:
  `python3 -m unittest tests.test_ai_structure tests.test_ai_checkpoint tests.test_run_status_feedback tests.test_run_completion -v`
- GTK suites need the Flatpak runtime on this host:
  `flatpak run --command=python3 --env=PYTHONPATH=$PWD --env=WEBSTUDIO_GTK_TESTS=1 com.github.allaeddineomc.webstudio -m unittest tests.test_ai_journal_tool tests.test_journal tests.test_ai_agent_regressions tests.test_ai_rate_limit tests.test_ai_structure -q`
- Full suite when the environment allows it: `python3 -m unittest discover -s tests -q`
