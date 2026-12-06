"""Sprint 20 archive and sprint-close checks through public commands."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "qa"))
import s19_cli_lib as qa  # noqa: E402


class Sprint20ArchiveAcrossClients(unittest.TestCase):
    def test_archive_from_cli_and_restore_from_board_keeps_history(self):
        world = qa.World(prefix="qa-s20-archive-")
        self.addCleanup(world.cleanup)
        world.setup(more=("reports",))
        world.user("task", "add", "weekly-report", "Send the weekly report",
                   "--squad", "reports")
        run = world.uj("run", "start", "weekly-report")
        world.user("run", "finish", "weekly-report", "--outcome", "ok", "--no-move")
        world.user("task", "move", "weekly-report", "done")
        world.user("squad", "say", "reports", "Report was sent on Friday.")
        world.serve()

        collection = "/api/squads?project=demo"
        detail = "/api/squads/demo/reports"
        runs = "/api/runs/demo?slugs=weekly-report"
        history = self.get(world, runs)["runs"]["weekly-report"]
        self.assertEqual([(r["run"], r["outcome"]) for r in history], [(run["run"], "ok")])

        preview = self.get(world, detail + "/archive")
        self.assertFalse(preview["archived"])
        self.assertEqual(preview["open"], [])
        self.assertFalse(self.get(world, detail)["squad"]["archived"])

        world.user("squad", "archive", "reports")
        for command in (("squad", "list"), ("squad", "ps"), ("status", "--squads")):
            with self.subTest(command=command):
                self.assertNotRegex(world.user(*command), r"\breports\b")
                self.assertRegex(world.user(*command, "--archived"), r"\breports\b")
        rows = self.get(world, collection)
        self.assertEqual(rows["archived"], {"count": 1, "shown": False, "names": ["reports"]})
        self.assertNotIn("reports", [row["name"] for row in rows["squads"]])
        rows = self.get(world, collection + "&archived=1")
        self.assertTrue(next(row for row in rows["squads"] if row["name"] == "reports")["archived"])
        self.assertTrue(self.get(world, detail)["squad"]["archived"])
        tasks = self.get(world, "/api/tasks?project=demo&squad=reports")
        self.assertEqual([task["slug"] for task in tasks["tasks"]], ["weekly-report"])
        self.assertEqual(self.get(world, runs)["runs"]["weekly-report"], history)
        messages = self.get(world, detail + "/messages")["messages"]
        self.assertEqual([message["body"] for message in messages], ["Report was sent on Friday."])
        code, out, _ = world.as_("user", "--json", "squad", "say", "reports",
                                 "Attempt to change archived history", rc=2)
        self.assertEqual(code, 2)
        self.assertIn("pm squad restore reports", out)

        status, restored = world.api("POST", detail + "/restore", {})
        self.assertEqual(status, 200, restored)
        self.assertFalse(restored["squad"]["archived"])
        self.assertIn("reports", [row["name"] for row in world.uj("squad", "list")["squads"]])
        self.assertEqual(self.get(world, detail + "/messages")["total"], 1)
        self.assertEqual(world.task("weekly-report")["status"], "done")

    def get(self, world, path):
        status, body = world.api("GET", path)
        self.assertEqual(status, 200, body)
        return body


class Sprint20SprintCloseWithoutAnalyst(unittest.TestCase):
    def test_sprint_close_with_qa_enabled_leaves_analyst_off(self):
        world = qa.World(prefix="qa-s20-close-")
        self.addCleanup(world.cleanup)
        world.setup()
        world.user("project", "set", "--qa")
        world.user("prefs", "set", "insights.auto", "true")
        world.user("sprint", "add", "Archive release", "--goal", "Keep finished reports readable")
        world.user("sprint", "start", "Archive release")

        retro = world.uj("sprint", "close")

        self.assertEqual(retro["insights"], {"off": "PM_INSIGHTS_AUTO=0"})
        self.assertEqual(world.uj("sprint", "show", "Archive release")["status"], "closed")
        self.assertFalse(Path(world.record).exists(), "the fake analyst was invoked")
