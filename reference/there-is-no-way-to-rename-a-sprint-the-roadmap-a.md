## sprints.commands

55 | `pm sprint rename OLD NEW [--dry-run]` | rename a sprint of any status; everything that names it follows in one transaction (`sprint_rename` event); `NEW` passes `pm sprint add`'s checks; `OLD` may be `'#N'`, its number in `pm sprint list`; `--dry-run` lists what would change. Also the strip's "Rename" |

## json-api.routes

120.5 | `POST /api/sprints/<project>/<sprint>/rename` | `{name, dry_run?}`: rename a sprint, as `pm sprint rename`: `{project, from, to, status, number, counts, dry_run}`; 404 for an unknown sprint, 400 with `field: name` for a refused name |
