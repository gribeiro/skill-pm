"""`pm update` where pm finds no project (pm-update-gate-outside-a-project).

The PM role is per project, and the gate let every PM-only command through
when there was no project to check it in. For a project's own commands that
is fine (the command reports the missing project), but `pm update` moves
the install every project shares and runs anywhere: another host session
could run it from a folder that is no project. Now, there, a host session
may run it only if it is the PM of some project on this computer (it could
run it from that project anyway); a sub-agent, a worker, a lead and the
request assistant are refused; ``--force-pm`` is logged under no project;
the user at a terminal runs it anywhere, as before (pmtool/pm_gate.py,
``INSTALL_WIDE``)."""

import contextlib
import io
import os
import unittest

from pmtool import cli, hosts
from tests.test_hosts import ACTORS, Base, GATE_WORDS

NO_PROJECT = "finds no project here"


def refused(err):
    return any(w in err for w in GATE_WORDS)


class UpdateGateNoProject(Base):
    """Base's cwd is a plain folder that is no project (``plain``: no row);
    ``demo`` exists and its PM is the session ``cc-pm-0001``. Not installed
    in this temp home, so an allowed caller gets pm update's own refusal
    (exit 1) and a refused one the gate's (exit 2)."""

    def setUp(self):
        super().setUp()
        from pmtool import home
        self.assertIsNone(home.app_link())  # never a real install to move
        hosts.claim(self.conn, "demo", self.actor("pm"))

    def run_here(self, who, *argv, cwd=None):
        out, err = io.StringIO(), io.StringIO()
        old = os.getcwd()
        os.chdir(cwd or self.plain)
        try:
            with self.env(who), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                rc = cli.main(list(argv))
        finally:
            os.chdir(old)
        return rc, err.getvalue()

    def assert_allowed(self, rc, err):
        self.assertFalse(refused(err), err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(rc, 1, err)  # pm update's own: not installed

    def test_the_user_runs_it_anywhere(self):
        for cwd in (self.plain, self.tmp):  # a plain folder; the home folder
            with self.subTest(cwd=cwd):
                self.assert_allowed(*self.run_here("user", "update", cwd=cwd))
        hosts.release(self.conn, "demo", self.actor("user"))
        self.assert_allowed(*self.run_here("user", "update"))

    def test_a_projects_pm_runs_it_outside_its_project(self):
        for cwd in (self.plain, self.tmp):
            with self.subTest(cwd=cwd):
                self.assert_allowed(*self.run_here("pm", "update", cwd=cwd))
        self.assert_allowed(*self.run_here("pm", "-p", "nosuch", "update"))

    def test_another_host_session_is_refused(self):
        for who in ("other", "codex", "agy"):
            for cwd in (self.plain, self.tmp):
                with self.subTest(who=who, cwd=cwd):
                    rc, err = self.run_here(who, "update", cwd=cwd)
                    self.assertEqual(rc, 2, err)
                    self.assertIn("`pm update` changes pm for every project",
                                  err)
                    self.assertIn(NO_PROJECT, err)
                    self.assertIn("the PM of no project", err)
        rc, err = self.run_here("other", "-p", "nosuch", "update")
        self.assertEqual(rc, 2, err)
        self.assertIn(NO_PROJECT, err)

    def test_an_anonymous_host_session_is_refused(self):
        rc, err = self.run_here({"CLAUDECODE": "1"}, "update")
        self.assertEqual(rc, 2, err)
        self.assertIn("has no session id", err)

    def test_pm_agents_are_refused_as_before(self):
        for who in ("lead", "worker", "assistant"):
            for extra in ((), ("--force-pm",)):
                with self.subTest(who=who, extra=extra):
                    rc, err = self.run_here(who, "update", *extra)
                    self.assertEqual(rc, 2, err)
                    self.assertIn("`pm update` is for the PM", err)

    def test_a_sub_agent_is_refused_even_of_the_pm_and_with_force(self):
        sub = dict(ACTORS["other"], **{hosts.PARENT_ENV:
                                       "claude-code:cc-pm-0001"})
        same = dict(ACTORS["pm"], **{hosts.PARENT_ENV:
                                     "claude-code:cc-other-0002"})
        for who in (sub, same):
            for extra in ((), ("--force-pm",)):
                with self.subTest(who=who, extra=extra):
                    rc, err = self.run_here(who, "update", *extra)
                    self.assertEqual(rc, 2, err)
                    self.assertIn("is a sub-agent of", err)
        self.assertNotIn("pm_force", [k for k, _ in self.events()])

    def test_a_bad_parent_value_counts_as_the_session_itself(self):
        bad = dict(ACTORS["pm"], **{hosts.PARENT_ENV: "nonsense"})
        rc, err = self.run_here(bad, "update")
        self.assert_allowed(rc, err)
        self.assertIn("is ignored", err)
        bad = dict(ACTORS["other"], **{hosts.PARENT_ENV: "nonsense"})
        rc, err = self.run_here(bad, "update")
        self.assertEqual(rc, 2, err)
        self.assertIn(NO_PROJECT, err)

    def test_force_pm_runs_it_and_is_logged_under_no_project(self):
        rc, err = self.run_here("other", "update", "--force-pm")
        self.assert_allowed(rc, err)
        self.assertIn("--force-pm: running it although", err)
        row = self.conn.execute(
            "SELECT project, data FROM events WHERE kind = 'pm_force'"
        ).fetchone()
        self.assertEqual(row["project"], "")
        self.assertIn('"session": "cc-other-0002"', row["data"])
        self.assertIn('"command": "pm update"', row["data"])

    def test_check_is_open_to_everyone(self):
        for who in ("user", "pm", "other", "lead", "worker", "assistant"):
            with self.subTest(who=who):
                rc, err = self.run_here(who, "update", "--check")
                self.assertFalse(refused(err), err)
                self.assertNotIn(NO_PROJECT, err)

    def test_nothing_is_claimed_or_changed(self):
        for who in ("other", "pm", "worker"):
            self.run_here(who, "update")
        self.assertEqual(hosts.get_role(self.conn, "demo")["session"],
                         "cc-pm-0001")
        self.assertEqual([k for k, _ in self.events()], ["pm_claim"])
        self.assertIsNone(hosts.get_role(self.conn, "plain"))

    def test_other_pm_only_commands_still_report_the_missing_project(self):
        # Only pm update belongs to no project; the rest stay as they were.
        rc, err = self.run_here("other", "-p", "nosuch", "sprint", "start",
                                "S9")
        self.assertFalse(refused(err), err)
        self.assertNotIn(NO_PROJECT, err)


if __name__ == "__main__":
    unittest.main()
