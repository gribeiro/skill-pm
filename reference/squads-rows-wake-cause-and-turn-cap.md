## json-api.routes

253.5 | `GET /api/squads` / `GET /api/squads/<project>/<name>`: `wake_failed` | in each squad row while its lead can't be woken: `{at, why, cause}`, why the last wake failed (the thread notice's sentence, short; `cause` as the notice's), else null; `sprint.finished` is when its tasks there were all done, or null |

255.5 | `GET /api/squads` / `GET /api/squads/<project>/<name>`: `lead_controls.max_turns` | the turn cap stored for the lead's runs (its last launch's or resume's `--max-turns`), or null; a turn cap's note then names it, and its command shows twice that |
