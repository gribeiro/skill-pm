## json-api.routes

1005 | `GET /api/route-map/<project>?host=` | where each open task goes, for the cards: `{project, host, host_from (query, pm, assumed), default_model, tasks: {slug: {model, by, why, default, launch}}}`; `host` defaults to the PM's host, else claude-code |

## what-it-shows.list

225 - **Route chips:** a card whose task won't go to the project's default model says where it goes (`gpt-6.2-sol · Codex`, `opus · Claude`, a sub-agent model), or `can't start` in red; its title and the sheet's Model row say why.
