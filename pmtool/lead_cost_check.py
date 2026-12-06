"""The wrapper's cost check for a capped Codex squad lead
(pmtool/lead_cost_cap.py; worker_wrap.py ``--check``).

Run by absolute path with Python isolated mode, every
``lead_cost_cap.CHECK_EVERY`` seconds while the lead runs. Exit status 3
(``worker_wrap.CHECK_STOP``) with a JSON object on stdout when the run
whose exit record is EXIT_FILE spent its budget: the wrapper then stops
the lead. Any other status means carry on; an error is never a stop.

Usage: lead_cost_check.py PROJECT SQUAD EXIT_FILE PM_HOME PM_DB HOME
"""

import json
import os
import sys


def main(project, squad, exit_file, pm_home, pm_db, home):
    # pm's code from this file, never from the lead's cwd (a worktree).
    sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    os.environ.update(PM_HOME=pm_home, PM_DB=pm_db, HOME=home)
    from pmtool import db, lead_cost_cap
    conn = db.connect()
    try:
        stop, report = lead_cost_cap.check(conn, project, squad, exit_file)
    finally:
        conn.close()
    if not stop:
        return 0
    sys.stdout.write(json.dumps(report) + "\n")
    return lead_cost_cap.CHECK_STOP


if __name__ == "__main__":
    try:
        sys.exit(main(*sys.argv[1:7]))
    except Exception:  # noqa: BLE001 - a failed check never stops a lead
        sys.exit(1)
