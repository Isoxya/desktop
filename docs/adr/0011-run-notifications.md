# ADR 0011: Flows announce themselves when nobody is looking

Status: accepted

## Context

With runs owned by the application (ADR 0010), a flow can start, finish, fail
or stop while the project manager is closed, hidden behind another window, or
running in the background with no window at all.  A trigger will later start
flows when the user is doing something else entirely.  The project manager's
cards already show every run, but only while it is in front.

## Decision

- **Only when nobody is looking.**  A notice is sent when no application
  window is visible and focused.  While a window is in front the cards are
  enough, so nothing is sent; a notice that is already showing is withdrawn
  when a window comes forward.
- **The moments worth a notice.**  A flow that starts on its own (with a
  trigger; a run started by hand is not news), finishes, fails, is stopped, or
  is waiting for the user.  Ordinary progress is not.  The editor's own run is
  announced the same way; a run an assistant starts to test an edit is a
  probe and stays quiet.
- **One slot per project.**  A project's notice replaces its last one, so a
  finished notice is not left behind when the project runs again, and
  dismissing the result withdraws it.  The editor uses one slot per run and
  clears the previous run's notice when a new one starts.
- **The notice can act.**  A failed run offers Retry and Skip, a run waiting
  for an answer or started on its own offers Stop, and every notice opens the
  application.  They are application actions (`app.run-retry`, `app.run-skip`,
  `app.run-stop`, `app.show`), so they work with no window.
- **Nothing private leaves the application.**  The body is one short line.
  Failure messages are redacted before they are sent, because a message can
  quote a secret value.
- **The policy is testable without GTK.**  `webstudio/runs/notices.py` decides
  what a milestone is and what it says; `webstudio/ui/run_notifier.py` decides
  whether anyone is looking and sends it; `webstudio/ui/shell/run_notice.py`
  does the same for the editor's run.

## Consequences

- Quitting stops every run on purpose, so the registry is `quiet` while it
  does: a quit does not fire one notice per run.
- The notice's buttons act on the registry by project path, so they keep
  working after the window that started the run is gone.
- A run that fails with no window and no `failure_wait` limit still waits for
  ever; the notice asks for attention but nothing ends it.  That is the same
  rule as ADR 0010: the limit is the project's choice.
