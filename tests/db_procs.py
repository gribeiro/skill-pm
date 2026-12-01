"""Processes for the multi-process database tests (tests/test_db_atomic.py,
tests/test_db_contention.py).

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


# ---------------------------------------------------------------- contention

SHARED = 30  # tasks every writer writes notes on


def seed_contention(path, writers):
    """Shared tasks ``s000``... and one task ``own-NN`` per writer."""
    from pmtool import db
    conn = db.connect(path)
    try:
        db.upsert_project(conn, PROJECT, goal="contention")
        for i in range(SHARED):
            db.add_task(conn, PROJECT, "s%03d" % i, "Shared %d" % i,
                        detail="x" * 400)
        for w in range(writers):
            db.add_task(conn, PROJECT, "own-%02d" % w, "Own %d" % w)
    finally:
        conn.close()


def _write(db, conn, wid, i, rnd):
    """Write ``i`` of writer ``wid``: its event carries ``{"w", "op"}`` (a
    new task: its slug), so the parent can find it."""
    tag = {"w": wid, "op": i}
    k = i % 10
    if k < 5:    # a note on a task everyone writes to
        db.update_task(conn, PROJECT, "s%03d" % rnd.randrange(SHARED),
                       notes="w%d op%d" % (wid, i), log_extra=tag)
    elif k < 8:  # an event
        db.log_event(conn, PROJECT, "note", None, tag)
    elif k < 9:  # a status move, on the writer's own task
        own = "own-%02d" % wid
        t = db.get_task(conn, PROJECT, own)
        db.update_task(conn, PROJECT, own, log_extra=tag, status=(
            "backlog" if t["status"] == "in_progress" else "in_progress"))
    else:        # a new task
        db.add_task(conn, PROJECT, "w%02d-%03d" % (wid, i), "New",
                    detail="y" * 300)


def writer(wid, path, writes, barrier, out, busy_ms=None):
    """``writes`` writes, each on its own connection as a ``pm`` command
    makes it. ``busy_ms``: override the busy timeout (0: the test of the
    test). Writes ``{"lat": [ms], "ok": [ops], "errors": [text]}``. Stops
    early once the test process that started it is gone."""
    import random
    import time
    os.environ["PM_DB"] = path
    from pmtool import db
    rnd = random.Random(wid)
    res = {"lat": [], "ok": [], "errors": []}
    parent = os.getppid()
    try:
        barrier.wait(BARRIER_TIMEOUT)
        for i in range(writes):
            if os.getppid() != parent:
                break   # the test process is gone (SIGKILL: no cleanup)
            t0 = time.perf_counter()
            try:
                conn = db.connect(path)
                try:
                    if busy_ms is not None:
                        conn.execute("PRAGMA busy_timeout = %d" % busy_ms)
                    _write(db, conn, wid, i, rnd)
                finally:
                    conn.close()
            except sqlite3.Error as e:
                res["errors"].append("%s: %s" % (type(e).__name__, e))
                continue
            res["lat"].append((time.perf_counter() - t0) * 1000.0)
            res["ok"].append(i)
    finally:
        with open(out, "w") as f:
            json.dump(res, f)


POLLER_MAX_S = 600   # the poller's own deadline (a run takes seconds)


def poller(path, barrier, stop, out):
    """The board's poll, until ``stop`` is set: events since the last one
    seen, then every task, on a fresh connection each time. It also ends
    once the test process that started it is gone (its parent pid
    changes: a SIGKILLed test never sets ``stop``) or after
    ``POLLER_MAX_S`` seconds."""
    import time
    parent = os.getppid()
    end = time.monotonic() + POLLER_MAX_S
    os.environ["PM_DB"] = path
    from pmtool import db
    res = {"polls": 0, "lat": [], "errors": []}
    since = 0
    try:
        barrier.wait(BARRIER_TIMEOUT)
        while (not stop.is_set() and os.getppid() == parent
               and time.monotonic() < end):
            t0 = time.perf_counter()
            try:
                conn = db.connect(path)
                try:
                    evs = db.list_events(conn, PROJECT, since=since,
                                         limit=None)
                    if evs:
                        since = max(e["id"] for e in evs)
                    db.list_tasks(conn, PROJECT)
                finally:
                    conn.close()
            except sqlite3.Error as e:
                res["errors"].append("%s: %s" % (type(e).__name__, e))
            res["lat"].append((time.perf_counter() - t0) * 1000.0)
            res["polls"] += 1
            stop.wait(0.05)
    finally:
        with open(out, "w") as f:
            json.dump(res, f)


def pct(values, q):
    if not values:
        return None
    xs = sorted(values)
    k = int(round(q / 100.0 * (len(xs) - 1)))
    return xs[max(0, min(len(xs) - 1, k))]


def contend(folder, writers=12, writes=50, busy_ms=None, limit_ms=500.0):
    """Run ``writers`` writer processes and a poller on a fresh database in
    ``folder``; returns ``{"writes", "seconds", "p50", "p95", "max",
    "polls", "problems": [text]}``. A problem is any failed write or poll
    (``database is locked``), a successful write whose event isn't there
    exactly once, a failed one that left an event, or a p95 write latency
    over ``limit_ms``."""
    import multiprocessing
    import time
    path = os.path.join(folder, "pm.db")
    seed_contention(path, writers)
    ctx = multiprocessing.get_context("spawn")
    barrier = ctx.Barrier(writers + 1)
    stop = ctx.Event()
    outs = [os.path.join(folder, "w%02d.json" % i) for i in range(writers)]
    pout = os.path.join(folder, "poller.json")
    procs = [ctx.Process(target=writer, args=(i, path, writes, barrier,
                                              outs[i], busy_ms))
             for i in range(writers)]
    poll = ctx.Process(target=poller, args=(path, barrier, stop, pout))
    for p in procs + [poll]:
        p.start()
    t0 = time.monotonic()
    for p in procs:
        p.join(300)
    seconds = time.monotonic() - t0
    stop.set()
    poll.join(60)
    problems = []
    for p in procs + [poll]:
        if p.is_alive():
            p.kill()
            problems.append("process %s did not finish" % p.name)
        elif p.exitcode != 0:
            problems.append("process %s exited %s" % (p.name, p.exitcode))
    lat, ok, errors = [], {}, []
    for i, o in enumerate(outs):
        try:
            with open(o) as f:
                r = json.load(f)
        except (OSError, ValueError):
            continue
        lat += r["lat"]
        ok[i] = set(r["ok"])
        errors += r["errors"]
    try:
        with open(pout) as f:
            pr = json.load(f)
    except (OSError, ValueError):
        pr = {"polls": 0, "lat": [], "errors": ["no poller result"]}
    if errors:
        problems.append("%d of %d writes failed, e.g. %s"
                        % (len(errors), writers * writes, errors[0]))
    if pr["errors"]:
        problems.append("%d polls failed, e.g. %s"
                        % (len(pr["errors"]), pr["errors"][0]))
    from pmtool import db
    conn = db.connect(path)
    try:
        seen = {}
        for kind, data in conn.execute(
                "SELECT kind, data FROM events WHERE project = ?",
                (PROJECT,)):
            d = json.loads(data or "{}")
            if kind == "task_add" and str(d.get("slug", "")).startswith("w"):
                w, n = d["slug"][1:].split("-")
                key = (int(w), int(n))
            elif kind in ("update", "status", "note") and "w" in d:
                key = (d["w"], d["op"])
            else:
                continue
            seen[key] = seen.get(key, 0) + 1
    finally:
        conn.close()
    wrong = []
    for w in range(writers):
        for i in range(writes):
            want = 1 if i in ok.get(w, ()) else 0
            if seen.get((w, i), 0) != want:
                wrong.append((w, i, seen.get((w, i), 0), want))
    if wrong:
        problems.append("%d writes with a wrong event count (writer, op, "
                        "events, expected): %s" % (len(wrong), wrong[:5]))
    p95 = pct(lat, 95)
    if p95 is not None and p95 > limit_ms:
        problems.append("p95 write latency %.0f ms is over %.0f ms"
                        % (p95, limit_ms))
    return {"writes": len(lat), "seconds": round(seconds, 2),
            "p50": pct(lat, 50), "p95": p95, "max": max(lat or [0]),
            "polls": pr["polls"], "poll_p95": pct(pr["lat"], 95),
            "problems": problems}
