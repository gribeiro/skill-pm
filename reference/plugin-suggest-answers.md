## runs-and-stats.commands

106 | `pm insights plugins answer ID create\|later\|never\|undo [--dry-run]` | you only (an agent, the PM included, gets exit 2): create files one task for the PM (labels `from-user`, `plugin`) to build the plugin, which arrives disabled, or adds a `page` suggestion's convention; later hides it for 5 sprints or until counted half as often again; never for good |

## json-api.routes

696 | `POST /api/plugin-suggestions/<project>/answer` | `{id, answer: create\|later\|never\|undo, dry_run}` as `pm insights plugins answer`, loopback only: `{suggestion, made}`; 201 when create made a task or page, 200 otherwise (a second create returns the first task); 400 bad field or id not suggested now, 409 already answered |
