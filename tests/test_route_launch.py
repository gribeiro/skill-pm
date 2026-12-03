"""How each task starts (route-launch-plan; pmtool/routing.py
``launch_plan``/``sprint_plan``, pmtool/route_cli.py, docs/routing.md "How
a task starts"; docs/spikes/mixed-model-routing.md 2.3, 3.1 to 3.4, 3.6).

- ``pm route --sprint`` for a Claude Code and a Codex host prints one row
  per open task: its model, why, and how it starts (the host's own
  sub-agent, ``pm worker launch`` on the model's runner, or "can't start"
  with the reason).
- An Anthropic ``agent`` model outside Claude Code goes through ``pm
  worker launch --runner claude``; another provider's ``agent`` model,
  a missing runner program, a turned-off model or a bad sandbox can't
  start; no silent fallback: only ``options.fallback`` changes a row.
- ``pm route SLUG`` carries ``launch`` per host and a ``launch:`` line.
- ``pm route --sprint --json`` takes a fixed number of statements.

Programs are looked up with shutil.which only: the fake ``codex`` and
``claude`` here are files on PATH that nothing ever runs (each would fail
the test if it did).
"""

import collections
import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from pmtool import cli, db, model_registry, routing
from tests.test_batch_reads import BoardCase, counting, norm
from tests.test_cli import CLITestCase
from tests.test_task_model_routing import AGENT_VARS

CLAUDE_CODE_TABLE = """\
Sprint Textkit, host claude-code: 4 open tasks
  top-words       opus           project default      sub-agent (Agent tool model opus)
  big-refactor    opus           rule 1: size L       sub-agent (Agent tool model opus)
  reading-time    gpt-6.2-astra  rule 2: label codex  pm worker launch (runner codex)
  parser-rewrite  gpt-6.2-sol    set on this task     pm worker launch (runner codex)
"""

CODEX_TABLE = """\
Sprint Textkit, host codex: 4 open tasks
  top-words       opus           project default      pm worker launch --runner claude
  big-refactor    opus           rule 1: size L       pm worker launch --runner claude
  reading-time    gpt-6.2-astra  rule 2: label codex  sub-agent (subagent model gpt-6.2-astra)
  parser-rewrite  gpt-6.2-sol    set on this task     sub-agent (subagent model gpt-6.2-sol)
"""


def fake_bin(folder, *names):
    """Executable files named ``names`` in ``folder``; running one fails
    (exit 97), so a test that started one would see it."""
    os.makedirs(folder, exist_ok=True)
    for name in names:
        path = os.path.join(folder, name)
        with open(path, "w") as f:
            f.write("#!/bin/sh\necho 'started by a test' >&2\nexit 97\n")
        os.chmod(path, 0o755)
    return folder


class RouteLaunchCLICase(CLITestCase):
    """The worked example of the spike's 2.2 in a temp project: opus by
    default, size L on opus, label codex on gpt-6.2-astra, one task on
    gpt-6.2-sol; PATH holds only fake programs."""

    def setUp(self):
        super().setUp()
        env = {k: v for k, v in os.environ.items() if k not in AGENT_VARS
               and k not in ("PM_CLAUDE_BIN", "PM_CODEX_BIN")}
        env["PM_HOME"] = os.path.join(self.tmp, "home")
        self.both = fake_bin(os.path.join(self.tmp, "both"), "codex",
                             "claude")
        self.claude_only = fake_bin(os.path.join(self.tmp, "claude-only"),
                                    "claude")
        env["PATH"] = self.both
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.P = ("-p", "textkit")
        self.pm("project", "set", "--goal", "g", "--worker-model", "opus")
        for name in ("gpt-6.2-astra", "gpt-6.2-sol"):
            self.pm("model", "add", name, "--provider", "openai", "--runner",
                    "codex", "--model-id", name, "--host-alias",
                    "codex=" + name, "--option", "sandbox=none")
        self.pm("sprint", "add", "Textkit")
        self.pm("sprint", "start", "Textkit")
        self.pm("route", "rule", "add", "--size", "L", "--model", "opus")
        self.pm("route", "rule", "add", "--label", "codex", "--model",
                "gpt-6.2-astra")
        for slug in ("top-words", "big-refactor", "reading-time",
                     "parser-rewrite"):
            self.pm("task", "add", slug, "Task " + slug, "--sprint",
                    "Textkit")
        self.pm("task", "update", "big-refactor", "--size", "L")
        self.pm("task", "update", "reading-time", "--label", "codex")
        self.pm("task", "update", "parser-rewrite", "--model", "gpt-6.2-sol")

    def pm(self, *argv):
        return self.ok(*self.P, *argv)

    def pj(self, *argv):
        return self.j(*self.P, *argv)

    def rows(self, host):
        return {t["slug"]: t for t in self.pj("route", "--sprint", "--host",
                                              host)["tasks"]}


class RouteLaunchSprintTables(RouteLaunchCLICase):
    def test_the_two_tables(self):
        self.assertEqual(self.pm("route", "--sprint", "--host",
                                 "claude-code"), CLAUDE_CODE_TABLE)
        self.assertEqual(self.pm("route", "--sprint", "--host", "codex"),
                         CODEX_TABLE)
        # By name too; a done task is not open.
        self.pm("task", "add", "shipped", "Shipped", "--sprint", "Textkit")
        self.pm("task", "move", "shipped", "done")
        self.assertEqual(self.pm("route", "--sprint", "Textkit", "--host",
                                 "codex"), CODEX_TABLE)

    def test_json_shape(self):
        d = self.pj("route", "--sprint", "--host", "codex")
        self.assertEqual((d["project"], d["sprint"], d["host"]),
                         ("textkit", "Textkit", "codex"))
        t = {x["slug"]: x for x in d["tasks"]}
        self.assertEqual(set(t["top-words"]), {"slug", "status", "model",
                                               "by", "rule", "why",
                                               "launch"})
        self.assertEqual(
            (t["big-refactor"]["model"], t["big-refactor"]["by"],
             t["big-refactor"]["rule"], t["big-refactor"]["why"],
             t["big-refactor"]["status"]),
            ("opus", "rule", 1, "rule 1: size L", "backlog"))
        opus = t["top-words"]["launch"]
        self.assertEqual(
            (opus["how"], opus["runner"], opus["command"], opus["sandbox"]),
            ("worker_launch", "claude", "pm worker launch top-words --runner "
             "claude --brief <file> --json", None))
        self.assertIn("--runner claude", opus["why"])
        sol = t["parser-rewrite"]["launch"]
        self.assertEqual((sol["how"], sol["runner"], sol["command"],
                          sol["host_model"]),
                         ("subagent", None, None, "gpt-6.2-sol"))
        sol = self.rows("claude-code")["parser-rewrite"]["launch"]
        self.assertEqual(
            (sol["how"], sol["runner"], sol["command"], sol["sandbox"]),
            ("worker_launch", "codex", "pm worker launch parser-rewrite "
             "--brief <file> --json", "none"))

    def test_no_codex_on_path(self):
        os.environ["PATH"] = self.claude_only
        text = self.pm("route", "--sprint", "--host", "claude-code")
        for slug, model in (("reading-time", "gpt-6.2-astra"),
                            ("parser-rewrite", "gpt-6.2-sol")):
            self.assertRegex(text, r"\n  %s\s+%s\s+.*  can't start: the "
                             r"codex program is not on PATH\n" % (slug, model))
        self.assertIn("top-words       opus           project default      "
                      "sub-agent (Agent tool model opus)", text)
        launch = self.rows("claude-code")["reading-time"]["launch"]
        self.assertEqual((launch["how"], launch["command"], launch["why"]),
                         ("none", None, "the codex program is not on PATH"))
        # Codex itself as the host still runs them as its own sub-agents.
        self.assertEqual(self.rows("codex")["reading-time"]["launch"]["how"],
                         "subagent")
        # No claude either: Opus under Codex can't start (no fallback to
        # the session's model).
        os.environ["PATH"] = os.path.join(self.tmp, "nothing")
        launch = self.rows("codex")["top-words"]["launch"]
        self.assertEqual((launch["how"], launch["why"]),
                         ("none", "the claude program is not on PATH"))
        # PM_CODEX_BIN names the program, as for pm worker launch.
        os.environ["PM_CODEX_BIN"] = os.path.join(self.both, "codex")
        launch = self.rows("claude-code")["reading-time"]["launch"]
        self.assertEqual(launch["how"], "worker_launch")
        os.environ["PM_CODEX_BIN"] = os.path.join(self.tmp, "gone", "codex")
        launch = self.rows("claude-code")["reading-time"]["launch"]
        self.assertEqual(launch["why"], "the codex program %s is not there"
                         % os.environ["PM_CODEX_BIN"])

    def test_fallback_set_by_the_user(self):
        # sol has no Codex name, and no codex program: it can't start...
        os.environ["PATH"] = self.claude_only
        self.pm("model", "update", "gpt-6.2-sol", "--host-alias", "codex=")
        launch = self.rows("codex")["parser-rewrite"]["launch"]
        self.assertEqual((launch["how"], launch["why"]),
                         ("none", "the codex program is not on PATH"))
        # ... until the user sets a fallback: the row is gpt-6.2-astra's.
        self.pm("model", "update", "gpt-6.2-sol", "--option",
                "fallback=gpt-6.2-astra")
        row = self.rows("codex")["parser-rewrite"]
        launch = row["launch"]
        self.assertEqual(row["model"], "gpt-6.2-sol")
        self.assertEqual(
            (launch["how"], launch["model"], launch["host_model"],
             launch["fallback_from"]),
            ("subagent", "gpt-6.2-astra", "gpt-6.2-astra", "gpt-6.2-sol"))
        self.assertEqual(launch["why"], "gpt-6.2-sol can't start (the codex "
                         "program is not on PATH); falls back to "
                         "gpt-6.2-astra (set by you on gpt-6.2-sol)")
        self.assertIn("parser-rewrite  gpt-6.2-sol    set on this task     "
                      "sub-agent (subagent model gpt-6.2-astra): gpt-6.2-sol "
                      "can't start", self.pm("route", "--sprint", "--host",
                                             "codex"))
        # A fallback that can't start either says so, and goes no further.
        self.pm("model", "update", "gpt-6.2-astra", "--option",
                "fallback=opus")
        launch = self.rows("claude-code")["parser-rewrite"]["launch"]
        self.assertEqual(launch["how"], "none")
        self.assertTrue(launch["why"].endswith(
            "falls back to gpt-6.2-astra (set by you on gpt-6.2-sol), which "
            "can't start either: the codex program is not on PATH"),
            launch["why"])
        # A fallback through pm worker launch names its model.
        os.environ["PATH"] = self.both
        self.pm("model", "update", "gpt-6.2-sol", "--runner", "agent")
        launch = self.rows("claude-code")["parser-rewrite"]["launch"]
        self.assertEqual(launch["how"], "subagent")  # agent: Claude Code's
        launch = self.rows("antigravity")["parser-rewrite"]["launch"]
        self.assertEqual(launch["command"], "pm worker launch parser-rewrite "
                         "--model gpt-6.2-astra --brief <file> --json")
        # Where the routed model can start, its fallback is never used.
        self.assertEqual(self.rows("codex")["reading-time"]["launch"]["model"],
                         "gpt-6.2-astra")

    def test_cannot_start_reasons(self):
        # Another provider's agent model with no name in this host.
        self.pm("model", "update", "gpt-6.2-sol", "--runner", "agent",
                "--host-alias", "codex=")
        launch = self.rows("codex")["parser-rewrite"]["launch"]
        self.assertEqual(launch["how"], "none")
        self.assertTrue(launch["why"].startswith("no runner can run it here"),
                        launch["why"])
        # A bad sandbox value: pm model update refuses one, so a row from
        # before that check is written straight into the store.
        self.pm("model", "update", "gpt-6.2-astra", "--host-alias", "codex=")
        conn = db.connect()
        try:
            opts = json.loads(conn.execute(
                "SELECT options FROM models WHERE name = 'gpt-6.2-astra'"
            ).fetchone()[0])
            opts["sandbox"] = "wide-open"
            with conn:
                conn.execute("UPDATE models SET options = ? WHERE name = "
                             "'gpt-6.2-astra'", (json.dumps(opts),))
        finally:
            conn.close()
        launch = self.rows("codex")["reading-time"]["launch"]
        self.assertEqual((launch["how"], launch["why"]),
                         ("none", "model gpt-6.2-astra options.sandbox must "
                          "be none, workspace-write or read-only"))
        self.pm("model", "update", "gpt-6.2-astra", "--option",
                "sandbox=workspace-write")
        launch = self.rows("codex")["reading-time"]["launch"]
        self.assertEqual((launch["how"], launch["sandbox"]),
                         ("worker_launch", "workspace-write"))
        self.assertIn("can't commit", launch["why"])
        # The project default turned off (pm model disable refuses a model
        # in use; one turned off before it was the default): routing warns
        # and keeps it, and it can't start.
        conn = db.connect()
        self.addCleanup(conn.close)
        with conn:
            conn.execute("UPDATE models SET enabled = 0 WHERE name = 'opus'")
        launch = self.rows("claude-code")["top-words"]["launch"]
        self.assertEqual((launch["how"], launch["why"]),
                         ("none", "model opus is turned off"))

    def test_no_active_sprint_no_host_and_refusals(self):
        # Outside any host: one table per host, and every host in --json.
        text = self.pm("route", "--sprint")
        self.assertEqual(text.count("Sprint Textkit, host "), 3)
        self.assertIn(CLAUDE_CODE_TABLE + "\n" + CODEX_TABLE, text + "\n")
        d = self.pj("route", "--sprint")
        self.assertIsNone(d["host"])
        self.assertIsNone(d["tasks"][0]["launch"])
        self.assertEqual(set(d["tasks"][0]["hosts"]), set(routing.HOSTS))
        # Inside one: its own.
        os.environ["CODEX_THREAD_ID"] = "t-1"
        self.assertEqual(self.pm("route", "--sprint"), CODEX_TABLE)
        del os.environ["CODEX_THREAD_ID"]
        # Every sprint, and a sprint with no open task.
        self.assertTrue(self.pm("route", "--sprint", "*", "--host", "codex")
                        .startswith("Every sprint, host codex: 4 open tasks"))
        self.pm("sprint", "add", "Later")
        self.assertEqual(self.pm("route", "--sprint", "Later", "--host",
                                 "codex"),
                         "Sprint Later, host codex: no open tasks\n")
        for argv, msg in (
                (("route", "--sprint", "Nope"), "no sprint"),
                (("route", "top-words", "--sprint"), "not both"),
                (("route",), "a task slug, --sprint [NAME]"),
                (("route", "--sprint", "--label", "x"), "doesn't take "
                                                        "--label")):
            with self.subTest(argv=argv):
                self.assertIn(msg, self.pm_fail(*self.P, *argv)[1])
        self.ok("-p", "quiet", "project", "set", "--goal", "g")
        self.assertIn("has no active sprint",
                      self.pm_fail("-p", "quiet", "route", "--sprint")[1])


class RouteLaunchOneTask(RouteLaunchCLICase):
    def test_route_slug_has_launch(self):
        r = self.pj("route", "top-words", "--host", "codex")
        self.assertEqual(r["launch"], r["hosts"]["codex"]["launch"])
        self.assertEqual(r["launch"]["how"], "worker_launch")
        for h in routing.HOSTS:
            self.assertIn("launch", r["hosts"][h])
        # The old fields stay, for compatibility.
        self.assertIn("fallback_model", r["hosts"]["codex"])
        text = self.pm("route", "top-words", "--host", "codex")
        self.assertIn("\n    launch: pm worker launch --runner claude: pm "
                      "worker launch top-words --runner claude --brief "
                      "<file> --json\n", text)
        text = self.pm("route", "top-words", "--host", "claude-code")
        self.assertIn("\n    launch: sub-agent (Agent tool model opus)\n",
                      text)
        os.environ["PATH"] = self.claude_only
        text = self.pm("route", "reading-time", "--host", "claude-code")
        self.assertIn("\n    launch: can't start: the codex program is not "
                      "on PATH\n", text)
        self.assertIsNone(self.pj("route", "top-words")["launch"])


class RunStartLaunchPlan(RouteLaunchCLICase):
    def test_worker_launch_refuses_before_recording_a_run(self):
        os.environ["CODEX_THREAD_ID"] = "t-1"
        slug = "top-words"
        plan = self.pj("route", slug)["launch"]
        self.assertEqual(plan["how"], "worker_launch")
        out, err = self.pm_fail(*self.P, "run", "start", slug)
        self.assertEqual(out, "")
        self.assertEqual(err, "pm: error: top-words is routed to opus: "
                         "start it with pm worker launch top-words --runner "
                         "claude --brief <file> --json\n")
        self.assertEqual(self.pj("run", "list", slug)["runs"], [])

    def test_none_refuses_before_recording_a_run(self):
        os.environ["CLAUDECODE"] = "1"
        os.environ["PATH"] = self.claude_only
        slug = "parser-rewrite"
        plan = self.pj("route", slug)["launch"]
        self.assertEqual(plan["how"], "none")
        out, err = self.pm_fail(*self.P, "run", "start", slug, "--force",
                                "--json")
        message = ("parser-rewrite is routed to gpt-6.2-sol, which can't "
                   "start here: the codex program is not on PATH")
        self.assertEqual(err, "pm: error: " + message + "\n")
        self.assertEqual(json.loads(out), {"error": message})
        self.assertEqual(self.pj("run", "list", slug)["runs"], [])

    def test_explicit_model_can_override_worker_launch(self):
        os.environ["CODEX_THREAD_ID"] = "t-1"
        slug = "top-words"
        self.assertEqual(self.pj("route", slug)["launch"]["how"],
                         "worker_launch")
        self.pj("run", "start", slug, "--model", "gpt-6.2-sol",
                "--note", "user chose Sol")
        run = self.pj("run", "list", slug)["runs"][0]
        self.assertEqual((run["model"], run["routed_model"], run["runner"],
                          run["host"], run["note"]),
                         ("gpt-6.2-sol", "opus", "subagent", "codex",
                          "user chose Sol"))

    def test_session_model_can_override_none(self):
        os.environ["ANTIGRAVITY_AGENT"] = "1"
        os.environ["PATH"] = self.claude_only
        slug = "parser-rewrite"
        self.assertEqual(self.pj("route", slug)["launch"]["how"], "none")
        self.pj("run", "start", slug, "--as-subagent")
        run = self.pj("run", "list", slug)["runs"][0]
        self.assertEqual((run["model"], run["routed_model"], run["runner"],
                          run["host"], run["note"]),
                         ("inherit", "gpt-6.2-sol", "subagent",
                          "antigravity", "runs on the session's own model "
                          "(routed to gpt-6.2-sol)"))

    def test_session_model_in_claude_code_leaves_model_unset(self):
        os.environ["CLAUDECODE"] = "1"
        out = self.pj("run", "start", "parser-rewrite", "--as-subagent",
                      "--note", "user chose their own model")
        self.assertEqual((out["model"], out["routed_model"], out["note"]),
                         (None, "gpt-6.2-sol", "user chose their own model"))

    def test_model_and_session_model_are_mutually_exclusive(self):
        _, err = self.pm_fail(*self.P, "run", "start", "top-words", "--model",
                              "opus", "--as-subagent")
        self.assertIn("--as-subagent: not allowed with argument --model", err)
        self.assertEqual(self.pj("run", "list", "top-words")["runs"], [])

    def test_without_a_host_defaults_to_the_routed_model(self):
        os.environ["PATH"] = self.claude_only
        out = self.pj("run", "start", "parser-rewrite")
        self.assertEqual((out["model"], out["routed_model"], out["host"],
                          out["note"]),
                         ("gpt-6.2-sol", "gpt-6.2-sol", None, None))

    def test_subagent_uses_the_planned_model_including_a_fallback(self):
        os.environ["CODEX_THREAD_ID"] = "t-1"
        out = self.pj("run", "start", "parser-rewrite")
        self.assertEqual((out["model"], out["routed_model"], out["note"]),
                         ("gpt-6.2-sol", "gpt-6.2-sol", None))
        os.environ["PATH"] = os.path.join(self.tmp, "empty")
        self.pm("model", "update", "opus", "--option", "fallback=gpt-6.2-sol")
        out = self.pj("run", "start", "top-words")
        self.assertEqual((out["model"], out["routed_model"], out["note"]),
                         ("gpt-6.2-sol", "opus", None))


class RouteLaunchNeverStarts(unittest.TestCase):
    def test_only_which(self):
        # The plan never runs anything: no subprocess, only shutil.which.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        conn = db.connect(os.path.join(tmp.name, "pm.db"))
        self.addCleanup(conn.close)
        db.upsert_project(conn, "p", goal="g")
        db.add_task(conn, "p", "a", "Task a", model=None)
        model_registry.add(conn, "zz", provider="openai", runner="codex",
                           model_id="zz-1")
        db.update_task(conn, "p", "a", model="zz")
        ctx = routing.load(conn, "p")
        calls = []
        with mock.patch("subprocess.Popen", side_effect=AssertionError), \
                mock.patch("subprocess.run", side_effect=AssertionError), \
                mock.patch("os.system", side_effect=AssertionError), \
                mock.patch("shutil.which",
                           side_effect=lambda p: calls.append(p)):
            for h in routing.HOSTS:
                routing.launch_plan(ctx, "zz", h, "a")
        self.assertEqual(calls, ["codex"])  # once per program per load


class RouteLaunchBudget(BoardCase):
    """``pm route --sprint --json`` takes as many statements for 200 tasks
    as for 50 (test_batch_reads' rule), and under its budget."""

    def count(self, n):
        self.dbfile = os.path.join(self.tmp, "pm-%d.db" % n)
        os.environ["PM_DB"] = self.dbfile
        self.build(n)
        argv = ["--json", "--no-plugins", "route", "--project", "alpha",
                "--sprint", "*", "--host", "codex"]
        runs = []
        for _ in range(2):
            out = io.StringIO()
            with counting() as seen, contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(argv), 0)
            runs.append(list(seen))
        return min(runs, key=len), out.getvalue()

    def test_fixed_number_of_statements(self):
        small, _ = self.count(50)
        big, out = self.count(200)
        self.assertGreater(out.count('"slug"'), 100)
        grew = collections.Counter(norm(s) for s in big)
        grew.subtract(collections.Counter(norm(s) for s in small))
        self.assertEqual(len(big), len(small),
                         "a query per task: %s" % grew.most_common(1))
        self.assertLess(len(big), 20, "\n".join(norm(s) for s in big))


if __name__ == "__main__":
    unittest.main()
