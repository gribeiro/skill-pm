## docs.list

98 - `docs/spikes/mixed-model-routing.md`: spike on one sprint with tasks on Opus and on Codex models (decision: keep today's routing; a task runs as the PM host's own sub-agent only when that host can run its routed model, else through `pm worker launch` on the model's runner, else it stays ready with no silent fallback; the `codex` runner runs with no Codex sandbox so its workers can commit), with the build tasks.
