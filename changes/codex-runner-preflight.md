section: Added
- `pm worker launch` on the `codex` runner checks the login first (`codex login status`, no session) and refuses before any claim, worktree or run when Codex is not logged in, saying to run `codex login` or store a key.
- Every launched worker has a time limit: `pm worker launch --max-minutes N`, else the model's `options.max_minutes`, else 90 minutes, counted on the monotonic clock so a sleeping machine does not count. At the limit the worker and everything it started are stopped and the run fails with stop reason `time_limit`.
- A failed worker run says why in the runner's own words: its verdict and `pm worker ps` quote the transcript's last error line (for Codex, the `error` / `turn.failed` message), and a Codex model-id refusal adds the hint to run `pm model discover codex`.
- `pm model test NAME` for a Codex model reports the `codex` program, its version and whether it is logged in, exiting 1 when not.
- `pm worker logs` summarizes a Codex run's `--json` transcript (recorded as format `codex-json`).
