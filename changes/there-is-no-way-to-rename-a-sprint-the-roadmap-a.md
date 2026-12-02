- Rename a sprint of any status: `pm sprint rename OLD NEW [--dry-run]`
  and the sprint strip's "Rename" (`POST /api/sprints/<project>/<sprint>/rename`).
  Tasks, sprint updates, roadmap goals, saved views, request plans, triage
  snoozes, inbox marks, Insights, retros, generated QA titles and events'
  data follow in one transaction, with a `sprint_rename` event; the new name
  goes through `pm sprint add`'s checks. A name stored with characters no one
  can type is named by its number (`pm sprint list` shows it: `'#2'`) or its
  one-line form. QA finds a renamed sprint's QA task and report under the
  name it had (`pmtool/sprint_rename.py`, `static/sprint-rename.js`).
- The roadmap agent's prompt reads stored sprint names and goals through
  `pmtool/sprint_text.py` (quoted, on one line), as other prompts do.
