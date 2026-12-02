"""QA runs targeted each sprint and in full once per release, with a cap.

The suite table (``suites.md`` in the QA squad's scope) maps each
delivered task's changed paths to the suites that run; the rest are
listed as not run. ``pm qa plan --full`` adds the release's full
regression task, which a sprint close never does. ``pm project set
--qa-budget USD`` caps every launch and resume of the QA lead (the CLI's,
the board's, a wake's); only the user, at a terminal, may pass a budget
flag past it. No other squad is capped by it."""

import os
import subprocess
from unittest import mock

from pmtool import db, qa, qa_suites, squad_actions, squad_reach, \
    squad_runtime, squad_types, squads
from tests.test_squad_runtime import SquadRuntimeCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

TABLE = """# Our suites

| Suite | Run with | Covers |
|---|---|---|
| api | `run-api` | src/api/** |
| web | `run-web` | web/*, label:ui |
| guide | | docs/guide.md |
| loose | `run-loose` | |
"""


def git(repo, *args):
    return subprocess.run(["git", "-C", repo] + list(args), check=True,
                          stdout=subprocess.PIPE, text=True).stdout.strip()


def commit(repo, path, text):
    full = os.path.join(repo, path)
    os.makedirs(os.path.dirname(full) or repo, exist_ok=True)
    with open(full, "w") as f:
        f.write(text)
    before = git(repo, "rev-parse", "HEAD")
    git(repo, "add", path)
    git(repo, "commit", "-q", "-m", "change " + path)
    return before, git(repo, "rev-parse", "HEAD")


class QATargetedCase(SquadRuntimeCase):
    def setUp(self):
        super().setUp()
        self.pm("project", "set", "--qa", "--base", "main")

    def merged(self, slug, title, before=None, sha=None, labels=()):
        argv = ["task", "add", slug, title, "--detail",
                "Done when %s works." % slug]
        for lab in labels:
            argv += ["--label", lab]
        self.pm(*argv)
        self.pm("task", "move", slug, "done")
        if sha:
            conn = db.connect()
            try:
                t = db.get_task(conn, "demo", slug)
                db.log_event(conn, "demo", "merge", t["id"],
                             {"merge_sha": sha, "head_before": before,
                              "base": "main"})
            finally:
                conn.close()

    def seeded_sprint(self, table=TABLE):
        if table is not None:
            commit(self.repo, "docs/qa/suites.md", table)
        self.pm("sprint", "add", "Sprint 1", "--goal", "core")
        self.pm("sprint", "add", "Sprint 2")
        self.pm("sprint", "start", "Sprint 1")
        b1, s1 = commit(self.repo, "src/api/login.py", "x = 1\n")
        self.merged("login", "Log in", b1, s1)
        # A merge commit, no head_before recorded: its first parent.
        git(self.repo, "checkout", "-q", "-b", "side")
        commit(self.repo, "README", "more\n")
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")
        self.merged("readme", "Readme", None,
                    git(self.repo, "rev-parse", "HEAD"))
        # git doesn't know this sha: paths unknown; its label maps to web.
        self.merged("styling", "Styling", None, "d" * 40, labels=["ui"])

    def brief(self, slug="qa-sprint-1"):
        return self.pj("task", "show", slug)["detail"]


class SuiteTableTest(QATargetedCase):
    def test_brief_runs_only_mapped_suites(self):
        self.seeded_sprint()
        q = self.pj("sprint", "close")["qa"]
        self.assertEqual(q["suites"]["table"], "docs/qa/suites.md")
        self.assertEqual(q["suites"]["run"], ["api", "web"])
        self.assertEqual(q["suites"]["not_run"], ["guide", "loose"])
        brief = self.brief()
        self.assertIn("Suites to run (2, from docs/qa/suites.md", brief)
        self.assertIn("since pm doesn't record a merge's files", brief)
        self.assertIn("- api: `run-api` (covers login src/api/login.py)",
                      brief)
        self.assertIn("- web: `run-web` (covers styling label:ui)", brief)
        self.assertIn("Not run (2): don't run these; list each in the "
                      "report under \"Not run, and why\":", brief)
        self.assertIn("- guide: covers nothing this sprint changed", brief)
        self.assertIn("- loose: its Covers cell is empty", brief)
        self.assertIn("Changed paths no suite covers (new tests cover "
                      "them; add them to the table): readme README", brief)
        self.assertIn("Changed paths unknown (no merge git knows) for: "
                      "styling", brief)
        self.assertIn("in parallel up to 3 at a time, not one at a time",
                      brief)
        self.assertIn("a full regression is its own task (`pm qa plan "
                      "--full`)", brief)
        self.assertIn("every suite not run is listed there with why", brief)
        self.assertNotIn("Cost cap", brief)
        out = self.pm("qa", "plan")
        self.assertIn("already exists", out)

    def test_close_text_names_the_suites(self):
        self.seeded_sprint()
        out = self.pm("sprint", "close")
        self.assertIn("qa: suites to run: api, web; not run: guide, loose",
                      out)

    def test_no_table_new_tests_only(self):
        self.seeded_sprint(table=None)
        q = self.pj("sprint", "close")["qa"]
        self.assertIsNone(q["suites"]["table"])
        self.assertEqual(q["suites"]["looked"],
                         ["docs/qa/suites.md", "tests/qa/suites.md",
                          "scripts/qa/suites.md"])
        brief = self.brief()
        self.assertIn("Suites: no suite table (pm looked for "
                      "docs/qa/suites.md, tests/qa/suites.md, "
                      "scripts/qa/suites.md). Write and run new tests for "
                      "this sprint's deliveries only; do not re-run every "
                      "earlier QA test.", brief)
        self.assertNotIn("Suites to run", brief)

    def test_table_follows_the_squad_scope(self):
        self.pm("project", "set", "--qa-scope", "qa/**")
        commit(self.repo, "qa/suites.md", TABLE)
        self.seeded_sprint(table=None)
        q = self.pj("sprint", "close")["qa"]
        self.assertEqual(q["suites"]["table"], "qa/suites.md")

    def test_unreadable_table_is_said(self):
        self.seeded_sprint(table="no table here\n")
        self.pm("sprint", "close")
        self.assertIn("docs/qa/suites.md can't be read (no table with a "
                      "Suite and a Covers column)", self.brief())


class MappingUnitTest(QATargetedCase):
    def test_parse_and_map(self):
        rows = qa_suites.parse(TABLE)
        self.assertEqual(rows[0], {"suite": "api", "run": "run-api",
                                   "covers": ["src/api/**"]})
        self.assertEqual(rows[2]["run"], None)
        self.assertEqual(rows[3]["covers"], [])
        plan = qa_suites.targeted(rows, [
            {"slug": "a", "paths": ["web/index.html", "src/api/x/y.py"],
             "labels": []},
            {"slug": "b", "paths": [], "labels": []}])
        self.assertEqual([s["suite"] for s in plan["run"]], ["api", "web"])
        self.assertEqual(plan["uncovered"], [])
        self.assertEqual(plan["unknown"], [])

    def test_candidates(self):
        self.assertEqual(qa_suites.candidates(
            ["tests/qa/**", "docs/qa/**", "scripts/qa/*.py", "**/x"]),
            ["docs/qa/suites.md", "tests/qa/suites.md",
             "scripts/qa/suites.md"])

    def test_this_repository_has_a_starter_table(self):
        with open(os.path.join(ROOT, "docs", "qa", "suites.md")) as f:
            text = f.read()
        self.assertIn("STARTER", text)
        rows = qa_suites.parse(text)
        self.assertTrue(rows)
        names = [r["suite"] for r in rows]
        self.assertEqual(len(names), len(set(names)))


class FullRegressionTest(QATargetedCase):
    def test_only_when_asked(self):
        self.seeded_sprint()
        self.pm("sprint", "close")
        slugs = [t["slug"] for t in self.pj("task", "list")["tasks"]]
        self.assertNotIn("qa-full-sprint-1", slugs)
        q = self.pj("qa", "plan", "--full")
        self.assertEqual((q["task"], q["sprint"], q["full"], q["created"]),
                         ("qa-full-sprint-1", "Sprint 2", True, True))
        t = self.pj("task", "show", "qa-full-sprint-1")
        self.assertEqual((t["squad"], t["labels"], t["title"]),
                         ("qa", ["qa"], "Full QA regression after Sprint 1"))
        self.assertIn("Suites to run (4, all of docs/qa/suites.md)",
                      t["detail"])
        self.assertIn("- loose: `run-loose`", t["detail"])
        self.assertIn("docs/qa/sprint-1-full.md", t["detail"])
        again = self.pj("qa", "plan", "--full", "Sprint 1")
        self.assertFalse(again["created"])
        st = self.pj("qa", "status")
        row = [r for r in st["sprints"] if r["sprint"] == "Sprint 1"][0]
        self.assertEqual((row["full_task"], row["full_task_status"]),
                         ("qa-full-sprint-1", "backlog"))
        self.assertIn("full regression qa-full-sprint-1 backlog",
                      self.pm("qa", "status"))

    def test_off_refused(self):
        self.seeded_sprint()
        self.pm("sprint", "close")
        self.pm("project", "set", "--no-qa")
        _, err = self.pfail("qa", "plan", "--full")
        self.assertIn("QA is off", err)


class QACapTest(QATargetedCase):
    def setUp(self):
        super().setUp()
        # The cap is the user's at a terminal (tests/test_qa_cap_reserved.py);
        # PM_PLUGIN_TRUST=1 on this temp database stands in for one.
        env = mock.patch.dict(os.environ, {"PM_PLUGIN_TRUST": "1"})
        env.start()
        self.addCleanup(env.stop)

    def dry(self, name, *extra):
        return self.pj("squad", "launch", name, "--dry-run", *extra)

    def test_setting_shown_and_cleared(self):
        self.assertIsNone(self.pj("project", "show")["qa_budget"])
        self.assertNotIn("qa budget", self.pm("project", "show"))
        self.assertIn("qa budget: none", self.pm("qa", "status"))
        d = self.pj("project", "set", "--qa-budget", "60")
        self.assertEqual(d["qa_budget"], 60.0)
        self.assertIn("qa budget: $60 per run of the QA lead",
                      self.pm("project", "show"))
        self.assertEqual(self.pj("qa", "status")["qa_budget"], 60.0)
        self.assertIn("qa budget: $60 per run", self.pm("qa", "status"))
        for bad in ("0", "-5", "lots", "nan"):
            _, err = self.pfail("project", "set", "--qa-budget", bad)
            self.assertIn("--qa-budget", err)
        self.assertEqual(self.pj("project", "show")["qa_budget"], 60.0)
        self.pm("project", "set", "--qa-budget", "-")
        self.assertIsNone(self.pj("project", "show")["qa_budget"])

    def test_launch_and_resume_of_the_qa_lead_are_capped(self):
        self.pm("project", "set", "--qa-budget", "60")
        d = self.dry("qa")
        self.assertEqual(d["budget"], 60.0)
        self.assertEqual(d["argv"][d["argv"].index("--max-budget-usd") + 1],
                         "60")
        text = self.pm("squad", "launch", "qa", "--dry-run")
        self.assertIn("budget: $60 (the project's QA cap, pm project set "
                      "--qa-budget)", text)
        # By hand: at or below the cap anyone may; past it only the user,
        # at a terminal (PM_PLUGIN_TRUST=1 here), and the output says the
        # cap was overridden for this run. It used to be "by hand wins" for
        # everyone, so an agent could sidestep the user's cap
        # (qa-cap-not-sidestepped-at-launch; agents are refused:
        # tests/test_qa_cap_at_launch.py).
        self.assertEqual(self.dry("qa", "--budget", "5")["budget"], 5.0)
        over = self.dry("qa", "--no-budget")
        self.assertIsNone(over["budget"])
        self.assertIn("you overrode the QA cap of $60 for this run only",
                      over["budget_note"])
        # No other squad is capped by it.
        self.assertIsNone(self.dry("api")["budget"])
        # A real launch, then a resume with no flag: both capped, even
        # after a launch with another budget by hand.
        d = self.pj("squad", "launch", "qa", "--budget", "7")
        self.pids.append(d["pid"])
        self.assertEqual(d["budget"], 7.0)
        self.pm("squad", "stop", "qa")
        r = self.pj("squad", "resume", "qa", "--dry-run")
        self.assertEqual(r["budget"], 60.0)
        self.assertIn("the project's QA cap", r["budget_note"])

    def test_board_and_wake_paths_get_the_cap(self):
        """The board's Start/Resume and a wake by a message pass no flag
        (``squad_actions._args``, ``squad_reach._resume_args``): the cap
        applies to them as to the CLI."""
        from pmtool import cli
        import argparse
        self.pm("project", "set", "--qa-budget", "60")
        self.pm("squad", "update", "qa", "--lead-session", "sess-1")
        conn = db.connect()
        try:
            ctx = cli.Context(argparse.Namespace(
                project="demo", repo=self.repo, json=True, no_plugins=True))
            ctx._conn = conn
            start = squad_actions._args("qa", "start")
            start.dry_run = True
            self.assertEqual(squad_runtime.cmd_launch(ctx, start)[0]
                             ["budget"], 60.0)
            res = squad_actions._args("qa", "resume", "go")
            res.dry_run = True
            self.assertEqual(squad_runtime.cmd_resume(ctx, res)[0]
                             ["budget"], 60.0)
            wake = squad_reach._resume_args("go", None)
            wake.dry_run = True
            sq = squads.get_squad(conn, "demo", "qa")
            info = squad_runtime._resume(ctx, sq, wake, "sess-1")[0]
            self.assertEqual(info["budget"], 60.0)
            api = squad_actions._args("api", "start")
            api.dry_run = True
            self.assertIsNone(squad_runtime.cmd_launch(ctx, api)[0]
                              ["budget"])
        finally:
            conn.close()

    def test_brief_names_the_cap(self):
        self.pm("project", "set", "--qa-budget", "60")
        self.seeded_sprint()
        self.pm("sprint", "close")
        self.assertIn("Cost cap: $60 per run of your lead (the project's "
                      "QA budget). When it is near, start no new suite",
                      self.brief())


class QALeadRulesTest(QATargetedCase):
    SENTENCES = (
        "Run what the task's brief lists: the suites it names and new "
        "tests for the work it names, never a suite it lists as not run.",
        "Run suites in parallel, up to your squad's worker limit, not one "
        "at a time.",
        "When your cost cap is near, start nothing new: stop and report "
        "what ran and what did not, rather than be cut off mid-test.",
        "The report says what was not run, and why.",
    )

    def test_the_lead_reads_each_rule_once_from_its_type(self):
        """The rules moved out of SKILL.md into the qa type: the skill no
        longer says them, the type does, and the QA lead's system prompt
        carries each exactly once."""
        with open(os.path.join(ROOT, "skills", "pm", "SKILL.md")) as f:
            skill = " ".join(f.read().split())
        lead = " ".join(squad_types.get("qa")["lead"].split())
        argv = self.pj("squad", "launch", "qa", "--dry-run")["argv"]
        prompt = " ".join(
            argv[argv.index("--append-system-prompt") + 1].split())
        for s in self.SENTENCES:
            self.assertNotIn(s, skill)
            self.assertIn(s, lead)
            self.assertEqual(prompt.count(s), 1, s)
        worker = " ".join(squad_types.get("qa")["worker"].split())
        self.assertIn("say in the report what you did not run, and why",
                      worker)
        self.assertIn("Every suite or check not run is in the report, with "
                      "why.", squad_types.get("qa")["done_items"])

    def test_checklist_has_not_run(self):
        text = qa.checklist_template()
        self.assertIn("\"Not run, and why\"", text)
        self.assertIn("pm qa plan --full", text)
