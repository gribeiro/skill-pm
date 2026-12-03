## model-routing.notes

45 - **On the session's model.** A task's run is on the session's own model only when the user says so: `pm route` names `pm worker launch`, or says the task stays ready. `pm run start` in Codex or Antigravity then records `inherit` with a note (`session_model: true`). See [docs/hosts.md](docs/hosts.md).

## runs-and-stats.notes

25 - **The model a run ran on.** When an attached or archived transcript names its model (a Codex session file's `turn_context`, a Claude Code `assistant` line; Antigravity's names none), the run records it: `model_used` in `pm run list --json`, `ran on:` in its text.
