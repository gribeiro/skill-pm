"""``pm qa plan``'s command lines for a sprint whose stored name holds a
line break, quotes, ``$()``, backticks, ESC or a bidi control
(sprint-names-in-error-text-and-qa-plan).

* ``launch_cmd`` (``pm squad resume qa --message '...'``): the name is
  prose in the message, shown on one line without control characters or
  bidi controls, and the message is one single-quoted word: pasted into
  bash it runs that one command with that one message, nothing else.
* The archived squad's ``then pm qa plan NAME``: the name must be exact,
  so a name that can't be typed back (a line break, a control character,
  a bidi control) gets no command line but a sentence saying why.

Each command is run by bash with ``pm`` as a shell function that only
records its arguments, in an empty folder where nothing may appear."""
import os
import shlex
import shutil
import subprocess
import tempfile
import unittest

from pmtool import db, qa, sprint_text
from pmtool.sprint_label import sprint_label
from tests.test_qa import P, QATestCase

RLO = "‮"
NAMES = (
    "S1\nrm -rf made-by-newline",
    "Bob's \"sprint\"",
    "S $(touch made-by-dollar)",
    "S `touch made-by-backtick`",
    "S" + RLO + "1 ;touch made-by-bidi",
    "S\x1b]0;title\x07\x1b[2Kx",
    "S'; touch made-by-quote; echo '",
)
BASH = shutil.which("bash")


def pasted(test, cmd):
    """The arguments ``pm`` gets when ``cmd`` is pasted into bash; fails
    ``test`` if the line made a file or printed anything else."""
    d = tempfile.mkdtemp()
    test.addCleanup(shutil.rmtree, d, True)
    script = 'pm() { printf "%s\\0" "$@"; }\n' + cmd + "\n"
    res = subprocess.run([BASH, "--noprofile", "--norc", "-c", script],
                         cwd=d, capture_output=True, timeout=20)
    test.assertEqual((res.returncode, res.stderr), (0, b""), cmd)
    test.assertEqual(os.listdir(d), [], cmd)
    return res.stdout.decode("utf-8").split("\0")[:-1]


@unittest.skipUnless(BASH, "bash not found")
class QaLaunchCmdPastes(unittest.TestCase):
    def test_resume_line_runs_one_command(self):
        for name in NAMES:
            with self.subTest(name=name):
                cmd = qa.launch_cmd({"name": "qa", "lead_session": "s"},
                                    "qa-s1", name)
                self.assertNotIn("\n", cmd)
                self.assertFalse(sprint_text.has_unsafe(cmd), cmd)
                msg = sprint_label(name) + " closed: run qa-s1"
                self.assertEqual(shlex.split(cmd), ["pm", "squad", "resume",
                                                    "qa", "--message", msg])
                self.assertEqual(pasted(self, cmd),
                                 ["squad", "resume", "qa", "--message", msg])

    def test_plan_line_names_the_sprint_exactly_or_not_at_all(self):
        for name in NAMES:
            with self.subTest(name=name):
                text = qa.plan_cmd_text(name)
                if sprint_text.one_line(name) != name:
                    self.assertEqual(text, qa.NO_PLAN_CMD)
                    continue
                self.assertEqual(pasted(self, text), ["qa", "plan", name])
        self.assertEqual(qa.plan_cmd_text("Sprint 3"), "pm qa plan 'Sprint 3'")
        self.assertIn("bidi control", qa.NO_PLAN_CMD)


@unittest.skipUnless(BASH, "bash not found")
class QaPlanStoredNameEndToEnd(QATestCase):
    """A sprint stored with such a name before the door refused it."""

    def test_close_prints_a_line_that_runs_one_command(self):
        self.ok(*P, "project", "set", "--qa")
        self.ok(*P, "squad", "update", "qa", "--lead-session", "sess-1")
        self.sprint_with_work()
        bad = "S1 $(touch x)\n`id`" + RLO + "\x1b[2K'q'"
        conn = db.connect()
        with conn:
            conn.execute("UPDATE sprints SET name = ? WHERE name = 'Sprint 1'",
                         (bad,))
            conn.execute("UPDATE tasks SET sprint = ? WHERE sprint = 'Sprint 1'",
                         (bad,))
        conn.close()
        text = self.ok(*P, "sprint", "close")
        (line,) = [x for x in text.splitlines()
                   if x.startswith("qa: start it with: ")]
        cmd = line[len("qa: start it with: "):]
        args = pasted(self, cmd)
        self.assertEqual(args[:4], ["squad", "resume", "qa", "--message"])
        self.assertEqual(args[4], "Sprint S1 $(touch x) `id`[2K'q' closed: "
                                  "run " + qa.task_slug(bad))
        q = self.pm_j("qa", "plan")
        self.assertEqual(q["launch_cmd"], cmd)


if __name__ == "__main__":
    unittest.main()
