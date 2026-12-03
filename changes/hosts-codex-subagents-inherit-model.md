section: Fixed
- A run now records the model it really ran on when its transcript names it (a Codex session file's `turn_context`, a Claude Code `assistant` line): `model_used` in `pm run list --json` and `ran on: MODEL` in its text, read when the transcript is attached and again when it is archived at `pm run finish`.
- In Codex and Antigravity, `pm route SLUG` says plainly that a task routed to a model with no name in that host "runs as a sub-agent on the session's own model", or names `pm worker launch` first when the model's runner can be launched (`session_model` in `--json`).
- There, `pm run start SLUG` without `--model` records `inherit` with a note, not the routed model that never ran, and says pm will record the model the transcript names. The skill no longer asks a Codex PM for a model it cannot use.
- docs/hosts.md says how routing behaves for sub-agents on each host.
