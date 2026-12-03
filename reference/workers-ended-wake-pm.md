## requests-ask-the-pm.notes

57.5 - **A launched worker ended** (`needs_pm.workers_ended`, `pmtool/workers_ended.py`): `pm request wait` returns once per worker and gives `{slug, run, model, runner, status, exit_code, commits, transcript, task_status}`. A finished worker stays listed while its run is the latest and its card is In progress or in Review. Older open runs omit `task_status`.
