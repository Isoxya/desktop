# ADR 0006: Python isolation

Status: proposed for Phase 7

## Context

`Run_Python_Code` executes in the app process with full builtins. A long loop
or a crash can freeze the UI, and code can mutate app state.

## Decision

- Run Python in a subprocess by default, with a timeout and captured stdout,
  stderr, and exit code.
- Pass a JSON snapshot of variables in and merge declared outputs back.
- Keep trusted in-process mode as an explicit opt-in with a warning.
- Never claim arbitrary trusted Python is sandboxed.
- Prefer first-class actions; Python remains an escape hatch.

## Consequences

- A runaway script no longer freezes WebStudio.
- Subprocess mode is slower and cannot use live browser objects directly.
- Existing projects keep working through the compatibility path.
