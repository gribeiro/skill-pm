- Every command quotes what others wrote for an agent reader, not only the
  status lines: `pm task list|show|add|move|update`, `pm comment list`,
  `pm sprint list|show|add|close|set|delete|updates`, `pm milestone ...`,
  `pm squad list|show|add|update`, `pm status --squads`,
  `pm triage list|show|add|accept|decline`, `pm kb list|search|add`,
  `pm insights show|runs|history|act --dry-run|say|fail`, `pm inbox`,
  `pm request list`, `pm qa status`, `pm prefs`, `pm view ...`,
  `pm template list|show`, `pm project show|list`, `pm run list` and
  `pm roadmap item add` quote titles, goals, names, reasons and verdicts
  as one capped line; long text (a task's detail and notes, comments,
  sprint updates, a knowledge base entry and its export, an insight's
  body, a template's body, triage details, transcripts, worker and lead
  logs, `pm insights memory`, `pm squad launch --dry-run`'s command
  line) goes inside a
  reference-data fence; `pm review`, `pm merge` and `pm test` quote
  commit subjects and file names and fence the test output (`pm merge`'s
  refusal quotes it). `pm log` and `pm task show` print each event's data
  as valid JSON with every non-ASCII character escaped (no bidi or
  zero-width character passes), shortening long values instead of
  cutting the JSON. An error that echoes a name quotes it (sprint delete,
  milestone close and reopen) and an agent's error lines lose control and
  bidi characters. The "quoted data" sentence closes an output once. The
  user at a terminal reads everything as before; `--json` is unchanged.
  `tests/test_agent_text_quoted.py` runs every command of the parser
  against a store with hostile text in every free-text field and fails
  when a field or a new command prints someone's words unquoted.
