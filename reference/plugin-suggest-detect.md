## runs-and-stats.commands

105 | `pm insights plugins [--all]` | work this project keeps repeating that a plugin could take over, counted from its history with no model: each suggestion's sentence, its tasks and sprints, and how often it happened, never hours. `--all` adds the answered ones; `--json`: as the route |

## json-api.routes

695 | `GET /api/plugin-suggestions/<project>?all=` | as `pm insights plugins --json`: `{project, generated, history: {closed_sprints, done_tasks, enough}, suggestions: [{id, detector, kind, plugin, sentence, subject, evidence, saving, answer}], answered, note}`; `all=1` adds declined ones |
