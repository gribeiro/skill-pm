"""A note for a stopped squad lead without waking it
(squad-note-without-waking-lead; pmtool/squad_reach.py ``kick``,
docs/squad-messages.md section 12.9).

- ``pm squad say NAME TEXT --no-wake``: stored, nobody woken, and the lead
  reads it at its next resume;
- a lead stopped on purpose (``pm squad stop``, the board's Stop) is not
  woken by a message, from an agent or from the user on the board, until
  it is started or resumed; one that ended by itself still is;
- a resume delivers the unread messages; after it a message wakes again;
- a network device's message to such a lead logs no ``lan_action``.

With the scripted fake lead of tests/test_squad_reach.py: the fake's
record file proves that no process started. No real claude session.
"""

import json
import re
import time

from pmtool import db, lan_gate, lan_passcode, lan_rules, lan_serve
from pmtool import server, squad_reach, squad_runtime
from tests.test_lan import PASSCODE
from tests.test_squad_actions import BoardActionCase
from tests.test_squad_reach import Base

HELD_CLI = ("stored: the lead was stopped on purpose and stays stopped "
            "until it is resumed (pm squad resume api)")


class HeldNoteBase(Base):
    def stopped_on_purpose(self, runs=()):
        """A lead that ran, then ``pm squad stop`` (as the PM)."""
        self.plan([[{"wait_file": self.flag("never")}]] + list(runs))
        self.launch()
        self.wait_for(lambda: "Lead run 0" in self.log_text(), what="run")
        rc, out, err = self.pm("squad", "stop", "api")
        self.assertEqual(rc, 0, err)
        self.wait_settled()
        self.assertEqual(len(self.records()), 1)

    def ended_by_itself(self, runs=()):
        self.plan([[]] + list(runs))
        self.launch()
        self.wait_settled()
        self.user("squad", "ps")  # marks it stopped (squad_exit)

    def no_wake_started(self):
        """Nothing was started for the lead: no record of a second run, no
        pending wake, no wake event."""
        time.sleep(0.5)  # a detached wake would have recorded by now
        self.wait_settled()
        self.assertEqual(len(self.records()), 1)
        self.assertIsNone(squad_reach.pending(self.conn(), "demo", "api"))
        self.assertEqual(self.events("squad_wake"), [])
        self.assertEqual(len(self.events("squad_resume")), 0)


class HeldNoteAgentTest(HeldNoteBase):
    def test_the_pms_message_to_a_lead_stopped_on_purpose_is_stored(self):
        self.stopped_on_purpose()
        self.assertTrue(squad_reach.stopped_on_purpose(self.conn(), "demo",
                                                       "api"))
        rc, out, err = self.pm("squad", "say", "api", "For your next run")
        self.assertEqual(rc, 0, err)
        self.assertIn("said in the thread of squad api (message 1); " + HELD_CLI,
                      out)
        rc, out, err = self.pm("--json", "squad", "say", "api", "And this")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["lead"], "held")
        self.no_wake_started()
        self.assertEqual(self.thread()["unread"]["lead"], 2)
        v = json.loads(self.user("--json", "squad", "thread", "api",
                                 "--no-mark"))
        self.assertEqual(v["lead"], "stopped")

    def test_no_wake_to_a_lead_that_ended_by_itself(self):
        self.ended_by_itself([[{"pm": ["squad", "say", "api", "got both"]}]])
        self.assertFalse(squad_reach.stopped_on_purpose(self.conn(), "demo",
                                                        "api"))
        rc, out, err = self.pm("squad", "say", "api", "A note", "--no-wake")
        self.assertEqual(rc, 0, err)
        self.assertIn("said in the thread of squad api (message 1); stored "
                      "without waking the lead: it reads it when it is next "
                      "resumed (pm squad resume api)", out)
        d = json.loads(self.user("--json", "squad", "say", "api", "Two",
                                 "--no-wake"))
        self.assertEqual(d["lead"], "not_woken")
        self.no_wake_started()
        # Without the flag the next message wakes it, with all three.
        self.user("squad", "say", "api", "Now wake up")
        self.wait_for(lambda: self.lead_said("got both"), what="the wake")
        self.wait_settled()
        for text in ("A note", "Two", "Now wake up"):
            self.assert_fenced(self.prompt(1), text)

    def test_no_wake_to_a_running_lead_says_it_reads_it_between_tasks(self):
        self.plan([[{"wait_file": self.flag("end")}]])
        self.launch()
        self.wait_for(lambda: "Lead run 0" in self.log_text(), what="run")
        out = self.user("squad", "say", "api", "FYI", "--no-wake")
        self.assertIn("its lead is running and reads it between tasks", out)
        self.touch("end")
        self.wait_settled()

    def test_a_stop_of_a_lead_that_had_ended_counts_as_on_purpose(self):
        self.ended_by_itself()
        rc, out, err = self.pm("squad", "stop", "api")
        self.assertEqual(rc, 0, err)
        self.assertIn("was not running; marked stopped", out)
        out = self.user("squad", "say", "api", "later")
        self.assertIn(HELD_CLI, out)
        self.no_wake_started()

    def test_a_resume_delivers_the_notes_and_clears_the_stop(self):
        self.stopped_on_purpose([
            [{"pm": ["recover", "--squad", "api"]}],
            [{"pm": ["squad", "say", "api", "woken again"]}]])
        self.pm("squad", "say", "api", "Note for later")
        self.user("squad", "say", "api", "Mine too", "--no-wake")
        self.assertEqual(len(self.records()), 1)
        rc, out, err = self.pm("squad", "resume", "api")
        self.assertEqual(rc, 0, err)
        self.wait_for(lambda: len(self.records()) == 2, what="the resume")
        self.wait_settled()
        self.assertIn("pm recover --squad api", self.prompt(1))
        seen = "\n".join(self.tool_results())
        self.assert_fenced(seen, "Note for later")
        self.assert_fenced(seen, "Mine too")
        self.assertEqual(self.thread()["unread"]["lead"], 0)
        self.assertFalse(squad_reach.stopped_on_purpose(self.conn(), "demo",
                                                        "api"))
        # It ended by itself after the resume: a message wakes it again.
        self.user("squad", "ps")
        out = self.user("squad", "say", "api", "Wake for this")
        self.assertIn("its lead had stopped: waking it up", out)
        self.wait_for(lambda: self.lead_said("woken again"), what="the wake")
        self.wait_settled()
        self.assertEqual(len(self.records()), 3)
        self.assert_fenced(self.prompt(2), "Wake for this")

    def test_a_wake_started_before_the_stop_does_not_resume(self):
        self.stopped_on_purpose()
        self.say_store("stored straight")
        rc, out, err = self.run_as({squad_reach.TOKEN_ENV: "t-1"}, "--json",
                                   "squad", "wake", "api")
        self.assertEqual(rc, 0, err)
        d = json.loads(out)
        self.assertFalse(d["woken"])
        self.assertIn("stopped on purpose", d["why"])
        self.no_wake_started()


class HeldNoteBoardTest(BoardActionCase):
    def test_the_users_message_from_the_board_is_stored_with_a_line(self):
        self.plan([[{"wait_file": self.flag("never")}]])
        self.launch()
        self.wait_for(lambda: "Lead run 0" in self.log_text(), what="run")
        st, d = self.call("stop")
        self.assertIn(st, (200, 202), d)
        self.assertEqual(self.outcome()["action"], "stop")
        self.wait_settled()
        st, d = self.call("messages", {"body": "Read this when you are back"})
        self.assertEqual(st, 201, d)
        self.assertEqual(d["lead"], "held")
        self.assertEqual(d["held"], "Stored. The lead was stopped by you and "
                                    "stays stopped. Resume it to have it "
                                    "read this.")
        self.assertEqual(d["thread"]["unread"]["lead"], 1)
        time.sleep(0.5)
        self.wait_settled()
        self.assertEqual(len(self.records()), 1)
        self.assertEqual(self.events("squad_wake"), [])

    def test_a_lead_that_ended_by_itself_is_still_woken_from_the_board(self):
        self.plan([[], [{"pm": ["squad", "say", "api", "back"]}]])
        self.launch()
        self.wait_settled()
        self.user("squad", "ps")
        st, d = self.call("messages", {"body": "wake up"})
        self.assertEqual(st, 201, d)
        self.assertIn(d["lead"], ("waking", "running"))
        self.assertNotIn("held", d)
        self.wait_for(lambda: self.lead_said("back"), what="the wake")
        self.wait_settled()


class HeldNoteDeviceTest(BoardActionCase):
    """A logged-in network device writes to a lead stopped on purpose."""

    def setUp(self):
        super().setUp()
        import os
        os.environ["PM_LAN_LOOPBACK_TEST"] = "1"
        lan_passcode.store(PASSCODE, db.now())
        self.lan = lan_serve.Lan("127.0.0.1", 0, [])
        self.lan.limiter.DELAY_S = 0
        lan_serve.attach(self.srv, self.lan, signals=False)
        self.addCleanup(lan_serve.stop, self.srv)

    def net(self, method, path, body=None, cookie=None, token=None):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.lan.port,
                                       timeout=60)
        self.addCleanup(c.close)
        h = {"Host": "127.0.0.1:%d" % self.lan.port,
             "Origin": "http://127.0.0.1:%d" % self.lan.port}
        if cookie:
            h["Cookie"] = "%s=%s" % (lan_gate.cookie_name(self.lan), cookie)
        if token:
            h[server.TOKEN_HEADER] = token
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        elif isinstance(body, str):
            body = body.encode()
            h["Content-Type"] = "application/x-www-form-urlencoded"
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        return r, r.read()

    def test_a_devices_message_to_a_lead_stopped_on_purpose(self):
        self.plan([[{"wait_file": self.flag("never")}]])
        self.launch()
        self.wait_for(lambda: "Lead run 0" in self.log_text(), what="run")
        rc, out, err = self.pm("squad", "stop", "api")
        self.assertEqual(rc, 0, err)
        self.wait_settled()
        r, _ = self.net("POST", "/login", "passcode=%s&next=/" % PASSCODE)
        self.assertEqual(r.status, 303)
        cookie = re.match(r"[^=]+=([^;]+);",
                          r.getheader("Set-Cookie")).group(1)
        _, page = self.net("GET", "/", cookie=cookie)
        tok = re.search(rb'name="pm-write-token" content="([^"]+)"',
                        page).group(1).decode()
        r, data = self.net("POST", "/api/squads/demo/api/messages",
                           {"body": "from my phone"}, cookie, tok)
        self.assertEqual(r.status, 201, data)
        d = json.loads(data)
        self.assertEqual(d["lead"], "held")
        self.assertIn("held", d)
        time.sleep(0.5)
        self.wait_settled()
        self.assertEqual(len(self.records()), 1)
        self.assertEqual(self.events(lan_rules.KIND), [])
        self.assertEqual(squad_runtime.read_state("demo", "api")
                         .get("runs")[-1]["kind"], "launch")


# ---------------------------------------------------------------- Chrome

from tests.test_squad_msg_board import (  # noqa: E402
    PROJECT as BOARD_PROJECT, SquadThreadChrome, ctrl_enter, typed)


class HeldNoteChromeTest(SquadThreadChrome):
    """The line under the message the user sent to a lead stopped on
    purpose (PM_BROWSER_TESTS=1; real key events)."""

    def test_the_line_under_the_message(self):
        import os
        from unittest import mock
        self.launched("core", "stopped")
        c = self.conn()
        db.log_event(c, BOARD_PROJECT, "squad_stop", None, {"squad": "core"})
        b = self.load("/squad/core")
        missing = os.path.join(self.b.tmp, "no-claude-here")
        with mock.patch.dict(os.environ, {"PM_CLAUDE_BIN": missing}):
            self.click(".sq-crumb-btn")
            b.wait("document.activeElement.id === 'sq-say'")
            typed(b, "Read this when you are back.")
            ctrl_enter(b)
            b.wait("!!document.querySelector('#sq-msgs .sq-held')", 5)
        self.assertEqual(
            b.js("[...document.querySelectorAll('#sq-msgs .sq-msg')].pop()"
                 ".querySelector('.sq-held').textContent"),
            squad_reach.HELD_NOTE)
        b.wait("document.getElementById('announcer').textContent"
               ".indexOf('stays stopped') >= 0", 5)
        self.assertEqual(b.js("document.getElementById('announcer')"
                              ".textContent"),
                         "Sent to squad core: stored; the lead was stopped "
                         "by you and stays stopped")
        self.assertEqual(self.events_of("squad_wake"), [])
        time.sleep(0.4)
        b.shot("thread-held-1440")
        # It stays through a poll.
        b.js("import('/squad-thread.js').then(function (m) { m.refresh(); }), 1")
        time.sleep(1.5)
        self.assertTrue(b.js("!!document.querySelector('#sq-msgs .sq-held')"))
        self.close_sheet()
        b = self.load("/squad/core", 390, 844)
        self.click(".sq-crumb-btn")
        b.wait("document.getElementById('sq-thread').open")
        time.sleep(0.4)
        b.shot("thread-held-390")
        self.close_sheet()

    def launched(self, name, status):
        import uuid
        from pmtool import squads
        squads.update_squad(self.conn(), BOARD_PROJECT, name,
                            lead_session=str(uuid.uuid4()), lead_pid=4242,
                            status=status)

    def events_of(self, kind):
        return [e for e in db.list_events(self.conn(), BOARD_PROJECT,
                                          limit=500) if e["kind"] == kind]
