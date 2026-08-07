# WebStudio File Variable Overhaul Plan

**Status:** design complete; implementation not started  
**Date:** 2026-11-06  
**Scope:** variable model, references, project archive, runtime file handling,
actions, subflows, editor UI, AI, CLI, reports/journals, migrations, tests, and
documentation.  
**Constraint:** preserve the existing project-manager, subflow AI, performance,
test, and completed XDG/Flatpak migration work where compatible.

## 1. Objective

Treat files as ordinary variable values and folders as ordinary dictionaries.

A file must be copyable with `Copy_Variable`, movable with `Move_Variable`, and
deletable with `Delete_Variable`. A folder must be a dictionary containing
`FileValue` leaves, nested dictionaries, lists, and scalar values. Workflows must
never see a synthetic on-disk file tree or be required to manipulate file paths.

The variable tree is the real model. Disk access exists only at explicit
boundaries such as `Load_from_Disk` and `Save_to_Disk`.

## 2. Decisions locked in

1. **Reference syntax:** standardize on `@folder[folder][file]` and
   `@folder[2][1]`. Do not add a compact `@folder[folder[file]]` form.
   Dotted paths may remain read-only compatibility, but generated paths, help
   text, snapshots, and examples use bracket form.
2. **File storage:** use lazy blob references so large projects do not load every
   file into memory or extract every file on open.
3. **Legacy compatibility:** keep a hidden legacy runtime shim for old file/VFS
   workflows. New code must not depend on it.
4. **Non-file leaves in exported folders:** serialize scalar values as text and
   lists/scalars as JSON where appropriate. Nested dictionaries remain
   directories.

## 3. Current state

Today the application treats `file` and `folder` as string-backed variable
types. File and folder actions operate on paths in a virtual filesystem, and
project archives store file/folder tokens under `assets/` before restoring them
to a project asset cache.

Relevant current code:

- `webstudio/variables/types.py` — file/folder type registry entries.
- `webstudio/variables/tree.py` — folder-path special handling in `walk_path`.
- `webstudio/variables/references.py` — bracket/dot path parsing.
- `webstudio/project/archive.py` — `assets/` archive layout and restore logic.
- `webstudio/project/asset_copy.py` — project asset cache/internalization.
- `webstudio/actions/runtime/vfs.py` — virtual filesystem.
- `webstudio/actions/variables_data/virtual_files.py` — file/folder actions.
- `webstudio/actions/variables_data/disk_bridge.py` — disk load/save boundary.
- `webstudio/actions/runtime/values.py` — path resolution and assignment.
- `webstudio/project/persistence/project_file.py` — project serialization.
- `webstudio/project/subflows.py` — `file`/`folder` input types.
- `webstudio/ui/editor/variables.py` — folder path listing and previews.
- `webstudio/ui/panels/variables.py` — hardcoded type-menu indices.
- `webstudio/ai/attachments.py` — path-based attachment handling.
- `tests/snapshots/action_schema.json` — generated action help snapshot.

## 4. Target value model

### 4.1 `FileValue`

Introduce an immutable lazy file value:

```python
@dataclass(frozen=True, slots=True)
class FileValue:
    name: str
    blob: BlobRef
    size: int
```

`FileValue` is a handle, not a byte array. Its public behavior should include:

- `open()` — stream binary content.
- `read_bytes()` — load content only when required.
- `text(encoding="utf-8")` — decode text on demand.
- `replace(data, name=None)` — return a new `FileValue` backed by new bytes.
- `name`, `size`, `blob_id`, and `is_loaded` metadata.

The value's `name` is display/metadata and is used for top-level saves. Inside a
folder dictionary, the dictionary key is authoritative for the path name.

### 4.2 Folders are dictionaries

Remove the `folder` variable type entirely.

```text
invoice = {
    "2026": {
        "january.pdf": FileValue("january.pdf", blob=..., size=...),
        "notes": "paid",
        "amounts": [120.00, 80.00]
    }
}
```

Dictionaries and lists may contain any mix of files, dictionaries, lists, and
scalar values. There is no separate file-list container or synthetic directory
tree.

### 4.3 Reference traversal

`walk_path` traverses only dictionaries and lists:

```text
@folder[2026][january.pdf]
@folder[2026][amounts][0]
@folder[2][1]
```

`FileValue` is opaque and cannot be indexed. Folder/path-string indexing is
removed. Existing dotted paths are accepted only for legacy compatibility and
are never generated.

## 5. Lazy blob architecture

### 5.1 Blob source protocol

```python
class BlobSource(Protocol):
    def open(self, blob_id: str) -> BinaryIO: ...
    def read(self, blob_id: str) -> bytes: ...
    def exists(self, blob_id: str) -> bool: ...
```

Implementations:

- `ProjectBlobStore` — reads `files/<sha256>` members from a project archive on
  demand.
- `BlobCache` — flat `blobs/<sha256>` cache under the application cache
  directory.
- `MemoryBlob` — bytes for newly created or edited values.
- `RunBlobStore` — flat run-created blobs used by downloads, screenshots, and
  journal recovery.

Resolution order is:

```text
memory -> run/cache -> project archive
```

### 5.2 Rules

- Opening a project reads `project.json` and the file index, not every file.
- File bytes are read only when an action needs content or streaming.
- `Save_to_Disk`, browser uploads, and AI attachments should stream from the
  blob source where their APIs allow it.
- Blob IDs are content hashes and are verified on read.
- The cache is an implementation detail, not a VFS. It has no user-visible
  paths and may be evicted because the project archive is the source of truth.
- A `FileValue` copied to another project keeps its immutable blob reference.
  The target project may read through that reference on save. If the original
  source is unavailable, the value becomes an explicit unresolved-file error,
  not a silent empty file.

### 5.3 Why not extract everything on open

Extracting every blob is still linear in project size and duplicates data on
disk. Lazy archive members keep project open fast and avoid loading very large
projects into memory. Only files actually used by a run, preview, or save are
touched.

## 6. Project archive format

Use one flat archive layout:

```text
project.webstudio
  project.json
  files/<sha256>
  files/<sha256>
```

No `assets/` directory, no nested folder members, no project asset cache as the
source of truth.

`project.json` stores descriptors:

```json
{
  "__webstudio_file__": {
    "name": "january.pdf",
    "blob": "sha256...",
    "size": 182734
  }
}
```

### 6.1 Loading

- **New archive:** decode descriptors into lazy `FileValue`s. Do not read blob
  members.
- **Old archive v1:** convert `assets/` file members into lazy `FileValue`s and
  folder tokens into nested dictionaries. This can be done from member names
  without reading file contents.
- **Old plain-JSON project:** migration may use a temporary path-backed blob
  source for existing real files. That source is migration-only and never
  appears as a variable value after load. Missing files fail migration with a
  clear message.

### 6.2 Saving

- Walk the variable tree and collect `FileValue`s.
- Reuse existing archive members for unchanged blob IDs without reading bytes.
- Write new or edited blobs flat under `files/`.
- Never create `assets/` or nested folder members.
- Keep incremental copy-on-write saves where supported.
- Removed blobs may remain until a full rebuild; optional garbage collection can
  come later.

## 7. Migration

Bump the project schema and migrate:

- Old `file` variables and subflow/file inputs to `FileValue`.
- Old `folder` variables, folder inputs, and project inputs to `dictionary`.
- Old `assets/` tokens to lazy `FileValue` or nested dictionary.
- Old plain-JSON file/folder path values to `FileValue`/dictionary, copied into
  the project on save.
- UI type menus from numeric positions to named types.
- Command palette, AI tools, and help text away from file/folder paths.

Missing external files produce a migration error naming the project, variable,
and original path. Do not invent empty files.

First save writes the new flat archive. The legacy source remains as a backup
where the existing XDG migration rules require it.

## 8. Actions

### 8.1 New or extended actions

- `Copy_Variable` — source and destination variable paths; deep-copies
  containers and shares immutable `FileValue` handles.
- `Move_Variable` — copy plus delete.
- `Delete_Variable` — extend the existing action; naturally handles files and
  dictionary/list entries.
- `Write_File` / `Append_File` — create or update `FileValue` variables.
- `Save_as_JSON` / `Save_as_CSV` — produce `FileValue` variables.
- `File_Info` — name, size, and MIME type for a `FileValue` variable.

### 8.2 Removed from the catalog

- `Copy_File`
- `Move_File`
- `Delete_File`
- `Create_Folder`
- `List_Folder`
- `Get_Folder_Item_by_Index`
- `Path_Operation`

Replacements:

- `Create_Folder` → create an empty dictionary variable.
- `List_Folder` → `Dictionary_Operation`, `For_Each`, or a small
  `Find_Files` action for recursive pattern matching over a dictionary.
- `Get_Folder_Item_by_Index` → `@folder[2]` or `Dictionary_Operation`.
- `Path_Operation` → no replacement.

### 8.3 Disk boundary

- `Load_from_Disk` `File` → `FileValue`.
- `Load_from_Disk` `Folder` → dictionary tree of `FileValue`s.
- `Auto` keeps its current text/base64 behavior for compatibility.
- `Save_to_Disk` accepts a `FileValue` or folder dictionary.
- Split `ParamType.PATH` into `VARIABLE` with `accepts=(FileValue,)` and
  `DISK_PATH` for the real disk boundary and shell working directory.

### 8.4 Browser, AI, and shell

- `Upload_File`, `Take_Screenshot`, `Wait_for_Download`, `Save_Download`,
  `Save_Element_to_Disk`, and `API_Call` downloads produce `FileValue` values.
- Internal temp files are created only where the browser or SQLite API requires
  a real path; they are staged and deleted automatically.
- `Prompt_AI` and `Extract_Fields_with_AI` attachments accept `FileValue`,
  dictionaries, lists, and literal text. No direct path reads.
- Shell working directories remain real paths; they are not variable values.
- `For_Each` loses Folder Entries mode; dictionaries already cover folder
  iteration.

## 9. Non-file serialization policy

For a folder dictionary passed to `Save_to_Disk`:

- `dict` → directory.
- `FileValue` → file using the dictionary key as its path name.
- `list` → `<key>.json` containing JSON.
- `str` → `<key>.txt` containing UTF-8 text; if the key already has a suffix,
  write the key as-is.
- `int`, `float`, `bool`, `None` → `<key>.json` containing the JSON scalar; if
  the key already has a suffix, write the key as-is.

Nested dictionaries are always directories. A JSON object file must be a
`FileValue` whose bytes are JSON, not a nested dictionary.

Save collisions are detected before writing. Loading the folder back produces
`FileValue`s for the generated text/JSON files; original scalar types are not
restored.

For a top-level `FileValue`, `FileValue.name` is used unless the destination path
explicitly supplies a name.

## 10. Hidden legacy VFS shim

Keep old file/VFS behavior isolated and hidden:

- Move the current VFS implementation behind a private `legacy_vfs.py`.
- Keep old file action modules registered with `legacy=True`; they are not shown
  in the catalog, AI action list, or new help.
- New actions never import the legacy shim.
- Old projects with legacy file actions are version-gated into compatibility
  mode.
- When a legacy action receives a migrated `FileValue` or folder dictionary, the
  shim materializes it into a private run tree.
- Mutating legacy actions write back to the originating variable when the
  setting names one.
- If an old action cannot be mapped safely, loading reports it as needing manual
  migration instead of silently changing behavior.

The shim is a compatibility boundary, not part of the new model. It must not
create user-visible paths in variables, actions, or project UI.

## 11. UI, AI, CLI, and reports

### Editor and panels

- Remove the `folder` type from variable menus and type chips.
- Replace numeric type-menu indices with type names.
- Show dictionaries as expandable folders.
- Show `FileValue` rows with name, size, and preview/open actions.
- Add child variables/items through a type-aware menu.
- Remove folder-path special cases from previews and editing.

### AI and commands

- AI tools describe file/folder values as `file` and `dictionary`.
- No AI tool returns a VFS path.
- Command palette commands use variable references, not paths.
- `\set`, copy, move, and delete commands operate on `FileValue` and
  dictionaries.

### Reports and journals

- Reports show file metadata, never raw bytes.
- Journals store descriptors with blob IDs, not bytes.
- Run-created files live in a flat `RunBlobStore`; journal recovery may mark a
  file unavailable if its blob was evicted.
- Resuming a journal never requires a VFS path.

## 12. Performance considerations

- Project open is manifest/index-only.
- Unchanged blobs are not read during save.
- Large files stream to disk/browser.
- Container copies share immutable `FileValue` handles; bytes are not copied.
- Blob cache is optional and evictable.
- Archive writes remain incremental where copy-on-write is available.

## 13. Tests

Add or rewrite coverage for:

- `FileValue` lazy reads, replace, metadata, and hash verification.
- Blob resolution across memory, cache, project, and run stores.
- Nested references `@folder[2026][file]` and `@folder[2][1]`.
- Mixed lists containing files, dictionaries, and scalars.
- `Copy_Variable`, `Move_Variable`, and `Delete_Variable` on files and folders.
- Old archive migration without reading file contents.
- Old plain-JSON migration, including missing files.
- Flat `files/<sha256>` archive round trips and incremental save.
- Non-file text/JSON export and collision detection.
- Disk `Load_from_Disk`/`Save_to_Disk` with file and folder dictionaries.
- Browser download/screenshot file values and temp cleanup.
- AI attachments from `FileValue` and dictionaries.
- Journal/report serialization without bytes.
- Legacy shim isolation and version gating.
- Regenerated `tests/snapshots/action_schema.json`.

## 14. Implementation phases

1. **Value model and references**
   - Add `FileValue`, `BlobRef`, and blob sources.
   - Remove `folder` type; update `walk_path` and references.
   - Add serialization descriptors.

2. **Archive and migration**
   - Write/read flat `files/<sha256>` archives.
   - Migrate old `assets/`, file/folder variables, and subflow inputs.
   - Keep migration-only path-backed blobs private.

3. **Actions and runtime**
   - Add `Copy_Variable` and `Move_Variable`.
   - Extend `Delete_Variable`.
   - Rewrite file-producing actions and the disk boundary.
   - Replace public VFS with the isolated legacy shim.

4. **UI, AI, CLI, reports**
   - Update type menus, previews, command palette, AI tools/attachments, and
   journal/report serialization.

5. **Tests and docs**
   - Replace VFS tests with blob/migration/action tests.
   - Update snapshots, help text, and user documentation.

6. **Verification**
   - Run Ruff, compileall, full pytest on host, and Flatpak-runtime tests.
   - Verify first-launch migration, project open/save, portal dialogs, and
     secret-service access when `flatpak-builder` is available.

## 15. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Old projects rely on file mutation through VFS paths | Version-gate legacy mode; materialize and write back where possible; report unmapped actions. |
| Lazy blobs outlive a closed or moved source project | Keep blob IDs immutable; use the flat cache; fail explicitly when the source is unavailable. |
| Large files still load fully for APIs that require bytes | Stream where possible; document unavoidable cases; avoid caching whole files. |
| Scalar export policy collides with existing file names | Detect collisions before writing; use key-as-name and suffix rules. |
| Removing numeric type indices breaks menus | Refactor to named types first; add UI tests. |
| Journal resume needs a file created during a run | Use `RunBlobStore`; mark missing blobs unavailable if evicted. |
| Archive grows with stale blobs | Incremental save leaves stale members; add optional compaction later. |

## 16. Acceptance criteria

- A file can be copied, moved, and deleted using only variable actions.
- A folder is a dictionary; no `folder` type remains.
- `@folder[2026][file]` and `@folder[2][1]` resolve correctly.
- Files and variables coexist in the same list and dictionary.
- Project open does not read all file bytes.
- Project save reuses unchanged blobs without reading them.
- Archives contain only `project.json` and flat `files/<sha256>` members.
- `Load_from_Disk`/`Save_to_Disk` round-trip files and folder dictionaries.
- Old projects migrate or report precise, actionable errors.
- Legacy VFS code is hidden and never used by new actions.
- UI, AI, CLI, reports, and journals contain no user-facing file paths or raw
  file bytes.
- Existing XDG/Flatpak behavior and tests remain green.

## 17. Open policy detail

The only remaining small policy choice is scalar export naming:

- Current proposal: use the key as the filename and append `.txt`/`.json` only
  when the key has no suffix.
- Alternative: always append `.txt`/`.json` for generated scalar files.

The implementation should lock this before writing `Save_to_Disk` tests.
