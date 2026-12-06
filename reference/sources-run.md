## project-and-tasks.commands

53.31 | `pm skill undo RUN` | undo a source run's Knowledge and Triage additions together if none changed or were used. The user only |

## json-api.routes

1820.1 | `POST /api/skills/<project>/runs/<id>/undo` | undo source run additions with `{}`. Returns `{knowledge,triage}`; 409 if an addition changed or was used. Loopback only |
