## json-api.routes

255.7 | `GET /api/squads` / `GET /api/squads/<project>/<name>`: `lead_host` | in each squad row: `{host, host_label, model, model_id, thread, log, max_minutes, usage, limits, setting, next_model, next_host, choices, worker_model}`: where the lead runs, its tokens and cost, and its lead model ([docs/hosts.md](docs/hosts.md#squad-leads-on-codex)) |

273 | `POST /api/squads/<project>/<name>/lead-model` | `{model: NAME\|null}`: the model the squad's next launch runs its lead on (`pm squad update NAME --lead-model`; null clears it); `{squad (the row), lead_model}`; 400 with `field` for a model that isn't an enabled one |
