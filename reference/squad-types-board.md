## json-api.routes

82 | `GET /api/projects/<name>/squad-types` | the types the board's New squad dialog offers: `{project, default, types: [{name, origin, built_in, digest, description, delivers, review, needs, scope, template, usable, problem, acceptance}], broken}`, with the project's acceptances; read only |

84 | `POST /api/projects/<name>/squads` | `{name, goal?, scope?: [glob], type?}`: create a squad as `pm squad add` does (the same function); no lead is started; 201 `{project, squad}`; a refusal is 400, or 409 for a name taken, `{error, field}` in plain words; a type not built in must be accepted in a terminal first |
