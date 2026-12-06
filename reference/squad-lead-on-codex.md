## json-api.routes

255.7 | `GET /api/squads` / `GET /api/squads/<project>/<name>`: `lead_host` | in each squad row: `{host (claude, codex or null), host_label, model, model_id, thread, log, max_minutes, usage ({tokens, cost_usd, text} for a Codex lead), limits (the sentence on what a Codex lead can't do), setting (the lead model), next_model, next_host, next_host_label, choices, worker_model}` ([Squad leads on Codex](docs/hosts.md#squad-leads-on-codex)) |

273 | `POST /api/squads/<project>/<name>/lead-model` | `{model: NAME\|null}`: the model the squad's next launch runs its lead on (`pm squad update NAME --lead-model`; null clears it); `{squad (the row), lead_model}`; 400 with `field` for a model that isn't an enabled one |
