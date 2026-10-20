# ADR 0007: Zip project archives and portable exports

> **Amended.** Bundles no longer carry or install subflow projects. Shared
> behavior travels as an extension; project subflows are part of the project
> file already.


Status: superseded by ADR 0008

## Context

A project is more than JSON.  File and folder variables point at assets that
must travel with it, and a shared flow may also need the subflow projects and
optionally a browser profile it was tested with.

## Decision

- A new `.webstudio` file is a zip archive containing `project.json` and a
  `manifest.json`.
- A plain JSON `.webstudio` file is not accepted.  Every project is saved as
  an archive.
- Existing file and folder paths in variables, and in file/folder project
  input defaults, are copied into `assets/` and replaced by tokens in
  `project.json`.  Loading extracts them and writes working paths back.
- Choosing a file or folder copies it into the project's private asset cache
  immediately, before the next save.  The running project therefore uses its
  own copy and the original can be moved or deleted at once.
- Export produces the same archive plus optional `subflows/*.webstudio`
  members and an optional `profile/*.wsp` member.
- A profile can also be exchanged on its own as a `.webstudio` bundle with
  only `manifest.json` and one `profile/*.wsp` member.  `.wsp` remains the
  internal profile archive format; `.webstudio` is the exchange format.
- The export dialog asks what to include.  The browser profile is off by
  default because it contains cookies and site sessions.
- Importing a bundle installs its subflow projects into the app-level library.
  If the bundle carries a browser profile, the app asks whether to install it;
  declining asks the user to choose an already-installed profile instead.
  Opening a bundle as a project uses the same prompt before it is loaded.
- Save is atomic and keeps the previous archive as `.bak`.  The backup is a
  hardlink when the filesystem supports it.
- If the assets have not changed, a save clones the archive copy-on-write and
  appends only new `project.json` and `manifest.json` members.  Zip readers use
  the last member with a given name, so the large assets are never read or
  recompressed for an ordinary action edit.
- A full rebuild streams each asset into the archive and stores it without
  deflating it.  Files are never held in memory all at once.
- Export clones a project with no old extras and appends the selected
  subflows, profile and a new manifest.  It falls back to a streaming rewrite
  only when an old profile or subflow must be removed.
- Extracted assets keep their archived timestamps, so loading and saving a
  project again does not look like an asset change.

## Consequences

- A project can move between machines with its assets and shared flows.
- A browser profile can be shared without a project, using the same
  `.webstudio` exchange format.
- Every project is read and written in the archive format.
- Asset paths are stable per project file location; importing a bundle
  rewrites them to the new project's asset directory.
- Editing actions on a project with gigabytes of assets is fast and writes
  only a few kilobytes; the archive itself grows slowly as old project
  versions accumulate.
- Filesystems without copy-on-write clones fall back to a normal copy, so the
  optimization is transparent rather than required.
