- Squads page: a squad's type. Each row shows its type's name in a quiet tag beside the squad's
  name (none for `build`, the type of every squad that names none), and a squad's own page shows
  "Type NAME" in the lead panel: a button that opens the type as you would accept it (where it
  comes from, its digest, what it delivers, how it is reviewed, what it asks for, and its Lead,
  Worker and Done when text, shown as plain text). A type that isn't accepted, one that changed
  since you accepted it, and a web grant the squad's type asks for but doesn't have each get a line
  where the board shows refusals, with the command to run in a terminal (`pm squad type accept
  NAME`, `pm squad grant SQUAD web`) and Copy; the board still can't accept or grant. The text comes
  from a new read, `GET /api/squad-types/<name>`, only when you open it (`static/squad-type.js`,
  `static/squad-type-words.js`, `css/878-squad-type.css`, `pmtool/routes/squad_type_text.py`).
