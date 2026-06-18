# ADR 0002: Execution result and control flow

Status: accepted

## Context

Blocks used to return a boolean meaning "a Break happened". That cannot carry
`Continue`, and it made nested blocks guess whether a result was local.

## Decision

`execute_actions()` returns `(driver, flow)`:

- `flow is None` means the list completed normally.
- `flow is ControlFlow.BREAK` leaves the nearest loop.
- `flow is ControlFlow.CONTINUE` starts the next iteration of the nearest
  loop.
- `flow is ControlFlow.STOP` stops the whole run.

Blocks propagate the flow they receive. Loops consume `BREAK` and `CONTINUE`;
all blocks propagate `STOP`. A later phase adds `RETURN` and guaranteed
`Finally` execution for every unwind path.

`Else_If` participates in the same `prev_if` chain as `If_Condition` and
`Else_Block`: it runs only when the chain is false and its own condition is
true, and it keeps the chain closed after a true branch.

## Consequences

- Control flow is explicit and testable.
- Existing callers that ignored the second value keep working.
- `Return` uses the same result type to carry the returned dictionary.
