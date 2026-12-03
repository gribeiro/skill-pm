## requests-ask-the-pm.notes

57.5 - **A launched worker ended** (`needs_pm.workers_ended`, `pmtool/workers_ended.py`): `pm request wait` returns once per worker, soon after it ends: `{slug, run, model, runner, status, exit_code, commits, transcript}`. `pm worker ps` closing a failed run, or `pm run finish`, clears it.
