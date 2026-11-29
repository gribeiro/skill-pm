## the-skillpm-home.commands

10 | `pm home migrate [--dry-run] [--to PATH] [--no-backups] [--rollback]` | move the data from `~/.servicepm` (or `~/.claude/pm`) to `~/.skillpm` (or `PATH`), checking first; `--dry-run` prints the plan (copied, linked, rewritten, left, how to undo) and every check (exit 1 if one fails); run again to resume; `--rollback` undoes it |

20 | `pm home status [--json]` | where the data is (`home`, `db`) and why (`source`), `state` (`old`: a move is available; `migrating`; `migrated`; `home`; `fresh`; `override`), `history` of moves, `homes`, the install link (`install.hosts_via_old_app`), warnings (see below) |
