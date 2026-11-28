"""Regression tests for the PM-role holes QA's Sprint 15 pass found
(fix-s15-pm-role; docs/qa/sprint-15/standalone.md): ``PM_HOSTS=0`` on the
real database, ``pm pm release --force`` by sub-agents and pm's agents,
the demotion notice on a winning reclaim, the ids ``pm pm status`` and
``pm host list`` hand to sessions that are not the PM, and ``pm worker
launch --help``'s ``--model`` text."""

import contextlib
import io
import json
import os
from unittest import mock

from pmtool import cli, hosts, plugin_trust
from tests.test_hosts import ACTORS, Base, clean_env

SUB = {"CODEX_THREAD_ID": "cx-sub-0009",
       hosts.PARENT_ENV: "codex:cx-thread-0003"}
REAL = "/nowhere/.servicepm/pm.db"  # what real_state() returns on real data


class PmHostsOffOnlyForTempDatabases(Base):
    def real(self):
        return mock.patch.object(plugin_trust, "real_state",
                                 return_value=REAL)

    def test_active_ignores_pm_hosts_0_on_the_real_database(self):
        with self.real():
            self.assertTrue(hosts.active({hosts.ENABLE_ENV: "0"}))
            self.assertTrue(hosts.ignored_off({hosts.ENABLE_ENV: "0"}))
            self.assertTrue(hosts.active({}))
            self.assertFalse(hosts.ignored_off({}))
        with mock.patch.object(plugin_trust, "real_state",
                               return_value=None):
            self.assertFalse(hosts.active({hosts.ENABLE_ENV: "0"}))
            self.assertFalse(hosts.ignored_off({hosts.ENABLE_ENV: "0"}))
            self.assertFalse(hosts.active({}))
            self.assertTrue(hosts.active({hosts.ENABLE_ENV: "1"}))

    def test_pm_hosts_0_does_not_open_the_gate_on_the_real_database(self):
        hosts.claim(self.conn, "demo", self.actor("pm"))
        with self.real():
            rc, _, err = self.run_as(dict(ACTORS["other"],
                                          **{hosts.ENABLE_ENV: "0"}),
                                     "sprint", "start", "S1")
        self.assertEqual(rc, 2)
        self.assertIn("is for the PM of demo", err)
        self.assertIn("PM_HOSTS=0 is ignored: this is pm's real database",
                      err)

    def test_pm_hosts_0_still_turns_hosts_off_for_a_temp_database(self):
        hosts.claim(self.conn, "demo", self.actor("pm"))
        rc, _, err = self.run_as(dict(ACTORS["other"],
                                      **{hosts.ENABLE_ENV: "0"}),
                                 "sprint", "start", "S1")
        self.assertNotIn("is for the PM", err)
        self.assertNotIn("is ignored", err)


class ReleaseForce(Base):
    def setUp(self):
        super().setUp()
        hosts.claim(self.conn, "demo", self.actor("codex"))

    def test_subagent_and_pm_agents_cannot_release_with_force(self):
        for who in (SUB, "worker", "lead", "assistant"):
            for force in ([], ["--force"]):
                with self.subTest(who=who, force=force):
                    rc, _, err = self.run_as(who, "pm", "release", *force)
                    self.assertEqual(rc, 2, err)
                    self.assertIn("only that session or the user", err)
                    self.assertIn("--force included", err)
                    role = hosts.get_role(self.conn, "demo")
                    self.assertEqual(role["session"], "cx-thread-0003")
        self.assertNotIn("pm_release", [k for k, _ in self.events()])

    def test_subagent_refusal_names_it(self):
        rc, _, err = self.run_as(SUB, "pm", "release", "--force")
        self.assertIn("this session is a sub-agent (PM_PARENT_SESSION)",
                      err)
        rc, _, err = self.run_as("worker", "pm", "release", "--force")
        self.assertIn("this is a pm worker run", err)

    def test_another_host_session_still_may_with_force(self):
        rc, _, err = self.run_as("other", "pm", "release")
        self.assertEqual(rc, 2)
        self.assertIn("pass --force only if the user told you to", err)
        rc, out, err = self.run_as("other", "pm", "release", "--force")
        self.assertEqual(rc, 0, err)
        self.assertIsNone(hosts.get_role(self.conn, "demo"))
        self.assertEqual(self.events()[-1][1]["by"], "forced")

    def test_holder_and_user_release(self):
        rc, _, err = self.run_as("codex", "pm", "release")
        self.assertEqual(rc, 0, err)
        hosts.claim(self.conn, "demo", self.actor("codex"))
        rc, _, err = self.run_as("user", "pm", "release")
        self.assertEqual(rc, 0, err)
        self.assertEqual([d["by"] for k, d in self.events()
                          if k == "pm_release"], ["self", "you"])

    def test_release_function_refuses_the_same(self):
        for env in (SUB, ACTORS["worker"], ACTORS["lead"]):
            actor = hosts.resolve(self.conn, "demo",
                                  hosts.detect(clean_env(env)))
            with self.assertRaises(ValueError):
                hosts.release(self.conn, "demo", actor, force=True)
        self.assertIsNotNone(hosts.get_role(self.conn, "demo"))


class ReclaimAfterRelease(Base):
    def test_winning_reclaim_prints_no_demotion(self):
        hosts.claim(self.conn, "demo", self.actor("codex"))
        self.run_as("user", "pm", "release")
        rc, out, err = self.run_as("codex", "pm", "claim")
        self.assertEqual(rc, 0, err)
        self.assertIn("this session is now the PM of demo", out)
        self.assertNotIn("no longer the PM", err)
        rc, out, err = self.run_as("codex", "status")
        self.assertNotIn("no longer the PM", err)  # cleared, not deferred

    def test_other_commands_after_a_release_say_it_was_released(self):
        hosts.claim(self.conn, "demo", self.actor("codex"))
        self.run_as("user", "pm", "release")
        rc, out, err = self.run_as("codex", "status")
        self.assertIn("this session is no longer the PM of demo: its role "
                      "was released at", err)
        self.assertIn("nobody holds it now", err)
        self.assertNotIn("nobody took the role", err)
        self.assertNotIn("are refused for this session", err)

    def test_a_lost_reclaim_says_why_in_its_own_answer(self):
        hosts.set_settings(self.conn, "demo", preferred="claude-code")
        hosts.claim(self.conn, "demo", self.actor("codex"))
        hosts.claim(self.conn, "demo", self.actor("pm"))  # preferred
        rc, out, err = self.run_as("codex", "pm", "claim")
        self.assertEqual(rc, 1)
        self.assertIn("not the PM: Claude Code session cc-pm-00 holds it",
                      out)
        self.assertNotIn("no longer the PM", err)

    def test_demotion_by_another_session_is_still_told(self):
        hosts.set_settings(self.conn, "demo", preferred="claude-code")
        hosts.claim(self.conn, "demo", self.actor("codex"))
        hosts.claim(self.conn, "demo", self.actor("pm"))
        rc, out, err = self.run_as("codex", "status")
        self.assertIn("no longer the PM of demo: Claude Code session "
                      "cc-pm-00 took the role", err)


class StatusIds(Base):
    def setUp(self):
        super().setUp()
        hosts.claim(self.conn, "demo", hosts.detect(clean_env(dict(
            ACTORS["pm"], CLAUDE_PID=str(os.getpid())))))
        self.pid = '"pid": %d' % os.getpid()
        self.run_as("codex", "status")  # connected
        self.run_as(dict(SUB, CODEX_THREAD_ID="cx-sub-0009",
                         **{hosts.PARENT_ENV: "codex:cx-thread-0003"}),
                    "status")

    def j(self, who, *argv):
        rc, out, err = self.run_as(who, "--json", *argv)
        self.assertEqual(rc, 0, err)
        return json.loads(out), out

    def test_not_the_pm_sees_short_ids_and_no_pid(self):
        for who in ("other", "codex", SUB, "worker", "lead", "assistant"):
            with self.subTest(who=who):
                st, raw = self.j(who, "pm", "status")
                self.assertEqual(st["pm"]["session"], "cc-pm-00")
                self.assertIsNone(st["pm"]["pid"])
                self.assertEqual(st["ids"], "short")
                self.assertNotIn("cc-pm-0001", raw)
                self.assertNotIn(self.pid, raw)
                for s in st["connected"]:
                    self.assertLessEqual(len(s["session"]), 8)
                    for c in s["subagents"]:
                        self.assertLessEqual(len(c["session"]), 8)
                d, raw = self.j(who, "status")
                self.assertNotIn("cc-pm-0001", raw)
                self.assertEqual(d["pm_role"]["pm"]["session"], "cc-pm-00")
                d, raw = self.j(who, "host", "list")
                self.assertNotIn("cc-pm-0001", raw)
                self.assertEqual(d["ids"], "short")

    def test_own_session_stays_full(self):
        st, _ = self.j("codex", "pm", "status")
        self.assertEqual(st["you"]["session"], "cx-thread-0003")

    def test_the_pm_and_the_user_see_full_ids(self):
        for who in ("pm", "user"):
            with self.subTest(who=who):
                st, _ = self.j(who, "pm", "status")
                self.assertEqual(st["pm"]["session"], "cc-pm-0001")
                self.assertEqual(st["pm"]["pid"], os.getpid())
                self.assertNotIn("ids", st)
                d, _ = self.j(who, "host", "list")
                self.assertIn("cx-thread-0003",
                              [s["session"] for s in d["sessions"]])

    def test_text_shows_no_full_id_or_pid(self):
        for argv in (("pm", "status"), ("host", "list")):
            rc, out, _ = self.run_as("other", *argv)
            self.assertNotIn("cc-pm-0001", out)
            self.assertNotIn(str(os.getpid()), out)
            self.assertIn("cc-pm-00", out)

    def test_a_refused_claim_shows_a_short_id(self):
        rc, out, _ = self.run_as("other", "--json", "pm", "claim")
        self.assertEqual(rc, 1)
        d = json.loads(out)
        self.assertEqual((d["pm"]["session"], d["pm"]["pid"]),
                         ("cc-pm-00", None))


class WorkerLaunchHelp(Base):
    def test_model_default_is_the_routed_model(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            try:
                cli.main(["worker", "launch", "--help"])
            except SystemExit:
                pass
        text = " ".join(out.getvalue().split())
        self.assertIn("default: the task's routed model, see pm route SLUG",
                      text)
        self.assertNotIn("worker_model", text)
