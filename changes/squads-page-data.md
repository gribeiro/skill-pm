- Squads data for the redesigned Squads page: each `/api/squads` row now
  has the lead's `liveness` (alive, dead, or unknown when `ps` fails: never
  dead), its state `lead: {state, since, was}` decided by one function in
  the design's fixed order (`pmtool/squad_state.py`), the active sprint's
  counts (`sprint`), the first ready task titles, `last_active` and the
  lead's lifetime `spend` summed over its sessions. `pm squad ps`, `pm
  status --squads` and `pm squad show` give the same state and print its
  word. A poll checks every lead with one `ps` call and never reads an
  unchanged lead log again: logs are read incrementally and cached by size
  and modification time (`pmtool/squad_spend.py`).
