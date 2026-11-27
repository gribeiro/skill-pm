"""Processes for the multi-process database tests (tests/test_db_atomic.py).

Each function here runs in a child process started with the ``spawn``
context (so it imports this module by name) and talks to a temp database
named by its arguments, never the real one. Results go to a JSON file per
process, read by the parent.
"""

import json
import os
import sqlite3

PROJECT = "race"
BARRIER_TIMEOUT = 120  # seconds: a stuck racer fails the test, not hangs it


def seed(path, tasks):
    """A project with ``tasks`` backlog tasks ``r000``, ``r001``, ..."""
    from pmtool import db
    conn = db.connect(path)
    try:
        db.upsert_project(conn, PROJECT, goal="race")
        for i in range(tasks):
            db.add_task(conn, PROJECT, "r%03d" % i, "Race %d" % i)
    finally:
        conn.close()


def racer(rid, path, rounds, barrier, out):
    """Each round, all racers start a run on task ``r<round>`` at once,
    then all claim it (``backlog`` -> ``in_progress``) at once. Writes
    ``{"runs": [rounds won], "claims": [rounds won], "errors": [...]}``."""
    os.environ["PM_DB"] = path
    from pmtool import db, runs
    conn = db.connect(path)
    won = {"runs": [], "claims": [], "errors": []}
    try:
        for r in range(rounds):
            slug = "r%03d" % r
            barrier.wait(BARRIER_TIMEOUT)
            try:
                runs.start_run(conn, PROJECT, slug, model="racer",
                               note="racer %d" % rid)
                won["runs"].append(r)
            except ValueError as e:
                if "unfinished run" not in str(e):
                    won["errors"].append("run %d: %s" % (r, e))
            except sqlite3.Error as e:
                won["errors"].append("run %d: %s: %s"
                                     % (r, type(e).__name__, e))
            barrier.wait(BARRIER_TIMEOUT)
            try:
                db.update_task(conn, PROJECT, slug, status="in_progress",
                               owner="worker", notes="racer %d" % rid,
                               expect_status="backlog")
                won["claims"].append(r)
            except db.Conflict:
                pass
            except (ValueError, sqlite3.Error) as e:
                won["errors"].append("claim %d: %s: %s"
                                     % (r, type(e).__name__, e))
    finally:
        conn.close()
        with open(out, "w") as f:
            json.dump(won, f)
