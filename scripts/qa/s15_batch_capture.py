"""QA Sprint 15 (qa-s15-cli-security): seed a board and capture the read
outputs of one pm checkout, for comparing an unbatched build with a
batched one (db-batch-task-reads).

Run with the checkout to use as the first argument; it goes first on
``sys.path`` (so the checkout's own ``pmtool`` is imported)::

    python3 scripts/qa/s15_batch_capture.py TREE seed DB FIXTURE N
    python3 scripts/qa/s15_batch_capture.py TREE capture DB OUT.json

``seed``: ``FIXTURE`` is the source of tests/batch_reads_fixture.py (the
db-batch-task-reads merge's own fixture, read from git by
scripts/qa/s15_cli_lib.py); it builds about ``N`` tasks (dependencies,
labels, sub-tasks, relations, runs, comments, squads, sprints, triage),
then this script adds a comment and a label to every third task and a run
to every seventh. ``capture``: every API call and pm read of the fixture
(``API_CALLS``/``CLI_CALLS``, JSON and text) plus ``pm task list
--label``, with the SQL statements each took, as JSON.

Safety: ``DB`` must be a temp file; the real DBs (~/.skillpm/pm.db,
~/.servicepm/pm.db, ~/.claude/pm/pm.db) are refused, and ``PM_DB``/``PM_HOME``/``HOME`` are
set to temp paths before pmtool is imported. The board server is the
checkout's own, in process, on port 0. Standard library only.
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import types

REAL = tuple(os.path.realpath(os.path.expanduser(p)) for p in (
    "~/.skillpm/pm.db", "~/.servicepm/pm.db", "~/.claude/pm/pm.db"))


def _setup(tree, dbfile):
    dbfile = os.path.realpath(dbfile)
    if dbfile in REAL or dbfile.startswith(tuple(
            os.path.dirname(p) + os.sep for p in REAL)):
        raise SystemExit("refusing the real DB: %s" % dbfile)
    home = tempfile.mkdtemp(prefix="qa-s15-batch-home-")
    os.environ.update({"PM_DB": dbfile, "PM_HOME": os.path.join(home, "pm"),
                       "HOME": home, "PM_SECRETS": "file",
                       "PM_INSIGHTS_AUTO": "0",
                       "PM_NO_PLUGINS": "1", "COLUMNS": "100",
                       "TZ": "UTC"})
    for k in ("PM_AGENT", "CLAUDECODE", "ANTIGRAVITY_AGENT",
              "CODEX_THREAD_ID", "PM_PLUGIN_TRUST"):
        os.environ.pop(k, None)
    sys.path.insert(0, os.path.realpath(tree))
    return dbfile


def seed(dbfile, fixture_src, n):
    from pmtool import comments, db, runs
    fx = types.ModuleType("qa_batch_fixture")
    exec(compile(fixture_src, "batch_reads_fixture.py", "exec"), fx.__dict__)
    conn = db.connect(dbfile)
    try:
        with fx.clock() as jump:
            slugs = fx.build(conn, n=n, jump=jump)
            for i, slug in enumerate(slugs):
                if i % 3 == 2:
                    comments.add_comment(conn, "alpha", slug,
                                         "QA note %d on %s" % (i, slug))
                if i % 4 == 1:
                    t = db.get_task(conn, "alpha", slug)
                    labels = sorted(set(t.get("labels") or []) | {"qa15"})
                    db.update_task(conn, "alpha", slug, labels=labels)
                if i % 7 == 6:
                    runs.start_run(conn, "alpha", slug, model="sonnet")
                    if i % 14 == 6:
                        runs.finish_run(conn, "alpha", slug, "ok",
                                        archive=False)
    finally:
        conn.close()
    return len(slugs)


EXTRA_CLI = (("task_list_label_qa15", ["task", "list", "--project", "alpha",
                                       "--label", "qa15"]),
             ("task_list_status", ["task", "list", "--project", "alpha",
                                   "--status", "in_progress"]))


def capture(dbfile, fixture_src):
    from pmtool import cli, db, server
    fx = types.ModuleType("qa_batch_fixture")
    exec(compile(fixture_src, "batch_reads_fixture.py", "exec"), fx.__dict__)
    seen = []
    real = db.connect

    def connect(path=None):
        conn = real(path)
        conn.set_trace_callback(seen.append)
        return conn
    db.connect = connect
    out, stmts = {}, {}
    # warm: migrations run once, on this copy, before anything is captured
    c0 = real(dbfile)
    c0.close()
    srv = server.BoardServer("127.0.0.1", 0, db_path=dbfile)
    srv.quiet = True
    th = threading.Thread(target=srv.serve_forever, args=(0.05,),
                          daemon=True)
    th.start()
    import http.client
    try:
        for name, path in fx.API_CALLS:
            best = None
            for _ in range(2):      # the fewer statements: a cache may miss
                del seen[:]
                c = http.client.HTTPConnection("127.0.0.1", srv.port,
                                               timeout=60)
                c.request("GET", path,
                          headers={"Host": "127.0.0.1:%d" % srv.port})
                r = c.getresponse()
                body = "%d\n%s" % (r.status, r.read().decode("utf-8"))
                c.close()
                if best is None or len(seen) < best:
                    best = len(seen)
            out[name + ".json"] = body
            stmts[name] = best
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(5)
    for name, argv in tuple(fx.CLI_CALLS) + EXTRA_CLI:
        for fmt in ("json", "text"):
            buf, err = io.StringIO(), io.StringIO()
            del seen[:]
            with contextlib.redirect_stdout(buf), \
                    contextlib.redirect_stderr(err):
                rc = cli.main((["--json"] if fmt == "json" else [])
                              + argv + ["--no-plugins"])
            out["%s.%s" % (name, fmt)] = "rc=%s\n%s" % (rc, buf.getvalue())
            stmts["pm " + name + "." + fmt] = len(seen)
    db.connect = real
    conn = real(dbfile)
    sql = []
    conn.set_trace_callback(sql.append)
    tasks = db.list_tasks(conn, "alpha")
    conn.close()
    stmts["db.list_tasks"] = len(sql)
    return {"outputs": out, "statements": stmts, "tasks": len(tasks)}


def main(argv):
    tree, mode, dbfile = argv[:3]
    dbfile = _setup(tree, dbfile)
    if mode == "seed":
        with open(argv[3], encoding="utf-8") as f:
            src = f.read()
        n = seed(dbfile, src, int(argv[4]))
        print(json.dumps({"seeded": n}))
        return 0
    if mode == "capture":
        with open(argv[4] if len(argv) > 4 else argv[3] + ".fixture",
                  encoding="utf-8") as f:
            src = f.read()
        res = capture(dbfile, src)
        with open(argv[3], "w", encoding="utf-8") as f:
            json.dump(res, f, sort_keys=True)
        print(json.dumps({"captured": len(res["outputs"]),
                          "tasks": res["tasks"]}))
        return 0
    raise SystemExit("usage: TREE seed DB FIXTURE N | TREE capture DB OUT "
                     "FIXTURE")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
