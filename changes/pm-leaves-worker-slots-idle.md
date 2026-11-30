- pm pushes back when worker slots sit idle while work is ready: `pm
  status`, `pm next`, `pm run finish` and the other commands that lead with
  `needs_pm` say "5 of 6 worker slots free, 4 tasks ready (in the active
  sprint: ...; in planned sprints: ...)" (`needs_pm.idle_slots` in
  `--json`), counted from open runs against `max_workers` (a squad's lead
  sees its own squad's), and `pm request wait` wakes a waiting PM for it
  after 10 minutes, once per situation. The board shows the same line under
  the sprint goal. A deliberate hold is stated with `pm pm hold --reason
  TEXT [--minutes N]` (at most an hour, it lapses by itself; `--clear` ends
  it): shown with its reason on the board and in `pm status`, and the wait
  stays quiet meanwhile. The skill says a PM's own housekeeping is never a
  reason to keep slots free.
