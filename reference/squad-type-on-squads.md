## squad-commands.commands

218 | `pm squad type brief --task SLUG` | the worker text of the task's squad type, framed, for the lead to put in the worker's prompt (`--json`: `text`, `chars`, `type`); nothing for no squad or `build`; `pm worker launch` adds it by itself |

## json-api.routes

254 | `GET /api/squads` / `GET /api/squads/<project>/<name>`: `type` | each squad row's type: `{name, origin, built_in, path, digest, description, delivers, review, check, needs, scope, template, default, usable, problem}` (`path` null for a built-in); null on the supervisor row |
