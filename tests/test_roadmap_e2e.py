"""Plan future sprints, end to end (roadmap-docs-e2e; docs/roadmap.md).

The whole path a first user takes, across the three feature tasks
(roadmap-owner-run, roadmap-view, roadmap-handoff), with the fake product
owner (tests/fake_owner.py, never a real claude) and a simulated PM
session (a Claude Code host, hosts on with ``PM_HOSTS=1``, holding the PM
role):

vision -> the owner asks a round of questions -> your answers -> its
proposal -> a follow-up message -> you add, edit and reorder -> you approve
two of three -> the PM is woken (``pm request wait``) and led
(``needs_pm``) by exactly those two -> it acknowledges them (``pm roadmap
ack``) and the wait stops returning -> it plans them as sprints with
``--roadmap`` tasks and marks them planned -> the third stays proposed ->
a planned sprint is deleted and its goal is back to approved.

Once on the CLI (:class:`TestCLI`, always runs) and once in Chrome
(:class:`TestChrome`, ``PM_BROWSER_TESTS=1``; ``PM_SHOTS_DIR=<dir>`` keeps
the screenshots).
"""
import json
import os
import threading
import time
import unittest
from unittest import mock

from pmtool import db, request_wait
from tests.test_board_leftovers_3 import BROWSER
from tests.test_roadmap_run import Base as RunBase
from tests.test_roadmap_view import PROJECT, RoadmapChrome, ctrl_enter, typed

PM_ENV = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "e2e-pm-0001",
          "PM_HOSTS": "1"}
NOTE = "Planning these after the current sprint."


class Waiter:
    """``pm request wait`` left running, as the PM leaves it: a thread with
    its own connection; :meth:`result` is its outcome."""

    def __init__(self, path, project, timeout=20):
        self.out = None
        self.ready = threading.Event()

        def go():
            conn = db.connect(path)
            self.ready.set()
            try:
                self.out = request_wait.wait(conn, project, timeout=timeout,
                                             interval=0.05)
            finally:
                conn.close()
        self.t = threading.Thread(target=go, daemon=True)
        self.t.start()
        self.ready.wait(10)
        time.sleep(0.3)  # its first check is done: nothing waited then

    def result(self, seconds=20):
        self.t.join(seconds)
        return self.out


def to_plan_ids(n):
    return [g["id"] for g in (n or {}).get("roadmap_to_plan", [])]


class TestCLI(RunBase):
    def pm(self, *argv):
        with mock.patch.dict(os.environ, PM_ENV):
            return self.run_pm(*self.P, *argv)

    def pm_ok(self, *argv):
        rc, out, err = self.pm(*argv)
        self.assertEqual(rc, 0, "pm %s as the PM: %s" % (argv, err))
        return out

    def pm_j(self, *argv):
        return json.loads(self.pm_ok("--json", *argv))

    def wait_once(self):
        """``pm request wait --timeout 0 --json`` as the PM: (exit, json)."""
        rc, out, err = self.pm("--json", "request", "wait", "--timeout", "0")
        self.assertIn(rc, (0, 1), err)
        return rc, json.loads(out)

    def items(self):
        return {i["title"]: i for i in self.view("demo")["items"]}

    def test_the_whole_path(self):
        # 1. The vision, and the owner asks first ([ask]).
        self.vision("In six months the board works offline and on phones. "
                    "[ask]")
        self.propose()
        self.settle("demo")
        q = self.view("demo")["questions"]
        self.assertEqual(q["round"], 1)
        out = self.ok(*self.P, "roadmap", "show")
        self.assertIn("Waiting on your answers to round 1", out)
        self.assertIn("Product owner: asked round 1 of questions", out)
        # 2. Your answers, then the owner proposes a goal per answer.
        self.assertIn("pm roadmap propose sends your answers", self.ok(
            *self.P, "roadmap", "answer", "--data",
            '{"answers": [{"selected": ["Offline", "Phone"]}]}'))
        self.propose()
        self.settle("demo")
        self.assertEqual(sorted(self.items()), ["Offline sprint",
                                                "Phone sprint"])
        # 3. A follow-up message resumes the session and changes a goal.
        with mock.patch.dict(os.environ, {"FAKE_OWNER_MODE": "direct"}):
            r = self.propose("Offline covers reading and editing.")
            self.assertEqual(r["kind"], "message")
            self.settle("demo")
        it = self.items()["Revised: Offline sprint"]
        self.assertEqual(it["goal"], "Offline covers reading and editing.")
        offline = it["id"]
        # 4. You add one, edit one and reorder: three proposed goals.
        team = self.pj("roadmap", "item", "add", "Team accounts", "--goal",
                       "Several people share one board.")["item"]["id"]
        phone = self.items()["Phone sprint"]["id"]
        self.ok(*self.P, "roadmap", "item", "update", str(phone), "--title",
                "Phone first layout")
        self.ok(*self.P, "roadmap", "item", "move", str(team), "--to", "1")
        order = [i["title"] for i in self.view("demo")["items"]]
        self.assertEqual(order, ["Team accounts", "Revised: Offline sprint",
                                 "Phone first layout"])

        # 5. The PM session, before anything is approved: nothing waits.
        self.pm_ok("pm", "claim")
        self.assertEqual(self.wait_once()[0], 1)
        # 6. A running wait wakes when you approve two of the three.
        w = Waiter(self.dbfile, "demo")
        self.ok(*self.P, "roadmap", "approve", str(team), "#%d" % offline)
        got = w.result()
        self.assertEqual(got["result"], "waiting")
        self.assertEqual(to_plan_ids(got["needs_pm"]), [team, offline])
        self.assertEqual([g["title"] for g in got["needs_pm"]["roadmap_to_plan"]],
                         ["Team accounts", "Revised: Offline sprint"])
        # Already waiting: the wait returns at once, and its text names them.
        rc, out, err = self.pm("request", "wait", "--timeout", "0")
        self.assertEqual(rc, 0, err)
        self.assertIn("roadmap goal #%d approved by the user, to plan: “Team "
                      "accounts" % team, out)
        self.assertIn("Ack each roadmap goal now (pm roadmap ack ID", out)
        # Every decorated command reads it from the database itself.
        self.assertEqual(to_plan_ids(self.pm_j("next")["needs_pm"]),
                         [team, offline])
        # needs_pm leads the PM's commands with exactly those two.
        st = self.pm_j("status")
        self.assertEqual(to_plan_ids(st["needs_pm"]), [team, offline])
        self.assertEqual([g["id"] for g in st["roadmap_to_plan"]],
                         [team, offline])
        text = self.pm_ok("status")
        self.assertTrue(text.startswith(
            "Waiting on the PM, handle first: roadmap goal #%d “Team accounts”"
            " approved by the user, to plan" % team), text)
        self.assertIn("pm roadmap ack ID", text.split("\n")[0])
        # 7. The PM acknowledges them: the wait stops returning; they stay
        # in roadmap_to_plan, and the user sees the note.
        self.assertIn("acknowledged #%d, #%d" % (team, offline), self.pm_ok(
            "roadmap", "ack", str(team), str(offline), "--note", NOTE))
        rc, out = self.wait_once()
        self.assertEqual((rc, out["result"]), (1, "timeout"))
        st = self.pm_j("status")
        self.assertNotIn("needs_pm", st)
        self.assertEqual([(g["id"], g["pm_ack"]["note"])
                          for g in st["roadmap_to_plan"]],
                         [(team, NOTE), (offline, NOTE)])
        self.assertIn("[approved, seen by the PM] Team accounts",
                      self.ok(*self.P, "roadmap", "show"))
        # Acknowledging a proposed goal is refused; the user can't ack.
        rc, _, err = self.pm("roadmap", "ack", str(phone))
        self.assertEqual(rc, 2)
        self.assertIn("is proposed, not approved", err)
        _, err = self.pm_fail(*self.P, "roadmap", "ack", str(team))
        self.assertIn("is for the PM", err)

        # 8. The PM plans exactly those two, as sprints with tasks.
        for iid, sprint, slug in ((team, "Teams", "team-model"),
                                  (offline, "Offline", "offline-read")):
            self.pm_ok("sprint", "add", sprint, "--goal", "from the roadmap")
            self.pm_ok("task", "add", slug, "Work for " + sprint, "--sprint",
                       sprint, "--roadmap", str(iid), "--detail",
                       "Brief. Done when tested.")
            self.pm_ok("roadmap", "planned", str(iid), "--sprint", sprint)
        rc, _, err = self.pm("task", "add", "phone-x", "Phone", "--sprint",
                             "Teams", "--roadmap", str(phone))
        self.assertEqual(rc, 2)
        self.assertIn("is proposed, not approved", err)
        rc, _, err = self.pm("roadmap", "planned", str(phone), "--sprint",
                             "Teams")
        self.assertEqual(rc, 2)
        items = self.items()
        self.assertEqual(
            [(t, items[t]["state"], items[t]["sprint"], items[t]["tasks"])
             for t in ("Team accounts", "Phone first layout",
                       "Revised: Offline sprint")],
            [("Team accounts", "planned", "Teams", ["team-model"]),
             ("Phone first layout", "proposed", None, []),
             ("Revised: Offline sprint", "planned", "Offline",
              ["offline-read"])])
        self.assertEqual(self.pm_j("status")["roadmap_to_plan"], [])
        self.assertEqual(self.wait_once()[0], 1)
        self.assertEqual(self.pm_j("task", "show", "team-model")
                         ["roadmap_item"]["id"], team)

        # 9. The PM deletes one planned sprint (its task dropped first):
        # the goal is back to approved and to plan, and it doesn't wake
        # the PM that did it.
        self.pm_ok("task", "drop", "offline-read", "--yes")
        out = self.pm_ok("sprint", "delete", "Offline")
        self.assertIn("roadmap goal #%d is back to approved" % offline, out)
        self.assertEqual(self.items()["Revised: Offline sprint"]["state"],
                         "approved")
        self.assertEqual([g["id"] for g in self.pm_j("status")
                          ["roadmap_to_plan"]], [offline])
        self.assertEqual(self.wait_once()[0], 1)
        # 10. You change that approved goal: it waits on the PM again.
        w = Waiter(self.dbfile, "demo")
        self.ok(*self.P, "roadmap", "item", "update", str(offline), "--goal",
                "Reading offline first; editing later.")
        got = w.result()
        self.assertEqual((got["result"], to_plan_ids(got["needs_pm"])),
                         ("waiting", [offline]))
        self.pm_ok("roadmap", "ack", str(offline))
        self.assertEqual(self.wait_once()[0], 1)
        # 11. An acknowledgement can't hide a goal for long: past
        # ACK_FRESH_MINUTES, a goal still not planned waits on the PM again
        # (a full check runs at least every FULL_EVERY seconds), and a new
        # ack holds it again.
        from pmtool import roadmap as rm
        with mock.patch.object(rm, "ACK_FRESH_MINUTES", 0):
            rc, out = self.wait_once()
            self.assertEqual((rc, to_plan_ids(out["needs_pm"])), (0, [offline]))
            self.assertIn("[approved, waiting for the PM]", self.ok(
                *self.P, "roadmap", "show"))
        self.assertEqual(self.wait_once()[0], 1)
        self.assertEqual(self.items()["Phone first layout"]["state"],
                         "proposed")


class TestAckRule(unittest.TestCase):
    """roadmap.waiting_since: when an approved goal waits on the PM."""

    def test_waiting_since(self):
        from pmtool import roadmap as rm
        ws = rm.waiting_since
        self.assertEqual(ws(None, "2026-11-28T10:00:00Z"), "2026-11-28T10:00:00Z")
        self.assertEqual(ws({"ack": None, "since": "2026-11-28T11:00:00Z"}, "x"),
                         "2026-11-28T11:00:00Z")
        mark = {"ack": {"at": "2026-11-28T10:00:00Z", "note": ""}, "since": "2026-11-28T09:00:00Z"}
        self.assertIsNone(ws(mark, None, now="2026-11-28T11:59:59Z"))
        self.assertEqual(ws(mark, None, now="2026-11-28T12:00:00Z"), "2026-11-28T12:00:00Z")
        self.assertEqual(rm.ACK_FRESH_MINUTES, 120)


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class TestDocs(unittest.TestCase):
    """docs/roadmap.md, README_AGENTS.md, README.md and the skill say what
    the code does."""

    def test_every_roadmap_command_is_in_the_contract(self):
        from pmtool import cli
        from tests.test_readme import subcommand_paths
        doc = read("docs", "roadmap.md")
        paths = [" ".join(p) for p in subcommand_paths(cli.build_parser())
                 if p[:2] == ("pm", "roadmap") and len(p) > 2
                 and p[2:] != ("item",)]
        self.assertIn("pm roadmap ack", paths)
        self.assertEqual([p for p in paths if "`" + p not in doc], [])

    def test_every_action_rule_and_item_key_is_in_the_contract(self):
        from pmtool import roadmap as rm
        doc = read("docs", "roadmap.md")
        events = [l for l in doc.splitlines() if l.startswith("| `roadmap_item` |")][0]
        self.assertEqual([a for a in rm.ACTIONS if "`%s`" % a not in events], [])
        rights = doc.split("| Action | you | owner | pm | agent |", 1)[1].split("\n\n", 1)[0]
        rows = [[c.strip() for c in l.strip().strip("|").split("|")]
                for l in rights.splitlines()[2:] if l.startswith("|")]
        for action, who in rm.ALLOWED.items():
            row = [r for r in rows if "`%s`" % action in r[0] or "`item %s`" % action in r[0]]
            self.assertTrue(row, action)
            got = {w for w, c in zip(("you", "owner", "pm", "agent"), row[0][1:]) if c}
            self.assertEqual(got, set(who), action)
        # Section 3's example items carry exactly the keys an item has.
        conn = db.connect(":memory:")
        self.addCleanup(conn.close)
        db.upsert_project(conn, "demo")
        it = rm.add_item(conn, "demo", "Offline board")
        example = doc.split("## 3.", 1)[1].split("```json", 1)[1].split("```", 1)[0]
        items = json.loads(example)["items"]
        self.assertEqual([set(i) for i in items], [set(it)] * len(items))
        self.assertIn("## 14. Waking the PM, and its acknowledgement", doc)

    def test_readmes_and_skill_name_the_acknowledgement(self):
        agents, skill = read("README_AGENTS.md"), read("skills", "pm", "SKILL.md")
        self.assertIn("`pm roadmap ack ID [ID ...] [--note TEXT]`", agents)
        self.assertIn("`pm roadmap ack|planned`", agents)
        self.assertNotIn("a hook, empty until", agents)
        section = skill.split("### Roadmap goals to plan", 1)[1].split("\n## ", 1)[0]
        self.assertIn("pm roadmap ack <id>", section)
        waits = skill.split("### Requests while you work", 1)[1].split("\n### ", 1)[0]
        self.assertIn("pm roadmap ack <id>", waits)
        readme = read("README.md")
        self.assertIn("## Plan future sprints", readme)
        self.assertIn("](docs/design/shots/roadmap/roadmap-desk-light.png)", readme)
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "docs", "design", "shots", "roadmap",
                                                    "roadmap-desk-light.png")))

    def test_the_board_shows_the_acknowledgement(self):
        from tests import board_files
        # Each approved goal says whether the PM has seen it (pmLine).
        self.assertIn("it.pm_ack", board_files.read("roadmap-rows.js"))
        self.assertIn("pmLine(it)", board_files.read("roadmap-list.js"))
        self.assertIn('ack: "saw"', board_files.read("roadmap-feed.js"))


class TestScreenshotSeed(unittest.TestCase):
    """scripts/board_shots.py --roadmap: the demo roadmap README.md's
    screenshot is taken from (no Chrome)."""

    def test_seed_roadmap(self):
        import importlib.util
        import tempfile
        from pmtool import roadmap as rm
        spec = importlib.util.spec_from_file_location(
            "board_shots_e2e", os.path.join(ROOT, "scripts", "board_shots.py"))
        shots = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(shots)
        with tempfile.TemporaryDirectory() as tmp:
            path = shots.prepare_db(tmp, None, 12)
            conn = db.connect(path)
            try:
                shots.seed_roadmap(conn)
                v = rm.view(conn, shots.DEMO_PROJECT)
            finally:
                conn.close()
        self.assertEqual(v["counts"], {"proposed": 2, "approved": 1, "planned": 1, "removed": 1})
        approved = [i for i in v["items"] if i["state"] == "approved"][0]
        self.assertTrue(approved["pm_ack"]["note"])
        planned = [i for i in v["items"] if i["state"] == "planned"][0]
        self.assertEqual((planned["sprint"], planned["task_count"]), ("Phones", 3))
        self.assertIsNone(v["questions"])
        self.assertTrue(shots.parse_args(["--out", "x", "--roadmap", "--path", "/roadmap"]).roadmap)


class TestOwnerRunsEndWithTheClass(unittest.TestCase):
    """TestChrome's processes end with it, also when its setUpClass fails
    after they started (the browser sweep found 5 left in its folder,
    which it counts by command line and by working directory). The class
    cleanup of RoadmapChrome.fake_owner stops the runs this process
    started and then every process naming its folder or working in it:
    the wrappers' watchdogs, a fake's pm call, a run another process
    started, all outside squad_runtime._CHILDREN. No Chrome: the error is
    raised where the browser would start. Each stand-in ends by itself
    when this test process is gone or after 60 s."""

    STAND_IN = ("import os, sys, time\n"
                "with open(sys.argv[2], 'w') as f:\n"
                "    f.write(str(os.getpid()))\n"
                "owner, end = int(sys.argv[1]), time.monotonic() + 60\n"
                "while time.monotonic() < end:\n"
                "    try:\n"
                "        os.kill(owner, 0)\n"
                "    except ProcessLookupError:\n"
                "        break\n"
                "    time.sleep(0.1)\n")

    def start_stand_ins(self, tmp, pids):
        """Three processes in fake_owner's folder ``tmp``: one this
        process started (as a run), one in it started by another process
        that then ended (as a watchdog or a fake's pm call: command line
        outside it), one whose command line names it (working elsewhere)."""
        import subprocess
        import sys
        from pmtool import squad_runtime
        os.makedirs(os.path.join(tmp, "home", "roadmap"), exist_ok=True)
        script = os.path.join(tmp, "bin", "stand_in.py")
        with open(script, "w") as f:
            f.write(self.STAND_IN)
        me = str(os.getpid())
        run = subprocess.Popen([sys.executable, script, me, pids[0]], cwd=tmp,
                               start_new_session=True,
                               stdin=subprocess.DEVNULL)
        squad_runtime._CHILDREN[run.pid] = run
        starter = ("import subprocess, sys; subprocess.Popen(sys.argv[1:-1], "
                   "cwd=sys.argv[-1], start_new_session=True, "
                   "stdin=subprocess.DEVNULL)")
        for argv, cwd in (
                ([sys.executable, "-c", self.STAND_IN, me, pids[1]],
                 os.path.join(tmp, "home", "roadmap")),
                ([sys.executable, script, me, pids[2]], "/")):
            subprocess.run([sys.executable, "-c", starter] + argv + [cwd],
                           check=True, timeout=60, stdin=subprocess.DEVNULL)
        end = time.monotonic() + 30
        while not all(os.path.exists(p) for p in pids):
            self.assertLess(time.monotonic(), end, "stand-ins did not start")
            time.sleep(0.05)

    def test_a_failed_setup_class_leaves_nothing(self):
        import shutil
        import tempfile
        from tests import serve_procs
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out, True)
        pids = [os.path.join(out, "pid%d" % i) for i in range(3)]
        seen = {}

        def browser(case_cls, **kw):
            seen["tmp"] = os.path.dirname(os.environ["PM_HOME"])
            self.addCleanup(serve_procs.stop_in, seen["tmp"])  # if this fails
            self.start_stand_ins(seen["tmp"], pids)
            raise RuntimeError("Chrome did not start")

        class Failing(RoadmapChrome):
            __unittest_skip__ = False   # the base skips without Chrome

            def test_never_runs(self):
                pass

        result = unittest.TestResult()
        with mock.patch.dict(os.environ), \
                mock.patch("tests.test_roadmap_view.Browser", browser):
            bin_before = os.environ.get("PM_CLAUDE_BIN")
            unittest.TestSuite([Failing("test_never_runs")]).run(result)
            self.assertEqual(os.environ.get("PM_CLAUDE_BIN"), bin_before)
        self.assertEqual(len(result.errors), 1, result.errors)
        self.assertIn("Chrome did not start", result.errors[0][1])
        alive = []
        for p in pids:
            with open(p) as f:
                pid = int(f.read())
            try:
                os.kill(pid, 0)
                alive.append(pid)
            except ProcessLookupError:
                pass
        self.assertEqual(alive, [])
        self.assertEqual(serve_procs.running_in(seen["tmp"]), [])


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestChrome(RoadmapChrome):
    VISION = False

    def pm(self, *argv):
        """A pm command as the PM session, on the served database."""
        import contextlib
        import io
        from pmtool import cli
        out, err = io.StringIO(), io.StringIO()
        env = dict(PM_ENV, PM_DB=str(self.b.db_path), CLAUDE_PID=str(os.getpid()))
        with mock.patch.dict(os.environ, env), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = cli.main(["-p", PROJECT] + list(argv))
        return rc, out.getvalue(), err.getvalue()

    def pm_ok(self, *argv):
        rc, out, err = self.pm(*argv)
        self.assertEqual(rc, 0, "pm %s: %s" % (argv, err))
        return out

    def waiting(self):
        rc, out, err = self.pm("--json", "request", "wait", "--timeout", "0")
        self.assertIn(rc, (0, 1), err)
        return to_plan_ids(json.loads(out).get("needs_pm"))

    def settle(self):
        from pmtool import roadmap_run
        end = time.monotonic() + 40
        while roadmap_run.state(self.conn(), PROJECT)["state"] == "running":
            self.assertLess(time.monotonic(), end, "owner still running")
            time.sleep(0.1)

    def in_group(self, group):
        return self.b.js("[...document.querySelectorAll('.rm-group[data-group=%s] .rm-item .rm-title')]"
                         ".map(n => n.textContent)" % group)

    def test_the_whole_path(self):
        b = self.load()
        # 1. Plan future sprints with no vision: write it first.
        self.click("#rm-plan")
        b.wait("document.activeElement.id === 'rm-vision-box'")
        typed(b, "The board works offline and on phones. [ask]")
        ctrl_enter(b)
        b.wait("document.getElementById('rm-vision-text').textContent.indexOf('offline') >= 0")
        # 2. The owner asks; answer both.
        self.click("#rm-plan")
        b.wait("!!document.querySelector('#rm-dialogue .ask-q input')", 30)
        self.settle()
        for label in ("Offline", "Phone"):
            self.click("#rm-dialogue .ask-q input[value='%s']" % label)
        self.click("#rm-answer")
        b.wait("document.querySelectorAll('.rm-group[data-group=proposed] .rm-item').length === 2", 30)
        self.settle()
        # 3. A follow-up message: the owner changes a goal.
        with mock.patch.dict(os.environ, {"FAKE_OWNER_MODE": "direct"}):
            self.click("#rm-say")
            typed(b, "Offline covers reading and editing.")
            ctrl_enter(b)
            b.wait("document.body.innerText.indexOf('Revised: Offline sprint') >= 0", 30)
            self.settle()
        # 4. Add one, edit one, reorder (keyboard: to the top).
        self.click("#rm-add")
        typed(b, "Team accounts")
        key_enter = "document.querySelector('.rm-add-form').requestSubmit(), 1"
        b.js(key_enter)
        b.wait("document.body.innerText.indexOf('Team accounts') >= 0", 10)
        self.click(self.row_sel("Phone sprint", ".rm-edit"))
        b.wait("document.activeElement.classList.contains('rm-in-title')")
        typed(b, "Phone first layout")
        from tests.test_roadmap_view import arrow, key
        key(b, "Enter", vk=13, text="\r")
        b.wait("document.body.innerText.indexOf('Phone first layout') >= 0", 10)
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(self.row_sel("Team accounts", ".rm-grip")))
        arrow(b, True, mods=1 | 8)
        b.wait("document.querySelector('.rm-group[data-group=proposed] .rm-item .rm-title').textContent"
               " === 'Team accounts'", 10)
        # 5. Approve two of three (hosts on from here: the board says
        # whether the PM session has checked).
        team, offline = self.item("Team accounts")["id"], self.item("Revised: Offline sprint")["id"]
        hosts_on = mock.patch.dict(os.environ, {"PM_HOSTS": "1"})
        hosts_on.start()
        self.addCleanup(hosts_on.stop)
        self.assertEqual(self.waiting(), [])
        self.pm_ok("pm", "claim")
        for title in ("Team accounts", "Revised: Offline sprint"):
            self.click(self.row_sel(title, ".rm-approve"))
            b.wait("document.activeElement.classList.contains('rm-unapprove')", 10)
        self.assertEqual(self.in_group("approved"), ["Team accounts", "Revised: Offline sprint"])
        self.assertEqual(self.in_group("proposed"), ["Phone first layout"])
        # The group says how long they have waited, and that no PM check
        # has happened since (request-wait.js's lines, in the goals' words);
        # each goal says the PM hasn't seen it.
        wait = "(document.querySelector('.rm-group[data-group=approved] .rm-wait') || {}).innerText || ''"
        b.wait("(%s).indexOf('Waiting for the PM for') === 0" % wait, 10)
        b.wait("(%s).indexOf('No PM session has checked since you approved these goals') >= 0" % wait, 10)
        self.assertIn("Not seen by the PM yet", b.js(self.row("Team accounts") + ".innerText"))
        b.shot("roadmap-e2e-waiting-1440")
        # 6. The PM is woken by exactly those two, acknowledges them, and
        # the page shows it has seen them; the wait lines go.
        self.assertEqual(self.waiting(), [team, offline])
        self.pm_ok("roadmap", "ack", str(team), str(offline), "--note", NOTE)
        self.assertEqual(self.waiting(), [])
        b.wait("document.querySelectorAll('.rm-group[data-group=approved] .rm-pm[data-seen=yes]').length === 2", 10)
        b.wait("!document.querySelector('.rm-group[data-group=approved] .rm-wait')", 10)
        self.assertIn("Seen by the PM: " + NOTE, b.js(self.row("Team accounts") + ".innerText"))
        b.shot("roadmap-e2e-acknowledged-1440")
        # 7. It plans them as sprints with tasks; the third stays proposed.
        for iid, sprint, slug in ((team, "Teams", "team-model"), (offline, "Offline", "offline-read")):
            self.pm_ok("sprint", "add", sprint, "--goal", "from the roadmap")
            self.pm_ok("task", "add", slug, "Work for " + sprint, "--sprint", sprint, "--roadmap", str(iid),
                       "--detail", "Brief. Done when tested.")
            self.pm_ok("roadmap", "planned", str(iid), "--sprint", sprint)
        b.wait("(t => t.indexOf('Team accounts') >= 0 && t.indexOf('Revised: Offline sprint') >= 0)"
               "(document.querySelector('.rm-group[data-group=planned]').innerText)", 10)
        planned = b.js("document.querySelector('.rm-group[data-group=planned]').innerText")
        for bit in ("Team accounts", "Sprint Teams", "Revised: Offline sprint", "Sprint Offline", "1 task"):
            self.assertIn(bit, planned)
        self.assertTrue(b.js("document.querySelector('.rm-group[data-group=approved]').hidden"))
        self.assertEqual(self.in_group("proposed"), ["Phone first layout"])
        b.shot("roadmap-e2e-planned-1440")
        # 8. The PM drops a sprint's task; you delete the empty sprint from
        # the board: its goal is back to waiting for the PM, which is woken.
        self.pm_ok("task", "drop", "offline-read", "--yes")
        status = b.js("fetch('/api/sprints/%s/Offline', {method: 'DELETE', headers: {'X-PM-Token':"
                      " document.querySelector('meta[name=pm-write-token]').content}}).then(r => r.status)" % PROJECT)
        self.assertEqual(status, 200)
        b.wait("[...document.querySelectorAll('.rm-group[data-group=approved] .rm-title')]"
               ".some(n => n.textContent === 'Revised: Offline sprint')", 10)
        self.assertEqual(self.item("Revised: Offline sprint")["state"], "approved")
        b.wait("(%s).indexOf('Waiting for the PM for') === 0" % wait, 10)
        # The PM's check after it was put back shows within a tick (30 s;
        # the PM's last check is recorded at most once a minute, so the
        # test lifts that throttle).
        from pmtool import request_waiting
        with mock.patch.object(request_waiting, "CHECK_EVERY_S", 0):
            self.assertEqual(self.waiting(), [offline])
        self.assertEqual(self.b.js("document.querySelectorAll('.rm-group[data-group=approved] .rm-pm[data-seen=yes]').length"), 0)
        # Under a minute old it reads "The PM checked in the last minute".
        b.wait("/The PM (last )?checked/.test(%s)" % wait, 40)


if __name__ == "__main__":
    unittest.main()
