# ADR 0004: Errors, retries, and durable runs

Status: proposed for Phase 3

## Context

Long automations fail for transient and permanent reasons. A string message
is not enough to decide whether to retry, and a crash loses the place in the
workflow.

## Decision

- Wrap action failures in a structured `ActionError` with code, message,
  action id/name, details, retryability, and cause.
- Keep the existing string `save_to` behavior and add optional structured
  fields.
- Retry only when the action is idempotent or the user explicitly opts in.
  Use attempts, delay, exponential backoff, and a maximum delay.
- Run `Finally` on normal completion, error, `Break`, `Continue`, `Return`,
  and Stop. Stop gets a bounded cleanup budget.
- Write a durable journal atomically after top-level actions. Resume is
  opt-in, checks the project hash, and warns about external side effects.
- Expose `run_id` and `attempt` to actions and support idempotency keys in
  HTTP actions.

## Consequences

- Failures become diagnosable and recoverable.
- Unsafe actions are never retried silently.
- Resume cannot promise exactly-once external effects.
