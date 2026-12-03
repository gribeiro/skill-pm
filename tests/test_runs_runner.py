"""Every run records and shows how it ran (runs-show-runner; design
docs/spikes/mixed-model-routing.md, sections 3.5, 7 and 8 task 5).

- ``pm run start`` records ``runner: "subagent"`` and ``host`` (the PM's
  host kind, ``plugin_trust.host_kind``, None outside one); ``pm worker
  launch`` already records its runner (``claude``, ``codex``,
  ``command``) and no host;
- ``pm run list --json`` gives every run ``runner`` and ``host``, None for
  runs from before they were recorded;
- the task sheet's runs table (static/runs.js ``modelCell``) reads
  ``gpt-6.2-sol (codex)``, ``opus (sub-agent, Claude Code)``, then
  "routed to <model>" and "ran on <model>" lines when they differ; an old
  run shows its model alone.

Fake binaries only (``PM_CODEX_BIN``); no real host or agent.
"""

import json
import os
import time
import unittest
from unittest import mock

from pmtool import db, plugin_trust, runs
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_cli import CLITestCase
from tests.test_codex_sandbox import CodexSandboxCase

MARKERS = [name for name, _ in plugin_trust.HOST_KINDS]


def in_host(kind):
    """os.environ as the PM host ``kind`` sets it (None: no host), whatever
    host these tests themselves run in."""
    env = {name: "" for name in MARKERS}
    for name, k in plugin_trust.HOST_KINDS:
        if k == kind:
            env[name] = "1"
    return mock.patch.dict(os.environ, env)


class RunStartRecordsRunnerTest(CLITestCase):
    def setUp(self):
        super().setUp()
        self.P = ["-p", "demo"]
        self.ok(*self.P, "task", "add", "a", "Task A")

    def start(self, host, *extra):
        with in_host(host):
            return self.j(*self.P, "run", "start", "a", "--model", "opus",
                          *extra)

    def test_claude_code_sub_agent(self):
        out = self.start("claude-code")
        self.assertEqual((out["runner"], out["host"]),
                         ("subagent", "claude-code"))
        r = self.j(*self.P, "run", "list", "a")["runs"][0]
        self.assertEqual((r["model"], r["runner"], r["host"]),
                         ("opus", "subagent", "claude-code"))
        text = self.ok(*self.P, "run", "list", "a")
        self.assertIn("model: opus  runner: sub-agent in claude-code", text)

    def test_codex_and_no_host(self):
        self.start("codex")
        self.ok(*self.P, "run", "finish", "a", "--outcome", "ok")
        self.start(None)
        rs = self.j(*self.P, "run", "list", "a")["runs"]
        self.assertEqual([(r["runner"], r["host"]) for r in rs],
                         [("subagent", "codex"), ("subagent", None)])
        text = self.ok(*self.P, "run", "list", "a")
        self.assertIn("runner: sub-agent in codex", text)
        self.assertIn("runner: sub-agent\n", text + "\n")

    def test_old_runs_have_none(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        runs.start_run(conn, "demo", "a", model="opus")  # as before task 5
        r = self.j(*self.P, "run", "list", "a")["runs"][0]
        self.assertIsNone(r["runner"])
        self.assertIsNone(r["host"])
        self.assertNotIn("runner:", self.ok(*self.P, "run", "list", "a"))
        # The batch read the board and pm stats use says the same.
        tid = db.get_task(conn, "demo", "a")["id"]
        got = runs.runs_by_task(conn, "demo")[tid][0]
        self.assertEqual((got["runner"], got["host"]), (None, None))


class LaunchedRunRecordsRunnerTest(CodexSandboxCase):
    def test_codex_launch(self):
        self.add_sol("--model-id", "gpt-6.2-sol")
        with in_host("claude-code"):
            rc, out, err = self.run_pm(*self.P, "--json", "worker", "launch",
                                       "t1", "--model", "gpt-6.2-sol",
                                       "--brief", self.brief)
        self.assertEqual(rc, 0, err)
        self.pids.append(json.loads(out)["pid"])
        self.wait_ended()
        r = self.pj("run", "list", "t1")["runs"][0]
        self.assertEqual((r["model"], r["runner"], r["host"]),
                         ("gpt-6.2-sol", "codex", None))
        self.assertIn("model: gpt-6.2-sol  runner: codex",
                      self.pm("run", "list", "t1"))


class ModelCellSourceTest(unittest.TestCase):
    def setUp(self):
        self.js = board_files.read("runs.js")

    def test_words(self):
        self.assertIn('return "sub-agent" + (r.host ? ", " + (HOST_NAMES[r.host] || r.host) : "");', self.js)
        self.assertIn('"Claude Code"', self.js)
        self.assertIn('[["routed to ", r.routed_model], ["ran on ", r.model_used]]', self.js)
        self.assertIn("tr.append(modelCell(r));", self.js)

    def test_stylesheet_is_served(self):
        self.assertIn(".runs-table .run-model-more", board_files.css())
        self.assertIn("el(\"span\", \"run-model-id\", p[1])", self.js)

    def test_changelog_fragment(self):
        from tests.changelog_entry import entry
        self.assertIn("gpt-6.2-sol (codex)", entry("runs-show-runner"))


SLUG = "runs-show-runner-demo"
# What the sheet's Model cells read, newest run first.
CELLS = ["gpt-6.2-sol (codex)routed to opus",
         "inherit (sub-agent, Antigravity)routed to opusran on gemini-3-pro",
         "opus (sub-agent, Claude Code)",
         "opus"]


def seed_runs(conn):
    """A task in the active sprint with four runs: one from before runner
    and host were recorded, a Claude Code sub-agent, an Antigravity
    sub-agent on the session's model, and a launched codex run that fell
    back from opus (still running)."""
    db.add_task(conn, "demo", SLUG, "Runs say how they ran",
                sprint="Board polish")
    db.update_task(conn, "demo", SLUG, status="in_progress",
                   branch="pm/" + SLUG)
    tid = db.get_task(conn, "demo", SLUG)["id"]
    runs.start_run(conn, "demo", SLUG, model="opus")
    runs.finish_run(conn, "demo", SLUG, "failed", verdict="tests fail")
    runs.start_run(conn, "demo", SLUG, model="opus", extra={
        "runner": "subagent", "host": "claude-code", "routed_model": "opus",
        "routed_by": "project"})
    runs.finish_run(conn, "demo", SLUG, "failed", verdict="missed a case")
    runs.start_run(conn, "demo", SLUG, model="inherit", extra={
        "runner": "subagent", "host": "antigravity", "routed_model": "opus",
        "routed_by": "task"})
    db.log_event(conn, "demo", runs.TRANSCRIPT, tid,
                 {"run": 3, "model_used": "gemini-3-pro"})
    runs.finish_run(conn, "demo", SLUG, "abandoned")
    runs.start_run(conn, "demo", SLUG, model="gpt-6.2-sol",
                   note="fell back: opus can't start here", extra={
                       "runner": "codex", "routed_model": "opus",
                       "routed_by": "task"})


OVERFLOW = "document.documentElement.scrollWidth - document.documentElement.clientWidth"


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestRunsRunnerInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser
        cls.b = Browser(cls, n_tasks=20, prepare=seed_runs)

    def open_sheet(self):
        b = self.b
        b.open("/?project=demo")
        sel = "#board .card[data-slug=%r] .card-title" % SLUG
        b.wait("!!document.querySelector(%r)" % sel, 10)
        b.js("document.querySelector(%r).click(), 1" % sel)
        b.wait("document.getElementById('detail').open"
               " && document.querySelectorAll('#detail-runs td.run-model').length === 4", 10)
        time.sleep(0.3)

    def test_model_column(self):
        b = self.b
        for scheme in ("light", "dark"):
            b.cdp.call("Emulation.setEmulatedMedia",
                       features=[{"name": "prefers-color-scheme", "value": scheme}])
            for w in (390, 1024, 1440):
                with self.subTest(scheme=scheme, width=w):
                    b.cdp.call("Emulation.setDeviceMetricsOverride", width=w,
                               height=844 if w == 390 else 900,
                               deviceScaleFactor=1, mobile=w == 390)
                    self.open_sheet()
                    b.js("document.getElementById('detail-runs').scrollIntoView({block: 'center'}), 1")
                    time.sleep(0.2)
                    b.shot("runs-runner-%s-%d" % (scheme, w))
                    cells = b.js("[...document.querySelectorAll('#detail-runs td.run-model')]"
                                 ".map(td => td.textContent)")
                    self.assertEqual(cells, CELLS)
                    # Nothing wider than its box: the page, the table, a cell.
                    self.assertLessEqual(b.js(OVERFLOW), 0)
                    wide = b.js("""(() => { const box = document.getElementById('detail-runs');
                      const t = box.querySelector('table').getBoundingClientRect();
                      const out = [...box.querySelectorAll('td.run-model')]
                        .filter(td => td.scrollWidth > td.clientWidth + 1).map(td => td.textContent);
                      if (t.right > box.getBoundingClientRect().right + 1) out.push('table');
                      return out; })()""")
                    self.assertEqual(wide, [])
        b.cdp.call("Emulation.setEmulatedMedia", features=[])


if __name__ == "__main__":
    unittest.main()
