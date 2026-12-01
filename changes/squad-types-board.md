- Board: New squad on the Squads page (a button in the page head, and "New squad" in the command menu)
  opens a dialog for the squad's name, goal, type and paths. The type picker lists every type pm may
  use (its built-ins and your own you accepted) with one line on what the squad does and how it
  delivers; "Define your own type" names `pm squad type new NAME` and `pm squad type accept NAME`,
  which stay terminal commands. Create uses the function `pm squad add` uses
  (`POST /api/projects/<name>/squads`, `GET /api/projects/<name>/squad-types`) and starts no lead; the new squad
  appears and takes the focus without a reload, and a refusal shows under its field
  (`static/squad-new.js`, `routes/squad_create.py`).
