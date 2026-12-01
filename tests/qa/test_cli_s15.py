"""QA Sprints 15 and 17, CLI (qa-s15-cli-security) on main:

1. Launch claims and atomic writes (db-atomic-writes, leftovers-s15-c-2,
   leftovers-s17-tests: kb double-launch-race): 6 racing ``bin/pm``
   processes per round under CPU load for ``pm squad launch``/``resume``,
   ``pm worker launch`` (the QA fake runner, never a model), ``pm run
   start``, ``pm run finish``, ``pm pm claim`` and ``pm request close``:
   exactly one winner, losers exit 2 (``pm pm claim``: 1, its documented
   "not the PM") and log nothing (kb conv-log-after-checks); stale claims
   (a dead pid, 120 s, another host, a future or broken value) are
   replaced, fresh ones refuse; launch claims stay hidden from agents
   (``pm prefs``) and from ``GET /api/prefs`` (leftovers-s17-2 item 4).
2. Batched reads (db-batch-task-reads): the merge's own fixture grown to
   240 tasks (deps, labels, sub-tasks, relations, runs, comments,
   triage) is seeded with the commit before the merge; every board API
   call and ``pm status``/``next``/``task list``/``task show`` (JSON and
   text) is byte-identical between that commit and the merge, and main
   only adds keys/lines; statements per call on main are counted and do
   not grow with the tasks.
3. The lazy CLI parser (leftovers-s15-c-7) and the CLI index
   (leftovers-s17-4 item 2): ``-h`` of every (nested) command and every
   usage error (missing arguments, bad choices, unknown flags, wrong
   types, unknown commands, odd global options before the command) equal
   a full parser build, in process and through ``bin/pm``; a plugin whose
   configure hook sets a parser attribute; the index equals a fresh
   build and a changed module is imported.
4. Usage-error masking by position (mask-gaps-s14,
   qa-bug-usage-error-echoes-split-or-dash-value): generated values
   masked; ordinary values (``pm task list --sprint "Sprint 15"``) kept.

Open bugs are expected failures naming their slug (``BUG_*``). Every
``pm`` runs with a temp ``PM_DB``, ``PM_HOME`` and ``HOME``
(``scripts/qa/s15_cli_lib.World15``), no host marker unless a test sets
one, fake runners only. CPU load is bounded (``CpuLoad``) and killed.

Run: python3 -m unittest discover -s tests/qa -t . -p test_cli_s15.py
Report: docs/qa/sprint-15/cli-security.md.
"""

import json
import os
import shutil
import socket
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
for _p in (ROOT, os.path.join(ROOT, "scripts", "qa")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import s15_cli_lib as lib  # noqa: E402
import s14_hosts_lib as s14  # noqa: E402

BUG_OVERMASK_USAGE = "qa-bug-usage-error-masks-ordinary-values"

N = 6          # racers per round


def xfail(bug):
    def deco(f):
        f = unittest.expectedFailure(f)
        f.__doc__ = (f.__doc__ or "") + " [bug %s]" % bug
        return f
    return deco


_ENV = None
_TMP = None


def setUpModule():
    # In-process parsing (point 3, 4) reads PM_DB/PM_HOME: temp ones.
    global _ENV, _TMP
    _ENV = dict(os.environ)
    _TMP = tempfile.mkdtemp(prefix="qa-s15-cli-inproc-")
    os.environ.update({"PM_DB": os.path.join(_TMP, "pm.db"),
                       "PM_HOME": os.path.join(_TMP, "home"),
                       "HOME": os.path.join(_TMP, "userhome"),
                       "PM_SECRETS": "file", "COLUMNS": "100"})
    for k in s14.MARKERS + ("PM_PLUGIN_TRUST",):
        os.environ.pop(k, None)
    lib.refuse_real(os.environ["PM_DB"])


def tearDownModule():
    os.environ.clear()
    os.environ.update(_ENV)
    shutil.rmtree(_TMP, True)


# ------------------------------------------------------------ 1. claims

class _World(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = lib.World15()
        try:
            cls.w.make_repo()
            cls.w.pm("project", "set", "--base", "main", "--test-cmd", "true",
                     agent=False)
        except BaseException:
            cls.w.cleanup()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.w.cleanup()

    def one_winner(self, res, loser_rc=2, texts=lib.LOSER_TEXTS):
        rcs = sorted(r[0] for r in res)
        self.assertEqual(rcs, [0] + [loser_rc] * (len(res) - 1),
                         [(r[0], r[2][-300:]) for r in res])
        for rc, out, err in res:
            self.assertNotIn("Traceback", err)
            if rc != 0:
                self.assertTrue(any(t in err for t in texts), err[-400:])
                if out.strip():     # --json: the error document
                    self.assertIn("error", json.loads(out))
        return [r for r in res if r[0] == 0][0]


class LaunchRaces(_World):
    """6 launches at once per round, under CPU load: one process starts,
    the other 5 exit 2 having written and logged nothing."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.w.pm("squad", "add", "api", "--goal", "HTTP API", "--scope",
                 "api/**", agent=False)
        cls.w.pm("model", "add", "qa15", "--provider", "command",
                 "--model-id", "fake", "--runner", "command", "--option",
                 "command=" + json.dumps([cls.w.fake, "{worktree}"]),
                 agent=False)
        cls.brief = os.path.join(cls.w.tmp, "brief.txt")
        with open(cls.brief, "w") as f:
            f.write("QA S15 fake brief.\n")

    def tearDown(self):
        self.w.kill_runners()

    def test_squad_launch_and_resume_one_lead_per_round(self):
        verbs = ("launch", "resume", "launch", "resume", "launch")
        with lib.CpuLoad(seconds=120):
            for i, verb in enumerate(verbs):
                with self.subTest(round=i, verb=verb):
                    before = len(self.w.events())
                    n_rec = len(self.w.records())
                    res = self.w.race([["--json", "squad", verb, "api"]] * N)
                    win = self.one_winner(res)
                    self.w.pids.add(json.loads(win[1])["pid"])
                    recs = self.w.wait_records(n_rec + 1)
                    time.sleep(0.4)  # a second lead would have recorded
                    self.assertEqual(len(self.w.records()), n_rec + 1, recs)
                    new = [e[1] for e in self.w.events()[before:]]
                    # the winner's own: its squad row update and the launch,
                    # and its lead's knowledge base brief (one, as a worker
                    # launch's): a new project's knowledge base holds pm's
                    # setup page since kb-starter-entry-on-setup (34d0232),
                    # and a brief with entries logs kb_brief (qa-s19-tidy)
                    self.assertEqual(sorted(e for e in new if e != "kb_brief"),
                                     ["squad", "squad_" + verb], new)
                    self.assertLessEqual(new.count("kb_brief"), 1, new)
                    self.assertEqual(self.w.claims(), [])
                self.w.kill_runners()
                self.w.pm("squad", "stop", "api", agent=False, rc=None)

    def test_worker_launch_one_worker_per_task(self):
        with lib.CpuLoad(seconds=120):
            for i in range(3):
                slug = "s15-wk-%d" % i
                self.w.pm("task", "add", slug, "Worker race %d" % i,
                          agent=False)
                with self.subTest(task=slug):
                    before = len(self.w.events())
                    n_rec = len(self.w.records())
                    res = self.w.race([["--json", "worker", "launch", slug,
                                        "--model", "qa15", "--brief",
                                        self.brief]] * N)
                    win = self.one_winner(res)
                    self.w.pids.add(json.loads(win[1])["pid"])
                    self.w.wait_records(n_rec + 1)
                    time.sleep(0.4)
                    self.assertEqual(len(self.w.records()), n_rec + 1)
                    new = [e[1] for e in self.w.events()[before:]]
                    self.assertEqual(new.count("run_start"), 1, new)
                    self.assertLessEqual(new.count("kb_brief"), 1, new)
                    self.assertLessEqual(len(new), 3, new)  # status,
                    #                       run_start (and kb_brief)
                    self.assertEqual(self.w.claims(), [])

    def test_dry_run_claims_and_logs_nothing(self):
        self.w.pm("task", "add", "s15-dry", "Dry run", agent=False)
        before = len(self.w.events())
        n_rec = len(self.w.records())
        res = self.w.race([["--json", "worker", "launch", "s15-dry",
                            "--model", "qa15", "--brief", self.brief,
                            "--dry-run"]] * N + [["--json", "squad", "launch",
                                                 "api", "--dry-run"]] * N)
        self.assertEqual([r[0] for r in res], [0] * (2 * N),
                         [r[2][-200:] for r in res])
        self.assertEqual(self.w.events()[before:], [])
        self.assertEqual(self.w.claims(), [])
        time.sleep(0.4)
        self.assertEqual(len(self.w.records()), n_rec)   # nothing spawned


class RunAndRequestRaces(_World):
    """Other read-then-write paths (db-atomic-writes' audit): run start,
    run finish, the PM role claim and request close."""

    def test_run_start_one_run_per_task(self):
        with lib.CpuLoad(seconds=90):
            for i in range(6):
                slug = "s15-run-%d" % i
                self.w.pm("task", "add", slug, "Run race", agent=False)
                with self.subTest(task=slug):
                    before = len(self.w.events())
                    res = self.w.race([["--json", "run", "start", slug,
                                        "--model", "m%d" % k]
                                       for k in range(8)])
                    self.one_winner(res)
                    new = [e[1] for e in self.w.events()[before:]]
                    self.assertEqual(new, ["run_start"], new)

    def test_run_finish_once(self):
        with lib.CpuLoad(seconds=60):
            for i in range(4):
                slug = "s15-fin-%d" % i
                self.w.pm("task", "add", slug, "Finish race", agent=False)
                self.w.pm("run", "start", slug, agent=False)
                before = len(self.w.events())
                res = self.w.race([["--json", "run", "finish", slug,
                                    "--outcome", "ok"]] * 8)
                self.one_winner(res, texts=("has no open run",))
                new = [e[1] for e in self.w.events()[before:]]
                self.assertEqual(new, ["run_finish"], new)

    def test_pm_claim_one_holder(self):
        w = self.w
        w.pm("pm", "release", agent=False, rc=None)
        envs = [{"CLAUDECODE": "1",
                 "CLAUDE_CODE_SESSION_ID": "qa15-session-%d" % k}
                for k in range(N)]
        before = len(w.events())
        with lib.CpuLoad(seconds=60):
            res = w.race([["--json", "pm", "claim"]] * N, envs=envs)
        won = [json.loads(o) for rc, o, e in res if rc == 0]
        self.assertEqual(sorted(r[0] for r in res), [0] + [1] * (N - 1),
                         [(r[0], r[2][-200:]) for r in res])
        self.assertTrue(won[0]["won"])
        new = [e[1] for e in w.events()[before:]]
        self.assertEqual(new.count("pm_claim"), 1, new)
        self.assertNotIn("pm_demote", new)
        w.pm("pm", "release", agent=False, rc=None)

    def test_request_close_keeps_every_task(self):
        w = self.w
        rid = w.j("request", "add", "QA S15 close race", "--no-assistant",
                  agent=False)["request"]["id"]
        slugs = ["s15-rq-%d" % k for k in range(N)]
        for s in slugs:
            w.pm("task", "add", s, "Close race", agent=False)
        with lib.CpuLoad(seconds=60):
            res = w.race([["--json", "request", "close", str(rid),
                           "--status", "answered", "--task", s]
                          for s in slugs])
        self.assertEqual([r[0] for r in res], [0] * N,
                         [r[2][-200:] for r in res])
        v = w.j("request", "show", str(rid), agent=False)
        self.assertEqual(sorted(v["request"]["task_slugs"]), slugs)
        closes = [m for m in v.get("messages", []) if m.get("kind") == "close"]
        self.assertLessEqual(len(closes), 1, closes)


class StaleClaims(_World):
    """A claim is stale (replaced) once its process is gone on this host
    or after 120 s; a fresh one refuses with exit 2 naming its pid and
    nothing written or logged."""

    KEY = "launch.squad.api"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.w.pm("squad", "add", "api", "--goal", "HTTP API", "--scope",
                 "api/**", agent=False)

    def tearDown(self):
        self.w.kill_runners()
        self.w.pm("squad", "stop", "api", agent=False, rc=None)
        self.w.sql_write("DELETE FROM prefs WHERE key LIKE 'launch.%'")

    def plant(self, pid, age=0.0, host=None, raw=None):
        value = raw if raw is not None else json.dumps({
            "pid": pid, "host": host or socket.gethostname(),
            "token": "qa15", "t": time.time() - age,
            "started": "2026-11-28T00:00:00Z", "kind": "squad",
            "name": "api"})
        self.w.sql_write(
            "INSERT INTO prefs (scope, project, key, value, updated) VALUES "
            "('project', 'demo', ?, ?, '2026-11-28T00:00:00Z') ON CONFLICT "
            "(scope, project, key) DO UPDATE SET value = excluded.value",
            (self.KEY, value))

    def launch(self):
        before = len(self.w.events())
        code, out, err = self.w.run(["--json", "squad", "launch", "api"],
                                    agent=False)
        if code == 0:
            self.w.pids.add(json.loads(out)["pid"])
        return code, out, err, [e[1] for e in self.w.events()[before:]]

    def test_fresh_claim_of_a_live_process_refuses(self):
        self.plant(os.getpid())
        code, out, err, new = self.launch()
        self.assertEqual(code, 2, err)
        self.assertIn("being launched by another pm process (pid %d"
                      % os.getpid(), err)
        self.assertEqual(new, [])
        self.assertEqual(json.loads(self.w.claims()[0][1])["token"], "qa15")

    def test_dead_pid_is_stale(self):
        self.plant(lib.dead_pid())
        code, out, err, new = self.launch()
        self.assertEqual(code, 0, err)
        # and at most one kb_brief: the lead's brief (34d0232, see
        # LaunchRaces; qa-s19-tidy)
        self.assertEqual(sorted(e for e in new if e != "kb_brief"),
                         ["squad", "squad_launch"], new)
        self.assertLessEqual(new.count("kb_brief"), 1, new)
        self.assertEqual(self.w.claims(), [])

    def test_older_than_120_s_is_stale(self):
        for age in (121, 3600):
            with self.subTest(age=age):
                self.plant(os.getpid(), age=age)
                code, out, err, new = self.launch()
                self.assertEqual(code, 0, err)
                self.tearDown()

    def test_119_s_still_holds(self):
        self.plant(os.getpid(), age=110)
        self.assertEqual(self.launch()[0], 2)

    def test_other_host(self):
        self.plant(999999, host="qa15-elsewhere.invalid")
        self.assertEqual(self.launch()[0], 2)  # can't check its pid
        self.plant(999999, age=121, host="qa15-elsewhere.invalid")
        self.assertEqual(self.launch()[0], 0)

    def test_future_or_broken_values_are_stale(self):
        for label, kw in (("future", {"pid": os.getpid(), "age": -500}),
                          ("not json", {"pid": 0, "raw": "{nope"}),
                          ("a list", {"pid": 0, "raw": "[1, 2]"}),
                          ("no t", {"pid": 0, "raw": json.dumps(
                              {"pid": os.getpid(),
                               "host": socket.gethostname()})})):
            with self.subTest(label):
                self.plant(**kw)
                code, out, err, new = self.launch()
                self.assertEqual(code, 0, err)
                self.assertNotIn("Traceback", err)
                self.tearDown()


class ClaimsHidden(_World):
    """leftovers-s17-2 (4): launch.* prefs are pm's: hidden from GET
    /api/prefs and pm prefs get, refused to an agent's pm prefs set."""

    def test_hidden_and_refused(self):
        w = self.w
        w.sql_write("INSERT INTO prefs (scope, project, key, value, updated)"
                    " VALUES ('project', 'demo', 'launch.squad.x', '{}', "
                    "'2026-11-28T00:00:00Z')")
        code, out, err = w.run(["prefs", "set", "launch.squad.y", "{}"],
                               agent=True)
        self.assertEqual(code, 2, out + err)
        self.assertNotIn("launch.", w.pm("--json", "prefs", "get",
                                         agent=False))
        w.serve()
        try:
            for path in ("/api/prefs", "/api/prefs?project=demo"):
                st, body = w.api("GET", path)
                self.assertEqual(st, 200)
                self.assertNotIn("launch.", json.dumps(body), path)
        finally:
            w.stop_server()


# ------------------------------------------------------------ 2. reads

class BatchedReads(unittest.TestCase):
    """Seeded by the commit before db-batch-task-reads (its schema), the
    same DB copied for each build."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = lib.refuse_real(tempfile.mkdtemp(prefix="qa-s15-batch-"))
        cls.trees = {"before": lib.tree_at(lib.BEFORE_BATCH,
                                           os.path.join(cls.tmp, "before")),
                     "merge": lib.tree_at(lib.BATCH_MERGE,
                                          os.path.join(cls.tmp, "merge")),
                     "main": ROOT}
        cls.fixture = os.path.join(cls.tmp, "fixture.py")
        with open(cls.fixture, "w") as f:
            f.write(lib.fixture_source())
        cls.res = {}
        for n in (240, 120):
            seed = os.path.join(cls.tmp, "seed-%d.db" % n)
            got = lib.capture_run(cls.trees["before"], "seed", seed,
                                  cls.fixture, str(n))
            assert got["seeded"] == n, got
            for name, tree in cls.trees.items():
                if n == 120 and name != "main":
                    continue
                db = os.path.join(cls.tmp, "%s-%d.db" % (name, n))
                shutil.copy(seed, db)
                out = os.path.join(cls.tmp, "%s-%d.json" % (name, n))
                lib.capture_run(tree, "capture", db, out, cls.fixture)
                with open(out) as f:
                    cls.res[(name, n)] = json.load(f)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_seeded_board_size(self):
        self.assertGreaterEqual(self.res[("main", 240)]["tasks"], 240)
        out = self.res[("main", 240)]["outputs"]
        st = json.loads(out["status.json"].split("\n", 1)[1])
        self.assertTrue(st)
        self.assertGreater(len(out), 40)

    def test_merge_is_byte_identical_to_the_unbatched_build(self):
        a = self.res[("before", 240)]["outputs"]
        b = self.res[("merge", 240)]["outputs"]
        self.assertEqual(sorted(a), sorted(b))
        self.assertEqual([k for k in a if a[k] != b[k]], [])

    def test_main_only_adds(self):
        """Main (Sprints 15 to 17 since) may add keys and lines, never
        change or drop what the unbatched build printed."""
        import difflib
        a = self.res[("before", 240)]["outputs"]
        b = self.res[("main", 240)]["outputs"]
        bad = []
        for k in a:
            if a[k] == b[k]:
                continue
            ha, ja = lib.body_json(a[k])
            hb, jb = lib.body_json(b[k])
            if ja is not None and jb is not None:
                if ha != hb or lib.json_projection(ja, jb) != ja:
                    bad.append(k)
                continue
            removed = [x for x in difflib.ndiff(a[k].splitlines(),
                                                b[k].splitlines())
                       if x.startswith("- ")]
            if removed:
                bad.append((k, removed[:3]))
        self.assertEqual(bad, [])

    def test_statements_on_main(self):
        st = self.res[("main", 240)]["statements"]
        for call in ("api_tasks", "api_tasks_archived", "api_tasks_only",
                     "pm task_list.json", "pm task_list.text",
                     "db.list_tasks"):
            with self.subTest(call):
                self.assertLess(st[call], 15, st)
        for call, n in st.items():
            with self.subTest(call):
                self.assertLessEqual(n, 50, call)   # pm status: PM budget

    def test_statements_do_not_grow_with_tasks(self):
        big = self.res[("main", 240)]["statements"]
        small = self.res[("main", 120)]["statements"]
        self.assertEqual({k: (small[k], big[k]) for k in big
                          if small[k] != big[k]}, {})

    def test_unbatched_build_was_n_plus_one(self):
        """The comparison is meaningful: the build before takes hundreds
        of statements for the same calls."""
        st = self.res[("before", 240)]["statements"]
        self.assertGreater(st["api_tasks"], 240)


# ------------------------------------------------------------ 3. parser

def _missing_and_type_argvs(parser):
    """Usage errors s14.usage_argvs doesn't make: each command with no
    arguments (a required positional or option missing) and every int
    option given a word."""
    import argparse
    out = []
    for path, p in s14.subcommand_paths(parser):
        req = [a for a in p._actions if a.required and
               not isinstance(a, argparse._SubParsersAction)]
        if req or any(isinstance(a, argparse._SubParsersAction)
                      for a in p._actions):
            out.append((" ".join(path) + ": missing", list(path)))
        for a in p._actions:
            if a.option_strings and a.type in (int, float):
                out.append((" ".join(path) + ": type " + a.option_strings[-1],
                            list(path) + [a.option_strings[-1], "ten"]))
    return out


EDGE_ARGVS = (
    [], ["-h"], ["--help"], ["--version"], ["--json"], ["tsk"], ["task"],
    ["task", "-h"], ["task", "lst"], ["--pro", "demo", "task", "list", "-h"],
    ["--proj=demo", "task", "lst"], ["-pdemo", "task", "lst"],
    ["-p=demo", "task", "lst"], ["-p", "task", "list"],
    ["-p", "task", "task", "lst"], ["--repo", "squad", "task", "lst"],
    ["--re", "/tmp", "task", "lst"], ["--js", "task", "lst"],
    ["--", "task", "lst"], ["task", "--", "lst"],
    ["--json", "--no-plugins", "kb", "lst"], ["kb", "-h"],
    ["kb", "show", "-h"], ["squad", "-p", "x", "lst"],
    ["squad", "--pro", "x", "lst"], ["squad", "--project=x", "launch"],
    ["task", "add"], ["--no-plug", "task", "lst"], ["-p"], ["--repo"],
    ["task", "-p"], ["--json", "pm", "claim", "--bogus"], ["pm", "-h"],
    ["serve", "--port", "x"], ["help"], ["model", "set-key"],
    ["plugin", "lst"], ["hello", "-h"],
    ["--project", "demo", "--project", "x", "task", "lst"],
    ["-p", "demo", "-h"], ["--jso", "task", "list", "--stat", "x"],
    ["task", "list", "--st", "x"], ["task", "list", "--s", "x"],
    ["request", "close", "1", "--status", "nope"], ["--version", "task"],
    ["task", "-h", "list"], ["task", "list", "-h", "--bogus"],
    ["task", "show"], ["triage", "add"], ["comment", "add", "x"],
    ["view", "lst"], ["é"], ["task", "é"], ["-x"],
    ["--x=1", "task", "list"], ["task", "list", "-pfoo", "--status", "x"],
    ["kb", "--json", "lst"], ["task", "list", "--json=1"],
)


class LazyParserInProcess(unittest.TestCase):
    """cli._main's parse (lazy, with its fallback) against a full build,
    never running a command."""

    @classmethod
    def setUpClass(cls):
        from pmtool import cli
        cls.full = cli.build_parser([])
        cls.paths = s14.subcommand_paths(cls.full)

    def same(self, cases):
        bad, n = [], 0
        for cid, argv in cases:
            n += 1
            a = lib.parse_like_main(list(argv))
            b = lib.parse_like_main(list(argv), full=True)
            if a != b:
                bad.append((cid, a, b))
        return n, bad

    def test_every_command_help(self):
        self.assertGreater(len(self.paths), 150)
        n, bad = self.same([(" ".join(p), list(p) + ["-h"])
                            for p, _ in self.paths])
        self.assertEqual(bad, [])
        code, out, _ = lib.parse_like_main(["task", "add", "-h"])
        self.assertEqual(code, 0)
        self.assertIn("usage: pm task add", out)

    def test_usage_errors_generated_and_ordinary_values(self):
        for value in ("Q7xk2LmP9vRt3nWs", "Sprint 15"):
            with self.subTest(value=value):
                n, bad = self.same(s14.usage_argvs(self.full, value))
                self.assertGreater(n, 700)
                self.assertEqual(bad, [])

    def test_missing_arguments_and_types(self):
        n, bad = self.same(_missing_and_type_argvs(self.full))
        self.assertGreater(n, 60)
        self.assertEqual(bad, [])

    def test_edge_command_lines(self):
        n, bad = self.same([(" ".join(a) or "(none)", a) for a in EDGE_ARGVS])
        self.assertEqual(bad, [])

    def test_exit_codes(self):
        self.assertEqual(lib.parse_like_main(["task", "lst"])[0], 2)
        self.assertEqual(lib.parse_like_main(["-h"])[0], 0)
        self.assertEqual(lib.parse_like_main(["--version"])[0], 0)
        self.assertIsNone(lib.parse_like_main(["task", "list"])[0])


class CliIndex(unittest.TestCase):
    """pmtool/cli_index.json against a fresh build (stale = an entry that
    differs from what its module registers today)."""

    def test_index_is_current(self):
        from pmtool import cli, cli_index
        built = {e["module"]: e for e in cli_index.build()["modules"]}
        stored = cli_index.load()
        self.assertEqual(sorted(stored), sorted(built))
        self.assertEqual([m for m in built if built[m] != stored[m]], [])
        self.assertEqual([m for m in cli.PLUGINS if m not in stored], [])

    def test_changed_module_is_imported(self):
        from pmtool import cli, cli_index
        idx = cli_index.load()
        mod = sorted(idx)[0]
        self.assertIn(mod, cli_index.stubs_for(None, cli.PLUGINS, idx))
        bad = dict(idx)
        bad[mod] = dict(idx[mod], fingerprint=[1, 2])
        self.assertNotIn(mod, cli_index.stubs_for(None, cli.PLUGINS, bad))
        top = idx[mod]["tops"][0][0] if idx[mod]["tops"] else None
        if top:
            self.assertNotIn(mod, cli_index.stubs_for(top, cli.PLUGINS, idx))

    def test_a_missing_or_broken_index_still_works(self):
        from pmtool import cli_index
        d = tempfile.mkdtemp(prefix="qa-s15-index-")
        try:
            p = os.path.join(d, "cli_index.json")
            with open(p, "w") as f:
                f.write("{not json")
            self.assertEqual(cli_index.load(p), {})
            self.assertEqual(cli_index.load(os.path.join(d, "none")), {})
        finally:
            shutil.rmtree(d, True)


class LazyParserThroughPm(unittest.TestCase):
    """bin/pm (lazy, index stubs) against bin/pm with every parser built:
    the -h of every top-level command and a sample of usage errors; and a
    user plugin whose configure hook sets an attribute on its parser."""

    @classmethod
    def setUpClass(cls):
        cls.w = lib.World15(prefix="qa-s15-lazy-")
        cls.w.make_repo()

    @classmethod
    def tearDownClass(cls):
        cls.w.cleanup()

    def both(self, argv, trust=False):
        import subprocess
        e = dict(self.w.env)
        if trust:
            e["PM_PLUGIN_TRUST"] = "1"
        out = []
        for base in (lib.lazy_pm_argv(), lib.full_pm_argv()):
            p = subprocess.run(base + list(argv), cwd=self.w.repo, env=e,
                               capture_output=True, text=True, timeout=120,
                               stdin=subprocess.DEVNULL)
            out.append((p.returncode, p.stdout, p.stderr))
        return out

    def test_top_level_help_and_errors(self):
        from pmtool import cli
        tops = sorted(n for p, _ in s14.subcommand_paths(cli.build_parser([]))
                      if len(p) == 1 for n in p)
        self.assertGreater(len(tops), 30)
        bad = []
        for t in tops:
            for argv in ([t, "-h"], [t, "--qa15-bogus", "Sprint 15"]):
                a, b = self.both(argv)
                if a != b:
                    bad.append((argv, a[0], b[0], a[2][-200:], b[2][-200:]))
        self.assertEqual(bad, [])

    def test_plugin_configure_sets_an_attribute(self):
        src = lib.make_qa_plugin(os.path.join(self.w.tmp, "plugin-src"))
        code, out, err = self.w.run(["plugin", "add", src, "--enable"],
                                    agent=False,
                                    env={"PM_PLUGIN_TRUST": "1"})
        self.assertEqual(code, 0, out + err)
        try:
            for argv in (["qa15", "-h"], ["-h"], ["qa15", "--n", "x"],
                         ["qa15", "c"], ["task", "lst"], ["qa15", "--fast",
                                                          "--slow"]):
                with self.subTest(argv=argv):
                    a, b = self.both(argv, trust=True)
                    self.assertEqual(a, b)
            a, _ = self.both(["qa15", "-h"], trust=True)
            self.assertIn("QA S15 epilog", a[1])
            a, _ = self.both(["--json", "qa15", "--n", "3"], trust=True)
            self.assertEqual(a[0], 0, a[2])
            self.assertEqual(json.loads(a[1]), {"n": 3})
        finally:
            self.w.run(["plugin", "remove", "qa15"], agent=False)


# ------------------------------------------------------------ 4. masking

class UsageMaskByPosition(unittest.TestCase):
    """Values under an unknown flag, an extra positional, a bad choice
    and a bad type: generated ones are masked; ordinary ones are kept
    (they say what was typed and are no secret)."""

    @classmethod
    def setUpClass(cls):
        from pmtool import cli
        cls.parser = cli.build_parser([])

    def err(self, argv):
        code, text = s14.usage_error(argv, self.parser)
        self.assertEqual(code, 2, argv)
        return lib.usage_line(text)

    def test_generated_values_masked(self):
        bad = []
        for name, (v, probes) in lib.generated_values().items():
            probes = probes if isinstance(probes, list) else [probes]
            for argv in (["task", "list", "--sprint", v],
                         ["task", "list", "--sprint=" + v],
                         ["task", "add", "a", "b", "x", v],
                         ["task", "list", "--status", v],
                         ["request", "list", "--limit", v],
                         ["squad", "add", "s", "--lead-sesion", v],
                         ["task", "move", "x", v]):
                line = self.err(argv)
                if any(p in line for p in probes) or "[masked]" not in line:
                    bad.append((name, argv[:3], line[:120]))
        self.assertEqual(bad, [])

    def test_ordinary_values_kept_in_choice_and_positional(self):
        for v in ("Sprint 15", "worker", "in progress"):
            with self.subTest(v=v):
                self.assertIn(v, self.err(["task", "list", "--status", v]))
                self.assertIn(v, self.err(["task", "move", "x", v]))
                self.assertIn(v, self.err(["task", "add", "a", "b", "x",
                                           v]))

    # fixed in fix-s15-masking (marker removed)
    def test_ordinary_values_kept_under_unknown_flag(self):
        from pmtool import mask_rules
        bad = []
        for v in lib.ORDINARY:
            self.assertFalse(mask_rules.random_value(v), v)
            for argv in (["task", "list", "--sprint", v],
                         ["task", "list", "--sprint=" + v],
                         ["task", "add", "a", "b", "--lable", v]):
                line = self.err(argv)
                if v not in line:
                    bad.append((v, argv[2], line))
        self.assertEqual(bad, [])

    def test_lead_example_through_pm(self):
        w = lib.World15(prefix="qa-s15-usage-")
        try:
            w.make_repo()
            code, out, err = w.run(["task", "list", "--sprint", "Sprint 15"],
                                   agent=False)
            self.assertEqual(code, 2)
            self.assertIn("--sprint Sprint 15", err)
        finally:
            w.cleanup()


if __name__ == "__main__":
    unittest.main()
