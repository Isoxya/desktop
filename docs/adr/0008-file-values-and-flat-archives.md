# ADR 0008: File values and flat project archives

Status: accepted

## Context

ADR 0007 treated files and folders as filesystem paths.  Choosing a file copied
it into a project asset cache, saves rewrote `assets/` tokens, and every open
extracted the assets again.  That model made files look like mutable paths,
made folders a separate variable type, and duplicated large project data.

## Decision

- A file is an immutable, lazy `FileValue` with a display name, content-hash
  blob id, size, and a blob source.  It is an ordinary variable value and can
  be copied, moved, or deleted with the variable actions.
- A folder is an ordinary dictionary containing files, nested dictionaries,
  lists, and scalar values.  There is no `folder` variable type.
- Variable references use bracket paths such as `@folder[2026][report.pdf]`
  and `@folder[2][1]`.  Dotted paths such as `@user.name` are equivalent.
- A project archive stores file bytes once as flat `files/<sha256>` members.
  `project.json` stores compact descriptors.  Opening a project reads the
  index, not the file bytes.
- Saving reuses unchanged archive members without reading or recompressing
  them.  Removed blobs may remain until an optional compaction pass.
- Only `Load_from_Disk` and `Save_to_Disk` cross the real filesystem boundary.
  Browser and SQLite code may stage a private temporary file when an API
  requires a real path, but no temporary path becomes a variable value.
- The project and archive schema version is 1.

## Consequences

- Large projects open and save without reading every file.
- Copying a variable shares immutable file handles instead of duplicating
  bytes.
- Workflows never depend on user-visible file or folder paths.
- Flat archive members are content-addressed, so repeated saves can leave
  older blobs behind; a future compaction command can remove them.
- Every file action operates on `FileValue` variables; temporary paths exist
  only inside an action that needs one.
