- Board API: start, stop and resume a squad's lead as you
  (`POST /api/squads/<project>/<name>/start|stop|resume`). Each runs the
  CLI's own `pm squad launch|stop|resume` with the stored flags, answers at
  once with "starting", and the squad's row then says what happened
  (`lead_action`: running with its pid, stopped, or failed with a sentence
  and the command to run) and what applies now (`lead_controls`). One start
  at a time per squad (double clicks, other tabs, a message's wake or the
  PM's own resume get "already under way"); loopback clients only; each
  action logs a `squad_board` event (source `local-board`) in the Activity
  feed (`pmtool/squad_actions.py`, `routes/squad_actions.py`,
  `static/squad-actions-feed.js`).
