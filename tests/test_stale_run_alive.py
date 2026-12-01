"""A run open for hours wakes the PM once, and ``pm run alive`` quiets it
(pmtool/idle_slots.py "Stale runs", pmtool/stale_run_cli.py; task
stale-run-flag-wakes-pm-repeatedly).

With every slot full, a stale run used to make ``pm request wait`` return
again after each run start or finish elsewhere, for hours, for a worker
that was alive. Now: the first time a run crosses the threshold the PM is
woken once, with a ``why`` naming the run and what to do; not again for it
(another run starting or finishing is no news) until an hour passes, nor
while the PM says it saw it alive (``seen_alive_until`` in ``pm status
--json``), which ``pm run finish`` clears; when the mark lapses it wakes
once more. Free slots with ready work wake it as before; holds unchanged.
No real claude session is started."""

import os
import unittest
from unittest import mock

from pmtool import idle_slots, plugin_trust, prefs
from tests.board_files import served
from tests.test_idle_slots import LATER, Slots

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STALE = idle_slots.STALE_HOURS * 3600 + 600   # a1's run: 4 h 10 min old
WHY = ("run a1 has been open %d hours: check its processes, then `pm run "
       "alive a1 --minutes 120`, or `pm run finish a1 --outcome abandoned`"
       % idle_slots.STALE_HOURS)


class StaleRunFull(Slots):
    """max_workers 1, a1's run open (the only slot), work ready."""

    def setUp(self):
        super().setUp()
        self.ok(*self.P, "project", "set", "--max-workers", "1")

    def slots(self, d):
        return d["needs_pm"]["idle_slots"][0]

    def marks(self):
        return idle_slots.alive_marks(self.conn(), "demo")


class FirstCrossingWakesOnce(StaleRunFull):
    def test_once_then_not_after_a_restart_then_after_an_hour(self):
        self.later(STALE - 3600)  # 3 h: not stale, slot full
        self.assertEqual(self.wait_rc()[0], 1)
        self.later(STALE)
        rc, d = self.wait_rc()
        self.assertEqual(rc, 0)
        e = self.slots(d)
        self.assertEqual((e["woke_for"], e["why"], e["stale_due"]),
                         ("stale_runs", WHY, ["a1"]))
        self.assertEqual(e["stale_runs"], [{"slug": "a1", "run": 1,
                                            "hours": 4,
                                            "seen_alive_until": None}])
        self.assertEqual(self.wait_rc()[0], 1)  # told: not again
        # Another worker starts and finishes (a restart): no news.
        self.start("a2")
        self.ok(*self.P, "task", "move", "a2", "review")
        self.ok(*self.P, "run", "finish", "a2", "--outcome", "ok")
        self.later(STALE + LATER)
        self.assertEqual(self.wait_rc()[0], 1)
        # Nothing done about it for an hour: once more.
        self.later(STALE + idle_slots.REPEAT_S)
        self.assertEqual(self.wait_rc()[0], 0)
        self.assertEqual(self.wait_rc()[0], 1)

    def test_text_says_why_and_what_to_do(self):
        self.later(STALE)
        rc, out, _ = self.rc("request", "wait", "--timeout", "0")
        self.assertEqual(rc, 0, out)
        lines = out.splitlines()
        self.assertEqual(lines[0], WHY)
        self.assertEqual(lines[1], "Check each run open for hours: its "
                         "processes, then pm run alive SLUG --minutes N, or "
                         "pm run finish SLUG --outcome abandoned, then run "
                         "pm request wait again.")
        self.assertNotIn("Start a worker on each free slot", out)

    def test_status_says_it_with_the_command(self):
        self.later(STALE)
        first = self.ok(*self.P, "status").splitlines()[0]
        self.assertIn("run #1 of a1 open 4 h with no live process: pm "
                      "recover checks it, or pm run alive a1 says it is "
                      "alive", first)
        self.assertIn("Check each run open for hours", first)


class SeenAlive(StaleRunFull):
    def test_marked_alive_is_quiet_until_it_lapses(self):
        self.later(STALE)
        out = self.ok(*self.P, "run", "alive", "a1", "--minutes", "120",
                      "--note", "ps shows its claude and git processes")
        until = self.marks()["a1"]["until"]
        self.assertEqual(out.strip(), "run #1 of a1 marked alive until %s "
                         "(120 min): pm request wait won't wake you for it "
                         "as a stale run until then; pm run finish a1 ends "
                         "the mark" % idle_slots._clock(until))
        self.assertEqual(self.wait_rc()[0], 1)
        # pm status --json: next to the stale run, shown, not counted.
        d = self.pj("status")
        e = self.slots(d)
        self.assertEqual(d["needs_pm"]["count"], 0)
        self.assertIs(e["counts"], False)
        self.assertEqual(e["stale_runs"][0]["seen_alive_until"], until)
        self.assertFalse(self.ok(*self.P, "status").startswith("Waiting"))
        self.later(STALE + 119 * 60)
        self.assertEqual(self.wait_rc()[0], 1)
        self.later(STALE + 121 * 60)
        rc, d = self.wait_rc()
        self.assertEqual((rc, self.slots(d)["woke_for"]), (0, "stale_runs"))
        self.assertEqual(self.wait_rc()[0], 1)

    def test_told_then_marked_wakes_again_when_the_mark_lapses(self):
        self.later(STALE)
        self.assertEqual(self.wait_rc()[0], 0)
        self.ok(*self.P, "run", "alive", "a1", "--minutes", "30")
        self.later(STALE + 29 * 60)
        self.assertEqual(self.wait_rc()[0], 1)
        self.later(STALE + 31 * 60)  # well within the hour since told
        self.assertEqual(self.wait_rc()[0], 0)

    def test_json_event_and_finish_clears_it(self):
        self.later(STALE)
        d = self.pj("run", "alive", "a1")
        self.assertEqual((d["slug"], d["run"], d["minutes"], d["by"],
                          d["hours_open"], d["note"]),
                         ("a1", 1, idle_slots.ALIVE_DEFAULT_MINUTES, "you",
                          4, None))
        self.assertEqual(d["seen_alive_until"],
                         self.marks()["a1"]["until"])
        ev = self.pj("log")["events"][0]
        self.assertEqual((ev["kind"], ev["data"]["run"],
                          ev["data"]["minutes"]),
                         ("run_alive", 1, idle_slots.ALIVE_DEFAULT_MINUTES))
        self.assertTrue(prefs.internal(idle_slots.ALIVE_KEY))
        self.ok(*self.P, "task", "move", "a1", "review")
        self.ok(*self.P, "run", "finish", "a1", "--outcome", "ok")
        self.assertEqual(self.marks(), {})

    def test_a_new_run_on_the_task_is_not_covered(self):
        self.later(STALE)
        self.ok(*self.P, "run", "alive", "a1", "--minutes", "240")
        self.ok(*self.P, "run", "start", "a1", "--force")  # run #2
        self.later(2 * STALE)
        e = self.slots(self.pj("status"))
        self.assertEqual(e["stale_runs"][0]["run"], 2)
        self.assertIsNone(e["stale_runs"][0]["seen_alive_until"])

    def test_limits_and_refusals(self):
        self.later(STALE)
        for bad in (["--minutes", "0"],
                    ["--minutes", str(idle_slots.ALIVE_MAX_MINUTES + 1)],
                    ["--note", "x" * (idle_slots.REASON_MAX + 1)]):
            self.pm_fail(*self.P, "run", "alive", "a1", *bad)
        out, err = self.pm_fail(*self.P, "run", "alive", "a2")
        self.assertIn("has no open run", err)
        with mock.patch.dict(os.environ, {plugin_trust.AGENT_ENV: "1",
                                          "PM_WORKER_TASK": "a2"}):
            rc, out, err = self.run_pm(*self.P, "run", "alive", "a1")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("pm run alive", err)
        self.assertEqual(self.marks(), {})
        self.ok(*self.P, "run", "alive", "a1", "--minutes",
                str(idle_slots.ALIVE_MAX_MINUTES))


class FreeSlotsUnchanged(Slots):
    """max_workers 6: a1's stale run aside, five slots are free."""

    def test_free_slots_wake_as_before_with_or_without_a_mark(self):
        self.later(STALE)
        self.ok(*self.P, "run", "alive", "a1")
        rc, d = self.wait_rc()
        e = d["needs_pm"]["idle_slots"][0]
        self.assertEqual((rc, e["woke_for"], e["free"]),
                         (0, "free_slots", 5))
        self.assertEqual(e["why"], idle_slots.facts(e))
        self.assertIsNotNone(e["stale_runs"][0]["seen_alive_until"])
        self.assertEqual(self.wait_rc()[0], 1)  # once per situation

    def test_a_hold_still_quiets_it(self):
        self.later(STALE)
        self.ok(*self.P, "pm", "hold", "--reason", "Machine load",
                "--minutes", "30")
        self.assertEqual(self.wait_rc()[0], 1)


class BoardAndSkill(StaleRunFull):
    def test_the_feed_and_the_line(self):
        js = served("idle-slots.js")
        self.assertIn('eventKind("run_alive"', js)
        self.assertIn("seen_alive_until", js)

    def test_the_skill_says_it(self):
        with open(os.path.join(ROOT, "skills", "pm", "SKILL.md"),
                  encoding="utf-8") as f:
            text = f.read()
        self.assertIn("pm run alive SLUG --minutes N", text)
        self.assertIn("open for hours", text)


if __name__ == "__main__":
    unittest.main()
