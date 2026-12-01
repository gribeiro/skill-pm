"""How long a request has waited for the PM, and when the PM last checked
(task request-wait-on-board): :func:`pmtool.request_waiting.note_pm_check`
(only the PM session counts, one throttled upsert, no event), the PM
session's state from its heartbeat, the fields in the request view and the
list rows, the reads that record a check (``pm status``, ``pm orient``,
``pm request list --open``), ``GET /api/projects/<p>/pm-check``, and the
board's lines (request-wait.js: its wordings in node, its markup in
requests.js and ask-view.js)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from pmtool import assistant, hosts, request_waiting, requests_store as rs
from tests import board_files
from tests.test_hosts import ACTORS, Base, clean_env
from tests.test_server import ServerTestCase

NODE = shutil.which("node")
SUB = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "cc-sub-0009",
       hosts.PARENT_ENV: "claude-code:cc-pm-0001"}


class Case(Base):
    def claim(self, who="pm", **extra):
        actor = hosts.detect(clean_env(dict(ACTORS[who], **extra)))
        res = hosts.claim(self.conn, "demo", actor)
        self.assertTrue(res["won"], res)
        hosts.touch(self.conn, "demo", actor)

    def note(self, who, active=True):
        env = clean_env(ACTORS[who] if isinstance(who, str) else who, active)
        return request_waiting.note_pm_check(self.conn, "demo", env)

    def count(self, table):
        return self.conn.execute("SELECT COUNT(*) FROM %s" % table
                                 ).fetchone()[0]


class NotePmCheck(Case):
    def test_only_the_pm_session_counts(self):
        self.assertIsNone(self.note("pm"))  # nobody holds the role yet
        self.claim()
        for who in ("user", "other", "worker", "assistant", "lead"):
            self.assertIsNone(self.note(who), who)
        self.assertIsNone(request_waiting.last_pm_check(self.conn, "demo"))
        ts = self.note("pm")
        self.assertEqual(ts, hosts._iso(self.clock.t))
        self.assertEqual(request_waiting.last_pm_check(self.conn, "demo"), ts)

    def test_a_sub_agent_of_the_pm_is_not_the_pm(self):
        self.claim()
        self.assertEqual(hosts.resolve(self.conn, "demo", hosts.detect(
            clean_env(SUB)))["role"], "subagent")
        self.assertIsNone(self.note(SUB))

    def test_nothing_while_hosts_are_off(self):
        self.claim()
        self.assertIsNone(self.note("pm", active=False))

    def test_one_throttled_upsert_and_no_event(self):
        self.claim()
        events = self.count("events")
        first = self.note("pm")
        self.clock.t += request_waiting.CHECK_EVERY_S - 5
        self.assertEqual(self.note("pm"), first)  # under a minute: no write
        self.clock.t += 10
        second = self.note("pm")
        self.assertNotEqual(second, first)
        self.assertEqual(request_waiting.last_pm_check(self.conn, "demo"),
                         second)
        self.assertEqual(self.count("events"), events)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM prefs WHERE key = ?",
            (request_waiting.CHECK_KEY,)).fetchone()[0], 1)

    def test_a_bad_stored_value_reads_as_none_and_never_raises(self):
        self.conn.execute("INSERT INTO prefs (scope, project, key, value,"
                          " updated) VALUES ('project', 'demo', ?, '\"x\"',"
                          " 'x')", (request_waiting.CHECK_KEY,))
        self.conn.commit()
        self.assertIsNone(request_waiting.last_pm_check(self.conn, "demo"))
        self.claim()
        self.assertEqual(self.note("pm"), hosts._iso(self.clock.t))
        self.conn.close()
        self.assertIsNone(self.note("pm"))  # a closed connection: None


class PmSession(Case):
    def state(self):
        with mock.patch.dict(os.environ, clean_env(), clear=True):
            s = request_waiting.pm_session(self.conn, "demo")
        return s and (s["state"], s["why"])

    def test_states_from_the_heartbeat(self):
        self.assertEqual(self.state(), ("gone", "none"))
        self.claim()
        self.assertEqual(self.state(), ("running", None))
        self.clock.t += (hosts.CONNECTED_MINUTES + 1) * 60
        self.assertEqual(self.state(), ("quiet", None))
        self.clock.t += hosts.PM_STALE_MINUTES * 60
        self.assertEqual(self.state(), ("gone", "stale"))

    def test_its_process_ended(self):
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        self.claim(CLAUDE_PID=str(p.pid))
        self.assertEqual(self.state(), ("gone", "ended"))

    def test_none_while_hosts_are_off(self):
        self.claim()
        with mock.patch.dict(os.environ, clean_env(active=False), clear=True):
            self.assertIsNone(request_waiting.pm_session(self.conn, "demo"))


class ViewFields(Case):
    def set_created(self, table, rid, ts):
        self.conn.execute("UPDATE %s SET created = ? WHERE id = ?" % table,
                          (ts, rid))
        self.conn.commit()

    def view(self, rid):
        with mock.patch.dict(os.environ, clean_env(), clear=True):
            return assistant.view(self.conn, "demo", rid,
                                  reconcile_first=False)

    def test_waiting_since_last_check_session_then_the_reply(self):
        rid = rs.add_request(self.conn, "demo", "Add a returns page")["id"]
        self.set_created("requests", rid, "2026-11-28T10:00:00Z")
        v = self.view(rid)
        self.assertEqual(v["pm_heard"], "waiting")
        self.assertEqual(v["pm_waiting"]["since"], "2026-11-28T10:00:00Z")
        self.assertIsNone(v["pm_checked"])
        self.assertEqual(v["pm_session"]["state"], "gone")
        self.claim()
        ts = self.note("pm")
        v = self.view(rid)
        self.assertEqual(v["pm_checked"], ts)
        self.assertEqual((v["pm_session"]["state"], v["pm_session"]["host"]),
                         ("running", "Claude Code"))
        self.assertIsNone(v["pm_reply_wait"])
        row = assistant.row(v)
        self.assertEqual((row["waiting_since"], row["pm_checked"],
                          row["pm_session"]), ("2026-11-28T10:00:00Z", ts,
                                               v["pm_session"]))
        m = rs.add_message(self.conn, "demo", rid, "On it.", author="pm")
        self.set_created("request_messages", m["id"], "2026-11-28T10:06:30Z")
        v = self.view(rid)
        self.assertEqual(v["pm_heard"], "replied")
        self.assertEqual(v["pm_reply_wait"], {"since": "2026-11-28T10:00:00Z",
                                              "at": "2026-11-28T10:06:30Z"})
        self.assertIsNone(v["pm_checked"])  # not waiting: not looked up
        self.assertEqual(assistant.row(v)["pm_reply_wait"], v["pm_reply_wait"])

    def test_reply_wait_counts_from_the_newest_message_before_it(self):
        req = {"created": "T0"}
        msgs = [{"id": 1, "author": "assistant", "created": "T1"},
                {"id": 2, "author": "pm", "created": "T2"},
                {"id": 3, "author": "you", "created": "T3", "kind": "undo"},
                {"id": 4, "author": "pm", "created": "T4"},
                {"id": 5, "author": "pm", "created": "T5"}]
        self.assertEqual(request_waiting.reply_wait(req, msgs),
                         {"since": "T3", "at": "T4"})
        self.assertEqual(request_waiting.reply_wait(req, msgs[:2]),
                         {"since": "T1", "at": "T2"})
        self.assertIsNone(request_waiting.reply_wait(req, msgs[:1]))
        self.assertEqual(request_waiting.reply_wait(
            req, [{"id": 1, "author": "pm", "created": "T1"}]),
            {"since": "T0", "at": "T1"})


class ReadsRecordACheck(Case):
    def test_status_and_request_list_open_by_the_pm(self):
        self.claim()
        rc, out, err = self.run_as("user", "status", "--json")
        self.assertEqual(rc, 0, err)
        self.assertIsNone(request_waiting.last_pm_check(self.conn, "demo"))
        rc, out, err = self.run_as("pm", "status", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(request_waiting.last_pm_check(self.conn, "demo"),
                         hosts._iso(self.clock.t))
        self.clock.t += 120
        rc, out, err = self.run_as("pm", "request", "list", "--open")
        self.assertEqual(rc, 0, err)
        self.assertEqual(request_waiting.last_pm_check(self.conn, "demo"),
                         hosts._iso(self.clock.t))
        self.clock.t += 120
        rc, out, err = self.run_as("pm", "request", "list")  # not --open
        self.assertEqual(rc, 0, err)
        self.assertNotEqual(request_waiting.last_pm_check(self.conn, "demo"),
                            hosts._iso(self.clock.t))

    def test_orient_by_the_pm(self):
        subprocess.run(["git", "init", "-q", self.plain], check=True)
        self.claim()
        rc, out, err = self.run_as("pm", "orient", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(request_waiting.last_pm_check(self.conn, "demo"),
                         hosts._iso(self.clock.t))

    def test_the_calls_are_in_the_reads(self):
        # pm status and pm orient (assistant.waiting_summary) and pm
        # request list --open read them through waiting_views.
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "pmtool", "assistant.py")) as f:
            src = f.read()
        body = src[src.index("def waiting_views"):
                   src.index("def waiting_summary")]
        self.assertIn("request_waiting.note_pm_check(conn, project)", body)
        self.assertIn("vs = waiting_views(conn, project", src)


class Route(ServerTestCase):
    def get(self, path):
        resp, data = self.request("GET", path)
        return resp.status, json.loads(data)

    def test_pm_check(self):
        st, d = self.get("/api/projects/alpha/pm-check")
        self.assertEqual(st, 200, d)
        self.assertEqual(d, {"project": "alpha", "pm_checked": None,
                             "pm_session": None})  # hosts off
        with mock.patch.dict(os.environ, {hosts.ENABLE_ENV: "1"}):
            st, d = self.get("/api/projects/alpha/pm-check")
        self.assertEqual(d["pm_session"]["state"], "gone")
        st, d = self.get("/api/projects/nope/pm-check")
        self.assertEqual(st, 404, d)


class Markup(unittest.TestCase):
    def test_the_lines_in_both_places(self):
        js = board_files.served("request-wait.js")
        for text in ('"Waiting for the PM for "', '"The PM last checked "',
                     '"No PM session has checked since you sent this"',
                     '"The PM replied after "',
                     '"No PM session is running, so nobody will read this '
                     'until you start one: "',
                     '"run /pm in your agent in this project"',
                     '"/api/projects/" + enc(p) + "/pm-check"'):
            self.assertIn(text, js)
        # Plain text: the ticking minutes are never announced.
        for live in ("aria-live", 'setAttribute("role"', "announce("):
            self.assertNotIn(live, js)
        req = board_files.served("requests.js")
        self.assertIn("ui.requestWaitLines(r, true)", req)
        self.assertIn('heardWas === "waiting" && r.pm_heard === "replied"',
                      req)
        self.assertIn('announce("Request " + r.id + ": " + heardText(r))', req)
        view = board_files.served("ask-view.js")
        self.assertIn("waitLines(v)", view)          # under the Ask status
        self.assertIn("waitLines(r, true)", view)    # Your requests
        self.assertIn("replyText(r)", view)
        # "The PM reads it on its next check and replies here." gives way
        # to the lines (and to "The PM replied after") on a sent request.
        self.assertIn('var said = v.phase === "sent" && (isWaiting(v) && '
                      '!!v.pm_session || v.pm_heard === "replied");', view)
        self.assertIn("if (!said) s.append(el(\"p\", null, v.next));", view)
        for src in (req, view):
            self.assertNotIn("hasn't picked this up yet", src)
        css = board_files.served("css/800-request-wait.css")
        self.assertIn(".req-wait-line[hidden] { display: none; }", css)
        self.assertIn("var(--warn)", css)


WORDS = r"""
import { span, waitTexts, replyText } from "./request-wait.mjs";
var now = Date.parse("2026-11-28T12:00:00Z"), m = 60000;
function at(min) { return new Date(now - min * m).toISOString(); }
function r(extra) { return Object.assign({ pm_heard: "waiting", pm_waiting: { since: at(4) } }, extra); }
var running = { state: "running", last_seen: at(3) }, quiet = { state: "quiet", last_seen: at(25) };
var out = {
  spans: [span(20000), span(4 * m), span(90 * m), span(120 * m), span(3 * 24 * 60 * m)],
  off: waitTexts(r({ pm_session: null }), now),
  checked: waitTexts(r({ pm_checked: at(2), pm_session: running }), now),
  row: waitTexts({ pm_heard: "waiting", waiting_since: at(4), pm_checked: at(0.2), pm_session: running }, now),
  same_second: waitTexts(r({ pm_checked: at(4), pm_session: running }), now),
  not_yet: waitTexts(r({ pm_checked: at(30), pm_session: running }), now),
  quiet: waitTexts(r({ pm_checked: null, pm_session: quiet }), now),
  waiting: waitTexts(r({ pm_checked: at(30), pm_session: { state: "waiting", last_seen: at(40) } }), now),
  goals_waiting: waitTexts(r({ goals: 2, pm_session: { state: "waiting", last_seen: at(40) } }), now),
  gone: waitTexts(r({ pm_session: { state: "gone", why: "none", last_seen: null } }), now),
  ended: waitTexts(r({ pm_checked: at(2), pm_session: { state: "gone", why: "ended", last_seen: at(2) } }), now),
  stale: waitTexts(r({ pm_session: { state: "gone", why: "stale", last_seen: at(75) } }), now),
  goal_gone: waitTexts(r({ goals: 3, pm_session: { state: "gone", why: "none", last_seen: null } }), now),
  goal_not_yet: waitTexts(r({ goals: 1, pm_checked: at(30), pm_session: running }), now),
  goals_quiet: waitTexts(r({ goals: 2, pm_checked: null, pm_session: quiet }), now),
  goals_checked: waitTexts(r({ goals: 2, pm_checked: at(2), pm_session: running }), now),
  goal_stale: waitTexts(r({ goals: 1, pm_session: { state: "gone", why: "stale", last_seen: at(75) } }), now),
  replied: replyText({ pm_reply_wait: { since: at(10), at: at(4) } }),
  replied_bare: replyText({}),
};
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class Wordings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        files = {
            "core.mjs": "export function el() {}\nexport function api() {}\n"
                        "export function enc(s) { return s; }\n"
                        "export function feature() {}\n",
            "request-wait.mjs": board_files.read("request-wait.js").replace(
                'from "/core.js"', 'from "./core.mjs"'),
            "run.mjs": WORDS,
        }
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], cwd=tmp,
                             capture_output=True, text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_durations(self):
        self.assertEqual(self.out["spans"], ["less than a minute", "4 min",
                                             "1 h 30 min", "2 h", "3 days"])

    def test_waiting_and_the_last_check(self):
        o = self.out
        self.assertEqual(o["off"], {"wait": "Waiting for the PM for 4 min",
                                    "check": "", "note": "", "alert": False})
        self.assertEqual(o["checked"], {
            "wait": "Waiting for the PM for 4 min",
            "check": "The PM last checked 2 min ago", "note": "",
            "alert": False})
        # Under the once-a-minute write limit (roadmap-goal-per-sprint-and-leftovers).
        self.assertEqual(o["row"]["check"], "The PM checked in the last minute")
        # A check stamped in the request's own second (both are whole
        # seconds) may have come just before it: not taken as seen, so the
        # note still says a PM reads it at its next check.
        self.assertEqual(o["same_second"]["check"],
                         "The PM last checked 4 min ago")
        self.assertEqual(o["same_second"]["note"],
                         "A PM session is running (it last ran a pm command 3 "
                         "min ago) and reads this at its next check")
        self.assertEqual(o["not_yet"], {
            "wait": "Waiting for the PM for 4 min",
            "check": "No PM session has checked since you sent this",
            "note": "A PM session is running (it last ran a pm command 3 "
                    "min ago) and reads this at its next check",
            "alert": False})
        self.assertEqual(o["quiet"]["note"],
                         "The PM session last ran a pm command 25 min ago: "
                         "it may be on long work, and reads this when it "
                         "next checks")
        self.assertEqual(o["waiting"]["note"],
                         "A PM session is running and waiting for requests: "
                         "it picks this up within a minute")
        self.assertFalse(o["waiting"]["alert"])

    def test_no_pm_session_is_unmistakable(self):
        o = self.out
        gone = ("No PM session is running, so nobody will read this until "
                "you start one: run /pm in your agent in this project")
        # With no session and no check, the alert alone says nobody has
        # checked (as for roadmap goals): no second, near-identical line.
        self.assertEqual((o["gone"]["check"], o["gone"]["note"],
                          o["gone"]["alert"]),
                         ("", gone, True))
        self.assertEqual(o["stale"]["check"], "")
        self.assertEqual((o["ended"]["check"], o["ended"]["note"]),
                         ("The PM last checked 2 min ago", gone))
        self.assertEqual(o["stale"]["note"],
                         "The PM session hasn't run a pm command for 1 h 15 "
                         "min: it may have stopped. If it has, nobody will "
                         "read this until you start one: run /pm in your "
                         "agent in this project")
        self.assertTrue(o["stale"]["alert"])

    def test_approved_roadmap_goals_have_their_own_words(self):
        """Goals were approved, not sent (design-roadmap-requests); with no
        PM session the alert alone says nobody has checked."""
        o = self.out
        self.assertEqual(o["goal_gone"], {
            "wait": "Waiting for the PM for 4 min", "check": "",
            "note": "No PM session is running, so nobody will see these goals "
                    "until you start one: run /pm in your agent in this project",
            "alert": True})
        self.assertEqual(o["goal_not_yet"], {
            "wait": "Waiting for the PM for 4 min",
            "check": "No PM session has checked since you approved this goal",
            "note": "A PM session is running (it last ran a pm command 3 min "
                    "ago) and sees this goal at its next check",
            "alert": False})
        self.assertEqual(o["goals_quiet"]["note"],
                         "The PM session last ran a pm command 25 min ago: it "
                         "may be on long work, and sees these goals when it "
                         "next checks")
        self.assertEqual(o["goals_waiting"]["note"],
                         "A PM session is running and waiting for requests: "
                         "it sees these goals within a minute")
        self.assertEqual(o["goals_checked"]["check"], "The PM last checked 2 min ago")
        self.assertEqual(o["goal_stale"]["note"],
                         "The PM session hasn't run a pm command for 1 h 15 "
                         "min: it may have stopped. If it has, nobody will see "
                         "this goal until you start one: run /pm in your agent "
                         "in this project")

    def test_the_reply(self):
        self.assertEqual(self.out["replied"], "The PM replied after 6 min")
        self.assertEqual(self.out["replied_bare"], "The PM replied")


if __name__ == "__main__":
    unittest.main()
