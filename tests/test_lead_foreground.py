"""Headless squad leads run their workers in the foreground: the rule is
in the lead's system prompt, the default resume message and the cut-off
resume message (a ``claude -p`` session ends with its turn and nothing
re-invokes it when a background agent finishes). A lead that exits with
status 0 while its squad has tasks in progress is reported as
``stop_reason: "ended_early"``. Leads are the fake ``claude`` from
:mod:`tests.test_squad_runtime`.
"""

import os
import unittest
from unittest import mock

from pmtool import db, inbox_feed, squad_runtime
from tests.test_squad_runtime import SquadRuntimeCase

FOREGROUND = ("Start your workers with the Agent tool in the foreground: "
              "all the workers that should run in parallel as separate "
              "Agent calls in ONE message, never with run_in_background")
SKILL = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "skills", "pm", "SKILL.md")


class ForegroundRuleTest(SquadRuntimeCase):
    def rules(self, argv):
        return argv[argv.index("--append-system-prompt") + 1]

    def test_prompt_and_messages_say_foreground(self):
        rules = self.rules(self.pj("squad", "launch", "api",
                                   "--dry-run")["argv"])
        self.assertIn(FOREGROUND, rules)
        self.assertIn("nothing re-invokes you when a background agent "
                      "finishes", rules)
        self.assertIn("only then end your turn", rules)
        self.assertIn("pm squad show api --json", rules)
        self.launch()
        self.pj("squad", "stop", "api")
        for extra in ((), ("--message", "Fix the tests")):
            argv = self.pj("squad", "resume", "api", "--dry-run",
                           *extra)["argv"]
            self.assertIn(FOREGROUND, self.rules(argv))
        argv = self.pj("squad", "resume", "api", "--dry-run")["argv"]
        self.assertIn(FOREGROUND, argv[2])
        self.assertIn(FOREGROUND, squad_runtime.DEFAULT_RESUME_MESSAGE)
        for slugs in (["t1"], ["t1", "t2"]):
            msg = squad_runtime.cut_off_message("api", slugs)
            self.assertIn(FOREGROUND, msg)
            self.assertIn("restart its worker in that worktree", msg)


class SkillTextTest(unittest.TestCase):
    def test_squad_lead_section_states_rule_and_reason(self):
        with open(SKILL) as f:
            text = f.read()
        lead = text[text.index("### Squad-lead mode"):]
        lead = lead[:lead.index("\n## ")]
        self.assertIn("**Start workers in the foreground, never in the "
                      "background:**", lead)
        self.assertIn("never with `run_in_background`", lead)
        self.assertIn("ONE message", lead)
        self.assertIn("nothing re-invokes it when a background agent "
                      "finishes", lead)
        self.assertIn("confirm `rollup.in_progress` is empty", lead)
        delegate = text[text.index("## 3. Delegate"):]
        delegate = delegate[:delegate.index("\n## ")]
        self.assertIn("for you, the interactive PM, only", delegate)
        self.assertIn("nothing re-invokes it when a background agent "
                      "finishes", delegate)


class EndedEarlyTest(SquadRuntimeCase):
    def exit_lead(self):
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": "exit"}):
            d = self.launch()
        self.wait_for(lambda: os.path.exists(d["exit_file"]))
        self.wait_for(lambda: not squad_runtime.pid_exists(d["pid"]))
        return d

    def row(self, *argv):
        return {r["name"]: r for r in self.pj(*argv)["squads"]}["api"]

    def inbox(self):
        conn = db.connect()
        try:
            return {i["key"]: i for i in inbox_feed.build(conn, "demo")[0]}
        finally:
            conn.close()

    def test_exit_0_with_task_in_progress(self):
        self.pm("task", "add", "t1", "T1", "--squad", "api")
        self.pm("task", "move", "t1", "in_progress", "--owner", "worker",
                "--branch", "pm/t1")
        self.exit_lead()
        ps = self.row("squad", "ps")
        self.assertEqual((ps["exit_code"], ps["stop_reason"]),
                         (0, "ended_early"))
        self.assertTrue(ps["needs_resume"])
        self.assertTrue(ps["resume_reason"].startswith(
            squad_runtime.STOP_TEXT["ended_early"] + "; 1 in progress with "
            "no live lead: t1"))
        text = self.pm("squad", "ps")
        self.assertIn("\n  lead: ended early: exited normally while tasks "
                      "were still in progress", text)
        self.assertNotIn("last segment:", text)
        st = self.row("status", "--squads")
        self.assertEqual(st["stop_reason"], "ended_early")
        self.assertEqual(st["resume_reason"], ps["resume_reason"])
        self.assertIn("(ended early: ", self.pm("status", "--squads"))
        [ev] = self.events("squad_exit")
        self.assertEqual(ev["data"]["stop_reason"], "ended_early")
        self.assertEqual(self.inbox()["squad:api"]["title"],
                         "Squad api needs a resume")
        # Once nothing is in progress, it is a normal exit again.
        self.pm("task", "move", "t1", "done")
        ps = self.row("squad", "ps")
        self.assertIsNone(ps["stop_reason"])
        self.assertFalse(ps["needs_resume"])

    def test_exit_0_with_nothing_in_progress(self):
        self.pm("task", "add", "t1", "T1", "--squad", "api")
        self.exit_lead()
        ps = self.row("squad", "ps")
        self.assertEqual((ps["exit_code"], ps["stop_reason"]), (0, None))
        self.assertEqual(ps["resume_reason"], "1 ready: t1")
        self.assertNotIn("ended early", self.pm("squad", "ps"))
        self.assertIsNone(self.row("status", "--squads")["stop_reason"])
        [ev] = self.events("squad_exit")
        self.assertIsNone(ev["data"]["stop_reason"])
        self.assertNotIn("squad:api", self.inbox())

    def test_stopped_lead_is_not_ended_early(self):
        self.pm("task", "add", "t1", "T1", "--squad", "api")
        self.pm("task", "move", "t1", "in_progress")
        d = self.launch()
        self.wait_log(d["log"], '"tool_use"')
        self.pj("squad", "stop", "api")
        self.assertEqual(self.row("squad", "ps")["stop_reason"],
                         "interrupted")

    def test_ended_early_helper(self):
        f = squad_runtime.ended_early
        ok = {"returncode": 0, "signal": None, "signals_received": []}
        self.assertEqual(f(None, ok, ["t1"]), "ended_early")
        self.assertIsNone(f(None, ok, []))
        self.assertIsNone(f(None, {}, ["t1"]))
        self.assertIsNone(f(None, dict(ok, returncode=1), ["t1"]))
        self.assertIsNone(f(None, dict(ok, signals_received=["SIGINT"]),
                            ["t1"]))
        self.assertEqual(f("max_turns", ok, ["t1"]), "max_turns")
        self.assertIn("ended_early", squad_runtime.STOP_REASONS)
        self.assertIn("ended_early", inbox_feed.STOP_REASONS)


if __name__ == "__main__":
    unittest.main()
