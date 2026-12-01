"""QA of Sprint 14's CLI work (qa-s14-cli): planner mode for requests
(request-planner-mode, 24d7bd5, and leftovers-planner-mode in leftovers-s14,
ebb17f8) through its edge cases, ``pm sprint delete``, the README split
(readme-split-humans-agents, 5a08ea7), the CLI items of leftovers-s13
(92ddf3f: leftovers-cli-fixes-s12, python-39-planted-keys-test) and
leftovers-s14 (argparse-errors-echo-values), and the re-test of
qa-bug-status-counts-done-duplicates and burnup-duplicate-reopened-after-close
(board-fixes-s13, 7f4ccb3).

Every test runs the worktree's ``bin/pm`` in a subprocess against a
throwaway ``PM_DB``/``PM_HOME``/``HOME`` and git repo (the ``S10Case``
fixture); servers are ``pm serve --port 0`` on that DB, never the live board
or the real DB, ~/.servicepm/pm.db (the old ~/.claude/pm/pm.db is frozen;
the guards refuse both). tests/fake_assistant.py is ``claude`` where a request
needs the assistant; scripts/qa/s14_fake_goal.py is a QA fake that records
malformed results. Board JS (feed.js, requests.js) runs in Node on real API
data. Helpers: scripts/qa/s14_cli_lib.py.

Run from the repo root:
    python3 -m unittest discover -s tests/qa -t . -p 'test_cli_sprint14.py'

Report: docs/qa/sprint-14/cli.md. Bugs found here are expectedFailure tests
naming their slug.
"""

import json
import os
import re
import subprocess
import tempfile
import unittest

from scripts.qa.s14_cli_lib import GoalMixin, skill_commands
from tests.qa.test_cli_sprint9 import PM, ROOT, read
from tests.qa.test_cli_sprint10 import NODE
from tests.qa.test_cli_sprint11 import child_env
from tests.qa.test_cli_sprint13 import Base

SYS_PY = "/usr/bin/python3"
# An Anthropic-style key the masker knows (built here, never a real one).
KEY = "sk-ant-api03-" + "Qx7Lm2Vb9Tz4Rk8Wn3Hd6Jp1Fs5Gc0Ya" + "Ab3dEf"
KEY_TAIL = KEY[-20:]
RANDOM = "Zx9kQ2mPw7vLr4Tb"


def sub(d, *keys):
    """``d`` with only ``keys`` (main may add keys to these documents)."""
    return {k: d.get(k) for k in keys}


class Case(Base, GoalMixin):
    def status(self):
        return self.j("status")

    def goals(self):
        return {g["id"]: g for g in self.status()["goals_to_plan"]}

    def waiting(self):
        return {r["id"]: r for r in self.status()[
            "requests_waiting_on_pm"]["requests"]}

    def show(self, rid):
        return self.j("request", "show", str(rid))

    def active(self, name="Now"):
        self.pm("sprint", "add", name, "--goal", "current work")
        self.pm("sprint", "start", name)


# ============================================ request-planner-mode: main case

class PlannerMainCase(Case):
    """The done definition, step by step, with tests/fake_assistant.py."""

    def setUp(self):
        super().setUp()
        self.use_fake_assistant()
        self.active()

    def test_big_goal_to_planned_sprint_per_skill(self):
        rid = self.add_request("Make the board work offline [goal]", True)
        v = self.show(rid)
        # A goal result and no tasks.
        self.assertEqual((v["phase"], v["request"]["status"], v["label"]),
                         ("done", "new", "Handed to the PM to plan"))
        self.assertEqual((v["tasks"], v["request"]["task_slugs"]), ([], []))
        self.assertEqual(v["goal"]["title"], "Offline mode for the board")
        self.assertEqual([t for t in self.j("task", "list")["tasks"]], [])
        # pm status --json: waiting on the PM with the goal; goals_to_plan.
        w = self.waiting()
        self.assertEqual(list(w), [rid])
        self.assertEqual(w[rid]["reason"],
                         "goal to plan as a sprint, not acknowledged")
        self.assertEqual(w[rid]["goal"], v["goal"])
        g = self.goals()
        self.assertEqual(list(g), [rid])
        self.assertFalse(g[rid]["acknowledged"])
        for k in ("title", "outcome", "outline", "constraints"):
            self.assertEqual(g[rid][k], v["goal"][k])
        text = self.pm("status")
        self.assertIn("Requests waiting on the PM: #%d goal to plan" % rid,
                      text)
        self.assertIn("Goals to plan as a sprint: #%d Offline mode for the "
                      "board (pm request show N" % rid, text)
        self.assertIn("goal to plan as a sprint: Offline mode for the board",
                      self.pm("request", "list", "--waiting"))
        # SKILL.md step 1: ack. No longer waiting, still a goal to plan.
        self.pm("request", "ack", str(rid), "Planning this as a sprint.")
        self.assertEqual(self.waiting(), {})
        self.assertTrue(self.goals()[rid]["acknowledged"])
        self.assertIn("#%d Offline mode for the board (acknowledged)" % rid,
                      self.pm("status"))
        # Steps 2-5.
        self.pm("sprint", "add", "Offline", "--goal", v["goal"]["title"])
        self.file_tasks("Offline", ["cache-data", "queue-edits", "sync"],
                        rid=rid)
        self.pm("request", "reply", str(rid), "Planned as sprint Offline: 3 "
                "tasks, after Now.")
        text = self.pm("request", "close", str(rid), "--status", "planned",
                       "--sprint", "Offline")
        self.assertEqual(text.strip(), "closed request #%d as planned: sprint "
                         "Offline, cache-data, queue-edits, sync" % rid)
        # pm sprint list: the new planned sprint with its tasks; Now active.
        sp = {s["name"]: s for s in self.j("sprint", "list")["sprints"]}
        self.assertEqual(sp["Offline"]["status"], "planned")
        self.assertEqual(sp["Offline"]["goal"], "Offline mode for the board")
        self.assertEqual(sum(sp["Offline"]["counts"].values()), 3)
        self.assertEqual(sp["Now"]["status"], "active")
        self.assertRegex(self.pm("sprint", "list"),
                         r"Offline \(planned\): Offline mode for the board"
                         r"\s+3 task\(s\), 0 done")
        # pm request show N --json: plan.sprint and plan.task_slugs.
        v = self.show(rid)
        self.assertEqual(v["plan"]["sprint"], "Offline")
        self.assertEqual(v["plan"]["task_slugs"],
                         ["cache-data", "queue-edits", "sync"])
        self.assertEqual((v["plan"]["new_sprint"], v["plan"]["sprint_status"]),
                         (True, "planned"))
        self.assertEqual(v["request"]["task_slugs"], v["plan"]["task_slugs"])
        self.assertEqual((v["phase"], v["request"]["status"], v["label"]),
                         ("closed", "planned", "Planned as sprint Offline"))
        self.assertIsNone(v["pm_waiting"])
        self.assertEqual(self.goals(), {})
        self.assertIn("planned as sprint Offline (planned sprint, made for "
                      "this request): cache-data, queue-edits, sync",
                      self.pm("request", "show", str(rid)))
        # The board's request card data (/api/requests on our own server)
        # and the Inbox item: the sprint, its tasks, the sprint to open.
        self.serve()
        card = [r for r in self.api("GET", "/api/requests?project=demo")[
            "requests"] if r["id"] == rid][0]
        self.assertEqual(card["label"], "Planned as sprint Offline")
        self.assertEqual(card["plan"]["sprint"], "Offline")
        self.assertEqual([t["slug"] for t in card["plan"]["tasks"]],
                         ["cache-data", "queue-edits", "sync"])
        self.assertTrue(all(t["exists"] and t["sprint"] == "Offline"
                            for t in card["plan"]["tasks"]))
        item = self.inbox_item(rid)
        self.assertEqual(item["sprint"], "Offline")
        self.assertTrue(item["title"].startswith("Planned as a sprint: "),
                        item["title"])
        self.assertIn("planned as sprint Offline: 3 tasks", item["summary"])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_feed_one_row_for_hand_over_one_for_plan(self):
        rid = self.add_request("Make the board work offline [goal]", True)
        self.plan_like_skill(rid, "Offline", ["a1", "a2"])
        self.serve()
        said = [r[2] for r in self.request_rows(rid)]
        self.assertEqual(sum("handed to the PM to plan" in s for s in said),
                         1, said)
        self.assertEqual([s for s in said if "planned as sprint" in s],
                         ["Request %d planned as sprint Offline: 2 tasks"
                          % rid], said)
        self.assertFalse([s for s in said if "closed as" in s], said)

    def test_small_request_still_files_one_backlog_task(self):
        rid = self.add_request("Rename the Done lane", True)
        v = self.show(rid)
        self.assertEqual(v["request"]["status"], "planned")
        self.assertIsNone(v["goal"])
        self.assertIsNone(v["plan"])
        self.assertEqual(len(v["tasks"]), 1)
        t = self.j("task", "show", v["tasks"][0]["slug"])
        self.assertEqual((t["status"], t["sprint"]), ("backlog", "Now"))
        self.assertIn("from-user", t["labels"])
        self.assertEqual(self.goals(), {})
        self.assertEqual(self.waiting()[rid]["reason"],
                         "1 task filed, not acknowledged")
        self.assertNotIn("Goals to plan", self.pm("status"))
        # Closing it as planned without --sprint: no plan, as before.
        self.pm("request", "close", str(rid), "--status", "planned")
        self.assertIsNone(self.show(rid)["plan"])

    def test_goal_with_empty_outline(self):
        rid = self.add_request("Offline mode please [goalbare]", True)
        v = self.show(rid)
        self.assertEqual(v["goal"]["outline"], [])
        self.assertEqual(self.goals()[rid]["outline"], [])
        self.assertNotIn("outline:", self.pm("request", "show", str(rid)))
        self.plan_like_skill(rid, "Offline", ["one"])
        self.assertEqual(self.show(rid)["plan"]["task_slugs"], ["one"])

    def test_tasks_and_goal_together_refused_then_goal_alone(self):
        for marker in ("goalboth", "goalhidden"):
            with self.subTest(marker):
                rid = self.add_request("Offline [%s]" % marker, True)
                v = self.show(rid)
                self.assertEqual(v["label"], "Handed to the PM to plan")
                self.assertEqual(v["tasks"], [])
                self.assertIn(rid, self.goals())
                self.assertEqual(self.j("task", "list")["tasks"], [])


# ============================================== goal results: what is refused

class GoalResultValidation(Case):
    """``pm request result`` as the assistant calls it (no run), with every
    shape of goal, and masking of the goal's text."""

    REFUSED = [
        ({"goal": "Offline mode"}, "goal must be an object"),
        ({"goal": ["x"]}, "goal must be an object"),
        ({"goal": False}, "goal must be an object"),
        ({"goal": 0}, "goal must be an object"),
        ({"goal": []}, "goal must be an object"),
        ({"goal": {}}, "understood is missing"),
        ({"goal": None}, "understood is missing"),
        ({"goal": ""}, "understood is missing"),
        ({"goal": {"title": ""}}, "goal title is missing or empty"),
        ({"goal": {"title": " \t\n "}}, "goal title is missing or empty"),
        ({"goal": {"outcome": "no title"}}, "goal title is missing"),
        ({"goal": {"title": 5}}, "goal title must be a string"),
        ({"goal": {"title": "T" * 121}}, "longer than 120 characters"),
        ({"goal": {"title": "x", "outline": ["s"] * 16}},
         "goal outline: at most 15"),
        ({"goal": {"title": "x", "outline": [1]}},
         "goal outline must be a string"),
        ({"goal": {"title": "x", "outline": {"a": 1}}},
         "goal outline must be a list of strings"),
        ({"goal": {"title": "x", "outline": ["o" * 301]}},
         "longer than 300"),
        ({"goal": {"title": "x", "constraints": ["c"] * 11}},
         "goal constraints: at most 10"),
        ({"goal": {"title": "x", "outcome": "o" * 1001}},
         "goal outcome is longer than 1000"),
        ({"goal": {"title": "x", "steps": []}}, "unknown field(s) steps"),
        ({"goal": {"title": "x"}, "tasks": ["nope"]}, "no task 'nope'"),
    ]

    def test_refused_shapes_leave_the_request_as_it_was(self):
        for data, err in self.REFUSED:
            with self.subTest(data=json.dumps(data)[:80]):
                rid = self.add_request("probe")
                got = self.fails("request", "result", str(rid), "--data",
                                 json.dumps(data))
                self.assertIn(err, got)
                v = self.show(rid)
                self.assertIsNone(v["goal"])
                self.assertEqual(v["request"]["status"], "new")
                self.assertEqual([m for m in v["messages"]
                                  if m["kind"] == "result"], [])

    def test_accepted_shapes(self):
        cases = [
            ({"goal": {"title": "T" * 120}}, {"title": "T" * 120}),
            ({"goal": {"title": "a\n\tb   c"}}, {"title": "a b c"}),
            ({"goal": {"title": "x", "outline": "one"}}, {"outline": ["one"]}),
            ({"goal": {"title": "x", "outline": [""] * 20}}, {"outline": []}),
            ({"goal": {"title": "x", "outline": ["s"] * 15,
                       "constraints": ["c"] * 10}},
             {"outline": ["s"] * 15, "constraints": ["c"] * 10}),
            ({"goal": {"title": "x", "outline": None, "constraints": None,
                       "outcome": None}},
             {"outline": [], "constraints": [], "outcome": ""}),
            ({"goal": {"title": "x"}, "understood": ""},
             {"title": "x"}),
            ({"goal": {"title": "x"}, "tasks": []}, {"title": "x"}),
        ]
        for data, want in cases:
            with self.subTest(data=json.dumps(data)[:80]):
                rid = self.add_request("probe")
                out = self.j("request", "result", str(rid), "--data",
                             json.dumps(data))
                self.assertEqual(out["status"], "new")
                for k, val in want.items():
                    self.assertEqual(out["goal"][k], val)
                self.assertIn(rid, self.goals())
        # understood left out: made from the title.
        self.assertEqual(self.show(rid)["result"]["understood"],
                         "You want: x.")

    def test_goal_with_instructions_or_answer(self):
        # Defined, not refused: the goal wins (status new, waiting as a goal).
        rid = self.goal_request("g", instructions=["Pause the export work"],
                                answer="Here is a short answer")
        v = self.show(rid)
        self.assertEqual(v["label"], "Handed to the PM to plan")
        self.assertEqual(self.waiting()[rid]["reason"],
                         "goal to plan as a sprint, instruction for the PM, "
                         "not acknowledged")
        self.assertIn(rid, self.goals())
        self.assertIn("instruction: Pause the export work",
                      self.pm("request", "show", str(rid)))

    def test_very_long_title_in_status_and_list(self):
        title = "Make every part of the board work offline and sync " * 2
        title = title.strip()[:120]
        rid = self.goal_request("long", goal={"title": title})
        self.assertIn("#%d %s" % (rid, title), self.pm("status"))
        self.assertIn("goal to plan as a sprint: " + title,
                      self.pm("request", "list"))
        # The PM uses it as the sprint goal, as SKILL.md says.
        self.pm("sprint", "add", "Long", "--goal", title)
        self.assertEqual([s for s in self.j("sprint", "list")["sprints"]
                          if s["name"] == "Long"][0]["goal"], title)

    def test_key_in_goal_is_masked_everywhere(self):
        rid = self.goal_request("secret", goal={
            "title": "Rotate " + KEY, "outcome": "Outcome " + KEY,
            "outline": ["Step " + KEY], "constraints": ["Keep " + KEY]})
        self.serve()
        seen = {
            "request show --json": json.dumps(self.show(rid)),
            "request show": self.pm("request", "show", str(rid)),
            "request list": self.pm("request", "list"),
            "status --json": json.dumps(self.status()),
            "status": self.pm("status"),
            "log --json": self.pm("--json", "log"),
            "/api/requests": json.dumps(self.api(
                "GET", "/api/requests?project=demo")),
            "/api/events": json.dumps(self.api(
                "GET", "/api/events?project=demo&limit=200")),
            "/api/inbox": json.dumps(self.api(
                "GET", "/api/inbox?project=demo&limit=200")),
        }
        rows = self.sql("SELECT body FROM request_messages") + self.sql(
            "SELECT data FROM events")
        seen["db"] = json.dumps(rows)
        for where, text in seen.items():
            with self.subTest(where):
                self.assertNotIn(KEY_TAIL, text)
        self.assertIn("[masked]", seen["request show"])


# ===================================== the assistant records a malformed goal

class GoalFromAMalformedAssistant(Case):
    """scripts/qa/s14_fake_goal.py as claude: what a run that records a bad
    goal leaves for the PM."""

    def run_fake(self, result, fix=None, file_slug=None):
        self.use_goal_fake(result, fix, file_slug)
        return self.add_request("Big goal from a fake", True)

    def test_refused_results_end_failed_and_wait_on_the_pm(self):
        for result in ('{"goal": {"title": ""}}', "", "not json", "[]",
                       '{"goal": "a string"}',
                       '{"goal": {"title": "x", "outline": [1, 2]}}'):
            with self.subTest(result=result):
                rid = self.run_fake(result)
                v = self.show(rid)
                self.assertEqual((v["phase"], v["failure"]["reason"]),
                                 ("failed", "malformed"))
                self.assertIsNone(v["goal"])
                self.assertEqual(v["pm_waiting"]["reason"],
                                 "assistant failed (no usable answer)")
                self.assertTrue(v["can_retry"])
                self.assertNotIn(rid, self.goals())
                calls = [c for c in self.goal_fake_calls()
                         if c["args"][:2] == ["request", "result"]]
                self.assertTrue(calls and all(c["rc"] == 2 for c in calls))
                open(self.goal_log, "w").close()

    def test_nudged_run_records_the_goal(self):
        rid = self.run_fake("not json", fix={"goal": {"title": "Fixed"}})
        v = self.show(rid)
        self.assertEqual((v["phase"], v["label"]),
                         ("done", "Handed to the PM to plan"))
        self.assertEqual(self.goals()[rid]["title"], "Fixed")

    def test_task_filed_then_goal_refused_on_the_server(self):
        # leftovers-planner-mode item 3: the server checks no task was filed
        # for the request (not only the prompt rule).
        rid = self.run_fake('{"goal": {"title": "G"}}', file_slug="sneaky")
        calls = [c for c in self.goal_fake_calls()
                 if c["args"][:2] == ["request", "result"]]
        self.assertEqual(calls[0]["rc"], 2)
        self.assertIn("you filed sneaky for this request", calls[0]["err"])
        v = self.show(rid)
        self.assertIsNone(v["goal"])
        self.assertEqual(v["phase"], "failed")
        self.assertNotIn(rid, self.goals())
        # The stray task stays, labelled from-user, unlinked: the PM sees it
        # in from_user_unstarted (and the failed request waits on it).
        self.assertEqual([t["slug"] for t in self.status()[
            "from_user_unstarted"]], ["sneaky"])
        # The same check on a request with no run: a task filed by the
        # request's assistant (PM_REQUEST set) blocks the goal.
        rid2 = self.add_request("second")
        self.pm("task", "add", "hidden", "Hidden", "--label", "from-user",
                env={"PM_REQUEST": "demo:%d" % rid2})
        err = self.fails("request", "result", str(rid2), "--data",
                         json.dumps({"goal": {"title": "G2"}}))
        self.assertIn("you filed hidden for this request", err)
        self.pm("task", "drop", "hidden", "--yes")
        self.pm("request", "result", str(rid2), "--data",
                json.dumps({"goal": {"title": "G2"}}))
        self.assertIn(rid2, self.goals())


# ======================================================= pm request close

class GoalClose(Case):
    """``pm request close N --status planned --sprint NAME [--task ...]``."""

    def setUp(self):
        super().setUp()
        self.active()

    def unchanged(self, rid):
        v = self.show(rid)
        self.assertIsNone(v["plan"])
        self.assertEqual(v["request"]["status"], "new")
        self.assertIn(rid, self.goals())
        return v

    def test_unknown_closed_or_wrongly_used_sprint_refused(self):
        rid = self.goal_request()
        self.pm("sprint", "add", "Done one")
        self.pm("task", "add", "x", "X", "--sprint", "Done one")
        err = self.fails("request", "close", str(rid), "--status", "planned",
                         "--sprint", "Nope")
        self.assertIn("no sprint 'Nope'", err)
        self.assertIn("pm sprint add 'Nope'", err)
        self.unchanged(rid)
        err = self.fails("request", "close", str(rid), "--status", "declined",
                         "--sprint", "Done one")
        self.assertIn("--sprint goes with --status planned", err)
        err = self.fails("request", "close", str(rid), "--status", "answered",
                         "--sprint", "Done one")
        self.assertIn("--sprint goes with --status planned", err)
        self.unchanged(rid)
        # A closed sprint.
        self.pm("sprint", "close", "Now")
        self.pm("sprint", "start", "Done one")
        self.pm("sprint", "close", "Done one", "--carry-to", "")
        err = self.fails("request", "close", str(rid), "--status", "planned",
                         "--sprint", "Done one")
        self.assertIn("is closed", err)
        self.unchanged(rid)
        # An empty or blank name.
        for name in ("", "   "):
            self.fails("request", "close", str(rid), "--status", "planned",
                       "--sprint", name)
        self.unchanged(rid)
        self.assertEqual([m for m in self.show(rid)["messages"]
                          if m["kind"] == "plan"], [])

    def test_links_only_tasks_filed_since_the_request(self):
        self.pm("sprint", "add", "Next", "--goal", "planned before")
        self.pm("task", "add", "older", "Older", "--sprint", "Next")
        rid = self.goal_request()
        self.file_tasks("Next", ["n1", "n2"], rid=rid)
        self.pm("task", "add", "elsewhere", "Elsewhere", "--sprint", "Now")
        # Since fixes-s14 (5696e5a) only tasks tied to the request (pm task
        # add --request N) are its own: one filed after it is not.
        self.pm("task", "add", "later", "Later", "--sprint", "Next")
        out = self.j("request", "close", str(rid), "--status", "planned",
                     "--sprint", "Next")
        self.assertEqual(out["plan"]["task_slugs"], ["n1", "n2"])
        self.assertFalse(out["plan"]["new_sprint"])
        self.assertIn("(planned sprint, existing)",
                      self.pm("request", "show", str(rid)))

    def test_task_option(self):
        rid = self.goal_request()
        self.pm("sprint", "add", "G")
        self.file_tasks("G", ["g1", "g2", "g3"])
        self.pm("task", "add", "other", "Other", "--sprint", "Now")
        # A task in another sprint, or unknown: refused, nothing recorded.
        err = self.fails("request", "close", str(rid), "--status", "planned",
                         "--sprint", "G", "--task", "other")
        self.assertIn("task 'other' is in Now, not G", err)
        self.fails("request", "close", str(rid), "--status", "planned",
                   "--sprint", "G", "--task", "nope")
        self.unchanged(rid)
        # Named ones (repeated once), in the order given.
        out = self.j("request", "close", str(rid), "--status", "planned",
                     "--sprint", "G", "--task", "g3", "--task", "g1",
                     "--task", "g3")
        self.assertEqual(out["plan"]["task_slugs"], ["g3", "g1"])
        self.assertEqual(out["request"]["task_slugs"], ["g3", "g1"])
        # A task filed before the request is accepted when named.
        rid2 = self.goal_request("second")
        out = self.j("request", "close", str(rid2), "--status", "planned",
                     "--sprint", "G", "--task", "g2")
        self.assertEqual(out["plan"]["task_slugs"], ["g2"])

    def test_into_the_active_sprint(self):
        # SKILL.md: only when the user said it's urgent; the CLI allows it.
        rid = self.goal_request()
        self.file_tasks("Now", ["urgent-1"], rid=rid)
        out = self.j("request", "close", str(rid), "--status", "planned",
                     "--sprint", "Now")
        self.assertEqual(out["plan"]["sprint_status"], "active")
        self.assertEqual(out["plan"]["task_slugs"], ["urgent-1"])
        self.assertIn("(active sprint, existing)",
                      self.pm("request", "show", str(rid)))

    # Found here: a goal "planned" into a sprint with none of its tasks was
    # accepted, shown as planned with "no tasks", and left goals_to_plan.
    # qa-bug-goal-close-sprint-no-tasks (P2): fixed in fixes-s14 (8e5e84c,
    # merged d9ba4f0); qa-s15-tidy removed the expectedFailure marker.
    def test_sprint_with_no_tasks_for_the_request(self):
        rid = self.goal_request()
        self.pm("sprint", "add", "Empty", "--goal", "nothing yet")
        code, out, err = self.run_pm("request", "close", str(rid),
                                     "--status", "planned", "--sprint",
                                     "Empty")
        v = self.show(rid)
        # Expected: refused (or at least a warning), the goal still to plan.
        self.assertTrue(code != 0 or "warning" in (out + err).lower(),
                        out + err)
        self.assertIn(rid, self.goals())
        self.assertNotEqual(v["plan"] and v["plan"]["task_slugs"], [])

    def test_sprint_with_no_tasks_is_refused(self):
        # Was test_sprint_with_no_tasks_is_accepted_today (pinned the bug);
        # since 8e5e84c the close is refused and says how to tie the tasks.
        rid = self.goal_request()
        self.pm("sprint", "add", "Empty")
        self.pm("task", "add", "untied", "Untied", "--sprint", "Empty")
        err = self.fails("request", "close", str(rid), "--status", "planned",
                         "--sprint", "Empty")
        self.assertIn("no task in sprint Empty is tied to request #%d" % rid,
                      err)
        self.assertIn("--request %d" % rid, err)
        self.unchanged(rid)
        self.assertEqual([m for m in self.show(rid)["messages"]
                          if m["kind"] == "plan"], [])

    def test_closing_twice(self):
        rid = self.goal_request()
        self.pm("sprint", "add", "A")
        self.file_tasks("A", ["a1"], rid=rid)
        self.pm("request", "close", str(rid), "--status", "planned",
                "--sprint", "A")
        # Same sprint again: same plan, one more plan message.
        out = self.j("request", "close", str(rid), "--status", "planned",
                     "--sprint", "A")
        self.assertEqual(out["plan"]["task_slugs"], ["a1"])
        self.assertEqual(out["request"]["task_slugs"], ["a1"])
        # Re-planned into another sprint: the latest plan wins; the
        # request's task_slugs keep both.
        self.pm("sprint", "add", "B")
        self.file_tasks("B", ["b1"], rid=rid)
        out = self.j("request", "close", str(rid), "--status", "planned",
                     "--sprint", "B")
        self.assertEqual((out["plan"]["sprint"], out["plan"]["task_slugs"]),
                         ("B", ["b1"]))
        self.assertEqual(out["request"]["task_slugs"], ["a1", "b1"])
        self.assertEqual(out["label"], "Planned as sprint B")
        self.assertEqual(len([m for m in out["messages"]
                              if m["kind"] == "plan"]), 3)
        # Plain close after the plan: the plan stays.
        out = self.j("request", "close", str(rid), "--status", "planned")
        self.assertEqual(out["plan"]["sprint"], "B")

    def test_declined_before_and_after_planning(self):
        a = self.goal_request("a")
        self.pm("request", "reply", str(a), "Not now: out of scope.")
        self.pm("request", "close", str(a), "--status", "declined")
        v = self.show(a)
        self.assertEqual((v["phase"], v["label"]), ("closed", "Declined"))
        self.assertNotIn(a, self.goals())
        self.assertNotIn(a, self.waiting())
        b = self.goal_request("b")
        self.pm("sprint", "add", "B")
        self.file_tasks("B", ["b1"], rid=b)
        self.pm("request", "close", str(b), "--status", "planned",
                "--sprint", "B")
        self.pm("request", "close", str(b), "--status", "declined")
        v = self.show(b)
        self.assertEqual((v["request"]["status"], v["label"]),
                         ("declined", "Declined"))
        self.assertNotIn(b, self.goals())
        # The tasks stay in the sprint (close changes no task).
        self.assertEqual(self.j("task", "show", "b1")["sprint"], "B")

    def test_old_requests_without_goal_still_load(self):
        rid = self.add_request("plain")
        self.pm("request", "result", str(rid), "--data", json.dumps(
            {"understood": "u", "answer": "a"}))
        v = self.show(rid)
        self.assertIsNone(v["goal"])
        self.assertIsNone(v["plan"])
        # --sprint on an ordinary (non-goal) request: recorded as a plan.
        self.pm("sprint", "add", "S")
        self.file_tasks("S", ["s1"], rid=rid)
        out = self.j("request", "close", str(rid), "--status", "planned",
                     "--sprint", "S")
        self.assertEqual(out["plan"]["task_slugs"], ["s1"])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_no_assistant_goal_result_feed_row(self):
        # leftovers-cli-fixes-s12 item 2 with a goal: pm request result on
        # a request no assistant works on is not worded as a close.
        rid = self.goal_request()
        self.serve()
        said = [r[2] for r in self.request_rows(rid)]
        self.assertFalse([s for s in said if "closed" in s], said)
        self.assertEqual(sum("handed to the PM to plan" in s for s in said),
                         1, said)


# ======================================================= Undo of a goal

class GoalUndo(Case):
    """The board's Undo (on our own server) before and after the plan."""

    def setUp(self):
        super().setUp()
        self.active()

    def test_withdraw_before_the_pm_said_anything(self):
        rid = self.goal_request()
        self.serve()
        out = self.undo(rid)
        self.assertEqual(out["undo"]["withdrawn"], "Goal: A big goal")
        v = out["view"]
        self.assertEqual((v["request"]["status"], v["label"]),
                         ("declined", "Withdrawn"))
        self.assertIsNone(v["pm_waiting"])
        self.assertFalse(v["can_undo"])
        self.assertNotIn(rid, self.goals())
        self.assertNotIn(rid, self.waiting())

    # Found here: a goal withdrawn before the PM said anything reads "The PM
    # sees it on its next check too. Ask something else if you need more."
    # (the answer text; request_goal.WITHDRAWN_NEXT is only used once the PM
    # replied) though nothing waits on the PM; the Activity feed says "You
    # undid the tasks of request N" and "Request N closed" for a goal with
    # no tasks. qa-bug-goal-withdraw-wording (P2): fixed in fixes-s14
    # (7a79123, merged d9ba4f0); qa-s15-tidy removed the marker.
    @unittest.skipUnless(NODE, "node is not installed")
    def test_withdraw_wording(self):
        rid = self.goal_request()
        self.serve()
        v = self.undo(rid)["view"]
        self.assertIn("withdrew", v["next"])
        said = [r[2] for r in self.request_rows(rid)]
        self.assertFalse([s for s in said if "undid the tasks" in s], said)

    def test_withdraw_after_the_pm_acknowledged(self):
        rid = self.goal_request()
        self.pm("request", "ack", str(rid), "Planning this as a sprint.")
        self.serve()
        v = self.undo(rid)["view"]
        self.assertEqual(v["label"], "Withdrawn")
        self.assertEqual(v["request"]["status"], "new")
        self.assertEqual(v["pm_waiting"]["reason"],
                         "the user withdrew the goal, not acknowledged")
        self.assertIn("withdrew", v["next"])
        self.assertNotIn(rid, self.goals())
        self.assertEqual(self.waiting()[rid]["reason"],
                         "the user withdrew the goal, not acknowledged")
        # SKILL.md step 6: reply and close as declined.
        self.pm("request", "reply", str(rid), "Dropped, as you asked.")
        self.pm("request", "close", str(rid), "--status", "declined")
        self.assertNotIn(rid, self.waiting())
        self.assertEqual(self.show(rid)["label"], "Withdrawn")

    def test_undo_after_plan_deletes_the_empty_sprint_made_for_it(self):
        rid = self.goal_request()
        self.plan_like_skill(rid, "Offline", ["o1", "o2"])
        n_events = len(self.events())
        self.serve()
        out = self.undo(rid)
        self.assertEqual(sorted(x["slug"] for x in out["undo"]["removed"]),
                         ["o1", "o2"])
        self.assertEqual(out["undo"]["sprint_deleted"], "Offline")
        self.assertNotIn("Offline", [s["name"] for s in self.j(
            "sprint", "list")["sprints"]])
        v = self.show(rid)
        self.assertEqual((v["request"]["status"], v["label"]),
                         ("new", "You undid the plan"))
        self.assertEqual(v["plan"]["sprint_status"], None)
        self.assertIn("(sprint deleted, made for this request)",
                      self.pm("request", "show", str(rid)))
        self.assertEqual(self.waiting()[rid]["reason"],
                         "the user undid filed tasks, not acknowledged")
        dels = self.events("sprint_delete")
        self.assertEqual([e["data"]["sprint"] for e in dels], ["Offline"])
        self.assertEqual(dels[0]["data"]["plans"], [rid])
        self.assertGreater(len(self.events()), n_events)
        # The PM closes it as declined (SKILL.md step 6).
        self.pm("request", "close", str(rid), "--status", "declined")
        self.assertNotIn(rid, self.waiting())

    def test_undo_after_plan_into_an_existing_sprint_keeps_it(self):
        self.pm("sprint", "add", "Next")
        rid = self.goal_request()
        self.plan_like_skill(rid, "Next", ["n1"], False)
        self.serve()
        out = self.undo(rid)
        self.assertNotIn("sprint_deleted", out["undo"])
        self.assertIn("Next", [s["name"] for s in self.j(
            "sprint", "list")["sprints"]])

    def test_undo_keeps_a_task_already_started(self):
        rid = self.goal_request()
        self.plan_like_skill(rid, "Offline", ["o1", "o2"])
        self.pm("task", "move", "o1", "in_progress")
        self.serve()
        out = self.undo(rid)
        self.assertEqual([x["slug"] for x in out["undo"]["kept"]], ["o1"])
        self.assertNotIn("sprint_deleted", out["undo"])
        self.assertEqual(self.j("task", "show", "o1")["sprint"], "Offline")

    # Found here: the plan's default tasks were every task filed in the
    # sprint since the request, so a second goal planned into the same
    # sprint took the first goal's tasks too, and Undo on the second dropped
    # them. qa-bug-goal-plan-takes-other-requests-tasks (P1): fixed in
    # fixes-s14 (5696e5a, merged d9ba4f0: a plan links only the tasks filed
    # with --request N); qa-s15-tidy removed the marker.
    def test_two_goals_in_one_sprint(self):
        a, b = self.goal_request("a"), self.goal_request("b")
        self.pm("sprint", "add", "X", "--goal", "both goals")
        self.file_tasks("X", ["a1", "a2"], rid=a)
        self.pm("request", "close", str(a), "--status", "planned",
                "--sprint", "X")
        self.file_tasks("X", ["b1"], rid=b)
        out = self.j("request", "close", str(b), "--status", "planned",
                     "--sprint", "X")
        self.serve()
        removed = [x["slug"] for x in self.undo(b)["undo"]["removed"]]
        left = sorted(t["slug"] for t in self.j("task", "list")["tasks"])
        self.assertEqual(left, ["a1", "a2"], "undo of #%d dropped %s"
                         % (b, removed))
        self.assertEqual(out["plan"]["task_slugs"], ["b1"])

    def test_two_goals_in_one_sprint_today(self):
        # Pinned the bug above (b's plan took a1 too); since 5696e5a each
        # plan takes only its own tied tasks (updated by qa-s15-tidy).
        a, b = self.goal_request("a"), self.goal_request("b")
        self.pm("sprint", "add", "X")
        self.file_tasks("X", ["a1"], rid=a)
        self.pm("request", "close", str(a), "--status", "planned",
                "--sprint", "X")
        self.file_tasks("X", ["b1"], rid=b)
        out = self.j("request", "close", str(b), "--status", "planned",
                     "--sprint", "X")
        self.assertEqual(out["plan"]["task_slugs"], ["b1"])
        # With --task the PM can name a task not tied to the request.
        c = self.goal_request("c")
        self.file_tasks("X", ["c1"])
        out = self.j("request", "close", str(c), "--status", "planned",
                     "--sprint", "X", "--task", "c1")
        self.assertEqual(out["plan"]["task_slugs"], ["c1"])


# ======================================================= pm sprint delete

class SprintDelete(Case):
    def setUp(self):
        super().setUp()
        self.pm("milestone", "add", "M")

    def names(self):
        return [s["name"] for s in self.j("sprint", "list")["sprints"]]

    def planned_empty(self, rid, sprint="G"):
        """Request ``rid`` planned into ``sprint``, left empty and planned.
        Since fixes-s14 (8e5e84c) a plan needs a task tied to the request,
        so file one with --request, close, then move it out (qa-s15-tidy;
        these tests used to close into the empty sprint directly)."""
        self.pm("sprint", "add", sprint)
        self.pm("task", "add", "tied", "Tied", "--sprint", sprint,
                "--request", str(rid))
        self.pm("request", "close", str(rid), "--status", "planned",
                "--sprint", sprint)
        self.pm("task", "update", "tied", "--sprint", "")

    def test_empty_planned_sprint_text_and_json(self):
        self.pm("sprint", "add", "E", "--goal", "an empty one")
        self.assertEqual(self.pm("sprint", "delete", "E").strip(),
                         "deleted sprint E")
        self.pm("sprint", "add", "E2", "--goal", "g2")
        out = self.j("sprint", "delete", "  E2 ")
        self.assertEqual(sub(out, "sprint", "goal", "plans"),
                         {"sprint": "E2", "goal": "g2", "plans": []})
        self.assertEqual(self.names(), [])
        ev = self.events("sprint_delete")
        self.assertEqual([sub(e["data"], "sprint", "goal", "position",
                              "plans") for e in ev], [
            {"sprint": "E", "goal": "an empty one", "position": 1,
             "plans": []},
            # E2 took position 1 again once E was gone.
            {"sprint": "E2", "goal": "g2", "position": 1, "plans": []}])
        # Its earlier events stay (history is kept), the log shows the delete.
        adds = [e for e in self.events("sprint_add")
                if e["data"].get("sprint") == "E"]
        self.assertEqual(len(adds), 1)
        self.assertIn("sprint_delete", self.pm("log"))
        # The name can be used again, as a new sprint.
        self.pm("sprint", "add", "E")
        self.assertEqual(self.names(), ["E"])

    def test_in_a_milestone(self):
        self.pm("sprint", "add", "InM", "--milestone", "M")
        self.pm("sprint", "add", "Kept", "--milestone", "M")
        self.pm("sprint", "delete", "InM")
        m = self.j("milestone", "show", "M")
        self.assertEqual([s["name"] for s in m["sprints"]], ["Kept"])
        self.assertIn("Kept", self.pm("milestone", "show", "M"))

    def test_refused(self):
        self.pm("sprint", "add", "C")
        self.pm("sprint", "start", "C")
        self.pm("sprint", "close", "C")
        self.pm("sprint", "add", "A")
        self.pm("sprint", "start", "A")
        self.pm("sprint", "add", "T")
        self.pm("task", "add", "t1", "T1", "--sprint", "T")
        self.pm("sprint", "add", "Arch")
        self.pm("task", "add", "old", "Old", "--sprint", "Arch")
        self.pm("task", "move", "old", "done")
        # Done long ago: archived (archive.py reads the status events).
        self.sql("UPDATE events SET ts = '2020-01-01T00:00:00Z' WHERE "
                 "task_id = 'demo--old'")
        self.sql("UPDATE tasks SET updated = '2020-01-01T00:00:00Z' WHERE "
                 "slug = 'old'")
        self.assertEqual(self.j("status", "--sprint", "Arch")["archived"], 1)
        self.pm("sprint", "add", "Up")
        self.pm("sprint", "update", "Up", "--health", "on-track", "--text",
                "fine")
        cases = {
            "C": "it is closed; only a planned sprint can be deleted",
            "A": "it is active; only a planned sprint can be deleted",
            "T": "it has 1 task (archived ones count); move them out first",
            "Arch": "it has 1 task (archived ones count)",
            "Up": "it has 1 sprint update",
            "Nope": "no sprint 'Nope' in project 'demo'",
            "": "no sprint '' in project 'demo'",
            "t": "no sprint 't'",
        }
        before = self.names()
        for name, err in cases.items():
            with self.subTest(name=name):
                self.assertIn(err, self.fails("sprint", "delete", name))
        self.assertEqual(self.names(), before)
        self.assertEqual(self.events("sprint_delete"), [])
        # Tasks moved out: then it goes, and the task keeps its events.
        self.pm("task", "update", "t1", "--sprint", "")
        self.pm("sprint", "delete", "T")
        self.assertEqual(self.j("task", "show", "t1")["sprint"], None)
        self.assertTrue(self.j("task", "show", "t1")["events"])

    def test_a_sprint_a_goal_was_planned_into(self):
        rid = self.goal_request()
        self.planned_empty(rid)  # empty, still planned
        err = self.fails("sprint", "delete", "G")
        self.assertIn("request #%d was planned into it; use --force" % rid,
                      err)
        self.assertIn("G", self.names())
        out = self.j("sprint", "delete", "G", "--force")
        self.assertEqual(out["plans"], [rid])
        v = self.show(rid)
        self.assertEqual((v["plan"]["sprint"], v["plan"]["sprint_status"]),
                         ("G", None))
        self.assertIn("(sprint deleted, made for this request)",
                      self.pm("request", "show", str(rid)))
        # A new sprint with the old name: the plan names it again.
        self.pm("sprint", "add", "G")
        self.assertEqual(self.show(rid)["plan"]["sprint_status"], "planned")

    def test_force_text(self):
        rid = self.goal_request()
        self.planned_empty(rid)
        self.assertEqual(self.pm("sprint", "delete", "G", "--force").strip(),
                         "deleted sprint G (the plan of request #%d now shows "
                         "it as deleted)" % rid)

    def test_api_route_statuses(self):
        self.pm("sprint", "add", "E")
        self.pm("sprint", "add", "T")
        self.pm("task", "add", "t1", "T1", "--sprint", "T")
        rid = self.goal_request()
        self.planned_empty(rid)
        self.serve()
        self.assertEqual(self.http("DELETE", "/api/sprints/demo/Nope")[0], 404)
        self.assertEqual(self.http("DELETE", "/api/sprints/demo/T")[0], 400)
        self.assertEqual(self.http("DELETE", "/api/sprints/demo/G")[0], 409)
        self.assertEqual(self.http("DELETE", "/api/sprints/demo/E",
                                   token=False)[0], 403)
        self.assertEqual(sub(self.api("DELETE", "/api/sprints/demo/E"),
                             "sprint", "goal", "plans"),
                         {"sprint": "E", "goal": "", "plans": []})
        self.assertEqual(self.api("DELETE", "/api/sprints/demo/G?force=1")[
            "plans"], [rid])


# ============================================ readme-split-humans-agents

def gh_anchor(heading):
    s = heading.strip().lower()
    s = re.sub(r"[^\w\- ]", "", s)
    return s.replace(" ", "-")


class ReadmeSplit(unittest.TestCase):
    def test_readme_for_people(self):
        text = read("README.md")
        lines = text.splitlines()
        # The product's own budget (tests/test_readme.py MAX_README_LINES,
        # 200 since the split, dc8b475); QA's tighter 150 was passed by the
        # paste-into-your-agent block (f3d70fa: 136 -> 151 lines), then pm
        # update, the design note and pm serve --lan (159 at 73c66b0;
        # qa-s19-tidy).
        self.assertLessEqual(len(lines), 200, len(lines))
        tables = [ln for ln in lines if re.match(r"\s*\|.*\|\s*$", ln)]
        self.assertEqual(tables, [])
        top = "\n".join(lines[:10])
        self.assertIn("(README_AGENTS.md)", top)
        self.assertTrue(os.path.exists(os.path.join(ROOT, "README_AGENTS.md")))
        for h in ("## Features", "## Install", "## Quick start"):
            self.assertIn(h, text)
        # Planner mode: the README says what it is.
        self.assertIn("Planner mode", text)

    def test_links_into_readme_agents_resolve(self):
        heads = {gh_anchor(h) for h in re.findall(
            r"^#+ (.+)$", read("README_AGENTS.md"), re.M)}
        links = re.findall(r"README_AGENTS\.md#([\w-]+)", read("README.md"))
        self.assertTrue(links)
        self.assertEqual([x for x in links if x not in heads], [])
        for path in re.findall(r"\]\(([^)#:]+)[)#]", read("README.md")):
            with self.subTest(path=path):
                self.assertTrue(os.path.exists(os.path.join(ROOT, path)), path)

    def test_every_skill_table_command_in_readme_agents(self):
        agents = read("README_AGENTS.md")
        cmds = skill_commands()
        self.assertGreater(len(cmds), 40)
        missing = [c for c in cmds if "`" + c not in agents]
        self.assertEqual(missing, [])

    def test_planner_mode_commands_in_readme_agents(self):
        # Named in SKILL.md's prose (Plan a goal request), not its table.
        agents = read("README_AGENTS.md")
        for c in ("pm request close", "pm request ack", "pm request reply",
                  "pm request show", "pm request list", "pm sprint delete",
                  "pm request result"):
            with self.subTest(c):
                self.assertIn("`" + c, agents)
        self.assertIn("goals_to_plan", agents)
        self.assertIn("--sprint", agents[agents.index("`pm request close"):][
            :600])


# ===================================== leftovers-cli-fixes-s12 / leftovers-s13

class LeftoversCli(Case):
    def closed_with_duplicate(self, reopen):
        self.pm("sprint", "add", "S1")
        self.pm("sprint", "add", "S2")
        self.pm("sprint", "start", "S1")
        for s in ("login", "logout", "other"):
            self.pm("task", "add", s, s.title())
        self.pm("task", "move", "login", "done")
        self.pm("task", "move", "logout", "done")
        self.pm("task", "move", "other", "in_progress")
        self.pm("sprint", "close", "S1", "--carry-to", "S2")
        self.pm("project", "set", "--qa")
        self.pm("task", "relate", "logout", "duplicate", "login")
        if reopen:
            self.pm("task", "move", "logout", "backlog")
        return self.j("qa", "plan", "S1")["delivered"]

    def test_qa_delivered_leaves_out_a_done_duplicate(self):
        # Item 1: qa.py's delivered list skips only a done duplicate.
        self.assertEqual(self.closed_with_duplicate(False), ["login"])

    def test_qa_delivered_lists_a_reopened_duplicate(self):
        self.assertEqual(sorted(self.closed_with_duplicate(True)),
                         ["login", "logout"])

    def test_settings_milestones_comment_lists_move(self):
        # Item 3.
        src = read("pmtool", "static", "settings-milestones.js")
        self.assertIn("[/<id>[/close|/reopen|/move]]", src[:2000])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_result_without_assistant_not_a_close(self):
        # Item 2: tasks, answer and goal results via --no-assistant.
        rid = self.add_request("faster export")
        self.pm("task", "add", "fx", "Faster export", "--label", "from-user")
        self.pm("request", "result", str(rid), "--data", json.dumps(
            {"understood": "u", "tasks": ["fx"]}))
        rid2 = self.add_request("question")
        self.pm("request", "result", str(rid2), "--data", json.dumps(
            {"understood": "u", "answer": "42"}))
        self.serve()
        for r, want in ((rid, "Result filed for request %d: 1 task" % rid),
                        (rid2, "Result filed for request %d" % rid2)):
            said = [x[2] for x in self.request_rows(r)]
            self.assertIn(want, said)
            self.assertFalse([s for s in said if "closed" in s], said)


class ArgparseValuesMasked(Case):
    """argparse-errors-echo-values (leftovers-s14), beyond the product's own
    cases, with this Python and the system one."""

    CASES = [
        (["task", "add", "b", "B", "--detial", RANDOM], "--detial [masked]"),
        (["task", "add", "b", "B", "extra", RANDOM], "extra [masked]"),
        (["task", "add", "b", "B", KEY], "unrecognized arguments: [masked]"),
        ([KEY], "invalid choice: '[masked]'"),
        (["request", "close", "1", "--status", RANDOM],
         "invalid choice: '[masked]'"),
        (["squad", "add", "api", "--lead-sesion=" + RANDOM],
         "--lead-sesion=[masked]"),
        (["sprint", "delete", "x", "--forse", RANDOM], "--forse [masked]"),
        (["comment", "add", "a", "--author", "worker", RANDOM, RANDOM + "2"],
         "unrecognized arguments: [masked]"),
    ]

    def check(self, run):
        for argv, want in self.CASES:
            for j in ([], ["--json"]):
                with self.subTest(argv=argv[:3], json=bool(j)):
                    code, out, err = run(j + argv)
                    self.assertEqual(code, 2, out + err)
                    self.assertIn(want, out + err)
                    self.assertNotIn(RANDOM, out + err)
                    self.assertNotIn(KEY_TAIL, out + err)

    def test_this_python(self):
        self.check(lambda argv: self.run_pm(*argv))

    @unittest.skipUnless(os.path.exists(SYS_PY), "no /usr/bin/python3")
    def test_system_python(self):
        def run(argv):
            p = subprocess.run([SYS_PY, PM] + argv, cwd=self.repo,
                               env=self.env, capture_output=True, text=True,
                               timeout=120)
            return p.returncode, p.stdout, p.stderr
        self.check(run)

    # Since mask-gaps-s14 (746bbe3, pmtool/usage_mask.py) every value after
    # an unknown flag was masked, ordinary words too ("--statsu [masked]",
    # --sprint "Sprint 15"): qa-bug-usage-error-masks-ordinary-values,
    # fixed in fix-s15-masking (an ordinary value stays); marker removed.
    def test_ordinary_values_stay(self):
        err = self.fails("task", "list", "--statsu", "backlog")
        self.assertIn("--statsu backlog", err)


@unittest.skipUnless(os.path.exists(SYS_PY), "no /usr/bin/python3")
class Python39(Case):
    """python-39-planted-keys-test: the product test, and today's CLI work,
    under macOS's /usr/bin/python3."""

    def pm39(self, *argv, rc=0):
        p = subprocess.run([SYS_PY, PM] + [str(a) for a in argv],
                           cwd=self.repo, env=self.env, capture_output=True,
                           text=True, timeout=300)
        self.assertEqual(p.returncode, rc, "%s: %s%s" % (argv, p.stdout,
                                                         p.stderr))
        return p.stdout

    def test_version_is_older_than_3_12(self):
        out = subprocess.run([SYS_PY, "-c", "import sys; print(sys.version_"
                              "info[:2])"], capture_output=True, text=True)
        self.assertRegex(out.stdout, r"\(3, (9|10|11)\)")

    def test_planted_keys_test_passes(self):
        tmp = tempfile.mkdtemp(dir=self.tmp)
        env = child_env(tmp)
        env.pop("PM_BROWSER_TESTS", None)
        env["PYTHONPATH"] = os.pathsep.join([os.path.join(ROOT, "tests"),
                                             ROOT])
        p = subprocess.run(
            [SYS_PY, "-m", "unittest", "-v",
             "test_text_mask.TestAgentPaths.test_planted_keys_are_found_"
             "nowhere", "test_leftovers_s13.Python39",
             "test_leftovers_s13.CommentAddWithAuthorFirst",
             "test_usage_mask"],
            cwd=os.path.join(ROOT, "tests"), env=env, capture_output=True,
            text=True, timeout=900)
        self.assertEqual(p.returncode, 0, p.stderr[-3000:])
        self.assertRegex(p.stderr, r"\nOK")

    def test_cli_work_of_this_sprint(self):
        self.pm39("task", "add", "a", "A")
        c = json.loads(self.pm39("--json", "comment", "add", "a", "--author",
                                 "worker", "Found it"))
        self.assertEqual((c["author"], c["body"]), ("worker", "Found it"))
        rid = json.loads(self.pm39("--json", "request", "add", "big",
                                   "--no-assistant"))["request"]["id"]
        self.pm39("request", "result", str(rid), "--data",
                  json.dumps({"goal": {"title": "G"}}))
        self.assertIn("Goals to plan as a sprint: #%d G" % rid,
                      self.pm39("status"))
        self.pm39("sprint", "add", "P", "--goal", "G")
        self.pm39("task", "add", "p1", "P1", "--sprint", "P", "--label",
                  "from-user", "--request", str(rid))
        self.assertIn("sprint P, p1", self.pm39(
            "request", "close", str(rid), "--status", "planned", "--sprint",
            "P"))
        self.pm39("sprint", "add", "Gone")
        self.assertIn("deleted sprint Gone", self.pm39("sprint", "delete",
                                                       "Gone"))


# ============================ re-test: duplicates in pm status and burn-up

class RetestDuplicateCounts(Case):
    def test_status_head_line_singular_all_and_closed_sprint(self):
        self.pm("sprint", "add", "S1")
        self.pm("sprint", "add", "S2")
        self.pm("sprint", "start", "S1")
        for s in "abc":
            self.pm("task", "add", s, s.upper())
        self.pm("task", "move", "a", "done")
        self.pm("task", "relate", "b", "duplicate", "a")
        # Since status-duplicate-count-and-repeats (e3a54f5c, merge
        # e89c378a) pm status leaves a done duplicate out of total and done,
        # as every other count, and its head line says "1 done, 1 duplicate
        # left out" (singular). Before: done 2 and "2 done (1 closed as
        # duplicate)". Updated by qa-tests-pin-old-status-and-review-rules.
        head = [ln for ln in self.pm("status").splitlines()
                if ln.startswith("demo:")][0]
        self.assertRegex(head, r"\b1 done\b", head)
        self.assertRegex(head, r"\b1 duplicate left out\b", head)
        self.assertNotIn("duplicates", head)  # singular
        d = self.j("status")
        self.assertEqual((d["counts"]["done"], d["duplicates"]), (1, 1))
        self.assertEqual(d["total"], 2)  # a, c; b left out
        al = self.j("status", "--all")
        self.assertEqual(al["duplicates"], 1)
        self.assertIn("1 duplicate left out", self.pm("status", "--all"))
        self.pm("sprint", "close", "S1", "--carry-to", "S2")
        d = self.j("status", "--sprint", "S1")
        self.assertEqual((d["counts"]["done"], d["duplicates"]), (1, 1))
        # The reference names pm status in the one counting rule (the
        # sentence moved from README_AGENTS' own text to
        # reference/project-and-tasks.md, from which README_AGENTS is built).
        ref = read("reference/project-and-tasks.md")
        self.assertRegex(ref, r"`pm status` \(also `--all` and `--squads`\)"
                              r"[^\n]*leaves out only a duplicate that is "
                              r"done")

    def test_burnup_of_a_close_with_a_reopened_duplicate(self):
        # burnup-duplicate-reopened-after-close by its own steps.
        self.pm("sprint", "add", "S1")
        self.pm("sprint", "add", "S2")
        self.pm("sprint", "start", "S1")
        for s in "acefgh":
            self.pm("task", "add", s, s.upper())
        self.pm("task", "move", "a", "done")
        self.pm("task", "relate", "g", "duplicate", "a")
        retro = self.j("sprint", "close", "S1", "--carry-to", "S2")
        self.assertEqual((retro["done"], retro["duplicates"]), (["a"], ["g"]))
        self.serve()
        burn = self.api("GET", "/api/x/burnup?project=demo&sprint=S1")
        self.assertEqual((burn["totals"]["scope"], burn["totals"]["completed"]),
                         (5, 1))
        self.pm("task", "move", "g", "backlog")
        burn = self.api("GET", "/api/x/burnup?project=demo&sprint=S1")
        self.assertEqual(burn["totals"]["completed"], len(retro["done"]))
        self.assertEqual(burn["totals"]["scope"], 6)
        # The last point of the series is the close's.
        pts = burn.get("series") or burn.get("points") or []
        if pts:
            last = pts[-1]
            self.assertEqual(last.get("completed", 1), 1, last)


if __name__ == "__main__":
    unittest.main()
