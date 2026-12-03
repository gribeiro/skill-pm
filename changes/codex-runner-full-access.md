section: Changed
- The `codex` runner starts workers with no Codex sandbox (`--sandbox danger-full-access`), so a Codex worker commits on its branch like any other worker; under `workspace-write` Codex keeps `.git` read-only and the worker could not commit.
- A model's `options.sandbox` (`none`, the default; `workspace-write`; `read-only`) sets the sandbox; with a sandbox the launch warns that the worker can't commit, and any other value is refused before a worktree, claim or run exists.
- `pm worker launch --dry-run`, the launch and `pm model show` say that a Codex worker runs with your full file and network access; `--json` has `sandbox` and, when sandboxed, `warning`.
- `--model` is left off the `codex` command line when the model has no model id, so Codex uses its own default.
- New preset `pm model add NAME --preset codex [--model-id ID]`: provider `openai`, runner `codex`, sandbox `none`, and host alias `codex=<ID>` when an id is given.
