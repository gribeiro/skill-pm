"""The command that raises a lead's cap, from one function
(failed-wake-notice-names-a-runnable-command): squad_reach.raise_cap_command
builds it for the Squads row's cap note (squad_actions.controls,
``lead_controls.cap.fix``) and for the thread's failed-wake notice
(squad_reach.after_run, the notice's ``text`` and ``command``). Twice the
stored cap, so Copy gives a command that runs as it is; no command at all
when the cap's value is unknown (the words say what to pass instead).

Nothing real is started: the leads are files and rows
(tests/test_squads_page_data.py's helpers). The Chrome check needs
PM_BROWSER_TESTS=1 (and Chrome); PM_SHOTS_DIR=<dir> keeps its screenshots.
"""
import json
import os
import shlex
import time
import types
import unittest
from unittest import mock

from pmtool import db, squad_actions, squad_messages as sm, squad_reach, \
    squad_runtime, squads
from tests import board_files
from tests import test_squad_msg_board as tb
from tests.test_board_leftovers_3 import BROWSER
from tests.test_squads_page_data import P, PageDataCase, result

cmd = squad_reach.raise_cap_command


class RaiseCapCommandTest(unittest.TestCase):
    def test_budget_twice_the_stored_cap(self):
        self.assertEqual(cmd("web", ["budget"], budget=20),
                         "pm squad resume web --budget 40")
        self.assertEqual(cmd("web", ["budget"], budget=2.5),
                         "pm squad resume web --budget 5")
        self.assertEqual(cmd("web", ["budget"], budget=0.125),
                         "pm squad resume web --budget 0.25")

    def test_turns_twice_the_stored_cap(self):
        self.assertEqual(cmd("web", ["max_turns"], max_turns=400),
                         "pm squad resume web --max-turns 800")

    def test_both_caps(self):
        want = "pm squad resume web --budget 40 --max-turns 800"
        self.assertEqual(cmd("web", ["budget", "max_turns"], budget=20,
                             max_turns=400), want)
        self.assertEqual(cmd("web", ("max_turns", "budget"), budget=20,
                             max_turns=400), want)
        # Only the caps asked for, whatever else is known.
        self.assertEqual(cmd("web", ["budget"], budget=20, max_turns=400),
                         "pm squad resume web --budget 40")

    def test_a_name_that_needs_quoting(self):
        self.assertEqual(cmd("my squad", ["budget"], budget=20),
                         "pm squad resume 'my squad' --budget 40")
        self.assertEqual(cmd("it's", ["max_turns"], max_turns=10),
                         "pm squad resume 'it'\"'\"'s' --max-turns 20")
        self.assertEqual(shlex.split(cmd("my squad", ["budget"], budget=1)),
                         ["pm", "squad", "resume", "my squad", "--budget",
                          "2"])

    def test_an_unknown_value_gives_no_command(self):
        for budget in (None, 0, -1, True, "20"):
            with self.subTest(budget=budget):
                self.assertIsNone(cmd("web", ["budget"], budget=budget))
        for turns in (None, 0, 2.5, False, "400"):
            with self.subTest(turns=turns):
                self.assertIsNone(cmd("web", ["max_turns"], max_turns=turns))
        # One of two unknown: no half-raised command.
        self.assertIsNone(cmd("web", ["budget", "max_turns"], budget=20))
        self.assertEqual(squad_reach.raise_cap_words(["budget"]),
                         "a higher --budget")
        self.assertEqual(squad_reach.raise_cap_words(["max_turns"]),
                         "a higher --max-turns")
        self.assertEqual(squad_reach.raise_cap_words(["max_turns", "budget"]),
                         "a higher --budget and --max-turns")

    def test_pm_parses_it_as_it_is(self):
        from pmtool import cli
        with mock.patch.dict(os.environ, {"PM_NO_PLUGINS": "1"}):
            parser = cli.build_parser(plugins=False)
        args = parser.parse_args(shlex.split(cmd(
            "web", ["budget", "max_turns"], budget=2.5, max_turns=400))[1:])
        self.assertEqual((args.name, args.budget, args.max_turns),
                         ("web", 5.0, 800))

    def test_no_placeholder_command_is_left(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for path in ("pmtool/squad_reach.py", "pmtool/squad_actions.py",
                     "docs/squad-messages.md", "README_AGENTS.md"):
            with open(os.path.join(root, path)) as f:
                text = f.read()
            with self.subTest(path=path):
                for bad in ("resume web --budget USD", "resume NAME --budget USD",
                            '"--budget USD"', '"--max-turns N"',
                            "`--max-turns N` for the turn cap"):
                    self.assertNotIn(bad, text)


class BothCallersTest(PageDataCase):
    """The row's cap note and the thread's notice, from one lead's state:
    the same command."""

    def capped_run(self, name, subtype, reason, budget=20.0, max_turns=None):
        self.squad(name, (name + "-1", "backlog"))
        self.lead(name, results=[result(subtype, reason, turns=0)],
                  exit={"returncode": 0}, budget=budget)
        mid = sm.say(self.conn, P, name, "Read this first", by=sm.YOU)
        mid = mid["id"] if isinstance(mid, dict) else mid
        sm.mark_read(self.conn, P, name, sm.LEAD, upto=mid)
        st = squad_runtime.read_state(P, name)
        st["runs"][-1]["delivered"] = {"first": mid, "upto": mid}
        if max_turns is not None:
            st["max_turns"] = max_turns
        squad_runtime.write_state(P, name, st)
        return st["runs"][-1]["exit_file"]

    def notice(self, name, exit_file):
        ctx = types.SimpleNamespace(conn=self.conn, project=P)
        out = squad_reach.after_run(ctx, name, exit_file)
        self.assertFalse(out["woken"], out)
        sq = squads.get_squad(self.conn, P, name)
        failed = [n for n in squad_reach.notices(self.conn, P, sq)
                  if n["kind"] == "wake_failed"]
        self.assertEqual(len(failed), 1, failed)
        return failed[0]

    def row_cap(self, name):
        return self.api_rows()[name]["lead_controls"]["cap"]

    def test_budget_cap(self):
        ex = self.capped_run("money", "error_max_budget_usd",
                             "budget_exhausted", budget=20.0)
        n = self.notice("money", ex)
        cap = self.row_cap("money")
        self.assertEqual(n["command"], "pm squad resume money --budget 40")
        self.assertEqual(cap["fix"], n["command"])
        self.assertEqual(n["cause"], "budget")
        self.assertIn("; pm squad resume money --budget 40 resumes it with a "
                      "higher cap, and it reads them at its first pm "
                      "command.", n["text"])
        self.assertEqual(cap["text"], "The lead stopped at its budget cap "
                         "($20). Raise it from a terminal, then resume.")

    def test_turn_cap(self):
        ex = self.capped_run("turns", "error_max_turns", "max_turns",
                             budget=None, max_turns=50)
        n = self.notice("turns", ex)
        cap = self.row_cap("turns")
        self.assertEqual(n["command"], "pm squad resume turns --max-turns 100")
        self.assertEqual(cap["fix"], n["command"])
        self.assertEqual(n["cause"], "max_turns")

    def test_unknown_cap_value(self):
        ex = self.capped_run("money", "error_max_budget_usd",
                             "budget_exhausted", budget=None)
        n = self.notice("money", ex)
        cap = self.row_cap("money")
        self.assertIsNone(n["command"])
        self.assertIsNone(cap["fix"])
        self.assertIn("; pm squad resume money with a higher --budget resumes "
                      "it, and it reads them at its first pm command.",
                      n["text"])
        self.assertEqual(cap["text"], "The lead stopped at its budget cap. "
                         "From a terminal, run pm squad resume money with a "
                         "higher --budget.")
        for text in (n["text"], cap["text"]):
            self.assertNotIn("USD", text)

    def test_an_older_notice_has_no_command(self):
        """A notice logged before the command was stored: none to copy."""
        self.squad("old", ("old-1", "backlog"))
        sq = squads.get_squad(self.conn, P, "old")
        db.log_event(self.conn, P, squad_reach.WAKE_KIND, None, {
            "squad": "old", "squad_id": sq["id"], "ok": False, "first": 1,
            "upto": 1, "why": "x", "cause": "budget",
            "fix": "pm squad resume old --budget USD resumes it"})
        n = squad_reach.notices(self.conn, P, sq)[0]
        self.assertIsNone(n["command"])


class FailedWakeNoticeStaticTest(unittest.TestCase):
    def test_the_thread_draws_it_with_the_rows_copy(self):
        js = board_files.read("squad-thread.js")
        self.assertIn('import { command } from "/squad-lead-actions.js";', js)
        self.assertIn("command(n.command)", js)
        self.assertLessEqual(len(js.splitlines()), 400)
        row = board_files.read("squad-lead-actions.js")
        self.assertIn("if (cap.fix) box.append(command(cap.fix));", row)

    def test_changelog_fragment(self):
        from tests.changelog_entry import entry
        self.assertIn("--budget 40", entry(
            "failed-wake-notice-names-a-runnable-command"))


# ------------------------------------------------------------ Chrome

@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class NoticeCommandInChrome(tb.SquadThreadChrome):
    """The thread's failed-wake notice draws its command in place in the
    text, with the Copy the Squads row's cap note has."""

    launched = tb.TestThreadInChrome.launched
    COMMAND = "pm squad resume core --budget 40"

    def setUp(self):
        self.launched("core", "stopped")
        c = self.conn()
        sq = squads.get_squad(c, tb.PROJECT, "core")
        last = sm.view(c, tb.PROJECT, "core")["last_id"]
        if not getattr(type(self), "_logged", False):
            type(self)._logged = True
            db.log_event(c, tb.PROJECT, squad_reach.WAKE_KIND, None, {
                "squad": "core", "squad_id": sq["id"], "ok": False,
                "by": squad_reach.AFTER_RUN, "first": last, "upto": last,
                "after": last, "cause": "budget", "command": self.COMMAND,
                "why": "its session stopped at its budget cap before it "
                       "took a turn (exit status 0 at 2026-12-01T10:00:00Z)",
                "fix": self.COMMAND + " resumes it with a higher cap, and "
                       "it reads them at its first pm command"})
        p = mock.patch.object(squads, "lead_check",
                              return_value=(False, True))
        p.start()
        self.addCleanup(p.stop)

    def open_notice(self, w, h, mode="light"):
        b = self.b
        b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": mode}])
        self.load("/squad/core", w, h)
        self.click(".sq-crumb-btn")
        b.wait("!!document.querySelector('.sq-notice[data-kind=\"wake_failed\"] .sq-cmd')", 8)
        time.sleep(0.3)
        return b

    def test_1_the_notice_at_1440_and_390(self):
        sel = '.sq-notice[data-kind="wake_failed"]'
        for w, h in ((1440, 900), (390, 844)):
            for mode in ("light", "dark"):
                with self.subTest(w=w, mode=mode):
                    b = self.open_notice(w, h, mode)
                    # The sentence as read out: Copy is a button, not words.
                    text = b.js("(() => { var n = document.querySelector(%s).cloneNode(true);"
                                " n.querySelectorAll('button').forEach(x => x.remove());"
                                " return n.textContent; })()" % json.dumps(sel + " .sq-notice-text"))
                    self.assertEqual(b.js("document.querySelector(%s).textContent"
                                          % json.dumps(sel + " .sq-cmd code")), self.COMMAND)
                    # In its place in the sentence, then the rest of it.
                    self.assertIn("still unread for it; " + self.COMMAND + " resumes it", text)
                    self.assertTrue(text.rstrip().endswith("it reads them at its first pm command."), text)
                    self.assertNotIn("USD", text)
                    copy = b.js("(() => { var r = document.querySelector(%s).getBoundingClientRect();"
                                " return [r.width, r.height, r.right <= innerWidth]; })()"
                                % json.dumps(sel + " .sq-copy"))
                    self.assertGreaterEqual(copy[0], 24)
                    self.assertGreaterEqual(copy[1], 24)
                    self.assertTrue(copy[2])
                    self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
                    b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(sel))
                    time.sleep(0.2)
                    b.shot("wake-notice-command-%d-%s" % (w, mode))
                    self.close_sheet()

    def test_2_copy_by_keyboard(self):
        b = self.open_notice(1440, 900)
        sel = '.sq-notice[data-kind="wake_failed"] .sq-copy'
        b.js("document.querySelector(%s).focus(), 1" % json.dumps(sel))
        self.assertEqual(b.js("document.activeElement.getAttribute('aria-label')"),
                         "Copy the command " + self.COMMAND)
        tb.key(b, "Enter", vk=13, text="\r")
        # Copied (or, where the clipboard is refused, said so); either way
        # the command is named and focus stays on Copy.
        b.wait("document.body.innerText.indexOf('Copied: %s') >= 0 || "
               "document.body.innerText.indexOf(\"Couldn't copy\") >= 0" % self.COMMAND, 5)
        self.assertEqual(b.js("document.activeElement.getAttribute('aria-label')"),
                         "Copy the command " + self.COMMAND)
        self.close_sheet()


if __name__ == "__main__":
    unittest.main()
