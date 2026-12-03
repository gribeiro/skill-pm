section: Added
- `pm request wait` returns when a worker started with `pm worker launch` ends and its run is still open, once per worker: `needs_pm.workers_ended` gives the task, run, model, runner, how it ended, the commits on its branch and the transcript, and the text says to run `pm worker ps --json` and review it (`pmtool/workers_ended.py`).
- The wait only stats each running worker's exit file between checks (no `ps`, git only for an ended worker) and changes no run; `pm worker ps` closing a failed run, or `pm run finish`, clears the item.
