"""A squad lead's messages are delivered once (fix-s18-lead-messages;
pmtool/squad_claim.py, docs/squad-messages.md 12.1 "Delivered, and only
once"), judged from the reader's side: what each real ``pm`` process wrote
to the lead's stdout.

- several lead commands at once (a host's parallel tool calls), with and
  without another writer holding the write lock: the message leads exactly
  one output; the others say it is being shown elsewhere, without it;
- a reader gone before pm writes (a closed pipe): nothing is marked read,
  the next command shows it as new (no "shown again" mark);
- a command that claimed and died before confirming: the next command
  shows it again, marked "(shown again: ...)", once;
- a wake's or a launch's claim: the woken lead's commands don't repeat it;
- the lead's ``pm squad thread`` with a closed pipe: nothing is marked;

and QA's three wording bugs: a wake stopped at a cap says the cap, a wake
that dies at Python start-up quotes the error line, a message to a squad
never launched says so (and the thread's ``Lead: not started``).

Copied from QA's tests.qa.test_nudges_s18 (RunningLeadDelivery,
FailedWakeSaid) and extended. The fake lead of tests/test_squad_reach.py is
the only "claude" started.
"""

import json
import os
import sqlite3
import subprocess
import sys
import time
from unittest import mock

from pmtool import squad_claim, squad_reach
from tests.test_squad_reach import FAKE
from tests.test_squad_wake_never_silent import WakeCase

HEAD = "New in the thread of squad api"
ELSEWHERE = "being shown by another pm command running now"


class Case(WakeCase):
    def lead_env(self):
        return dict(self.base_env, PM_AGENT="1", PM_SQUAD="api")

    def argv(self, *cmd):
        return [sys.executable, squad_reach.BIN_PM] + list(self.P) + \
            list(cmd)

    def popen(self, cmd, **kw):
        kw.setdefault("stdout", subprocess.PIPE)
        kw.setdefault("stderr", subprocess.PIPE)
        return subprocess.Popen(self.argv(*cmd), cwd=self.repo,
                                env=self.lead_env(), text=True,
                                stdin=subprocess.DEVNULL, **kw)

    def lead(self, *cmd):
        p = self.popen(cmd)
        out, err = p.communicate(timeout=120)
        return p.returncode, out, err

    def unread_lead(self):
        return self.thread()["unread"]["lead"]

    def claim_row(self):
        return squad_claim._row(self.conn(), "demo", "api")


class ParallelReads(Case):
    """qa-bug-lead-parallel-reads-show-message-twice."""

    CMDS = [["next", "--squad", "api"], ["status"],
            ["squad", "show", "api"], ["squad", "ps"]]

    def round(self, msg, hold_lock):
        self.say_store(msg)
        hold = None
        if hold_lock:
            # Another writer holds the write lock while the four commands
            # run: each one built its output and waits to claim.
            hold = sqlite3.connect(self.dbfile, isolation_level=None,
                                   timeout=30)
            hold.execute("BEGIN IMMEDIATE")
        procs = [self.popen(c) for c in self.CMDS]
        if hold is not None:
            time.sleep(1.5)
            hold.execute("COMMIT")
            hold.close()
        return [p.communicate(timeout=120) + (p.returncode,) for p in procs]

    def test_four_commands_at_once_show_a_message_once(self):
        bad = []
        for r in range(6):
            msg = "parallel read %d" % r
            res = self.round(msg, hold_lock=bool(r % 2))
            self.assertEqual([rc for _o, _e, rc in res], [0] * 4, res)
            shown = [out for out, _e, _rc in res if msg in out]
            if len(shown) != 1:
                bad.append((r, len(shown)))
                continue
            self.assertTrue(shown[0].startswith(HEAD), shown[0][:300])
            self.assertNotIn(squad_claim.AGAIN, shown[0])
            for out, _e, _rc in res:
                if msg not in out and out.startswith("1 new message"):
                    self.assertIn(ELSEWHERE, out.splitlines()[0])
            self.assertEqual(self.unread_lead(), 0)
            self.assertIsNone(self.claim_row())
        self.assertEqual(bad, [], "(round, outputs that showed it)")

    def test_json_commands_at_once(self):
        self.say_store("json once")
        procs = [self.popen(["--json"] + c) for c in self.CMDS]
        res = [p.communicate(timeout=120) for p in procs]
        got = [json.loads(out).get("lead_messages") for out, _e in res]
        self.assertEqual(sum(1 for g in got if g), 1, res)
        self.assertEqual(sum(1 for _o, err in res if "json once" in err), 1)
        g = next(g for g in got if g)
        self.assertEqual([m["body"] for m in g["messages"]], ["json once"])
        self.assertFalse(g["shown_again"])


class ReaderGone(Case):
    """qa-bug-lead-message-lost-when-output-unread."""

    def closed_pipe_run(self, *cmd):
        rfd, wfd = os.pipe()
        os.close(rfd)
        p = self.popen(cmd, stdout=wfd)
        os.close(wfd)
        _o, err = p.communicate(timeout=60)
        return p.returncode, err

    def test_a_closed_pipe_keeps_the_message_new(self):
        self.say_store("lost read")
        rc, err = self.closed_pipe_run("next", "--squad", "api")
        self.assertEqual(rc, 1, err)
        self.assertIn("the output could not be written", err)
        self.assertIn("stay unread for the lead's next command", err)
        self.assertNotIn("Exception ignored", err)
        self.assertEqual(self.unread_lead(), 1)
        self.assertIsNone(self.claim_row())
        _rc, out, _e = self.lead("next", "--squad", "api")
        self.assertTrue(out.startswith(HEAD), out[:300])
        self.assertIn("lost read", out)
        self.assertNotIn(squad_claim.AGAIN, out)   # known undelivered
        _rc, out, _e = self.lead("next", "--squad", "api")
        self.assertNotIn("lost read", out)
        self.assertEqual(self.unread_lead(), 0)

    def test_thread_with_a_closed_pipe_marks_nothing(self):
        self.say_store("thread lost")
        rc, _err = self.closed_pipe_run("squad", "thread", "api", "--unread")
        self.assertEqual(rc, 1)
        self.assertEqual(self.unread_lead(), 1)
        _rc, out, _e = self.lead("squad", "thread", "api", "--unread")
        self.assertIn("thread lost", out)
        self.assertEqual(self.unread_lead(), 0)
        d = json.loads(self.lead("--json", "squad", "thread", "api")[1])
        self.assertEqual(d["unread"]["lead"], 0)

    def test_a_claim_that_was_never_confirmed_is_shown_again_marked(self):
        """The command claimed, then died before its output was confirmed
        (killed mid-write): the next command shows it again, marked."""
        self.say_store("maybe seen")
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        with mock.patch("os.getpid", return_value=dead.pid):
            p = squad_claim.take(self.conn(), "demo", "api")
        self.assertEqual([m["body"] for m in p["messages"]], ["maybe seen"])
        self.assertFalse(squad_claim.live(self.claim_row()))
        _rc, out, _e = self.lead("next", "--squad", "api")
        self.assertTrue(out.startswith(HEAD), out[:300])
        self.assertIn(squad_claim.AGAIN, out.splitlines()[0])
        self.assertIn("maybe seen", out)
        _rc, out, _e = self.lead("next", "--squad", "api")
        self.assertNotIn("maybe seen", out)
        self.assertIsNone(self.claim_row())

    def test_an_expired_lease_is_taken_over(self):
        self.say_store("slow writer")
        p = squad_claim.take(self.conn(), "demo", "api")   # alive: us
        _rc, out, _e = self.lead("next", "--squad", "api")
        self.assertNotIn("slow writer", out)
        self.assertTrue(out.startswith("1 new message in the thread of squad api "
                                       "is " + ELSEWHERE), out[:300])
        with mock.patch.object(squad_claim, "LEASE_S", 0.0):
            self.assertFalse(squad_claim.live(self.claim_row()))
        # The holder confirms late: the mark moves, nothing breaks.
        self.assertTrue(squad_claim.confirm(p))
        self.assertEqual(self.unread_lead(), 0)


class WakeAndLaunchClaims(Case):
    def test_a_wakes_claim_hides_them_from_the_woken_leads_commands(self):
        self.say_store("in your prompt")
        p = squad_claim.take(self.conn(), "demo", "api", by=squad_claim.WAKE)
        _rc, out, err = self.lead("next", "--squad", "api")
        self.assertNotIn("in your prompt", out + err)
        self.assertNotIn(ELSEWHERE, out + err)
        squad_claim.confirm(p)
        _rc, out, _e = self.lead("next", "--squad", "api")
        self.assertNotIn("in your prompt", out)

    def test_a_released_claim_is_shown_as_new(self):
        self.say_store("not started")
        p = squad_claim.take(self.conn(), "demo", "api", by=squad_claim.WAKE)
        squad_claim.release(p)
        _rc, out, _e = self.lead("next", "--squad", "api")
        self.assertIn("not started", out)
        self.assertNotIn(squad_claim.AGAIN, out)

    def test_woken_lead_reads_at_once_sees_it_once(self):
        """The woken lead's first command races the wake's confirm."""
        self.stopped_lead([[{"pm": ["next", "--squad", "api"]}]] * 3)
        for i in range(3):
            self.user("squad", "say", "api", "fast %d" % i)
            self.wait_for(lambda: len(self.records()) >= i + 2,
                          what="wake %d" % i)
            self.wait_settled()
            self.assertIn("fast %d" % i, self.prompt(i + 1))
            shown = [r for r in self.tool_results() if "fast %d" % i in r]
            self.assertEqual(shown, [], "the woken lead saw it again")
        self.assertEqual(self.unread_lead(), 0)

    def test_launch_confirms_its_claim(self):
        self.say_store("before launch")
        self.plan([[{"pm": ["next", "--squad", "api"]}]])
        self.launch()
        self.wait_settled()
        self.assertIn("before launch", self.prompt(0))
        self.assertEqual([r for r in self.tool_results()
                          if "before launch" in r], [])
        self.assertEqual(self.unread_lead(), 0)
        self.assertIsNone(self.claim_row())


CAP_FAKE = FAKE.replace(
    'if steps[:1] == ["fail_now"]:',
    'if steps[:1] and isinstance(steps[0], dict) and "cap" in steps[0]:\n'
    '    out({"type": "result", "subtype": steps[0]["cap"],\n'
    '         "is_error": True, "num_turns": 0, "total_cost_usd": 0.0})\n'
    '    sys.exit(0)\n'
    'if steps[:1] == ["fail_now"]:')


class FailedWakeWords(Case):
    """qa-bug-wake-at-cap-says-exit-status-0 and
    qa-bug-wake-startup-death-quotes-traceback-heade."""

    def at_cap(self, subtype, budget=None):
        with open(self.fake, "w") as f:
            f.write(CAP_FAKE % {"python": sys.executable})
        self.stopped_lead([[{"cap": subtype}]])
        if budget is not None:
            # As a launch with --budget stores it: the wake's resume
            # reuses it, so the run stops at that cap.
            from pmtool import squad_runtime
            st = squad_runtime.read_state("demo", "api")
            st["budget"] = budget
            squad_runtime.write_state("demo", "api", st)
        self.user("squad", "say", "api", "cap " + subtype)
        self.wait_for(lambda: len(self.records()) == 2, what="the resume")
        self.wait_for(self.failed, what="the after-run notice")
        self.wait_settled()
        self.assertEqual(self.unread_lead(), 1)
        n = self.failed()
        self.assertEqual(len(n), 1, n)
        self.assertIn("before it took a turn", n[0]["text"])
        self.user("squad", "ps")  # marks it stopped
        self.assertEqual(self.view()["lead"], "unreachable")
        return n[0]

    def test_budget_cap(self):
        # failed-wake-notice-names-a-runnable-command: twice the stored
        # cap, as the Squads row's cap note says it.
        n = self.at_cap("error_max_budget_usd", budget=20)
        self.assertIn("stopped at its budget cap before it took a turn",
                      n["text"])
        self.assertIn("still unread for it; pm squad resume api --budget 40 "
                      "resumes it with a higher cap, and it reads them at "
                      "its first pm command.", n["text"])
        self.assertEqual(n["command"], "pm squad resume api --budget 40")
        self.assertEqual(n["cause"], "budget")

    def test_budget_cap_with_no_stored_budget(self):
        n = self.at_cap("error_max_budget_usd")
        self.assertIn("pm squad resume api with a higher --budget resumes "
                      "it, and it reads them", n["text"])
        self.assertNotIn("USD", n["text"])
        self.assertIsNone(n["command"])

    def test_turn_cap(self):
        n = self.at_cap("error_max_turns")
        self.assertIn("stopped at its turn cap", n["text"])
        # The launch's default cap, stored: 400 turns.
        self.assertIn("pm squad resume api --max-turns 800 resumes it",
                      n["text"])
        self.assertEqual(n["command"], "pm squad resume api --max-turns 800")
        self.assertEqual(n["cause"], "max_turns")

    def test_a_lead_that_ends_before_its_wake_recorded_it(self):
        """The wake records the run and moves the lead's mark only after
        the lead started. A lead that ends at once (a cap, on a loaded
        machine) has its after-run wake judge it on those records: the
        after-run wake waits for the wake's launch claim to go, so the
        notice is said and the message stays unread."""
        with open(self.fake, "w") as f:
            f.write(CAP_FAKE % {"python": sys.executable})
        self.stopped_lead([[{"cap": "error_max_budget_usd"}]])
        self.say_store("cap while recording")
        real = squad_claim.confirm

        def late_confirm(p, conn=None):
            # The wake is slow to record: its lead's wrapper (and the
            # after-run wake it runs) ends first, or waits for us.
            wrapper = self.state()["pid"]
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline and \
                    squad_reach._sr().pid_exists(wrapper):
                time.sleep(0.05)
            return real(p, conn)
        with mock.patch.object(squad_claim, "confirm", late_confirm):
            self.user("squad", "wake", "api")
        self.wait_for(lambda: len(self.records()) == 2, what="the resume")
        self.wait_settled()
        n = self.failed()
        self.assertEqual(len(n), 1, n)
        self.assertIn("stopped at its budget cap before it took a turn",
                      n[0]["text"])
        self.assertEqual(self.unread_lead(), 1)

    def test_python_startup_death_quotes_the_error(self):
        self.stopped_lead()
        e = dict(self.base_env, PYTHONHOME=os.path.join(self.tmp, "nohome"))
        p = subprocess.run([sys.executable, "-E", squad_reach.BIN_PM] +
                           list(self.P) + ["squad", "say", "api", "boot"],
                           cwd=self.repo, env=e, capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIsNotNone(self.pending())

        def died():
            pid = (self.pending() or {}).get("pid")
            return pid and not squad_reach._sr().pid_exists(pid)
        self.wait_for(died, what="the wake to die")
        text = self.assert_one_failure("stopped before it reported")
        self.assertIn("Fatal Python error", text)
        self.assertNotIn("Current thread", text)

    def test_log_tail_picks_the_error_line(self):
        log = os.path.join(self.tmp, "w.log")
        cases = [
            ("Fatal Python error: Failed to import encodings module\n"
             "Python runtime state: core initialized\n"
             "ModuleNotFoundError: No module named 'encodings'\n\n"
             "Current thread 0x0000000202fea2c0 (most recent call first):\n"
             "  <no Python frame>\n",
             "Fatal Python error: Failed to import encodings module"),
            ("Traceback (most recent call last):\n  File \"x\", line 1\n"
             "ImportError: half-merged\n", "ImportError: half-merged"),
            ("pm: error: no project 'x'\n", "no project 'x'"),
        ]
        for body, want in cases:
            with open(log, "w") as f:
                f.write(body)
            self.assertEqual(squad_reach._log_tail({"log": log}), want)


class NeverLaunched(Case):
    def test_say_and_thread_say_it(self):
        out = self.user("squad", "say", "api", "early")
        self.assertEqual(out, "said in the thread of squad api (message 1); its "
                         "lead was never launched: pm squad launch api puts "
                         "it in its first prompt\n")
        text = self.user("squad", "thread", "api")
        self.assertEqual(text.splitlines()[-1], "Lead: not started")
