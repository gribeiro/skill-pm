"""kick() when the lead's ps gives no answer (ps-rule-leftovers;
pmtool/squad_reach.py).

A wake started then would refuse ("couldn't check whether squad 'api''s
lead ... is still running") and the thread would show it as a failed wake.
Instead kick() asks again a few times; when ps still gives no answer it
starts nothing and says so plainly in the thread (a ``lead_unknown``
notice, not ``wake_failed``); a later message asks again. A look at the thread asks ps too but starts nothing (a read
starts no agent: tests/test_lan_rules_reach.py): it drops the note, or says
the lead has stopped since and the next message wakes it.

The fake lead of tests/test_squad_reach.py is the only "claude" started.
"""

import json
import time
from unittest import mock

from pmtool import db, squad_reach, squad_runtime, squads
from tests.test_squad_reach import Base


class KickLeadUnknown(Base):
    def setUp(self):
        super().setUp()
        for name, v in (("ASK_SLEEP", 0.0), ("ASK_BUDGET_S", 1.0),
                        ("RECHECK_S", 0.0)):
            p = mock.patch.object(squad_reach, name, v)
            p.start()
            self.addCleanup(p.stop)
        # A lead that ran once and whose squad row still says running: its
        # ps is what decides (stubbed per test).
        self.plan([[]])
        self.launch()
        self.wait_settled()
        sq = squads.get_squad(self.conn(), "demo", "api")
        self.assertEqual(sq["status"], "running")

    def check(self, *answers):
        """lead_check answering ``answers`` in turn (the last repeats)."""
        seq = list(answers)

        def lead_check(pid, exit_file=None):
            return seq.pop(0) if len(seq) > 1 else seq[0]
        return mock.patch.object(squad_runtime, "lead_check",
                                 side_effect=lead_check)

    def spawn(self):
        return mock.patch.object(squad_reach, "_spawn_detached",
                                 side_effect=AssertionError("no wake"))

    def view(self):
        return squad_reach.extend(self.conn(), "demo", self.thread())

    def note(self):
        return squad_reach.unknown_note(self.conn(), "demo", "api")

    def test_no_answer_starts_no_wake_and_says_so(self):
        self.say_store("hello")
        with self.check(None) as lc, self.spawn():
            state = squad_reach.kick(self.conn(), "demo", "api")
            self.assertEqual(state, squad_reach.LEAD_UNKNOWN)
            # The first check and ASK_TRIES more.
            self.assertEqual(lc.call_count, 1 + squad_reach.ASK_TRIES)
            v = self.view()
        self.assertIsNone(squad_reach.pending(self.conn(), "demo", "api"))
        kinds = [n["kind"] for n in v["notices"]]
        self.assertEqual(kinds, ["lead_unknown"])
        self.assertNotEqual(v["lead"], "unreachable")
        self.assertEqual(self.events("squad_wake"), [])
        text = v["notices"][0]["text"]
        self.assertIn("The lead's state could not be read: ps gave no answer",
                      text)
        self.assertIn("so it was not woken. Message #1 is stored; the next "
                      "message checks again (or pm squad wake api).", text)
        self.assertNotIn("could not be woken", text)
        # pm squad thread shows it too, after the message.
        with self.check(None):
            out = self.user("squad", "thread", "api", "--no-mark")
        self.assertIn("-- The lead's state could not be read", out)

    def test_an_answer_on_a_later_try_is_used(self):
        self.say_store("hello")
        with self.check(None, None, True), self.spawn():
            self.assertEqual(squad_reach.kick(self.conn(), "demo", "api"),
                             "running")
        self.assertIsNone(self.note())
        with mock.patch.object(squad_reach, "_spawn_detached",
                               return_value=(4242, None)) as sp, \
                self.check(None, False):
            self.assertEqual(squad_reach.kick(self.conn(), "demo", "api"),
                             "waking")
        self.assertEqual(sp.call_count, 1)
        self.assertIsNone(self.note())

    def test_the_tries_are_bounded_in_time(self):
        self.say_store("hello")
        with mock.patch.object(squad_reach, "ASK_SLEEP", 0.2), \
                mock.patch.object(squad_reach, "ASK_BUDGET_S", 0.3), \
                self.check(None) as lc, self.spawn():
            t0 = time.monotonic()
            squad_reach.kick(self.conn(), "demo", "api")
        self.assertLess(time.monotonic() - t0, 5)
        self.assertEqual(lc.call_count, 2)   # the first and one more

    def test_say_tells_the_writer(self):
        with self.check(None), self.spawn():
            out = self.user("squad", "say", "api", "hi")
            d = json.loads(self.user("--json", "squad", "say", "api", "again"))
        self.assertIn("stored, but its lead's state could not be read (ps "
                      "gave no answer), so it was not woken: the next message "
                      "checks again (or pm squad wake api)", out)
        self.assertEqual(d["lead"], "unknown")
        # One note for both messages.
        self.assertEqual((self.note()["first"], self.note()["upto"]), (1, 2))

    def test_a_look_at_the_thread_asks_but_starts_nothing(self):
        self.say_store("hello")
        with self.check(None), self.spawn():
            squad_reach.kick(self.conn(), "demo", "api", repo=self.repo)
            self.view()                         # still no answer: kept
        self.assertIsNotNone(self.note())
        # Stopped now: the notice says so; nothing is started by a read.
        with mock.patch.object(squad_reach, "kick") as k, self.spawn(), \
                self.check(False):
            v = self.view()
            self.view()
        k.assert_not_called()
        self.assertTrue(self.note()["stopped"])
        notes = [n for n in v["notices"] if n["kind"] == "lead_unknown"]
        self.assertEqual(len(notes), 1)
        self.assertIn("It has stopped since: message #1 is still unread for "
                      "it; your next message wakes it (or pm squad wake api).",
                      notes[0]["text"])
        # The next message wakes it, and the note is done.
        self.say_store("again")
        with mock.patch.object(squad_reach, "_spawn_detached",
                               return_value=(4242, None)) as sp, \
                self.check(False):
            self.assertEqual(squad_reach.kick(self.conn(), "demo", "api"),
                             "waking")
        self.assertEqual(sp.call_count, 1)
        self.assertIsNone(self.note())

    def test_running_by_then_starts_nothing(self):
        self.say_store("hello")
        with self.check(None), self.spawn():
            squad_reach.kick(self.conn(), "demo", "api")
        with mock.patch.object(squad_reach, "kick") as k, self.check(True):
            self.view()
        k.assert_not_called()
        self.assertIsNone(self.note())

    def test_a_wake_since_starts_nothing_more(self):
        self.say_store("hello")
        with self.check(None), self.spawn():
            squad_reach.kick(self.conn(), "demo", "api")
        sq = squads.get_squad(self.conn(), "demo", "api")
        c = self.conn()
        db.log_event(c, "demo", squad_reach.WAKE_KIND, None, {
            "squad": "api", "squad_id": sq["id"], "ok": True, "by": "you",
            "first": 1, "upto": 1, "after": 1})
        with mock.patch.object(squad_reach, "kick") as k, self.check(False):
            self.view()
        k.assert_not_called()
        self.assertIsNone(self.note())

    def test_a_young_note_is_not_checked_again(self):
        self.say_store("hello")
        with self.check(None), self.spawn():
            squad_reach.kick(self.conn(), "demo", "api")
        with mock.patch.object(squad_reach, "RECHECK_S", 3600), \
                self.check(False) as lc:
            self.assertIsNone(squad_reach.recheck_unknown(
                self.conn(), "demo",
                squads.get_squad(self.conn(), "demo", "api")))
        lc.assert_not_called()
        self.assertIsNotNone(self.note())

    def test_wake_none_and_held_do_not_ask_again(self):
        self.say_store("hello")
        with self.check(None) as lc, self.spawn():
            self.assertEqual(squad_reach.kick(self.conn(), "demo", "api",
                                              wake=False),
                             squad_reach.NOT_WOKEN)
        self.assertEqual(lc.call_count, 1)
        self.assertIsNone(self.note())


if __name__ == "__main__":
    import unittest
    unittest.main()
