# ADR 0005: Secret storage

Status: proposed for Phase 7

## Context

API keys and passwords must not be written into project JSON, logs, or chat
history. Environment variables are useful for headless runs but not for a
desktop user.

## Decision

- Store secrets in the operating system keyring (libsecret/Secret Service)
  through a small abstraction.
- Use environment variables for CLI/headless runs.
- Use a fake in-memory store in tests.
- Secret variables are marked as secret and are redacted from logs, reports,
  screenshots of variable lists, AI context, and exported templates.
- Project JSON stores only a reference or key name, never the value.

## Consequences

- Project files remain safe to share.
- A missing keyring degrades to an explicit error, not plaintext fallback.
- Redaction has to be applied at every output boundary.
