## json-api.routes

256 | `GET /api/squad-types/<name>?project=` | one type's text, masked: `{type: {name, origin, built_in, path, digest, description, delivers, review, check, needs, scope, template, lead, worker, done_when, done_items, masked, bytes}}`; uses the project's checkout; 409 if unknown (except build), 404 if missing or broken |
