"""The server refuses a goal result while tasks the assistant filed for the
request are still there, listed in the result or not (leftovers-s14,
leftovers-planner-mode item 3). Attribution: the assistant runs with
``PM_REQUEST=<project>:<id>`` and ``pm task add`` records ``source:
"request:<id>"`` in its task_add event."""
import json
import os
from unittest import mock

from pmtool import db, request_goal
from tests.test_request_assistant import CLICase

GOAL = {"title": "Offline mode", "outline": ["Cache data"]}


class GoalFilesNoTasks(CLICase):
    def conn(self):
        c = db.connect()
        self.addCleanup(c.close)
        return c

    def result(self, rid, data):
        return self.run_pm(*self.P, "request", "result", str(rid), "--data",
                           json.dumps(data))

    def as_assistant(self, rid, project="demo"):
        return mock.patch.dict(os.environ, {
            request_goal.ENV: request_goal.env_value(project, rid)})

    def test_a_task_filed_but_not_listed_is_refused(self):
        rid = self.add("offline", "--no-assistant")
        with self.as_assistant(rid):
            self.ok(*self.P, "task", "add", "cache", "Cache", "--label",
                    "from-user")
            code, out, err = self.result(rid, {"goal": GOAL})
        self.assertEqual(code, 2, out)
        self.assertIn("a goal result files no tasks, but you filed cache for "
                      "this request: drop it (pm task drop SLUG --yes) and "
                      "record the goal, or record it as tasks instead of a "
                      "goal", err)
        add = [e for e in db.list_events(self.conn(), "demo", limit=20)
               if e["kind"] == "task_add"][0]
        self.assertEqual(add["data"]["source"], "request:%d" % rid)
        # Dropped: the goal goes through.
        self.ok(*self.P, "task", "drop", "cache", "--yes")
        with self.as_assistant(rid):
            code, out, err = self.result(rid, {"goal": GOAL})
        self.assertEqual(code, 0, err)

    def test_other_tasks_do_not_count(self):
        rid = self.add("offline", "--no-assistant")
        other = self.add("other", "--no-assistant")
        # Another request's assistant, the PM, the user: none counts.
        with self.as_assistant(other):
            self.ok(*self.P, "task", "add", "theirs", "Theirs", "--label",
                    "from-user")
        with self.as_assistant(rid, project="elsewhere"):
            self.ok(*self.P, "task", "add", "pm-own", "PM's own", "--label",
                    "from-user")
        self.ok(*self.P, "task", "add", "plain", "Plain", "--label",
                "from-user")
        self.assertEqual(request_goal.filed_for(self.conn(), "demo", rid), [])
        with self.as_assistant(rid):
            code, out, err = self.result(rid, {"goal": GOAL})
        self.assertEqual(code, 0, err)

    def test_a_reused_task_id_does_not_count(self):
        rid = self.add("offline", "--no-assistant")
        with self.as_assistant(rid):
            self.ok(*self.P, "task", "add", "cache", "Cache")
        self.ok(*self.P, "task", "drop", "cache", "--yes")
        # SQLite may give the next task the dropped one's id.
        self.ok(*self.P, "task", "add", "later", "Later")
        self.assertEqual(request_goal.filed_for(self.conn(), "demo", rid), [])

    def test_the_spawned_assistant_gets_the_variable(self):
        # The fake records its environment's PM_DB; PM_REQUEST reaches the
        # pm calls it makes: its filed task carries the source.
        rid = self.add("Offline please [goalhidden]")
        v = self.settle("demo", rid)
        self.assertEqual((v["request"]["status"], v["tasks"]), ("new", []))
        self.assertEqual(v["goal"]["title"], "Offline mode for the board")
        adds = [e for e in db.list_events(self.conn(), "demo", limit=50)
                if e["kind"] == "task_add"
                and e["data"].get("slug") == "offline-cache-r%d" % rid]
        self.assertEqual([e["data"].get("source") for e in adds],
                         ["request:%d" % rid])

    def test_env_source(self):
        with self.as_assistant(4):
            self.assertEqual(request_goal.env_source("demo"), "request:4")
            self.assertIsNone(request_goal.env_source("other"))
        with mock.patch.dict(os.environ, {request_goal.ENV: "demo:x"}):
            self.assertIsNone(request_goal.env_source("demo"))
