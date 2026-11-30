## json-api.routes

256 | `GET /api/squad-types/<name>` | one type's text, masked: `{type: {name, origin, built_in, path, digest, description, delivers, review, check, needs, scope, template, lead, worker, done_when, done_items, masked, bytes}}`; pm's and your pm home's types only; `path` null for a built-in; 404 unknown or broken; read only |
