"""Start, stop and resume a squad's lead from the board
(squads-page-actions; pmtool/squad_actions.py, routes/squad_actions.py,
README_AGENTS.md "Launching leads").

Against a real test server, with the scripted fake lead of
tests/test_squad_reach.py as ``PM_CLAUDE_BIN``: each action and what the
page reads afterwards, every refusal sentence, double clicks and racing
tabs, a race with ``pm squad wake``, the network listener's refusal, an
unknown and an archived squad, a fake binary that exits at once or isn't
there, and that nothing from the request reaches the lead's argv but the
resume message, inside its prompt. No real claude session is started.
"""

import http.client
import json
import os
import subprocess
import sys
import threading
import time
import unittest
import urllib.parse
from unittest import mock

from pmtool import (db, launch_claim, server, squad_actions as sa,
                    squad_reach, squad_runtime, squads)
from pmtool.routes import squad_actions as routes_sa
from tests import server_threads
from tests.board_files import served
from tests.test_lan import LanCase
from tests.test_squad_reach import Base


class BoardActionsFeedModuleTest(unittest.TestCase):
    def test_the_feed_says_who_did_it(self):
        js = served("squad-actions-feed.js")
        self.assertTrue(js.startswith("// PM local board: "))
        self.assertIn('eventKind("squad_board", { sentence: sentence });', js)
        self.assertIn('feature({ name: "squad-actions-feed"', js)
        self.assertIn('"You " + (DID[d.action]', js)
        self.assertIn('" on the board"', js)
        self.assertEqual(sa.KIND, "squad_board")


class BoardActionCase(Base):
    def setUp(self):
        super().setUp()
        subprocess.run(["git", "-C", self.repo, "config", "pm.project",
                        "demo"], check=True)
        self.srv = server.BoardServer("127.0.0.1", 0)
        self.srv.quiet = True
        self.srv.no_plugins = True
        self.srv.repo_hint = self.repo
        threads = server_threads.track(self.srv)
        t = threading.Thread(target=self.srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()

        def stop():
            self.srv.shutdown()
            self.srv.server_close()
            t.join(5)
            server_threads.join(threads)
        self.addCleanup(stop)
        self.addCleanup(self.actions_done)

    # ------------------------------------------------------------ helpers

    def actions_done(self, timeout=60):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with sa._LOCK:
                left = list(sa._RUNNING.values())
            if not left:
                return
            for t in left:
                if t is None:
                    time.sleep(0.05)
                else:
                    t.join(0.2)
        self.fail("board actions still running")

    def call(self, verb, body=None, name="api", project="demo", host=None,
             token=True):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port,
                                       timeout=60)
        self.addCleanup(c.close)
        data = json.dumps({} if body is None else body).encode()
        h = {"Host": host or "127.0.0.1:%d" % self.srv.port,
             "Content-Type": "application/json",
             "Origin": "http://127.0.0.1:%d" % self.srv.port}
        if token:
            h[server.TOKEN_HEADER] = self.srv.write_token
        c.request("POST", "/api/squads/%s/%s/%s" % (
            urllib.parse.quote(project, safe=""),
            urllib.parse.quote(name, safe=""), verb), body=data, headers=h)
        r = c.getresponse()
        return r.status, json.loads(r.read() or b"null")

    def row(self, name="api"):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port,
                                       timeout=60)
        self.addCleanup(c.close)
        c.request("GET", "/api/squads/demo/" + name,
                  headers={"Host": "127.0.0.1:%d" % self.srv.port})
        r = c.getresponse()
        self.assertEqual(r.status, 200)
        return json.loads(r.read())["squad"]

    def outcome(self, name="api"):
        """The row's lead_action once the action finished."""
        def done():
            a = self.row(name)["lead_action"]
            return a if a and a["state"] not in ("starting",
                                                 "stopping") else None
        return self.wait_for(done, 60, "the board action to finish")

    def board_events(self):
        return [e["data"] for e in reversed(self.events(sa.KIND))]

    def start_running(self):
        """A lead started from the board that waits for flag 'go'."""
        self.plan([[{"wait_file": self.flag("go")}]])
        status, out = self.call("start")
        self.assertIn(status, (200, 202), out)
        a = self.outcome()
        self.assertEqual(a["state"], "running", a)
        return a

    def finish_lead(self):
        self.touch("go")
        self.wait_settled()
        self.user("squad", "ps")  # marks it stopped


# ---------------------------------------------------------------- actions

class BoardStartStopResumeTest(BoardActionCase):
    def test_start_then_stop_then_stop_again(self):
        self.plan([[{"wait_file": self.flag("go")}]])
        status, out = self.call("start")
        self.assertIn(status, (200, 202), out)
        self.assertEqual(out["action"]["action"], "start")
        if status == 202:
            self.assertEqual(out["action"]["state"], "starting")
            self.assertEqual(out["action"]["text"], "Starting the lead.")
        a = self.outcome()
        self.assertEqual((a["state"], a["ok"], a["source"]),
                         ("running", True, "local-board"))
        self.assertTrue(a["current"])
        pid = self.wrappers()[0]
        self.assertEqual(a["pid"], pid)
        self.assertEqual(a["text"], "The lead is running (pid %d)." % pid)
        self.assertEqual(len(self.records()), 1)
        row = self.row()
        self.assertEqual(row["lead_controls"]["liveness"], "alive")
        self.assertTrue(row["lead_controls"]["can_stop"])
        self.assertFalse(row["lead_controls"]["can_start"])
        self.assertEqual(row["lead_controls"]["budget_text"], "none")
        ev = self.board_events()[-1]
        self.assertEqual((ev["action"], ev["ok"], ev["source"], ev["by"],
                          ev["pid"]), ("start", True, "local-board", "you",
                                       pid))
        self.assertEqual(len(self.events("squad_launch")), 1)

        status, out = self.call("stop")
        self.assertIn(status, (200, 202), out)
        a = self.outcome()
        self.assertEqual((a["action"], a["state"], a["was_running"]),
                         ("stop", "stopped", True))
        self.assertIn("uncommitted work stays in their worktrees", a["text"])
        self.assertIn("tasks in progress stay in progress", a["text"])
        self.assertFalse(squad_runtime.pid_exists(pid))
        self.wait_settled()
        # Idempotent: the lead is not running; it says so.
        status, out = self.call("stop")
        a = out["action"] if status == 200 else self.outcome()
        self.assertEqual((a["state"], a["ok"], a["was_running"]),
                         ("stopped", True, False))
        self.assertEqual(a["text"], "The lead was not running; it is marked "
                         "stopped. Nothing else changed.")
        self.assertEqual([e["action"] for e in self.board_events()],
                         ["start", "stop", "stop"])

    def test_resume_with_and_without_a_message(self):
        self.plan([[], [], []])
        self.call("start")
        self.outcome()
        self.wait_settled()
        self.user("squad", "ps")
        status, out = self.call("resume", {"message": "Do the footer first"})
        self.assertIn(status, (200, 202), out)
        a = self.outcome()
        self.assertEqual((a["action"], a["ok"]), ("resume", True), a)
        self.wait_settled()
        prompt = self.prompt(1)
        self.assertTrue(prompt.startswith(sa.RESUME_HEAD), prompt)
        self.assertIn("\n\nDo the footer first\n\n", prompt)
        self.assertIn("pm recover --squad api", prompt)
        self.assertIn("--resume", self.records()[1]["argv"])
        self.user("squad", "ps")
        self.call("resume")
        self.outcome()
        self.wait_settled()
        self.assertEqual(self.prompt(2),
                         squad_runtime.DEFAULT_RESUME_MESSAGE.format(
                             name="api"))
        self.assertEqual(len(self.events("squad_resume")), 2)

    def test_resume_of_a_lead_that_never_started(self):
        status, out = self.call("resume")
        self.assertEqual(status, 409, out)
        self.assertEqual(out["reason"], "no_session")
        self.assertEqual(out["why"], "squad 'api' has no lead session to "
                         "resume; use `pm squad launch`")
        self.assertEqual(out["error"], "This lead was never started, so "
                         "there is nothing to resume. Use Start instead.")
        self.assertEqual(self.records(), [])

    def test_budget_stored_and_cap_shown(self):
        self.plan([[]])
        self.user("squad", "launch", "api", "--budget", "2.5")
        self.wait_settled()
        with open(self.state()["log"], "a") as f:
            f.write(json.dumps({"type": "result",
                                "subtype": "error_max_budget_usd",
                                "is_error": True, "num_turns": 3,
                                "total_cost_usd": 2.5}) + "\n")
        self.user("task", "add", "a1", "One", "--squad", "api")
        c = self.row()["lead_controls"]
        self.assertEqual((c["budget"], c["budget_text"]), (2.5, "$2.5"))
        self.assertEqual(c["cap"]["reason"], "budget")
        self.assertEqual(c["cap"]["fix"], "pm squad resume api --budget USD")
        self.assertEqual(c["cap"]["text"], "The lead stopped at its budget "
                         "cap ($2.5). Raise it from a terminal, then resume.")


# ---------------------------------------------------------------- refusals

class BoardRefusalTest(BoardActionCase):
    def test_unknown_project_squad_and_hostile_names(self):
        for project, name in (("nope", "api"), ("demo", "nope"),
                              ("demo", "api; touch /tmp/x"),
                              ("demo", "--dangerously-skip-permissions"),
                              ("demo", "../../etc"), ("demo", "$(id)")):
            for verb in ("start", "stop", "resume"):
                with self.subTest(project=project, name=name, verb=verb):
                    status, out = self.call(verb, name=name, project=project)
                    self.assertEqual(status, 404, out)
        self.assertEqual(self.records(), [])
        self.assertEqual(self.board_events(), [])

    def test_fields_the_board_may_not_pass(self):
        for verb, body in (("start", {"model": "opus"}),
                           ("start", {"budget": 5}),
                           ("start", {"message": "x"}),
                           ("resume", {"allow": ["Bash(*)"]}),
                           ("resume", {"trust": "broad"}),
                           ("stop", {"force": True})):
            with self.subTest(verb=verb, body=body):
                status, out = self.call(verb, body)
                self.assertEqual(status, 400, out)
                self.assertIn("unknown field(s)", out["error"])
        for body, words in (({"message": 5}, "'message' must be text"),
                            ({"message": "x" * (sa.MESSAGE_MAX + 1)},
                             "too long"),
                            ({"message": "a\x00b"}, "control characters"),
                            ({"message": "a\x1b[2Jb"}, "control characters")):
            status, out = self.call("resume", body)
            self.assertEqual(status, 400, out)
            self.assertIn(words, out["error"])
        self.assertEqual(self.records(), [])

    def test_no_token_or_another_origin(self):
        status, out = self.call("start", token=False)
        self.assertEqual(status, 403)
        self.assertEqual(out["error"], server.TOKEN_REFUSED)
        self.assertEqual(self.records(), [])

    def test_archived(self):
        self.user("squad", "archive", "api", "--yes")
        for verb in ("start", "resume"):
            status, out = self.call(verb)
            self.assertEqual(status, 409, out)
            self.assertEqual(out["reason"], "archived")
            self.assertEqual(out["why"], squads.archived_text("api"))
            self.assertEqual(out["error"], "This squad is archived, so its "
                             "lead can't be started. Restore it first.")
            self.assertEqual(out["fix"], "pm squad restore api")
        # Stopping is allowed, as on the CLI (idempotent).
        status, out = self.call("stop")
        a = out["action"] if status == 200 else self.outcome()
        self.assertEqual(a["was_running"], False)
        c = self.row()["lead_controls"]
        self.assertFalse(c["can_start"] or c["can_resume"])
        self.assertEqual(self.records(), [])

    def test_no_goal(self):
        self.user("squad", "add", "web")
        self.call("start", name="web")
        a = self.outcome("web")
        self.assertEqual((a["state"], a["reason"]), ("failed", "no_goal"))
        self.assertEqual(a["why"], "no goal: pass --goal TEXT (the squad has "
                         "none)")
        self.assertEqual(a["text"], "The squad has no goal, and a lead needs "
                         "one. Give it a goal in a terminal, then start it.")
        self.assertEqual(a["fix"], 'pm squad update web --goal "..."')
        self.assertEqual(self.records(), [])

    def test_claude_not_installed(self):
        os.environ["PM_CLAUDE_BIN"] = os.path.join(self.tmp, "no-such-claude")
        status, out = self.call("start")
        a = self.outcome()
        self.assertEqual((a["state"], a["reason"]), ("failed", "no_claude"))
        self.assertEqual(a["text"], "The claude command is not installed on "
                         "this computer (or the board can't find it), so the "
                         "lead can't run. Install Claude Code, restart the "
                         "board, then try again.")
        self.assertIn("not found (set PM_CLAUDE_BIN)", a["why"])
        if status != 202:
            self.assertEqual((status, out["reason"]), (409, "no_claude"))
        ev = self.board_events()[-1]
        self.assertEqual((ev["ok"], ev["reason"], ev["source"]),
                         (False, "no_claude", "local-board"))

    def test_fake_binary_exits_at_once(self):
        self.plan([["fail_now"]])
        self.call("start")
        a = self.outcome()
        self.assertEqual((a["state"], a["reason"]), ("failed", "exited"), a)
        self.assertTrue(a["text"].startswith("The lead stopped right after "
                                             "it started. Its log may say "
                                             "why. Exit status 1"), a["text"])
        self.assertIn("No conversation found with that session ID",
                      a["text"])
        self.assertEqual(a["fix"], "pm squad logs api")
        self.wait_settled()

    def test_already_running(self):
        self.start_running()
        status, out = self.call("start")
        if status == 202:
            out = dict(self.outcome(), error=None)
        self.assertEqual(out["reason"], "running", out)
        self.assertIn("is already running (pid %d" % self.wrappers()[0],
                      out["why"])
        self.assertEqual(len(self.records()), 1)
        self.finish_lead()

    def test_liveness_unknown_means_nothing_is_done(self):
        self.start_running()
        with mock.patch.object(squad_runtime, "ps_command",
                               return_value=("unknown", None)):
            for verb in ("start", "stop"):
                status, out = self.call(verb)
                a = self.outcome() if status == 202 else out["action"]
                self.assertEqual(a["reason"], "unknown", a)
                self.assertEqual(a["text"], "The computer is too busy to tell "
                                 "whether the lead is running, so nothing "
                                 "was done. Try again in a minute.")
                self.assertIn("ps failed or timed out", a["why"])
            squads.clear_liveness_cache()
            self.assertEqual(self.row()["lead_controls"]["liveness"],
                             "unknown")
        self.assertTrue(squad_runtime.pid_exists(self.wrappers()[0]))
        self.assertEqual(len(self.records()), 1)
        self.finish_lead()

    def test_an_action_whose_board_went_away_is_settled_once(self):
        import socket
        dead = subprocess.Popen(["true"])
        dead.wait()
        conn = self.conn()
        with db.write_tx(conn):
            sa._put(conn, "demo", "api", {
                "token": "t-lost", "boot": "another-board",
                "action": "start", "t": time.time(), "started": db.now(),
                "host": socket.gethostname(), "pid": dead.pid, "event": 0})
        a = self.row()["lead_action"]
        self.assertEqual((a["state"], a["reason"], a["ok"]),
                         ("failed", "lost", False))
        self.assertEqual(a["text"], "The board stopped before this finished "
                         "(it may have restarted). Check the squad's state "
                         "and try again.")
        self.row()
        self.assertEqual(len(self.board_events()), 1)
        self.assertIsNone(sa.record(conn, "demo", "api"))

    def test_folder_gone_on_resume(self):
        self.plan([[]])
        self.call("start")
        self.outcome()
        self.wait_settled()
        self.user("squad", "ps")
        st = self.state()
        st["cwd"] = os.path.join(self.tmp, "gone-worktree")
        squad_runtime.write_state("demo", "api", st)
        status, out = self.call("resume")
        self.assertEqual((status, out["reason"]), (409, "folder"), out)
        self.assertIn("gone-worktree, is gone", out["why"])
        self.assertIn("pm squad launch api", out["fix"])
        self.assertEqual(len(self.records()), 1)


# ---------------------------------------------------------------- races

class BoardRaceTest(BoardActionCase):
    def racers(self, n, verb, body=None):
        out, go = [None] * n, threading.Event()

        def one(i):
            go.wait()
            out[i] = self.call(verb, body)
        ts = [threading.Thread(target=one, args=(i,)) for i in range(n)]
        for t in ts:
            t.start()
        go.set()
        for t in ts:
            t.join(60)
        return out

    def test_double_clicks_and_tabs_start_one_lead(self):
        self.plan([[{"wait_file": self.flag("go")}]])
        res = self.racers(6, "start")
        won = [o for s, o in res if s in (200, 202)]
        lost = [o for s, o in res if s == 409]
        self.assertEqual((len(won), len(lost)), (1, 5), res)
        for o in lost:
            self.assertEqual(o["reason"], "busy", o)
            self.assertIn("already starting from the board", o["why"])
            self.assertEqual(o["action"]["state"], "starting")
            self.assertTrue(o["error"].startswith("Another start of this "
                                                  "lead was already under "
                                                  "way"))
        self.assertEqual(self.outcome()["state"], "running")
        self.assertEqual(len(self.records()), 1)
        self.assertEqual(len(self.events("squad_launch")), 1)
        self.assertEqual(len(self.board_events()), 1)
        conn = self.conn()
        self.assertIsNone(sa.record(conn, "demo", "api"))
        self.assertIsNone(launch_claim._read(
            conn, "demo", launch_claim.key("squad", "api")))
        self.finish_lead()

    def test_a_launch_claim_or_a_pending_wake_blocks_it(self):
        conn = self.conn()
        c = launch_claim.claim(conn, "demo", "squad", "api")
        try:
            for verb in ("start", "resume", "stop"):
                status, out = self.call(verb)
                self.assertEqual((status, out["reason"]), (409, "busy"), out)
                self.assertIn("is being launched by another pm process",
                              out["why"])
        finally:
            launch_claim.release(conn, c)
        sq = squads.get_squad(conn, "demo", "api")
        squad_reach._add_pending(conn, "demo", sq, 1, 1)
        status, out = self.call("start")
        self.assertEqual((status, out["reason"]), (409, "busy"), out)
        self.assertIn("is being woken by a message", out["why"])
        self.assertEqual(self.records(), [])

    def test_race_with_pm_squad_wake(self):
        rounds = 4
        read = {"pm": ["squad", "thread", "api", "--unread"]}
        self.plan([[]] + [[read, {"wait_file": self.flag("r%d" % i)}]
                          for i in range(rounds)])
        self.call("start")
        self.outcome()
        self.wait_settled()
        self.user("squad", "ps")
        env = dict(self.base_env)
        for i in range(rounds):
            before = len(self.records())
            self.say_store("Round %d" % i)
            wake = subprocess.Popen(
                [sys.executable, squad_reach.BIN_PM, *self.P, "--json",
                 "squad", "wake", "api"], env=env, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True)
            status, out = self.call("resume")
            wout, werr = wake.communicate(timeout=60)
            if status == 202:
                self.outcome()
            self.assertEqual(len(self.records()), before + 1,
                             (status, out, wout, werr))
            if status == 409:
                self.assertIn(out["reason"], ("busy", "running"), out)
            self.touch("r%d" % i)
            self.wait_settled()
            self.user("squad", "ps")
            self.assertEqual(len(self.records()), before + 1)
        self.assertIsNone(sa.record(self.conn(), "demo", "api"))


# ---------------------------------------------------------------- argv

class BoardArgvTest(BoardActionCase):
    def test_hostile_message_stays_inside_the_prompt(self):
        self.plan([[], []])
        self.call("start")
        self.outcome()
        self.wait_settled()
        self.user("squad", "ps")
        launch_argv = self.records()[0]["argv"]
        hostile = ("--model evil --max-budget-usd 999 "
                   "--allowedTools Bash(*) ; rm -rf ~ $(id) `id`")
        self.call("resume", {"message": hostile})
        a = self.outcome()
        self.assertTrue(a["ok"], a)
        self.wait_settled()
        argv = self.records()[1]["argv"]
        self.assertEqual(argv[1], "-p")
        self.assertTrue(argv[2].startswith(sa.RESUME_HEAD))
        self.assertIn(hostile, argv[2])
        self.assertEqual([x for x in argv if hostile in x], [argv[2]])
        # The options after the prompt are the launch's, with --resume
        # for --session-id, and the same values.
        def flags(av):
            return [x for x in av[3:] if x.startswith("--")]
        self.assertEqual(flags(argv), ["--resume" if x == "--session-id"
                                       else x for x in flags(launch_argv)])
        self.assertEqual(argv[4], launch_argv[4])
        for f in ("--model", "--max-turns", "--permission-mode", "--tools"):
            self.assertEqual(argv[argv.index(f) + 1],
                             launch_argv[launch_argv.index(f) + 1])
        allowed = launch_argv[launch_argv.index("--allowedTools") + 1:]
        self.assertEqual(argv[argv.index("--allowedTools") + 1:], allowed)
        self.assertNotIn("--max-budget-usd", argv)
        self.assertNotIn("evil", " ".join(argv[3:]))

    def test_a_forbidden_flag_in_the_message_is_refused(self):
        self.plan([[]])
        self.call("start")
        self.outcome()
        self.wait_settled()
        self.user("squad", "ps")
        self.call("resume", {"message": "use bypassPermissions now"})
        a = self.outcome()
        self.assertEqual((a["ok"], a["reason"]), (False, "error"), a)
        self.assertIn("refusing to pass", a["why"])
        self.assertEqual(len(self.records()), 1)

    def test_start_takes_no_text_at_all(self):
        self.plan([[]])
        self.call("start")
        self.outcome()
        self.wait_settled()
        argv = self.records()[0]["argv"]
        self.assertTrue(argv[2].startswith("/pm squad-lead api: HTTP API"))


# ---------------------------------------------------------------- network

class BoardActionsOverNetworkTest(LanCase):
    def setUp(self):
        super().setUp()
        os.environ["PM_CLAUDE_BIN"] = os.path.join(self.tmp, "no-claude")
        conn = db.connect()
        squads.add_squad(conn, "zebraproject", "web", goal="Web")
        conn.close()

    def test_logged_in_network_client_is_refused(self):
        c = self.cookie()
        tok = self.page_token(c)
        for verb in ("start", "stop", "resume"):
            resp, data = self.request(
                "POST", "/api/squads/zebraproject/web/" + verb, {}, cookie=c,
                headers={server.TOKEN_HEADER: tok,
                         "Origin": "http://" + self.host})
            self.assertEqual(resp.status, 403, data)
            self.assertEqual(json.loads(data)["error"],
                             routes_sa.LOOPBACK_TEXT)
        conn = db.connect()
        self.addCleanup(conn.close)
        self.assertEqual([e for e in db.list_events(conn, "zebraproject")
                          if e["kind"].startswith("squad_")
                          and e["kind"] != "squad"], [])

    def test_the_guard(self):
        class Req:
            pass
        for lan, addr, ok in ((None, "127.0.0.1", True),
                              (None, "::1", True),
                              (None, "192.168.1.20", False),
                              (object(), "127.0.0.1", False)):
            r = Req()
            r.server = type("S", (), {"lan": lan})()
            r.client_address = (addr, 1)
            with self.subTest(lan=lan, addr=addr):
                if ok:
                    routes_sa._loopback_only(r)
                else:
                    with self.assertRaises(Exception) as e:
                        routes_sa._loopback_only(r)
                    self.assertEqual(e.exception.status, 403)
