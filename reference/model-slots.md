## project-and-tasks.commands

37 | `pm project slots` / `pm project slots MODEL N` / `pm project slots MODEL -` | worker slots per model: list the pools ("shared (every other model): 3 slots, 3 running \| gpt-6.2-sol: 4 slots, 1 running") / give a model N slots of its own (0-32) beside `max_workers` / share `max_workers` again. Setting is the PM's or yours |

## model-routing.notes

50 - **Slots per model** (`pmtool/model_slots.py`): a model with its own count runs that many workers beside `max_workers`; a ready task waits for its routed model's pool. `pm run start` and `pm worker launch` refuse a run on a full one; `pm next --json` adds `slots` and each task's `pool`.

## json-api.routes

1045 | `GET /api/model-slots/<project>` / `POST ...` | worker slots per model: `pm project slots --json`, `{project, max_workers, pools: [{model, slots, running, free, ready, ready_count}]}` (`model` null: the shared pool); `POST {model, slots: N\|null}` sets or clears a count (Settings > Project > Slots per model); 400 with `field` |
