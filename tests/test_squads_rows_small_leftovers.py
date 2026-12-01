"""Squads rows: small leftovers after the three follow-ups
(squads-rows-small-leftovers; docs/design/squads.md section 19).

1. A lead whose last wake failed and which you then stopped is "Stopped"
   (stopped by you), as the thread's top line says, not "Can't be woken".
2. The budget cap note's command is one Copy can run as it is:
   ``--budget`` twice the stored cap, as the turn cap's ``--max-turns``.
3. A lead stopped by you with nothing ready offers Resume (not the
   primary), as the thread's top line says "resume it to have it read
   them".
4. A never-started squad whose type stops a start doesn't say "Start it
   when you want the squad to work": it points at the type's line.
5. tests/test_standalone_e2e.py's pm runs set PM_INSIGHTS_AUTO=0, so a
   sprint close there starts no analyst that writes in the temp HOME
   while it is removed.

Nothing real is started: the leads are files and rows
(tests/test_squads_page_data.py's helpers); squad-state.js runs in node.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from pmtool import db, squad_runtime, squads
from tests import board_files
from tests.test_squads_list_rows import NODE, row
from tests.test_squads_page_data import P, PageDataCase, result


class StoppedAfterAFailedWakeTest(PageDataCase):
    def wake_failed(self, name):
        sq = squads.get_squad(self.conn, P, name)
        db.log_event(self.conn, P, "squad_wake", None, {
            "squad": name, "squad_id": sq["id"], "ok": False, "first": 1,
            "upto": 1, "why": "pm squad wake stopped before it reported"})

    def test_stopped_by_you_wins_over_the_failed_wake(self):
        self.squad("far", ("far-1", "done"))
        self.lead("far", exit={})
        self.wake_failed("far")
        self.assertEqual(self.api_rows()["far"]["lead"]["state"],
                         "unreachable")
        db.log_event(self.conn, P, "squad_stop", None, {"squad": "far"})
        r = self.api_rows()["far"]
        self.assertEqual(r["lead"]["state"], "stopped")
        self.assertIs(r["held"], True)
        self.assertIsNone(r["wake_failed"])
        ps, st, show = self.cli_states("far")
        self.assertEqual((ps["lead"]["state"], st["lead"]["state"]),
                         ("stopped", "stopped"))

    def test_a_wake_failing_after_it_ended_by_itself_still_says_so(self):
        self.squad("far", ("far-1", "done"))
        self.lead("far", exit={})
        db.log_event(self.conn, P, "squad_exit", None, {"squad": "far"})
        self.wake_failed("far")
        self.assertEqual(self.api_rows()["far"]["lead"]["state"],
                         "unreachable")


class BudgetCapCommandTest(PageDataCase):
    def test_twice_the_stored_budget(self):
        self.squad("money", ("money-1", "backlog"))
        self.lead("money", results=[result("error_max_budget_usd",
                                           "budget_exhausted")],
                  exit={"returncode": 1}, budget=2.5)
        c = self.api_rows()["money"]["lead_controls"]
        self.assertEqual(c["cap"]["reason"], "budget")
        self.assertEqual(c["cap"]["fix"], "pm squad resume money --budget 5")
        self.assertIn("($2.5)", c["cap"]["text"])

    def test_without_a_stored_budget_there_is_no_placeholder(self):
        self.squad("money", ("money-1", "backlog"))
        self.lead("money", results=[result("error_max_budget_usd",
                                           "budget_exhausted")],
                  exit={"returncode": 1})
        st = squad_runtime.read_state(P, "money")
        st["budget"] = None
        squad_runtime.write_state(P, "money", st)
        c = self.api_rows()["money"]["lead_controls"]
        # failed-wake-notice-names-a-runnable-command: never a command
        # Copy can't run; the words say what to pass.
        self.assertIsNone(c["cap"]["fix"])
        self.assertEqual(c["cap"]["text"], "The lead stopped at its budget "
                         "cap. From a terminal, run pm squad resume money "
                         "with a higher --budget.")


REFUSAL = {"reason": "grant", "missing": ["web"], "why": "not granted"}
CASES = {
    "held": row("stopped", held=True),
    "held_off": row("stopped", held=True, lead_controls=dict(
        row()["lead_controls"], can_resume=False, type_refusal=REFUSAL)),
    "plain": row("stopped"),
    "never_refused": row("not_started", lead_controls=dict(
        row()["lead_controls"], can_start=False, type_refusal=REFUSAL)),
    "never_refused_ready": row("not_started", ready_titles=[
        {"slug": "a", "title": "A"}], sprint=dict(
            row()["sprint"], ready=1), lead_controls=dict(
        row()["lead_controls"], can_start=False, type_refusal=REFUSAL)),
    "never": row("not_started"),
}

RUN = r"""
import * as S from "./squad-state.mjs";
const cases = JSON.parse(process.argv[2]);
const out = {};
for (const [k, r] of Object.entries(cases)) {
  const v = S.leadView(r, null, Date.parse("2026-11-30T10:00:00Z"));
  out[k] = { word: v.word, text: S.plain(v.sentence), action: v.action && v.action.label,
             primary: !!(v.action && v.action.primary), enabled: v.action ? v.action.enabled : null,
             refused: v.action ? !!v.action.refused : null };
}
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class RowWordsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp, True)
        for name, text in (("squad-state.mjs", board_files.read("squad-state.js")), ("run.mjs", RUN)):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs"), json.dumps(CASES)], cwd=tmp,
                             capture_output=True, text=True, timeout=60)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_stopped_by_you_offers_resume(self):
        o = self.out["held"]
        self.assertEqual((o["word"], o["action"], o["primary"], o["enabled"]),
                         ("Stopped", "Resume", False, True))
        self.assertTrue(o["text"].endswith("Resume has it read your messages."), o["text"])
        # Its type stops it: shown, disabled, as every refused Resume.
        o = self.out["held_off"]
        self.assertEqual((o["action"], o["enabled"], o["refused"]), ("Resume", False, True))

    def test_stopped_by_itself_offers_nothing(self):
        self.assertIsNone(self.out["plain"]["action"])
        self.assertTrue(self.out["plain"]["text"].endswith("Writing to the squad wakes the lead."))

    def test_never_started_and_refused_points_at_the_type(self):
        line = "Its type stops it from starting: the line under the actions says what to run in a terminal."
        self.assertEqual(self.out["never_refused"]["text"], "The lead has never run. " + line)
        self.assertEqual(self.out["never_refused_ready"]["text"],
                         "The lead has never run. 1 task is ready: A. " + line)
        for k in ("never_refused", "never_refused_ready"):
            self.assertNotIn("Start it when", self.out[k]["text"])
            self.assertEqual((self.out[k]["action"], self.out[k]["enabled"]), ("Start", False))
        self.assertEqual(self.out["never"]["text"],
                         "The lead has never run. Start it when you want the squad to work.")


class StandaloneEnvTest(unittest.TestCase):
    def test_no_analyst_starts_behind_the_test(self):
        from tests.test_standalone_e2e import StandaloneCase
        case = StandaloneCase("run")
        case.home, case.path = "/nowhere", "/usr/bin"
        case.claude_id = case.codex_id = case.agy_id = "x"
        case.claude = "/nowhere/claude"
        for who in ("user", "codex", "claude", "codex-sub1", "antigravity"):
            self.assertEqual(case.env(who)["PM_INSIGHTS_AUTO"], "0", who)


def changelog():
    from tests.changelog_entry import entry
    return entry("squads-rows-small-leftovers")


class ChangelogTest(unittest.TestCase):
    def test_fragment(self):
        self.assertIn("--budget 40", changelog())


if __name__ == "__main__":
    unittest.main()
