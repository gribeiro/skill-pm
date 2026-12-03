"""The three facts a squad row gained (squads-rows-wake-cause-and-turn-cap;
docs/design/squads.md section 19): why the lead's last wake failed
(``wake_failed``: the thread notice's sentence, short), the turn cap stored
for its runs (``lead_controls.max_turns``, which the cap note names) and
when the squad finished its tasks in the active sprint
(``sprint.finished``). All three come from what the squads read already
loads: no statement of their own (tests/test_batch_reads.py holds the
count).

Nothing real is started: the leads are files and rows
(tests/test_squads_page_data.py's helpers).
"""

import unittest

from pmtool import db, squad_actions, squad_runtime, squad_state, squads
from tests.test_squads_page_data import P, PageDataCase, result

GRANT_WHY = ("squad far wasn't launched: type research of squad far asks for "
             "web access (WebFetch, WebSearch), which you haven't granted to "
             "this squad: run `pm squad grant far web` yourself in a terminal "
             "to grant it, or give the squad another type")


class ShortWhyTest(unittest.TestCase):
    def test_the_launch_refusal_without_its_head_and_command(self):
        self.assertEqual(
            squad_state.short_why(GRANT_WHY),
            "type research of squad far asks for web access (WebFetch, "
            "WebSearch), which you haven't granted to this squad")

    def test_a_folder_cause_in_a_few_words(self):
        why = ("the folder its last run worked in, /x/wt/api, is gone (a "
               "removed worktree?), and its session can only be resumed "
               "from there")
        self.assertEqual(squad_state.short_why(why, "folder_gone"),
                         "the folder its last run worked in is gone")
        self.assertEqual(squad_state.short_why("pm has no record",
                                                "folder_unknown"),
                         "pm has no record of the folder its last run "
                         "worked in")

    def test_where_the_log_is_is_left_out_and_it_is_short(self):
        why = ("pm squad wake stopped before it reported (exit status 1): "
               "OSError: boom (more in /x/home/squads/demo/api-wake.log)")
        self.assertEqual(squad_state.short_why(why),
                         "pm squad wake stopped before it reported (exit "
                         "status 1): OSError: boom")
        long = "word " * 80
        got = squad_state.short_why(long)
        self.assertLessEqual(len(got), squad_state.WHY_MAX + 1)
        self.assertTrue(got.endswith("word…"), got)
        self.assertIsNone(squad_state.short_why(""))

    def test_a_cap_cause_keeps_its_sentence(self):
        why = ("its session stopped at its turn cap before it took a turn "
               "(exit status 0 at 2026-11-30T10:00:00Z)")
        self.assertEqual(squad_state.short_why(why, "max_turns"), why)


class RowFactsTest(PageDataCase):
    def wake_failed(self, name, **data):
        sq = squads.get_squad(self.conn, P, name)
        db.log_event(self.conn, P, "squad_wake", None, dict(
            {"squad": name, "squad_id": sq["id"], "ok": False, "first": 1,
             "upto": 1}, **data))

    def test_wake_failed_names_the_cause(self):
        self.squad("far", ("far-1", "backlog"))
        self.lead("far", exit={})
        self.squad("gone", ("gone-1", "backlog"))
        self.lead("gone", exit={})
        self.squad("fine", ("fine-1", "backlog"))
        self.lead("fine", exit={})
        self.wake_failed("far", why=GRANT_WHY)
        self.wake_failed("gone", why="the folder /x is gone", fix="pm ...",
                         cause="folder_gone")
        rows = self.api_rows()
        far = rows["far"]
        self.assertEqual(far["lead"]["state"], "unreachable")
        self.assertEqual(far["wake_failed"]["why"],
                         squad_state.short_why(GRANT_WHY))
        self.assertIsNone(far["wake_failed"]["cause"])
        self.assertEqual(far["wake_failed"]["at"], far["lead"]["since"])
        self.assertEqual(rows["gone"]["wake_failed"],
                         {"at": rows["gone"]["lead"]["since"],
                          "why": "the folder its last run worked in is gone",
                          "cause": "folder_gone"})
        self.assertIsNone(rows["fine"]["wake_failed"])
        self.assertIsNone(rows["(supervisor)"]["wake_failed"])

    def test_a_wake_that_worked_since_clears_it(self):
        self.squad("far", ("far-1", "backlog"))
        self.lead("far", exit={})
        self.wake_failed("far", why=GRANT_WHY)
        self.lead("far", exit={}, kind="squad_resume")
        self.assertIsNone(self.api_rows()["far"]["wake_failed"])

    def test_the_stored_turn_cap_and_the_cap_note(self):
        self.squad("turns", ("turns-1", "backlog"))
        self.lead("turns", results=[result("error_max_turns", "max_turns")],
                  exit={"returncode": 1})
        c = self.api_rows()["turns"]["lead_controls"]
        # A state file from before the cap was stored: no number to write,
        # so no command to copy; the words say what to pass.
        self.assertIsNone(c["max_turns"])
        self.assertEqual(c["cap"]["text"], "The lead stopped at its turn "
                         "cap. From a terminal, run pm squad resume turns "
                         "with a higher --max-turns.")
        self.assertIsNone(c["cap"]["fix"])
        st = squad_runtime.read_state(P, "turns")
        st["max_turns"] = 400
        squad_runtime.write_state(P, "turns", st)
        row = self.api_rows()["turns"]
        c = row["lead_controls"]
        self.assertEqual(row["lead"]["state"], "max_turns")
        self.assertEqual(c["max_turns"], 400)
        self.assertEqual(c["cap"]["text"], "The lead stopped at its turn cap "
                         "(400 turns). Raise it from a terminal, then "
                         "resume.")
        self.assertEqual(c["cap"]["fix"],
                         "pm squad resume turns --max-turns 800")

    def test_max_turns_is_there_without_a_cap_too(self):
        self.squad("idle", ("idle-1", "backlog"))
        self.lead("idle", exit={})
        st = squad_runtime.read_state(P, "idle")
        st["max_turns"] = squad_runtime.DEFAULT_MAX_TURNS
        squad_runtime.write_state(P, "idle", st)
        c = self.api_rows()["idle"]["lead_controls"]
        self.assertEqual(c["max_turns"], squad_runtime.DEFAULT_MAX_TURNS)
        self.assertIsNone(c["cap"])
        for bad in (True, 0, "400", None):
            self.assertIsNone(squad_actions._turns({"max_turns": bad}), bad)

    def test_when_the_squad_finished_its_tasks(self):
        self.squad("done", ("d1", "done"), ("d2", "done"), ("d3", "backlog",
                                                             "S2"))
        self.squad("half", ("h1", "done"), ("h2", "review"))
        self.squad("none", ("n1", "backlog", "S2"))
        with self.conn:
            self.conn.execute("UPDATE tasks SET updated = ? WHERE slug = 'd1'",
                              ("2026-11-28T10:00:00Z",))
            self.conn.execute("UPDATE tasks SET updated = ? WHERE slug = 'd2'",
                              ("2026-11-29T09:00:00Z",))
        rows = self.api_rows()
        self.assertEqual(rows["done"]["sprint"]["finished"],
                         "2026-11-29T09:00:00Z")
        self.assertIsNone(rows["half"]["sprint"]["finished"])
        self.assertIsNone(rows["none"]["sprint"]["finished"])
        self.assertIsNone(rows["(supervisor)"]["sprint"]["finished"])

    def test_the_cli_rows_are_unchanged(self):
        self.squad("far", ("far-1", "backlog"))
        self.lead("far", exit={})
        self.wake_failed("far", why=GRANT_WHY)
        ps = {r["name"]: r for r in self.j("-p", P, "squad", "ps")["squads"]}
        self.assertNotIn("wake_failed", ps["far"])
        self.assertEqual(ps["far"]["lead"]["state"], "unreachable")


if __name__ == "__main__":
    unittest.main()
