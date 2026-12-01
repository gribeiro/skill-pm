## json-api.routes

255.6 | `GET /api/squads` / `GET /api/squads/<project>/<name>`: `lead_controls.type_refusal` | `{reason (type or grant), why, missing}` when its type would make a start or resume refused (not accepted, changed, broken, a grant missing), else null; `can_start` and `can_resume` are then false; the routes still refuse it |
