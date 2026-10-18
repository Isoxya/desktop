# WebStudio — Code Audit: Potential Issues and Failure Points

- **Date:** 2026-11-11
- **Repository:** `/var/home/skibidi/webstudio`
- **Commit audited:** `9a61ff8 Show run failures in the status bar only`
- **Scope:** all Python packages under `webstudio/` (382 files, ~67,850 lines) and the
  test suite (106 files, ~20,470 lines), plus packaging/config files.
- **Method:** static review of high-risk modules, targeted reproductions, full test
  suite, and an extended Ruff pass. Performed directly, without subagents. No
  source files were changed.
- **Deliverable:** this report only.

## Environment and baseline results

| Check | Result |
|---|---|
| `ruff check .` (project config) | All checks passed |
| Full test suite | **1 failed, 903 passed, 138 skipped, 402 subtests passed** in ~17.6 s |
| Failing test | `tests/test_scripting_safety.py::PythonSafetyTest::test_memory_limit_is_available_to_the_subprocess` |
| GTK-live tests | Cannot even be collected in this environment (`Gdk` override `AssertionError`); at least 138 tests skip unless `WEBSTUDIO_GTK_TESTS=1` |
| Extended Ruff (`B,C4,PIE,RUF,SIM,BLE,PLW,PLR,TRY,PERF`) | 1,700+ findings, dominated by style/exception-shape rules; several bug-class rules are never enforced by the project config |

Commands used:

```bash
ruff check .
python -m pytest -q --timeout=120 \
  --ignore=tests/test_startup_live.py \
  --ignore=tests/test_report_dialog_live.py
ruff check webstudio --select B,C4,PIE,RUF,SIM,BLE,PLW,PLR,TRY,PERF --statistics
```

The project’s `pyproject.toml` selects only `E4,E7,E9,F` for Ruff. That is why
bugbear/performance/threading-adjacent classes such as `B023` (loop-variable
closures), `B904` (raise without `from`), `BLE001` (blind except), and `PERF`
were never surfaced by the normal check.

## Coverage

Reviewed at module/function level:

- `actions/` — registry, interpreter, execution journal/report/errors, process,
  files, VFS, scripting (`run_python_code`, `run_shell_command`, `api_call`,
  `sqlite_actions`), variables/data, subflows.
- `ai/` — client, transport, retry, rate limit, providers (base/OpenAI/
  Anthropic/registry), agent loop/tools, UI runner/approvals/model, attachments.
- `app/` — paths, reset/backup, loading, session, workers, events, run outcome.
- `browser/` — builtin driver/main loop/jobs/navigation/elements/downloads/
  uploads, profiles (archive/library/sync/paths/names), headless, AI bridge.
- `project/` — archive, chat archive, bundle, persistence, schema, naming,
  subflows; `projects/` library/importing/recent.
- `secrets/` — store, libsecret, redaction, values; `settings/` — storage,
  AI settings, execution, UI preferences.
- `ui/shell/` — session, runner, lock, status; `variables/` — containers,
  file values, tree, references; `utils/files`; `cli.py`, `main.py`.

Not dynamically exercised here: GTK-live paths, real WebKit navigation and
downloads, the real keyring/libsecret, real provider/network calls, and the
destructive reset flow. Those are covered statically only.

---

## Severity summary

| ID | Severity | Area | Finding |
|---|---|---|---|
| H1 | High | Project archive | Incremental saves keep every old `project.json` / `chat.json` / `manifest.json`; deleted chats and old project states remain recoverable, and archives grow without compaction |
| H2 | High | API_Call | Redirects are followed by default and forward `Authorization` / custom headers to the redirect target |
| H3 | High | Run_Python_Code | The memory limit can kill the child before user code runs; 128 MB and 192 MB fail on Python 3.15, and the test suite fails |
| M1 | Medium | AI UI | `_ai_call_main` waits on the GTK main thread forever, with no timeout or cancellation |
| M2 | Medium | Runtime cancellation | Stop/timeout abandons worker threads; `_finish_process` can block indefinitely after SIGKILL; HTTP side effects continue |
| M3 | Medium | Project persistence | No cross-process locking for `.webstudio` files; GUI + CLI can overwrite each other |
| M4 | Medium | Startup | `GTK_USE_PORTAL=1` is forced globally, not only inside Flatpak |
| M5 | Medium | Action registry | Importing an action submodule before `registry` raises `RuntimeError: Actions with no module` |
| M6 | Medium | Concurrency | `_EXEC_DEPTH` and the subflow `_CALL_STACK` are process globals, not thread-local |
| M7 | Medium | Archive input | Project/chat/profile readers have no decompression-size limits (zip-bomb / OOM risk) |
| M8 | Medium | AI attachments | Image attachments are read fully and base64-encoded with no size limit |
| M9 | Medium | Settings | Settings serialization is outside the failure guard; legacy API-key migration can leave plaintext on disk while reporting success |
| M10 | Medium | Secret redaction | Known secret values are process-global and are only cleared on app reset |
| M11 | Medium | List variables | `List_Operation` drops remembered item names; `VariableList` does not override `sort`/`reverse` |
| M12 | Medium | Project loading | `BackgroundRead` joins without a timeout; a hung archive read freezes the open flow |
| L1 | Low | Blob layer | `BlobCache.path_for` does not validate blob ids; non-hash ids bypass hash verification |
| L2 | Low | Bundle export | `_copy_project_members` says “last version” but keeps the first |
| L3 | Low | Project library | `rename_project(..., directory=...)` silently ignores `directory` |
| L4 | Low | Profile export | Temp file is left behind on copy failure; pid-only temp name races concurrent exports |
| L5 | Low | Run reports | `report_path_for` uses `run_id` unsanitized |
| L6 | Low | Multipart | Field names and filenames are inserted into the multipart body without escaping |
| L7 | Low | App reset | `_is_app_directory` validates only the basename |
| L8 | Low | Save errors | Secret/invalid-state save refusals only print to stdout while the UI shows a generic “could not write” message |
| L9 | Low | Archive durability | Project archive replace does not fsync the containing directory |
| L10 | Low | Headless | `HeadlessWindow.stop()` calls `driver.quit()` directly; the docstring admits it may run on a worker thread |
| L11 | Low | Profile sync | Per-profile sync failures are swallowed, and close proceeds without warning |
| L12 | Low | Tooling | GTK-live tests are not collectable here; Ruff configuration is too narrow for the codebase’s bug classes |

---

## High-severity findings

### H1 — Incremental project saves retain stale data and never compact

**Where:**

- `webstudio/project/archive.py:294-361` — `_update_file_archive()` clones the
  existing zip and appends a fresh `project.json`, `manifest.json`, and (when
  changed) `chat.json`.
- `webstudio/project/chat_archive.py:33-55` — `update_chat_member()` only appends;
  it never removes the previous `chat.json`.
- `webstudio/project/archive.py:414-448` — `read_archive()` reads the last
  member with a given name, so the stale copies are invisible to the app.
- Tests currently encode the duplicate counts as expected behavior, e.g.
  `tests/test_project_roundtrip.py:229-243` and
  `tests/test_project_chat_archive.py:52-73`.

**Confirmed reproduction:**

```text
5 saves of a project whose chat was cleared:
project.json: 5   chat.json: 5   manifest.json: 5
current chat: []
old chat still recoverable in archive: True
```

The first save wrote `OLD-PRIVATE-CHAT`; later saves wrote new chats and finally
an empty chat. The app reads the empty chat, but the original conversation is
still present in an earlier `chat.json` member and can be recovered with
`unzip -p project.webstudio chat.json` (or by scanning all members).

**Impact:**

- **Privacy:** clearing the AI conversation does not delete it. Exporting with
  “include chat” after clearing can also keep the old members, because the fast
  export path clones the archive and appends a manifest rather than rewriting.
  The same applies to any old `project.json`: removed variables and action
  settings remain in earlier copies. A credential that was once typed as a plain
  string (not a `SecretStr`) can remain in an old project member indefinitely.
- **Size/performance:** every save adds another compressed `project.json` (and
  sometimes `chat.json` / `manifest.json`). Long-lived projects grow without
  bound; opening, copying, syncing, and uploading the archive get slower.
- **Tooling/format:** duplicate ZIP member names are legal but surprising to
  external tools and to users who inspect the archive.

**Suggested direction (not implemented):** compact the archive when a chat is
cleared, when a save is explicit/`force`, when the archive exceeds a size or
duplicate threshold, or on export with `include_chat=False`. At minimum, rewrite
the archive member-by-member when the current chat is empty so old chat members
are removed.

---

### H2 — API_Call leaks `Authorization` on redirects

**Where:**

- `webstudio/actions/scripting/api_call.py:354-367` — `follow_redirects` defaults
  to true; only `follow=false` builds `_NoRedirect`.
- `webstudio/actions/scripting/api_call.py:254-256` — `_NoRedirect` exists but is
  not used by default.
- `webstudio/actions/scripting/api_call.py:259-276` — `_apply_auth` adds
  `Authorization: Bearer ...` or Basic credentials.
- Python’s `urllib.request.HTTPRedirectHandler.redirect_request()` copies the
  original headers (except `Content-Length`/`Content-Type`) to the new request.

**Confirmed reproduction (local two-server test):**

```text
Authorization received by redirect target: Bearer SECRET-TOKEN
```

A request to server A with `Authorization` was redirected to server B, and
server B received the header. The same applies to manually supplied
`Authorization`, `X-Api-Key`, cookies, and other custom headers.

**Impact:** a workflow that calls a legitimate endpoint can leak an API token to
any host that endpoint redirects to (misconfiguration, compromised endpoint,
open redirect, or a redirect chain). Because the default is “follow”, this can
happen without the workflow author opting in.

**Suggested direction (not implemented):** strip credential-bearing headers on
cross-origin redirects, disable redirects by default when authentication is
configured, or let the action declare an allowed redirect host list. Document the
current behavior prominently if it is kept.

---

### H3 — The Python memory limit is unreliable and the test suite fails

**Where:**

- `webstudio/actions/scripting/run_python_code.py:127-134` — the child applies
  `RLIMIT_AS` immediately after startup.
- `webstudio/actions/scripting/run_python_code.py:137-158` — the child still needs
  memory for the bootstrap, `exec`, and result serialization after the limit is
  set.
- `webstudio/actions/scripting/run_python_code.py:386-388` — default is 256 MB;
  the action exposes no minimum.
- `tests/test_scripting_safety.py:229-235` — the failing test sets 128 MB.

**Confirmed behavior on this machine (Python 3.15):**

```text
memory_limit_mb=0    OK
memory_limit_mb=64   ActionError python_exit  MemoryError
memory_limit_mb=128  ActionError python_exit  MemoryError
memory_limit_mb=192  ActionError python_exit  MemoryError
memory_limit_mb=256  OK
```

The child traceback shows the failure happens in the result writer:

```text
File "<string>", line 87, in <module>
File "<string>", line 28, in _result
File "<frozen os>", line 1102, in fdopen
MemoryError()
lost sys.stderr
```

So the limit can kill the process **before any user code runs** (or while it is
sending its result), producing a confusing `python_exit` error and losing the
child’s stderr. A user who sets “128 MB” expecting a safe memory cap instead gets
a broken action. The default 256 MB works here but leaves little headroom on
different Python builds or with larger standard-library imports.

**Suggested direction (not implemented):** apply the limit after the bootstrap
has imported its modules and before user code, add a tested minimum/floor, catch
`MemoryError` in the child and return a structured result, and/or use a limit
that accounts for virtual-address reservations. Update the test to use a
realistic floor or assert the documented minimum.

---

## Medium-severity findings

### M1 — AI worker can wait forever for the GTK main thread

**Where:** `webstudio/ai/ui/approvals.py:388-405`

```python
GLib.idle_add(invoke)
done.wait()
```

`done.wait()` has no timeout. If the main loop is gone (window destroyed while a
tool is running), blocked by a modal operation, or the `idle_add` callback is
never dispatched, the AI worker hangs permanently. Daemon threads mean the
process can still exit, but the worker never finishes and any close/checkpoint
path that waits for it can appear hung.

**Suggested direction (not implemented):** wait with a timeout, detect a
destroyed main window, and raise a cancellation error the agent already
understands.

---

### M2 — “Stop” abandons work instead of cancelling it

**Where:**

- `webstudio/actions/runtime/process.py:89-110` — `run_interruptibly()` starts a
  daemon thread and raises when `stop_requested` is set; the worker keeps
  running.
- `webstudio/actions/runtime/process.py:25-33` — after `SIGKILL`,
  `_finish_process()` calls `proc.communicate()` with **no timeout**. A
  descendant that escaped the process group, or one that keeps stdout/stderr
  open, can make this block forever.
- `webstudio/actions/runtime/process.py:48-83` — the normal path is interruptible,
  but `_finish_process` is the escape hatch on stop/timeout.
- Callers include `webstudio/actions/scripting/api_call.py:413`,
  `webstudio/actions/ai/prompt_ai.py:153-155`, and
  `webstudio/actions/runtime/files.py:111-130`.

**Impact:** pressing Stop can return the UI immediately while an HTTP POST,
download, or long-running Python/shell child continues in the background. A
stopped `API_Call` can still complete a side-effecting request. The abandoned
thread may hold file handles, sockets, or a browser process. In the worst case,
the stop path itself blocks forever after killing the direct child.

**Suggested direction (not implemented):** make blocking calls genuinely
cancellable (cancellable HTTP transport, process-tree kill, bounded
`communicate`), and treat an abandoned worker as a logged leak until it exits.

---

### M3 — No cross-process lock for project files

**Where:**

- `webstudio/ui/shell/session.py:116-190` — the save lock is an in-process
  `threading.Lock` only.
- `webstudio/project/archive.py:340` (and the full-write path at `276-289`) —
  final replacement is `os.replace`, which is atomic but does not detect a
  concurrent writer.
- No `fcntl.flock`, lock file, or ownership token exists anywhere in the project
  persistence layer.

**Impact:** the GUI uses a D-Bus single instance, so two GUI processes usually
cannot both edit. But a CLI run (`python -m webstudio.cli run project.webstudio`)
and the GUI, two CLI runs, or an editor on a network/synced folder can all write
the same file. The last writer wins; earlier changes disappear without warning.

**Suggested direction (not implemented):** take an advisory lock file next to
the project (or use `O_EXCL`) for the duration of a run/save, and surface a
“project is already open” error. At minimum, compare the file signature before
replace and warn on conflict.

---

### M4 — `GTK_USE_PORTAL` is forced outside Flatpak

**Where:** `webstudio/main.py:7`

```python
os.environ.setdefault("GTK_USE_PORTAL", "1")
```

The comment says “inside the Flatpak sandbox”, but the line runs everywhere.
The Flatpak manifest already sets `--env=GTK_USE_PORTAL=1`
(`com.github.allaeddineomc.webstudio.yml`).

**Impact:** on systems without a working `xdg-desktop-portal` (minimal window
managers, older distributions, some remote sessions), GTK file choosers can fail
or behave unexpectedly, and direct filesystem browsing is disabled. The CLI and
headless paths do not set this variable, so behavior differs between GUI and CLI.

**Suggested direction (not implemented):** rely on the Flatpak manifest, or gate
the setting on `/.flatpak-info` / an explicit environment opt-in.

---

### M5 — Direct action-submodule imports break the registry

**Where:**

- `webstudio/actions/__init__.py` only exposes lazy `__getattr__` exports; it
  does not eagerly import `registry`.
- `webstudio/actions/registry.py:219` raises
  `RuntimeError("Actions with no module: ...")` when `_load()` finds an action
  module still partially initialized in `sys.modules`.

**Confirmed reproduction:**

```text
$ python -c "import webstudio.actions.registry; import webstudio.actions.scripting.run_python_code"
OK

$ python -c "import webstudio.actions.scripting.run_python_code"
RuntimeError: Actions with no module: Run_Python_Code
```

The same happens for `webstudio.actions.web.extraction.assert_element_exists`,
`webstudio.actions.core_actions`, and any other direct submodule import.

**Impact:** tests, tools, plugins, and embedders that import an action module
before `registry` cannot start. The app happens to import `registry` first, so
normal startup is unaffected. This is an import-order trap rather than a
user-facing failure today.

**Suggested direction (not implemented):** make `_load()` tolerate partially
initialized modules (skip them and reload later), or eagerly import `registry`
from `actions/__init__.py`. Add a regression test that imports a submodule first.

---

### M6 — Execution depth and subflow stack are process globals

**Where:**

- `webstudio/actions/runtime/interpreter.py:27,54-72,93-102` — `_EXEC_DEPTH` is a
  module-level integer; the `global` increments/decrements are not thread-local.
- `webstudio/actions/subflows/call.py:21,46-76` — `_CALL_STACK` is a module-level
  list, with the comment “the action loop itself is single-threaded”.

**Impact:** any in-process concurrency (embedded library use, tests, future
parallel runs, or two actions running from different threads) makes both runs
see the other’s depth. A run that starts while another run is active can be
misclassified as nested: it may skip top-level cleanup/profile sync, skip the
run report’s top-level bookkeeping, or incorrectly trigger the subflow recursion
limit. The comments document the single-thread assumption, but nothing enforces
it.

**Suggested direction (not implemented):** use `contextvars.ContextVar` or
`threading.local()` for both stacks, or enforce a process-wide single-run lock
explicitly.

---

### M7 — Archive readers have no decompression-size limits

**Where:**

- `webstudio/project/archive.py:406` and `438` — `archive.read(PROJECT_MEMBER)`
  loads the entire member into memory.
- `webstudio/project/chat_archive.py:74-88` — `archive.read(CHAT_MEMBER)` does
  the same for the conversation.
- `webstudio/project/archive.py:426` — the manifest is read fully.
- `webstudio/project/bundle.py:303-314` — embedded profile members are read
  fully into memory before being reopened as a zip.
- `webstudio/browser/profiles/archive.py:210-235` — extraction streams members,
  but there is no uncompressed-size cap or compression-ratio guard.

**Impact:** a malicious or corrupted `.webstudio`/`.wsp` can declare a huge
uncompressed `project.json`, `chat.json`, or profile payload and exhaust memory
when opened, imported, or bundled. ZIP metadata such as `ZipInfo.file_size` is
available and is currently not checked.

**Suggested direction (not implemented):** cap member sizes before reading,
stream `project.json`/`chat.json` through a size-limited reader, and reject
archives with implausible compression ratios or total uncompressed sizes.

---

### M8 — AI image attachments are unbounded

**Where:** `webstudio/ai/attachments.py:46-57`

`MAX_FOLDER_FILES = 50` limits the number of files, but `value.read_bytes()` and
`base64.b64encode(data)` have no per-file or total-size cap. `MAX_TEXT_CHARS`
applies only to text files.

**Impact:** 50 large images can consume gigabytes of memory and produce a
request far beyond provider limits. A single large image can also block the
worker and make the UI appear stuck.

**Suggested direction (not implemented):** add a per-image and total attachment
byte budget, skip oversized files with a visible note, or downscale before
encoding.

---

### M9 — Settings serialization and legacy-key migration are not failure-safe

**Where:**

- `webstudio/settings/storage.py:45` — `json.dumps(data, indent=4)` is **outside**
  the `try` block, despite the docstring saying a write failure is never fatal.
  An unencodable settings value raises instead of returning `False`.
- `webstudio/settings/ai_settings.py:9-29` — `_migrate_legacy_api_key()` ignores
  the return value of `write_app_settings(data)` and returns `migrated` based
  only on the keyring write. If the keyring write succeeds but the scrub write
  fails, `load_ai_settings()` sets `api_key=""` for the session while the old
  plaintext key remains in the settings file.

**Impact:** an unexpected exception can escape settings persistence; a failed
scrub can leave an API key at rest while the app behaves as if it was moved to
the keyring.

**Suggested direction (not implemented):** move `json.dumps` inside the guard;
make migration return failure when the scrub write fails and keep the key in
memory for the session (or report the error to the UI).

---

### M10 — Secret redaction registry is never cleared on project switch

**Where:**

- `webstudio/secrets/redaction.py:30` — `_known_values` is a process-wide set.
- `webstudio/secrets/redaction.py:40-67` — `remember_secret()` adds values;
  `redact_text()` replaces every known value as a plain substring.
- The only production caller of `clear_known_secrets()` is
  `webstudio/app/reset.py:260`.

**Impact:** every secret read during the process lifetime is retained in memory,
across project switches. Over a long session this grows without bound. Because
replacement is naive substring matching (minimum length 4), short/common secret
values can redact unrelated output and make diagnostics confusing.

**Suggested direction (not implemented):** clear registered values when closing
or switching projects, and consider a higher minimum length or token-aware
replacement for short values.

---

### M11 — List operations silently drop remembered item names

**Where:**

- `webstudio/variables/containers.py:6-80` — `VariableList` keeps `item_names`
  aligned for append/insert/pop/remove/clear/slice operations but does **not**
  override `sort()` or `reverse()`.
- `webstudio/actions/variables_data/data_ops.py:448-480` — `List_Operation`
  starts with `values = list(raw)`, which discards the `VariableList` subclass
  (and therefore `item_names`) for every operation, then saves the plain list.

**Impact:** using `List_Operation` (Sort, Reverse, Append, Insert, Remove, etc.)
on a named list loses all remembered names. If code later performs an in-place
`sort()`/`reverse()` on a `VariableList`, `item_names` will silently desynchronize
and label the wrong items. The current action path drops names rather than
misaligning them, but the API hazard remains.

**Suggested direction (not implemented):** preserve names for 1:1 operations,
override `sort`/`reverse` in `VariableList`, and rebuild `VariableList` on the
result when appropriate.

---

### M12 — Project loading can wait forever

**Where:** `webstudio/app/loading.py:21-37`

`BackgroundRead._join()` calls `thread.join()` with no timeout. The GTK caller
uses a pump that keeps the main loop responsive, but if the worker blocks
(network filesystem, huge/corrupt zip, slow keyring/secret resolution), the
open-project flow never completes and the spinner never stops.

**Suggested direction (not implemented):** add a timeout and a cancel path, and
report a clear “could not open” error instead of waiting indefinitely.

---

## Low-severity findings

### L1 — Blob ids are not validated at the cache boundary

**Where:** `webstudio/variables/file_value.py:149-150`, `325-334`, `428+`

`BlobCache.path_for(blob_id)` does `os.path.join(self.directory, str(blob_id))`
with no check for separators or absolute paths. `BlobRef.read()` verifies the
SHA-256 only when `_is_hash_id(blob_id)` is true (exactly 64 lowercase hex
characters); a non-hash descriptor is read without a content check. Separately,
`_prepare_file_values()` reuses an existing archive member when its size matches,
without re-reading its bytes, so a same-size corrupted member survives until a
later `BlobRef.read()` verifies it.

The normal project path uses `ProjectBlobStore`, whose member lookup cannot
escape the archive, and descriptors are generated as hashes, so this is currently
defense-in-depth rather than an observed exploit. It becomes a real arbitrary
read if a non-hash `FileValue` ever reaches a `BlobCache` source.

**Suggested direction (not implemented):** reject blob ids containing `/`, `\`,
`..`, or absolute paths in `path_for`, and verify the digest whenever the id is
hash-shaped.

---

### L2 — Bundle deduplication contradicts its docstring

**Where:** `webstudio/project/bundle.py:62-88`

The docstring says duplicate members from an incremental archive are “collapsed
to their last version”, but the loop uses `seen` and `continue`s on the **first**
occurrence. Critical members (`project.json`, `chat.json`, `manifest.json`) are
skipped and rewritten, and file blobs are content-addressed, so the practical
impact is low. A duplicate subflow/profile member with different content would
keep the older one.

**Suggested direction (not implemented):** either keep the last (iterate in
reverse or build a last-occurrence mapping) or correct the comment.

---

### L3 — `rename_project(..., directory=...)` ignores the directory

**Where:** `webstudio/projects/library.py:131-140`

The signature accepts `directory=None`, but the destination is built from
`os.path.dirname(source)`. A caller that expects the renamed file in `directory`
gets it next to the source instead.

**Suggested direction (not implemented):** either remove the parameter or use it
to build the destination.

---

### L4 — Profile export temp file and race

**Where:** `webstudio/browser/profiles/library.py:250-259`

`tmp = f"{dest_path}.tmp-export-{os.getpid()}"` is copied and replaced without a
`try/finally`. If `shutil.copy2` fails, the `.tmp-export-<pid>` file is left
behind. Two exports from the same process to the same destination use the same
temp path.

**Suggested direction (not implemented):** use `tempfile.mkstemp()` in the
destination directory and clean it in `finally`.

---

### L5 — Run report path is built from an unsanitized id

**Where:** `webstudio/actions/runtime/execution/report.py:72-75`

`report_path_for()` joins `REPORTS_DIR` with `f"{identifier}.json"` where
`identifier` is `run_id`. Current callers generate UUIDs, so this is safe today.
If a run id ever comes from a journal, project, or tool argument, `..` or a path
separator could escape the reports directory.

**Suggested direction (not implemented):** validate/escape the id (hex/uuid) or
use a hash of it as the filename.

---

### L6 — Multipart field and filename are not escaped

**Where:** `webstudio/actions/scripting/api_call.py:240-251`

```python
f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
```

`field` comes from the workflow line and `filename` from `FileValue.name`, which
can be a project-controlled descriptor. A quote, CR, or LF can break out of the
header and forge additional multipart parts. This affects the request body, not
HTTP headers, so it is a data-integrity issue rather than header injection.

**Suggested direction (not implemented):** percent-escape or reject control
characters and quotes in both values, and use a proper multipart encoder.

---

### L7 — Reset guard only checks the basename

**Where:** `webstudio/app/reset.py:141-145`, `212-236`

`_is_app_directory()` accepts any absolute path whose final component is
`webstudio`. `delete_app_data(directories=...)` is a public API; a caller that
passes another app’s `.../webstudio` directory would have it deleted. The UI
currently passes only `app_directories()` (XDG paths), so this is a guardrail
gap rather than an observed bug.

**Suggested direction (not implemented):** validate each path against the
expected `app_directories()` roots (resolved, with `commonpath`), not just the
basename.

---

### L8 — Save refusals are only printed

**Where:** `webstudio/project/persistence/project_file.py:115-121`

If an action or project input contains a `SecretStr`, `save_app_state()` returns
`False` and prints the reason to stdout. The UI’s generic save-failure dialog
says “could not write to `<path>`; check the folder”, which misdiagnoses the
problem. The same pattern applies to invalid subflow metadata.

**Suggested direction (not implemented):** return a structured error/reason and
show it in the dialog.

---

### L9 — Project archive replace is not directory-fsynced

**Where:** `webstudio/project/archive.py:276-289` and `336-354`

The archive file is fsynced before `os.replace`, but the containing directory is
not fsynced (unlike `utils/files.atomic_write_text`, which calls `_fsync_dir`).
After a power loss, the rename may not be durable even though the file data is.
The `.bak` hard link mitigates this.

**Suggested direction (not implemented):** call the existing `_fsync_dir` helper
after `os.replace` in both archive write paths.

---

### L10 — Headless stop performs GTK work on the calling thread

**Where:** `webstudio/browser/headless.py:240-252`

`stop()` sets `stop_requested`, then calls `driver.quit()` directly. The docstring
for `reset_incognito_session()` explicitly notes that “stop() may run on a worker
thread”, while the method itself calls WebKit/GTK objects. In the CLI it happens
to be called on the main thread (`webstudio/cli.py:519`), so this is latent.

**Suggested direction (not implemented):** marshal `driver.quit()` to the GTK
main loop, or assert that `stop()` is only called there from headless callers.

---

### L11 — Profile sync failures are swallowed

**Where:** `webstudio/browser/profiles/sync.py:122-145` and
`webstudio/browser/ui/profiles.py:68-92`

`_sync_one()` catches every exception, prints, and returns `False`;
`sync_dirty_profiles()` does not return an aggregate status. The UI worker sees
`error=None` unless the whole call raises, so closing the window proceeds even
when a profile archive failed to write. Dirty profile mutations (cookies,
logins, page state) can be lost silently.

**Suggested direction (not implemented):** return a failure list and surface it
before closing, or keep the profile dirty and offer a retry.

---

### L12 — Tooling gaps

- **Ruff config:** `pyproject.toml` selects only `E4,E7,E9,F`. The extended run
  reported 649 `TRY003`, 437 `BLE001`, 22 `B904`, 12 `B023`, 11 `PLW0603`, and
  more. Many are stylistic, but the bugbear/performance/global-state classes
  overlap with the concurrency and exception-handling findings above.
- **GTK-live tests:** `tests/test_startup_live.py` and
  `tests/test_report_dialog_live.py` cannot be collected in this environment
  (`Gdk` override assertion). The rest of the GTK tests skip unless
  `WEBSTUDIO_GTK_TESTS=1` (`tests/support.py:120`). The GUI paths this audit
  flagged (main-loop waits, file choosers, profile sync, close flow) are exactly
  the ones not exercised.
- **Contract tests:** the archive duplicate counts are asserted as expected, so
  a future fix for H1 must update those tests deliberately.

---

## Additional latent risks and notes

- **`Run_Python_Code` “isolated” is not a sandbox.** The child receives the full
  `__builtins__` plus `os`, `sys`, `re`, `json`, `time`, `datetime`, `random`,
  `hashlib`, `pathlib`, `glob`, and `shutil`
  (`webstudio/actions/scripting/run_python_code.py:137-158`). It can read/write
  the home directory and use the network; only memory and wall-clock limits
  apply. The spec notes “arbitrary code execution” for Trusted Mode, but the
  word “isolated” can still be read as a security boundary. Consider renaming it
  to “separate process” or restricting imports/builtins.
- **`run_prompt` is not cancellable.** `webstudio/ai/client.py:146-160` uses a
  blocking `urllib.request.urlopen`; `prompt_ai` wraps it in
  `run_interruptibly` (`webstudio/actions/ai/prompt_ai.py:153-155`). Stop returns
  immediately but the request continues until its timeout and may still consume
  tokens.
- **`api_call` also has no response-size cap.** `response.read()` at
  `webstudio/actions/scripting/api_call.py:368-370` loads the entire body into
  memory; a large or malicious response can exhaust memory. `MAX_FOLDER_FILES`
  and `MAX_TEXT_CHARS` do not apply here.
- **`download` has no size cap** and checks stop only between 1 MiB chunks
  (`webstudio/actions/runtime/files.py:111-130`); a server that trickles bytes can
  delay stop, and a huge file can fill the disk.
- **Profile archive extraction is path-safe.** `extract_wsp()` resolves targets
  with `realpath` and checks the prefix
  (`webstudio/browser/profiles/archive.py:210-235`), and skips cache/lock files.
  This area looked sound apart from the missing size cap (M7).
- **Disk bridge paths are home-rooted and symlink-resolved**
  (`webstudio/actions/runtime/vfs.py:110-125`,
  `webstudio/actions/variables_data/disk_bridge.py:143-214`). Save names are
  reduced to safe basenames. Good.
- **Project naming rejects separators, `..`, leading dots, and surrounding
  whitespace** (`webstudio/project/naming.py`). It does not reject embedded
  control characters such as newlines; a project/subflow name with a newline
  creates an unusual but non-traversing filename.
- **Settings reads are resilient:** `read_app_settings()` falls back to defaults
  on any error (`webstudio/settings/storage.py:24-38`). The failure is printed,
  not fatal.
- **Secret handling at persistence boundaries is thoughtful:** project files
  encode `SecretRef` markers and `save_app_state()` refuses `SecretStr` in
  actions/inputs; journals and reports re-redact at write time
  (`webstudio/project/persistence/project_file.py:115-121`,
  `webstudio/actions/runtime/execution/report.py:567-580`,
  `webstudio/actions/runtime/execution/journal.py:497-515`).
- **Atomic writes are generally solid:** `atomic_write_text` / `atomic_copy_file`
  fsync the file, replace, and fsync the directory
  (`webstudio/utils/files.py:67-123`). Project archives only miss the directory
  fsync (L9).
- **The default test suite is fast and broad,** but 138 skips and two
  uncollectable GTK modules mean the GUI-heavy paths have much less automated
  coverage than the headless domain.

---

## Suggested priority order

1. **H2** (token leak) — highest security impact, small, localized fix.
2. **H1** (stale archive data / chat leak) — privacy and long-term size issue;
   needs a deliberate compaction policy and test updates.
3. **H3** (memory-limit failure) — currently a failing test and a broken user
   setting; low-effort validation and child-side error handling.
4. **M3** (cross-process save lock) — data-loss risk that grows with CLI usage.
5. **M1, M2, M6** (main-loop waits, abandoned work, global execution state) —
   reliability under stop/close/concurrency.
6. **M9, M10, M11** — settings/secret/list correctness.
7. **M4, M5, M7, M8, M12** — platform, import-order, and unbounded-input
   hardening.
8. **Low findings** — guardrails, cleanup, and diagnostics.

No fixes were applied as part of this audit.
