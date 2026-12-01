## runs-and-stats.commands

185 | `pm run alive SLUG [--minutes N] [--note TEXT]` | the PM (or a lead, or you): the task's run, open for hours, is alive; for N minutes (default 60, at most 240) `pm request wait` doesn't wake the PM for it as a stale run, and `pm status --json` shows `seen_alive_until` on it. `pm run finish` ends the mark. Logged as `run_alive` |

## requests-ask-the-pm.notes

56 - **A run open for hours** (`stale_runs`, `pmtool/idle_slots.py`): with no slot free, `pm request wait` returns for a stale run once, when it first crosses 4 hours (`woke_for: "stale_runs"`, `why`: "run X has been open 5 hours: check its processes, then `pm run alive X --minutes 120`, or `pm run finish X --outcome abandoned`"), again after an hour if nothing was done, never for another run's start or finish, and not while the PM marks it alive (`pm run alive`) until the mark lapses. Free slots with ready work wake it as before (`woke_for: "free_slots"`).
