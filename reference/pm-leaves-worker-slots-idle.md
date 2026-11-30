## hosts-and-the-pm-role.commands

25 | `pm pm hold --reason TEXT [--minutes N]` / `pm pm hold --clear` / `pm pm hold` | PM-only: why worker slots stay free while work is ready, at most 60 min (default 30), lapsing by itself / end it / show it. `pm status` and the board show the hold and its reason in place of the idle-slots line; `pm request wait` stays quiet for idle slots meanwhile |

## requests-ask-the-pm.notes

55 - **Idle worker slots** (`needs_pm.idle_slots`, `pmtool/idle_slots.py`): when fewer runs are open on supervisor-level tasks than the project's `max_workers` and tasks are ready in the active sprint or in planned sprints, `pm status`, `pm next`, `pm run finish` and the other commands that lead with `needs_pm` say "N of M worker slots free, K tasks ready (in the active sprint: ...; in planned sprints: ...)" with the slugs (5 per group), and `{max_workers, running, free, ready, ready_here, ready_in_planned_sprints, stale_runs, hold}` in `--json`. Nothing when the slots are full or nothing is ready. A squad's lead sees its own squad's slots (`idle_slots` in `--json`). An open run older than 4 hours with no live process is named (`stale_runs`: `pm recover` checks it). `pm request wait` returns for it only after 10 minutes with no run started or finished, merge, move or sprint change, and once per situation: not again until a run starts or ends, a task it wasn't told about becomes ready, a hold starts or lapses, or an hour passes (recorded in the database, so a wait that follows a merge or is started again keeps it).

## json-api.routes

65 | `GET /api/projects/<name>/slots` | worker slots free while tasks are ready: `{project, idle_slots, hold}`; `idle_slots` null when all is well, else as `needs_pm.idle_slots`; `hold` the PM's stated hold `{reason, since, until, by, minutes_left}` or null; 404 unknown project |

## what-it-shows.list

95 - **Idle worker slots:** under the sprint goal (or in the strip's place when no sprint shows), "5 of 6 worker slots free, 4 tasks ready (2 in the active sprint, 2 in planned sprints)." when worker slots are free while work is ready, and, when the PM stated a hold, "The PM is holding them since 14:02 (until 14:32): <its reason>"; a run open for hours with no live worker gets a line too. Nothing when all is well.
