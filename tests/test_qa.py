"""QA at sprint end: ``pm project set --qa``, the QA task ``pm sprint
close`` generates, ``pm qa ...`` and gc keeping the QA squad."""

import os

from pmtool import db, qa
from tests.test_cli import CLITestCase
from tests.test_squad_merge import SquadMergeTestCase

P = ("-p", "demo")


class QATestCase(CLITestCase):
    def setUp(self):
        super().setUp()
        self.ok(*P, "project", "set", "--goal", "ship", "--base", "main")

    def pm_j(self, *argv):
        return self.j(*P, *argv)

    def sprint_with_work(self, name="Sprint 1", nxt="Sprint 2"):
        self.ok(*P, "sprint", "add", name, "--goal", "core API")
        if nxt:
            self.ok(*P, "sprint", "add", nxt, "--goal", "polish")
        self.ok(*P, "sprint", "start", name)
        self.ok(*P, "task", "add", "login", "Log in",
                "--detail", "Add the login page. Done when /login returns "
                "200 and tests pass.")
        self.ok(*P, "task", "add", "logout", "Log out",
                "--detail", "Button that logs out.")
        self.ok(*P, "task", "add", "later", "Later")
        self.ok(*P, "task", "move", "login", "done",
                "--note", "Merged into main (abc1234)")
        self.ok(*P, "task", "move", "logout", "done")
        conn = db.connect()
        try:
            t = db.get_task(conn, "demo", "logout")
            db.log_event(conn, "demo", "merge", t["id"],
                         {"merge_sha": "f" * 40, "base": "main"})
        finally:
            conn.close()


class SettingTest(QATestCase):
    def test_off_by_default(self):
        d = self.pm_j("project", "show")
        self.assertEqual(d["qa"], {"enabled": False, "squad": "qa",
                                   "scope": qa.DEFAULT_SCOPE,
                                   "squad_exists": False})
        self.assertIn("qa: off", self.ok(*P, "project", "show"))
        self.assertEqual(self.pm_j("squad", "list")["squads"], [])

    def test_on_creates_squad_with_defaults(self):
        d = self.pm_j("project", "set", "--qa")
        self.assertEqual(d["qa"]["enabled"], True)
        self.assertTrue(d["qa"]["created_squad"])
        self.assertEqual(d["qa"]["scope"], qa.DEFAULT_SCOPE)
        sq = self.pm_j("squad", "show", "qa")
        self.assertEqual(sq["scope"], qa.DEFAULT_SCOPE)
        self.assertEqual(sq["goal"], qa.DEFAULT_GOAL)
        # Again: nothing new.
        d = self.pm_j("project", "set", "--qa")
        self.assertFalse(d["qa"]["created_squad"])
        self.assertIn("qa: on (squad qa: tests/qa/**",
                      self.ok(*P, "project", "show"))

    def test_adopts_existing_squad(self):
        self.ok(*P, "squad", "add", "qa", "--goal", "mine",
                "--scope", "tests/qa/**", "docs/qa/**")
        d = self.pm_j("project", "set", "--qa")
        self.assertFalse(d["qa"]["created_squad"])
        self.assertEqual(d["qa"]["scope"], ["tests/qa/**", "docs/qa/**"])
        sq = self.pm_j("squad", "show", "qa")
        self.assertEqual(sq["goal"], "mine")
        self.assertEqual(len(self.pm_j("squad", "list")["squads"]), 1)

    def test_custom_squad_and_scope(self):
        self.ok(*P, "squad", "add", "testers", "--scope", "qa/**")
        d = self.pm_j("project", "set", "--qa", "--qa-squad", "testers",
                      "--qa-scope", "qa/**", "e2e/**")
        self.assertEqual((d["qa"]["squad"], d["qa"]["scope"]),
                         ("testers", ["qa/**", "e2e/**"]))
        self.assertFalse(d["qa"]["created_squad"])
        self.assertEqual(self.pm_j("squad", "show", "testers")["scope"],
                         ["qa/**", "e2e/**"])
        self.assertEqual(self.pm_j("prefs", "get", "qa.squad")["value"],
                         "testers")
        repo = self.make_repo("demo")
        self.assertEqual(self.pm_j("--repo", repo, "orient")["project"]
                         ["qa"]["squad"], "testers")

    def test_new_named_squad_with_scope(self):
        d = self.pm_j("project", "set", "--qa", "--qa-squad", "Check",
                      "--qa-scope", "checks/**")
        self.assertTrue(d["qa"]["created_squad"])
        self.assertEqual(self.pm_j("squad", "show", "check")["scope"],
                         ["checks/**"])

    def test_off_keeps_squad(self):
        self.ok(*P, "project", "set", "--qa")
        d = self.pm_j("project", "set", "--no-qa")
        self.assertEqual((d["qa"]["enabled"], d["qa"]["squad_exists"]),
                         (False, True))
        self.assertEqual(self.pm_j("squad", "show", "qa")["name"],
                         "qa")
        self.assertEqual(self.pm_j("prefs", "get", "qa.enabled")["value"],
                         False)

    def test_scope_without_squad_refused(self):
        _, err = self.pm_fail(*P, "project", "set", "--qa-scope", "x/**")
        self.assertIn("--qa", err)

    def test_orient_and_prefs_api_shape(self):
        repo = self.make_repo("demo")
        o = self.pm_j("--repo", repo, "orient")["project"]["qa"]
        self.assertEqual(set(o), {"enabled", "squad", "scope",
                                  "squad_exists"})
        # The Settings page can turn it on through the prefs API alone:
        # the squad then appears at the next close.
        self.ok(*P, "prefs", "set", "qa.enabled", "true")
        self.assertTrue(self.pm_j("project", "show")["qa"]["enabled"])
        self.assertIn("qa: on", self.ok(*P, "--repo", repo, "orient"))

    def test_orient_without_project(self):
        repo = self.make_repo("nope")
        self.assertIsNone(self.j("--repo", repo, "orient")["project"]["qa"])


class CloseTest(QATestCase):
    def test_off_no_qa_key(self):
        self.sprint_with_work()
        d = self.pm_j("sprint", "close")
        self.assertNotIn("qa", d)
        slugs = [t["slug"] for t in self.pm_j("task", "list")["tasks"]]
        self.assertNotIn("qa-sprint-1", slugs)

    def test_close_adds_task_and_brief(self):
        self.ok(*P, "project", "set", "--qa")
        self.sprint_with_work()
        d = self.pm_j("sprint", "close")
        q = d["qa"]
        self.assertEqual((q["task"], q["squad"], q["sprint"]),
                         ("qa-sprint-1", "qa", "Sprint 2"))
        self.assertEqual(q["launch_cmd"], "pm squad launch qa")
        self.assertTrue(q["created"])
        self.assertIsNone(q["created_sprint"])
        self.assertEqual(sorted(q["delivered"]), ["login", "logout"])
        t = self.pm_j("task", "show", "qa-sprint-1")
        self.assertEqual((t["squad"], t["sprint"], t["labels"], t["status"]),
                         ("qa", "Sprint 2", ["qa"], "backlog"))
        brief = t["detail"]
        self.assertIn("QA of Sprint 1: core API.", brief)
        self.assertIn("- login: Log in (merged abc1234)", brief)
        self.assertIn("done definition: Done when /login returns 200",
                      brief)
        self.assertNotIn("Add the login page", brief)
        self.assertIn("- logout: Log out (merged ffffffffffff)", brief)
        self.assertIn("done definition: Button that logs out.", brief)
        self.assertIn("Carried over (not to test yet): later", brief)
        self.assertIn(qa.CHECKLIST_PATH, brief)
        self.assertIn("pm qa checklist", brief)
        self.assertIn("docs/qa/sprint-1.md", brief)
        self.assertIn("against main", brief)
        text_lines = self.ok(*P, "sprint", "show", "Sprint 2")
        self.assertIn("qa-sprint-1", text_lines)

    def test_text_output(self):
        self.ok(*P, "project", "set", "--qa")
        self.sprint_with_work()
        out = self.ok(*P, "sprint", "close")
        self.assertIn("qa: added qa-sprint-1 for squad qa in Sprint 2", out)
        self.assertIn("qa: start it with: pm squad launch qa", out)

    def test_resume_cmd_when_lead_has_session(self):
        self.ok(*P, "project", "set", "--qa")
        self.ok(*P, "squad", "update", "qa", "--lead-session", "sess-1")
        self.sprint_with_work()
        q = self.pm_j("sprint", "close")["qa"]
        self.assertEqual(q["launch_cmd"],
                         "pm squad resume qa --message 'Sprint 1 "
                         "closed: run qa-sprint-1'")

    def test_idempotent(self):
        self.ok(*P, "project", "set", "--qa")
        self.sprint_with_work()
        first = self.pm_j("sprint", "close")["qa"]
        again = self.pm_j("qa", "plan", "Sprint 1")
        self.assertFalse(again["created"])
        self.assertEqual((again["task"], again["sprint"],
                          again["launch_cmd"]),
                         (first["task"], first["sprint"],
                          first["launch_cmd"]))
        # Default: the most recently closed sprint.
        self.assertFalse(self.pm_j("qa", "plan")["created"])
        slugs = [t["slug"] for t in self.pm_j("task", "list")["tasks"]]
        self.assertEqual(slugs.count("qa-sprint-1"), 1)
        self.assertIn("already exists", self.ok(*P, "qa", "plan"))

    def test_nothing_delivered(self):
        self.ok(*P, "project", "set", "--qa")
        self.ok(*P, "sprint", "add", "S1")
        self.ok(*P, "sprint", "add", "S2")
        self.ok(*P, "sprint", "start", "S1")
        self.ok(*P, "task", "add", "wip", "WIP")
        d = self.pm_j("sprint", "close")
        self.assertIsNone(d["qa"]["task"])
        self.assertIn("delivered nothing", d["qa"]["reason"])
        self.assertIsNone(self.pm_j("task", "list")["tasks"][0]["squad"])
        self.assertNotIn("qa-s1", [t["slug"] for t in
                                   self.pm_j("task", "list")["tasks"]])
        self.assertIn("delivered nothing", self.ok(*P, "qa", "plan", "S1"))

    def test_no_next_sprint_creates_one(self):
        self.ok(*P, "project", "set", "--qa")
        self.sprint_with_work(nxt=None)
        out = self.pm_j("sprint", "close")
        q = out["qa"]
        self.assertEqual((q["created_sprint"], q["sprint"]),
                         ("Sprint 2", "Sprint 2"))
        self.assertEqual(self.pm_j("sprint", "show", "Sprint 2")["status"],
                         "planned")
        # Unnumbered name.
        self.ok(*P, "sprint", "add", "Alpha")
        # Sprint 2 is next in the run order: start Alpha ahead of it.
        self.ok(*P, "sprint", "start", "Alpha", "--out-of-order")
        self.ok(*P, "task", "add", "x", "X", "--sprint", "Alpha")
        self.ok(*P, "task", "move", "x", "done")
        # Alpha was added after Sprint 2, so the next planned sprint wraps
        # around to Sprint 2: no new one.
        q = self.pm_j("sprint", "close", "Alpha")["qa"]
        self.assertEqual(q["sprint"], "Sprint 2")
        self.assertIsNone(q["created_sprint"])

    def test_unnumbered_sprint_name(self):
        self.ok(*P, "project", "set", "--qa")
        self.ok(*P, "sprint", "add", "Alpha")
        self.ok(*P, "sprint", "start", "Alpha")
        self.ok(*P, "task", "add", "x", "X")
        self.ok(*P, "task", "move", "x", "done")
        out = self.ok(*P, "sprint", "close")
        self.assertIn("added planned sprint Alpha next", out)
        self.assertIn("qa: added qa-alpha for squad qa in Alpha next", out)

    def test_qa_tasks_not_delivered(self):
        self.ok(*P, "project", "set", "--qa")
        self.sprint_with_work()
        self.ok(*P, "sprint", "close")
        self.ok(*P, "sprint", "start", "Sprint 2")
        self.ok(*P, "sprint", "add", "Sprint 3")
        # QA ran and filed a bug that got fixed in Sprint 2.
        self.ok(*P, "task", "move", "qa-sprint-1", "done")
        self.ok(*P, "task", "add", "fix-login", "Fix login", "--label", "qa",
                "--label", "bug", "--priority", "P0")
        self.ok(*P, "task", "move", "fix-login", "done")
        q = self.pm_j("sprint", "close")["qa"]
        self.assertEqual(q["delivered"], ["fix-login"])
        brief = self.pm_j("task", "show", "qa-sprint-2")["detail"]
        self.assertIn("fix-login", brief)
        self.assertNotIn("- qa-sprint-1", brief)

    def test_only_qa_tasks_delivered_no_qa_of_qa(self):
        self.ok(*P, "project", "set", "--qa")
        self.sprint_with_work()
        self.ok(*P, "sprint", "close")
        self.ok(*P, "sprint", "start", "Sprint 2")
        self.ok(*P, "task", "move", "qa-sprint-1", "done")
        q = self.pm_j("sprint", "close")["qa"]
        self.assertIsNone(q["task"])
        self.assertEqual(q["delivered"], [])
        self.assertNotIn("qa-sprint-2", [t["slug"] for t in
                                         self.pm_j("task", "list")["tasks"]])

    def test_off_switch_stops_tasks(self):
        self.ok(*P, "project", "set", "--qa")
        self.ok(*P, "project", "set", "--no-qa")
        self.sprint_with_work()
        self.assertNotIn("qa", self.pm_j("sprint", "close"))
        _, err = self.pm_fail(*P, "qa", "plan", "Sprint 1")
        self.assertIn("QA is off", err)

    def test_squad_created_at_close_when_enabled_by_pref(self):
        self.ok(*P, "prefs", "set", "qa.enabled", "true")
        self.sprint_with_work()
        q = self.pm_j("sprint", "close")["qa"]
        self.assertTrue(q["created_squad"])
        self.assertEqual(q["task"], "qa-sprint-1")


class QACommandsTest(QATestCase):
    def test_checklist(self):
        out = self.ok("qa", "checklist")
        self.assertTrue(out.startswith("# QA checklist"))
        d = self.j("qa", "checklist")
        self.assertEqual(d["path"], "docs/qa/checklist.md")
        self.assertIn("test_cmd", d["template"])

    def test_status(self):
        self.ok(*P, "project", "set", "--qa")
        self.sprint_with_work()
        self.ok(*P, "sprint", "close")
        self.ok(*P, "task", "add", "bug-a", "Bug A", "--label", "qa",
                "--label", "bug", "--priority", "P0")
        self.ok(*P, "task", "add", "bug-b", "Bug B", "--label", "qa",
                "--label", "bug")
        self.ok(*P, "task", "move", "bug-b", "done")
        d = self.pm_j("qa", "status")
        self.assertTrue(d["qa"]["enabled"])
        rows = {r["sprint"]: r for r in d["sprints"]}
        self.assertEqual((rows["Sprint 1"]["task"],
                          rows["Sprint 1"]["task_status"],
                          rows["Sprint 1"]["task_sprint"]),
                         ("qa-sprint-1", "backlog", "Sprint 2"))
        self.assertIsNone(rows["Sprint 2"]["task"])
        self.assertEqual([b["slug"] for b in d["bugs"]["open"]], ["bug-a"])
        self.assertEqual([b["slug"] for b in d["bugs"]["closed"]],
                         ["bug-b"])
        out = self.ok(*P, "qa", "status")
        self.assertIn("Sprint 1 (closed): qa-sprint-1 backlog", out)
        self.assertIn("1 open, 1 closed", out)

    def test_report(self):
        repo = self.make_repo("demo")
        self.ok(*P, "sprint", "add", "Sprint 1")
        d = self.j(*P, "--repo", repo, "qa", "report", "Sprint 1")
        self.assertEqual((d["exists"], d["path"]), (False, None))
        self.assertTrue(d["expected"].endswith("docs/qa/sprint-1.md"))
        os.makedirs(os.path.join(repo, "docs", "qa"))
        with open(os.path.join(repo, "docs", "qa", "sprint-1.md"), "w") as f:
            f.write("# QA\n")
        d = self.j(*P, "--repo", repo, "qa", "report", "Sprint 1")
        self.assertTrue(d["exists"])
        self.assertEqual(d["path"], os.path.join(repo, "docs/qa/sprint-1.md"))
        self.pm_fail(*P, "--repo", repo, "qa", "report", "Nope")


class BriefUnitTest(QATestCase):
    def test_done_definition(self):
        self.assertEqual(qa.done_definition("X. Done when y."),
                         "Done when y.")
        self.assertEqual(qa.done_definition(""),
                         "(no done definition in the task's detail)")
        self.assertTrue(qa.done_definition("a" * 2000).endswith("..."))

    def test_long_brief_is_capped(self):
        delivered = [{"slug": "t%d" % i, "title": "T", "merge_sha": None,
                      "done_definition": "x" * 600} for i in range(40)]
        b = qa.build_brief({"name": "S", "goal": ""}, delivered, [], "qa",
                           "main")
        self.assertLessEqual(len(b), 12000)
        self.assertIn("(merged ?)", b)


class GCKeepsQASquadTest(SquadMergeTestCase):
    def test_qa_squad_worktree_kept(self):
        self.ok(*self.G, "project", "set", "--qa", "--qa-squad", "api")
        self.task("a", ["src/api/a.py"])
        self.ok(*self.G, "merge", "a", "--into", "squad/api")
        self.ok(*self.G, "squad", "integrate", "api")
        iwt = self.integration_wt()
        d = self.j(*self.G, "gc", "--apply", "--squads")
        it = {os.path.basename(i["path"]): i for i in d["worktrees"]}
        self.assertEqual(it["_squad-api"]["action"], "kept")
        self.assertFalse(it["_squad-api"]["retire"])
        self.assertEqual(it["_squad-api"]["reason"], "permanent QA squad")
        self.assertTrue(os.path.isdir(iwt))
        self.assertEqual(self.j(*self.G, "squad", "show", "api")["name"],
                         "api")
        # With QA off it is an ordinary squad again.
        self.ok(*self.G, "project", "set", "--no-qa")
        d = self.j(*self.G, "gc", "--apply", "--squads")
        it = {os.path.basename(i["path"]): i for i in d["worktrees"]}
        self.assertEqual(it["_squad-api"]["action"], "removed")
        self.assertEqual(self.j(*self.G, "squad", "show", "api")["name"],
                         "api")
