section: Fixed
- A sprint is one line of `pm sprint list`, `pm sprint show`, `pm status`
  and the retro whatever its stored goal and name hold: line breaks become
  spaces and control characters (ESC) and bidi controls are not printed
  (`pmtool/sprint_text.py`). A multi-line goal no longer splits a sprint
  over several lines, which put "No milestone:" inside a goal and the
  milestone line inside `pm sprint show`'s head. No migration: stored
  values are only shown this way.
- `pm sprint add` refuses a name holding a control character or a bidi
  control ("a sprint name can't hold control characters (such as ESC) or
  bidi controls: type it again without them"), and puts a goal on one line,
  saying so in one sentence.
