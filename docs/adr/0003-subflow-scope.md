# ADR 0003: Subflows are project files

> **Superseded in part.** The application-wide subflow library described here
> was removed. Shared reusable behavior is published as an extension; subflows
> that belong to one project are stored in that project (ADR 0009).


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
- A subflow's Configure page chooses which of the imported project file's
  top-level variables are exposed as inputs of `Call_Subflow`.  A project that
  predates this setting exposes every variable, preserving its old contract.
- A subflow also stores a reserved `Protected Subflow` flag.  It currently has
  no runtime effect; later subflow commands will use it to guard library
  operations.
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
- The subflow settings page lists and manages library files only.  The open
  subflow's Configure page chooses its exposed input variables; its `Return`
  action still defines the output dictionary.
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
