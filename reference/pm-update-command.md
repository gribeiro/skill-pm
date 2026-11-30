## the-skillpm-home.commands

30 | `pm update [--check] [--dry-run] [--to vX.Y.Z] [--json]` | move the install (`~/.skillpm/app`'s checkout) to the newest annotated `vX.Y.Z` tag on `origin`'s default branch (or `--to`'s), after a database backup; a development checkout ahead of it is left alone (exit 0); refusals exit 1, changing nothing (see below). Only when the user asks |
