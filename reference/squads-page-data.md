## json-api.routes

252 | `GET /api/squads` / `GET /api/squads/<project>/<name>`: `liveness`, `lead` | in each squad row: `liveness` `alive`, `dead` or `unknown` (`ps` failed: never dead); `lead` `{state, since, was}`, from one function in a fixed order ([The lead's state](#the-leads-state)); both null on the supervisor row |

253 | `GET /api/squads` / `GET /api/squads/<project>/<name>`: `sprint`, `ready_titles`, `last_active`, `spend` | the active sprint's `{name, counts, total, done, ready, in_progress, empty, finished}` (name null: none active), up to 5 ready `{slug, title}`, `last_active`, and `spend` `{cost_usd, runs, sessions, turns, denials, denied, run_cost_usd, budget}` summed over the lead's runs |
