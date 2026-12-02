section: Fixed
- Every error and status line that names a sprint goes through one helper,
  `pmtool.sprint_text.named()`: for you, an error shows the stored name as
  before (`'S2'`, a control character, line break or bidi control escaped),
  a status line shows it on one line without them; an agent reads it quoted.
  `tests/test_sprint_names_in_messages.py` walks pmtool and fails on a new
  place that formats a sprint's name raw. Errors that suggested a
  `pm sprint delete` command now quote the name the same way (`'Sprint 20'`).
- `pm qa plan` / `pm sprint close`: the QA lead's resume command shows the
  sprint's name on one line without control characters or bidi controls,
  inside one single-quoted message, so pasted it runs only that command.
  When the QA squad is archived, a sprint whose stored name holds such
  characters gets no `pm qa plan NAME` line but a sentence saying why.
- The board shows a sprint name or goal stored with control characters or
  bidi controls (before 2026-12-01) without them, everywhere it shows one:
  the sprint strip, the sprint picker, the roadmap, milestones, squads, the
  Activity feed, titles and aria-labels (`sprintText()` in
  `static/sprint-label.js`).
