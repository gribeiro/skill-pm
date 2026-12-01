## json-api.routes

700.3 | `GET /api/needs?project=&rows=` | the board strip's read: `rows` (task ids, comma separated, may be empty) names the tasks whose questions to send; `items` holds those and the items not about a task, `waiting` is `{task id: updated}` for every waiting task, `brief` is true; `count`, `answered`, `kept` as the full read |
