"""pm project rename: a rich sample project renamed, found under the new id
everywhere (DB, pm home folders, git worktrees, project detection) and
nowhere under the old one; dry run, refusals, round trip and a failure in
the filesystem phase."""

import fcntl
import json
import os
import sqlite3
import subprocess
import threading
import http.client
from unittest import mock

from pmtool import (cli, comments, db, inbox, prefs, project_rename as pr,
                    requests_store, runs, sprint_updates, squads, views)
from pmtool import squad_runtime as sr
from tests.test_cli import CLITestCase, commit, git


def dump(path):
    """Every row of every table, as sorted tuples (``events.data`` parsed)."""
    conn = sqlite3.connect(path)
    out = {}
    for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type ="
                             " 'table' ORDER BY name"):
        rows = conn.execute('SELECT * FROM "%s"' % t).fetchall()
        out[t] = sorted(repr(r) for r in rows)
    conn.close()
    return out


def tree(root):
    out = []
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        for n in files:
            p = os.path.join(base, n)
            with open(p, "rb") as f:
                out.append((os.path.relpath(p, root), f.read()))
    return sorted(out)


class RenameTestCase(CLITestCase):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp, "home")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.home)
        env = mock.patch.dict(os.environ, {"HOME": self.home,
                                           "PM_HOME": self.state})
        env.start()
        self.addCleanup(env.stop)
        self.repo = self.make_repo("demo")
        self.wt_root = os.path.join(self.home, "projects", ".pm-worktrees")
        self.dbdir = os.path.dirname(self.dbfile)

    def in_repo(self, *argv):
        """Run pm from inside the repo with no -p (detection only)."""
        os.chdir(self.repo)
        try:
            return self.ok(*argv)
        finally:
            os.chdir(self.plain)

    def build(self):
        """The rich sample project ``demo`` plus an unrelated ``other``."""
        G = ["-p", "demo"]
        conn = db.connect()
        self.addCleanup(conn.close)
        db.upsert_project(conn, "demo", goal="sample", base="main")
        db.upsert_project(conn, "other")
        db.add_task(conn, "other", "keep", "Unrelated task")
        db.add_sprint(conn, "demo", "S1", goal="first")
        db.add_sprint(conn, "demo", "S2")
        db.start_sprint(conn, "demo", "S1")
        for slug, deps in (("api", []), ("ui", ["api"]), ("docs", ["api", "ui"]),
                           ("gone", ["api"])):
            db.add_task(conn, "demo", slug, "Task " + slug.upper(),
                        depends_on=deps, sprint="S1", labels=["core"])
        sprint_updates.add_sprint_update(conn, "demo", "S1", "on-track", "ok")
        self.ok(*G, "sprint", "close", "S1", "--carry-to", "S2")
        db.start_sprint(conn, "demo", "S2")
        squads.add_squad(conn, "demo", "core", goal="core", scope=["src/**"])
        squads.assign(conn, "demo", "docs", "core")
        comments.add_comment(conn, "demo", "api", "Looks fine", author="pm")
        v = views.add_view(conn, "demo", "Mine", {"owner": ["you"]})
        views.add_favourite(conn, "demo", "task", "api")
        views.add_favourite(conn, "demo", "view", str(v["id"]))
        inbox.mark_read(conn, "demo", "task:ui:review")
        inbox.set_last_seen(conn, "demo")
        prefs.set_pref(conn, "project", "board.density", "compact",
                       project="demo")
        req = requests_store.add_request(conn, "demo", "Please add docs")
        requests_store.add_message(conn, "demo", req["id"], "More detail")
        requests_store.update_request(conn, "demo", req["id"],
                                      task_slugs=["docs"], status="planned")
        if "parent" in db._task_dict(conn, conn.execute(
                "SELECT * FROM tasks LIMIT 1").fetchone()):
            conn.execute("UPDATE tasks SET parent = 'demo--api' WHERE id ="
                         " 'demo--docs'")
            conn.commit()
        # Runs: one finished (with an archived transcript), none open.
        runs.start_run(conn, "demo", "api", model="opus")
        arch = os.path.join(self.dbdir, "transcripts", "demo", "api-run1.jsonl")
        os.makedirs(os.path.dirname(arch))
        with open(arch, "w") as f:
            f.write(json.dumps({"type": "pm-transcript", "v": 1,
                                "project": "demo", "slug": "api", "run": 1},
                               sort_keys=True)
                    + "\n" + json.dumps({"type": "pm-item", "item": {}})
                    + "\n")
        db.log_event(conn, "demo", "run_transcript", "demo--api",
                     {"run": 1, "archive": arch})
        runs.finish_run(conn, "demo", "api", "ok", archive=False)
        # pm home state that names folders that move.
        sq = os.path.join(self.state, "squads", "demo")
        os.makedirs(sq)
        sr.write_json(os.path.join(sq, "core.json"), {
            "log": os.path.join(sq, "core-1.jsonl"),
            "prompt": "You lead squad core of demo"})
        with open(os.path.join(sq, "core-1.jsonl"), "w") as f:
            f.write('{"type": "system"}\n')
        rq = os.path.join(self.state, "requests", "demo")
        os.makedirs(rq)
        sr.write_json(os.path.join(rq, "%d.json" % req["id"]), {
            "session": "s1", "runs": [{"log": os.path.join(rq, "1-x.jsonl"),
                                       "session": "s1", "done": True,
                                       "cwd": self.repo}]})
        db.log_event(conn, "demo", "squad_launch", None,
                     {"squad": "core", "cwd": self.repo,
                      "log": os.path.join(sq, "core-1.jsonl")})
        # The old per-project lock, per-branch locks (base and a squad's),
        # and another project's lock, which stays.
        for name in ("merge-demo.lock", "merge-demo-main.lock",
                     "merge-demo-squad%2Fcore.lock", "merge-other-main.lock"):
            with open(os.path.join(self.dbdir, name), "w") as f:
                f.write("")
        # Two real git worktrees, as pm workers make them.
        root = os.path.join(self.wt_root, "demo")
        self.wts = {}
        for slug in ("ui", "docs"):
            path = os.path.join(root, slug)
            git(self.repo, "worktree", "add", "-q", "-b", "pm/" + slug, path)
            commit(path, slug + ".txt", slug + "\n", "work on " + slug)
            self.wts[slug] = path
            db.update_task(conn, "demo", slug, status="in_progress",
                           branch="pm/" + slug)
        wd = os.path.join(self.state, "workers", "demo")
        os.makedirs(wd)
        sr.write_json(os.path.join(wd, "ui.json"), {
            "status": "exited", "pid": None, "worktree": self.wts["ui"],
            "transcript": os.path.join(wd, "ui", "run-1", "out.jsonl")})
        db.delete_task(conn, "demo", "gone")
        db.log_event(conn, "demo", "gc", None, {"root": root, "removed": []})
        return conn


class RenameTest(RenameTestCase):
    def rename(self, old, new, *extra):
        os.chdir(self.repo)
        try:
            return self.j("project", "rename", old, new, *extra)
        finally:
            os.chdir(self.plain)

    def assert_nothing_old(self, old, new):
        conn = sqlite3.connect(self.dbfile)
        schema = pr.schema_plan(conn)
        for t, spec in schema.items():
            for c, kind in spec.items():
                if kind == pr.PROJECT:
                    n = conn.execute('SELECT COUNT(*) FROM "%s" WHERE "%s" = ?'
                                     % (t, c), (old,)).fetchone()[0]
                    self.assertEqual(n, 0, "%s.%s" % (t, c))
                if kind == pr.TASK:
                    n = conn.execute('SELECT COUNT(*) FROM "%s" WHERE "%s"'
                                     " LIKE ?" % (t, c),
                                     (old + "--%",)).fetchone()[0]
                    self.assertEqual(n, 0, "%s.%s" % (t, c))
        for (raw,) in conn.execute("SELECT data FROM events WHERE kind <> ?",
                                   (pr.EVENT,)):
            self.assertNotIn('"%s--' % old, raw)
            self.assertNotIn('"project": "%s"' % old, raw)
            for part in ("/state/squads/%s" % old, "/state/workers/%s" % old,
                         "/state/requests/%s" % old,
                         "/transcripts/%s/" % old, ".pm-worktrees/%s" % old):
                self.assertNotIn(part, raw)
        conn.close()

    def test_rename_moves_everything_and_commands_work_from_the_repo(self):
        conn = self.build()
        other_before = conn.execute(
            "SELECT * FROM tasks WHERE project = 'other'").fetchall()
        self.assertEqual(self.in_repo("--json", "project", "show") and
                         json.loads(self.in_repo("--json", "project",
                                                 "show"))["name"], "demo")
        r = self.rename("demo", "svc")
        self.assertTrue(r["ok"], r["steps"])
        self.assertTrue(os.path.isfile(r["backup"]))
        self.assertEqual(os.path.dirname(r["backup"]),
                         os.path.join(self.dbdir, "backups"))
        self.assertIn("pm-before-rename-demo-to-svc-", r["backup"])
        old = sqlite3.connect(r["backup"])
        self.assertEqual(old.execute("SELECT COUNT(*) FROM tasks WHERE"
                                     " project = 'demo'").fetchone()[0], 3)
        old.close()
        self.assertEqual(r["tables"]["tasks.id"], 3)
        self.assertEqual(r["tables"]["task_deps.dep_id"], 3)
        self.assert_nothing_old("demo", "svc")
        conn = db.connect()
        self.addCleanup(conn.close)
        self.assertIsNone(db.get_project(conn, "demo"))
        self.assertEqual(db.get_project(conn, "svc")["goal"], "sample")
        docs = db.get_task(conn, "svc", "docs")
        self.assertEqual(docs["id"], "svc--docs")
        self.assertEqual(docs["depends_on"], ["api", "ui"])
        self.assertEqual(docs["squad"], "core")
        self.assertEqual(docs["labels"], ["core"])
        self.assertEqual(docs["branch"], "pm/docs")  # branches unchanged
        self.assertEqual(comments.list_comments(conn, "svc", "api")[0]["body"],
                         "Looks fine")
        self.assertEqual(len(views.list_favourites(conn, "svc")), 2)
        self.assertIn("task:ui:review", inbox.inbox_state(conn, "svc")["items"])
        self.assertEqual(prefs.get_pref(conn, "board.density", project="svc"),
                         "compact")
        self.assertEqual(sprint_updates.list_sprint_updates(conn, "svc")[0]
                         ["sprint"], "S1")
        self.assertEqual(requests_store.list_requests(conn, "svc")[0]
                         ["task_slugs"], ["docs"])
        self.assertEqual([s["status"] for s in db.list_sprints(conn, "svc")],
                         ["closed", "active"])
        self.assertEqual(conn.execute("SELECT * FROM tasks WHERE project ="
                                      " 'other'").fetchall(), other_before)
        ev = db.list_events(conn, "svc", limit=1)[0]
        self.assertEqual(ev["kind"], "project_rename")
        self.assertEqual((ev["data"]["from"], ev["data"]["to"]), ("demo", "svc"))
        gc_ev = [e for e in db.list_events(conn, "svc", limit=None)
                 if e["kind"] == "gc"][0]
        self.assertEqual(gc_ev["data"]["root"],
                         os.path.join(self.wt_root, "svc"))
        # pm home folders moved, with the paths inside their state files.
        for kind in ("squads", "workers", "requests"):
            self.assertFalse(os.path.exists(os.path.join(self.state, kind,
                                                         "demo")))
            self.assertTrue(os.path.isdir(os.path.join(self.state, kind,
                                                       "svc")))
        with open(os.path.join(self.state, "squads", "svc", "core.json")) as f:
            st = json.load(f)
        self.assertEqual(st["log"], os.path.join(self.state, "squads", "svc",
                                                 "core-1.jsonl"))
        self.assertEqual(st["prompt"], "You lead squad core of demo")  # text
        with open(os.path.join(self.state, "workers", "svc", "ui.json")) as f:
            self.assertEqual(json.load(f)["worktree"],
                             os.path.join(self.wt_root, "svc", "ui"))
        arch = os.path.join(self.dbdir, "transcripts", "svc", "api-run1.jsonl")
        with open(arch) as f:
            self.assertEqual(json.loads(f.readline())["project"], "svc")
        for name in ("merge-svc.lock", "merge-svc-main.lock",
                     "merge-svc-squad%2Fcore.lock", "merge-other-main.lock"):
            self.assertTrue(os.path.exists(os.path.join(self.dbdir, name)),
                            name)
        self.assertFalse([n for n in os.listdir(self.dbdir)
                          if n.startswith("merge-demo")])
        # Worktrees moved with git, old root gone.
        out = git(self.repo, "worktree", "list", "--porcelain")
        for slug in ("ui", "docs"):
            self.assertIn("worktree " + os.path.join(self.wt_root, "svc", slug),
                          out)
        self.assertFalse(os.path.exists(os.path.join(self.wt_root, "demo")))
        self.assertEqual(git(os.path.join(self.wt_root, "svc", "ui"),
                             "status", "--porcelain"), "")
        # Detection: inside the repo and inside a worktree, no -p.
        self.assertEqual(git(self.repo, "config", "pm.project"), "svc")
        self.assertEqual(cli.detect_project(self.repo), "svc")
        self.assertEqual(cli.detect_project(os.path.join(self.wt_root, "svc",
                                                         "docs")), "svc")
        # Every command works under the new id from inside the repo.
        self.assertIn("svc", self.in_repo("status"))
        nxt = json.loads(self.in_repo("--json", "next"))
        self.assertEqual(nxt["project"], "svc")
        self.assertEqual(json.loads(self.in_repo("--json", "stats"))
                         ["project"], "svc")
        self.assertEqual([s["name"] for s in json.loads(self.in_repo(
            "--json", "squad", "ps"))["squads"]], ["core"])
        self.assertEqual(len(json.loads(self.in_repo(
            "--json", "request", "list"))["requests"]), 1)
        self.assertEqual(len(json.loads(self.in_repo(
            "--json", "run", "list", "api"))["runs"]), 1)
        g = json.loads(self.in_repo("--json", "gc"))
        self.assertEqual(g["root"], os.path.realpath(os.path.join(
            self.wt_root, "svc")))
        self.in_repo("task", "move", "ui", "review")
        rv = json.loads(self.in_repo("--json", "review", "ui", "--no-tests"))
        self.assertEqual((rv["project"], rv["slug"]), ("svc", "ui"))
        m = json.loads(self.in_repo("--json", "merge", "ui", "--no-tests",
                                    "--no-serve"))
        self.assertEqual(m["slug"], "ui")
        self.assertEqual(db.get_task(conn, "svc", "ui")["status"], "done")

    def test_dry_run_changes_nothing(self):
        self.build().close()
        before = (dump(self.dbfile), tree(self.state), tree(self.wt_root),
                  git(self.repo, "worktree", "list"))
        os.chdir(self.repo)
        try:
            text = self.ok("project", "rename", "demo", "svc", "--dry-run")
            p = self.j("project", "rename", "demo", "svc", "--dry-run")
        finally:
            os.chdir(self.plain)
        after = (dump(self.dbfile), tree(self.state), tree(self.wt_root),
                 git(self.repo, "worktree", "list"))
        self.assertEqual(before, after)
        self.assertIn("Nothing was changed", text)
        self.assertIn("git config pm.project svc", text)
        self.assertEqual(p["tables"]["tasks.id"], 3)
        self.assertEqual(sorted(os.path.basename(w["to"])
                                for w in p["worktrees"]), ["docs", "ui"])
        self.assertEqual(p["mapping"]["action"], "set")
        self.assertGreater(p["event_data"], 0)
        self.assertEqual(p["blockers"], [])
        self.assertFalse(os.path.exists(os.path.join(self.dbdir, "backups")))

    def test_round_trip_restores_everything(self):
        self.build().close()
        db_before = dump(self.dbfile)
        files_before = tree(self.state), tree(self.dbdir + "/transcripts")
        wts_before = git(self.repo, "worktree", "list", "--porcelain")
        self.assertTrue(self.rename("demo", "svc")["ok"])
        r = self.rename("svc", "demo")
        self.assertTrue(r["ok"], r["steps"])
        self.assertEqual(r["mapping"]["action"], "unset")
        conn = sqlite3.connect(self.dbfile)
        conn.execute("DELETE FROM events WHERE kind = 'project_rename'")
        conn.commit()
        conn.close()
        after = dump(self.dbfile)
        after["sqlite_sequence"] = db_before["sqlite_sequence"]
        self.assertEqual(after, db_before)
        self.assertEqual((tree(self.state), tree(self.dbdir + "/transcripts")),
                         files_before)
        self.assertEqual(git(self.repo, "worktree", "list", "--porcelain"),
                         wts_before)
        self.assertEqual(subprocess.run(
            ["git", "-C", self.repo, "config", "--get", "pm.project"],
            capture_output=True).returncode, 1)
        self.assertEqual(cli.detect_project(self.repo), "demo")

    def test_refusals(self):
        conn = self.build()
        _, err = self.pm_fail("project", "rename", "demo", "other")
        self.assertIn("already exists", err)
        _, err = self.pm_fail("project", "rename", "demo", "Bad Name")
        self.assertIn("invalid project name", err)
        _, err = self.pm_fail("project", "rename", "demo", "a--b")
        self.assertIn("invalid project name", err)
        _, err = self.pm_fail("project", "rename", "nope", "svc")
        self.assertIn("unknown project", err)
        runs.start_run(conn, "demo", "ui")
        _, err = self.pm_fail("project", "rename", "demo", "svc")
        self.assertIn("open worker run", err)
        self.assertIn("--force", err)
        runs.finish_run(conn, "demo", "ui", "ok", archive=False)
        with mock.patch.object(squads, "lead_running", return_value=True):
            _, err = self.pm_fail("project", "rename", "demo", "svc")
        self.assertIn("the lead of squad core is running", err)
        lock = os.path.join(self.dbdir, "merge-demo.lock")
        with open(lock, "a+") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            with mock.patch.object(pr, "_lock_held", return_value=True):
                _, err = self.pm_fail("project", "rename", "demo", "svc")
            self.assertIn("merge lock", err)
        # A merge into one squad's branch holds that branch's lock.
        lock = os.path.join(self.dbdir, "merge-demo-squad%2Fcore.lock")
        with open(lock, "a+") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            _, err = self.pm_fail("project", "rename", "demo", "svc")
            self.assertIn("merge lock (%s)" % lock, err)
        self.assertIsNotNone(db.get_project(conn, "demo"))
        self.assertFalse(os.path.exists(os.path.join(self.dbdir, "backups")))
        # A target folder in the way: refused before anything changes.
        os.makedirs(os.path.join(self.state, "workers", "svc", "x"))
        _, err = self.pm_fail("project", "rename", "demo", "svc")
        self.assertIn("already exists; move it away", err)
        os.rmdir(os.path.join(self.state, "workers", "svc", "x"))
        # --force goes past the live-process checks.
        runs.start_run(conn, "demo", "ui")
        r = self.rename("demo", "svc", "--force")
        self.assertTrue(r["forced"])
        self.assertTrue(r["ok"])

    def test_failure_in_the_file_phase_is_reported(self):
        self.build().close()
        real = pr._move

        def flaky(src, dst):
            if os.sep + "workers" + os.sep in src:
                raise OSError("disk on fire")
            return real(src, dst)
        os.chdir(self.repo)
        try:
            with mock.patch.object(pr, "_move", flaky):
                rc, out, err = self.run_pm("project", "rename", "demo", "svc")
        finally:
            os.chdir(self.plain)
        self.assertEqual(rc, 1, err)
        self.assertIn("A file step failed", out)
        self.assertIn("disk on fire", out)
        self.assertIn("To finish", out)
        self.assertIn("mv %s" % os.path.join(self.state, "workers", "demo"),
                      out)
        self.assertIn("To undo instead", out)
        conn = db.connect()
        self.addCleanup(conn.close)
        self.assertIsNotNone(db.get_project(conn, "svc"))  # DB part done
        journals = [n for n in os.listdir(os.path.join(self.dbdir, "backups"))
                    if n.endswith(".json")]
        with open(os.path.join(self.dbdir, "backups", journals[0])) as f:
            steps = json.load(f)["steps"]
        status = [(s["kind"], s["status"]) for s in steps]
        self.assertEqual(status[0], ("folder", "done"))  # squads
        self.assertEqual(status[1], ("folder", "failed"))  # workers
        self.assertTrue(all(st == "not done" for _, st in status[2:]))
        self.assertTrue(os.path.isdir(os.path.join(self.state, "squads",
                                                   "svc")))
        self.assertTrue(os.path.isdir(os.path.join(self.state, "workers",
                                                   "demo")))
        ev = db.list_events(conn, "svc", limit=1)[0]
        self.assertEqual(ev["kind"], "project_rename")
        self.assertFalse(ev["data"]["ok"])

    def test_db_only_leaves_files(self):
        self.build().close()
        files = tree(self.state)
        r = self.rename("demo", "svc", "--db-only")
        self.assertEqual(r["steps"], [])
        self.assertEqual(tree(self.state), files)
        self.assertTrue(os.path.isdir(os.path.join(self.wt_root, "demo", "ui")))


class SchemaCoverageTest(RenameTestCase):
    def test_every_project_or_task_column_is_covered(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        schema = pr.schema_plan(conn)  # raises on anything unknown
        self.assertEqual(schema["triage"], {"project": pr.PROJECT,  # v9
                                            "from_task": pr.TASK,
                                            "task_id": pr.TASK})
        self.assertEqual(schema["milestones"], {"project": pr.PROJECT})  # v11
        self.assertEqual(schema["sprints"], {"project": pr.PROJECT,
                                             "milestone_id": pr.KEEP})
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")]
        for t in tables:
            cols = [r[1] for r in conn.execute('PRAGMA table_info("%s")' % t)]
            fks = {r[3]: r[2] for r in conn.execute(
                'PRAGMA foreign_key_list("%s")' % t)}
            for c in cols:
                if c == "project" or fks.get(c) in ("tasks", "projects"):
                    with self.subTest(table=t, column=c):
                        self.assertIn(schema[t].get(c), (pr.PROJECT, pr.TASK))
                elif c.endswith("_id"):
                    with self.subTest(table=t, column=c):
                        self.assertIn(c, schema[t])

    def test_an_unknown_table_makes_it_refuse(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        db.upsert_project(conn, "demo")
        conn.execute("CREATE TABLE widgets (project TEXT, name TEXT)")
        conn.execute("ALTER TABLE views ADD COLUMN owner_id TEXT")
        conn.commit()
        _, err = self.pm_fail("project", "rename", "demo", "svc")
        self.assertIn("table widgets", err)
        self.assertIn("column views.owner_id", err)
        self.assertIsNotNone(db.get_project(conn, "demo"))

    def test_a_failed_check_rolls_back(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        db.upsert_project(conn, "demo")
        db.add_task(conn, "demo", "a", "A")
        before = dump(self.dbfile)
        with mock.patch.object(pr, "_verify", side_effect=cli.PMError("no")):
            with self.assertRaises(cli.PMError):
                db.rename_project(conn, "demo", "svc")
        self.assertEqual(dump(self.dbfile), before)


class BoardFollowsRenameTest(RenameTestCase):
    def test_api_tells_an_open_page_where_the_project_went(self):
        from pmtool import server
        conn = db.connect()
        self.addCleanup(conn.close)
        db.upsert_project(conn, "demo")
        db.add_task(conn, "demo", "a", "A")
        latest = db.latest_event_id(conn, "demo")
        self.ok("project", "rename", "demo", "svc", "--db-only")
        srv = server.BoardServer("127.0.0.1", 0)
        srv.quiet = True
        t = threading.Thread(target=srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()

        def stop():
            srv.shutdown()
            srv.server_close()
            t.join(5)
        self.addCleanup(stop)

        def get(path):
            c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
            c.request("GET", path)
            r = c.getresponse()
            body = json.loads(r.read() or b"null")
            c.close()
            return r.status, body
        status, _ = get("/api/tasks?project=demo")
        self.assertEqual(status, 404)
        status, body = get("/api/projects")
        self.assertEqual(body["renamed"], {"demo": "svc"})
        status, body = get("/api/events?project=demo&since=%d" % latest)
        self.assertEqual((status, body["renamed_to"]), (200, "svc"))
        status, body = get("/api/events?project=nope&since=0")
        self.assertNotIn("renamed_to", body)
        status, body = get("/api/tasks?project=svc")
        self.assertEqual([x["id"] for x in body["tasks"]], ["svc--a"])

    def test_renamed_map_follows_chains_and_round_trips(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        db.upsert_project(conn, "a1")
        db.rename_project(conn, "a1", "b1")
        db.log_event(conn, "b1", pr.EVENT, None, {"from": "a1", "to": "b1"})
        db.rename_project(conn, "b1", "c1")
        db.log_event(conn, "c1", pr.EVENT, None, {"from": "b1", "to": "c1"})
        self.assertEqual(pr.renamed_map(conn), {"a1": "c1", "b1": "c1"})
        db.rename_project(conn, "c1", "a1")
        db.log_event(conn, "a1", pr.EVENT, None, {"from": "c1", "to": "a1"})
        self.assertEqual(pr.renamed_map(conn), {"b1": "a1", "c1": "a1"})


class BoardModuleTest(RenameTestCase):
    def test_the_page_follows_a_rename(self):
        from tests import board_files
        mod, order, text = board_files.features()["project-rename"]
        self.assertEqual(mod, "project-rename.js")
        self.assertIn("projectRenamed: projectRenamed", text)
        src = board_files.read("project-rename.js")
        self.assertIn('eventKind("project_rename"', src)
        poll = board_files.read("poll.js")
        self.assertIn("data.renamed_to", poll)
        self.assertIn("ui.projectRenamed(want, moved)", poll)


if __name__ == "__main__":
    import unittest
    unittest.main()
