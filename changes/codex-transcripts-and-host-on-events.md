- Codex transcripts: `pm run attach SLUG --codex-thread ID` finds a Codex
  thread's session file under `~/.codex/sessions` (`$CODEX_HOME/sessions`),
  now one of the folders pm reads transcripts from, and the board and `pm
  run transcript` show its messages, reasoning and tool calls
  (`pmtool/transcript_codex.py`; built from Codex's published format, not
  yet checked on a real session). The skill has each Codex sub-agent attach
  its own.
- Events record the host session that wrote them: `events.host_session`
  (schema migration 20), `<host>:<id>` with ids cut to 8 characters, NULL
  for the user, the board and pm's own agents (`pmtool/event_host.py`). The
  hosts checklist report names the host that started each run.
- A refused PM claim is logged: `role_refused` (once per session per 10
  minutes), with an Activity sentence, so "a second session was refused"
  is in the data (`pmtool/claim_refusals.py`).
- Host trials: `scripts/host_trial.sh` commits `.pm-trial.json` in the
  trial project, and pm refuses any database but the trial's inside it
  and its worktrees, so a bare `pm` in an Antigravity trial no longer
  reaches the real data from there (`pmtool/trial_guard.py`).
