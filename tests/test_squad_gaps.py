"""Fixes from the squad skill dry run: scoped ``pm recover``, ``starting``
and ``held`` recover actions, ``--trust`` help, escalations vs needs-you,
cross-squad dependencies waiting on integration, and the retro's rework."""

from pmtool import cli, db, runs, squads, stats
from tests.test_cli import CLITestCase
from tests import test_recover
from tests.test_squad_merge import SquadMergeTestCase
from tests.test_squads import SquadsTestCase


class RecoverCase(CLITestCase):
    """RecoverTest's setup and helpers, without re-running its tests."""
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("proj")
        self.G = ("--repo", self.repo)

    start = test_recover.RecoverTest.start
    worktree = test_recover.RecoverTest.worktree
    age_runs = test_recover.RecoverTest.age_runs
    by_slug = test_recover.RecoverTest.by_slug


class ScopedRecoverTest(RecoverCase):
    def setUp(self):
        super().setUp()
        self.ok(*self.G, "squad", "add", "api")
        self.ok(*self.G, "squad", "add", "ui")

    def start_in(self, slug, squad=None):
        extra = ("--squad", squad) if squad else ()
        self.ok(*self.G, "task", "add", slug, slug, *extra)
        self.ok(*self.G, "task", "move", slug, "in_progress",
                "--owner", "worker")

    def slugs(self, *extra):
        return sorted(t["slug"] for t in
                      self.j(*self.G, "recover", *extra)["tasks"])

    def test_squad_filter(self):
        self.start_in("a1", "api")
        self.start_in("u1", "ui")
        self.start_in("s1")
        self.assertEqual(self.slugs(), ["a1", "s1", "u1"])
        self.assertEqual(self.slugs("--squad", "api"), ["a1"])
        self.assertEqual(self.slugs("--squad", "-"), ["s1"])
        d = self.j(*self.G, "recover", "--squad", "-")
        self.assertEqual(d["squad"], "")
        # --apply only touches the selected squad.
        self.j(*self.G, "recover", "--squad", "api", "--apply")
        st = {s: self.j(*self.G, "task", "show", s)["status"]
              for s in ("a1", "u1", "s1")}
        self.assertEqual(st, {"a1": "backlog", "u1": "in_progress",
                              "s1": "in_progress"})

    def test_unknown_squad(self):
        self.start_in("a1", "api")
        _, err = self.pm_fail(*self.G, "recover", "--squad", "nope")
        self.assertIn("no squad 'nope'", err)


class StartingHeldTest(RecoverCase):
    def test_fresh_run_without_branch_is_starting(self):
        self.start("fresh")
        self.ok(*self.G, "run", "start", "fresh")
        self.start("old")
        self.ok(*self.G, "run", "start", "old")
        self.age_runs(slug="old")
        _, by = self.by_slug()
        self.assertEqual(by["fresh"]["action"], "starting")
        self.assertEqual(by["old"]["action"], "reset")
        self.assertIn("starting: fresh", self.ok(*self.G, "recover"))
        _, by = self.by_slug("--apply")
        self.assertFalse(by["fresh"]["applied"])
        self.assertTrue(by["old"]["applied"])
        fresh = self.j(*self.G, "task", "show", "fresh")
        self.assertEqual((fresh["status"], fresh["owner"]),
                         ("in_progress", "worker"))
        self.assertTrue(fresh["run_summary"]["open"])

    def test_fresh_run_with_branch_is_not_starting(self):
        # The branch exists (no commits): the "starting" grace no longer
        # applies.
        self.start("b")
        self.ok(*self.G, "run", "start", "b")
        self.worktree("b")
        _, by = self.by_slug()
        self.assertEqual(by["b"]["action"], "reset")

    def test_owner_you_is_held(self):
        self.ok(*self.G, "task", "add", "mine", "Mine")
        self.ok(*self.G, "task", "move", "mine", "in_progress",
                "--owner", "you")
        _, by = self.by_slug("--apply")
        self.assertEqual(by["mine"]["action"], "held")
        self.assertFalse(by["mine"]["applied"])
        self.assertIn("held: mine", self.ok(*self.G, "recover", "--apply"))
        t = self.j(*self.G, "task", "show", "mine")
        self.assertEqual((t["status"], t["owner"]), ("in_progress", "you"))


class TrustHelpTest(RecoverCase):
    def help(self, *argv):
        rc, out, _ = self.run_pm(*argv, "--help")
        self.assertEqual(rc, 0)
        return " ".join(out.split())

    def test_trust_default_broad(self):
        launch = self.help("squad", "launch")
        self.assertIn("default broad", launch)
        self.assertNotIn("default tight", launch)
        resume = self.help("squad", "resume")
        self.assertIn("else broad", resume)
        self.assertNotIn("default tight", resume)
        self.assertIn("pm recover --squad NAME", resume)


class EscalationsTest(SquadsTestCase):
    def setUp(self):
        super().setUp()
        squads.add_squad(self.conn, "p", "api")
        db.add_task(self.conn, "p", "esc", "E", squad="api")
        db.add_task(self.conn, "p", "ask", "A", squad="api")
        db.add_task(self.conn, "p", "rev", "R", squad="api")
        db.add_task(self.conn, "p", "top", "T")
        db.update_task(self.conn, "p", "esc", status="blocked")  # owner pm
        db.update_task(self.conn, "p", "ask", status="blocked", owner="you")
        db.update_task(self.conn, "p", "rev", status="review")
        db.update_task(self.conn, "p", "top", status="blocked")  # owner pm

    def check(self, rows):
        by = {r["name"]: r for r in rows}
        api, sup = by["api"], by[squads.SUPERVISOR]
        # rev is in review owned by pm: the PM's to merge, not yours.
        self.assertEqual((api["needs_you"], sorted(api["needs_you_tasks"])),
                         (1, ["ask"]))
        self.assertEqual((api["escalations"], api["escalation_tasks"]),
                         (1, ["esc"]))
        self.assertEqual((sup["needs_you"], sup["escalations"],
                          sup["escalation_tasks"]), (0, 1, ["top"]))

    def test_rollup_and_board_rows(self):
        self.check(squads.rollup(self.conn, "p", sprint="*"))
        self.check(squads.board_rows(self.conn, "p"))

    def test_plain_needs_you_uses_the_same_rule(self):
        # needs-you-one-rule: pm status agrees with the squads rollup now.
        t = db.get_task(self.conn, "p", "esc")
        self.assertFalse(cli._needs_you(t))
        self.assertTrue(db.is_escalation(t))


class EscalationsCLITest(RecoverCase):
    def test_status_squads(self):
        self.ok(*self.G, "squad", "add", "api")
        self.ok(*self.G, "task", "add", "esc", "E", "--squad", "api")
        self.ok(*self.G, "task", "move", "esc", "blocked")
        d = self.j(*self.G, "status", "--squads")
        api = {r["name"]: r for r in d["squads"]}["api"]
        self.assertEqual((api["needs_you"], api["escalations"],
                          api["escalation_tasks"]), (0, 1, ["esc"]))
        out = self.ok(*self.G, "status", "--squads")
        self.assertIn("escalations 1 (esc)", out)
        self.assertNotIn("needs you", out)


class CrossSquadDepsTest(SquadMergeTestCase):
    def ready(self, *extra):
        return [t["slug"] for t in
                self.j(*self.G, "next", "--sprint", "all", *extra)["tasks"]]

    def test_waits_for_integration(self):
        self.task("prov", ["src/api/p.py"])
        self.ok(*self.G, "task", "add", "other", "O", "--squad", "ui",
                "--dep", "prov")
        self.ok(*self.G, "task", "add", "same", "S", "--squad", "api",
                "--dep", "prov")
        self.ok(*self.G, "task", "add", "top", "T", "--dep", "prov")
        self.ok(*self.G, "merge", "prov", "--into", "squad/api")
        # Same squad: ready at once. Other squad and supervisor: wait.
        self.assertEqual(self.ready(), ["same"])
        d = self.j(*self.G, "next", "--sprint", "all")
        self.assertEqual(d["waiting_on_integration"],
                         {"other": ["prov"], "top": ["prov"]})
        self.assertEqual(self.j(*self.G, "task", "show", "other")
                         ["waiting_on_integration"], ["prov"])
        self.assertEqual(self.j(*self.G, "status", "--sprint", "all")
                         ["ready"], ["same"])
        self.ok(*self.G, "squad", "integrate", "api")
        self.assertEqual(sorted(self.ready()), ["other", "same", "top"])
        self.assertEqual(self.j(*self.G, "next", "--sprint", "all")
                         ["waiting_on_integration"], {})
        self.assertEqual(self.j(*self.G, "task", "show", "other")
                         ["waiting_on_integration"], [])

    def test_other_squads_integrate_does_not_count(self):
        self.task("prov", ["src/api/p.py"])
        self.task("u", ["src/ui/u.py"], squad="ui")
        self.ok(*self.G, "task", "add", "other", "O", "--squad", "ui",
                "--dep", "prov")
        self.ok(*self.G, "merge", "prov", "--into", "squad/api")
        self.ok(*self.G, "merge", "u", "--into", "squad/ui")
        self.ok(*self.G, "squad", "integrate", "ui")
        self.assertNotIn("other", self.ready())

    def test_merged_into_base_or_by_hand_is_met(self):
        self.task("based", ["src/api/b.py"])
        self.ok(*self.G, "merge", "based")             # no --into
        self.ok(*self.G, "task", "add", "hand", "H", "--squad", "api")
        self.ok(*self.G, "task", "move", "hand", "done")  # no merge event
        self.ok(*self.G, "task", "add", "w", "W", "--squad", "ui",
                "--dep", "based,hand")
        self.assertIn("w", self.ready())

    def test_non_squad_dep_unchanged(self):
        self.task("plain", ["x.py"], squad=None)
        self.ok(*self.G, "task", "add", "w", "W", "--squad", "ui",
                "--dep", "plain")
        self.assertNotIn("w", self.ready())
        self.ok(*self.G, "merge", "plain")
        self.assertIn("w", self.ready())


class RetroReworkTest(SquadsTestCase):
    def test_retro_rework_matches_stats(self):
        db.add_sprint(self.conn, "p", "S1")
        db.start_sprint(self.conn, "p", "S1")
        for slug in ("once", "twice", "bounced"):
            db.add_task(self.conn, "p", slug, slug, sprint="S1")
            db.update_task(self.conn, "p", slug, status="in_progress")
        # twice: a failed run, then an ok one (no status bounce).
        runs.start_run(self.conn, "p", "twice")
        runs.finish_run(self.conn, "p", "twice", "failed")
        runs.start_run(self.conn, "p", "twice")
        runs.finish_run(self.conn, "p", "twice", "ok")
        runs.start_run(self.conn, "p", "once")
        runs.finish_run(self.conn, "p", "once", "ok")
        # bounced: one run, sent back from review (status-based rework).
        runs.start_run(self.conn, "p", "bounced")
        runs.finish_run(self.conn, "p", "bounced", "ok")
        db.update_task(self.conn, "p", "bounced", status="review")
        db.update_task(self.conn, "p", "bounced", status="backlog")
        db.update_task(self.conn, "p", "bounced", status="in_progress")
        for slug in ("once", "twice", "bounced"):
            db.update_task(self.conn, "p", slug, status="done")
        want = stats.stats(self.conn, "p", sprint="S1")["reworked"]
        self.assertEqual(want, ["twice"])
        retro = db.close_sprint(self.conn, "p", "S1")
        self.assertEqual(sorted(retro["rework"]), ["bounced", "twice"])
        self.assertTrue(set(want) <= set(retro["rework"]))


if __name__ == "__main__":
    import unittest
    unittest.main()
