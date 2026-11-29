#!/usr/bin/env python3
"""Board read latencies on a synthetic board (tech-stack spike; throwaway).

    bench_serve.py build OUTDIR [N] [E]   OUTDIR/demo.db (scripts/demo_story.py)
                                          and OUTDIR/big.db: board_shots.seed
                                          with N tasks (5000), events padded to
                                          E (50000) with copies of its own
    bench_serve.py time DB PROJECT [N]    N GETs per board read (default 5) on
                                          an in-process BoardServer: median,
                                          min, max wall ms, server CPU ms per
                                          request, size, SQL statements;
                                          /api/stats twice: "cold" (its cache
                                          emptied first) and warm
    bench_serve.py compare DB PROJECT     stats.stats against the reads it
                                          replaced (tests/stats_reference.py)
                                          for every sprint scope: identical?

Every command refuses to run without a temp HOME, PM_HOME and PM_DB, and
on a database in a real pm home (bench_guard.py, pmtool/install_guard.py).
The load average is printed with every set of numbers. Standard library.
"""

import http.client
import json
import os
import random
import statistics as st
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bench_guard  # noqa: E402  (puts the checkout first on sys.path)

ROOT = str(bench_guard.ROOT)
sys.path[1:1] = [os.path.join(ROOT, "scripts"), os.path.join(ROOT, "tests")]


def load():
    return [round(x, 1) for x in os.getloadavg()]


def build(out, n=5000, e=50000):
    from pmtool import db
    import board_shots
    import demo_story
    os.makedirs(out, exist_ok=True)
    t = time.time()
    c = db.connect(os.path.join(out, "demo.db"))
    demo_story.seed_story(c)
    c.commit()
    c.close()
    print("demo.db", round(time.time() - t, 1), "s")
    t = time.time()
    c = db.connect(os.path.join(out, "big.db"))
    p = board_shots.seed(c, n_tasks=n)
    c.commit()
    rows = c.execute("SELECT project, task_id, kind, data FROM events"
                     ).fetchall()
    have = len(rows)
    random.seed(1)
    ts = db.now()
    c.executemany(
        "INSERT INTO events(ts, project, task_id, kind, data) VALUES"
        " (?, ?, ?, ?, ?)",
        [(ts,) + tuple(random.choice(rows)) for _ in range(max(0, e - have))])
    c.commit()
    for tbl in ("tasks", "events"):
        print(tbl, c.execute("SELECT count(*) FROM %s" % tbl).fetchone()[0])
    print("big.db", round(time.time() - t, 1), "s; project", p)
    c.close()


def time_reads(dbp, proj, n=5):
    from pmtool import db, server
    count = [0]
    orig = db.connect

    def connect(*a, **k):
        c = orig(*a, **k)
        c.set_trace_callback(lambda s: count.__setitem__(0, count[0] + 1))
        return c
    db.connect = connect
    srv = server.BoardServer("127.0.0.1", 0, db_path=dbp)
    srv.quiet = True
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def get(p):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
        c.request("GET", p)
        r = c.getresponse()
        b = r.read()
        c.close()
        return r.status, len(b)

    def cold():
        srv.__dict__.pop("_stats_cache", None)
    paths = [("/api/tasks?project=%s&archived=0&sig=1" % proj, None),
             ("/api/tasks?project=%s" % proj, None),
             ("/api/stats?project=%s&sprint=all (cold)" % proj, cold),
             ("/api/stats?project=%s&sprint=all" % proj, None),
             ("/api/stats?project=%s (cold)" % proj, cold),
             ("/api/stats?project=%s" % proj, None),
             ("/api/squads?project=%s" % proj, None),
             ("/api/sprints?project=%s" % proj, None)]
    print("load", load(), "db", os.path.basename(dbp))
    for label, before in paths:
        p = label.split(" ")[0]
        get(p)
        ws, cpus = [], []
        for _ in range(n):
            if before:
                before()
            count[0] = 0
            c0 = time.process_time()
            t = time.perf_counter()
            s, size = get(p)
            ws.append((time.perf_counter() - t) * 1000)
            # The server runs in this process: its CPU (and the client's,
            # which is small) is this process's.
            cpus.append((time.process_time() - c0) * 1000)
        ws.sort()
        print("%-52s %d %8.1f KB  wall med %7.1f min %7.1f max %7.1f  cpu"
              " med %7.1f ms  stmts %d  load %s"
              % (label[:52], s, size / 1024, st.median(ws), ws[0], ws[-1],
                 st.median(cpus), count[0], load()[0]))
    srv.shutdown()
    srv.server_close()


def compare(dbp, proj):
    from pmtool import db, stats
    import stats_reference
    conn = db.connect(dbp)
    sprints = [s["name"] for s in db.list_sprints(conn, proj)]
    ok = True
    print("load", load())
    for sel in ["*", None] + sprints:
        c0 = time.process_time()
        old = stats_reference.old_stats(conn, proj, sel)
        c1 = time.process_time()
        new = stats.stats(conn, proj, sel)
        c2 = time.process_time()
        same = (json.dumps(old, sort_keys=True)
                == json.dumps(new, sort_keys=True))
        ok = ok and same
        print("%-24s %s  %5d tasks  old cpu %7.1f ms  new cpu %7.1f ms"
              % (sel, "identical" if same else "DIFFERENT",
                 len(new["tasks"]), (c1 - c0) * 1000, (c2 - c1) * 1000))
    conn.close()
    print("load", load())
    return 0 if ok else 1


def main(argv):
    if len(argv) < 3 or argv[1] not in ("build", "time", "compare"):
        sys.exit(__doc__)
    cmd, args = argv[1], argv[2:]
    if cmd == "build":
        out = os.path.abspath(args[0])
        bench_guard.check([os.path.join(out, "demo.db"),
                           os.path.join(out, "big.db")])
        build(out, *[int(a) for a in args[1:3]])
        return 0
    dbp = os.path.abspath(args[0])
    bench_guard.check([dbp])
    if cmd == "time":
        time_reads(dbp, args[1], int(args[2]) if len(args) > 2 else 5)
        return 0
    return compare(dbp, args[1])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
