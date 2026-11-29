- Roadmap: a planned goal can be moved while its sprint has not started,
  and its sprint moves with it: the goals' order and the sprints' run order
  are one order (`pmtool/roadmap_order.py`, no migration). `pm roadmap item
  move ID --top|--to N|--up|--down|--before ID|--after ID [--dry-run]` and
  `--undo`; the dry run (and `POST /api/roadmap/<project>/items/<id>/move/preview`)
  shows the new order, which sprints now run before which and a warning when
  a sprint moves ahead of one its tasks depend on; `POST
  /api/roadmap/<project>/moves/undo` puts the order back exactly, or says
  what changed since. A goal the PM plans puts its sprint in the goal's
  place; a sprint with no goal keeps its slot; a sprint started out of order
  moves up. Only the user moves goals.
- The next sprint is one rule everywhere (`db.next_planned_sprint`, the
  first planned sprint in run order): `pm sprint close`'s carry-over (it no
  longer prefers a sprint positioned after the closed one), QA's task,
  triage's snooze, `next_sprint` in `pm status --json` and `pm orient
  --json`. `pm sprint list` and `pm status` say when the run order isn't the
  sprints' numbers.
