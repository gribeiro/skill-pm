"""Independent CLI checks for the Sprint 20 follow-up."""

import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
QUESTION = "Should we ship this?\nQA question marker"
GOAL = "QA approved roadmap goal"
PM = {"CODEX_THREAD_ID": "qa-s20-pm"}


class Sprint20RemainingCLI(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="qa-s20-cli-")
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name)
        home = self.repo / "home"
        data = home / "pmhome"
        data.mkdir(parents=True)
        self.env = {
            "HOME": str(home), "PM_HOME": str(data), "PM_DB": str(data / "pm.db"),
            "PM_SECRETS": "file", "PM_HOSTS": "0", "PM_INSIGHTS_AUTO": "0",
            "PM_CLAUDE_BIN": "/nonexistent/claude",
            "PM_CODEX_BIN": "/nonexistent/codex", "PATH": os.environ["PATH"],
        }
        subprocess.run(["git", "init", "-qb", "main"], cwd=self.repo, env=self.env,
                       check=True, timeout=20)
        self.pm("project", "set", "--base", "main", "--goal", "Sprint 20 QA")

    def pm(self, *args, actor=None, rc=0):
        result = subprocess.run([str(ROOT / "bin" / "pm"), "-p", "qa", *args],
                                env={**self.env, **(actor or {})}, cwd=self.repo,
                                text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, rc, (args, result.stdout, result.stderr))
        return result.stdout if rc == 0 else result.stderr

    def goal(self, title):
        result = self.pm("--json", "roadmap", "item", "add", title)
        identifier = str(json.loads(result)["item"]["id"])
        self.pm("roadmap", "approve", identifier)
        return identifier

    def test_question_and_goal_are_quoted_in_pm_output(self):
        self.pm("task", "add", "release", "Check the release")
        self.pm("task", "ask", "release", "--data", json.dumps({"questions": [{
            "header": "Release", "question": QUESTION,
            "options": [{"label": "Yes"}, {"label": "No"}],
        }]}), actor=PM)
        self.pm("task", "answer", "release", "--choice", "Yes")
        self.goal(GOAL)
        for args, indicators in (
            (("task", "answers", "--no-mark"), ("QA question marker",)),
            (("status",), ("QA question marker", GOAL)),
            (("next",), ("QA question marker", GOAL)),
            (("request", "wait", "--timeout", "0"), ("QA question marker", GOAL)),
            (("orient",), (GOAL,)),
        ):
            with self.subTest(args=args):
                text = self.pm(*args, actor=PM)
                outside = re.sub(r"^(`{4,})text\n.*?^\1$", "", text,
                                 flags=re.MULTILINE | re.DOTALL)
                outside = re.sub(r"“[^”\n]*”", "", outside)
                for marker in indicators:
                    self.assertIn(marker, text)
                    self.assertNotIn(marker, outside)

    def test_user_deleting_the_plan_returns_the_goal_to_the_pm(self):
        goal = self.goal(GOAL)
        self.pm("sprint", "add", "QA plan")
        self.pm("roadmap", "planned", goal, "--sprint", "QA plan", actor=PM)
        self.pm("task", "add", "hold", "Keep the sprint", "--sprint", "QA plan")
        refusal = self.pm("sprint", "delete", "QA plan", rc=2)
        self.assertIn("pm task drop", refusal)
        self.pm("task", "update", "hold", "--sprint", "")
        self.pm("sprint", "delete", "QA plan")
        item, = json.loads(self.pm("--json", "roadmap", "show"))["items"]
        self.assertEqual(item["state"], "approved")
        self.assertIsNotNone(item["pm_waiting"])
