- Insights findings say what was done about them: a task filed from a
  finding (`pm task add --insight ID`, `insight` in `POST /api/tasks`) or a
  request asking the PM about it (`pm request add --insight ID`, `insight`
  in `POST /api/requests`) shows as the finding's `followup` (the task and
  its status, or the request, whether the PM replied and the start of the
  reply), and `pm insights` prints it under the finding
  (`pmtool/findings_followup.py`; no migration).
- Each finding also has `claim` and `detail` (the sentence's two halves),
  `evidence.trail` (its evidence in order: attempts, flakes and the fix,
  bugs open and fixed, worker runs, lead stops, now against usual) and
  `evidence.tasks` most relevant first; `notes` are `{question, text}`.
- The "Too little history to compare time and money" note names the
  sprints and the measure that could not be compared, and why ("fewer than
  5 sprints before each of them recorded a cost"), instead of saying
  "fewer than 5 earlier sprints" on a project with 18.
