"""Bounded completion callback for the detached worker supervisor.

Run by absolute path with Python isolated mode. The supervisor starts this
even with no PM session or board, after writing the runner's exit record.
"""

import os
import sys
import time

START_TIMEOUT = 30


def main(project, slug, run, pm_home, pm_db, home):
    # Resolve pm's code from this file, never from the worker's cwd.
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    os.environ.update(PM_HOME=pm_home, PM_DB=pm_db, HOME=home)
    from pmtool import db, worker_runtime
    deadline = time.monotonic() + START_TIMEOUT
    while True:
        state = worker_runtime.read_state(project, slug)
        published = state.get("run")
        if isinstance(published, int) and published >= run:
            break
        if time.monotonic() >= deadline:
            return
        time.sleep(0.05)
    if state["run"] != run or state.get("stopped"):
        return
    from types import SimpleNamespace
    conn = db.connect()
    try:
        worker_runtime.refresh(SimpleNamespace(conn=conn, project=project),
                               slug, state)
    finally:
        conn.close()


if __name__ == "__main__":
    project, slug, run, pm_home, pm_db, home = sys.argv[1:]
    main(project, slug, int(run), pm_home, pm_db, home)
