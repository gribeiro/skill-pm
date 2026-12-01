section: Fixed
- Squads page: a lead you stopped after a wake failed is "Stopped", as its thread says, not
  "Can't be woken"; a lead you stopped with nothing ready offers Resume (not the primary
  button: "Resume has it read your messages"), as the thread's top line says to resume it;
  the budget cap note gives a command Copy can run as it is, twice the stored cap
  (`pm squad resume NAME --budget 40` for a $20 cap), as the turn cap does; a squad that never
  ran and whose type stops a start says so ("Its type stops it from starting: the line under
  the actions says what to run in a terminal.") instead of "Start it when you want the squad
  to work" (`pmtool/squad_state.py`, `pmtool/squad_actions.py`, `static/squad-state.js`).
- Tests: the standalone end-to-end tests run pm with PM_INSIGHTS_AUTO=0, so a sprint close
  there no longer starts the Insights analyst, whose files made the temp folder's removal fail
  ("Directory not empty").
