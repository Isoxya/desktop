# ADR 0003: Subflows are project files

Status: accepted

## Context

The first subflow design stored a second action list inside a project with
explicit typed parameters, outputs, and a `.wssubflow` file type.  That made a
subflow a different kind of document from a project, duplicated the editor,
and made import/export rules diverge.

## Decision

- Every subflow is a normal `.webstudio` project file.
- Subflows are imported into an application-level library, not stored inside
  the project that calls them.
- The imported project file's variables are the inputs of `Call_Subflow`.
- The call block stores `variable=value` input lines.  A value may be a
  literal or an `@variable`; omitted values keep the project file's defaults.
- The `Return` action sends a dictionary of variable names and their current
  values to the caller.  An empty list means every local variable.
- Literal argument values are checked against the project variable's type
  before the subflow body starts.
- The caller stores that dictionary as one value in the `save_to` output
  variable.  It does not merge the returned names into the caller's
  variables, so a returned name cannot overwrite an unrelated project
  variable.  With no output variable, the returned dictionary is discarded.
- A subflow gets a local `RuntimeScope`; reads fall through to the caller,
  writes stay local, and only returned names cross back.
- Recursion is capped and errors include the call stack.
- A missing subflow project leaves the call block in place, keeps its input and
  output configuration, marks the block in the UI, and names the missing
  subflow when the project is opened.
- The subflow settings page lists and manages library files only.  It does not
  define a separate inputs/outputs contract; the project file's variables and
  its `Return` action are that contract.
- Saving a project to the subflow library copies the project file.  The
  original stays where it was and remains available to the project manager.

## Consequences

- One editor, one save format, and one import path serve projects and subflows.
- Subflow projects are shared by every project.
- The library is application state; opening a project does not mutate it.
- Old embedded subflow data is not written by the new schema.
- A call with no output variable discards the returned dictionary instead of
  writing returned names into the caller's variables, so a subflow cannot
  accidentally overwrite an unrelated project variable.
