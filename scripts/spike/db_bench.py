#!/usr/bin/env python3
"""THROWAWAY spike experiment (db-postgres-spike), not product code.

Measurements behind docs/db-spike.md. Standard library only. Every command
works on a database path you give it and refuses the real store
(home.default_db_paths: ~/.skillpm/pm.db, ~/.servicepm/pm.db, ~/.claude/pm/pm.db); nothing here is imported by pmtool or the tests.

    db_bench.py stats DB                 sizes, row counts, growth per sprint
    db_bench.py scale SRC DST K          DST = SRC with every task cloned K times
    db_bench.py queries DB [--project P] [--later DAYS]
                                         board refresh + pm status: time,
                                         SQL statements, query plans
    db_bench.py contend --writers N --seconds S --variant V [--think-ms T]
                        [--poll-ms M] [--heartbeat] [--out FILE]
                                         N writer processes + a polling board
    db_bench.py claim --racers N --rounds R --pattern current|guarded
                                         N processes claim the same task

Variants (applied to pmtool.db.connect in every process): shipped (the
checkout's own db.connect, unchanged), current (as shipped when the spike
ran: WAL, timeout 10 s, deferred implicit BEGIN, synchronous FULL),
delete (rollback journal instead of WAL), normal (+ synchronous=NORMAL),
immediate (+ BEGIN IMMEDIATE), t1 / t0 (current with a 1 s / 0 s busy
timeout, to see how much waiting there is at all).
"""

import argparse
import contextlib
import http.client
import io
import json
import multiprocessing as mp
import os
import pathlib
import random
import re
import shutil
import sqlite3
import statistics
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from pmtool import home  # noqa: E402

REALS = [pathlib.Path(p).resolve() for p in home.default_db_paths()]
PROJECT = "bench"


def guard(path):
    p = pathlib.Path(path).expanduser().resolve()
    if p in REALS:
        sys.exit("refusing to touch the real store %s" % p)
    return p


# ------------------------------------------------------------ variants

VARIANTS = {
    "shipped": None,  # pmtool.db.connect as it is in this checkout
    "current": dict(journal="wal", timeout=10, sync=None, immediate=False),
    "delete": dict(journal="delete", timeout=10, sync=None, immediate=False),
    "normal": dict(journal="wal", timeout=10, sync="NORMAL", immediate=False),
    "immediate": dict(journal="wal", timeout=10, sync="NORMAL",
                      immediate=True),
    "t1": dict(journal="wal", timeout=1, sync=None, immediate=False),
    "t0": dict(journal="wal", timeout=0, sync=None, immediate=False),
}


def apply_variant(name, trace=None):
    from pmtool import db
    v = VARIANTS[name]
    if v is None:
        return db

    def connect(path=None):
        p = pathlib.Path(path).expanduser() if path is not None \
            else db.db_path()
        guard(p)
        conn = sqlite3.connect(str(p), timeout=v["timeout"])
        conn.row_factory = sqlite3.Row
        if trace is not None:
            conn.set_trace_callback(trace)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = %s" % v["journal"].upper())
        if v["sync"]:
            conn.execute("PRAGMA synchronous = %s" % v["sync"])
        if v["immediate"]:
            conn.isolation_level = "IMMEDIATE"
        db.migrate(conn)
        return conn

    db.connect = connect
    return db


def pct(xs, q):
    if not xs:
        return None
    xs = sorted(xs)
    k = max(0, min(len(xs) - 1, int(round(q / 100.0 * (len(xs) - 1)))))
    return xs[k]


# ------------------------------------------------------------ stats

def cmd_stats(a):
    p = guard(a.db)
    c = sqlite3.connect(str(p))
    out = {"bytes": p.stat().st_size, "sqlite": sqlite3.sqlite_version,
           "tables": {}, "dbstat": {}}
    for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table'"
                          " AND name NOT LIKE 'sqlite_%' ORDER BY name"):
        out["tables"][t] = c.execute("SELECT COUNT(*) FROM %s" % t
                                     ).fetchone()[0]
    try:
        for name, size in c.execute("SELECT name, SUM(pgsize) FROM dbstat"
                                    " GROUP BY name ORDER BY 2 DESC"):
            out["dbstat"][name] = size
    except sqlite3.Error:
        pass
    first, last = c.execute("SELECT MIN(ts), MAX(ts) FROM events").fetchone()
    out["events_first"], out["events_last"] = first, last
    sprints = []
    for name, st, cl in c.execute(
            "SELECT name, started, closed FROM sprints WHERE started IS NOT"
            " NULL AND closed IS NOT NULL ORDER BY position"):
        ev, evb = c.execute("SELECT COUNT(*), COALESCE(SUM(length(data)),0)"
                            " FROM events WHERE ts >= ? AND ts < ?",
                            (st, cl)).fetchone()
        tk = c.execute("SELECT COUNT(*) FROM tasks WHERE sprint = ?",
                       (name,)).fetchone()[0]
        sprints.append({"sprint": name, "started": st, "closed": cl,
                        "events": ev, "event_data_bytes": evb, "tasks": tk})
    out["sprints"] = sprints
    print(json.dumps(out, indent=1))


# ------------------------------------------------------------ scale

def cmd_scale(a):
    src, dst = guard(a.src), guard(a.dst)
    s = sqlite3.connect(str(src))
    d = sqlite3.connect(str(dst))
    s.backup(d)
    s.close()
    d.execute("PRAGMA foreign_keys = OFF")
    tcols = [r[1] for r in d.execute("PRAGMA table_info(tasks)")]
    ecols = [r[1] for r in d.execute("PRAGMA table_info(events)")
             if r[1] != "id"]
    ccols = [r[1] for r in d.execute("PRAGMA table_info(comments)")
             if r[1] != "id"]

    def expr(col, sfx):
        if col in ("id", "slug"):
            return "%s || '%s'" % (col, sfx)
        if col == "parent":
            return "CASE WHEN parent IS NULL THEN NULL ELSE parent || '%s'" \
                   " END" % sfx
        return col
    with d:
        for k in range(1, a.k):
            sfx = "-x%d" % k
            d.execute("INSERT INTO tasks (%s) SELECT %s FROM tasks WHERE id"
                      " NOT LIKE '%%-x%%'" % (", ".join(tcols), ", ".join(
                          expr(c_, sfx) for c_ in tcols)))
            d.execute("INSERT INTO task_deps SELECT task_id || ?, dep_id || ?"
                      " FROM task_deps WHERE task_id NOT LIKE '%-x%'",
                      (sfx, sfx))
            d.execute("INSERT INTO events (%s) SELECT %s FROM events WHERE"
                      " task_id IS NOT NULL AND task_id NOT LIKE '%%-x%%'"
                      " ORDER BY id" % (", ".join(ecols), ", ".join(
                          "task_id || '%s'" % sfx if c_ == "task_id" else c_
                          for c_ in ecols)))
            d.execute("INSERT INTO comments (%s) SELECT %s FROM comments"
                      " WHERE task_id NOT LIKE '%%-x%%'" % (
                          ", ".join(ccols), ", ".join(
                              "task_id || '%s'" % sfx if c_ == "task_id"
                              else c_ for c_ in ccols)))
    d.execute("VACUUM")
    n = d.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    e = d.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    d.close()
    print(json.dumps({"tasks": n, "events": e,
                      "bytes": dst.stat().st_size}))


# ------------------------------------------------------------ queries

_LIT = re.compile(r"'(?:[^']|'')*'|\b\d+(?:\.\d+)?\b")


def norm(sql):
    return " ".join(_LIT.sub("?", sql).split())


class _Quiet:
    def log_message(self, *a):
        pass


def start_server(dbp):
    os.environ["PM_NO_PLUGINS"] = "1"
    from pmtool import server
    server.BoardHandler.log_message = _Quiet.log_message
    srv = server.BoardServer(port=0, db_path=str(dbp))
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return srv


def get(port, path):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    c.request("GET", path, headers={"Host": "127.0.0.1:%d" % port})
    r = c.getresponse()
    body = r.read()
    c.close()
    return r.status, len(body)


def cmd_queries(a):
    p = guard(a.db)
    os.environ["PM_DB"] = str(p)
    seen = []
    stmts = {}
    if a.later:
        # As if --later days had passed: done tasks older than the
        # project's period are archived (pmtool.archive).
        from datetime import datetime, timedelta, timezone
        from pmtool import archive
        real = archive._now
        archive._now = lambda now: (
            datetime.now(timezone.utc) + timedelta(days=a.later)
            if now is None else real(now))

    def trace(sql):
        seen.append(sql)
        stmts.setdefault(norm(sql), sql)
    apply_variant(a.variant, trace=trace)
    srv = start_server(p)
    proj = a.project
    calls = [
        ("poll: /api/events?since (no news)",
         "/api/events?project=%s&since=999999999&skip=" % proj),
        ("/api/tasks?archived=1 (the refresh before db-batch-task-reads)",
         "/api/tasks?project=%s&archived=1" % proj),
        # What poll.js asks on a refresh since db-batch-task-reads; the
        # archived tasks (archived=only) only once per scope and when
        # archived_sig changes.
        ("refresh: /api/tasks?archived=0&sig=1",
         "/api/tasks?project=%s&archived=0&sig=1" % proj),
        ("once: /api/tasks?archived=only&sig=1",
         "/api/tasks?project=%s&archived=only&sig=1" % proj),
        ("refresh: /api/sprints", "/api/sprints?project=%s" % proj),
        ("refresh: /api/squads", "/api/squads?project=%s" % proj),
        ("refresh: /api/events?limit=1",
         "/api/events?limit=1&project=%s" % proj),
        ("/api/inbox", "/api/inbox?project=%s" % proj),
    ]
    res = []
    for label, path in calls:
        times, n_sql = [], None
        for i in range(a.repeat):
            del seen[:]
            t0 = time.perf_counter()
            status, size = get(srv.port, path)
            times.append((time.perf_counter() - t0) * 1000)
            n_sql = len(seen)
        res.append({"call": label, "status": status, "bytes": size,
                    "ms_median": round(statistics.median(times), 1),
                    "ms_max": round(max(times), 1), "sql_statements": n_sql})
    srv.shutdown()
    from pmtool import cli
    for label, argv in (("pm status", ["status", "--project", proj]),
                        ("pm next", ["next", "--project", proj]),
                        ("pm status --all", ["status", "--all"])):
        times = []
        for i in range(a.repeat):
            del seen[:]
            t0 = time.perf_counter()
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                rc = cli.main(argv + ["--json", "--no-plugins"])
            assert not rc, (label, rc)
            times.append((time.perf_counter() - t0) * 1000)
        res.append({"call": label + " (in-process)",
                    "ms_median": round(statistics.median(times), 1),
                    "ms_max": round(max(times), 1),
                    "sql_statements": len(seen)})
    # Plan and time of every distinct SELECT seen (one sample each, with
    # the values it ran with); the slowest first. SQL is printed with its
    # literals replaced by ? so no board text leaves the machine.
    c = sqlite3.connect(str(p))
    rows = []
    for key, sql in sorted(stmts.items()):
        if not sql.lstrip().upper().startswith("SELECT"):
            continue
        try:
            plan = [r[3] for r in c.execute("EXPLAIN QUERY PLAN " + sql)]
            t0 = time.perf_counter()
            c.execute(sql).fetchall()
        except sqlite3.Error:
            continue
        rows.append({"ms": round((time.perf_counter() - t0) * 1000, 2),
                     "sql": key[:240], "plan": plan})
    rows.sort(key=lambda r: -r["ms"])
    print(json.dumps({"db_bytes": p.stat().st_size, "calls": res,
                      "distinct_statements": len(stmts),
                      "slowest": rows[:8]}, indent=1))


# ------------------------------------------------------------ contend

def seed(dbp, tasks=300, events=3000):
    from pmtool import db
    conn = db.connect(str(dbp))
    db.upsert_project(conn, PROJECT, goal="bench")
    for i in range(tasks):
        db.add_task(conn, PROJECT, "t%04d" % i, "Task %d" % i,
                    detail="x" * 600, priority=random.choice(db.PRIORITIES))
    with conn:
        for i in range(events):
            db._log(conn, PROJECT, "note", db.task_id(PROJECT, "t%04d"
                                                      % (i % tasks)),
                    {"text": "seed %d" % i})
        conn.execute("CREATE TABLE IF NOT EXISTS bench_heartbeat ("
                     " who TEXT PRIMARY KEY, seen TEXT NOT NULL)")
    conn.close()


def writer(args):
    (wid, dbp, variant, seconds, think_ms, heartbeat, outp, start_at) = args
    os.environ["PM_DB"] = dbp
    db = apply_variant(variant)
    rnd = random.Random(wid)
    lat, errors, ops = [], {}, 0
    while time.time() < start_at:
        time.sleep(0.005)
    end = start_at + seconds
    n_new = 0
    while time.time() < end:
        t0 = time.perf_counter()
        kind = rnd.random()
        try:
            conn = db.connect(dbp)  # every pm command opens its own
            try:
                slug = "t%04d" % rnd.randrange(300)
                if kind < 0.5:
                    db.update_task(conn, PROJECT, slug,
                                   notes="w%d op%d" % (wid, ops))
                elif kind < 0.8:
                    db.log_event(conn, PROJECT, "note",
                                 db.task_id(PROJECT, slug), {"w": wid})
                elif kind < 0.95:
                    t = db.get_task(conn, PROJECT, slug)
                    db.update_task(conn, PROJECT, slug, status=(
                        "backlog" if t["status"] == "in_progress"
                        else "in_progress"))
                else:
                    n_new += 1
                    db.add_task(conn, PROJECT, "w%d-n%d" % (wid, n_new),
                                "New", detail="y" * 400)
                if heartbeat:
                    with conn:
                        conn.execute(
                            "INSERT INTO bench_heartbeat VALUES (?, ?) ON"
                            " CONFLICT (who) DO UPDATE SET seen ="
                            " excluded.seen", ("w%d" % wid, db.now()))
            finally:
                conn.close()
            lat.append((time.perf_counter() - t0) * 1000)
            ops += 1
        except sqlite3.Error as e:
            k = "%s: %s" % (type(e).__name__, e)
            errors[k] = errors.get(k, 0) + 1
        if think_ms:
            time.sleep(rnd.uniform(0.5, 1.5) * think_ms / 1000.0)
    with open(outp, "a") as f:
        f.write(json.dumps({"role": "writer", "ops": ops, "lat": lat,
                            "errors": errors}) + "\n")


def poller(args):
    (dbp, variant, seconds, poll_ms, outp, start_at) = args
    os.environ["PM_DB"] = dbp
    apply_variant(variant)
    srv = start_server(pathlib.Path(dbp))
    lat, refresh, bad, since = [], [], 0, 0
    from pmtool import db as _db
    c = _db.connect(dbp)
    since = _db.latest_event_id(c, PROJECT)
    c.close()
    while time.time() < start_at:
        time.sleep(0.005)
    end = start_at + seconds
    while time.time() < end:
        t0 = time.perf_counter()
        st, _ = get(srv.port, "/api/events?project=%s&since=%d"
                    % (PROJECT, since))
        bad += st != 200
        lat.append((time.perf_counter() - t0) * 1000)
        c = _db.connect(dbp)
        new = _db.latest_event_id(c, PROJECT)
        c.close()
        if new > since:
            since = new
            t1 = time.perf_counter()
            for path in ("/api/tasks?project=%s&archived=1",
                         "/api/sprints?project=%s", "/api/squads?project=%s"):
                st, _ = get(srv.port, path % PROJECT)
                bad += st != 200
            refresh.append((time.perf_counter() - t1) * 1000)
        time.sleep(poll_ms / 1000.0)
    srv.shutdown()
    with open(outp, "a") as f:
        f.write(json.dumps({"role": "poller", "polls": len(lat), "lat": lat,
                            "refresh": refresh, "http_errors": bad}) + "\n")


def cmd_contend(a):
    tmp = pathlib.Path(a.dir) / ("contend-%s-%d" % (a.variant, a.writers))
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    dbp = guard(tmp / "pm.db")
    os.environ["PM_DB"] = str(dbp)
    apply_variant(a.variant)
    random.seed(1)
    seed(dbp)
    outp = str(tmp / "results.jsonl")
    start_at = time.time() + 2.0
    ctx = mp.get_context("spawn")
    procs = [ctx.Process(target=writer, args=((i, str(dbp), a.variant,
                                               a.seconds, a.think_ms,
                                               a.heartbeat, outp,
                                               start_at),)) for i in
             range(a.writers)]
    if a.poll_ms:
        procs.append(ctx.Process(target=poller, args=((
            str(dbp), a.variant, a.seconds, a.poll_ms, outp, start_at),)))
    for p in procs:
        p.start()
    for p in procs:
        p.join()
    lat, errors, ops, plat, refresh, http_bad, polls = [], {}, 0, [], [], 0, 0
    for line in open(outp):
        r = json.loads(line)
        if r["role"] == "writer":
            lat += r["lat"]
            ops += r["ops"]
            for k, v in r["errors"].items():
                errors[k] = errors.get(k, 0) + v
        else:
            plat, refresh = r["lat"], r["refresh"]
            http_bad, polls = r["http_errors"], r["polls"]
    r2 = lambda x: None if x is None else round(x, 1)  # noqa: E731
    out = {"variant": a.variant, "writers": a.writers,
           "think_ms": a.think_ms, "heartbeat": a.heartbeat,
           "seconds": a.seconds, "ops": ops,
           "ops_per_s": round(ops / a.seconds, 1),
           "write_ms": {"p50": r2(pct(lat, 50)), "p95": r2(pct(lat, 95)),
                        "p99": r2(pct(lat, 99)), "max": r2(max(lat or [0]))},
           "errors": errors,
           "poll": {"polls": polls, "p50": r2(pct(plat, 50)),
                    "p95": r2(pct(plat, 95)), "refreshes": len(refresh),
                    "refresh_p50": r2(pct(refresh, 50)),
                    "refresh_p95": r2(pct(refresh, 95)),
                    "http_errors": http_bad} if a.poll_ms else None,
           "db_bytes": dbp.stat().st_size}
    line = json.dumps(out)
    print(line)
    if a.out:
        with open(a.out, "a") as f:
            f.write(line + "\n")
    shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------ claim

def racer(args):
    (rid, dbp, rounds, pattern, barrier, outp) = args
    os.environ["PM_DB"] = dbp
    db = apply_variant("current")
    won = []
    for r in range(rounds):
        slug = "t%04d" % r
        conn = db.connect(dbp)
        barrier.wait()
        try:
            if pattern == "current":
                # What a "claim" built on today's helpers looks like: read,
                # decide, write (update_task reads outside a transaction).
                t = db.get_task(conn, PROJECT, slug)
                if t["status"] == "backlog":
                    db.update_task(conn, PROJECT, slug, status="in_progress",
                                   owner="worker", notes="racer %d" % rid)
                    won.append(r)
            else:
                # Guarded: one conditional UPDATE inside BEGIN IMMEDIATE.
                conn.isolation_level = None
                conn.execute("BEGIN IMMEDIATE")
                n = conn.execute(
                    "UPDATE tasks SET status = 'in_progress', owner ="
                    " 'worker', notes = ?, updated = ? WHERE project = ?"
                    " AND slug = ? AND status = 'backlog'",
                    ("racer %d" % rid, db.now(), PROJECT, slug)).rowcount
                if n:
                    db._log(conn, PROJECT, "status",
                            db.task_id(PROJECT, slug),
                            {"from": "backlog", "to": "in_progress"})
                conn.execute("COMMIT")
                if n:
                    won.append(r)
        except sqlite3.Error as e:
            won.append("err:%s" % e)
        finally:
            conn.close()
    with open(outp, "a") as f:
        f.write(json.dumps({"rid": rid, "won": won}) + "\n")


def cmd_claim(a):
    tmp = pathlib.Path(a.dir) / ("claim-%s" % a.pattern)
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    dbp = guard(tmp / "pm.db")
    os.environ["PM_DB"] = str(dbp)
    apply_variant("current")
    seed(dbp, tasks=max(a.rounds, 10), events=0)
    outp = str(tmp / "results.jsonl")
    ctx = mp.get_context("spawn")
    barrier = ctx.Barrier(a.racers)
    procs = [ctx.Process(target=racer, args=((i, str(dbp), a.rounds,
                                              a.pattern, barrier, outp),))
             for i in range(a.racers)]
    for p in procs:
        p.start()
    for p in procs:
        p.join()
    winners = {}
    errs = 0
    for line in open(outp):
        r = json.loads(line)
        for w in r["won"]:
            if isinstance(w, str):
                errs += 1
            else:
                winners[w] = winners.get(w, 0) + 1
    from pmtool import db
    conn = db.connect(str(dbp))
    status_events = conn.execute(
        "SELECT task_id, COUNT(*) FROM events WHERE kind = 'status' GROUP BY"
        " task_id").fetchall()
    conn.close()
    multi = sum(1 for v in winners.values() if v > 1)
    print(json.dumps({"pattern": a.pattern, "racers": a.racers,
                      "rounds": a.rounds,
                      "rounds_with_more_than_one_winner": multi,
                      "max_winners_in_a_round": max(winners.values() or [0]),
                      "rounds_with_two_status_events": sum(
                          1 for r in status_events if r[1] > 1),
                      "errors": errs}))
    shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stats")
    s.add_argument("db")
    s = sub.add_parser("scale")
    s.add_argument("src")
    s.add_argument("dst")
    s.add_argument("k", type=int)
    s = sub.add_parser("queries")
    s.add_argument("db")
    s.add_argument("--project", default="servicepm")
    s.add_argument("--repeat", type=int, default=5)
    s.add_argument("--variant", default="current", choices=VARIANTS)
    s.add_argument("--later", type=float, default=0,
                   help="measure as if DAYS had passed (archived tasks)")
    s = sub.add_parser("contend")
    s.add_argument("--writers", type=int, default=6)
    s.add_argument("--seconds", type=float, default=10)
    s.add_argument("--think-ms", type=float, default=0)
    s.add_argument("--poll-ms", type=float, default=500)
    s.add_argument("--heartbeat", action="store_true")
    s.add_argument("--variant", default="current", choices=VARIANTS)
    s.add_argument("--dir", required=True)
    s.add_argument("--out")
    s = sub.add_parser("claim")
    s.add_argument("--racers", type=int, default=6)
    s.add_argument("--rounds", type=int, default=100)
    s.add_argument("--pattern", default="current",
                   choices=("current", "guarded"))
    s.add_argument("--dir", required=True)
    a = ap.parse_args()
    {"stats": cmd_stats, "scale": cmd_scale, "queries": cmd_queries,
     "contend": cmd_contend, "claim": cmd_claim}[a.cmd](a)


if __name__ == "__main__":
    main()
