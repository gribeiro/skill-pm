section: Added
- Scheduled and event-triggered saved job runs: `pm skill schedule tick` checks active schedules and starts at most one run per job, however many times were missed while the computer slept or was off. Every refusal (paused, busy, daily limit, a missing model, runner, login or folder) is kept in the schedule history and starts nothing.
- Schedules on "When a sprint closes" and "When a new triage item arrives" start one run for the newest event of a burst, and never for events written by a saved job run, so a job cannot trigger itself or another job.
- Scheduled runs reserve their spend limit from the shared daily allowance and are charged when they end; a schedule pauses after three failed attempts in a row and waits in Needs you as "Saved job schedule paused".
- `pm skill schedule run-now` and the board's Run now route now start the run.
