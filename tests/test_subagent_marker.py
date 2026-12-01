"""Sub-agents that share their parent's session id (task
subagents-count-as-the-pm; docs/hosts.md, "Sub-agents that share their
parent's id"). Claude Code gives an Agent-tool sub-agent's shell the same
environment as the main session's, so ``hosts.SUBAGENT_MARKERS`` is empty
and the PM's own commands must keep working with the main session's real
values. The table's mechanism is tested with a made-up host marker. Also:
``pm kb import --author``, the spike page's default author and ``pm hooks
remove``, which were open to any agent."""

import json
import os
import re
import sys
import types
from unittest import mock

from pmtool import hosts, kb_spike, text_mask
from tests.test_hosts import COMMANDS, GATE_WORDS, Base, clean_env

PM_ID = "cc-pm-0001"
# What Claude Code 2.1.332 puts in the main session's Bash tool shell
# (printed there on 2026-12-01); an Agent-tool sub-agent's shell is the
# same.
MAIN = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": PM_ID,
        "CLAUDE_PID": "4242", "CLAUDE_CODE_CHILD_SESSION": "1",
        "CLAUDE_CODE_ENTRYPOINT": "cli", "CLAUDE_CODE_SESSION_ATTENDED": "1",
        "CLAUDE_EFFORT": "medium", "AI_AGENT": "claude-code_2-1-332_agent"}
FAKE = "PM_TEST_FAKE_SUBAGENT"
SUB = dict(MAIN, **{FAKE: "yes"})


def fake_marker():
    """A made-up Claude Code marker row, for the table's mechanism."""
    return mock.patch.dict(hosts.SUBAGENT_MARKERS, {
        "claude-code": ((FAKE, re.compile(r"^yes$")),)})


class SubagentMarkerTable(Base):
    def resolved(self, env):
        return hosts.resolve(self.conn, "demo", hosts.detect(clean_env(env)))

    def test_table_is_empty_until_a_marker_is_verified(self):
        self.assertEqual(hosts.SUBAGENT_MARKERS, {})

    def test_main_session_real_values_are_the_pm_session(self):
        a = self.resolved(MAIN)
        self.assertEqual((a["role"], a["session"], a.get("parent")),
                         ("host", PM_ID, None))
        hosts.claim(self.conn, "demo", hosts.detect(clean_env(MAIN)))
        rc, out, err = self.run_as(MAIN, "pm", "status")
        self.assertEqual(rc, 0, err)
        self.assertIn("this session: Claude Code session cc-pm-00, the PM",
                      out)

    def test_marked_session_is_a_subagent_of_its_session(self):
        with fake_marker():
            a = self.resolved(SUB)
            self.assertEqual(a["role"], "subagent")
            self.assertEqual(a["parent"], {"host": "claude-code",
                                           "session": PM_ID, "via": FAKE})
            # The main session has no marker: still the PM's session.
            self.assertEqual(self.resolved(MAIN)["role"], "host")
            # Another host kind, or a pm-started agent, is unaffected.
            self.assertEqual(self.resolved({"CODEX_THREAD_ID": "cx-1",
                                            FAKE: "yes"})["role"], "host")
            self.assertEqual(self.resolved(dict(SUB, PM_AGENT="1",
                                                PM_WORKER_TASK="t"))
                             ["role"], "worker")
            a = self.resolved(dict(SUB, PM_PARENT_SESSION="claude-code:x"))
            self.assertEqual(a["parent"]["session"], PM_ID)


class SubagentMarkerGate(Base):
    def setUp(self):
        super().setUp()
        hosts.claim(self.conn, "demo", hosts.detect(clean_env(MAIN)))

    def refused(self, err):
        return any(w in err for w in GATE_WORDS)

    def test_main_session_runs_every_pm_command(self):
        for argv, rule in COMMANDS:
            with self.subTest(cmd=" ".join(argv)):
                rc, out, err = self.run_as(MAIN, *argv)
                self.assertNotIn("Traceback", err)
                if rule[1] == "R":
                    self.assertEqual(rc, 2, err)
                else:
                    self.assertFalse(self.refused(err), err)
        self.assertEqual([k for k, _ in self.events()], ["pm_claim"])

    def test_the_pms_own_wait_and_run_start_still_work(self):
        rc, out, err = self.run_as(MAIN, "request", "wait", "--timeout", "0",
                                   "--parent-pid", str(os.getpid()), "--json")
        self.assertEqual(rc, 1, err)  # 1: timed out, nothing waiting
        self.assertEqual(json.loads(out)["result"], "timeout")
        rc, out, err = self.run_as(MAIN, "task", "add", "t1", "T")
        self.assertEqual(rc, 0, err)
        rc, out, err = self.run_as(MAIN, "run", "start", "t1")
        self.assertEqual(rc, 0, err)
        self.assertFalse(self.refused(err), err)

    def test_a_marked_subagent_is_refused_and_never_claims(self):
        with fake_marker():
            for force in ([], ["--force-pm"]):
                rc, _, err = self.run_as(SUB, "sprint", "close", *force)
                self.assertEqual(rc, 2, err)
                self.assertIn("this is a sub-agent of Claude Code session "
                              "cc-pm-00 (%s)" % FAKE, err)
            rc, _, err = self.run_as(SUB, "pm", "release", "--force")
            self.assertEqual(rc, 2, err)
            self.run_as("user", "pm", "release")
            rc, out, err = self.run_as(SUB, "pm", "claim", "--json")
            self.assertTrue(json.loads(out)["acts_for_pm"])
            self.assertIsNone(hosts.get_role(self.conn, "demo"))
        self.assertNotIn("pm_force", [k for k, _ in self.events()])

    def test_a_marked_subagent_keeps_its_pm_fresh_without_a_row(self):
        self.clock.t += 600
        with fake_marker():
            rc, _, err = self.run_as(SUB, "task", "list")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.sessions(), [("claude-code", PM_ID)])
        self.assertEqual(hosts.get_role(self.conn, "demo")["last_seen"],
                         hosts.now())


class SubagentMarkerAuthors(Base):
    def setUp(self):
        super().setUp()
        hosts.claim(self.conn, "demo", hosts.detect(clean_env(MAIN)))
        self.run_as("user", "kb", "on")

    def test_kb_import_author_is_checked(self):
        path = os.path.join(self.tmp, "import.json")
        with open(path, "w") as f:
            json.dump({"format": "pm-kb-import", "version": 1,
                       "entries": []}, f)
        for who in ("worker", "other"):
            with self.subTest(who=who):
                rc, _, err = self.run_as(who, "kb", "import", path,
                                         "--author", "pm")
                self.assertEqual(rc, 2, err)
                self.assertIn("--author pm means", err)
        rc, _, err = self.run_as(MAIN, "kb", "import", path, "--author",
                                 "pm")
        self.assertEqual(rc, 0, err)

    def test_spike_default_author(self):
        conn = self.conn
        agent = text_mask.cli_writer("pm")
        for env, want in ((MAIN, "pm"), ("other", "agent"), ("lead", "lead"),
                          ("worker", "worker")):
            with self.subTest(want=want), self.env(env):
                self.assertEqual(kb_spike._author(agent, conn, "demo"), want)
        with self.env("user"):
            self.assertEqual(kb_spike._author(text_mask.USER, conn, "demo"),
                             "you")


class HooksRemoveIsTheUsers(Base):
    def test_hooks_remove_refuses_agents(self):
        from pmtool.plugins import kernel as kernel_mod
        import importlib.util
        root = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "pmtool", "plugins", "builtin",
            "hooks-bridge", "bridge.py")
        name = kernel_mod.module_name("hooks-bridge") + "_marker_test"
        spec = importlib.util.spec_from_file_location(name, root)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        self.addCleanup(sys.modules.pop, name, None)
        spec.loader.exec_module(mod)
        bridge = mod.Bridge(mock.Mock())
        bridge.remove_file = mock.Mock(return_value=True)
        ctx = types.SimpleNamespace(conn=self.conn, project="demo")
        args = types.SimpleNamespace(action="remove", path="/x/hooks.json")
        for env in (MAIN, {"PM_AGENT": "1"}, {"CODEX_THREAD_ID": "cx-1"}):
            with self.subTest(env=env), self.env(env):
                with self.assertRaises(ValueError) as cm:
                    bridge.cmd_hooks(ctx, args)
                self.assertIn("only you can do it", str(cm.exception))
        bridge.remove_file.assert_not_called()
        with self.env("user"):
            data, _ = bridge.cmd_hooks(ctx, args)
        self.assertEqual(data, {"removed": "/x/hooks.json"})
