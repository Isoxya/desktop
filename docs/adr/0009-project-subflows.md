# ADR 0009: Subflows live inside a project

Status: accepted (extends ADR 0003)

## Context

ADR 0003 made every subflow a project file in an application-wide library.
That library has since been removed: shared reusable behavior is published as
an extension, while a subflow that belongs to one project should travel inside
that project.  A library also made small helpers awkward: the project did not
contain its own steps, editing the helper changed every project that called it,
and making one meant saving and importing a separate file.

## Decision

- A subflow is stored in the project that uses it, under `local_subflows` in
  `project.json`.  It is a normal subflow: inputs in, a `Return` dictionary out,
  and a local scope where reads fall through and writes stay local.
- The in-memory record has `local` set and no `path`.  The runtime, the
  dialogs and the AI tools read these records through `window.subflows`.
- Opening a project subflow shows its actions in the editor in place of the
  workflow, which waits in a stash together with its undo history, and the
  Graph bar offers the way back.  Saving while one is open writes both.
- A project subflow cannot be seen by another project.  Publishing reusable
  behavior uses an extension, which contains the project's subflows and their
  manifests.
- Extracting actions into a subflow keeps the workflow's behaviour: what the
  actions read from before them is passed in; what they set that something
  after them reads, or that existed before, is returned and copied into place
  with `Set Variable` after the call.  Return, and Break or Continue that leave
  the chosen actions, are refused.
- Renaming rewrites every `Call_Subflow` that names the subflow, in the project
  and in its other subflows.  A subflow that is still called cannot be
  deleted.
- Editing a subflow changes only the project document and is part of its undo
  history.  There is no separate library file to copy or move.

## Consequences

- A project file is self-contained: its helpers travel with it and cannot be
  changed from another project.
- One model, one editor and one call action serve every subflow.
- Every code path that reads a project and writes it back has to carry
  `local_subflows` along, or the subflows would be lost; a test covers the
  bundle rewrite.
- Undo covers the workflow and the project's subflows together.
