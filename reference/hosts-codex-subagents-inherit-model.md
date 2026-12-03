## model-routing.notes

45 - **On the session's model.** When the routed model has no name in Codex or Antigravity, `pm route` says the task runs as a sub-agent on the session's own model (`session_model: true`), and `pm run start` there records `inherit` with a note. See [docs/hosts.md](docs/hosts.md).

## runs-and-stats.notes

25 - **The model a run ran on.** When an attached or archived transcript names its model (a Codex session file's `turn_context`, a Claude Code `assistant` line; Antigravity's names none), the run records it: `model_used` in `pm run list --json`, `ran on:` in its text.
