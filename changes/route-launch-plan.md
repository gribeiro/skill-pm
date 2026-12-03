section: Added
- `pm route --sprint [NAME]`: one row per open task of a sprint (default:
  the active one) with its model, why, and how it starts from this host (or
  `--host`): as the host's own sub-agent, through `pm worker launch` on the
  model's runner, or "can't start" with the reason (the runner's program is
  not on PATH, the model is turned off, no runner can run it here). Nothing
  is started: programs are only looked up on PATH.
- `pm route SLUG --json` gains `launch` (`{how, runner, command, sandbox,
  why, model, host_model}`) under each host and for this host, and its text
  a `launch:` line per host. An Opus task under a Codex or Antigravity PM
  starts with `pm worker launch --runner claude` instead of the session's
  own model; a routed model falls back to another only when you set
  `options.fallback` on it, and the row says so (docs/routing.md, "How a
  task starts").
