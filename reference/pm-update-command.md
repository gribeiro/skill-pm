## the-skillpm-home.commands

30 | `pm update [--check] [--dry-run] [--to vX.Y.Z] [--json]` | move the install (`~/.skillpm/app`'s checkout) to the newest annotated `vX.Y.Z` tag on `origin`'s default branch (or `--to`'s), after a database backup (the newest 5 kept, and 5 from before a migration); refusals exit 1, changing nothing. PM-only (not `--check`), and only when the user asks |
