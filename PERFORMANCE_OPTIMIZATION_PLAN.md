# WebStudio Performance Audit and Optimization Plan

**Status:** Phase 1 implemented; P1-1, P1-3, P1-4, P1-5, P1-6, P1-7, P1-9,
P1-10, and P1-11 from Phase 2, P2-1, P2-2, P2-3, and P2-6 from Phase 3, and
P2-5 from Phase 4 are implemented. P3-1 and P3-2 are implemented, and P3-3 is
implemented except for the deliberately uncached recent-project stat, which is
bounded and left alone to keep manager refreshes correct. P2-4 is not changing:
the eager idle editor build is intentional and was restored unchanged after
review. Host tests, Ruff, and `compileall` are green. The GTK/WebKit live suite
now runs on this host with `env -u LD_LIBRARY_PATH WEBSTUDIO_GTK_TESTS=1`
(the AppImage's older pango was shadowing the host library). Automated live
checks cover startup, browser actions, and report paging; scale checks cover a
5,000-action run and 1,000 undo pushes. Kill/resume and interactive
responsiveness remain manual.
**Date:** 2026-11-06 (Phase 1 implemented 2026-11-07; Phase 2, 3, and 4 work
continued 2026-11-07)
**Scope:** the entire Python codebase under `webstudio/`, plus the project manager,
startup path, persistence, runtime, editor UI, command engine/palette, subflows,
AI, browser integration, settings, and headless run paths.  
**Baseline:** 355 Python files, 56,337 lines, approximately 18 MB under
`webstudio/`; 53 test files; 97 `copy.deepcopy` call sites. The last full test
run before this audit was **540 passed, 33 skipped**; `ruff` and `compileall`
were clean.

The goal is to preserve current behavior, including the completed subflow/AI
work, while removing avoidable work from paths that users hit often: editing,
opening a project, saving, running a workflow, and watching an AI response.

---

## 1. Executive summary

The largest performance problems are not caused by Python being slow. They are
caused by repeated whole-project work:

1. **The editor rebuilds whole widget trees instead of updating changed rows.**
   During a run, the action list is rebuilt at up to 20 Hz. Every rebuild
   constructs every action row, including subtrees inside collapsed blocks.
2. **Opening a project re-extracts every asset.** `restore_assets()` deletes and
   rewrites the entire extracted asset tree even when nothing changed.
3. **Saving is synchronous and repeated.** Normal commands call
   `save_app_state()` on the UI thread, and AI streaming checkpoints a full
   project save about once per second.
4. **Runtime bookkeeping is quadratic or duplicates snapshots.** `RunReport`
   rescans all recorded actions for every action, and the interpreter takes
   full variable snapshots more than once per top-level action.
5. **AI streaming and tool results repeatedly process whole strings/data.**
   Every streamed chunk redacts and rewrites the complete assistant text,
   scans the conversation, and schedules an idle callback.
6. **Several collections have no practical bound:** undo/redo snapshots,
   command history, the journal timeline, and command-palette rows.

The highest-value direction is therefore:

- incremental UI updates instead of full rebuilds;
- lazy creation of rows and assets;
- one save pipeline with debouncing and background writes;
- O(1) runtime indexes and snapshot suppression when recovery is not needed;
- coalesced AI rendering and bounded history.

The changes can be staged without changing the file format or the user-visible
workflow semantics.

---

## 2. Method and limitations

### What was done

- Static inspection of every major subsystem, focused on hot paths and call
  graphs.
- Targeted review of loops, timers, recursive builders, deep copies, filesystem
  walks, archive writes, JSON serialization, and UI event handlers.
- Headless microbenchmarks for project save/load, asset extraction, undo-state
  copies, runtime snapshots, and `RunReport` action recording.
- Cross-checking against the existing test layout and the completed
  subflow/AI implementation so the plan does not propose behavior changes that
  would regress that work.

### Limitations

- GTK/libadwaita cannot be meaningfully profiled in the headless environment.
  UI costs below are based on code structure, not measured frame times.
- The benchmarks were run on a temporary filesystem (`tmpfs`) with a warm page
  cache. They are useful for comparing algorithms, but they understate real
  disk and cold-cache costs.
- The numbers below are microbenchmarks, not end-to-end user timings.
- Line numbers refer to the current working tree, which includes the completed
  but uncommitted subflow/AI changes.

### Headless measurements

Measured with a synthetic project containing 2,000 top-level actions, 500
nested variables, and a 200-file folder asset unless noted otherwise.

| Scenario | Time |
|---|---:|
| Save a new project (2,000 actions, 500 vars, 200 files) | 33.4 ms |
| Incremental save of the same project | 26.0 ms |
| Load the same project (extract 200 files) | 35.4 ms |
| Deep-copy undo state (2,000 actions + 500 vars) | 5.9 ms |
| Snapshot 2,000 nested runtime variables | 4.1 ms |
| `RunReport`, 250 actions, start + finish each | 15.7 ms |
| `RunReport`, 500 actions, start + finish each | 59.9 ms |
| `RunReport`, 1,000 actions, start + finish each | 236.5 ms |

A second test used one folder asset containing 5,000 one-kilobyte files:

| Scenario | Time |
|---|---:|
| Save a new project with the 5,000-file folder | 235.6 ms |
| Incremental save of the same project | 106.0 ms |
| Load the project, extraction run 1 | 542.7 ms |
| Load the project, extraction run 2 | 692.7 ms |
| Load the project, extraction run 3 | 682.2 ms |

The resulting archive was about 6.0 MB. The repeated load cost is dominated by
creating thousands of files, not by the compressed size of the archive.

The `RunReport` timings show the expected quadratic pattern: doubling the
action count roughly quadruples the time. The load timings show that every open
pays the full extraction cost again, even when the project has not changed.

---

## 3. Severity and effort definitions

| Level | Meaning |
|---|---|
| **P0** | Can make the UI unresponsive or add severe runtime overhead for realistic large projects. Fix first. |
| **P1** | Clear user-visible latency, repeated unnecessary I/O, or unbounded memory growth in common workflows. |
| **P2** | Noticeable in specific workflows, or a meaningful multiplier on a P0/P1 fix. |
| **P3** | Low-risk polish or an infrequent path; fix when touching the area. |

Effort is a rough implementation estimate, not a schedule commitment:

- **S:** localized change, usually under a day.
- **M:** a few related files and tests, roughly 1–3 days.
- **L:** architectural change across UI, persistence, or runtime, roughly 3–5+
  days.

---

## 4. Prioritized backlog

| ID | Finding | Severity | Effort | Phase | Expected result |
|---|---|---|---|---|---|
| P0-1 | Full action-list rebuild on every run event at 20 Hz | P0 | M | 1 | Highlight updates in constant time; no full list rebuild during a run |
| P0-2 | Full recursive action tree built, including collapsed subtrees | P0 | L | 1 | Build only visible rows; large workflows open and edit responsively |
| P0-3 | Command palette renders every action/variable with no cap | P0 | S–M | 1 | Bounded result list; typing stays responsive at 10k actions |
| P0-4 | `RunReport` does O(n²) lookup and recount per action | P0 | S–M | 1 | O(n) report recording; removes hundreds of ms to seconds of overhead |
| P0-5 | AI streaming does whole-text work for every chunk | P0 | M | 1 | Smooth streaming; bounded per-chunk cost |
| P1-1 | Variable sidebar does filesystem/thumbnail work on every rebuild | P1 | M | 2 | Cached/lazy variable rows; no disk work for collapsed folders |
| P1-2 | Project open always deletes and re-extracts assets | P1 | M–L | 2 | Second open is near-instant; only changed assets extracted |
| P1-3 | `load_library()` fully loads every subflow, including assets | P1 | M | 2 | Project open reads subflow metadata only; full load is on demand |
| P1-4 | Save is synchronous, repeated, and re-serializes everything | P1 | L | 2 | Debounced background saves; no UI stall from normal edits |
| P1-5 | AI checkpoints save the whole project on the UI thread | P1 | M | 2 | Coalesced/asynchronous checkpoints; no once-per-second freeze |
| P1-6 | Runtime takes duplicate full variable snapshots per action | P1 | M | 3 | One snapshot only when recovery actually needs it |
| P1-7 | `notify_vars()` copies and compares full variable state often | P1 | M | 3 | Batched/dirty-key updates; no full copy per variable write |
| P1-8 | Journal writes and timeline refresh scale quadratically | P1 | M | 3 | Throttled/append-only journal; incremental timeline updates |
| P1-9 | Undo/redo stacks are unbounded and store full copies | P1 | M | 3 | Bounded memory with preserved undo/redo semantics |
| P1-10 | AI/recorder command batches rebuild and save per command | P1 | M | 2 | One transaction per batch: one rebuild, one save, one undo step |
| P1-11 | Command-history console grows and re-renders every command | P1 | M | 3 | Bounded history and incremental row updates |
| P2-1 | Project manager run mode loads the project twice | P2 | S | 3 | One load per run; avoids duplicate asset extraction |
| P2-2 | AI tool result trimming repeatedly serializes whole results | P2 | S–M | 3 | Trimming cost proportional to the retained result |
| P2-3 | `tool_specs()` rebuilds large static literals on every model call | P2 | S | 3 | Reuse compiled/cached definitions per mode |
| P2-4 | Startup builds the whole editor before the user chooses a project | P2 | M | 4 | Intentional pre-warm; split into idle slices only if profiling shows a stall |
| P2-5 | Accessibility pass walks entire windows and rebuilt rows | P2 | S | 4 | Targeted, one-time accessible-name work |
| P2-6 | Recorder probes the page and saves per recorded event | P2 | S–M | 4 | Batched recording; reduced live-page round trips |
| P3-1 | Settings writes fsync every change | P3 | S | 4 | Keep durability but coalesce non-critical writes |
| P3-2 | Browser profile sync zips the whole profile | P3 | M | 4 | Unchanged working tree skips the zip; `.wsp` format preserved |
| P3-3 | Misc. startup/list scans and one-off serialization | P3 | S | 4 | Small wins while touching adjacent code |

---

### Phase 1 implementation status

- **P0-1:** `process_ui_queue()` moves the running highlight in place when the
  action row is already built and visible. It falls back to one rebuild when
  the row is inside a collapsed or not-yet-built block, then keeps using the
  row map.
- **P0-2:** collapsed action subtrees build their rows only on first expand.
  Per-row CSS providers were replaced with fixed `action-depth-*` classes.
- **P0-3:** the command palette builds at most 100 suggestion rows and shows
  the full match count in its note.
- **P0-4:** `RunReport` keeps a path-to-latest-entry index and updates its
  completed, skipped, and retry counters incrementally instead of rescanning
  every recorded action.
- **P0-5:** streamed AI chunks are coalesced per idle turn; pending text is
  flushed before a run finishes or is cancelled.

The host suite reported **583 passed, 33 skipped** at this checkpoint. The GTK
live suite now runs on the host; see the current status above.

### Phase 2 implementation status

- **P1-1:** variable-row image thumbnails and text previews are cached by
  content id in a bounded LRU, and the search box debounces its rebuild by
  180 ms. Image thumbnails are now read and decoded on a small worker pool
  (`ui/editor/previews.py`) and applied on the main loop, so opening a project
  with large image variables no longer freezes the UI. Blob reads no longer
  repeat for every unrelated variable update.
- **P1-3:** `load_library()` now reads project JSON metadata without loading
  conversations or decoding every value. Records keep the raw action tree for
  list views and nested-call discovery, and `ensure_subflow_loaded()` performs
  the full decode only when a dialog, documentation request, or `Call_Subflow`
  execution needs it.
- **P1-4:** `request_save()` debounces ordinary command saves by 350 ms.
  Debounced saves now copy a project snapshot on the UI thread and
  serialize/write it on a worker; a generation counter prevents an older save
  from clearing newer unsaved changes, and explicit saves, close, run start,
  and project switches flush synchronously under the same write lock. The
  archive layer keeps a stat-keyed member index, so repeated saves do not
  reread the zip central directory for unchanged file-heavy projects. The
  manifest records a chat digest, so an unchanged transcript is neither read
  back nor appended. Save preparation no longer deep-copies the whole state or
  the project inputs, and `encode_file_values()` reuses containers that hold no
  file values.
- **P1-5:** streamed AI checkpoints share the same save debounce. Forced
  checkpoints snapshot on the main thread and hand the archive write to the
  save worker; close uses a blocking checkpoint so the window cannot be
  destroyed before the latest chat/run state lands. The existing guard that
  leaves unsaved editor changes to the normal save/discard prompt is kept.
- **P1-10:** `command_batch()` defers `command_changed()` for the AI command
  batch and the browser recorder. Each batch now performs one list rebuild,
  one save, and one undo snapshot; the first mutating command captures the
  pre-batch state and later commands reuse it. Partial application behavior
  and per-command history rows are unchanged.

### Phase 3 implementation status

- **P2-1:** the project manager passes its checked actions, variables, config,
  and chat into `_enter_run_mode()`, so starting a run reads the archive once.
- **P2-3:** `tool_specs()` caches its static definitions per mode; callers treat
  the returned list as read-only.
- **P2-2:** overview and DOM-tree trimming encode each action, variable, or node
  once and choose the retained prefix from those lengths. They no longer
  re-serialize nearly the whole result for every binary-search step. The
  action-first overview ordering, truncation metadata, and valid-JSON
  guarantees are unchanged.
- **P1-7:** `notify_vars()` queues at most one full snapshot per 50 ms and
  defers a pending snapshot to a forced flush when the action loop or subflow
  finishes. Change comparison now runs only for snapshots that are actually
  queued, not for every skipped update.
- **P1-11:** the command console retains at most 1,000 entries. A successful
  command appends one row and removes the oldest rows when over the cap;
  full rebuilds remain for project switches and undo/redo.
- **P1-9:** undo retains at most 50 states and trims the oldest snapshots until
  their estimated memory fits a 256 MB budget, always keeping the newest state.
  Trimming runs only after the newest state is tied to its command-history row,
  so undo/redo correlation is preserved; redo is naturally bounded by the undo
  cap, and direct UI pushes trim immediately. Each snapshot's size is estimated
  once when it is created and cached in `UNDO_SIZE_KEY`. Coalescing adjacent
  edits and serialized/delta snapshots were not needed to bound memory and
  remain optional follow-ups.
- **P1-6:** the action loop reuses the post-action snapshot as the next
  action's pre-action recovery state. A run now takes one snapshot before the
  first action and one after each action instead of two per action; the journal
  receives that same post-action snapshot.
- **P1-8:** durable journals coalesce routine action writes for 250 ms or 20
  actions, while the first action, failures, retries, skips, variable updates,
  and finish always flush. The journal keeps only the newest 1,000 completed
  entries, and the timeline updates rows in place and removes rows that fall
  out of that bound.

### Phase 4 implementation status

- **P2-6:** recorder events are queued and applied in one 150 ms trailing
  batch, so a burst produces one rebuild, one debounced save, and one undo
  snapshot. The first mutating command captures the pre-batch state and later
  commands reuse it. Locator probes are cached for two seconds per
  strategy/selector and bounded to 0.5 seconds so a slow page cannot hold the
  event handler.
- **P2-5:** the full-window accessibility pass now runs once per window on an
  idle callback after it is mapped. Rebuilt rows and settings pages continue to
  run the targeted row/page pass.
- **P2-4:** reviewed and left unchanged; the eager idle editor build is
  intentional.
- **P3-1:** UI preference changes apply immediately and coalesce their atomic
  write for 300 ms; close flushes a pending write. Execution/AI settings keep
  their immediate durable path.
- **P3-2:** profile sync fingerprints the working tree and skips an unchanged
  tree, while keeping the `.wsp` format and SQLite backup path.
- **P3-3:** the report dialog pages actions (200 rows at a time) and the
  remaining observations are either already covered by P1-4/P2-2 or reviewed
  and left unchanged for correctness.

The host suite reports **668 passed, 33 skipped** after this work; with the
GTK/WebKit live suite enabled, **701 tests pass and none are skipped**.

## 5. Detailed findings and fixes

### P0-1. Full action-list rebuild during runs

**Evidence**

- `webstudio/ui/shell/runner.py:85-175` drains UI events, then calls
  `self.rebuild_list_box()` at most once per timer tick.
- The timer is `GLib.timeout_add(50, self.process_ui_queue)` in
  `webstudio/ui/shell/build.py:675`, so this is a 20 Hz rebuild.
- Both `Highlight` and `ActionStarted` set `rebuild_list=True`.
- `webstudio/ui/panels/actions.py:83-94` removes every child and calls
  `populate_action_level()` for the whole workflow.
- `process_ui_queue()` also calls `refresh_journal_view()` and schedules a
  `scroll_to_running_action()` callback after each tick that rebuilt the list.

**Why it matters**

For a large workflow, one rebuild constructs thousands of rows and widgets.
Doing that up to 20 times per second leaves little room for painting, browser
work, or input handling. The user may see the editor stutter continuously while
a workflow runs, especially with nested blocks.

**Fix**

- Keep a stable map from action id/path to the row widget for the current run.
- On `ActionStarted`/`Highlight`, clear the old running row's CSS class and set
  the new row's class directly. No structural rebuild.
- Rebuild the tree only for structural changes (add/delete/move) or a changed
  collapse state that requires new widgets.
- If scrolling is needed, debounce it to 10 Hz and make it conditional on the
  running row being off-screen.
- Update the status label and journal independently from the action tree.

**Validation**

- Run a 2,000-action workflow and confirm that no rebuild occurs for
  `ActionStarted`/`Highlight` events.
- Verify the pulse animation, auto-expand of ancestors, breakpoints, and scroll
  follow still work.
- Add a test around the row-map update path using fake action dicts.

---

### P0-2. Full recursive action tree, including collapsed subtrees

**Evidence**

- `webstudio/ui/editor/actions.py:62-100` recursively builds rows.
- Every nested level creates a new `Gtk.CssProvider` at line 85 and loads it
  into the style context for that row.
- Each `Call_Subflow` row performs a linear `find_subflow()` lookup at
  lines 96–100.
- `describe_icon_controls(item_wrapper)` runs once per row at line 499.
- Lines 504–510 always call `populate_action_level()` for `children`, even if
  the block is collapsed. The revealer only hides the already-built subtree.
- `ensure_action_ids()` walks the whole tree on every rebuild
  (`webstudio/ui/panels/actions.py:84`).

**Why it matters**

A collapsed block can contain thousands of actions, yet all of their widgets
are created and styled every time the list is rebuilt. A workflow with 10,000
actions can create hundreds of thousands of widgets, consume significant
memory, and take a long time to build. This affects normal editing, not just
running.

**Fix**

- Build rows lazily. For a collapsed block, create a lightweight placeholder;
  build the children the first time the revealer is opened.
- When collapsing, do not destroy the rows immediately; keep them cached so the
  next expand is instant. Evict only when the project changes.
- Replace the per-level `Gtk.CssProvider` with fixed CSS classes
  (`action-depth-0` … `action-depth-6`) or a single provider with depth-based
  selectors.
- Build a subflow lookup dictionary once per rebuild and pass it down, instead
  of calling `find_subflow()` for every row.
- Run accessibility setup only when a row is actually created, not on every
  rebuild.
- Consider a diff/update path for ordinary edits: preserve unchanged rows,
  update only the affected parent's children.

**Risk**

Lazy rows can affect selection, keyboard navigation, drag-and-drop, and
auto-scroll. Keep an explicit model-to-row map and test those interactions.

**Validation**

- Build 1,000, 5,000, and 10,000 action projects; compare time and memory before
  and after.
- Verify collapse/expand, drag/drop, multi-select, keyboard navigation, and
  running-ancestor expansion.
- Confirm a collapsed subtree is not built until expanded.

---

### P0-3. Command palette renders unbounded result sets

**Evidence**

- `webstudio/command_palette/panel.py:150-170` clears the list and appends one
  `Gtk.ListBoxRow` per completion, with no limit.
- `webstudio/command_palette/sources/actions.py:116-143` walks every action and
  creates an entry for each matching action. With no typing filter, that is all
  actions.
- `webstudio/command_palette/sources/variables.py:17-34` does the same for every
  variable.
- `_visible_entries()` in `completions.py:45-62` copies and filters the full
  entry list.
- `on_command_palette_search()` runs on every entry change with no debounce.

**Why it matters**

After typing `actions\edit\`, the palette can create one row per action in the
project. A 10,000-action project will allocate thousands of labels, rows, and
gesture controllers while the user types. This is a direct UI freeze risk.

**Fix**

- Cap visible entries to a sensible number (for example 50–100) and show a
  “showing 100 of N; type to narrow” note. Keep the total count available to
  the user.
- Filter/sort the model before constructing widgets.
- Add a short input debounce (75–125 ms) and cancel the previous pending search.
- Cache the action/variable candidate index per project revision and invalidate
  it on structural changes.
- Consider a `Gtk.ListView`/model-backed representation if the cap is later
  raised.

**Validation**

- Test with 10,000 actions and variables; confirm widget count is bounded.
- Verify the palette still finds an action by id, name, nested path, and
  variable reference.
- Confirm the “nothing matches” and “run this line” rows still appear.

---

### P0-4. `RunReport` has quadratic action lookup and recount

**Evidence**

- `webstudio/actions/runtime/execution/report.py:305-398` calls
  `_find_action_locked()` on every start/finish/skip.
- `_find_action_locked()` at lines 477–483 scans the entire action list in
  reverse.
- `_recount_locked()` at lines 485–493 scans the entire action list on every
  start, retry, finish, skip, and finish of the report.
- `action_started()` and `action_finished()` therefore both do O(n) work for
  every action, producing O(n²) behavior.
- The headless benchmark confirms this: 250 actions = 15.7 ms, 500 = 59.9 ms,
  1,000 = 236.5 ms.

**Why it matters**

The report is enabled by default through `debug_options`. Every run in a saved
project pays this cost on the worker thread before and after every action. For
loops and nested blocks, the list grows even faster than the top-level action
count.

**Fix**

- Maintain `path -> list of action entry indexes` or a direct
  `path -> newest entry` map. Lookup becomes O(1); keep the list only for
  iteration/export.
- Update `completed_count`, `skipped_count`, and `retry_count` incrementally
  when an entry changes status or gains a retry. Never recount the full list.
- Preserve the current “newest entry for a repeated path” behavior for loops.
- If the report is only needed for the final dialog, keep the in-memory model
  and defer expensive serialization until `finish()`.

**Validation**

- Add equality tests that compare the indexed implementation against the
  current report output for loops, retries, skips, and failures.
- Benchmark 1k, 5k, and 10k recorded actions; expected near-linear scaling.

---

### P0-5. AI streaming does whole-text work for every chunk

**Evidence**

- `webstudio/ai/ui/model.py:316-317` calls `GLib.idle_add()` for every streamed
  chunk.
- `webstudio/ai/ui/resume.py:167-203`:
  - runs `redact_text()` on the entire accumulated response for every chunk;
  - calls `any(entry is message for entry in self.ai_chat)` on every chunk;
  - calls `_ai_row_for_message()`, which scans all rows
    (`chat_view.py:200-205`);
  - sets the full label text and scrolls on each chunk;
  - calls `_ai_checkpoint()` on each update.
- `redact_text()` in `webstudio/secrets/redaction.py:70-77` iterates all known
  secret values and performs full-string replacements for each one.
- The checkpoint path is `ai/ui/run.py:85-103` → `transcript.py:11-15` →
  `save_app_state()`.

**Why it matters**

Long answers become quadratic in answer length and multiply the cost by the
number of known secrets and chat rows. The idle callback queue can also flood
the main loop, causing visible streaming stutter.

**Fix**

- Coalesce chunks on the UI thread: store the latest text and use one
  short timer (for example 50–80 ms) to apply the latest value. Drop intermediate
  text updates rather than queuing an idle callback per token.
- Index chat messages by object id or message id for O(1) membership and row
  lookup. Update the row only when the visible text actually changes.
- Redact incrementally or at a low frequency. If the provider/tool boundary
  already guarantees secrets are not present, redact at completion; otherwise
  use a chunk-local redactor plus a final full pass.
- Scroll only if the user is already near the bottom, and at most a few times
  per second.
- Make checkpoints asynchronous/coalesced; do not call a full project save from
  the chunk handler.

**Validation**

- Feed synthetic chunks at 100–1,000 chunks/second and verify bounded UI
  callback count.
- Verify secrets are still redacted in the final saved chat.
- Verify cancellation, resume, and “message already present” behavior.

---

### P1-1. Variable sidebar rebuilds every row and repeats preview work — implemented

**Current state after the file variable overhaul**

The old folder-path scans (`os.path.exists`, `os.path.isdir`, and
`os.listdir`) are gone: folders are ordinary dictionaries and files are lazy
`FileValue`s. The remaining work is in the UI rebuild itself:

- `webstudio/ui/panels/variables.py` removes every row and rebuilds the whole
  tree on each `rebuild_var_list()`;
- image thumbnails are decoded off the UI thread; short text previews still
  read the first bytes of a `FileValue` while the row is built;
- `current_segments` is serialized to JSON for every row;
- search still rebuilds the list on every keystroke without debounce.

**Why it matters**

A project with many file values can decode the same thumbnails and text
previews repeatedly. `VariablesUpdated` events trigger rebuilds during runs, so
the same work can happen many times per second.

**Fix**

- Add a short-lived, invalidatable cache keyed by blob id and size for previews,
  thumbnails, and icons; use a bounded LRU for scaled pixbufs.
- Load thumbnails and text previews asynchronously or on idle, with a
  placeholder while loading. Done for image thumbnails: a 2-worker pool reads
  and decodes the blob, in-flight requests for the same content id share one
  decode, and the result is applied on the main loop only if the row still
  exists. Text previews remain synchronous because they read only 50 bytes.
- Debounce search by 150–250 ms and filter an in-memory index instead of
  rebuilding the entire tree on every keystroke.
- Only rebuild the variable subtree that changed where possible; at minimum,
  avoid rebuilding when the visible variable state is unchanged.
- Use a model-backed list or lazy container rows for very large variable trees.
  Done for the row count: the sidebar builds at most 50 children per container
  and appends the rest behind a "Show more" row; every dict/list row gets a
  revealer up front, so expanding one no longer rebuilds the whole tree. Large
  nested containers (50+ items) start collapsed on first sight. The add/edit
  dialog pages list/dictionary items the same way and preserves items that were
  never materialized when the variable is saved.

**Validation**

- Test with 1,000 file values and nested dictionaries; count blob reads per
  rebuild before and after.
- Verify search results, collapse/expand, drag/drop, rename, delete, and
  editing still work.
- Verify thumbnail preference off/on and missing blobs behave gracefully.
- Verify a large image does not block the UI while its thumbnail decodes, and
  that a rebuild during decoding does not apply the result to a removed row.
  `tests/test_previews.py` covers the cache, in-flight sharing, waiter cap, and
  failure handling without a display.
- Verify a large dictionary or list opens and expands without freezing, and that
  saving a partially paged list/dictionary keeps every unloaded item.
  `tests/test_variable_paging.py` covers page slicing and the loaded/unloaded
  merge rules without a display.

---

### P1-2. Project open always deletes and re-extracts assets — resolved

This finding is obsolete. The file variable overhaul replaced extracted
`assets/` with flat `files/<sha256>` archive members and lazy
`FileValue`/`ProjectBlobStore` handles. Opening a project reads the index and
never rewrites an asset tree; unchanged members are reused on save without
reading their bytes. The related round-trip and lazy-open tests live in
`tests/test_project_roundtrip.py`.

---

### P1-3. Subflow library fully loads every subflow on project open — implemented

**Evidence**

- `webstudio/project/subflows.py:106-130` `load_subflow()` calls
  `load_app_state(..., include_subflow_*)`, which reads the archive and restores
  assets.
- `load_library()` calls `load_subflow()` for every `.webstudio` file.
- It is called from:
  - `webstudio/ui/shell/session.py:366` and `:494`;
  - `webstudio/ui/shell/lock.py:175`;
  - `webstudio/settings/ui/pages/subflows.py:186-188`;
  - `webstudio/projects/ui/manager.py:430`;
  - import/rename paths in `project/subflows.py:229`.
- `found` entries include full action trees, variables, chat, and extracted
  assets.

**Why it matters**

Opening one project also opens and unpacks the entire subflow library. A library
with several asset-heavy subflows can multiply the project-open cost. The
settings page and project manager can also block while reloading the library.

**Fix**

- Introduce a lightweight library record built with `read_project_json()` or a
  new metadata-only reader: id, name, path, description, protection flag,
  selected inputs/descriptions, action count, mtime/size.
- Load full subflow actions/variables only when:
  - the user opens the subflow editor;
  - a `Call_Subflow` action actually executes and needs the library definition;
  - an AI tool explicitly requests full contents.
- Cache the metadata index keyed by directory mtime and file mtime; invalidate on
  import, delete, save, rename, or explicit refresh.
- Keep the full-load fallback for compatibility, but do not use it on every
  project open.

**Validation**

- Measure open time with 20 subflows containing assets.
- Verify `Call_Subflow` execution still has everything it needs.
- Verify protected subflows remain unopenable by the AI/command engine but can
  still be opened by the user.
- Verify settings/manager lists show descriptions and protection state without
  full extraction.

---

### P1-4. Save is synchronous, repeated, and re-serializes the whole project — implemented

**Implementation**

- `request_save()` debounces ordinary edits and a worker serializes and writes
  the snapshot. Explicit saves, close, run start, and project switches flush
  synchronously under a shared write lock; the generation counter keeps a late
  worker from clearing newer unsaved changes.
- The archive layer caches its member index by path plus `mtime_ns`, size, and
  inode. A repeated save of an unchanged project skips reading the zip central
  directory, and an external replacement invalidates the cache.
- The manifest stores a `chat_sha256` digest. An unchanged transcript is not
  read back from the archive and the member is not appended again.
- `save_app_state()` no longer encodes and serializes the whole state once just
  to validate it before the real write. The archive layer prepares variables and
  inputs without deep-copying the entire project, and `encode_file_values()`
  reuses containers that contain no file values.

**Evidence**

- `webstudio/command_palette/panel.py:215-226`
  `command_changed()` always calls `rebuild_list_box()` and
  `save_app_state()`; for variable commands it also deep-copies all variables.
- `webstudio/ui/shell/session.py:61-104` calls `write_state_file()` on the UI
  thread.
- `webstudio/project/persistence/project_file.py:120-185`:
  - builds a full state dictionary;
  - redacts `chat` and `ai_run`;
  - normalizes inputs/outputs/subflow fields;
  - validates by calling `json.dumps(state_data)`;
  - calls `write_archive()`.
- `webstudio/project/archive.py:527-540` deep-copies the entire state again and
  calls `_plan_assets()`, which deep-copies variables again.
- `_plan_assets()` walks/statistically inspects every asset and may
  `copy.deepcopy(seen[expanded])`.
- `_zip_snapshot()` reads the manifest; `_update_archive()` clones the whole
  archive and rewrites `project.json`, `chat.json`, and `manifest.json`; each
  write fsyncs.
- `update_chat_member()` reads and serializes the full chat to decide whether to
  rewrite it (`project/chat_archive.py:34-46`).
- Normal command saves are not debounced. `edit/save` intentionally saves, but
  ordinary edits also save through `command_changed()`.

**Why it matters**

Most editing commands can block the UI on serialization, filesystem metadata,
archive cloning, and fsync. In a project with a large chat or many assets, this
is a visible pause after each edit. AI and recorded-action batches multiply it.

**Fix**

- Add a save coordinator:
  - `request_save(reason, force=False)` debounces normal edits (for example
    250–500 ms);
  - `flush_save()` forces a synchronous save for close, run start, project
    switch, destructive operations, or explicit `edit/save`;
  - serialize an immutable snapshot on a worker thread;
  - use a generation counter so a completed old save cannot clear
    `has_unsaved_changes` for a newer edit.
- Keep atomic write/fsync semantics at the final commit point, but do not repeat
  full serialization on the UI thread.
- Cache the asset index and only rescan assets when the variable/input asset set
  or asset metadata changes. Stat by path only when dirty.
- Avoid redundant deep copies: pass ownership of the prepared state where safe,
  or construct the serialized state once.
- Track chat separately: write it only when changed, and avoid reading the full
  existing member when a version/hash is available.
- For AI editing, use a batch transaction (see P1-10) so a multi-command turn
  produces one save, not one per command.

**Validation**

- Confirm no UI-thread save for a normal edit, and that the save lands within the
  debounce window.
- Kill/close during a pending save; confirm the forced flush still writes.
- Verify save failures are reported and do not clear unsaved state.
- Verify archived project members, manifest, backup, and atomic replacement are
  unchanged semantically.

---

### P1-5. AI checkpoints save the whole project on the UI thread — implemented

**Implemented**

- `webstudio/ai/checkpoint.py` holds the headless policy: streaming
  checkpoints stay throttled to one per second, ordinary checkpoints use the
  edit save debounce, forced checkpoints snapshot on the main thread and hand
  the archive write to the save worker, and close uses a blocking checkpoint.
- `_ai_checkpoint(force=False, blocking=False)` carries out that policy.
- `on_close_request()` now uses the blocking checkpoint when a run is active
  or a checkpoint save is still in flight, so the window cannot be destroyed
  before the latest chat/run state reaches disk.
- The existing close guard is preserved: a checkpoint is skipped when the
  editor has unsaved changes, leaving the normal save/discard prompt in charge.

**Evidence**

- `webstudio/ai/ui/run.py:85-103` schedules a checkpoint at most once per second
  but calls `save_ai_chat()` synchronously.
- `webstudio/ai/ui/transcript.py:11-15` `save_ai_chat()` simply calls
  `save_app_state()`.
- `_ai_show_agent_text()` calls `_ai_checkpoint()` after each streamed update.
  The checkpoint is throttled to at most once per second, but each write is
  still a full-project save on the UI thread.
- Force checkpoints also occur at start, finish, approval gates, questions, and
  close.

**Why it matters**

A once-per-second full archive rewrite is expensive and can stutter the UI while
the AI is streaming. It also writes assets and project data that did not change.

**Fix**

- Route checkpoints through the same save coordinator as P1-4.
- Write only the chat/run state when possible, or use a separate sidecar journal
  for the unfinished AI run and merge it into the project archive on normal
  save.
- Coalesce checkpoints with a trailing timer; never queue more than one.
- Keep forced checkpoints for close, crash-sensitive transitions, and approval
  boundaries, but perform them off the UI thread where semantics allow.
- If a full archive save is required for crash safety, snapshot the project on
  the main thread and do the archive work on a worker.

**Validation**

- Simulate a long streaming answer and confirm checkpoint writes are coalesced.
- Kill the process mid-run and verify resume still works.
- Verify closing during an active run still flushes the latest chat/run state.

**Host validation:** `tests/test_ai_checkpoint.py` covers the throttle, the
forced-background choice, the debounced streaming choice, and the blocking
close choice. A process-kill/resume check remains a manual or headless-CLI
follow-up.

---

### P1-6. Runtime takes duplicate full variable snapshots per action — implemented

**Evidence**

- `webstudio/actions/runtime/interpreter.py:117-119` sets
  `flow.pre_snapshot = _recovery_snapshot(runtime_vars)` for every top-level
  action when `track_recovery` is true.
- `track_recovery` is forced on when `journal` or `run_report` is present
  (`interpreter.py:58-60`).
- `_record_journal_action()` at lines 245–255 takes another
  `_recovery_snapshot()` and stores it in the journal.
- `_new_run_report()` is enabled by default through `debug_options` and is
  durable for saved projects (`ui/shell/report.py:149-169`).
- The journal object is created even when durable recovery is disabled, so the
  non-durable journal path still takes snapshots (`ui/shell/journal.py:48-59`).

**Why it matters**

Each top-level action can deep-copy the entire variable state twice. The
benchmark measured 4.1 ms for a 2,000-variable snapshot; with 1,000 actions that
is several seconds of pure copying, repeated for journal and report paths.

**Fix**

- Only take a pre-action snapshot when something actually consumes it:
  - durable journal/resume is enabled; or
  - the recovery/retry UI is enabled and needs the snapshot.
- Share one snapshot between the recovery state and the journal record for the
  same action; do not call `_recovery_snapshot()` twice.
- For non-durable journals, store no variable snapshot, or store a lightweight
  hash/version, because it cannot resume after a crash.
- If recovery must remain available for all runs, snapshot only when the
  variable state has changed since the previous action, using a dirty counter.
- Consider copy-on-write or delta snapshots for very large variable trees.

**Validation**

- Verify Retry/Skip from a failed action still restores the exact pre-action
  variables.
- Verify durable journal resume works and non-durable runs still show the
  journal timeline.
- Add tests for “no journal, no report” and “report only” modes.

---

### P1-7. `notify_vars()` copies and compares full variable state often — implemented

**Evidence**

- `webstudio/actions/runtime/support.py:34-48` takes a full snapshot, queues a
  `VariablesUpdated` event, then compares every top-level value against the
  previous snapshot and queues a `VariableChanged` for each difference.
- About 40 action implementations call `ctx.notify()`, including core variable
  actions and code that runs inside loops.
- `process_ui_queue()` turns `VariablesUpdated` into a full variable-tree rebuild
  (`runner.py:107-111, 169-172`).

**Why it matters**

A loop that updates a variable can trigger a full deep copy, deep comparison,
queue event, and full sidebar rebuild on every iteration. The cost scales with
the size of the entire variable tree, not the one changed value.

**Fix**

- Have variable mutation actions report the keys they changed, or maintain a
  dirty-key set/version on the runtime container.
- Queue only the changed keys and a compact version, not a full snapshot, for
  live updates.
- Coalesce notifications on the worker side (for example 20–50 ms) and emit at
  most one `VariablesUpdated` per UI tick.
- Compare by version/hash for unchanged top-level containers instead of deep
  equality.
- Keep a full snapshot only at run start/finish or when the UI actually needs a
  complete state.

**Validation**

- Test loops that update one variable 10,000 times; confirm event count and copy
  volume are bounded.
- Verify the sidebar shows the final value and interactive variable edits still
  work.
- Verify subflow scopes still show the caller’s project variables as before.

---

### P1-8. Journal writes and timeline refresh scale quadratically — implemented

**Evidence**

- `webstudio/actions/runtime/execution/journal.py:336-352` appends one completed
  entry and calls `_write_locked()` for each top-level action.
- `_write_locked()` at lines 414–430 serializes the entire journal (including
  the complete `completed` list and current variables) and writes it atomically
  with fsync whenever `durable` is true.
- `view_snapshot()` at lines 229–251 copies the entire completed list on every
  UI refresh.
- `ui/shell/journal_view.py:164-237` rebuilds entry dicts, sorts all entries,
  and updates rows on every refresh. It appends rows without a practical cap.
- `_running_action_index()` linearly scans top-level actions.

**Why it matters**

With crash recovery enabled, a 5,000-action run writes a growing JSON file 5,000
times. That is O(n²) bytes and fsyncs. The live journal view also performs
O(n log n) work per refresh and grows the row count without bound.

**Fix**

- Use an append-only journal format (for example NDJSON or a record per line)
  for per-action events; write a compact terminal summary at the end.
- If the existing JSON format must be preserved for compatibility, throttle
  durable writes (for example every N actions or every 250 ms) and always force
  a flush at failure/finish. Use a compact in-memory completed list.
- Provide an incremental `view_snapshot(since_version)` or event stream for the
  timeline; update only new/changed entries.
- Cap the visible timeline (for example 500 rows) and provide “show all”/export.
- Maintain an index or use ids for running-action lookup.

**Validation**

- Compare byte writes and fsync count for 1,000 actions before/after.
- Verify resume after a crash at various points.
- Verify the journal view shows completed, skipped, running, and failed entries
  in the same order.

---

### P1-9. Undo/redo stacks are unbounded and store full copies — implemented

**Evidence**

- `webstudio/ui/shell/history.py:42-47` deep-copies all actions for each undo
  state and strips only `collapsed`.
- `_project_history_state()` at lines 273–282 also deep-copies variables,
  project inputs, and project outputs.
- `push_undo_state()` appends without a limit (lines 284–288).
- `perform_undo()` and `perform_redo()` create another current-state snapshot
  and push it onto the opposite stack (`history.py:332-347, 382-390`).
- Stacks are initialized empty and never trimmed
  (`ui/shell/build.py:118-119`).

**Why it matters**

Memory grows with the number of commands multiplied by the full project size.
A large project with hundreds of edits can retain many complete copies of all
actions and variables. Each edit also pays a full deep copy before it happens.

**Fix**

- `webstudio/app/command_history.py` now exposes `MAX_UNDO_STATES` (50),
  `MAX_UNDO_BYTES` (256 MB), and `trim_undo_stack()`. Trimming first applies
  the count cap, then drops the oldest states until the estimated total fits
  the memory budget, always keeping the newest state even when it alone
  exceeds the budget.
- `_project_history_state()` estimates the snapshot once with
  `estimate_state_size()` and caches it in `UNDO_SIZE_KEY`. The estimator walks
  the live object graph, counts shared sub-trees once, ignores blob bytes that
  live in the blob store, and uses identity checks for the common container and
  scalar types so the walk costs roughly a third less than the original
  `isinstance`/`sys.getsizeof` version.
- `record_command_history()` trims only after the newest state has been tied to
  its command-history row, and `perform_redo()` trims after pushing the restored
  state, so the cap never breaks `command_history_id` correlation. Redo is
  naturally bounded by the undo cap.
- Coalescing adjacent edits and compressed/serialized/delta snapshots were not
  required to bound memory; they remain optional follow-ups if profiling shows
  the per-edit deep copy is still dominant.

**Validation**

- `tests/test_command_history.py` covers the count cap, the memory budget,
  keeping the newest over-budget state, nested values, shared sub-trees, and
  container subclasses such as `VariableList`.
- Undo/redo behavior across add, edit, delete, move, variable changes, and
  subflow edits is unchanged because snapshots still hold the same live object
  graphs; the cap only removes old snapshots.
- `tests/test_performance_stress.py` pushes 1,000 edits against a shared
  1,000-action project and confirms the stored-size path stays linear and the
  stack stays bounded. Peak RSS in a real desktop session remains a manual
  measurement.

---

### P1-10. AI and recorder command batches rebuild and save per command — implemented

**Evidence**

- `webstudio/ai/agent/tools/commands.py:480-511` executes each command in a
  batch with `carry_out()` in a loop.
- Each command handler calls `target.command_changed()`, which triggers a full
  action-list rebuild and `save_app_state()`.
- The browser recorder does the same per recorded action in
  `webstudio/browser/ui/recorder.py:140-151`, then rebuilds and saves again
  after the loop.
- `command_changed()` also deep-copies all variables for variable commands
  (`command_palette/panel.py:223-226`).

**Why it matters**

An AI turn that applies 10 edits performs 10 full tree rebuilds and 10 full
project saves. Recording a rapid sequence of browser events does the same. This
is a major contributor to pauses during AI work and recording.

**Fix**

- Add a command-batch/transaction context:
  - begin batch: suppress `command_changed()` rebuild/save;
  - apply commands;
  - end batch: one undo snapshot (chosen policy: the first mutating command
    captures the pre-batch state), one rebuild, one debounced save;
  - preserve per-command success/failure reporting and partial-application
    semantics.
- For the recorder, pass all recorded actions into one batch and apply them with
  one command-engine transaction.
- Keep forced saves for explicit `edit/save` and before risky operations.

**Validation**

- Verify a multi-command AI batch produces one rebuild and one save.
- Verify failure halfway through still leaves earlier commands applied and
  reports the same result.
- Verify undo after a batch is one step: the first mutating command captures
  the pre-batch state and later commands reuse it.
- Verify recorded typing/click sequences still produce the same actions and
  undo behavior.

---

### P1-11. Command-history console grows and re-renders every command — implemented

**Evidence**

- `webstudio/ui/shell/history.py:111-155` appends a `command_history` entry for
  every successful command from the palette, AI, dialogs, and recorder.
- There is no cap or trimming step.
- `_refresh_command_history_console()` at lines 186–203 removes every child,
  copies the whole list, and constructs a `CommandHistoryRow` for every entry
  after every command, undo, and redo.
- Each row builds labels, tooltips, and CSS classes; long AI sessions or
  recorded sequences can accumulate thousands of rows.

**Why it matters**

The command console is a full widget rebuild on the same path as every command.
Combined with the action-tree rebuild and synchronous save in `command_changed`,
it adds another O(history) cost to each edit. The memory held by the entries is
small, but the widget construction and layout are not.

**Fix**

- Cap retained command history (for example 500–1,000 entries) by count and
  optionally by age; keep the newest entries.
- Update the console incrementally: append the new row, remove the oldest row
  when over the cap, and only rebuild fully on project switch or explicit
  refresh.
- Handle undo/redo entries whose original history row was trimmed: the current
  `_command_history_index()` already tolerates a missing id, but test this path.
- For AI/recorder batches, add one summary row per batch rather than one per
  command where the UX allows it.
- If history is later shown in a larger view, use a model-backed list rather
  than one widget per entry.

**Validation**

- Verify undo/redo still removes/restores the matching history row for retained
  entries.
- Verify trimming the oldest rows does not break undo/redo of newer commands.
- Verify the console still shows palette, AI, dialog, and recorder commands.
- Test with 1,000+ commands and confirm bounded row count and update time.

---

### P2-1. Project manager run mode loads the project twice — implemented

**Evidence**

- `webstudio/projects/ui/manager.py:319-339` loads the project with
  `load_app_state()` only to check that it has actions.
- `_enter_run_mode()` loads the same project again at
  `webstudio/projects/ui/run_view.py:210-216`.
- Both loads restore assets.

**Why it matters**

Starting a run from the project manager pays the full open/extraction cost
twice. With large assets, this is a noticeable delay before the run starts.

**Fix**

- Pass the loaded actions, variables, config, and chat into `_enter_run_mode()`,
  or cache the loaded state on the manager for the duration of the run.
- If the project changes between the check and the run, reload once only after
  a file mtime/size check.
- Combine with P1-2 so the second load does not re-extract assets anyway.

**Validation**

- Confirm one `load_app_state()` call when starting a run from the manager.
- Verify the “no actions” message and unreadable-project message still work.

---

### P2-2. AI tool result trimming repeatedly serializes whole results — implemented

**Implementation**

- `_trim_overview_result()` encodes each action and variable once, then chooses
  the largest prefix from those lengths. It preserves the existing action-first
  rule: variables are only offered after every action fits.
- `_trim_tree_result()` encodes each node once and tracks the serialized size of
  the assembled prefix while adding nodes, instead of re-encoding the whole tree
  for every binary-search step.
- Both helpers still return valid JSON, keep the same totals/returned counts and
  hints, and are covered by `tests/test_ai_tool_trimming.py`.

**Evidence**

- `webstudio/ai/agent/tools/common.py:86-101` `_json_result()` serializes and
  redacts the entire result before truncating it.
- `_trim_overview_result()` at lines 109–163 serializes the full result once,
  then binary-searches candidate sizes, serializing the whole candidate at each
  step.
- `_trim_tree_result()` at lines 165–234 walks the tree, builds a candidate for
  each binary-search step, and serializes it again.
- `_value_kind()` performs `os.path.isdir()` and `os.path.isfile()` for every
  string value, and `_child_count()` performs `os.path.isdir()` again for
  strings while formatting results. The latter deliberately returns `None` for
  folders rather than listing them, but the repeated stats still add up.

**Why it matters**

Project overviews and browser DOM trees can be large. Trimming them can cost
several full JSON encodings of nearly the same data. This delays every tool
result returned to the model and increases the chance of UI/agent stalls.

**Fix**

- Compute retained size incrementally while traversing actions/variables/nodes,
  stopping at the byte budget instead of binary-searching full serializations.
- Precompute per-entry encoded sizes once; reuse them for the budget.
- Use a streaming encoder that stops after the budget and marks the result
  truncated.
- Cache path classification for tool results by path/mtime; avoid `listdir`
  just to count children unless the model explicitly asks for a count.

**Validation**

- Compare retained structures and truncation metadata for a range of large
  projects.
- Ensure the response is always valid JSON.
- Verify the model still receives the total/returned counts and the hint.

---

### P2-3. `tool_specs()` rebuilds large static literals on every model call — implemented

**Evidence**

- `webstudio/ai/agent/tools/specs.py:10` constructs the full tool-definition
  list as a function literal.
- It is called from `webstudio/ai/ui/model.py:385` and `resume.py:140` for each
  model invocation.
- The definitions are static for a given AI mode.

**Why it matters**

A long agent run can make up to `MAX_STEPS` model calls, rebuilding and
re-allocating hundreds of dictionaries and strings each time. This is not the
largest cost, but it is easy to remove.

**Fix**

- Build the definitions once per mode and cache them.
- Return a deep copy only if a caller mutates them; otherwise reuse the immutable
  structure.
- Keep mode-specific differences in small overlays.

**Validation**

- Verify the exact tool schema sent to the provider is unchanged.
- Verify build/agent mode tool visibility and names are unchanged.

---

### P2-4. Startup builds the whole editor before the user chooses a project — intentional

**Decision (2026-11-07):** the eager idle build is intentional. It pre-warms
the editor while the project manager is visible, so opening a project presents
a ready window instead of constructing the shell at that moment. The code was
restored unchanged after review; this item is not a pending change. If startup
profiling ever shows the idle build stalling the manager, the smaller fix is to
split that existing build into idle slices, not to remove the pre-warm.

**Evidence**

- `webstudio/main.py:127-141` shows the project manager, then
  `GLib.idle_add(self._build_editor_in_background)`.
- The idle callback runs as soon as the main loop is idle; it does not make the
  build incremental or truly background.
- `_build_window_shell()` and `_finish_window_setup()` construct the editor
  widgets up front; `_prepare_empty_project()` initializes the empty project
  state before that (`ui/shell/build.py:24-50, 51, 137, 603`).
- `_finish_window_setup()` calls `rebuild_var_list()` and `rebuild_list_box()`
  (`ui/shell/build.py:652-653`).
- Window map calls `describe_icon_controls(window)` over the whole hierarchy
  (`main.py:20-25`, `ui/a11y.py:86-97`).

**Why it matters**

On a slow machine or a large default layout, the manager can appear and then
become unresponsive while the hidden editor is constructed. The comment says
“background”, but the work still runs on the GTK main thread.

**Fix**

- Build the editor only when a project is opened or the user explicitly needs
  it, or split construction into small idle slices with a progress/placeholder
  state.
- Build the empty action/variable panels lazily; populate them after a project
  is loaded.
- Defer non-essential setup (browser tab seeding, accessibility pass, panel
  layout) until the window is actually shown.
- Add timing instrumentation around `_finish_window_setup()` to verify the
  improvement.

**Validation**

- Measure time from `do_activate()` to first interactive frame of the manager.
- Verify opening a project still presents the correct editor state.
- Verify no browser tab is created for a project the user did not open.

---

### P2-5. Accessibility pass walks entire windows and rebuilt rows — implemented

**Evidence**

- `webstudio/main.py:23-25` calls `describe_icon_controls(window)` on every
  window map.
- `webstudio/ui/a11y.py:86-97` walks the whole widget tree and inspects every
  widget.
- `ui/editor/actions.py:499` and `ui/editor/variables.py:444` call it for every
  row built during a rebuild.
- `ui/ai/ui/chat_view.py:184`, `ui/ai/ui/tools.py:44`, and settings/browser
  dialogs also call it per row.

**Why it matters**

If a rebuilt row contains several icon-only buttons, the walk visits them
repeatedly. A full window walk on map duplicates work that row-level calls
already did. This is secondary to the rebuild cost but becomes relevant with
thousands of rows.

**Fix**

- Prefer row-level accessibility setup for rows that already call it; skip the
  full window walk when all rows are known to be covered.
- Track which widgets have already been processed (the weak set already helps)
  and avoid re-walking unchanged containers.
- If a full pass is needed, schedule it as an idle task after the window is
  visible and only once.

**Validation**

- Verify every icon-only control still has the expected accessible name.
- Verify tooltip changes still update the accessible name.
- Measure map time for a 5,000-row editor.

---

### P2-6. Browser recorder probes and saves per recorded event — implemented

**Implemented**

- `_queue_recorded_action()` now coalesces events with a 150 ms trailing
  timer (`RECORD_BATCH_MS`) instead of an idle callback, so a click, the
  following typing, and a key press land in one command batch.
- A command batch now takes one undo snapshot: the first mutating command
  captures the pre-batch state and later commands reuse it. This also gives AI
  command batches their intended single undo step.
- The recorder probe is bounded to 0.5 seconds (`RECORDER_PROBE_TIMEOUT`) and
  keeps the existing two-second per-selector cache, so a slow page cannot hold
  the event handler for the full five-second probe timeout.
- The existing ignore filter, frame wrapping, and one-save-per-batch behavior
  are unchanged.

**Evidence**

- `webstudio/browser/ui/recorder.py:317-325` calls
  `_locator_match_description()`, which runs `probe_locator()` against the live
  page, for each recorded event.
- `_append_recorded_actions()` at lines 107–152 applies each action through the
  command engine, then rebuilds and saves after the loop.
- The recorder script flushes typing on target changes, clicks, key presses, and
  scrolls, so a fast interaction sequence produces many events.

**Why it matters**

Recording is user-paced, but a page round-trip per event plus a rebuild/save per
event can make recording feel laggy and can create large undo stacks.

**Fix**

- Batch recorded events over a short window (for example 100–200 ms) and apply
  them in one command transaction.
- Probe the live page only when producing the user-facing match description, or
  debounce it; do not block the event handler on a failed/slow probe.
- Reuse one undo snapshot per recording burst and one save at the end of the
  burst.
- Keep the existing ignore-filter and frame-wrapping behavior.

**Validation**

- Record a sequence of clicks/typing and compare the produced actions.
- Verify the match description still appears when available.
- Verify undo granularity and saved state after recording stops.

**Host validation:** `tests/test_command_history.py` covers the one-snapshot
rule and `tests/test_recorder_actions.py` still checks the frame/ignore/flush
source contract. A live recorder burst remains a manual check.

---

### P3-1. Settings writes fsync every change — implemented for UI preferences

**Implemented**

- `ApplicationState.set_ui_preferences()` applies a preference change to the
  live dict without writing; `persist_ui_preferences()` performs the atomic
  write.
- `WindowSessionMixin.on_ui_preferences_saved()` applies the change and the
  visible refresh immediately, then coalesces the file write with a 300 ms
  timer. Closing the window flushes a pending preference write.
- Execution settings, AI settings (including the API key), and recent-project
  writes keep their immediate atomic/durable path.

**Evidence**

- `webstudio/settings/storage.py:40-48` calls `atomic_write_text()`, which
  writes, flushes, fsyncs, renames, and fsyncs the directory
  (`webstudio/utils/files.py:67-99`).
- AI settings, UI preferences, recent projects, and execution settings all use
  this path.

**Why it matters**

Settings changes are infrequent, so this is not a major user-visible cost.
However, writing the same small file multiple times in a burst (for example AI
settings edited field by field) adds unnecessary fsyncs.

**Fix**

- Keep the atomic/durable write for explicit “Save” and security-sensitive
  changes.
- For non-critical UI preferences, coalesce writes in a short debounce or write
  once when the settings dialog closes.
- Do not weaken durability for the API key or execution safety settings without
  an explicit decision.

**Validation**

- Verify settings survive a crash/close at each stage.
- Verify AI keys remain private and file permissions remain `0600`.

**Host validation:** `tests/test_application_state.py` covers applying a
preference before the write and persisting it separately; the existing
`tests/test_settings_storage.py` permission and round-trip checks still pass.

---

### P3-2. Browser profile sync zips the whole profile — implemented as a safe skip

**Implemented**

- `webstudio/browser/profiles/sync.py` keeps a per-working-directory
  fingerprint of `(file count, total bytes, newest mtime_ns)`. Cache
  directories and lock files are excluded because the archive does not contain
  them; SQLite sidecars are included so a WAL-only change still triggers a
  snapshot.
- `_sync_one()` skips the zip when the fingerprint matches the last
  successfully archived tree and the archive still exists. If the tree changes
  during the zip, the fingerprint is dropped so the next sync runs again.
- `forget_profile()` drops the fingerprint on rename/delete, and the key
  includes the absolute working root so tests and profile switches cannot
  reuse another root's fingerprint.
- The `.wsp` format, SQLite backup path, and worker/debounce behavior are
  unchanged.

**Evidence**

- `webstudio/browser/ui/profiles.py:50-82` correctly moves profile syncing to a
  worker and coalesces requests.
- `webstudio/browser/profiles/archive.py:151-191` still walks and zips the
  entire profile for every dirty snapshot, including SQLite backup copies.
- `prepare_working_dir()` extracts the full profile only when a working copy is
  missing or empty (`archive.py:240-260`).

**Why it matters**

Profile zipping can take seconds, but it is already off the UI thread and
debounced. This is a lower priority than the project archive paths.

**Fix**

- If profiling shows profile sync still hurts, maintain a manifest of file
  mtimes/sizes and rewrite only changed members, or use a content-addressed
  profile store.
- Keep the SQLite backup path for consistency.
- Avoid changing the `.wsp` format without a migration plan.

**Validation**

- Verify browser state survives a close during an active sync.
- Verify profile switching still restores cookies/history as before.

**Host validation:** `tests/test_profile_sync.py` covers unchanged-tree skips,
changed-tree rewrites, cache-file changes, and fingerprint invalidation.
Desktop profile switching remains a manual check.

---

### P3-3. Miscellaneous lower-priority observations — implemented/reviewed

**Implemented**

- `RunReport.view_snapshot(offset=0, limit=None)` can page the action list,
  and the report dialog builds the first 200 rows with a “Show more actions”
  button instead of deep-copying and constructing every row at once.
  `action_total` keeps the full recorded count visible.
  `tests/test_report_dialog_live.py` drives both pages of a 405-action report
  on a real GTK session.
- The archive index cache, copy-on-write `write_archive()` preparation, and
  trimmed `_json_result()` work from P1-4/P2-2 already cover the repeated-set,
  deep-copy, and redact-before-truncate observations.

**Reviewed and deliberately left unchanged**

- `recent_projects.visible_projects()` stats at most 24 recent paths plus one
  managed directory. That is bounded and cheap; caching it would risk showing a
  stale manager list after create/delete/rename, so it stays uncached.
- `VFS.entries(recursive=True)` is only used by explicit folder-listing
  actions, not UI/display paths.
- `cleanup_stale()` is a bounded `listdir` on the run worker, not the UI thread.
- `RunReport.finish()` already deep-copies only the failed action.

These are not worth a standalone project but are safe to fix while touching the
area:

- `recent_projects.visible_projects()` — reviewed; bounded and left uncached
  so a create/delete/rename is visible immediately.
- `describe_icon_controls()` and per-row accessibility — done in P2-5: one
  idle full-window pass plus row/page-level passes.
- `RunReport.view_snapshot()` — done: paged snapshots and a “Show more” report
  list.
- `RunReport.finish()` — already reasonable; no change.
- `_archive_matches()` — done in P1-4: the archive index cache avoids the
  repeated set rebuilds.
- `write_archive()` / `_plan_assets()` — done in P1-4: copy-on-write
  preparation removes the extra deep copy.
- `_json_result()` — done in P2-2: encode once and trim from the encoded
  lengths.
- `VFS.entries(recursive=True)` — reviewed; only explicit folder-listing
  actions call it, not UI/display paths.
- `cleanup_stale()` — reviewed; bounded and already on the run worker.

---

## 6. Phased implementation plan

### Phase 0 — Instrument and lock down the baseline (1–2 days)

Goal: make every later change measurable and avoid guessing.

1. Add a small `tests/perf/` or `tools/perf/` benchmark script (not part of the
   default test suite) covering:
   - save/load with 100, 1,000, 5,000, and 10,000 assets;
   - 100, 1,000, 5,000, and 10,000 actions;
   - `RunReport` recording for those sizes;
   - undo snapshot cost and memory;
   - runtime snapshot count for a run;
   - AI chunk callback count and text length.
2. Add optional timing instrumentation behind an environment variable for
   `rebuild_list_box()`, `rebuild_var_list()`, `save_app_state()`, and
   `_ai_show_agent_text()`.
3. Capture a desktop profile with `py-spy` or `perf` while:
   - opening a 5,000-file project;
   - editing an action;
   - running a 1,000-action workflow;
   - streaming a long AI answer.
4. Record current behavior with the existing test suite: `python3 -m unittest
   discover -s tests -q`, `ruff check webstudio tests`, `compileall`.

**Exit criteria:** repeatable numbers and a profile baseline; no behavior
changes.

### Phase 1 — Stop the worst UI and runtime stalls (implemented)

1. Replace run-event full rebuilds with row-map highlight updates (P0-1).
2. Make collapsed action subtrees lazy and remove per-level CSS providers
   (P0-2).
3. Cap and debounce command-palette results (P0-3).
4. Replace `RunReport` linear lookup/recount with indexes and counters (P0-4).
5. Coalesce AI chunks and remove per-chunk full-text/row scans (P0-5).

**Exit criteria:** no full action-list rebuild during a run; bounded palette
rows; linear report recording; smooth synthetic AI stream.

### Phase 2 — Remove repeated I/O from open/save (3–5 days)

1. ~~Metadata-only subflow library with lazy full load (P1-3).~~ Done:
   `load_library()` reads metadata and `ensure_subflow_loaded()` loads on use.
2. ~~Save coordinator (P1-4).~~ Done: debounced saves serialize and write on a
   worker, the archive index and chat digest avoid repeated reads, and save
   preparation no longer deep-copies the whole project.
3. ~~Async/coalesced AI checkpoints (P1-5).~~ Done: streaming checkpoints
   use the edit debounce, forced checkpoints use the save worker, and close
   uses a blocking checkpoint so the window cannot outrun the write.
4. ~~Batch transactions for AI and recorder commands (P1-10).~~ Done: batches
   rebuild and save once.
5. ~~Cache/debounce variable sidebar preview and thumbnail work (P1-1).~~ Done:
   content-id preview cache, a 180 ms search debounce, and off-thread image
   thumbnail decoding with a main-loop callback.

**Exit criteria:** opening a project does not fully decode every subflow;
normal edits do not block the UI on save. Multi-command AI turns and recorded
event batches already produce one rebuild and one save. Asset extraction is no
longer part of this phase because flat lazy archives replaced it.

### Phase 3 — Make runtime bookkeeping linear (2–4 days)

1. ~~Single snapshot per action and only when recovery needs it (P1-6).~~ Done:
   the post-action snapshot is reused as the next action's pre-action state.
2. ~~Dirty-key/batched variable notifications (P1-7).~~ Done: snapshots are
   coalesced to one per 50 ms with a forced flush at loop end.
3. ~~Incremental journal/timeline updates and bounded durable writes (P1-8).~~
   Done: coalesced writes and a 1,000-entry bounded timeline with row removal.
4. ~~Bounded undo/redo with structural or serialized snapshots (P1-9).~~ Done:
   50-state cap plus a 256 MB estimated-memory cap; coalescing and
   serialized/delta snapshots remain optional follow-ups.
5. ~~Bound and incrementally update the command-history console (P1-11).~~ Done:
   1,000-entry cap and append/trim rows without a full rebuild.
6. ~~Remove the double project load in manager run mode (P2-1).~~ Done.
7. ~~Optimize tool-result trimming (P2-2); cache tool specs (P2-3)~~ Done:
   each entry or node is encoded once and the retained prefix is chosen from
   those lengths.

**Exit criteria:** 5,000-action run overhead is near-linear; memory stays bounded
over long edit sessions; journal writes do not grow quadratically; the command
console stays bounded.

### Phase 4 — Startup, accessibility, and polish (2–3 days)

1. ~~Defer/chunk editor construction and avoid full hidden-window work
   (P2-4).~~ Reviewed and left unchanged: the eager idle editor build is
   intentional; the shell is pre-warmed while the manager is visible.
2. ~~Target accessibility setup to new rows and visible windows (P2-5).~~ Done:
   one idle full-window pass plus row/page-level passes.
3. ~~Batch recorder events and debounce locator probes (P2-6).~~ Done: a
   150 ms trailing batch, a 0.5 s probe bound with the two-second cache, and
   one undo snapshot per command batch.
4. ~~Coalesce settings writes and review profile archive work (P3-1, P3-2).~~
   Done: UI preference writes are debounced and flushed on close, and profile
   sync skips an unchanged working tree by fingerprint.
5. ~~Apply the small safe fixes from P3-3.~~ Done: paged report snapshots and
   the report dialog’s “Show more” list; the remaining observations are
   reviewed above.

**Exit criteria:** manager becomes interactive quickly; recording remains
responsive; no regressions in settings or profile behavior.

---

## 7. Testing and behavior-preservation plan

### Existing tests

Before starting implementation, rerun and record:

```bash
python3 -m unittest discover -s tests -q
ruff check webstudio tests
python3 -m compileall -q webstudio tests
```

The current suite has 67 test files and last reported 668 passed, 33 skipped
(701 passed, 0 skipped with the GTK/WebKit live suite enabled). Keep all
existing tests passing after each phase.

### New focused tests

Add tests for the behavior that the optimizations could accidentally change:

- **Action tree**
  - collapsed subtree is not built until expanded;
  - rows keep stable ids after add/delete/move;
  - running highlight/ancestor expansion still works;
  - selection, drag/drop, and keyboard navigation.
- **Command palette**
  - result cap reports the correct total;
  - filtering still finds deep actions/variables;
  - “run this line” still appears at the right time.
- **Report**
  - indexed lookup matches the old reverse-scan behavior for repeated paths;
  - counters match a full recount after success/skip/retry/failure;
  - report serialization remains valid JSON;
  - a paged `view_snapshot()` returns the requested page, the full
    `action_total`, and copies rather than sharing the live action dicts.
- **Assets**
  - unchanged project open does not rewrite assets;
  - one changed asset rewrites only that asset;
  - stale assets are pruned;
  - missing/permission-denied files behave as before.
- **Subflows**
  - metadata-only records expose the same names/descriptions/protection;
  - `Call_Subflow` still loads the full definition on execution;
  - protected subflows remain blocked for AI/command opening but openable by
    the user.
- **Runtime snapshots**
  - Retry/Skip restores the exact pre-action variables;
  - durable journal resume still works;
  - report-only and no-journal modes behave correctly.
- **Undo/redo**
  - cap preserves the newest states and command-history correlation;
  - the first mutating command in a batch captures one snapshot and later
    commands reuse it, while commands outside a batch keep their own step;
  - undo/redo after a batch has the intended granularity.
- **Command history**
  - cap preserves the newest entries;
  - appending/trimming keeps the visible order;
  - undo/redo still finds retained entries and tolerates trimmed ones;
  - a long AI/recorder session leaves a bounded number of rows.
- **Variable sidebar and editor**
  - a large container builds only its first page and "Show more" appends the next;
  - expanding a large container does not rebuild the whole tree;
  - saving a partially paged list/dictionary keeps every unloaded item;
  - large nested containers start collapsed on first sight.
- **AI**
  - chunk coalescing does not lose the final text;
  - redaction remains complete in saved chat;
  - streaming checkpoints stay throttled, forced checkpoints choose the save
    worker, and close chooses a blocking checkpoint;
  - resume/checkpoint/cancel behavior is unchanged;
  - tool schema output is byte-for-byte equivalent where feasible;
  - overview trimming keeps actions before variables and tree trimming keeps
    valid parent links, valid JSON, and the same truncation metadata.
- **Save coordinator**
  - debounced save lands;
  - forced flush on close/run/switch works;
  - a failed save leaves unsaved state set;
  - old save completion cannot clear a newer dirty state;
  - a repeated save reuses the archive index, an external replacement
    invalidates it, an unchanged chat member is not read back, and saving does
    not mutate the caller's actions, variables, or inputs;
  - UI preferences apply before their write and persist separately;
  - an unchanged browser-profile working tree skips the zip, a changed tree
    rewrites it, and forgetting a profile drops its fingerprint.

### Performance regression tests

Keep these opt-in (`WEBSTUDIO_PERF=1`) so the normal suite stays fast:

| Test | Suggested budget |
|---|---|
| Rebuild 1,000 top-level actions | < 100 ms |
| Run-event highlight update | < 16 ms and no full rebuild |
| Rebuild 1,000 visible variable rows from cache | < 100 ms |
| Variable search over 1,000 rows | < 150 ms |
| Unchanged 5,000-file project reopen | < 200 ms on tmpfs, no rewrites |
| Incremental save with unchanged assets | < 50 ms to schedule, UI block < 16 ms |
| `RunReport` 5,000 actions | near-linear, < 10× the 500-action time |
| Command palette 10,000 actions | bounded rows, < 150 ms |
| AI stream 1,000 chunks | bounded callbacks, no O(n²) growth |
| Undo stack after 1,000 edits | below configured memory cap |
| Command history after 1,000 commands | bounded rows, update < 50 ms |

These are starting targets, not hard release gates. Adjust after desktop
profiling and real project measurements.

### Automated desktop checks

Run the real GTK/WebKit path on a desktop session:

```bash
env -u LD_LIBRARY_PATH WEBSTUDIO_GTK_TESTS=1 \
  python3 -m unittest discover -s tests -q
```

- `tests/test_startup_live.py` opens the real project manager and waits for the
  eager editor prewarm to finish.
- `tests/test_report_dialog_live.py` pages a 405-action report through both
  "Show more actions" clicks.
- `tests/test_performance_stress.py` runs 5,000 actions and pushes 1,000 edits
  through the bounded undo stack.
- The B2–B6 live browser tests exercise the real WebKit driver, including the
  file-variable upload/download/screenshot paths.

On this host the live suite reports **701 passed, 0 skipped**; without the live
suite the host run reports **668 passed, 33 skipped**.

### Remaining manual desktop checks

GTK cost and human interaction still need a real session for:

- Open the manager and immediately click an action while the editor builds.
- Open a project with a large asset folder twice; watch CPU and disk I/O.
- Edit one action in a 5,000-action workflow; check typing/scroll responsiveness.
- Run a 1,000-action workflow with debug options and the journal enabled; check
  UI smoothness and journal timing.
- Stream a long AI answer with secrets present; check redaction and scrolling.
- Record a browser interaction burst; check action insertion and undo.
- Undo/redo through a long editing session; watch peak memory.
- Switch profiles and confirm cookies/history still restore.
- Run a long AI session; check that the command console stays responsive and
  bounded.

---

## 8. Key risks and guardrails

These are the ways the optimizations could break existing behavior:

1. **Asynchronous save races.** A background save must not mark a newer edit as
   saved. Use an immutable snapshot plus a generation counter, and force-flush on
   close/switch/run.
2. **Lazy action rows.** Selection, keyboard focus, drag/drop, search, and
   auto-expand rely on row identity. Keep a stable model-to-row map and test
   these interactions explicitly.
3. **Debounce losing writes.** A crash during a debounce window must not lose
   user edits beyond the accepted window. Force a flush on close and before
   destructive operations; consider a short maximum delay.
4. **Snapshot suppression breaking recovery.** Skipping a snapshot is only safe
   when no recovery consumer needs it. Test Retry/Skip and durable journal resume
   separately.
5. **Incremental extraction leaving stale assets.** Compare against the manifest
   and prune only project-owned members; never touch arbitrary files outside the
   asset root.
6. **Truncation/capping hiding data.** Show total counts, provide “type to
   narrow” or “show all”, and keep the existing valid-JSON guarantees.
7. **AI text ordering/loss.** Coalescing must always apply the latest complete
   text, and cancellation/resume must still preserve the final message.
8. **Archive compatibility.** Do not change on-disk member meanings or drop
   legacy support without a migration. Keep atomic replacement, backups, and
   fsync semantics for committed saves.
9. **Subflow protection.** Any lazy or metadata-only subflow path must preserve
   the completed protection rules: the user can open protected subflows, but
   the command engine/AI cannot.
10. **Deepcopy/equality assumptions.** Several paths rely on copied state being
    independent. Introduce sharing only where mutation cannot leak across
    threads or UI snapshots.

---

## 9. Coverage summary

| Area | Reviewed | Main conclusion |
|---|---|---|
| Startup and application shell | `main.py`, `ui/shell/build.py`, session/layout/status | Editor construction is deferred only to idle, not truly backgrounded |
| Action editor | `ui/panels/actions.py`, `ui/editor/actions.py`, `actions/tree.py` | Full recursive rebuild, collapsed subtrees built, per-level CSS providers |
| Variable editor | `ui/panels/variables.py`, `ui/editor/variables.py`, variables package | Repeated filesystem, thumbnail, and text I/O; no search debounce |
| Command engine/palette | `command_engine/`, `command_palette/` | Batches rebuild/save per command; palette output uncapped |
| Project persistence | `project/archive.py`, `project/persistence/`, `chat_archive.py` | Full re-extraction on load; synchronous full saves and chat reads |
| Subflows | `project/subflows.py`, settings/UI callers | Library fully loaded on project open and settings reload |
| Runtime | `actions/runtime/`, interpreter/report/journal/support | O(n²) report, duplicate snapshots, full journal rewrites |
| Undo/history | `ui/shell/history.py` | Unbounded full project snapshots and a full command-console rebuild per command |
| AI | `ai/agent/`, `ai/ui/` | Per-chunk whole-text work, whole-project checkpoints, repeated result trimming |
| Browser | `browser/ui/recorder.py`, `browser/profiles/` | Recording saves per event; profile sync already backgrounded |
| Projects manager | `projects/ui/manager.py`, `projects/ui/run_view.py` | Double project load for run; list refresh is bounded |
| Settings/utilities | `settings/storage.py`, `utils/files.py` | Correct atomic writes; fsync cost is acceptable except bursts |
| VFS and file actions | `actions/runtime/vfs.py` | Explicit recursive operations are expected; keep off UI paths |

---

## 10. Definition of done for the optimization work

The work is complete when:

1. A run of a large workflow does not rebuild the whole action list on every
   `ActionStarted`/`Highlight`, and the editor remains responsive.
2. Collapsed action subtrees are not constructed until expanded.
3. The command palette never constructs an unbounded number of rows.
4. `RunReport` recording is linear with respect to action count.
5. Opening an unchanged project does not rewrite its entire asset tree.
6. Opening a project does not fully load every subflow archive.
7. Normal edits are saved through a debounced background pipeline, with forced
   flushes on close/switch/run and no lost-write race.
8. AI streaming cost per chunk is bounded, checkpoints are coalesced, forced
   checkpoints use the save worker, and close flushes a blocking checkpoint.
9. Runtime recovery snapshots are taken only when needed and at most once per
   action.
10. Journal, undo/redo, command history, and live views have explicit
    memory/write bounds.
11. All existing tests pass, new focused tests pass, and the opt-in performance
    tests show the expected improvements.
12. The completed subflow/AI behavior remains intact: descriptions, AI tools,
    palette switching, protected subflows, adaptive `\set`, and their tests.
