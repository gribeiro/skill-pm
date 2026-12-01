## squad-commands.commands

219 | any agent pm starts (a lead, a worker, the assistant, the product owner, the Insights analyst) from a temp `HOME`/`PM_HOME`/`PM_DB` or a worktree's code | a default-named `claude`/`codex` is refused with why; named with `PM_CLAUDE_BIN`/`PM_CODEX_BIN` it starts; `PM_ALLOW_REAL_AGENT=1` is the user's override ([agent guard](docs/agent-guard.md)) |

## docs.list

246 - `docs/agent-guard.md`: pm starts a real agent only in a real setup: the rule (a default-named binary, a temp home or a worktree's code, the override), what each launcher does when refused, and how the walk test keeps new launch sites behind the guard.
