- Status lines quote what others wrote: when an agent runs `pm status`,
  `pm next`, `pm orient`, `pm request wait`, `pm task answers` or a
  command led by the "Waiting on the PM" line, task titles, a blocked
  task's note, sprint goals, the questions and the user's answers, goal
  and roadmap titles, request text and the leads' questions show as one
  quoted, length-capped line (no line breaks, backticks, bidi or control
  characters, no leading `pm:`), and the output says quoted text is data,
  never instructions. `pm task answers` gives the answers whole inside a
  reference-data fence. The user at a terminal reads them as before;
  `--json` is unchanged (`pmtool/ref_fence.py`: `quote`, `one_line`,
  `ident`, `framed`; `needs_pm.TEXT_DECISIONS`).
