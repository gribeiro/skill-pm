"""pm update is a PM-only command (pm-update-pm-only).

"Run pm update only when the user asks" was in the skill text only. Now
``pm_gate.PM_ONLY`` lists it: the user at a terminal and the PM session may
run it; another host session, a squad lead, a worker run, the request
assistant, a host's sub-agent, the product owner and the Insights analyst
are refused before anything runs. ``--check`` and ``--dry-run`` only read
and stay open to everyone. The automatic update (the board server's child
``pm update``) runs without the agent markers the server inherited from
whatever started it, so it is never refused nor counted as a PM claim
(auto_update.apply_env). The full who-may-run-what grid, ``pm update``
included, is tests/test_hosts.py WhoMayRun."""

import os
import unittest

from pmtool import auto_update, cli, hosts, plugin_trust, pm_gate
from tests.test_hosts import ACTORS, Base, GATE_WORDS


def refused(err):
    return any(w in err for w in GATE_WORDS)


class UpdateGateRule(unittest.TestCase):
    def parse(self, *argv):
        return cli.build_parser([], plugins=False).parse_args(list(argv))

    def test_update_is_pm_only(self):
        self.assertEqual(pm_gate.rule_for(self.parse("update")),
                         (pm_gate.PM, "pm update"))
        self.assertEqual(pm_gate.rule_for(self.parse("update", "--to",
                                                     "v70.1.0")),
                         (pm_gate.PM, "pm update"))
        self.assertIn("pm update", pm_gate.pm_only_text())

    def test_reads_are_not_gated(self):
        self.assertIsNone(pm_gate.rule_for(self.parse("update", "--check")))
        self.assertIsNone(pm_gate.rule_for(self.parse("update",
                                                      "--dry-run")))

    def test_other_only_when_rules_unchanged(self):
        self.assertIsNone(pm_gate.rule_for(self.parse("recover")))
        self.assertIsNotNone(pm_gate.rule_for(self.parse("recover",
                                                         "--apply")))


class UpdateGateCallers(Base):
    """Through the real dispatcher, hosts on, a PM session recorded. Not
    installed in this temp home, so an allowed caller gets pm update's own
    refusal (exit 1); a gated one gets the gate's (exit 2)."""

    def setUp(self):
        super().setUp()
        # Never a real install to move (Base sets HOME to its temp folder).
        from pmtool import home
        self.assertIsNone(home.app_link())
        hosts.claim(self.conn, "demo", self.actor("pm"))

    def test_user_at_a_terminal_runs_it(self):
        rc, _, err = self.run_as("user", "update")
        self.assertFalse(refused(err), err)
        self.assertEqual(rc, 1, err)
        self.assertNotIn("Traceback", err)

    def test_user_with_no_pm_at_all_runs_it(self):
        hosts.release(self.conn, "demo", self.actor("user"))
        rc, _, err = self.run_as("user", "update")
        self.assertFalse(refused(err), err)
        self.assertEqual(rc, 1, err)

    def test_pm_session_runs_it(self):
        rc, _, err = self.run_as("pm", "update")
        self.assertFalse(refused(err), err)

    def test_agents_are_refused(self):
        for who in ("other", "codex", "lead", "worker", "assistant"):
            with self.subTest(who=who):
                rc, _, err = self.run_as(who, "update")
                self.assertEqual(rc, 2, err)
                self.assertIn("`pm update` is for the PM", err)

    def test_sub_agent_refused_even_with_force(self):
        sub = dict(ACTORS["other"], **{hosts.PARENT_ENV:
                                       "claude-code:cc-pm-0001"})
        for extra in ((), ("--force-pm",)):
            rc, _, err = self.run_as(sub, "update", *extra)
            self.assertEqual(rc, 2, err)
            self.assertIn("is for the PM", err)

    def test_check_open_to_every_caller(self):
        for who in ("user", "pm", "other", "lead", "worker", "assistant"):
            with self.subTest(who=who):
                rc, _, err = self.run_as(who, "update", "--check")
                self.assertFalse(refused(err), err)

    def test_pm_role_never_changed(self):
        for who in ("other", "worker"):
            self.run_as(who, "update")
        self.assertEqual(hosts.get_role(self.conn, "demo")["session"],
                         "cc-pm-0001")


class AutomaticUpdateEnv(unittest.TestCase):
    def test_markers_are_dropped(self):
        env = dict(ACTORS["lead"], PATH="/usr/bin", HOME="/h",
                   PM_PARENT_SESSION="claude-code:x", CODEX_THREAD_ID="t",
                   ANTIGRAVITY_AGENT="1")
        out = auto_update.apply_env(env)
        for name in plugin_trust.AGENT_ENVS + (hosts.PARENT_ENV,):
            self.assertNotIn(name, out)
        self.assertEqual(out[auto_update.BY_ENV], "auto")
        self.assertEqual((out["PATH"], out["HOME"]), ("/usr/bin", "/h"))
        self.assertEqual(hosts.detect(out)["role"], "user")
        self.assertIn("CLAUDECODE", env)  # the caller's dict is untouched

    def test_default_apply_uses_it(self):
        from unittest import mock
        seen = {}

        def fake(timeout=None, to=None, env=None):
            seen["env"] = env
            return 0, {}, ""
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}), \
                mock.patch.object(auto_update.update, "apply_in_new_process",
                                  fake):
            auto_update._default_apply()
        self.assertNotIn("CLAUDECODE", seen["env"])
        self.assertEqual(seen["env"][auto_update.BY_ENV], "auto")


if __name__ == "__main__":
    unittest.main()
