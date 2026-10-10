# ADR 0009: Subflows can live inside a project

Status: accepted (extends ADR 0003)

## Context

ADR 0003 made every subflow a project file in an application-wide library, and
rejected storing a second action list inside a project, because that created a
second kind of document with its own editor and its own import and export
rules.  The library is still the right home for something shared between
projects.  It is a poor home for a small helper that belongs to one project:
the project no longer contains its own steps, editing the helper changes every
project that calls it, and making one means saving, importing and choosing
inputs.

## Decision

- A subflow is stored in one of two places: the application library, or the
  project that uses it (`local_subflows` in `project.json`).  It is the same
  subflow either way: inputs in, a `Return` dictionary out, a local scope
  where reads fall through and writes stay local.  `Call_Subflow` calls both,
  with the same settings.
- A project subflow wins over a library one of the same name, so the helper a
  project carries is the one it runs.  Naming a project subflow after a library
  one is refused when it is made or renamed, so nothing is hidden by surprise.
- The in-memory record has the shape of a library record plus `local`, with no
  `path`.  The runtime, the dialogs and the AI tools therefore read both
  through `window.subflows` (project subflows first) and need no second code
  path.
- Opening a project subflow shows its actions in the editor in place of the
  workflow, which waits in a stash together with its undo history, and the
  Graph bar offers the way back.  Saving while one is open writes both.
- A project subflow cannot be seen by another project, and a library subflow
  cannot call the project subflows of whichever project calls it.  Moving a
  subflow to the library is refused while it calls one.
- Extracting actions into a subflow keeps the workflow's behaviour: what the
  actions read from before them is passed in; what they set that something
  after them reads, or that existed before, is returned and copied into place
  with `Set Variable` after the call.  Return, and Break or Continue that leave
  the chosen actions, are refused.
- Renaming rewrites every `Call_Subflow` that names the subflow, in the project
  and in its other subflows.  A subflow that is still called cannot be
  deleted.
- Moving a subflow to the library writes a library file, which Undo does not
  remove.  Copying a library subflow into the project leaves the library file
  alone.

## Consequences

- A project file is self-contained: its helpers travel with it and cannot be
  changed from another project.
- One model, one editor and one call action serve both places.
- Every code path that reads a project and writes it back has to carry
  `local_subflows` along, or the subflows would be lost; a test covers the
  bundle rewrite.
- Undo covers the workflow and the project's subflows together.
