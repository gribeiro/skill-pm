"""The QA cap can't be sidestepped at launch (qa-cap-not-sidestepped-at-launch).

For a QA squad (the project's QA squad, ``qa.squad``, and any squad whose
stored type is ``qa``) with a cap stored (``qa.budget``): an agent's ``pm
squad launch|resume`` with ``--budget`` above the cap, ``--budget 0`` or
``--no-budget`` is refused before anything is claimed, logged or started,
with the reader check ``pm project set --qa-budget`` uses
(pmtool/qa.py, ``launch_gate``); ``--budget`` at or below the cap is
allowed; the user at a terminal (``PM_PLUGIN_TRUST=1`` on the temp
database stands in for one) may override it, and the output says so. A
wake and the board's Start and Resume pass no flag: they run at the cap.
The cap notices (``squad_reach.raise_cap_command``) never suggest a
budget past it. No cap, or another squad: nothing changes.

Nothing real is started: a fake claude (tests/test_squad_runtime.py) and
leads made of files (tests/test_squads_page_data.py)."""

import argparse
import os
import types
import unittest
from unittest import mock

from pmtool import cli, db, qa, squad_actions, squad_messages as sm, \
    squad_reach, squad_runtime, squad_type_use, squads
from tests.test_squad_runtime import SquadRuntimeCase
from tests.test_squads_page_data import P, PageDataCase, result

USER = {"PM_PLUGIN_TRUST": "1"}
AGENTS = {
    "the PM (a Claude Code session)": {"CLAUDECODE": "1"},
    "the QA lead": {"PM_AGENT": "1", "PM_SQUAD": "qa"},
    "a Codex session": {"CODEX_THREAD_ID": "t"},
}
CC_WHY = "CLAUDECODE is set, so an agent is running this"
AGENT_TAIL = ("The QA cap is the user's: it limits what each run of the QA "
              "lead may spend, so no agent runs the lead past it, the PM and "
              "the QA lead included (%s). Pass --budget 60 or less, or no "
              "budget flag to run at the cap; if the work needs more, ask "
              "the user to raise the cap.")
USER_TAIL = ("Only you, at a terminal, may run the QA lead past its cap, for "
             "one run (%s). Run it yourself in a terminal to override the "
             "cap for that run, or raise the cap on the board (Settings > "
             "Project > QA budget) or with `pm project set --qa-budget USD` "
             "in a terminal.")
OVERRIDE = ("you overrode the QA cap of $60 for this run only, at a "
            "terminal; the cap itself is unchanged")
PAST = {"above": "--budget 61 is above the project's QA cap of $60 a run",
        "none": "--no-budget would run the lead with no cost cap, past the "
                "project's QA cap of $60 a run",
        "zero": "--budget 0 would run the lead with no cost cap, past the "
                "project's QA cap of $60 a run"}
FLAGS = {"above": ("--budget", "61"), "none": ("--no-budget",),
         "zero": ("--budget", "0")}


def refusal(squad, verb, past, why=CC_WHY, user=False):
    return "squad %s wasn't %s: %s. %s" % (
        squad, verb, PAST[past], (USER_TAIL if user else AGENT_TAIL) % why)


class GateCase(SquadRuntimeCase):
    def setUp(self):
        super().setUp()
        self.pm("project", "set", "--qa")  # creates squad qa, of type qa
        self.set_cap(60)

    def set_cap(self, usd):
        conn = db.connect()
        try:
            qa.set_budget(conn, "demo", usd)
        finally:
            conn.close()

    def as_(self, env, *argv, json=True):
        with mock.patch.dict(os.environ, env):
            return self.pj(*argv) if json else self.pm(*argv)

    def refused(self, env, *argv):
        """The refusal's text, after checking nothing was logged or
        started."""
        before = self.events()
        with mock.patch.dict(os.environ, env):
            _, err = self.pfail(*argv)
        self.assertEqual(self.events(), before, "something was logged")
        self.assertEqual(self.records(), [], "a lead was started")
        return " ".join(err.split())[len("pm: error: "):]

    def events(self):
        conn = db.connect()
        try:
            return conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        finally:
            conn.close()

    def session(self, name="qa"):
        self.pm("squad", "update", name, "--lead-session", "sess-1")


class AgentIsRefusedPastTheCap(GateCase):
    def test_launch(self):
        for who, env in AGENTS.items():
            why = CC_WHY if "CLAUDECODE" in env else None
            for past, flags in FLAGS.items():
                with self.subTest(who=who, past=past):
                    for dry in ((), ("--dry-run",)):
                        err = self.refused(env, "squad", "launch", "qa",
                                           *flags, *dry)
                        if why:
                            self.assertEqual(err, refusal("qa", "launched",
                                                          past))
                        else:
                            self.assertTrue(err.startswith(
                                "squad qa wasn't launched: " + PAST[past]))
                            self.assertIn("no agent runs the lead past it",
                                          err)
        conn = db.connect()
        try:
            self.assertEqual(squads.get_squad(conn, "demo", "qa")["status"],
                             "idle")
        finally:
            conn.close()

    def test_resume(self):
        self.session()
        for past, flags in FLAGS.items():
            with self.subTest(past=past):
                for dry in ((), ("--dry-run",)):
                    err = self.refused(AGENTS["the PM (a Claude Code "
                                              "session)"],
                                       "squad", "resume", "qa", *flags, *dry)
                    self.assertEqual(err, refusal("qa", "resumed", past))

    def test_the_refusal_names_no_command_past_the_cap(self):
        err = self.refused(AGENTS["the QA lead"], "squad", "launch", "qa",
                           "--budget", "500")
        for bad in ("pm squad", "--no-budget", "pm project set",
                    "pm prefs", "PM_PLUGIN_TRUST", "500 or less"):
            self.assertNotIn(bad, err)
        self.assertIn("Pass --budget 60 or less", err)

    def test_at_and_below_the_cap_are_allowed(self):
        env = AGENTS["the PM (a Claude Code session)"]
        for usd, want in (("60", 60.0), ("5", 5.0), ("59.99", 59.99)):
            with self.subTest(usd=usd):
                d = self.as_(env, "squad", "launch", "qa", "--dry-run",
                             "--budget", usd)
                self.assertEqual(d["budget"], want)
                self.assertNotIn("budget_note", d)
        d = self.as_(env, "squad", "launch", "qa", "--dry-run")
        self.assertEqual(d["budget"], 60.0)
        # A real launch at the cap starts the lead.
        with mock.patch.dict(os.environ, env):
            d = self.pj("squad", "launch", "qa", "--budget", "60")
        self.pids.append(d["pid"])
        self.assertEqual(d["budget"], 60.0)
        self.wait_for(self.records)
        self.pm("squad", "stop", "qa")
        r = self.as_(env, "squad", "resume", "qa", "--dry-run", "--budget",
                     "30")
        self.assertEqual(r["budget"], 30.0)
        self.assertEqual(self.as_(env, "squad", "resume", "qa",
                                  "--dry-run")["budget"], 60.0)


class UserAtATerminalOverrides(GateCase):
    def test_launch_and_resume_say_it(self):
        for past, flags in FLAGS.items():
            with self.subTest(past=past):
                d = self.as_(USER, "squad", "launch", "qa", "--dry-run",
                             *flags)
                self.assertEqual(d["budget"], None if past != "above"
                                 else 61.0)
                self.assertIn(OVERRIDE, d["budget_note"])
        text = self.as_(USER, "squad", "launch", "qa", "--dry-run",
                        "--budget", "200", json=False)
        self.assertIn("budget: $200 (%s)" % OVERRIDE, text)
        # A real run past the cap, then an agent's resume runs at the cap.
        with mock.patch.dict(os.environ, USER):
            d = self.pj("squad", "launch", "qa", "--budget", "200")
        self.pids.append(d["pid"])
        self.assertEqual(d["budget"], 200.0)
        self.assertIn(OVERRIDE, d["budget_note"])
        self.wait_for(self.records)
        self.pm("squad", "stop", "qa")
        r = self.as_(USER, "squad", "resume", "qa", "--dry-run",
                     "--no-budget")
        self.assertIsNone(r["budget"])
        self.assertIn(OVERRIDE, r["budget_note"])
        r = self.as_(AGENTS["the QA lead"], "squad", "resume", "qa",
                     "--dry-run")
        self.assertEqual(r["budget"], 60.0)
        # The cap itself is unchanged.
        self.assertEqual(self.pj("project", "show")["qa_budget"], 60.0)

    def test_at_and_below_need_no_override(self):
        d = self.as_(USER, "squad", "launch", "qa", "--dry-run", "--budget",
                     "60")
        self.assertEqual(d["budget"], 60.0)
        self.assertNotIn("budget_note", d)

    def test_no_terminal_is_refused_with_the_users_words(self):
        """No agent marker but no terminal (a script, a pipe): refused like
        ``pm project set --qa-budget``, worded for the user."""
        why = "stdin and stdout are not a terminal"
        with mock.patch("pmtool.plugin_trust.terminals",
                        return_value=[("stdin", False), ("stdout", False)]):
            err = self.refused({}, "squad", "launch", "qa", "--budget", "61")
            self.assertEqual(err, refusal("qa", "launched", "above", why,
                                          user=True))
            self.session()
            err = self.refused({}, "squad", "resume", "qa", "--no-budget")
            self.assertEqual(err, refusal("qa", "resumed", "none", why,
                                          user=True))


class WakeAndBoardRunAtTheCap(GateCase):
    """A wake (squad_reach._resume_args) and the board's Start and Resume
    (squad_actions._args) pass no budget flag: they run at the cap, for
    an agent and for the user, whatever budget an earlier run had."""

    def ctx(self, conn):
        c = cli.Context(argparse.Namespace(project="demo", repo=self.repo,
                                           json=True, no_plugins=True))
        c._conn = conn
        return c

    def test_wake_and_board(self):
        self.session()
        st = squad_runtime.read_state("demo", "qa")
        st["budget"] = 200.0  # an earlier run the user overrode
        squad_runtime.write_state("demo", "qa", st)
        conn = db.connect()
        try:
            ctx = self.ctx(conn)
            sq = squads.get_squad(conn, "demo", "qa")
            for who, env in (("agent", AGENTS["the QA lead"]),
                             ("user", USER)):
                with self.subTest(who=who), mock.patch.dict(os.environ, env):
                    wake = squad_reach._resume_args("go", None)
                    wake.dry_run = True
                    info = squad_runtime._resume(ctx, sq, wake, "sess-1")[0]
                    self.assertEqual(info["budget"], 60.0)
                    self.assertEqual(info["budget_note"],
                                     squad_runtime.QA_CAP_NOTE)
                    for action in ("start", "resume"):
                        a = squad_actions._args("qa", action, "go")
                        self.assertIsNone(a.budget)
                        self.assertFalse(a.no_budget)
                        a.dry_run = True
                        fn = squad_runtime.cmd_launch if action == "start" \
                            else squad_runtime.cmd_resume
                        self.assertEqual(fn(ctx, a)[0]["budget"], 60.0)
        finally:
            conn.close()

    def test_a_wake_given_a_flag_past_the_cap_is_still_refused(self):
        """Every way in goes through _opts' check, not only the CLI's."""
        self.session()
        conn = db.connect()
        try:
            ctx = self.ctx(conn)
            sq = squads.get_squad(conn, "demo", "qa")
            args = squad_reach._resume_args("go", None)
            args.dry_run, args.budget = True, 61.0
            with mock.patch.dict(os.environ, AGENTS["the PM (a Claude Code "
                                                    "session)"]):
                with self.assertRaises(cli.PMError) as e:
                    squad_runtime._resume(ctx, sq, args, "sess-1")
            self.assertEqual(str(e.exception),
                             refusal("qa", "resumed", "above"))
        finally:
            conn.close()


class WhichSquadsAndNoCap(GateCase):
    def test_a_squad_of_type_qa_is_held_too(self):
        self.pm("squad", "add", "audit", "--goal", "Audit")
        conn = db.connect()
        try:
            squad_type_use.set_type(conn, "demo", "audit", "qa")
            self.assertTrue(qa.is_qa_squad(conn, "demo", "audit"))
            self.assertFalse(qa.is_qa_squad(conn, "demo", "api"))
        finally:
            conn.close()
        env = AGENTS["the PM (a Claude Code session)"]
        self.assertEqual(self.refused(env, "squad", "launch", "audit",
                                      "--no-budget"),
                         refusal("audit", "launched", "none"))
        self.assertEqual(self.as_(env, "squad", "launch", "audit",
                                  "--dry-run")["budget"], 60.0)

    def test_the_configured_qa_squad_of_another_name(self):
        self.pm("squad", "add", "checks", "--goal", "Checks")
        conn = db.connect()
        try:
            from pmtool import prefs
            prefs.set_pref(conn, "project", qa.KEY_SQUAD, "checks", "demo")
            squad_type_use.set_type(conn, "demo", "checks", "build")
            self.assertTrue(qa.is_qa_squad(conn, "demo", "checks"))
        finally:
            conn.close()
        self.assertTrue(self.refused(AGENTS["the QA lead"], "squad",
                                     "launch", "checks", "--budget", "61")
                        .startswith("squad checks wasn't launched: "))

    def test_other_squads_are_unchanged(self):
        env = AGENTS["the PM (a Claude Code session)"]
        self.assertEqual(self.as_(env, "squad", "launch", "api", "--dry-run",
                                  "--budget", "500")["budget"], 500.0)
        self.assertIsNone(self.as_(env, "squad", "launch", "api",
                                   "--dry-run", "--no-budget")["budget"])
        self.assertIsNone(self.as_(env, "squad", "launch", "api",
                                   "--dry-run")["budget"])

    def test_no_cap_stored_changes_nothing(self):
        self.set_cap(None)
        env = AGENTS["the QA lead"]
        self.assertIsNone(self.as_(env, "squad", "launch", "qa", "--dry-run",
                                   "--no-budget")["budget"])
        d = self.as_(env, "squad", "launch", "qa", "--dry-run", "--budget",
                     "500")
        self.assertEqual(d["budget"], 500.0)
        self.assertNotIn("budget_note", d)


# ------------------------------------------------------------ notices

cmd = squad_reach.raise_cap_command


class RaiseCapUnderTheQACap(unittest.TestCase):
    def test_never_past_the_cap(self):
        self.assertEqual(cmd("qa", ["budget"], budget=20, qa_cap=60),
                         "pm squad resume qa --budget 40")
        self.assertEqual(cmd("qa", ["budget"], budget=40, qa_cap=60),
                         "pm squad resume qa --budget 60")
        for at in (60, 200):
            self.assertIsNone(cmd("qa", ["budget"], budget=at, qa_cap=60))
        # The turn cap is not the QA cap's.
        self.assertEqual(cmd("qa", ["max_turns"], max_turns=400, qa_cap=60),
                         "pm squad resume qa --max-turns 800")
        self.assertEqual(cmd("qa", ["budget"], budget=20),
                         "pm squad resume qa --budget 40")

    def test_words(self):
        self.assertEqual(
            squad_reach.qa_cap_words("qa", 60),
            "the QA cap ($60 a run) is the user's to raise, in Settings > "
            "Project > QA budget; then pm squad resume qa, with no budget "
            "flag, runs it at the new cap")


class QASquadAtItsCapNotices(PageDataCase):
    """The thread's failed-wake notice and the Squads row's cap note, for
    the QA squad stopped at the QA cap: no command past it, the user's
    way named instead."""

    def capped(self, name, budget):
        qa.set_budget(self.conn, P, 60)
        self.squad(name, (name + "-1", "backlog"))
        self.lead(name, results=[result("error_max_budget_usd",
                                        "budget_exhausted", turns=0)],
                  exit={"returncode": 0}, budget=budget)
        mid = sm.say(self.conn, P, name, "Read this first", by=sm.YOU)
        mid = mid["id"] if isinstance(mid, dict) else mid
        sm.mark_read(self.conn, P, name, sm.LEAD, upto=mid)
        st = squad_runtime.read_state(P, name)
        st["runs"][-1]["delivered"] = {"first": mid, "upto": mid}
        squad_runtime.write_state(P, name, st)
        ctx = types.SimpleNamespace(conn=self.conn, project=P)
        out = squad_reach.after_run(ctx, name, st["runs"][-1]["exit_file"])
        self.assertFalse(out["woken"], out)
        sq = squads.get_squad(self.conn, P, name)
        n = [x for x in squad_reach.notices(self.conn, P, sq)
             if x["kind"] == "wake_failed"]
        self.assertEqual(len(n), 1, n)
        return n[0], self.api_rows()[name]["lead_controls"]["cap"]

    def test_at_the_cap(self):
        n, cap = self.capped("qa", 60.0)
        self.assertIsNone(n["command"])
        self.assertIn("; the QA cap ($60 a run) is the user's to raise, in "
                      "Settings > Project > QA budget; then pm squad resume "
                      "qa, with no budget flag, runs it at the new cap, and "
                      "it reads them at its first pm command.", n["text"])
        self.assertIsNone(cap["fix"])
        self.assertEqual(cap["text"], "The lead stopped at its budget cap "
                         "($60). Only you raise the QA cap ($60 a run), in "
                         "Settings > Project > QA budget; then Resume runs "
                         "it at the new cap.")
        for text in (n["text"], cap["text"]):
            self.assertNotIn("--budget", text)
            self.assertNotIn("--no-budget", text)

    def test_below_the_cap(self):
        n, cap = self.capped("qa", 40.0)
        self.assertEqual(n["command"], "pm squad resume qa --budget 60")
        self.assertEqual(cap["fix"], n["command"])

    def test_another_squad_is_as_before(self):
        n, cap = self.capped("web", 60.0)
        self.assertEqual(n["command"], "pm squad resume web --budget 120")
        self.assertEqual(cap["fix"], n["command"])


if __name__ == "__main__":
    unittest.main()
