## git-review-test-merge-recover-gc.commands

77 | `pm test PATH --task SLUG` | the check of task SLUG's squad's type, for a PATH whose checkout doesn't say whose work it is (a detached head); refused when PATH has another squad's branch checked out |

78 | a squad's type check, the project's test command and the agents' allow lists | no `Bash(...)` entry for either, for the lead or a `pm worker launch` worker: they run them with `pm test <worktree>`; `pm merge --prepare` takes a squad task's command from the same plan ([squad types](docs/squad-types.md)) |
