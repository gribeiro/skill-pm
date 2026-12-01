"""A Claude Code Agent-tool sub-agent shares its PM's session id: pm tells
it apart by the marker Claude Code sets only for sub-agents
(``hosts.SUBAGENT_MARKERS``: ``AI_AGENT=claude-code_<version>_agent``; the
main session's tools get ``..._harness``) and lets it run what a worker
may. The PM's own commands from its main session keep working (task
subagents-count-as-the-pm; docs/hosts.md, "Sub-agents"). Also: ``pm kb
import --author``, the spike page's default author and ``pm hooks
remove``, which were open to any agent."""

import json
import os
import sys
import types
from unittest import mock

from pmtool import hosts, kb_spike, text_mask
from tests.test_hosts import COMMANDS, GATE_WORDS, Base, clean_env

PM_ID = "cc-pm-0001"
# What Claude Code 2.1.332 puts in the environment of its tools' shells.
MAIN = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": PM_ID,
        "CLAUDE_PID": "4242", "CLAUDE_CODE_CHILD_SESSION": "1",
        "AI_AGENT": "claude-code_2-1-332_harness"}
SUB = dict(MAIN, AI_AGENT="claude-code_2-1-332_agent")


class SubagentMarkerIdentity(Base):
    def resolved(self, env):
        return hosts.resolve(self.conn, "demo", hosts.detect(clean_env(env)))

    def test_main_session_is_a_host_session(self):
        a = self.resolved(MAIN)
        self.assertEqual((a["role"], a["session"], a.get("parent")),
                         ("host", PM_ID, None))
        # No AI_AGENT at all (an older Claude Code): a host session too.
        env = dict(MAIN)
        del env["AI_AGENT"]
        self.assertEqual(self.resolved(env)["role"], "host")

    def test_agent_tool_subagent_is_a_subagent_of_its_session(self):
        for value in ("claude-code_2-1-332_agent", "claude-code/2.1.332/agent",
                      " claude-code_9-0-0_agent "):
            with self.subTest(value=value):
                a = self.resolved(dict(MAIN, AI_AGENT=value))
                self.assertEqual(a["role"], "subagent")
                self.assertEqual(a["parent"], {"host": "claude-code",
                                               "session": PM_ID,
                                               "via": "AI_AGENT"})
                self.assertNotIn("parent_error", a)

    def test_marker_counts_only_for_its_host_and_value(self):
        # Not a Claude Code process: AI_AGENT alone makes nobody an agent.
        self.assertEqual(self.resolved({"AI_AGENT": SUB["AI_AGENT"]})["role"],
                         "user")
        # A Codex thread with the value: Codex has no marker row.
        a = self.resolved({"CODEX_THREAD_ID": "cx-1",
                           "AI_AGENT": SUB["AI_AGENT"]})
        self.assertEqual(a["role"], "host")
        for value in ("claude-code_agent", "other_2-1_agent",
                      "claude-code_2-1-332_agents", "my-own-value"):
            with self.subTest(value=value):
                self.assertEqual(self.resolved(dict(MAIN, AI_AGENT=value))
                                 ["role"], "host")

    def test_pm_started_agents_keep_their_roles(self):
        for extra, role in (({"PM_AGENT": "1", "PM_WORKER_TASK": "t"},
                             "worker"),
                            ({"PM_AGENT": "1"}, "lead")):
            self.assertEqual(self.resolved(dict(SUB, **extra))["role"], role)

    def test_parent_variable_cannot_undo_the_marker(self):
        a = self.resolved(dict(SUB, PM_PARENT_SESSION="claude-code:other"))
        self.assertEqual((a["role"], a["parent"]["session"]),
                         ("subagent", PM_ID))

    def test_status_says_so(self):
        hosts.claim(self.conn, "demo", hosts.detect(clean_env(MAIN)))
        rc, out, err = self.run_as(SUB, "pm", "status")
        self.assertEqual(rc, 0, err)
        self.assertIn("a sub-agent of Claude Code session cc-pm-00 (AI_AGENT)",
                      out)
        rc, out, err = self.run_as(MAIN, "pm", "status")
        self.assertIn("this session: Claude Code session cc-pm-00, the PM",
                      out)


class SubagentMarkerGate(Base):
    def setUp(self):
        super().setUp()
        hosts.claim(self.conn, "demo", hosts.detect(clean_env(MAIN)))

    def refused(self, err):
        return any(w in err for w in GATE_WORDS)

    def test_every_pm_only_command_is_refused_and_the_main_session_runs(self):
        for argv, rule in COMMANDS:
            for who, want in ((SUB, "R" if "R" in rule else "A"),
                              (MAIN, rule[1])):
                with self.subTest(cmd=" ".join(argv), who=who["AI_AGENT"]):
                    rc, out, err = self.run_as(who, *argv)
                    self.assertNotIn("Traceback", err)
                    self.assertNotIn("couldn't check the PM role", err)
                    if want == "R":
                        self.assertEqual(rc, 2, err)
                        self.assertTrue(self.refused(err), err)
                    else:
                        self.assertFalse(self.refused(err), err)
        self.assertEqual(hosts.get_role(self.conn, "demo")["session"], PM_ID)
        self.assertEqual([k for k, _ in self.events()], ["pm_claim"])

    def test_refusal_names_the_marker_and_force_pm_does_nothing(self):
        for force in ([], ["--force-pm"]):
            rc, _, err = self.run_as(SUB, "sprint", "close", *force)
            self.assertEqual(rc, 2, err)
            self.assertIn("this is a sub-agent of Claude Code session "
                          "cc-pm-00 (AI_AGENT): it may run what a pm worker"
                          " run may", err)
        self.assertNotIn("pm_force", [k for k, _ in self.events()])

    def test_the_pms_own_wait_and_run_start_still_work(self):
        # What the PM runs from its main session's Bash tool.
        rc, out, err = self.run_as(MAIN, "request", "wait", "--timeout", "0",
                                   "--parent-pid", str(os.getpid()), "--json")
        self.assertEqual(rc, 1, err)  # 1: timed out, nothing waiting
        self.assertEqual(json.loads(out)["result"], "timeout")
        self.assertFalse(self.refused(err), err)
        rc, out, err = self.run_as(MAIN, "task", "add", "t1", "T")
        self.assertEqual(rc, 0, err)
        rc, out, err = self.run_as(MAIN, "run", "start", "t1")
        self.assertEqual(rc, 0, err)
        self.assertFalse(self.refused(err), err)

    def test_subagent_never_claims_and_never_releases(self):
        self.run_as("user", "pm", "release")
        rc, _, err = self.run_as(SUB, "sprint", "start", "S1")
        self.assertEqual(rc, 2, err)
        self.assertIsNone(hosts.get_role(self.conn, "demo"))
        rc, out, err = self.run_as(SUB, "pm", "claim", "--json")
        self.assertEqual(rc, 0, err)
        self.assertTrue(json.loads(out)["acts_for_pm"])
        self.assertIsNone(hosts.get_role(self.conn, "demo"))
        hosts.claim(self.conn, "demo", hosts.detect(clean_env(MAIN)))
        for force in ([], ["--force"]):
            rc, _, err = self.run_as(SUB, "pm", "release", *force)
            self.assertEqual(rc, 2, err)
            self.assertIn("this session is a sub-agent (AI_AGENT)", err)
        self.assertEqual(hosts.get_role(self.conn, "demo")["session"], PM_ID)

    def test_subagent_keeps_its_pm_fresh_without_a_row_of_its_own(self):
        self.clock.t += 600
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

    def test_kb_author_pm_is_refused_to_the_subagent(self):
        rc, _, err = self.run_as(SUB, "kb", "add", "x-1", "A title",
                                 "--summary", "s", "--author", "pm")
        self.assertEqual(rc, 2, err)
        self.assertIn("AI_AGENT", err)
        rc, _, err = self.run_as(MAIN, "kb", "add", "x-2", "A title",
                                 "--summary", "s", "--author", "pm")
        self.assertEqual(rc, 0, err)

    def test_kb_import_author_is_checked(self):
        path = os.path.join(self.tmp, "import.json")
        with open(path, "w") as f:
            json.dump({"format": "pm-kb-import", "version": 1,
                       "entries": []}, f)
        for who in (SUB, "worker", "other"):
            with self.subTest(who=who):
                rc, _, err = self.run_as(who, "kb", "import", path,
                                         "--author", "pm")
                self.assertEqual(rc, 2, err)
                self.assertIn("--author pm means", err)

    def test_spike_default_author(self):
        conn = self.conn
        user = text_mask.USER
        agent = text_mask.cli_writer("pm")
        with self.env(SUB):
            self.assertEqual(kb_spike._author(agent, conn, "demo"), "agent")
        with self.env("other"):
            self.assertEqual(kb_spike._author(agent, conn, "demo"), "agent")
        with self.env(MAIN):
            self.assertEqual(kb_spike._author(agent, conn, "demo"), "pm")
        with self.env("lead"):
            self.assertEqual(kb_spike._author(agent, conn, "demo"), "lead")
        with self.env("worker"):
            self.assertEqual(kb_spike._author(agent, conn, "demo"), "worker")
        with self.env("user"):
            self.assertEqual(kb_spike._author(user, conn, "demo"), "you")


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
        for env in (SUB, MAIN, {"PM_AGENT": "1"}):
            with self.subTest(env=env), self.env(env):
                with self.assertRaises(ValueError) as cm:
                    bridge.cmd_hooks(ctx, args)
                self.assertIn("only you can do it", str(cm.exception))
        bridge.remove_file.assert_not_called()
        with self.env("user"):
            data, _ = bridge.cmd_hooks(ctx, args)
        self.assertEqual(data, {"removed": "/x/hooks.json"})
