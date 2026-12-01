"""Is a PM there (task no-pm-session-alert-while-pm-runs,
:mod:`pmtool.pm_presence`): what the user's page is served (``GET
/api/requests/<p>/<id>``'s ``pm_session``, ``GET /api/projects/<p>/pm-check``)
and the words request-wait.js makes of it, with real ``pm`` processes for
the PM session, its host process (a ``sleep`` standing in for Claude Code's
``CLAUDE_PID``) and its ``pm request wait``.

The bug: the PM role kept the pid it was claimed with; a resumed session
(``claude --resume``: the same session id in a new process) left that pid
naming a process that had ended, so the board said "No PM session is
running" while the PM ran a command every few seconds. No real claude or
codex is started; every database is the test's temp one."""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from pmtool import db, hosts, plugin_trust, pm_presence, prefs
from tests import board_files, serve_procs
from tests.test_request_wait_code import append, copy_pm
from tests.test_server import ServerTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")
PM_ID = "cc-pm-0001"
GONE = ("No PM session is running, so nobody will read this until you "
        "start one: run /pm in your agent in this project")

WORDS = r"""
import { waitTexts } from "./request-wait.mjs";
var cases = JSON.parse(process.argv[2]), now = Date.parse(process.argv[3]);
console.log(JSON.stringify(cases.map(function (r) { return waitTexts(r, now); })));
"""


def texts(views, now=None):
    """request-wait.js's waitTexts on what the page was served."""
    tmp = tempfile.mkdtemp()
    try:
        files = {"core.mjs": "export function el() {}\nexport function "
                             "api() {}\nexport function enc(s) { return s; "
                             "}\nexport function feature() {}\n",
                 "request-wait.mjs": board_files.read(
                     "request-wait.js").replace('from "/core.js"',
                                                'from "./core.mjs"'),
                 "run.mjs": WORDS}
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run(
            [NODE, os.path.join(tmp, "run.mjs"), json.dumps(views),
             now or hosts.now()], cwd=tmp, capture_output=True, text=True,
            timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        return json.loads(res.stdout)
    finally:
        shutil.rmtree(tmp, True)


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items()
           if k not in plugin_trust.AGENT_ENVS and not k.startswith("CLAUDE")
           and k not in (hosts.PARENT_ENV, hosts.ENABLE_ENV)
           and not k.startswith("PM_REQUEST_WAIT")}
    env.update(extra)
    return env


class Presence(ServerTestCase):
    """The PM session, its host process and its waits are real processes;
    the page's data comes from the test's own board server."""

    def setUp(self):
        super().setUp()
        on = mock.patch.dict(os.environ, {hosts.ENABLE_ENV: "1"})
        on.start()
        self.addCleanup(on.stop)
        self.home = os.path.join(self._tmp.name, "home")
        os.makedirs(self.home)
        self.bin = os.path.join(ROOT, "bin", "pm")
        self.claude = self.host_process()   # the PM's Claude Code process

    # ---------------------------------------------------------- processes

    def host_process(self):
        # Ends with this test process even if it is SIGKILLed.
        p = serve_procs.proc_watch().popen(["sleep", "600"])
        self.addCleanup(lambda: p.poll() is None and (p.kill(), p.wait()))
        return p

    def env(self, who="pm", host=None, **extra):
        e = clean_env(PM_DB=self.dbfile, PM_HOME=self.home,
                      **{hosts.ENABLE_ENV: "1"})
        if who == "pm":
            e.update(CLAUDECODE="1", CLAUDE_CODE_SESSION_ID=PM_ID,
                     CLAUDE_PID=str((host or self.claude).pid))
        elif who == "other":
            e.update(CLAUDECODE="1", CLAUDE_CODE_SESSION_ID="cc-other-0002",
                     CLAUDE_PID=str((host or self.claude).pid))
        elif who == "lead":
            e.update(PM_AGENT="1", PM_SQUAD="api", CLAUDECODE="1",
                     CLAUDE_CODE_SESSION_ID="lead-0005")
        elif who == "worker":
            e.update(PM_AGENT="1", PM_WORKER_TASK="api")
        e.update(extra)
        return e

    def pm(self, *argv, who="pm", host=None, bin_pm=None, **extra):
        res = subprocess.run(
            [sys.executable, bin_pm or self.bin] + (["--json"] if argv[:1] ==
                                                    ("--json",) else []) +
            ["-p", "alpha"] + [a for a in argv if a != "--json"],
            capture_output=True, text=True, timeout=60, cwd=self._tmp.name,
            env=self.env(who, host, **extra))
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout

    def start_wait(self, bin_pm=None, timeout="120", env=None):
        argv = [sys.executable, bin_pm or self.bin, "--json", "-p", "alpha",
                "request", "wait", "--timeout", timeout, "--interval", "0.2"]
        p = subprocess.Popen(argv, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True,
                             cwd=self._tmp.name,
                             env=dict(self.env(), **(env or {})))
        self.addCleanup(lambda: p.poll() is None and (p.kill(), p.wait()))
        self.until(lambda: self.wait_rows() == [p.pid], "the wait's record")
        return p

    def wait_rows(self):
        conn = db.connect(self.dbfile)
        try:
            return sorted(r["pid"] for _, r in pm_presence._rows(conn,
                                                                 "alpha"))
        finally:
            conn.close()

    def until(self, cond, what, limit=30):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if cond():
                return
            time.sleep(0.05)
        self.fail("timed out waiting for " + what)

    def resumed(self):
        """The PM session claimed the role in a process that then ended and
        goes on in a new one (claude --resume): the situation of the bug."""
        first = self.host_process()
        self.pm("pm", "claim", host=first)
        first.kill()
        first.wait()
        self.pm("status")   # the same session, from its new process

    def age(self, minutes):
        """The PM's last command was ``minutes`` ago."""
        conn = db.connect(self.dbfile)
        old = hosts._iso(time.time() - minutes * 60)
        with conn:
            conn.execute("UPDATE host_sessions SET last_seen = ?", (old,))
            conn.execute("UPDATE pm_roles SET since = ?", (old,))
        conn.close()

    # ---------------------------------------------------------- the page

    def add_request(self):
        out = self.pm("--json", "request", "add", "Add a returns page",
                      "--no-assistant", who="user")
        return json.loads(out)["request"]["id"]

    def served(self, rid):
        """``pm_session`` as the page gets it, from both routes."""
        resp, body = self.request("GET", "/api/requests/alpha/%d" % rid)
        self.assertEqual(resp.status, 200, body)
        v = json.loads(body)
        resp, body = self.request("GET", "/api/projects/alpha/pm-check")
        check = json.loads(body)
        self.assertEqual(check["pm_session"], v["pm_session"])
        return v

    def check(self):
        resp, body = self.request("GET", "/api/projects/alpha/pm-check")
        self.assertEqual(resp.status, 200, body)
        return json.loads(body)["pm_session"]

    def say(self, rid):
        v = self.served(rid)
        return v["pm_session"], texts([v])[0]

    # ---------------------------------------------------------- the cases

    def test_b_the_bug_a_resumed_pm_between_waits_is_busy_not_nobody(self):
        self.resumed()
        p = self.start_wait()   # the PM waits, then a request wakes it
        self.assertEqual(self.check()["state"], "waiting")
        rid = self.add_request()
        out, _ = p.communicate(timeout=60)
        self.assertEqual(json.loads(out)["result"], "waiting")
        self.pm("request", "show", str(rid))  # handling it, seconds later
        s, t = self.say(rid)
        self.assertEqual((s["state"], s["why"]), ("running", None))
        self.assertFalse(t["alert"])
        # And a request sent while it handles that one (requests #24-#27).
        s, t = self.say(self.add_request())
        self.assertEqual(s["state"], "running")
        self.assertEqual(t["note"], "A PM session is running (it last ran a "
                                    "pm command just now) and reads this at "
                                    "its next check")
        self.assertNotIn(GONE, json.dumps(t))

    def test_a_a_live_wait_is_waiting(self):
        self.pm("pm", "claim")
        p = self.start_wait()
        self.age(50)    # the wait has run for a long time
        s = self.check()
        self.assertEqual((s["state"], s["why"]), ("waiting", None))
        self.assertIsNotNone(s["wait_since"])
        t = texts([{"pm_heard": "waiting", "pm_waiting": {"since":
                    hosts.now()}, "pm_session": s, "project": "alpha"}])[0]
        self.assertEqual(t["note"], "A PM session is running and waiting for "
                                    "requests: it picks this up within a "
                                    "minute")
        p.kill()

    def test_c_long_ago_and_no_wait_is_nobody(self):
        self.pm("pm", "claim")
        rid = self.add_request()
        self.age(hosts.PM_STALE_MINUTES + 1)
        s, t = self.say(rid)
        self.assertEqual((s["state"], s["why"]), ("gone", "stale"))
        self.assertTrue(t["alert"])
        self.age(25)
        s, t = self.say(rid)
        self.assertEqual(s["state"], "quiet")
        self.assertEqual(t["note"], "The PM session last ran a pm command 25 "
                                    "min ago: it may be on long work, and "
                                    "reads this when it next checks")

    def test_d_a_wait_killed_with_sigkill_is_not_waiting(self):
        self.pm("pm", "claim")
        p = self.start_wait()
        os.kill(p.pid, signal.SIGKILL)
        p.wait()
        self.assertEqual(self.wait_rows(), [p.pid])  # nothing cleaned up
        # Its start was the PM's last command, seconds ago: between waits.
        self.assertEqual(self.check()["state"], "running")
        self.age(30)
        self.assertEqual(self.check()["state"], "quiet")
        self.age(hosts.PM_STALE_MINUTES + 1)
        self.assertEqual(self.check()["why"], "stale")
        # The next wait removes the dead row.
        q = self.start_wait()
        self.assertEqual(self.wait_rows(), [q.pid])

    def test_d_a_wait_whose_host_ended_or_past_its_deadline_is_not_waiting(self):
        self.pm("pm", "claim")
        p = self.start_wait()
        conn = db.connect(self.dbfile)
        role = hosts.get_role(conn, "alpha")
        self.assertEqual(len(pm_presence.live_waits(conn, "alpha", role)), 1)
        with mock.patch.object(hosts, "_clock", lambda: time.time() + 3600 +
                               pm_presence.SLACK_S + 5):
            self.assertEqual(pm_presence.live_waits(conn, "alpha", role), [])
        with mock.patch.object(pm_presence, "_alive",
                               lambda pid: pid != self.claude.pid):
            self.assertEqual(pm_presence.live_waits(conn, "alpha", role), [])
        conn.close()
        p.kill()

    def test_e_a_wait_that_re_executes_after_a_merge_never_flashes_nobody(self):
        pmcopy = copy_pm(os.path.join(self._tmp.name, "pmcopy"))
        bin_pm = os.path.join(pmcopy, "bin", "pm")
        trace = os.path.join(self._tmp.name, "trace.txt")
        self.pm("pm", "claim", bin_pm=bin_pm)
        p = self.start_wait(bin_pm, env={"PM_REQUEST_WAIT_SETTLE_S": "0.3",
                                         "PM_REQUEST_WAIT_CODE_EVERY": "0.2",
                                         "PM_REQUEST_WAIT_TRACE": trace})
        self.age(hosts.PM_STALE_MINUTES + 1)  # only the wait says it's there
        append(os.path.join(pmcopy, "pmtool", "needs_pm.py"), "\n# merged\n")
        seen = set()

        def watching():
            seen.add(json.loads(self.request(
                "GET", "/api/projects/alpha/pm-check")[1])["pm_session"][
                    "state"])
            try:
                with open(trace, encoding="utf-8") as f:
                    return sum(1 for ln in f if ln.startswith("watching"))
            except OSError:
                return 0
        self.until(lambda: watching() >= 2, "the wait to re-execute")
        for _ in range(10):
            watching()
        self.assertIsNone(p.poll())
        self.assertEqual(seen, {"waiting"})
        self.assertEqual(self.wait_rows(), [p.pid])
        p.kill()

    def test_f_leads_and_workers_are_not_the_pm(self):
        self.pm("pm", "claim")
        rid = self.add_request()
        self.age(hosts.PM_STALE_MINUTES + 5)
        self.pm("status", who="lead")
        self.pm("task", "list", who="worker")
        self.assertEqual(self.say(rid)[0]["state"], "gone")
        # A lead's wait (it watches its own squad) is not the PM's either.
        p = subprocess.Popen(
            [sys.executable, self.bin, "-p", "alpha", "request", "wait",
             "--timeout", "30", "--interval", "0.2"], cwd=self._tmp.name,
            env=self.env("lead"), stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: p.poll() is None and (p.kill(), p.wait()))
        time.sleep(1)
        self.assertEqual(self.wait_rows(), [])
        self.assertEqual(self.say(rid)[0]["state"], "gone")

    def test_g_another_host_session_is_not_the_pm(self):
        self.pm("pm", "claim")
        rid = self.add_request()
        self.age(hosts.PM_STALE_MINUTES + 5)
        other = self.host_process()
        self.pm("status", who="other", host=other)
        p = subprocess.Popen(
            [sys.executable, self.bin, "-p", "alpha", "request", "wait",
             "--timeout", "30", "--interval", "0.2"], cwd=self._tmp.name,
            env=self.env("other", other), stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: p.poll() is None and (p.kill(), p.wait()))
        time.sleep(1)
        self.assertEqual(self.wait_rows(), [])
        s, t = self.say(rid)
        self.assertEqual((s["state"], s["why"]), ("gone", "stale"))
        self.assertTrue(t["alert"])

    def test_the_pm_whose_process_really_ended_is_nobody(self):
        self.pm("pm", "claim")
        rid = self.add_request()
        self.claude.kill()
        self.claude.wait()
        s, t = self.say(rid)
        self.assertEqual((s["state"], s["why"]), ("gone", "ended"))
        self.assertEqual((t["note"], t["alert"]), (GONE, True))

    def test_a_resumed_pm_keeps_its_role(self):
        # The same stale pid let any other session take the role as "ended".
        self.resumed()
        other = self.host_process()
        res = subprocess.run(
            [sys.executable, self.bin, "--json", "-p", "alpha", "pm",
             "claim"], capture_output=True, text=True, timeout=60,
            cwd=self._tmp.name, env=self.env("other", other))
        self.assertFalse(json.loads(res.stdout or "{}").get("won"),
                         res.stdout + res.stderr)


class Record(unittest.TestCase):
    def test_the_wait_rows_are_internal(self):
        key = pm_presence.WAIT_PREFIX + "123"
        self.assertTrue(prefs.internal(key))
        self.assertTrue(prefs.KEY_RE.match(key))

    def test_one_decision_for_every_caller(self):
        for path in ("pmtool/routes/request_wait.py", "pmtool/assistant.py"):
            with open(os.path.join(ROOT, path), encoding="utf-8") as f:
                self.assertIn("request_waiting.pm_session(", f.read(), path)
        with open(os.path.join(ROOT, "pmtool", "request_waiting.py"),
                  encoding="utf-8") as f:
            src = f.read()
        body = src[src.index("def pm_session"):src.index("def minutes_since")]
        self.assertIn("pm_presence.state(conn, project, environ)", body)
        self.assertNotIn("_alive", body)
        roadmap = board_files.served("roadmap-rows.js")
        self.assertIn('"/pm-check"', roadmap)
        self.assertIn("r.pm_session = c.pm_session;", roadmap)


if NODE is None:
    Presence = unittest.skip("node is not installed")(Presence)

if __name__ == "__main__":
    unittest.main()


# ------------------------------------------------------------ in Chrome

from tests.test_board_leftovers_3 import BROWSER, Browser  # noqa: E402

PAGE_PM = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": PM_ID}


def prepare_page(conn):
    """The demo board, with the assistant off (a sent request goes straight
    to the PM: no claude is started) and one approved roadmap goal the PM
    hasn't seen."""
    from pmtool import roadmap as rm
    prefs.set_pref(conn, "project", "assistant.enabled", False, "demo")
    item = rm.add_item(conn, "demo", "Offline mode", goal="Work offline")
    rm.approve(conn, "demo", [item["id"]])


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class InChrome(unittest.TestCase):
    """The three sentences on a request just sent through Ask the PM (real
    keys) and on the Roadmap's approved goal, as the PM's processes
    change: a live wait, between waits, nobody."""

    @classmethod
    def setUpClass(cls):
        on = mock.patch.dict(os.environ, {hosts.ENABLE_ENV: "1"})
        on.start()
        cls.addClassCleanup(on.stop)
        cls.b = Browser(cls, n_tasks=20, prepare=prepare_page)
        cls.claude = serve_procs.proc_watch().popen(["sleep", "600"])
        cls.addClassCleanup(lambda: (cls.claude.kill(), cls.claude.wait()))
        cls.waiter = serve_procs.proc_watch().popen(["sleep", "600"])  # a wait
        cls.addClassCleanup(lambda: (cls.waiter.kill(), cls.waiter.wait()))
        env = clean_env(CLAUDE_PID=str(cls.claude.pid),
                        **dict(PAGE_PM, **{hosts.ENABLE_ENV: "1"}))
        cls.env = env
        conn = db.connect(cls.b.db_path)
        try:
            res = hosts.claim(conn, "demo", hosts.detect(env))
            assert res["won"], res
        finally:
            conn.close()

    def set_state(self, state):
        conn = db.connect(self.b.db_path)
        try:
            with conn:
                conn.execute("DELETE FROM prefs WHERE key LIKE ?",
                             (pm_presence.WAIT_PREFIX + "%",))
                conn.execute("DELETE FROM prefs WHERE key = "
                             "'requests.pm_checked'")
            ago = {"waiting": 50, "running": 0.5,
                   "nobody": hosts.PM_STALE_MINUTES + 5}[state]
            with conn:
                old = hosts._iso(time.time() - ago * 60)
                conn.execute("UPDATE host_sessions SET last_seen = ?", (old,))
                conn.execute("UPDATE pm_roles SET since = ?", (old,))
            if state == "waiting":
                self.assertTrue(pm_presence.wait_started(
                    conn, "demo", 600, self.env, pid=self.waiter.pid))
        finally:
            conn.close()

    def lines(self, sel):
        return self.b.wait("(function () { var b = document.querySelector(%r);"
                           " return b && b.innerText.trim() ? {text: b.innerText,"
                           " alert: b.classList.contains('is-alert')} : null; })()"
                           % sel, 15)

    def send_request(self):
        b = self.b
        b.open("/")
        b.wait("!!document.querySelector('#board .card')", 15)
        b.key("c")
        b.wait("document.activeElement && document.activeElement.tagName === 'TEXTAREA'")
        b.cdp.call("Input.insertText", text="Add a returns page")
        b.cdp.call("Input.dispatchKeyEvent", type="rawKeyDown", key="Enter", code="Enter",
                   windowsVirtualKeyCode=13, modifiers=4)
        b.cdp.call("Input.dispatchKeyEvent", type="keyUp", key="Enter", code="Enter",
                   windowsVirtualKeyCode=13, modifiers=4)
        return self.lines("#ask .req-wait")

    def test_the_three_sentences(self):
        b = self.b
        b.size(1024, 800)
        out = os.environ.get("PM_SHOTS_DIR")
        want = {
            "waiting": ("A PM session is running and waiting for requests: it "
                        "picks this up within a minute",
                        "A PM session is running and waiting for requests: it "
                        "sees this goal within a minute", False),
            "running": ("A PM session is running (it last ran a pm command "
                        "just now) and reads this at its next check",
                        "A PM session is running (it last ran a pm command "
                        "just now) and sees this goal at its next check",
                        False),
            "nobody": ("hasn't run a pm command for 1 h 5 min: it may have "
                       "stopped. If it has, nobody will read this until you "
                       "start one: run /pm in your agent in this project",
                       "nobody will see this goal until you start one",
                       True),
        }
        for state, (req, goal, alert) in want.items():
            with self.subTest(state=state):
                self.set_state(state)
                got = self.send_request()
                self.assertIn(req, got["text"])
                self.assertEqual(got["alert"], alert)
                if not alert:
                    self.assertNotIn("nobody", got["text"])
                b.shot("presence-ask-%s" % state)
                b.key("Escape")
                b.open("/roadmap")
                got = self.lines(".rm-wait")
                self.assertIn(goal, got["text"])
                self.assertEqual(got["alert"], alert)
                b.shot("presence-roadmap-%s" % state)
        self.assertTrue(out is None or os.path.isdir(out))
