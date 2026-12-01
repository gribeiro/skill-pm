## json-api.routes

255 | `GET /api/squads` / `GET /api/squads/<project>/<name>`: `lead_action`, `lead_controls` | in each squad row: last board start, stop or resume (`{action, state, ok, pid, was_running, reason, why, text, fix, current, ...}`, or null) and `{liveness, can_start, can_resume, can_stop, budget, budget_text, cap}` ([from the board](#starting-stopping-and-resuming-a-lead-from-the-board)) |

272 | `POST /api/squads/<project>/<name>/start` / `.../resume` / `.../stop` | as you: `pm squad launch`, `resume` (`{message?}`, at most 2000 characters, inside the prompt) or `stop`, with the stored flags; 202 `{action, squad}` while it runs, 200 when done, 409 `{error, reason, why, fix, action}`; from this computer or a logged-in network device (`pmtool/lan_rules.py`) |
