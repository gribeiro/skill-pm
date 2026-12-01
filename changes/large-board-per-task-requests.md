section: Fixed
- Board: the run chips' details come from one request per 200 tasks
  (`GET /api/runs/<project>?slugs=`, `pmtool/routes/task_runs.py`) instead
  of one `GET /api/tasks/<project>/<slug>` per task with an open or a
  failed run after each stats refresh (71 requests on first load of a
  300-task board with 40 such runs, 1,363 on a 5,000-task board). The
  chips are the same. `runs.list_runs` and `runs.runs_by_task` no longer
  crash on run data that is JSON but not an object.
