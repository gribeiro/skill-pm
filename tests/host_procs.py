"""Processes for tests/test_hosts_race.py (the pattern of tests/db_procs.py):
each function runs in a child process started with the ``spawn`` context
and works on a temp database named by its arguments, never the real one.
Results go to one JSON file per process."""

import json
import os
import sqlite3

BARRIER_TIMEOUT = 120
OLD = "2000-01-01T00:00:00Z"   # a holder that went quiet long ago


def fresh(r):
    return "fresh-%03d" % r


def stale(r):
    return "stale-%03d" % r


def seed(path, rounds):
    """Per round, a project with no PM and one whose PM went quiet."""
    from pmtool import db
    conn = db.connect(path)
    try:
        for r in range(rounds):
            db.upsert_project(conn, fresh(r), goal="race")
            db.upsert_project(conn, stale(r), goal="race")
            conn.execute(
                "INSERT INTO pm_roles (project, host, session_id, since, how)"
                " VALUES (?, 'codex', 'old-holder', ?, 'first')",
                (stale(r), OLD))
        conn.commit()
    finally:
        conn.close()


def racer(rid, path, rounds, barrier, out):
    """Each round, every racer claims the fresh project at once, then the
    stale one at once, each as its own Claude Code session (all fallbacks:
    preferred is ``any``). ``{"fresh": [won], "stale": [won], "errors"}``."""
    os.environ["PM_DB"] = path
    from pmtool import db, hosts
    me = {"role": "host", "host": "claude-code",
          "session": "racer-%02d" % rid, "pid": None}
    conn = db.connect(path)
    won = {"fresh": [], "stale": [], "errors": []}
    try:
        for r in range(rounds):
            for what, project in (("fresh", fresh(r)), ("stale", stale(r))):
                barrier.wait(BARRIER_TIMEOUT)
                try:
                    if hosts.claim(conn, project, me)["won"]:
                        won[what].append(r)
                except (ValueError, KeyError, sqlite3.Error) as e:
                    won["errors"].append("%s %d: %s: %s"
                                         % (what, r, type(e).__name__, e))
    finally:
        conn.close()
        with open(out, "w") as f:
            json.dump(won, f)


def commander(wid, path, commands, barrier, out, every_s):
    """``commands`` pm-like commands, each on its own connection: the
    heartbeat (as pm_gate.check does it) and then a read of every task, as
    `pm task list` would. ``every_s``: the heartbeat throttle (0: write on
    every command, the worst case; None: no heartbeat, the baseline).
    ``{"lat", "beat", "wrote", "errors"}``
    (ms per command and per heartbeat)."""
    import time
    os.environ["PM_DB"] = path
    from pmtool import db, hosts
    if every_s is not None:
        hosts.HEARTBEAT_EVERY_S = every_s
    me = {"role": "host", "host": "codex", "session": "cmd-%02d" % wid,
          "pid": None}
    res = {"lat": [], "beat": [], "wrote": 0, "errors": []}
    try:
        barrier.wait(BARRIER_TIMEOUT)
        for i in range(commands):
            t0 = time.perf_counter()
            try:
                conn = db.connect(path)
                try:
                    before = conn.total_changes
                    t1 = time.perf_counter()
                    if every_s is not None:
                        hosts.touch(conn, "load", me)
                    res["beat"].append((time.perf_counter() - t1) * 1000.0)
                    res["wrote"] += conn.total_changes > before
                    db.list_tasks(conn, "load")
                finally:
                    conn.close()
            except sqlite3.Error as e:
                res["errors"].append("%s: %s" % (type(e).__name__, e))
                continue
            res["lat"].append((time.perf_counter() - t0) * 1000.0)
    finally:
        with open(out, "w") as f:
            json.dump(res, f)


def seed_load(path, tasks=30):
    from pmtool import db
    conn = db.connect(path)
    try:
        db.upsert_project(conn, "load", goal="load")
        for i in range(tasks):
            db.add_task(conn, "load", "t%03d" % i, "Task %d" % i,
                        detail="x" * 300)
    finally:
        conn.close()


def run_commanders(folder, procs, commands, every_s, writer_procs=0):
    """``procs`` commanders (plus ``writer_procs`` of tests/db_procs.writer
    doing real writes alongside) on a fresh database; returns
    ``{"commands", "p50", "p95", "beat_p95", "wrote", "problems"}``."""
    import multiprocessing
    from tests import db_procs
    path = os.path.join(folder, "pm.db")
    seed_load(path)
    if writer_procs:
        db_procs.seed_contention(path, writer_procs)
    ctx = multiprocessing.get_context("spawn")
    barrier = ctx.Barrier(procs + writer_procs)
    outs = [os.path.join(folder, "c%02d.json" % i) for i in range(procs)]
    wouts = [os.path.join(folder, "w%02d.json" % i)
             for i in range(writer_procs)]
    ps = [ctx.Process(target=commander, args=(i, path, commands, barrier,
                                              outs[i], every_s))
          for i in range(procs)]
    ps += [ctx.Process(target=db_procs.writer, args=(i, path, commands,
                                                     barrier, wouts[i]))
           for i in range(writer_procs)]
    for p in ps:
        p.start()
    for p in ps:
        p.join(300)
    problems = ["process %s exited %s" % (p.name, p.exitcode)
                for p in ps if p.exitcode != 0]
    for p in ps:
        if p.is_alive():
            p.kill()
    lat, beat, wrote = [], [], 0
    for o in outs:
        try:
            with open(o) as f:
                r = json.load(f)
        except (OSError, ValueError):
            problems.append("no result in %s" % o)
            continue
        lat += r["lat"]
        beat += r["beat"]
        wrote += r["wrote"]
        problems += r["errors"]
    wlat = []
    for o in wouts:
        try:
            with open(o) as f:
                r = json.load(f)
        except (OSError, ValueError):
            problems.append("no result in %s" % o)
            continue
        wlat += r["lat"]
        problems += r["errors"]
    return {"commands": len(lat), "p50": db_procs.pct(lat, 50),
            "p95": db_procs.pct(lat, 95), "beat_p95": db_procs.pct(beat, 95),
            "writes_p95": db_procs.pct(wlat, 95), "wrote": wrote,
            "problems": problems}
