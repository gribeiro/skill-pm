- Squads page: Start and Resume know the squad's type before you click. A squad whose type isn't
  accepted, changed since you accepted it, can't be used, or asks for a tool the squad wasn't granted
  still shows its Start or Resume in its place, but disabled (`aria-disabled`), described by the
  type's own line under the actions (the command to run in a terminal, with Copy): a click posts
  nothing and says that line. Messages and Stop work as before, and the routes still refuse such a
  start themselves. A message to such a stopped lead can't wake it either: the row's "Can't be
  woken" sentence names the missing grant. The squads read's `lead_controls` gains `type_refusal`
  `{reason, why, missing}` from the row's own `type`, no new statement
  (`pmtool/squad_actions.py`, `static/squad-type.js`, `static/squad-lead-actions.js`).
