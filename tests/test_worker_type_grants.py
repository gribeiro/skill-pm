"""``pm worker launch`` for a task of a squad whose type asks for a tool
(``needs: web``): the worker gets exactly the tools the user's grant maps
to (pmtool/squad_grants.py ``TOOLS``), as the lead does, and nothing
without the grant (pmtool/worker_runtime.py ``granted_tools``).

The command line is compared byte for byte, with and without the grant.
No real claude starts: launches are dry runs, and the one spawned launch
runs the fake runner of tests/test_worker_runtime.py, which records its
argv."""

import os
from unittest import mock

from pmtool import plugin_trust, squad_runtime as sr, squad_type_use
from pmtool import worker_runtime as wr
from tests.test_worker_runtime import WorkerCase

WEB = ["WebFetch", "WebSearch"]


class WorkerGrantedToolsTest(WorkerCase):
    def setUp(self):
        super().setUp()
        squad_type_use._CACHE.clear()
        self.addCleanup(squad_type_use._CACHE.clear)
        for k in plugin_trust.AGENT_ENVS:
            p = mock.patch.dict(os.environ)
            p.start()
            self.addCleanup(p.stop)
            os.environ.pop(k, None)
        self.pm("squad", "add", "res", "--goal", "Find out",
                "--type", "research")
        self.pm("task", "update", "t1", "--squad", "res")

    def grant(self):
        with mock.patch.dict(os.environ, {"PM_PLUGIN_TRUST": "1"}):
            self.pm("squad", "grant", "res", "web")

    def dry(self, *extra):
        return self.pj("worker", "launch", "t1", "--brief", self.brief,
                       "--runner", "claude", "--model", "opus",
                       "--dry-run", *extra)

    def expected(self, brief_file, tools=()):
        allowed = list(sr._BASH_ALLOW["tight"]) + [
            "Bash(python3 -m unittest*)", "Read", "Write", "Edit", "Glob",
            "Grep"]
        return [self.fake, "-p", "<brief: %s>" % brief_file,
                "--model", "opus", "--max-turns", "200",
                "--output-format", "stream-json", "--verbose",
                "--permission-mode", "dontAsk", "--strict-mcp-config",
                "--tools", ",".join(["Bash", "Read", "Write", "Edit", "Glob",
                                     "Grep"] + list(tools)),
                "--allowedTools"] + allowed + list(tools)

    def test_argv_without_and_with_the_grant(self):
        d = self.dry()
        self.assertEqual(d["argv"], self.expected(d["brief_file"]))
        self.assertEqual(d["tools_added"], [])
        self.assertEqual(d["type"]["grants"]["missing"], ["web"])
        text = self.pm("worker", "launch", "t1", "--brief", self.brief,
                       "--runner", "claude", "--model", "opus", "--dry-run")
        self.assertIn("squad res's type asks for web access, not granted: "
                      "the worker runs without it (`pm squad grant res "
                      "web`, run by you in a terminal, grants it)", text)

        self.grant()
        g = self.dry()
        self.assertEqual(g["argv"], self.expected(g["brief_file"], WEB))
        self.assertEqual(g["tools_added"], WEB)
        # Only the two tools differ from the line without the grant.
        a, b = g["argv"], d["argv"]
        i = b.index("--tools")
        self.assertEqual(a[:i + 1], b[:i + 1])
        self.assertEqual(a[i + 1], b[i + 1] + ",WebFetch,WebSearch")
        self.assertEqual(a[i + 2:], b[i + 2:] + WEB)
        self.assertIn("tools you granted squad res add WebFetch, WebSearch",
                      self.pm("worker", "launch", "t1", "--brief",
                              self.brief, "--runner", "claude", "--model",
                              "opus", "--dry-run"))

    def test_revoked_grant_adds_nothing_again(self):
        self.grant()
        with mock.patch.dict(os.environ, {"PM_PLUGIN_TRUST": "1"}):
            self.pm("squad", "grant", "res", "web", "--revoke")
        d = self.dry()
        self.assertEqual(d["argv"], self.expected(d["brief_file"]))

    def test_a_grant_the_type_does_not_need_adds_nothing(self):
        self.pm("squad", "update", "res", "--type", "writing")
        self.grant()
        d = self.dry()
        self.assertEqual(d["argv"], self.expected(d["brief_file"]))
        self.assertNotIn("tools you granted",
                         self.pm("worker", "launch", "t1", "--brief",
                                 self.brief, "--runner", "claude",
                                 "--model", "opus", "--dry-run"))

    def test_a_task_in_no_squad_is_unchanged(self):
        self.grant()
        self.pm("task", "add", "t2", "Two")
        d = self.pj("worker", "launch", "t2", "--brief", self.brief,
                    "--runner", "claude", "--model", "opus", "--dry-run")
        self.assertEqual(d["argv"], self.expected(d["brief_file"]))

    def test_a_command_runner_gets_no_tools_and_says_so(self):
        self.grant()
        d = self.pj("worker", "launch", "t1", "--brief", self.brief,
                    "--model", "local", "--dry-run")
        self.assertEqual(d["runner"], "command")
        self.assertEqual(d["tools_added"], [])
        self.assertNotIn("WebFetch", " ".join(d["argv"]))
        self.assertIn("tools you granted squad res (WebFetch, WebSearch) "
                      "are not added: runner command's command line has no "
                      "tool flags",
                      self.pm("worker", "launch", "t1", "--brief",
                              self.brief, "--model", "local", "--dry-run"))

    def test_the_spawned_runner_gets_the_same_line(self):
        # The fake runner (PM_CLAUDE_BIN), never a real claude.
        self.grant()
        w = self.launch("--runner", "claude", "--model", "opus")
        self.wait_for(self.records)
        got = self.records()[0]["argv"]
        want = self.expected(w["brief_file"], WEB)
        # The spawned line carries the brief's text where the record
        # shows a pointer to its file.
        self.assertEqual(got[1:], want[1:2] + [got[2]] + want[3:])
        self.assertEqual(w["argv"], want)

    def test_granted_tools_reads_the_summary(self):
        self.assertEqual(wr.granted_tools(None), [])
        self.assertEqual(wr.granted_tools(
            {"usable": True, "grants": {"adds": WEB}}), WEB)
        self.assertEqual(wr.granted_tools(
            {"usable": False, "grants": {"adds": WEB}}), [])
