# ADR 0010: Projects can run at the same time

Status: accepted

## Context

A run belonged to a window.  The editor kept its variables, browser, pause and
stop flags, journal and report as fields of the window; the project manager
kept its own copy of the same idea (`_run_active`, `_headless_window`, the
failed-run fields) and turned its whole window into the run view.  Both
refused a second run, so only one project could run at a time, and a run could
not outlive the window that showed it.

Scheduled and triggered runs need a run that belongs to the application, not
to a window.  This is the first step towards them.

## Decision

- **Different projects, not the same one.**  Several projects can run at the
  same time.  Starting a project that is already running does not start a
  second run: the manager says so in a toast and flashes that project's card.
- **A run is an object.**  `RunSession` (`webstudio/runs/session.py`) owns one
  run: its hidden browser, variables, status, journal entries, recovery state
  and outcome.  It has no widgets, so it can be tested without a display and
  can later be started by something other than a button.
- **The application owns the runs.**  A `RunRegistry` lives on the application
  object, so closing the project manager does not end its runs.  The manager is
  a view: a list of runs, and the detail of one run with Stop, Pause, Retry and
  Skip.  Leaving the detail does not stop the run.
- **Hidden browsers.**  Every manager run has its own hidden browser.  There is
  no limit on how many run at once.
- **Debugging stays in the editor.**  Runs started from the project manager
  ignore breakpoints and stepping.  The editor keeps its own single, visible
  run, separate from the manager's: it does not appear in the manager and does
  not count against the same-project rule.
- **Profiles are shared, with a warning.**  Two runs using the same named
  profile share its cookies and logins.  Starting the second shows a warning
  that names the other project, then runs, and the run's details record it.
  Incognito is not shared: each run gets its own throwaway session
  (`Incognito:<run id>`, with its own directory and WebKit session), so one run
  ending cannot wipe another's.  The editor and the command line keep the one
  shared Incognito session.
- **A failed run waits, but not for ever.**  A run that failed and is waiting
  for Retry or Skip keeps its browser, so it is listed as needing attention.
  The project setting `failure_wait` ("Wait for a decision", seconds) bounds
  that wait for runs started from the project manager; when it passes the run
  ends as failed and its browser is released, and the card counts the time
  down.  `0`, the default, waits until the user decides.  The editor always
  waits.
- **Closing.**
  - The editor refuses to close while a run is happening in it, and says to
    stop the run first.  Quitting instead offers "Stop and Quit", which stops
    that run along with any manager flows and closes once it has let go of
    its browser.  A run that has finished but is still on screen does not
    count as happening.
  - With no run in the editor it closes.  If the project manager is open, the
    manager stays; if not, the application goes to the background when
    "Keep Running in the Background" is on, and quits when it is off.
  - Closing a window that would end the application while manager flows are
    running asks first ("Stop and Close"), whichever window it is.  With the
    preference on, the flows carry on and nothing is asked.  Quitting
    (Ctrl+Q, the notice's Quit button) always asks, because it always stops
    them.  Cancelling leaves everything as it was.
  - While the application runs in the background its notice says how many
    flows are running and how many need attention, and is sent again when that
    changes.

## Consequences

- The manager no longer blocks switching projects while a run is active.
- Moving run state into `RunSession` removes about a dozen fields from the
  manager window and lets the same object serve a run list, the detail view, a
  notification and, later, triggers.
- The editor's runner is untouched; unifying it with `RunSession` is possible
  later and is not needed for this step.
- `execute_actions` used one module-wide depth counter to decide whether a
  call was the outermost run.  Two concurrent runs shared it, so the second
  one believed it was nested, stopped recording recovery points, and its
  failures ended the run instead of waiting for Retry or Skip.  The depth is
  now per thread.
- Runs share the GTK main thread for browser calls.  A page that blocks it
  slows every run, and there is no limit to prevent that.

## Stages

1. Done: `RunSession` and `RunRegistry`.
2. Done: each project card shows its own run; the manager has no run bar and
   no block on starting or switching; the same-project rule.
3. Done: the shared-profile warning, per-run Incognito, `failure_wait`.
4. Done: the close rules for the manager, the editor and quitting, and the
   background notice that counts flows.
