## json-api.routes

105 | `GET /api/runs/<project>?slugs=` | the runs of up to 200 tasks (comma-separated slugs): `{project, runs: {slug: [{run, started, finished, outcome}]}}`, as the task's `runs`; an unknown slug is left out. The board's run chips ask it once per 200 tasks whose counts changed |
