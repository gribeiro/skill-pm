"""What the board says about a lead you stopped (thread-header-for-held-lead;
docs/squad-messages.md section 12.9; docs/design/squads.md section 19).

A lead stopped on purpose is not woken by a message (squad_reach.kick
returns ``held``). Before, the thread's top line still said "your next
message wakes it up"; now:

- the thread view carries ``held`` (the line under a message sent to such
  a lead), so the top line says the lead stays stopped and the line shows
  under every message it hasn't read, after a reload too;
- the squads row carries ``held``, and the Stopped sentence says a message
  is stored instead of "Writing to the squad wakes the lead";
- Needs you: an answer that goes to such a lead says it was stored (the
  POST's ``held``, the receipt under the list).

With the scripted fake lead of tests/test_squad_reach.py; no real claude.
"""

import http.client
import json
import time

from pmtool import db, needs_ask as na, server, squad_reach, squads
from tests.test_needs_ask import LAYOUT
from tests.test_squad_actions import BoardActionCase


class _Held(BoardActionCase):
    def http(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port,
                                       timeout=60)
        self.addCleanup(c.close)
        h = {"Host": "127.0.0.1:%d" % self.srv.port,
             "Origin": "http://127.0.0.1:%d" % self.srv.port}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
            h[server.TOKEN_HEADER] = self.srv.write_token
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        return r.status, json.loads(r.read() or b"null")

    def stop_on_purpose(self):
        self.plan([[{"wait_file": self.flag("never")}]])
        self.launch()
        self.wait_for(lambda: "Lead run 0" in self.log_text(), what="run")
        rc, out, err = self.pm("squad", "stop", "api")
        self.assertEqual(rc, 0, err)
        self.wait_settled()

    def thread_view(self):
        st, d = self.http("GET", "/api/squads/demo/api/messages")
        self.assertEqual(st, 200, d)
        return d

    def nothing_started(self):
        time.sleep(0.5)
        self.wait_settled()
        self.assertEqual(len(self.records()), 1)
        self.assertEqual(self.events("squad_wake"), [])


class HeldThreadViewTest(_Held):
    def test_the_thread_and_the_row_say_held(self):
        self.stop_on_purpose()
        # Said before anything is written: the top line words it.
        self.assertEqual(self.thread_view()["held"], squad_reach.HELD_NOTE)
        st, d = self.call("messages", {"body": "For when you are back"})
        self.assertEqual(st, 201, d)
        self.assertEqual(d["lead"], "held")
        self.assertEqual(d["thread"]["held"], squad_reach.HELD_NOTE)
        v = self.thread_view()
        self.assertEqual((v["lead"], v["held"]), ("stopped",
                                                  squad_reach.HELD_NOTE))
        self.assertEqual(v["unread"]["lead"], 1)
        cli = json.loads(self.user("--json", "squad", "thread", "api",
                                   "--no-mark"))
        self.assertEqual(cli["held"], squad_reach.HELD_NOTE)
        row = self.row()
        self.assertIs(row["held"], True)
        self.assertEqual(row["lead"]["state"], "stopped")
        self.nothing_started()

    def test_a_lead_that_ended_by_itself_is_not_held(self):
        self.plan([[]])
        self.launch()
        self.wait_settled()
        self.user("squad", "ps")   # marks it stopped (squad_exit)
        v = self.thread_view()
        self.assertEqual(v["lead"], "stopped")
        self.assertIsNone(v["held"])
        self.assertIs(self.row()["held"], False)

    def test_a_resume_clears_it(self):
        self.stop_on_purpose()
        self.plan([[{"wait_file": self.flag("never")}],
                   [{"wait_file": self.flag("go2")}]])
        rc, out, err = self.pm("squad", "resume", "api")
        self.assertEqual(rc, 0, err)
        self.wait_for(lambda: len(self.records()) == 2, what="the resume")
        self.assertIsNone(self.thread_view()["held"])
        self.assertIs(self.row()["held"], False)
        self.touch("go2")
        self.wait_settled()

    def test_the_view_has_held_when_the_lead_check_fails(self):
        # The thread still shows: held is None, never an error.
        v = squad_reach.extend(self.conn(), "demo", {"squad": "nope"})
        self.assertIsNone(v["held"])


class HeldNeedsYouTest(_Held):
    def test_an_answer_to_a_held_lead_is_stored(self):
        self.stop_on_purpose()
        c = self.conn()
        db.add_task(c, "demo", "api-q", "Pick a layout", squad="api")
        na.ask(c, "demo", "api-q", LAYOUT, by=na.LEAD, squad="api")
        st, d = self.http("POST", "/api/needs/demo/answer", {
            "key": "task:api-q",
            "answers": [{"selected": ["Cards"], "other": ""}]})
        self.assertEqual(st, 200, d)
        self.assertEqual(d["answer"]["lead"], "held")
        self.assertEqual(d["answer"]["held"], squad_reach.HELD_NOTE)
        sent = [r for r in d["needs"]["answered"] if r["key"] == "task:api-q"]
        self.assertEqual(len(sent), 1)
        self.assertFalse(sent[0]["read"])
        self.assertEqual(sent[0]["held"], squad_reach.HELD_NOTE)
        self.nothing_started()

    def test_an_answer_to_a_lead_that_isnt_held(self):
        self.plan([[], [{"pm": ["squad", "say", "api", "got it"]}]])
        self.launch()
        self.wait_settled()
        self.user("squad", "ps")
        c = self.conn()
        db.add_task(c, "demo", "api-q", "Pick a layout", squad="api")
        na.ask(c, "demo", "api-q", LAYOUT, by=na.LEAD, squad="api")
        st, d = self.http("POST", "/api/needs/demo/answer", {
            "key": "task:api-q",
            "answers": [{"selected": ["List"], "other": ""}]})
        self.assertEqual(st, 200, d)
        self.assertNotIn("held", d["answer"])
        sent = [r for r in d["needs"]["answered"] if r["key"] == "task:api-q"]
        self.assertIsNone(sent[0]["held"])
        self.wait_for(lambda: self.lead_said("got it"), what="the wake")
        self.wait_settled()


# ---------------------------------------------------------------- Chrome

from tests.test_squad_msg_board import (  # noqa: E402
    PROJECT as BOARD_PROJECT, SquadThreadChrome)

HELD_HEAD = ("The lead was stopped by you and stays stopped: your messages "
             "are stored; resume it to have it read them.")


class HeldThreadChromeTest(SquadThreadChrome):
    """The thread of a lead you stopped, opened fresh (PM_BROWSER_TESTS=1)."""

    def test_the_top_line_and_the_lines_after_a_reload(self):
        c = self.conn()
        squads.update_squad(c, BOARD_PROJECT, "core",
                            lead_session="5e1d0c2a-0000-4000-8000-000000000001",
                            lead_pid=4243, status="stopped")
        db.log_event(c, BOARD_PROJECT, "squad_stop", None, {"squad": "core"})
        for w, h, shot in ((1440, 900, "thread-held-reload-1440"),
                           (1024, 768, "thread-held-reload-1024"),
                           (390, 844, "thread-held-reload-390")):
            for scheme in ("light", "dark"):
                with self.subTest(w=w, scheme=scheme):
                    b = self.load("/squad/core", w, h)
                    b.cdp.call("Emulation.setEmulatedMedia", features=[
                        {"name": "prefers-color-scheme", "value": scheme}])
                    self.click(".sq-crumb-btn")
                    b.wait("document.getElementById('sq-thread').open && "
                           "!!document.querySelector('#sq-msgs .sq-msg[data-id]')", 8)
                    b.wait("!!document.querySelector('#sq-msgs .sq-held')", 8)
                    self.assertEqual(b.js("document.querySelector('#sq-lead .sq-lead-detail').textContent"),
                                     HELD_HEAD)
                    self.assertEqual(b.js("document.querySelector('#sq-lead .squad-status').textContent"),
                                     "Stopped")
                    # The PM's note the lead hasn't read: the stored line, then
                    # its receipt.
                    got = b.js("[...document.querySelectorAll('#sq-msgs .sq-msg[data-id]')].map(li => "
                               "[li.querySelector('.sq-held') && li.querySelector('.sq-held').textContent, "
                               "li.querySelector('.sq-receipt') && li.querySelector('.sq-receipt').textContent])")
                    self.assertEqual(got, [[squad_reach.HELD_NOTE, "Not read by the lead yet"]])
                    self.assertTrue(b.js("document.documentElement.scrollWidth <= window.innerWidth"))
                    self.assertTrue(b.js("(s => s.scrollWidth <= s.clientWidth + 1)"
                                         "(document.querySelector('#sq-thread .sq-sheet'))"))
                    time.sleep(0.3)
                    b.shot("%s-%s" % (shot, scheme))
                    self.close_sheet()
        # The lead resumed (it reads them): the lines go, the old top line.
        c.execute("DELETE FROM events WHERE kind = 'squad_stop'")
        c.commit()
        b = self.load("/squad/core")
        self.click(".sq-crumb-btn")
        b.wait("document.getElementById('sq-thread').open && "
               "!!document.querySelector('#sq-lead .sq-lead-detail')", 8)
        time.sleep(0.5)
        self.assertFalse(b.js("!!document.querySelector('#sq-msgs .sq-held')"))
        self.assertEqual(b.js("document.querySelector('#sq-lead .sq-lead-detail').textContent"),
                         "The lead is stopped: your next message wakes it up to read the thread.")
        self.close_sheet()
