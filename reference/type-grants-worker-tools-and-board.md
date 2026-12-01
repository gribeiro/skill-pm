## json-api.routes

700.7 | `GET /api/needs`: kind `setup` | read-only item for a squad that can't start until you act in a terminal (its type waits for your acceptance, or a tool isn't granted): `key` `setup:SQUAD`, `read_only: true`, `questions: []`, `command` to copy, `why` (`accept`, `changed`, `grant`); answering it is refused |

## squad-types.list

65 - **Workers and grants:** `pm worker launch` for a task of a squad granted web adds `WebFetch`, `WebSearch` to the `claude` runner's `--tools` and `--allowedTools`, as the lead's launch does; without the grant, none. A squad waiting for an acceptance or a grant is a read-only Needs you item and a `pm status` line (`squad_setup`).
