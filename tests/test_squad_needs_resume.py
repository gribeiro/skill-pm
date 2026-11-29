"""``needs_resume`` in ``pm status --squads`` / ``pm squad ps`` and
``released`` in ``pm squad integrate``. Leads run as a fake ``claude``."""

import os
import signal
import sys
import time
import unittest
from unittest import mock

from pmtool import squad_runtime, squads
from tests.test_squad_merge import SquadMergeTestCase
from tests.test_squad_runtime import FAKE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class NeedsResumeTest(SquadMergeTestCase):
    def setUp(self):
        super().setUp()
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        fake = os.path.join(bindir, "claude")
        with open(fake, "w") as f:
            f.write(FAKE % {"python": sys.executable})
        os.chmod(fake, 0o755)
        env = mock.patch.dict(os.environ, {
            "PM_HOME": os.path.join(self.tmp, "pmhome"),
            "PM_CLAUDE_BIN": fake, "FAKE_CLAUDE_MODE": "wait"})
        env.start()
        self.addCleanup(env.stop)
        self.pids = []
        self.addCleanup(self._kill_all)
        self.ok(*self.G, "squad", "add", "web", "--goal", "Web",
                "--scope", "src/web/**")

    def _kill_all(self):
        for pid in self.pids:
            try:
                os.killpg(pid, signal.SIGKILL)  # wrapper and claude
            except (ProcessLookupError, PermissionError):  # EPERM: only zombies left (macOS)
                pass
            proc = squad_runtime._CHILDREN.pop(pid, None)
            if proc is not None:
                proc.wait(timeout=10)

    def launch(self, name, mode="wait"):
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": mode}):
            d = self.j(*self.G, "squad", "launch", name)
        self.pids.append(d["pid"])
        if mode == "exit":
            deadline = time.monotonic() + 10
            while squad_runtime.pid_exists(d["pid"]):
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.05)
            self.j(*self.G, "squad", "ps")  # notices the exit
        return d

    def rows(self, *argv):
        d = self.j(*self.G, *(argv or ("status", "--squads")))
        return {r["name"]: r for r in d["squads"]}

    def cross_squad(self):
        """api-greet merged into squad/api; web-greeting depends on it."""
        self.task("api-greet", ["src/api/greet.py"])
        self.ok(*self.G, "merge", "api-greet", "--into", "squad/api")
        self.ok(*self.G, "task", "add", "web-greeting", "W", "--squad",
                "web", "--dep", "api-greet")

    def test_integrate_releases_and_flags_stopped_lead(self):
        self.cross_squad()
        self.launch("web", mode="exit")
        rows = self.rows()
        self.assertEqual(rows["web"]["status"], "stopped")
        self.assertFalse(rows["web"]["needs_resume"])
        self.assertIsNone(rows["web"]["resume_reason"])
        self.assertFalse(rows["api"]["needs_resume"])  # nothing ready
        self.assertFalse(self.rows("squad", "ps")["web"]["needs_resume"])

        d = self.j(*self.G, "squad", "integrate", "api")
        self.assertEqual(d["released"], {"web": ["web-greeting"]})

        rows = self.rows()
        web = rows["web"]
        self.assertTrue(web["needs_resume"])
        self.assertIn("web-greeting", web["resume_reason"])
        self.assertEqual(web["resume_cmd"], "pm squad resume web")
        self.assertFalse(rows[squads.SUPERVISOR]["needs_resume"])
        self.assertIn("resume: pm squad resume web",
                      self.ok(*self.G, "status", "--squads"))
        ps = self.rows("squad", "ps")["web"]
        self.assertEqual((ps["needs_resume"], ps["resume_cmd"]),
                         (True, "pm squad resume web"))
        self.assertIn("resume: pm squad resume web",
                      self.ok(*self.G, "squad", "ps"))

    def test_integrate_text_and_supervisor_bucket(self):
        self.cross_squad()
        self.ok(*self.G, "task", "add", "top", "T", "--dep", "api-greet")
        self.launch("web", mode="exit")
        out = self.ok(*self.G, "squad", "integrate", "api")
        self.assertIn("released: web: web-greeting "
                      "(resume: pm squad resume web)", out)
        self.assertIn("released: (supervisor): top", out)

    def test_integrate_running_lead_no_hint(self):
        self.cross_squad()
        self.launch("web")
        d = self.j(*self.G, "squad", "integrate", "api")
        self.assertEqual(d["released"], {"web": ["web-greeting"]})
        # Integrate again is refused (nothing new), so check text on a
        # fresh change.
        self.task("api-two", ["src/api/two.py"])
        self.ok(*self.G, "merge", "api-two", "--into", "squad/api")
        self.ok(*self.G, "task", "add", "web-two", "W2", "--squad", "web",
                "--dep", "api-two")
        out = self.ok(*self.G, "squad", "integrate", "api")
        self.assertIn("released: web: web-two", out)
        self.assertNotIn("(resume:", out)

    def test_nothing_released(self):
        self.cross_squad()
        self.task("api-x", ["src/api/x.py"])
        self.ok(*self.G, "merge", "api-x", "--into", "squad/api")
        self.ok(*self.G, "squad", "integrate", "api")
        self.task("api-y", ["src/api/y.py"])
        self.ok(*self.G, "merge", "api-y", "--into", "squad/api")
        d = self.j(*self.G, "squad", "integrate", "api")
        self.assertEqual(d["released"], {})

    def test_running_lead_never_flagged(self):
        self.ok(*self.G, "task", "add", "w1", "W1", "--squad", "web")
        self.ok(*self.G, "task", "add", "w2", "W2", "--squad", "web")
        self.ok(*self.G, "task", "move", "w2", "in_progress")
        self.launch("web")
        self.assertFalse(self.rows()["web"]["needs_resume"])
        ps = self.rows("squad", "ps")["web"]
        self.assertEqual((ps["alive"], ps["needs_resume"]), (True, False))

    def test_never_launched_gets_launch_hint(self):
        self.ok(*self.G, "task", "add", "w1", "W1", "--squad", "web")
        web = self.rows()["web"]
        self.assertTrue(web["needs_resume"])
        self.assertEqual(web["resume_cmd"], "pm squad launch web")
        self.assertIn("resume: pm squad launch web",
                      self.ok(*self.G, "status", "--squads"))
        self.assertEqual(self.rows("squad", "ps")["web"]["resume_cmd"],
                         "pm squad launch web")
        self.assertFalse(self.rows()["ui"]["needs_resume"])  # no tasks

    def test_in_progress_without_live_lead(self):
        self.ok(*self.G, "task", "add", "w1", "W1", "--squad", "web")
        self.ok(*self.G, "task", "move", "w1", "in_progress")
        self.launch("web", mode="exit")
        web = self.rows()["web"]
        self.assertTrue(web["needs_resume"])
        self.assertIn("in progress with no live lead: w1",
                      web["resume_reason"])

    def test_supervisor_row_never_flagged(self):
        self.ok(*self.G, "task", "add", "top", "T")
        self.assertFalse(self.rows()[squads.SUPERVISOR]["needs_resume"])


class SkillTextTest(unittest.TestCase):
    def test_skill_sentences(self):
        with open(os.path.join(ROOT, "skills", "pm", "SKILL.md")) as f:
            text = " ".join(f.read().split())
        for s in ("`needs_resume`",
                  "read `released`",
                  "exits whenever nothing is ready",
                  "`--message` must carry the decision itself",
                  "pm task show <esc> --json",
                  "`waiting_on_integration` tasks and the squads they "
                  "wait on"):
            self.assertIn(s, text)


if __name__ == "__main__":
    unittest.main()
