## json-api.routes

695.5 | `GET /api/plugin-suggestions/<project>/arrived` | plugins built from the project's suggestions that `pm merge` recorded as arrived, newest first: `{project, plugins: [{id, plugin, task, version, digest, arrived_at, kind, detector, enabled}]}`; `enabled` is null until you run `pm plugin enable NAME`, then `{at, digest}`; 404 unknown project |

## settings.list

85 - **Plugins from suggestions:** the plugins built from the project's plugin suggestions that arrived through `pm merge` (`GET /api/plugin-suggestions/<project>/arrived`), each not enabled yet marked "Built from a suggestion, not enabled yet" with the command `pm plugin enable NAME`, its task and a link to the suggestion's evidence on the Insights page; no switch: only you enable a project plugin, in a terminal.
