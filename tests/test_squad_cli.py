import os

from pmtool import board, db
from tests.test_board import BoardTestCase, tdoc
from tests.test_cli import CLITestCase


class SquadCLITest(CLITestCase):
    def setUp(self):
        super().setUp()
        self.P = ("-p", "demo")

    def pm(self, *argv):
        return self.ok(*self.P, *argv)

    def pj(self, *argv):
        return self.j(*self.P, *argv)

    def fail(self, *argv):
        return self.pm_fail(*self.P, *argv)

    def two_squads(self):
        self.pm("squad", "add", "api", "--goal", "HTTP API",
                "--scope", "src/api/*", "src/shared")
        self.pm("squad", "add", "ui", "--scope", "src/ui/**",
                "--max-workers", "2", "--worker-model", "sonnet")

    def test_add_list_show(self):
        d = self.pj("squad", "add", "api", "--goal", "HTTP API",
                    "--scope", "src/api/*", "--scope", "src/shared")
        self.assertEqual((d["name"], d["goal"], d["scope"], d["status"],
                          d["max_workers"], d["worker_model"]),
                         ("api", "HTTP API", ["src/api/*", "src/shared"],
                          "idle", 3, "opus"))
        out = self.pm("squad", "add", "ui", "--max-workers", "2",
                      "--worker-model", "sonnet")
        self.assertIn("added squad ui", out)
        d = self.pj("squad", "list")
        self.assertEqual(d["project"], "demo")
        self.assertEqual([s["name"] for s in d["squads"]], ["api", "ui"])
        self.assertEqual(d["squads"][1]["max_workers"], 2)
        self.assertIn("api", self.pm("squad", "list"))

        self.pm("task", "add", "a", "A", "--squad", "api")
        d = self.pj("squad", "show", "api")
        self.assertEqual([t["slug"] for t in d["tasks"]], ["a"])
        self.assertEqual(d["rollup"]["ready"], ["a"])
        text = self.pm("squad", "show", "api")
        self.assertIn("scope: src/api/*, src/shared", text)
        self.assertIn("[P1] a", text)

    def test_add_errors(self):
        self.pm("squad", "add", "api")
        self.fail("squad", "add", "api")
        self.fail("squad", "add", "x", "--max-workers", "0")
        self.fail("squad", "add", "!!!")
        out, _ = self.pm_fail("--json", *self.P, "squad", "add", "api")
        self.assertIn("error", out)

    def test_list_show_missing(self):
        self.fail("squad", "list")
        self.pm("squad", "add", "api")
        self.assertEqual(self.pj("squad", "list")["squads"][0]["name"], "api")
        self.fail("squad", "show", "nope")

    def test_update(self):
        self.two_squads()
        d = self.pj("squad", "update", "api", "--status", "running",
                    "--lead-session", "s1", "--lead-pid", "42",
                    "--goal", "new", "--scope", "lib/*", "--max-workers", "4")
        self.assertEqual((d["status"], d["lead_session"], d["lead_pid"],
                          d["goal"], d["scope"], d["max_workers"]),
                         ("running", "s1", 42, "new", ["lib/*"], 4))
        d = self.pj("squad", "update", "api", "--clear-lead", "--scope")
        self.assertEqual((d["lead_session"], d["lead_pid"], d["scope"]),
                         (None, None, []))
        self.assertIn("updated squad api",
                      self.pm("squad", "update", "api", "--status", "stopped"))
        self.fail("squad", "update", "api")
        self.fail("squad", "update", "api", "--status", "bogus")
        self.fail("squad", "update", "nope", "--goal", "x")

    def test_remove(self):
        self.two_squads()
        self.pm("task", "add", "a", "A", "--squad", "api")
        _, err = self.fail("squad", "remove", "api")
        self.assertIn("open task", err)
        d = self.pj("squad", "remove", "api", "--force")
        self.assertEqual((d["removed"], d["unassigned"]), (True, ["a"]))
        self.assertIsNone(self.pj("task", "show", "a")["squad"])
        self.assertIn("removed squad ui", self.pm("squad", "remove", "ui"))
        self.fail("squad", "remove", "ui")

    def test_assign(self):
        self.two_squads()
        self.pm("task", "add", "a", "A")
        d = self.pj("squad", "assign", "a", "api")
        self.assertEqual(d["squad"], "api")
        self.assertIn("a -> ui", self.pm("squad", "assign", "a", "ui"))
        self.assertIn("a -> (supervisor)",
                      self.pm("squad", "assign", "a", "-"))
        self.assertIsNone(self.pj("task", "show", "a")["squad"])
        self.fail("squad", "assign", "a", "nope")
        self.fail("squad", "assign", "zz", "api")

    def test_which(self):
        self.two_squads()
        self.pm("squad", "add", "dup", "--scope", "src/ui/**")
        d = self.pj("squad", "which", "src/api/x.py")
        self.assertEqual((d["path"], d["squad"]), ("src/api/x.py", "api"))
        self.assertEqual(self.pm("squad", "which", "src/shared/u.py").strip(),
                         "api")
        d = self.pj("squad", "which", "README.md")
        self.assertIsNone(d["squad"])
        self.assertEqual(self.pm("squad", "which", "README.md").strip(),
                         "(supervisor)")
        _, err = self.fail("squad", "which", "src/ui/a.js")
        self.assertIn("dup", err)
        self.assertIn("ui", err)

    def test_which_absolute_path(self):
        repo = self.make_repo()
        self.ok("-p", "demo", "squad", "add", "api", "--scope", "src/api/*")
        d = self.j("-p", "demo", "--repo", repo, "squad", "which",
                   os.path.join(repo, "src", "api", "x.py"))
        self.assertEqual(d["squad"], "api")
        self.pm_fail("-p", "demo", "--repo", repo, "squad", "which",
                     os.path.join(self.tmp, "elsewhere"))

    def test_task_add_update_squad(self):
        self.two_squads()
        d = self.pj("task", "add", "a", "A", "--squad", "api")
        self.assertEqual(d["squad"], "api")
        self.assertIn("squad: api", self.pm("task", "list"))
        self.assertIn("squad: api", self.pm("task", "show", "a"))
        self.fail("task", "add", "b", "B", "--squad", "nope")
        d = self.pj("task", "update", "a", "--squad", "ui")
        self.assertEqual(d["squad"], "ui")
        d = self.pj("task", "update", "a", "--squad", "-")
        self.assertIsNone(d["squad"])
        self.fail("task", "update", "a", "--squad", "nope")

    def test_next_squad(self):
        self.two_squads()
        self.pm("task", "add", "a", "A", "--squad", "api")
        self.pm("task", "add", "b", "B", "--squad", "ui")
        self.pm("task", "add", "c", "C")

        def slugs(*extra):
            return [t["slug"] for t in self.pj("next", *extra)["tasks"]]
        self.assertEqual(slugs(), ["a", "b", "c"])
        self.assertEqual(slugs("--squad", "api"), ["a"])
        self.assertEqual(slugs("--squad", "ui"), ["b"])
        self.assertEqual(slugs("--squad", "-"), ["c"])
        self.assertEqual(self.pj("next", "--squad", "api")["squad"], "api")
        self.assertEqual(self.pj("next", "--squad", "-")["squad"], "")
        self.assertIsNone(self.pj("next")["squad"])
        self.assertIn("[P1] a", self.pm("next", "--squad", "api"))
        self.fail("next", "--squad", "nope")

    def test_status_squads(self):
        self.two_squads()
        self.pm("task", "add", "a", "A", "--squad", "api")
        self.pm("task", "add", "b", "B", "--squad", "ui", "--priority", "P0")
        self.pm("task", "add", "c", "C", "--owner", "you")
        self.pm("task", "add", "d", "D")
        self.pm("task", "move", "b", "review")
        self.pm("task", "move", "a", "in_progress")
        d = self.pj("status", "--squads")
        self.assertEqual(d["project"], "demo")
        names = [r["name"] for r in d["squads"]]
        # Needs-you first (ui, supervisor), then api.
        self.assertEqual(names, ["ui", "(supervisor)", "api"])
        api = d["squads"][2]
        self.assertEqual((api["in_progress"], api["needs_you"],
                          api["counts"]["in_progress"]), (["a"], 0, 1))
        self.assertEqual(d["squads"][1]["ready"], ["d"])
        text = self.pm("status", "--squads")
        lines = text.splitlines()
        self.assertEqual(lines[0], "demo squads (2):")
        self.assertTrue(lines[1].strip().startswith("ui [idle]:"))
        self.assertIn("needs you 1 (b)", lines[1])
        self.assertIn("in progress: a", lines[3])
        self.fail("status", "--squads", "--all")
        self.pm_fail("-p", "fresh", "status", "--squads")
        # Plain status is unchanged.
        self.assertIn("columns", self.pj("status"))


FUTURE = "2099-01-01T00:00:00Z"
OLD_TS = "2000-01-01T00:00:00Z"


class SquadSprintTest(BoardTestCase):
    """Squads and sprints together: filters, output, board sync."""

    def setUp(self):
        super().setUp()
        P = self.P
        self.ok(*P, "squad", "add", "api")
        self.ok(*P, "squad", "add", "ui")
        self.ok(*P, "sprint", "add", "S1")
        self.ok(*P, "sprint", "add", "S2")
        self.ok(*P, "sprint", "start", "S1")
        # a, b, c in S1 (the active sprint); d, e in S2; f unscheduled.
        self.ok(*P, "task", "add", "a", "A", "--squad", "api")
        self.ok(*P, "task", "add", "b", "B", "--squad", "ui")
        self.ok(*P, "task", "add", "c", "C")
        self.ok(*P, "task", "add", "d", "D", "--squad", "api",
                "--sprint", "S2")
        self.ok(*P, "task", "add", "e", "E", "--sprint", "S2")
        self.ok(*P, "task", "add", "f", "F", "--squad", "api", "--sprint", "")

    def test_task_has_both_and_fmt_shows_both(self):
        t = self.j(*self.P, "task", "show", "a")
        self.assertEqual((t["sprint"], t["squad"]), ("S1", "api"))
        out = self.ok(*self.P, "task", "add", "g", "G", "--squad", "ui")
        self.assertIn("sprint: S1; squad: ui", out)
        out = self.ok(*self.P, "task", "update", "g", "--sprint", "S2",
                      "--squad", "api")
        self.assertIn("sprint: S2; squad: api", out)
        self.assertIn("squad: api", self.ok(*self.P, "task", "list"))

    def test_ready_tasks_combines_filters(self):
        conn = self.conn()

        def slugs(**kw):
            return [t["slug"] for t in db.ready_tasks(conn, "demo", **kw)]
        self.assertEqual(slugs(), ["a", "b", "c"])
        self.assertEqual(slugs(squad="api"), ["a"])
        self.assertEqual(slugs(squad=""), ["c"])
        self.assertEqual(slugs(sprint="S2", squad="api"), ["d"])
        self.assertEqual(slugs(sprint="S2", squad=""), ["e"])
        self.assertEqual(slugs(sprint="*", squad="api"), ["a", "d", "f"])
        self.assertEqual(slugs(sprint="S2", squad="ui"), [])

    def test_next_sprint_and_squad(self):
        def slugs(*extra):
            return [t["slug"] for t in self.j(*self.P, "next",
                                              *extra)["tasks"]]
        self.assertEqual(slugs("--squad", "api"), ["a"])
        self.assertEqual(slugs("--sprint", "S2", "--squad", "api"), ["d"])
        self.assertEqual(slugs("--sprint", "all", "--squad", "api"),
                         ["a", "d", "f"])
        self.assertEqual(slugs("--sprint", "S2", "--squad", "-"), ["e"])
        d = self.j(*self.P, "next", "--sprint", "S2", "--squad", "api")
        self.assertEqual((d["sprint"]["name"], d["squad"]), ("S2", "api"))
        self.assertIn("S2:", self.ok(*self.P, "next", "--sprint", "S2",
                                     "--squad", "api"))
        self.pm_fail(*self.P, "next", "--sprint", "nope", "--squad", "api")
        self.pm_fail(*self.P, "next", "--sprint", "S2", "--squad", "nope")

    def test_status_squads_respects_sprint(self):
        def counts(*extra):
            d = self.j(*self.P, "status", "--squads", *extra)
            return {r["name"]: sum(r["counts"].values()) for r in d["squads"]}
        self.assertEqual(counts(), {"api": 1, "ui": 1, "(supervisor)": 1})
        self.assertEqual(counts("--sprint", "S2"),
                         {"api": 1, "ui": 0, "(supervisor)": 1})
        self.assertEqual(counts("--sprint", "all"),
                         {"api": 3, "ui": 1, "(supervisor)": 2})
        d = self.j(*self.P, "status", "--squads", "--sprint", "S2")
        self.assertEqual(d["sprint"]["name"], "S2")
        api = next(r for r in d["squads"] if r["name"] == "api")
        self.assertEqual(api["ready"], ["d"])
        self.assertIsNone(self.j(*self.P, "status", "--squads", "--sprint",
                                 "all")["sprint"])
        self.assertTrue(self.ok(*self.P, "status", "--squads").splitlines()[0]
                        .startswith("demo squads (2), S1"))
        self.pm_fail(*self.P, "status", "--squads", "--all")
        self.pm_fail(*self.P, "status", "--squads", "--all", "--sprint", "S2")
        self.pm_fail(*self.P, "status", "--squads", "--sprint", "nope")

    def test_board_export_has_squad(self):
        out = self.j(*self.P, "board", "export")
        by = {w["doc_id"]: w["data"] for w in self.writes(out)
              if w.get("collection") == "tasks"}
        self.assertEqual((by["demo--a"]["squad"], by["demo--a"]["sprint"]),
                         ("api", "S1"))
        self.assertEqual(by["demo--c"]["squad"], "")
        self.assertEqual(sorted(by["demo--a"]), sorted(board.TASK_DOC_FIELDS))
        # Round trip: the board it produced needs no writes.
        again = self.j(*self.P, "board", "export", "--board",
                       self.write(self.board_from_export(out)))
        self.assertEqual(again["counts"]["set"], 0)
        # No squads collection on the board yet.
        self.assertFalse(any(w.get("collection") == "squads"
                             for w in self.writes(out)))

    def test_board_import_squad_edits(self):
        f = self.write({"tasks": [
            tdoc("demo", "a", squad="ui", sprint="S1", updated=FUTURE),
            tdoc("demo", "b", squad="", sprint="S1", updated=FUTURE),
            tdoc("demo", "c", squad="Ghost", sprint="S1", updated=FUTURE),
            tdoc("demo", "d", squad="ui", sprint="S2", updated=OLD_TS),
            tdoc("demo", "new", squad="api", sprint="S2", updated=FUTURE),
            tdoc("demo", "new2", squad="Ghost", updated=FUTURE)]})
        out = self.j(*self.P, "board", "import", f)
        self.assertTrue(any("unknown squad 'Ghost'" in w
                            for w in out["warnings"]), out["warnings"])
        self.j(*self.P, "board", "import", f, "--apply")
        show = lambda s: self.j(*self.P, "task", "show", s)
        self.assertEqual(show("a")["squad"], "ui")       # board newer wins
        self.assertIsNone(show("b")["squad"])            # "" unassigns
        self.assertIsNone(show("c")["squad"])            # unknown ignored
        self.assertEqual(show("d")["squad"], "api")      # DB newer kept
        self.assertEqual((show("new")["squad"], show("new")["sprint"]),
                         ("api", "S2"))
        self.assertIsNone(show("new2")["squad"])
        # A board doc without a squad field changes nothing.
        doc = tdoc("demo", "a", status="review", sprint="S1", updated=FUTURE)
        del doc["data"]["squad"]
        out = self.j(*self.P, "board", "import", self.write({"tasks": [doc]}))
        self.assertEqual([list(c["fields"]) for c in out["changes"]],
                         [["status"]])
