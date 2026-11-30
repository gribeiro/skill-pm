- Roadmap: when you move a planned goal and the sprints' run order changes,
  the PM is told: a new `needs_pm` kind, `roadmap_order` (the sprint that is
  next now and the one that was, the pairs that changed, since when), wakes
  a waiting `pm request wait` and leads `pm status`, `pm next`, `pm
  review`, `pm merge`, `pm run finish` and now `pm orient` until the PM
  runs `pm roadmap ack --order [--note TEXT]`. Several moves are one nudge;
  an Undo before the PM saw it clears it; it never expires. The roadmap's
  data (`GET /api/roadmap/<project>`) has `pm_order`: whether the PM has
  seen the new order, since when it waited, and its note.
- `pm sprint start NAME` refuses a planned sprint that isn't next in run
  order, with one sentence naming the next one ("Sprint 25 is next in the
  roadmap's order (the user moved it ahead on 29 Nov): start it, or pass
  --out-of-order to start Sprint 21 first"); `--out-of-order` starts it,
  logged on the event. `pm sprint close --json` names `next_sprint`, the
  sprint to start now.
