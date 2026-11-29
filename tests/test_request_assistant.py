"""Ask the PM: ``pm request``, the PM assistant runtime, ``/api/requests``
and the board's box (ask.js, ask-view.js, requests.js).

No real claude session is ever started: ``PM_CLAUDE_BIN`` points at a copy
of tests/fake_assistant.py named ``claude``, which makes the ``pm request``
calls a real assistant would, per a ``[mode]`` marker in the request.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import unittest
from unittest import mock

from pmtool import assistant, db, prefs, requests_store as rs, squad_runtime
from tests import board_files
from tests.test_cli import CLITestCase
from tests.test_server import ServerTestCase

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FAKE = os.path.join(HERE, "fake_assistant.py")
FAKE_ERR = "Error: something broke inside the fake"
NO_RECORD = ("exit status unknown (no exit record: the process was killed, "
             "or the computer restarted)")


def killpg(pid, sig=signal.SIGKILL):
    """Signal a run's whole process group (the wrapper and the fake)."""
    try:
        os.killpg(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


class FakeClaude:
    """Mixin: a fake ``claude`` in ``<tmp>/bin`` and a state dir."""

    def setup_fake(self, tmp):
        bindir = os.path.join(tmp, "bin")
        os.makedirs(bindir, exist_ok=True)
        self.fake = os.path.join(bindir, "claude")
        with open(FAKE) as src, open(self.fake, "w") as dst:
            dst.write("#!%s\n" % sys.executable + src.read().split("\n", 1)[1])
        os.chmod(self.fake, 0o755)
        self.record = os.path.join(tmp, "record.jsonl")
        env = mock.patch.dict(os.environ, {
            "PM_HOME": os.path.join(tmp, "home"), "PM_CLAUDE_BIN": self.fake,
            "FAKE_CLAUDE_RECORD": self.record, "FAKE_ASSISTANT_MODE": ""})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self.kill_runs)
        self.foreign = []       # runs started by another process

    def kill_runs(self):
        for pid in self.foreign:
            killpg(pid)
        for pid, proc in list(squad_runtime._CHILDREN.items()):
            if proc.poll() is None:
                killpg(pid)
            proc.wait(timeout=10)
            squad_runtime._CHILDREN.pop(pid, None)

    def records(self):
        try:
            with open(self.record) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def wait_exit(self, project, rid, until):
        """Sleep until the last run's exit record appears (a cheap file
        check; a full read runs ``ps``), or ``until``."""
        run = assistant._last_run(assistant.read_state(project, rid)) or {}
        path = run.get("exit_file")
        while time.monotonic() < until:
            if path and os.path.exists(path):
                return
            time.sleep(0.01)

    def settle(self, project, rid, seconds=30):
        conn = db.connect()
        try:
            deadline = time.monotonic() + seconds
            while True:
                v = assistant.view(conn, project, rid)
                # Until the run is noticed as ended (its pid cleared).
                if v["phase"] != "running" and not v["request"]["pid"]:
                    return v
                if time.monotonic() > deadline:
                    self.fail("request %d still running" % rid)
                self.wait_exit(project, rid, min(deadline, time.monotonic()
                                                 + 0.25))
        finally:
            conn.close()


class CLICase(FakeClaude, CLITestCase):
    def setUp(self):
        super().setUp()
        self.setup_fake(self.tmp)
        self.repo = self.make_repo("demo")
        self.P = ("-p", "demo", "--repo", self.repo)
        self.ok(*self.P, "task", "add", "old", "An old task")

    def pj(self, *argv):
        return self.j(*self.P, *argv)

    def add(self, text, *extra):
        v = self.pj("request", "add", text, *extra)
        return v["request"]["id"]


class TestCLI(CLICase):
    def test_no_assistant_then_reply_and_close(self):
        rid = self.add("Why is the export blocked?", "--no-assistant")
        self.assertEqual(self.records(), [])
        v = self.pj("request", "show", str(rid))
        self.assertEqual((v["phase"], v["label"], v["request"]["status"]),
                         ("sent", "Sent to the PM", "new"))
        rows = self.pj("request", "list", "--open")["requests"]
        self.assertEqual([r["id"] for r in rows], [rid])
        self.ok(*self.P, "request", "reply", str(rid), "It waits on the API.")
        self.ok(*self.P, "request", "close", str(rid), "--status", "answered",
                "--task", "old")
        v = self.pj("request", "show", str(rid))
        self.assertEqual((v["phase"], v["request"]["reply"],
                          v["request"]["task_slugs"]),
                         ("closed", "It waits on the API.", ["old"]))
        self.assertEqual(v["pm_replies"][0]["body"], "It waits on the API.")
        self.assertEqual(self.pj("request", "list", "--open")["requests"], [])
        out = self.ok(*self.P, "request", "list")
        self.assertIn("#%d  answered" % rid, out)

    def test_ask_and_result_validate_the_schema(self):
        rid = str(self.add("x", "--no-assistant"))
        q = {"header": "Scope", "question": "Which?", "multi_select": False,
             "options": [{"label": "A", "description": "a"},
                         {"label": "B", "description": "b"}]}
        bad = [({"questions": []}, "1 to 3 questions"),
               ({"questions": [q] * 4}, "1 to 3 questions"),
               ({"questions": [dict(q, header="A long header")]},
                "longer than 12"),
               ({"questions": [dict(q, options=q["options"][:1])]},
                "2 to 4 options"),
               ({"questions": [dict(q, options=q["options"] * 3)]},
                "2 to 4 options"),
               ({"questions": [dict(q, options=[q["options"][0], {
                   "label": "Other", "description": ""}])]}, "Other"),
               ({"questions": [dict(q, multi_select="yes")]}, "true or false"),
               ({"questions": [dict(q, options=[q["options"][0]] * 2)]},
                "repeats")]
        for data, msg in bad:
            with self.subTest(msg=msg):
                _, err = self.pm_fail(*self.P, "request", "ask", rid, "--data",
                                      json.dumps(data))
                self.assertIn(msg, err)
        _, err = self.pm_fail(*self.P, "request", "ask", rid, "--data", "{x")
        self.assertIn("not valid JSON", err)
        path = os.path.join(self.tmp, "q.json")
        with open(path, "w") as f:
            json.dump({"questions": [q]}, f)
        self.assertEqual(self.pj("request", "ask", rid, "--file", path)["round"], 1)
        self.assertEqual(self.pj("request", "ask", rid, "--data",
                                 json.dumps([q]))["round"], 2)
        _, err = self.pm_fail(*self.P, "request", "ask", rid, "--file", path)
        self.assertIn("already asked 2 rounds", err)

        for data, msg in (({"tasks": []}, "understood"),
                          ({"understood": "u"}, "at least one of"),
                          ({"understood": "u", "tasks": ["nope"]}, "no task"),
                          ({"understood": "u", "tasks": ["old"]}, "from-user")):
            with self.subTest(msg=msg):
                _, err = self.pm_fail(*self.P, "request", "result", rid,
                                      "--data", json.dumps(data))
                self.assertIn(msg, err)
        self.ok(*self.P, "task", "update", "old", "--add-label", "from-user")
        _, err = self.pm_fail(*self.P, "request", "result", rid, "--data",
                              json.dumps({"understood": "u", "tasks": ["old"]}))
        self.assertIn("existed before this request", err)
        out = self.pj("request", "result", rid, "--data", json.dumps(
            {"understood": "You want X.", "instructions": ["Pause Y."]}))
        self.assertEqual(out["status"], "new")

    def test_unknown_request_and_project(self):
        self.pm_fail(*self.P, "request", "show", "99")
        self.pm_fail(*self.P, "request", "show", "abc")
        self.pm_fail("-p", "nope", "request", "list")


class TestRuntime(CLICase):
    def test_direct_result_files_a_task(self):
        rid = self.add("rename the Done lane to Shipped")
        v = self.settle("demo", rid)
        self.assertEqual((v["phase"], v["label"], v["request"]["status"]),
                         ("done", "Filed 1 task", "planned"))
        slug = "rename-done-lane-r%d" % rid
        self.assertEqual(v["request"]["task_slugs"], [slug])
        t = v["tasks"][0]
        self.assertEqual((t["title"], t["priority"], t["status"], t["undoable"]),
                         ("Rename the Done lane to Shipped", "P1", "backlog",
                          True))
        self.assertTrue(t["done_when"].startswith("Done when"))
        self.assertEqual(v["result"]["understood"],
                         "You want the Done lane renamed to Shipped.")
        self.assertIn("PM reviews the new tasks", v["next"])
        self.assertGreater(v["cost_usd"], 0)
        self.assertIsNone(v["request"]["pid"])
        self.assertEqual(db.get_task(db.connect(), "demo", slug)["labels"],
                         ["from-user"])
        # The process: the tight profile, cwd the repo, the same DB.
        rec = self.records()[0]
        argv = rec["argv"][1:]
        self.assertEqual(rec["cwd"], os.path.realpath(self.repo))
        self.assertEqual(rec["pm_db"], self.dbfile)
        self.assertEqual(argv[0], "-p")
        self.assertIn("pm -p demo request show %d --json" % rid, argv[1])
        self.assertEqual(argv[argv.index("--max-turns") + 1], "40")
        self.assertNotIn("--max-budget-usd", argv)
        self.assertNotIn("--model", argv)
        self.assertEqual(argv[argv.index("--tools") + 1], "Bash,Read,Glob,Grep")
        self.assertEqual(argv[argv.index("--allowedTools") + 1:],
                         ["Bash(pm *)", "Read", "Glob", "Grep"])
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "dontAsk")
        for a in argv:
            self.assertNotIn("dangerously", a)
            self.assertNotIn("bypassPermissions", a)

    def test_prefs_set_turns_budget_and_model(self):
        conn = db.connect()
        prefs.set_pref(conn, "project", "assistant.max_turns", 15, "demo")
        prefs.set_pref(conn, "project", "assistant.budget_usd", 0.5, "demo")
        prefs.set_pref(conn, "project", "assistant.model", "sonnet", "demo")
        conn.close()
        self.settle("demo", self.add("x"))
        argv = self.records()[0]["argv"]
        self.assertEqual(argv[argv.index("--max-turns") + 1], "15")
        self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "0.5")
        self.assertEqual(argv[argv.index("--model") + 1], "sonnet")

    def test_disabled_by_pref(self):
        self.ok(*self.P, "prefs", "set", "assistant.enabled", "false")
        v = self.pj("request", "add", "x")
        self.assertEqual(v["phase"], "sent")
        self.assertEqual(self.records(), [])

    def test_questions_then_result_after_resume(self):
        rid = self.add("rename a lane [ask]")
        v = self.settle("demo", rid)
        self.assertEqual((v["phase"], v["label"], v["request"]["status"]),
                         ("waiting", "Waiting on your answer", "working"))
        self.assertEqual(v["questions"]["round"], 1)
        qs = v["questions"]["questions"]
        self.assertEqual([q["header"] for q in qs], ["Lane", "Where"])
        self.assertEqual(self.pj("request", "list", "--open")["requests"], [])
        conn = db.connect()
        with self.assertRaisesRegex(ValueError, "Pick an answer"):
            assistant.answer(conn, "demo", rid, [{"selected": []},
                                                 {"other": "x"}])
        with self.assertRaisesRegex(ValueError, "takes one answer"):
            assistant.answer(conn, "demo", rid, [{"selected": ["Done"], "other": "y"},
                                                 {"other": "x"}])
        with self.assertRaisesRegex(ValueError, "not an option"):
            assistant.answer(conn, "demo", rid, [{"selected": ["Nope"]},
                                                 {"other": "x"}])
        assistant.answer(conn, "demo", rid, [
            {"selected": ["Review"]},
            {"selected": ["CLI", "Board"], "other": "and the docs site"}])
        conn.close()
        v = self.settle("demo", rid)
        self.assertEqual(v["phase"], "done", v["failure"])
        self.assertEqual(v["result"]["understood"],
                         "You want the Review lane renamed to Shipped.")
        recs = self.records()
        self.assertEqual(len(recs), 2)
        sid = recs[0]["argv"][recs[0]["argv"].index("--session-id") + 1]
        argv = recs[1]["argv"]
        self.assertEqual(argv[argv.index("--resume") + 1], sid)
        prompt = argv[argv.index("-p") + 1]
        self.assertIn("- Lane: Which lane should be renamed? -> Review", prompt)
        self.assertIn('Board; CLI; Other: "and the docs site"', prompt)
        answers = [m for m in v["messages"] if m["kind"] == "answers"]
        self.assertEqual(answers[0]["author"], "you")
        self.assertEqual(answers[0]["data"]["answers"][1]["selected"],
                         ["Board", "CLI"])
        conn = db.connect()
        with self.assertRaisesRegex(ValueError, "isn't waiting"):
            assistant.answer(conn, "demo", rid, [])
        conn.close()

    def test_at_most_two_rounds(self):
        rid = self.add("rename [ask2]")
        conn = db.connect()
        for round_ in (1, 2):
            v = self.settle("demo", rid)
            self.assertEqual((v["phase"], v["questions"]["round"]),
                             ("waiting", round_))
            assistant.answer(conn, "demo", rid, [{"selected": ["Done"]},
                                                 {"selected": ["CLI"]}])
        conn.close()
        v = self.settle("demo", rid)
        self.assertEqual((v["phase"], v["rounds_left"]), ("done", 0))
        self.assertIn("no rounds of questions are left",
                      self.records()[-1]["argv"][2])

    def assert_failed(self, v, reason):
        self.assertEqual((v["phase"], v["request"]["status"],
                          v["failure"]["reason"]), ("failed", "new", reason))
        self.assertTrue(v["can_retry"])
        self.assertIn("saved for the PM as you wrote it", v["failure"]["saved"])
        rows = self.pj("request", "list", "--open")["requests"]
        self.assertIn(v["request"]["id"], [r["id"] for r in rows])

    def test_crash(self):
        v = self.settle("demo", self.add("x [crash]"))
        self.assert_failed(v, "crash")
        self.assertEqual(v["label"], "Failed: the assistant crashed")
        # The exit status first, then the last stderr lines; always.
        self.assertEqual(v["failure"]["detail"], "exit status 3\n" + FAKE_ERR)

    def test_exit_status_survives_someone_else_reaping(self):
        # The old race: the process was reaped (here by the test, before
        # the read) so the server couldn't learn its exit status.
        rid = self.add("x [crash]")
        pid = rs.get_request(db.connect(), "demo", rid)["pid"]
        squad_runtime._CHILDREN.pop(pid).wait(timeout=30)
        v = self.settle("demo", rid)
        self.assert_failed(v, "crash")
        self.assertEqual(v["failure"]["detail"], "exit status 3\n" + FAKE_ERR)
        run = assistant.read_state("demo", rid)["runs"][-1]
        self.assertEqual((run["exit"], run["signal"]), (3, None))
        self.assertRegex(run["ended"], r"^\d{4}-\d\d-\d\dT")

    def test_turn_cap(self):
        v = self.settle("demo", self.add("x [turns]"))
        self.assert_failed(v, "turns")
        self.assertEqual(v["failure"]["detail"],
                         "exit status 1\nturn cap: 40 turns")

    def test_budget_cap(self):
        conn = db.connect()
        prefs.set_pref(conn, "project", "assistant.budget_usd", 0.5, "demo")
        conn.close()
        v = self.settle("demo", self.add("x [budget]"))
        self.assert_failed(v, "budget")
        self.assertEqual(v["label"], "Failed: budget cap reached")
        self.assertEqual(v["failure"]["detail"],
                         "exit status 1\nbudget cap: $0.5\nBudget exhausted")

    def test_garbage_is_retried_once_then_shown(self):
        rid = self.add("x [garbage]")
        v = self.settle("demo", rid)
        self.assert_failed(v, "malformed")
        self.assertEqual(v["failure"]["text"],
                         "I would rename the Done lane to Shipped.")
        self.assertEqual(v["failure"]["detail"], "exit status 0")
        recs = self.records()
        self.assertEqual(len(recs), 2)
        self.assertIn("--resume", recs[1]["argv"])
        self.assertIn("You ended without recording anything",
                      recs[1]["argv"][2])

    def test_nudge_can_fix_it(self):
        v = self.settle("demo", self.add("x [fixup]"))
        self.assertEqual(v["phase"], "done", v["failure"])
        self.assertEqual(len(self.records()), 2)

    def test_missing_binary_then_retry(self):
        with mock.patch.dict(os.environ, {"PM_CLAUDE_BIN": "/nonexistent/claude"}):
            v = self.pj("request", "add", "rename the lane")
        rid = v["request"]["id"]
        self.assert_failed(v, "missing")
        self.assertEqual(v["label"], "Failed: claude not found")
        self.assertIn("wasn't found", v["failure"]["message"])
        conn = db.connect()
        assistant.retry(conn, "demo", rid)
        conn.close()
        v = self.settle("demo", rid)
        self.assertEqual(v["phase"], "done")
        self.assertIn("This is a retry", self.records()[0]["argv"][2])
        conn = db.connect()
        with self.assertRaisesRegex(ValueError, "only a failed request"):
            assistant.retry(conn, "demo", rid)
        conn.close()

    def wait_started(self, rid):
        """The hanging fake's pid, once it has logged its first call."""
        deadline = time.monotonic() + 30
        while not self.records():
            self.assertLess(time.monotonic(), deadline, "the fake never ran")
            time.sleep(0.02)
        return rs.get_request(db.connect(), "demo", rid)["pid"]

    def test_dead_process_is_noticed_on_the_next_read(self):
        rid = self.add("x [hang]")
        conn = db.connect()
        v = assistant.view(conn, "demo", rid)
        self.assertEqual(v["phase"], "running")
        self.assertIn(v["activity"], ("Starting the assistant…",
                                      "The assistant is reading your request…",
                                      "The assistant is reading the board…"))
        pid = rs.get_request(conn, "demo", rid)["pid"]
        # As after a reboot: the process is gone and not our child.
        proc = squad_runtime._CHILDREN.pop(pid)
        killpg(pid)
        proc.wait(timeout=10)
        v = assistant.view(conn, "demo", rid)
        conn.close()
        self.assertEqual(v["failure"]["reason"], "lost")
        self.assert_failed(v, "lost")
        self.assertEqual(v["failure"]["detail"], NO_RECORD)

    def test_stopped_by_a_signal(self):
        rid = self.add("x [hang]")
        pid = self.wait_started(rid)
        killpg(pid, signal.SIGTERM)
        v = self.settle("demo", rid)
        self.assert_failed(v, "crash")
        self.assertEqual(v["failure"]["detail"],
                         "killed by signal SIGTERM (after SIGTERM)")

    def add_elsewhere(self, text):
        """File a request from another process that exits at once, as when
        the board server restarts while the assistant runs: this process
        settles a run it didn't start and can't reap."""
        r = subprocess.run(
            [sys.executable, "-m", "pmtool", "--json", *self.P, "request",
             "add", text], cwd=ROOT, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        v = json.loads(r.stdout)
        self.foreign.append(v["request"]["pid"])
        self.assertNotIn(v["request"]["pid"], squad_runtime._CHILDREN)
        return v["request"]["id"]

    def test_settled_by_another_process(self):
        cases = (("x [crash]", "crash", "exit status 3\n" + FAKE_ERR),
                 ("x [turns]", "turns", "exit status 1\nturn cap: 40 turns"),
                 ("x [garbage]", "malformed", "exit status 0"))
        for text, reason, detail in cases:
            with self.subTest(reason=reason):
                v = self.settle("demo", self.add_elsewhere(text))
                self.assert_failed(v, reason)
                self.assertEqual(v["failure"]["detail"], detail)

    def test_lost_while_another_process_owned_it(self):
        rid = self.add_elsewhere("x [hang]")
        pid = self.wait_started(rid)
        # A ps that fails (a loaded machine) doesn't end a live run.
        conn = db.connect()
        with mock.patch.object(squad_runtime, "cmdline", return_value=None):
            self.assertEqual(assistant.view(conn, "demo", rid)["phase"],
                             "running")
        conn.close()
        killpg(pid)
        v = self.settle("demo", rid)
        self.assert_failed(v, "lost")
        self.assertEqual(v["failure"]["detail"], NO_RECORD)

    def test_undo_drops_only_untouched_tasks(self):
        rid = self.add("x")
        self.settle("demo", rid)
        conn = db.connect()
        slug = rs.get_request(conn, "demo", rid)["task_slugs"][0]
        db.add_task(conn, "demo", "second", "Second", labels=["from-user"])
        rs.update_request(conn, "demo", rid, task_slugs=[slug, "second", "old"])
        db.update_task(conn, "demo", "second", status="in_progress")
        out = assistant.undo(conn, "demo", rid)
        self.assertEqual([t["slug"] for t in out["removed"]], [slug])
        self.assertEqual([(t["slug"], t["why"]) for t in out["kept"]],
                         [("second", "it has moved to in progress"),
                          ("old", "it wasn't filed by this request")])
        self.assertIsNone(db.get_task(conn, "demo", slug))
        v = assistant.view(conn, "demo", rid)
        self.assertEqual(v["undo"]["removed"][0]["slug"], slug)
        self.assertEqual(v["request"]["task_slugs"], ["second", "old"])
        self.assertFalse(v["can_undo"])
        conn.close()

    def test_undo_everything_withdraws(self):
        rid = self.add("x")
        self.settle("demo", rid)
        conn = db.connect()
        assistant.undo(conn, "demo", rid)
        v = assistant.view(conn, "demo", rid)
        self.assertEqual((v["request"]["status"], v["label"]),
                         ("declined", "Withdrawn"))
        with self.assertRaisesRegex(ValueError, "no filed tasks"):
            assistant.undo(conn, "demo", rid)
        conn.close()

    def test_instruction_stays_open_for_the_pm(self):
        v = self.settle("demo", self.add("stop the export work [instruction]"))
        self.assertEqual((v["phase"], v["label"], v["request"]["status"]),
                         ("done", "Passed to the PM", "new"))
        row = self.pj("request", "list", "--open")["requests"][0]
        self.assertEqual(row["instructions"], [
            "Pause work on the export page until the user says otherwise."])
        out = self.ok(*self.P, "request", "list", "--open")
        self.assertIn("instruction: Pause work", out)


class TestAPI(FakeClaude, ServerTestCase):
    def setUp(self):
        super().setUp()
        self.setup_fake(self._tmp.name)

    def post(self, path, body, status=200):
        resp, data = self.request("POST", path, body=body)
        self.assertEqual(resp.status, status, data)
        return json.loads(data)

    def test_flow(self):
        v = self.post("/api/requests", {"project": "alpha",
                                        "body": "rename a lane [ask]"}, 201)
        rid = v["request"]["id"]
        self.assertIn(v["phase"], ("running", "waiting"))
        v = self.settle("alpha", rid)
        self.assertEqual(v["phase"], "waiting")
        rows = self.get("/api/requests?project=alpha")
        self.assertEqual(rows["requests"][0]["label"], "Waiting on your answer")
        self.assertEqual(rows["settings"], {"enabled": True, "max_turns": 40,
                                            "budget_usd": None, "model": None})
        base = "/api/requests/alpha/%d" % rid
        out = self.post(base + "/answers", {"answers": [{"selected": []},
                                                        {"other": "x"}]}, 400)
        self.assertIn("Pick an answer for “Lane”", out["error"])
        v = self.post(base + "/answers", {"answers": [
            {"selected": ["Done"]}, {"selected": ["Board"]}]})
        self.assertEqual(v["phase"], "running")
        v = self.settle("alpha", rid)
        self.assertEqual(self.get(base)["phase"], "done")
        out = self.post(base + "/undo", {})
        self.assertEqual(len(out["undo"]["removed"]), 1)
        self.assertEqual(out["view"]["label"], "Withdrawn")
        self.post(base + "/retry", {}, 400)

    def test_errors(self):
        self.post("/api/requests", {"project": "nope", "body": "x"}, 404)
        out = self.post("/api/requests", {"project": "alpha", "body": " "}, 400)
        self.assertEqual(out["field"], "body")
        resp, _ = self.request("GET", "/api/requests/alpha/999")
        self.assertEqual(resp.status, 404)
        resp, _ = self.request("GET", "/api/requests?project=nope")
        self.assertEqual(resp.status, 404)


def read(name):
    return board_files.served(name)


class TestBoard(unittest.TestCase):
    def test_features_and_c(self):
        feats = board_files.features()
        self.assertEqual(feats["ask"][:2], ("ask.js", 200))
        self.assertEqual(feats["requests"][:2], ("requests.js", 201))
        js = read("ask.js")
        m = re.search(r"// `C` opens it.*?\n  \}\);", js, re.S)
        self.assertIsNotNone(m)
        for guard in ("typing(e.target)", "typing(document.activeElement)",
                      "dialog[open]", '[role="menu"]:not([hidden])',
                      "e.ctrlKey", "e.metaKey", "e.altKey", "e.isComposing",
                      "e.defaultPrevented", "e.repeat", "!canAsk()"):
            self.assertIn(guard, m.group(0))
        # Every view, not only the Board (ask-shortcut-every-view).
        self.assertNotIn("state.view", m.group(0))
        self.assertIn('api("POST", "/api/requests", Object.assign({ project: project, body: text }, extra))', js)
        self.assertIn('"Write the task myself"', js)

    def test_page_and_shortcuts(self):
        html = read("index.html")
        self.assertIn('<span aria-hidden="true">+</span> Ask the PM</button>', html)
        self.assertIn("<dt><kbd>C</kbd></dt><dd>Ask the PM", html)
        self.assertIn("<h3>Ask the PM</h3>", html)
        css = read("app.css")
        for sel in ("dialog#ask {", ".ask-q {", ".requests-panel {",
                    '.ask-status[data-tone="waiting"]'):
            self.assertIn(sel, css)

    def test_views_use_text_only(self):
        for name in ("ask.js", "ask-view.js", "requests.js"):
            self.assertNotIn("innerHTML", read(name))
        view = read("ask-view.js")
        for text in ("What the assistant understood", "Passed to the PM",
                     "Assumptions", "What happens next", "Recommended",
                     '"Other"', "Continue", "What the assistant wrote"):
            self.assertIn(text, view)

    def test_prompt_tells_the_rules(self):
        p = assistant.render_prompt("demo", 7)
        for text in ("pm -p demo request show 7 --json", "pm -p demo status --json",
                     "pm -p demo task list --json", "--label from-user",
                     "request ask 7 --data '{", "request result 7 --data '{",
                     "heredocs and pipes are refused",
                     "at most 12 characters", "recommend FIRST",
                     "Don't add an \"Other\" option", "2 rounds",
                     "start workers", "Done when"):
            self.assertIn(text, p)
        self.assertNotIn("{{", p)
        self.assertNotIn("This is a retry", p)
        self.assertIn("This is a retry", assistant.render_prompt("demo", 7, True))


if __name__ == "__main__":
    unittest.main()
