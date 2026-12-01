"""A squad wake that cannot start is always said in the thread
(squad-wake-never-silent; pmtool/squad_reach.py, docs/squad-messages.md
section 12.8).

Every way the detached ``pm squad wake`` can die before it reports ends in
one ``wake_failed`` notice with words the user can act on:

- the folder the lead's last run worked in is gone, or was never
  recorded (the wake runs with ``-p`` and ``--repo``, never from the cwd);
- the child can't be spawned at all (kick() says so at once);
- ``pm`` exits at startup: an import error in a half-updated checkout, a
  database at a newer schema;
- the child is killed;
- the wake log can't be written.

The fake lead of tests/test_squad_reach.py is the only "claude" started.
The Chrome checks (PM_BROWSER_TESTS=1) show "Can't be reached" with the
reason on the board.
"""

import json
import os
import signal
import subprocess
import threading
import time
import unittest
from unittest import mock

from pmtool import db, squad_reach, squad_runtime, squads
from pmtool import squad_messages as sm
from tests import test_squad_msg_board as tb
from tests.test_board_leftovers_3 import BROWSER
from tests.test_squad_reach import Base

GRACE = 0.3


def broken_checkout(root):
    """A copy of bin/pm next to a pmtool package that fails to import: a
    checkout caught half-way through an update."""
    os.makedirs(os.path.join(root, "bin"))
    os.makedirs(os.path.join(root, "pmtool"))
    with open(squad_reach.BIN_PM) as f, \
            open(os.path.join(root, "bin", "pm"), "w") as out:
        out.write(f.read())
    with open(os.path.join(root, "pmtool", "__init__.py"), "w") as f:
        f.write("")
    with open(os.path.join(root, "pmtool", "cli.py"), "w") as f:
        f.write("raise ImportError('half-merged checkout: cli.py is "
                "missing main')\n")
    return os.path.join(root, "bin", "pm")


def sleeper(root):
    """A pm stand-in that hangs until it is killed."""
    path = os.path.join(root, "pm-sleeps")
    with open(path, "w") as f:
        f.write("import time\ntime.sleep(60)\n")
    return path


class WakeCase(Base):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(squad_reach, "WAKE_GRACE_S", GRACE)
        p.start()
        self.addCleanup(p.stop)

    def stopped_lead(self, runs=()):
        self.plan([[]] + list(runs))
        self.launch()
        self.wait_settled()
        self.user("squad", "ps")  # marks it stopped
        sq = squads.get_squad(self.conn(), "demo", "api")
        self.assertEqual(sq["status"], "stopped")

    def view(self):
        return squad_reach.extend(self.conn(), "demo", self.thread())

    def failed(self):
        return [n for n in self.view()["notices"] if n["kind"] == "wake_failed"]

    def pending(self):
        return squad_reach.pending(self.conn(), "demo", "api")

    def wait_child_gone(self, conn=None):
        """Without reaping it: its exit status stays for settle()."""
        def gone():
            rec = squad_reach.pending(conn or self.conn(), "demo", "api")
            if rec is None:
                return True
            proc = squad_runtime._CHILDREN.get(rec.get("pid"))
            return proc is not None and proc.poll() is not None
        self.wait_for(gone, what="the detached wake to end")

    def assert_one_failure(self, needle):
        """Reported once, however many readers come after."""
        self.wait_for(self.failed, timeout=10, what="the failure notice")
        for _ in range(3):
            self.view()
            self.user("--json", "squad", "thread", "api", "--no-mark")
        notes = self.failed()
        self.assertEqual(len(notes), 1, notes)
        self.assertIn(needle, notes[0]["text"])
        self.assertEqual(self.view()["lead"], "unreachable")
        # A wake that reported removes its pending row as its last step,
        # after the notice (readers leave a reported row alone until
        # WAKE_GRACE_S, and it no longer counts as waking): the row is
        # gone once the wake has ended.
        self.wait_child_gone()
        self.assertIsNone(self.pending())
        self.assertEqual(self.thread()["unread"]["lead"], 1)
        return notes[0]["text"]


class FolderTest(WakeCase):
    def setUp(self):
        super().setUp()
        # The checkout names its project, as a real one does (folder name
        # or pm.project): the wake's fallback --repo must be this project's.
        subprocess.run(["git", "-C", self.repo, "config", "pm.project",
                        "demo"], check=True)

    def test_a_removed_worktree_is_said_with_what_to_do(self):
        self.stopped_lead()
        st = self.state()
        gone = os.path.join(self.tmp, "removed-worktree")
        st["cwd"] = gone
        squad_runtime.write_state("demo", "api", st)
        out = self.user("squad", "say", "api", "Still there?")
        self.assertIn("waking it up", out)
        text = self.assert_one_failure("the folder its last run worked in, "
                                       "%s, is gone" % gone)
        self.assertIn("pm squad launch api, run in the squad's checkout, "
                      "starts a new lead with them in its first prompt", text)
        self.assertIn("recreate that folder and run pm squad wake api", text)
        self.assertNotIn("the next message tries again", text)
        # The notice carries why another message won't help: the board's
        # top line words it (squad-thread-data.js deliveryTexts).
        self.assertEqual([n.get("cause") for n in self.failed()], ["folder_gone"])
        # No claude was started for it: it would work in another folder.
        self.assertEqual(len(self.records()), 1)
        # The wake ran with explicit -p and --repo (the project's checkout,
        # not the state folder), and wrote its answer to its log.
        with open(squad_reach.wake_log("demo", "api")) as f:
            log = f.read()
        self.assertIn('"woken": false', log)
        self.assertNotIn("not a git repository", log)

    def test_no_recorded_folder_through_the_board(self):
        """The board's POST has no checkout of its own: the wake's --repo
        is the project's main checkout, found from its events."""
        self.stopped_lead()
        st = self.state()
        st.pop("cwd", None)
        squad_runtime.write_state("demo", "api", st)
        sq = squads.get_squad(self.conn(), "demo", "api")
        self.say_store("hi")
        with mock.patch.object(squad_reach, "_spawn_detached",
                               wraps=squad_reach._spawn_detached) as spawn:
            self.assertEqual(squad_reach.kick(self.conn(), "demo", "api"),
                             "waking")
        argv = spawn.call_args[0][0]
        self.assertEqual(argv[argv.index("--repo") + 1],
                         os.path.realpath(self.repo))
        self.assertEqual(argv[argv.index("-p") + 1], "demo")
        self.assertEqual(sq["name"], "api")
        self.assert_one_failure("pm has no record of the folder its last "
                                "run worked in")

    def test_wake_repo_prefers_the_last_runs_folder(self):
        c = self.conn()
        self.assertEqual(squad_reach.wake_repo(c, "demo", {"cwd": self.tmp}),
                         self.tmp)
        self.assertEqual(squad_reach.wake_repo(
            c, "demo", {"cwd": "/no/such"}, self.repo),
            os.path.realpath(self.repo))
        # Another project's checkout is no fallback.
        other = self.make_repo("other")
        subprocess.run(["git", "-C", other, "config", "pm.project", "other"],
                       check=True)
        self.assertNotEqual(squad_reach.wake_repo(c, "demo", {}, other),
                            os.path.realpath(other))


class StartupTest(WakeCase):
    def test_a_child_that_dies_at_startup(self):
        """An import error in a half-updated checkout: pm never reaches
        wake(); the next reader says so, once, with pm's own words."""
        self.stopped_lead()
        bad = broken_checkout(os.path.join(self.tmp, "half"))
        with mock.patch.object(squad_reach, "BIN_PM", bad):
            out = self.user("squad", "say", "api", "Are you there?")
        self.assertIn("waking it up", out)
        self.assertEqual(self.view()["lead"], "waking")
        self.wait_child_gone()
        text = self.assert_one_failure("pm squad wake stopped before it "
                                       "reported")
        self.assertIn("half-merged checkout: cli.py is missing main", text)
        self.assertIn("api-wake.log", text)
        self.assertIn("the next message tries again (or pm squad wake api)",
                      text)
        self.assertEqual(len(self.records()), 1)
        # Fixed: the next message wakes it with both.
        self.plan([[], [{"pm": ["squad", "say", "api", "back"]}]])
        self.user("squad", "say", "api", "Now?")
        self.wait_for(lambda: self.lead_said("back"), what="the wake")
        self.wait_settled()
        self.assert_fenced(self.prompt(1), "Are you there?")
        self.assert_fenced(self.prompt(1), "Now?")
        self.assertEqual([n["kind"] for n in self.view()["notices"]],
                         ["wake_failed", "woken"])

    def test_a_newer_schema(self):
        """pm refuses a database newer than it knows at startup."""
        self.stopped_lead()
        c = self.conn()
        self.say_store("hello")
        version = c.execute("PRAGMA user_version").fetchone()[0]
        c.execute("PRAGMA user_version = %d" % (version + 1))
        try:
            self.assertEqual(squad_reach.kick(c, "demo", "api"), "waking")
            self.wait_child_gone(c)
        finally:
            c.execute("PRAGMA user_version = %d" % version)
        self.assert_one_failure("newer than this pm knows")

    def test_a_child_that_cannot_be_spawned(self):
        self.stopped_lead()
        missing = os.path.join(self.tmp, "no-python")
        with mock.patch.object(squad_reach, "wake_argv",
                               lambda *a, **k: [missing]):
            d = json.loads(self.user("--json", "squad", "say", "api", "hi"))
        self.assertEqual(d["lead"], "unreachable")
        self.assertEqual(d["thread"]["lead"], "unreachable")
        text = self.assert_one_failure("pm squad wake could not be started")
        self.assertIn("No such file or directory", text)

    def test_say_text_when_it_cannot_be_reached(self):
        self.stopped_lead()
        with mock.patch.object(squad_reach, "wake_argv",
                               lambda *a, **k: [os.path.join(self.tmp, "x")]):
            out = self.user("squad", "say", "api", "hi")
        self.assertIn("its lead had stopped and could not be woken (pm squad "
                      "thread api says why)", out)

    def test_a_killed_child(self):
        self.stopped_lead()
        with mock.patch.object(squad_reach, "BIN_PM", sleeper(self.tmp)):
            self.user("squad", "say", "api", "hi")
        rec = self.wait_for(lambda: (self.pending() or {}).get("pid") and
                            self.pending(), what="the pid")
        time.sleep(GRACE + 0.1)
        # Alive after the grace period: still waking, nothing said yet.
        self.assertEqual(self.view()["lead"], "waking")
        self.assertEqual(self.failed(), [])
        os.kill(rec["pid"], signal.SIGKILL)
        self.wait_child_gone()
        text = self.assert_one_failure("pm squad wake stopped before it "
                                       "reported (signal 9)")
        self.assertIn("wrote nothing (it may have been killed)", text)

    def test_a_stuck_child_is_reported_after_the_limit(self):
        self.stopped_lead()
        with mock.patch.object(squad_reach, "BIN_PM", sleeper(self.tmp)):
            self.user("squad", "say", "api", "hi")
        rec = self.wait_for(lambda: (self.pending() or {}).get("pid") and
                            self.pending(), what="the pid")
        self.addCleanup(lambda: os.kill(rec["pid"], signal.SIGKILL))
        sq = squads.get_squad(self.conn(), "demo", "api")
        self.assertFalse(squad_reach.settle(self.conn(), "demo", sq))
        self.assertTrue(squad_reach.settle(
            self.conn(), "demo", sq,
            now=time.time() + squad_reach.WAKE_MAX_S + 1))
        self.assert_one_failure("has been running for more than 10 minutes")

    def test_an_unwritable_log(self):
        self.stopped_lead([[{"pm": ["squad", "say", "api", "back"]}]])
        log = squad_reach.wake_log("demo", "api")
        os.makedirs(log)  # a folder where the log should be: can't open it
        bad = broken_checkout(os.path.join(self.tmp, "half"))
        with mock.patch.object(squad_reach, "BIN_PM", bad):
            self.user("squad", "say", "api", "first")
        self.wait_child_gone()
        text = self.assert_one_failure("its output could not be written to "
                                       + log)
        # The wake itself doesn't need its log.
        self.user("squad", "say", "api", "second")
        self.wait_for(lambda: self.lead_said("back"), what="the wake")
        self.wait_settled()
        self.assertTrue(text)


class OnceTest(WakeCase):
    def test_readers_at_once_record_it_once(self):
        self.stopped_lead()
        bad = broken_checkout(os.path.join(self.tmp, "half"))
        with mock.patch.object(squad_reach, "BIN_PM", bad):
            self.user("squad", "say", "api", "hi")
        self.wait_child_gone()
        time.sleep(GRACE)
        sq = squads.get_squad(self.conn(), "demo", "api")
        results, go = [], threading.Event()

        def reader():
            c = db.connect()
            try:
                go.wait(5)
                results.append(squad_reach.settle(c, "demo", sq))
            finally:
                c.close()
        ts = [threading.Thread(target=reader) for _ in range(6)]
        for t in ts:
            t.start()
        go.set()
        for t in ts:
            t.join(30)
        self.assertEqual(results.count(True), 1, results)
        self.assertEqual(len(self.events("squad_wake")), 1)

    def test_a_wake_that_reported_leaves_no_pending_row(self):
        self.stopped_lead([[{"pm": ["squad", "say", "api", "back"]}]])
        self.user("squad", "say", "api", "hi")
        self.wait_for(lambda: self.lead_said("back"), what="the wake")
        self.wait_settled()
        self.wait_for(lambda: self.pending() is None, what="the row cleared")
        self.assertEqual([n["kind"] for n in self.view()["notices"]],
                         ["woken"])

    def test_read_meanwhile_nothing_is_said(self):
        """The messages reached the lead some other way before the dead
        wake was noticed: no failure to report."""
        self.stopped_lead()
        bad = broken_checkout(os.path.join(self.tmp, "half"))
        with mock.patch.object(squad_reach, "BIN_PM", bad):
            self.user("squad", "say", "api", "hi")
        self.wait_child_gone()
        sm.mark_read(self.conn(), "demo", "api", sm.LEAD)
        time.sleep(GRACE)
        self.assertEqual(self.failed(), [])
        self.assertIsNone(self.pending())

    def test_the_token_is_not_passed_to_the_lead(self):
        self.stopped_lead([[{"pm": ["squad", "say", "api", "back"]}]])
        self.user("squad", "say", "api", "hi")
        self.wait_for(lambda: self.lead_said("back"), what="the wake")
        self.wait_settled()
        out = subprocess.run(["ps", "eww", "-o", "command="], text=True,
                             stdout=subprocess.PIPE).stdout
        self.assertNotIn(squad_reach.TOKEN_ENV + "=", out)
        argv = self.records()[1]["argv"]
        self.assertIn("--resume", argv)


class AllowListTest(unittest.TestCase):
    def test_the_lead_may_run_pm_squad_wake(self):
        for trust in squad_runtime.TRUST_PROFILES:
            self.assertIn("Bash(pm *)", squad_runtime.allow_list(trust))


# ------------------------------------------------------------ Chrome

@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class WakeFailsInChrome(tb.SquadThreadChrome):
    """The board says "Can't be reached", with the reason in the thread's
    notice, for a removed folder and for a wake that dies at startup."""

    launched = tb.TestThreadInChrome.launched

    def git_repo(self, name):
        repo = os.path.join(self.b.tmp, name)
        os.makedirs(repo, exist_ok=True)
        subprocess.run(["git", "init", "-q", repo], check=True)
        subprocess.run(["git", "-C", repo, "-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit",
                        "-q", "--allow-empty", "-m", "init"], check=True)
        subprocess.run(["git", "-C", repo, "config", "pm.project", tb.PROJECT], check=True)
        return repo

    def send(self, name, text):
        b = self.load("/squad/" + name)
        self.click(".sq-crumb-btn")
        # The thread is painted: openThread's own focus (the question's first
        # choice when one waits, as for "web") runs right after its first
        # paint. Focusing the box before that lost the focus to it on a slow
        # load ("timed out waiting for focus on #sq-say").
        b.wait("document.getElementById('sq-thread').open && !!document.getElementById('sq-say')"
               " && !!document.querySelector('#sq-msgs .sq-msg[data-id]')")
        b.js("document.getElementById('sq-say').focus(), 1")
        b.wait("document.activeElement.id === 'sq-say'")
        tb.typed(b, text)
        tb.ctrl_enter(b)
        b.wait("document.getElementById('announcer').textContent.indexOf('being woken up') >= 0", 5)
        return b

    def unreachable(self, b, needle, shot):
        b.wait("document.getElementById('sq-lead').innerText.indexOf(\"Can't be reached\") >= 0", 30)
        self.assertTrue(b.js("!!document.querySelector('#sq-lead .req-wait.is-alert')"))
        b.wait("!!document.querySelector('.sq-notice[data-kind=\"wake_failed\"]')", 5)
        notes = b.js("[...document.querySelectorAll('.sq-notice[data-kind=\"wake_failed\"] .sq-notice-text')]"
                     ".map(n => n.textContent)")
        self.assertEqual(len(notes), 1, notes)
        self.assertIn(needle, notes[0])
        self.top = b.js("document.querySelector('#sq-lead .sq-lead-detail').textContent")
        time.sleep(0.4)
        b.shot(shot)
        self.close_sheet()
        return notes[0]

    def test_1_removed_folder(self):
        self.launched("core", "stopped")
        gone = os.path.join(self.b.tmp, "removed-worktree")
        squad_runtime.write_state(tb.PROJECT, "core", {"cwd": gone})
        self.addCleanup(squad_runtime.write_state, tb.PROJECT, "core", {})
        b = self.send("core", "Is anyone there?")
        note = self.unreachable(b, "is gone (a removed worktree?)", "wake-folder-gone-1440")
        top = self.top
        self.assertIn("pm squad launch core", note)
        # The top line words the cause: another message won't wake it.
        self.assertIn("the folder its last run worked in is gone", top)
        self.assertNotIn("Your next message tries again", top)

    def test_2_wake_dies_at_startup(self):
        self.launched("web", "stopped")
        squad_runtime.write_state(tb.PROJECT, "web", {"cwd": self.git_repo("web-repo")})
        self.addCleanup(squad_runtime.write_state, tb.PROJECT, "web", {})
        bad = broken_checkout(os.path.join(self.b.tmp, "half"))
        with mock.patch.object(squad_reach, "BIN_PM", bad), \
                mock.patch.object(squad_reach, "WAKE_GRACE_S", 1.0):
            b = self.send("web", "Wake up, please.")
            self.assertIn("Waking up", b.js("document.getElementById('sq-lead').innerText"))
            note = self.unreachable(b, "pm squad wake stopped before it reported", "wake-dies-1440")
            top = self.top
        self.assertIn("half-merged checkout", note)
        self.assertIn("Your next message tries again", top)  # a retry may work here


if __name__ == "__main__":
    unittest.main()
