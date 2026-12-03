"""The pm commands a saved job run may use, checked by pm in the run's own
pm process (pmtool/skill_commands.py; docs/skill-board.md, section 4).

Every test runs with the general PM gate off (``PM_HOSTS=0``, a temp
database): the saved job gate does not depend on it. A run row is made
directly with a known token, then the gate is called in process and, for
the ways of starting pm, as a real subprocess. No agent starts here.
"""

import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
from contextlib import closing
from unittest import mock

from pmtool import db, kb, skill_commands, skill_runtime, skills, text_mask
from tests.test_cli import CLITestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INACTIVE = "This saved job run is no longer accepting commands."
ALL = sorted(skills.COMMANDS)


class GateCase(CLITestCase):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {
            "PM_HOSTS": "0", "HOME": os.path.join(self.tmp, "home"),
            "PM_HOME": os.path.join(self.tmp, "state")})
        env.start()
        self.addCleanup(env.stop)
        for name in ("PM_AGENT", "CLAUDECODE", "CODEX_THREAD_ID",
                     "PM_SKILL_RUN", "PM_SKILL_SEGMENT", "PM_SKILL_TOKEN",
                     "PM_WORKER_TASK", "PM_REQUEST"):
            os.environ.pop(name, None)
        os.makedirs(os.environ["HOME"])
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "demo")
        self.project_root = os.path.join(self.tmp, "proj")
        os.makedirs(os.path.join(self.project_root, "out"))
        self.n = 0

    def running(self, commands=ALL, segment=1, builtin_key=None, sprint=None,
                write_folders=("out",), state="running", **rt):
        self.n += 1
        job = skills.add(self.conn, "demo", {
            "slug": "job-%d" % self.n, "title": "Job %d" % self.n,
            "instructions": "Do it.", "commands": [],
            "write_folders": list(write_folders)},
            writer=text_mask.USER)["job"]
        token = secrets.token_hex(32)
        snap = {"slug": job["slug"], "title": job["title"],
                "description": "", "instructions": "Do it.",
                "commands": sorted(commands), "read_folders": [],
                "write_folders": list(write_folders), "model": "fc",
                "model_id": "m", "runner": "claude", "provider": "anthropic",
                "price": None, "max_minutes": 10, "budget_cents": None,
                "sprint": sprint, "builtin_key": builtin_key}
        runtime = dict(skill_runtime.RUNTIME_DEFAULTS, nonce="n",
                       token_hash=hashlib.sha256(token.encode()).hexdigest(),
                       root=self.project_root)
        runtime.update(rt)
        with db.write_tx(self.conn):
            run_id = self.conn.execute(
                "INSERT INTO skill_runs (project, job_id, job_revision,"
                " snapshot_json, state, started, updated, segment,"
                " runtime_json) VALUES ('demo', ?, 1, ?, ?, ?, ?, ?, ?)",
                (job["id"], skills.encode(snap), state, db.now(), db.now(),
                 segment, skills.encode(runtime))).lastrowid
        return run_id, {"PM_AGENT": "1", "PM_SKILL_RUN": str(run_id),
                        "PM_SKILL_SEGMENT": str(segment),
                        "PM_SKILL_TOKEN": token}

    def call(self, env, *argv):
        return skill_commands.run(list(argv), env)

    def rt(self, run_id):
        return skill_runtime.runtime(self.conn.execute(
            "SELECT * FROM skill_runs WHERE id = ?", (run_id,)).fetchone())

    def tagged(self, run_id):
        return [(k, json.loads(d)) for k, d in self.conn.execute(
            "SELECT kind, data FROM events WHERE json_extract(data,"
            " '$.skill_run') = ? ORDER BY id", (run_id,))]


class SkillGateAuthTest(GateCase):
    def test_markers_token_segment_and_state(self):
        run_id, env = self.running()
        cases = {
            "no token": {k: v for k, v in env.items()
                         if k != "PM_SKILL_TOKEN"},
            "no PM_AGENT": {k: v for k, v in env.items() if k != "PM_AGENT"},
            "a worker too": dict(env, PM_WORKER_TASK="t1"),
            "a lead too": dict(env, PM_SQUAD="api"),
            "bad token": dict(env, PM_SKILL_TOKEN="x" * 64),
            "wrong token": dict(env, PM_SKILL_TOKEN=secrets.token_hex(32)),
            "old segment": dict(env, PM_SKILL_SEGMENT="2"),
            "bad segment": dict(env, PM_SKILL_SEGMENT="3"),
            "bad run": dict(env, PM_SKILL_RUN="0%d" % run_id),
            "other run": dict(env, PM_SKILL_RUN="999"),
        }
        for why, e in cases.items():
            with self.subTest(why):
                self.assertEqual(self.call(e, "skill", "done", "--summary",
                                           "x"), ({"error": INACTIVE}, 2))
        self.assertEqual(self.rt(run_id)["commands"], 0)  # never charged
        self.assertEqual(self.call(env, "skill", "done", "--summary", "ok"),
                         ({"staged": True}, 0))

    def test_inactive_runs(self):
        for what in ({"state": "waiting"}, {"state": "succeeded"},
                     {"finish": "stop"}, {"finish": "budget"},
                     {"staged": {"kind": "result", "data": {}}},
                     {"token_hash": None}):
            with self.subTest(what):
                run_id, env = self.running(**what)
                self.assertEqual(self.call(env, "task", "list"),
                                 ({"error": INACTIVE}, 2))
                self.assertEqual(self.rt(run_id)["commands"], 0)

    def test_a_staged_result_ends_the_segments_commands(self):
        run_id, env = self.running()
        self.assertEqual(self.call(env, "skill", "done", "--summary", "ok",
                                   "--detail", "more")[1], 0)
        self.assertEqual(self.rt(run_id)["staged"], {
            "kind": "result", "data": {"summary": "ok", "detail": "more"}})
        self.assertEqual(self.call(env, "task", "list"),
                         ({"error": INACTIVE}, 2))


class SkillGateShapeTest(GateCase):
    def test_denied_capability_is_charged(self):
        run_id, env = self.running(commands=["skill done"])
        self.assertEqual(self.call(env, "task", "list"),
                         ({"error": "This saved job does not allow task "
                                    "list."}, 2))
        self.assertEqual(self.rt(run_id)["commands"], 1)
        self.assertEqual(self.rt(run_id)["argument_bytes"], 8)

    def test_only_exact_shapes(self):
        run_id, env = self.running()
        refused = [
            (["--json", "task", "list"], "--json task"),
            (["-p", "other", "task", "list"], "-p other"),
            (["--force-pm", "task", "list"], "--force-pm task"),
            (["task", "ls"], "task ls"),
            (["task", "add", "x", "y"], "task add"),
            (["triage", "add", "T", "--detail=x"], "triage add"),
            (["skill", "done", "--detail", "d", "--summary", "s"],
             "skill done"),
            (["task", "show"], "task show"),
            (["kb", "edit", "x", "--title", "y"], "kb edit"),
            (["kb", "remove", "x"], "kb remove"),
            (["skill", "run", "job-1", "--revision", "1"], "skill run"),
            (["skill", "stop", "1"], "skill stop"),
            (["sprint", "close", "S"], "sprint close"),
            (["merge", "x"], "merge x"),
            (["worker", "launch", "x"], "worker launch"),
            (["plugin", "enable", "x"], "plugin enable"),
            (["--version"], "--version"),
            ([], "this command"),
        ]
        for argv, name in refused:
            with self.subTest(argv):
                self.assertEqual(self.call(env, *argv), (
                    {"error": "This saved job does not allow %s." % name},
                    2))
        self.assertEqual(self.call(env, "task", "list", "--force-pm")[1], 2)
        self.assertEqual(self.rt(run_id)["mutations"], 0)
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM tasks").fetchone()[0], 0)

    def test_limits(self):
        run_id, env = self.running(commands=["triage add", "task list"])
        for i in range(20):
            self.assertEqual(self.call(env, "triage", "add", "T%d" % i,
                                       "--detail", "d")[1], 0)
        self.assertEqual(self.call(env, "triage", "add", "T", "--detail",
                                   "d"),
                         ({"error": skill_commands.LIMIT_CHANGES}, 2))
        for _ in range(100 - 21):
            self.call(env, "task", "list")
        self.assertEqual(self.call(env, "task", "list"),
                         ({"error": skill_commands.LIMIT_ATTEMPTS}, 2))
        run_id, env = self.running(commands=["triage add"],
                                   builtin_key="sort-triage")
        for i in range(10):
            self.call(env, "triage", "add", "P%d" % i, "--detail", "d")
        self.assertEqual(self.call(env, "triage", "add", "P", "--detail",
                                   "d")[0]["error"],
                         skill_commands.LIMIT_CHANGES)
        run_id, env = self.running(commands=["triage add"])
        big = "x" * (16 << 10)
        for _ in range(16):
            self.call(env, "triage", "add", "B", "--detail", big)
        self.assertEqual(self.call(env, "triage", "add", "B", "--detail",
                                   "d"),
                         ({"error": skill_commands.LIMIT_ATTEMPTS}, 2))


class SkillGateCommandsTest(GateCase):
    def setUp(self):
        super().setUp()
        c = self.conn
        db.add_sprint(c, "demo", "S1", goal="Ship it")
        db.start_sprint(c, "demo", "S1")
        db.add_task(c, "demo", "b-task", "B task", detail="x" * 3000,
                    sprint="S1")
        db.add_task(c, "demo", "a-task", "A task", sprint="S1")
        db.add_task(c, "demo", "z-other", "Other")
        from pmtool import triage
        triage.add_item(c, "demo", "First", "one", source="pm")
        triage.add_item(c, "demo", "Second", "two", source="pm")
        kb.add_entry(c, "demo", "entry-one", "Entry one", summary="s1",
                     writer=text_mask.USER)

    def test_reads(self):
        _, env = self.running()
        out, rc = self.call(env, "task", "list")
        self.assertEqual(rc, 0)
        self.assertEqual([t["slug"] for t in out["tasks"]],
                         ["a-task", "b-task", "z-other"])
        self.assertEqual(set(out["tasks"][0]),
                         {"slug", "title", "status", "priority", "sprint"})
        self.assertEqual([t["slug"] for t in self.call(
            env, "task", "list", "S1")[0]["tasks"]], ["a-task", "b-task"])
        task = self.call(env, "task", "show", "b-task")[0]["task"]
        self.assertTrue(task["detail"].endswith(skill_commands.MARK))
        self.assertLessEqual(len(task["detail"].encode()), 1024)
        items = self.call(env, "triage", "list")[0]["items"]
        self.assertEqual([i["title"] for i in items], ["First", "Second"])
        self.assertEqual(set(items[0]), {"id", "title", "detail",
                                         "priority"})
        self.assertEqual(self.call(env, "triage", "show", "1")[0]["item"]
                         ["status"], "new")
        out = self.call(env, "kb", "list")[0]
        self.assertEqual(out["entries"][0]["slug"], "entry-one")
        self.assertEqual(self.call(env, "kb", "show", "entry-one")[0]
                         ["entry"]["summary"], "s1")
        with mock.patch.object(kb, "enabled", return_value=False):
            self.assertEqual(self.call(env, "kb", "list"),
                             ({"error": skill_commands.KB_OFF}, 2))

    def test_sprint_show_and_one_update(self):
        run_id, env = self.running(sprint="S1")
        out = self.call(env, "sprint", "show")[0]
        self.assertEqual(out["sprint"], {"name": "S1", "goal": "Ship it"})
        self.assertEqual(out["counts"], {"backlog": 2, "in_progress": 0,
                                         "review": 0, "done": 0,
                                         "blocked": 0})
        self.assertEqual(self.call(env, "sprint", "update", "great",
                                   "--body", "b")[1], 2)
        out, rc = self.call(env, "sprint", "update", "on-track", "--body",
                            "Moving well.")
        self.assertEqual(rc, 0)
        self.assertEqual(self.call(env, "sprint", "update", "at-risk",
                                   "--body", "Again")[0]["error"],
                         "This saved job run already posted a sprint "
                         "update.")
        self.assertIn(("sprint_update", out["id"]), [
            (k, d.get("update")) for k, d in self.tagged(run_id)])
        _, env2 = self.running(sprint="S0")
        self.assertEqual(self.call(env2, "sprint", "show"),
                         ({"error": skill_commands.SPRINT_GONE}, 2))

    def test_sprint_status_preset_reads_its_sprint_only(self):
        _, env = self.running(sprint="S1", builtin_key="sprint-status")
        self.assertEqual([t["slug"] for t in self.call(
            env, "task", "list")[0]["tasks"]], ["a-task", "b-task"])
        self.assertEqual(self.call(env, "task", "list", "Other")[1], 2)
        self.assertEqual(self.call(env, "task", "show", "z-other")[1], 2)

    def test_writes_are_tagged_and_shaped(self):
        run_id, env = self.running()
        self.assertEqual(self.call(env, "triage", "accept", "1"),
                         ({"id": 1, "task": "first"}, 0))
        self.assertEqual(self.call(env, "triage", "accept", "1")[1], 2)
        self.assertEqual(self.call(env, "triage", "duplicate", "2",
                                   "a-task"),
                         ({"id": 2, "task": "a-task"}, 0))
        self.assertEqual(self.call(env, "triage", "add", "New", "--detail",
                                   "d")[0], {"id": 3})
        self.assertEqual(self.call(env, "kb", "edit", "entry-one",
                                   "--summary", "Better"),
                         ({"slug": "entry-one", "changed": True}, 0))
        self.assertEqual(self.call(env, "kb", "add", "entry-two", "Two",
                                   "--summary", "s2"),
                         ({"slug": "entry-two"}, 0))
        kinds = [k for k, d in self.tagged(run_id)
                 if d["skill_segment"] == 1]
        for k in ("task_add", "triage_accept", "triage_duplicate",
                  "triage_add", "kb_edit", "kb_add"):
            self.assertIn(k, kinds)
        self.assertEqual(self.rt(run_id)["mutations"], 5)
        from pmtool import skill_results
        links = skill_results.links(self.conn, "demo", run_id)
        self.assertEqual([(l["kind"], l["ref"], l["action"]) for l in links],
                         [("task", "first", "created"),
                          ("triage", 1, "accepted"),
                          ("triage", 2, "duplicate"),
                          ("task", "a-task", "linked"),
                          ("triage", 3, "created"),
                          ("knowledge", "entry-one", "updated"),
                          ("knowledge", "entry-two", "created")])
        # Text an agent writes is masked.
        self.call(env, "triage", "add", "Key", "--detail",
                  "token ghp_" + "a1B2" * 9)
        detail = self.conn.execute("SELECT detail FROM triage WHERE id = 4") \
            .fetchone()[0]
        self.assertNotIn("a1B2a1B2", detail)

    def test_ask_once_in_the_first_segment(self):
        run_id, env = self.running()
        self.assertEqual(self.call(env, "skill", "ask", "--text", "Which?"),
                         ({"staged": True}, 0))
        self.assertEqual(self.call(env, "skill", "ask", "--text", "Again?"),
                         ({"error": INACTIVE}, 2))
        run2, env2 = self.running(segment=2)
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE skill_runs SET question_json = ?"
                              " WHERE id = ?", ('{"ask_id": 1}', run2))
        self.assertEqual(self.call(env2, "skill", "ask", "--text", "More?")[0]
                         ["error"],
                         "This saved job run already asked its question.")
        self.assertEqual(self.call(env, "skill", "done", "--summary",
                                   "two\nlines")[1], 2)


class SkillGateExportTest(GateCase):
    def test_export_creates_a_private_file_once(self):
        run_id, env = self.running()
        out, rc = self.call(env, "skill", "export", "out", "report.txt",
                            "hello")
        self.assertEqual((out, rc), ({"path": "out/report.txt"}, 0))
        path = os.path.join(self.project_root, "out", "report.txt")
        with open(path) as f:
            self.assertEqual(f.read(), "hello")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(self.call(env, "skill", "export", "out",
                                   "report.txt", "again")[1], 2)
        with open(path) as f:
            self.assertEqual(f.read(), "hello")
        from pmtool import skill_results
        self.assertEqual(skill_results.links(self.conn, "demo", run_id,
                                             self.project_root),
                         [{"kind": "file", "ref": "out/report.txt",
                           "action": "created", "event_id": mock.ANY,
                           "available": True}])

    def test_blocked_export_paths(self):
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        os.symlink(outside, os.path.join(self.project_root, "link"))
        state = os.environ["PM_HOME"]
        os.makedirs(state, exist_ok=True)
        _, env = self.running(write_folders=("out", "link"))
        for args in ((["out", "../x", "t"]), (["out", ".hidden", "t"]),
                     (["out", "a/b", "t"]), (["other", "x", "t"]),
                     (["link", "x", "t"]), (["out", "x" * 65, "t"]),
                     (["out", "big", "x" * 16385])):
            with self.subTest(args):
                self.assertEqual(self.call(env, "skill", "export", *args)[1],
                                 2)
        self.assertEqual(os.listdir(outside), [])
        # pm's own data folder is refused even when it is a write folder.
        self.project_root = self.tmp
        _, env = self.running(write_folders=("state",))
        out, rc = self.call(env, "skill", "export", "state", "x", "t")
        self.assertEqual(rc, 2)
        self.assertIn("own data", out["error"])
        self.assertFalse(os.path.exists(os.path.join(state, "x")))


class SkillGateEntryPointTest(GateCase):
    """However pm is started with the markers, it reaches the gate."""

    def run_pm(self, argv, env, launcher):
        e = dict(os.environ, **env)
        p = subprocess.run(launcher + argv, env=e, cwd=self.tmp,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           text=True, timeout=60)
        return p.returncode, p.stdout, p.stderr

    def test_every_way_of_starting_pm(self):
        other = os.path.join(self.tmp, "checkout")
        shutil.copytree(os.path.join(ROOT, "pmtool"),
                        os.path.join(other, "pmtool"),
                        ignore=shutil.ignore_patterns("static",
                                                      "__pycache__"))
        shutil.copytree(os.path.join(ROOT, "bin"), os.path.join(other, "bin"))
        launchers = {
            "bin/pm": [sys.executable, os.path.join(ROOT, "bin", "pm")],
            "-m pmtool": [sys.executable, "-m", "pmtool"],
            "-m pmtool.cli": [sys.executable, "-m", "pmtool.cli"],
            "pmtool/cli.py": [sys.executable,
                              os.path.join(ROOT, "pmtool", "cli.py")],
            "another checkout": [sys.executable,
                                 os.path.join(other, "bin", "pm")],
        }
        run_id, env = self.running(commands=["skill done"])
        pypath = {"PYTHONPATH": ROOT}
        for name, launcher in launchers.items():
            with self.subTest(name):
                e = dict(env, **(pypath if "bin" not in launcher[1]
                                 else {}))
                rc, out, err = self.run_pm(["task", "add", "x", "Y"], e,
                                           launcher)
                self.assertEqual((rc, json.loads(out)), (2, {
                    "error": "This saved job does not allow task add."}),
                    err)
                rc, out, _ = self.run_pm(["--version"], e, launcher)
                self.assertEqual(json.loads(out)["error"],
                                 "This saved job does not allow --version.")
                rc, out, _ = self.run_pm(
                    ["task", "list"], dict(e, PM_SKILL_TOKEN="0" * 64),
                    launcher)
                self.assertEqual(json.loads(out), {"error": INACTIVE})
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM tasks").fetchone()[0], 0)
        # A lone marker is enough to keep pm out of its general commands.
        rc, out, _ = self.run_pm(["task", "add", "x", "Y"],
                                 {"PM_SKILL_RUN": str(run_id)},
                                 launchers["bin/pm"])
        self.assertEqual((rc, json.loads(out)), (2, {"error": INACTIVE}))


class SkillAttributionTest(GateCase):
    def test_scope_is_per_thread_and_only_from_the_scope(self):
        seen = {}

        def other():
            with closing(db.connect()) as c:
                with db.write_tx(c):
                    seen["id"] = db._log(c, "demo", "note", None, {"x": 1})
        with db.attributed(5, 1):
            t = threading.Thread(target=other)
            t.start()
            t.join(30)
            with db.write_tx(self.conn):
                mine = db._log(self.conn, "demo", "note", None,
                               {"skill_run": 99})
        rows = dict(self.conn.execute("SELECT id, data FROM events"))
        self.assertEqual(json.loads(rows[mine]),
                         {"skill_run": 5, "skill_segment": 1})
        self.assertEqual(json.loads(rows[seen["id"]]), {"x": 1})
        with self.assertRaises(TypeError):
            with db.attributed("5", 1):
                pass
