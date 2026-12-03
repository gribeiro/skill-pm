## model-routing.commands

15 | `pm route --sprint [NAME] [--host claude-code\|codex\|antigravity]` | each open task of a sprint (default: the active one; `*`: all): its model, why, and how it starts from this host: as its sub-agent, by `pm worker launch` on the model's runner, or "can't start" and why. `--json`: `{project, sprint, host, tasks: [{slug, status, model, by, rule, why, launch}]}` |

## model-routing.notes

42 - **How a task starts.** As the host's own sub-agent when the host can run the routed model, else through `pm worker launch` on its runner (an Opus task outside Claude Code: `--runner claude`), else not at all, with the reason. No silent fallback: only `pm model update NAME --option fallback=OTHER` changes it. See [docs/routing.md](docs/routing.md).
