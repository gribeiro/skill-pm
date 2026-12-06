"""QA of Sprint 12's CLI and backend tasks (qa-s12-cli): milestones, the
Insights API, sprint updates, board-leftovers-5 (and its seven sub-tasks),
board-leftovers-6, qa-fixes-s11-a's Inbox wording fix and the write-token
change seen from the CLI.

Every test runs the worktree's ``bin/pm`` in a subprocess against a
throwaway ``PM_DB``/``PM_HOME``/``HOME`` and throwaway git repos (the
``S9Case`` / ``S10Case`` fixtures); nothing touches the real database
(~/.servicepm/pm.db; the old ~/.claude/pm/pm.db is frozen, and the guards
refuse both), the real HOME or the live board on port 8765 (servers
are ``pm serve --port 0`` or ``pm serve --ensure --port 0`` under the temp
``PM_HOME``; merges that should not see a server pass ``--no-serve``).
Board JS (sprint.js, feed.js) runs in Node on real API data. Product test
modules run in child processes with temp ``PM_DB``/``PM_HOME``/``HOME``.

Run from the repo root:
    python3 -m unittest discover -s tests/qa -t . -p 'test_cli_sprint12.py'

Report: docs/qa/sprint-12/cli.md (one row per task; each class below names
the slug it verifies).
"""

import json
import os
import re
import shutil
import statistics
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from tests.qa.test_cli_sprint9 import ROOT, ServerMixin, proc_guard, read
from tests.qa.test_cli_sprint10 import NODE, PY, S10Case, write_exe
from tests.qa.test_cli_sprint11 import (FakeAssistantMixin, run_feed,
                                        run_product_tests)

TOKEN_META_RE = re.compile(r'<meta name="pm-write-token" content="([^"]+)">')


class ApiMixin(ServerMixin):
    """ServerMixin plus raw requests (headers back, any token)."""

    def raw(self, method, path, body=None, token="page"):
        """``(status, headers, parsed body)``. ``token``: "page" (the real
        one), None (no header) or a string to send as is."""
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base_url + path, data=data,
                                     method=method)
        req.add_header("Origin", self.base_url)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if token == "page":
            token = self.page_token() if method != "GET" else None
        if token is not None:
            req.add_header("X-PM-Token", token)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw, status, headers = r.read(), r.status, dict(r.headers)
        except urllib.error.HTTPError as e:
            with e:
                raw, status, headers = e.read(), e.code, dict(e.headers)
        try:
            doc = json.loads(raw) if raw else None
        except ValueError:
            doc = raw.decode("utf-8", "replace")
        return status, headers, doc

    def page(self, path):
        with urllib.request.urlopen(self.base_url + path, timeout=30) as r:
            return r.status, r.read().decode("utf-8")

    def err(self, method, path, body=None, status=400, field=None):
        code, _, doc = self.raw(method, path, body)
        self.assertEqual(code, status, "%s %s -> %s %r" % (method, path, code,
                                                          doc))
        self.assertIsInstance(doc.get("error"), str, doc)
        if field is not None:
            self.assertEqual(doc.get("field"), field, doc)
        return doc


# ============================================================ sprint-milestones

class SprintMilestonesCli(S10Case):
    """pm milestone add/list/show/update/close/reopen/remove/move, pm sprint
    add/set --milestone, pm sprint list/show and pm status, text and JSON."""

    def setUp(self):
        super().setUp()
        self.init_project()

    def test_add_list_show_and_errors(self):
        self.assertEqual(self.pm("milestone", "add", "Launch", "--goal",
                                 "Ship v1", "--target", "2099-12-15").strip(),
                         "added milestone Launch (target 2099-12-15)")
        m = self.j("milestone", "add", "Polish")
        for k in ("id", "project", "name", "goal", "target", "status",
                  "position", "created", "updated", "closed"):
            self.assertIn(k, m)
        self.assertEqual((m["name"], m["status"], m["target"], m["position"]),
                         ("Polish", "open", None, 2))
        self.assertIn("already exists", self.fails("milestone", "add",
                                                   "Launch"))
        self.assertIn("clashes with existing milestone 'Launch'",
                      self.fails("milestone", "add", "launch"))
        self.assertIn("reserved", self.fails("milestone", "add", "-"))
        self.assertIn("YYYY-MM-DD", self.fails("milestone", "add", "Bad",
                                               "--target", "2026-02-30"))
        self.assertIn("YYYY-MM-DD", self.fails("milestone", "add", "Bad",
                                               "--target", "tomorrow"))
        self.assertIn("no milestone 'Nope'", self.fails("milestone", "show",
                                                        "Nope"))
        rows = self.j("milestone", "list")["milestones"]
        self.assertEqual([r["name"] for r in rows], ["Launch", "Polish"])
        for k in ("sprints", "sprint_counts", "tasks", "ratio", "days_left",
                  "overdue"):
            self.assertIn(k, rows[0])
        self.assertFalse(rows[0]["overdue"])
        text = self.pm("milestone", "list")
        self.assertRegex(text, r"Launch \(open\): 0 of 0 sprints closed, 0 of "
                               r"0 tasks done; target 2099-12-15, in \d+ days")
        self.assertIn("Polish (open)", text)
        self.assertIn("no sprints yet (pm sprint add NAME --milestone Launch)",
                      self.pm("milestone", "show", "Launch"))

    def test_sprints_progress_status_and_duplicates(self):
        self.pm("milestone", "add", "Launch", "--target", "2020-01-01")
        self.assertEqual(self.pm("sprint", "add", "Sprint 1", "--milestone",
                                 "Launch").strip(),
                         "added Sprint 1 (planned) in milestone Launch")
        s2 = self.j("sprint", "add", "Sprint 2", "--milestone", "launch")
        self.assertEqual(s2["milestone"], "Launch")  # case-insensitive
        s3 = self.j("sprint", "add", "Sprint 3")
        self.assertIsNone(s3["milestone"])
        self.assertIn("no milestone 'Nope'", self.fails(
            "sprint", "add", "Sprint 4", "--milestone", "Nope"))
        # The sprint was not added when the milestone is unknown.
        self.assertNotIn("Sprint 4", [s["name"] for s in self.j(
            "sprint", "list")["sprints"]])
        for slug, sprint in (("a", "Sprint 1"), ("b", "Sprint 1"),
                             ("c", "Sprint 2"), ("d", "Sprint 1"),
                             ("z", "Sprint 3")):
            self.pm("task", "add", slug, slug.upper(), "--sprint", sprint)
        self.pm("task", "move", "a", "done")
        self.pm("task", "relate", "d", "duplicate", "a")
        p = self.j("milestone", "show", "Launch")
        self.assertEqual(p["tasks"], {"done": 1, "total": 3, "duplicates": 1})
        self.assertEqual(p["sprint_counts"], {"closed": 0, "total": 2})
        self.assertEqual(p["sprints"], [
            {"name": "Sprint 1", "status": "planned", "done": 1, "total": 2},
            {"name": "Sprint 2", "status": "planned", "done": 0, "total": 1}])
        self.assertEqual(p["ratio"], 0.3333)
        self.assertTrue(p["overdue"])
        self.assertLess(p["days_left"], 0)
        text = self.pm("milestone", "show", "Launch")
        self.assertRegex(text.splitlines()[0],
                         r"^Launch \(open\): 0 of 2 sprints closed, 1 of 3 "
                         r"tasks done \(33%\); target 2020-01-01, \d+ days "
                         r"overdue$")
        self.assertIn("  Sprint 1 (planned): 1 of 2 done", text)
        self.assertIn("closed as duplicates (not counted): 1", text)
        # pm stats counts the milestone's tasks the same way.
        st = self.j("stats", "--sprint", "all")
        groups = {g["name"]: g for g in st["sprints"]}
        self.assertEqual(groups["Sprint 1"]["done"] + groups["Sprint 2"][
            "done"], p["tasks"]["done"])
        self.assertEqual(groups["Sprint 1"]["total"] + groups["Sprint 2"][
            "total"], p["tasks"]["total"])
        # pm sprint list groups by milestone.
        lst = self.pm("sprint", "list")
        self.assertRegex(lst, r"(?s)^Milestone Launch \(open\).*\n  Sprint 1 "
                              r".*\n  Sprint 2 .*\nNo milestone:\n  Sprint 3")
        d = self.j("sprint", "list")
        self.assertEqual({s["name"]: s["milestone"] for s in d["sprints"]},
                         {"Sprint 1": "Launch", "Sprint 2": "Launch",
                          "Sprint 3": None})
        self.assertEqual([m["name"] for m in d["milestones"]], ["Launch"])
        # No active sprint: pm status has milestone null.
        self.assertIsNone(self.j("status")["milestone"])
        self.pm("sprint", "start", "Sprint 1")
        st = self.j("status")
        self.assertEqual(st["milestone"]["name"], "Launch")
        self.assertEqual(st["milestone"]["tasks"], p["tasks"])
        lines = self.pm("status").splitlines()
        self.assertEqual(lines[0], "Sprint 1 (active)")
        self.assertTrue(lines[1].startswith("Milestone Launch (open): 0 of 2 "
                                            "sprints closed, 1 of 3 tasks "
                                            "done (33%)"), lines[1])
        show = self.pm("sprint", "show", "Sprint 1").splitlines()
        self.assertTrue(show[1].startswith("  milestone: Launch (open)"),
                        show)
        self.assertEqual(self.j("sprint", "show", "Sprint 1")["milestone"],
                         "Launch")
        self.assertIsNone(self.j("sprint", "show", "Sprint 3")["milestone"])
        # A sprint in no milestone: pm status milestone null, no line.
        self.pm("sprint", "close", "Sprint 1", "--carry-to", "Sprint 3")
        self.pm("sprint", "start", "Sprint 3")
        self.assertIsNone(self.j("status")["milestone"])
        self.assertNotIn("Milestone", self.pm("status"))

    def test_sprint_set(self):
        self.pm("milestone", "add", "A")
        self.pm("milestone", "add", "B")
        self.pm("sprint", "add", "S1")
        self.assertEqual(self.pm("sprint", "set", "S1", "--milestone",
                                 "A").strip(), "S1 is in milestone A")
        out = self.j("sprint", "set", "S1", "--milestone", "B")
        self.assertEqual(out["milestone"], "B")
        self.assertEqual(self.pm("sprint", "set", "S1", "--milestone",
                                 "-").strip(), "S1 is in no milestone")
        self.assertIsNone(self.j("sprint", "show", "S1")["milestone"])
        self.assertIn("nothing to change", self.fails("sprint", "set", "S1"))
        self.assertIn("no sprint 'Nope'", self.fails("sprint", "set", "Nope",
                                                     "--milestone", "A"))
        self.assertIn("no milestone 'Nope'", self.fails(
            "sprint", "set", "S1", "--milestone", "Nope"))
        # One event per change; no event when nothing changes.
        self.pm("sprint", "set", "S1", "--milestone", "A")
        self.pm("sprint", "set", "S1", "--milestone", "A")
        evs = [e for e in self.events() if e["kind"] == "sprint_milestone"]
        self.assertEqual([(e["data"]["milestone"], e["data"]["from"])
                          for e in evs],
                         [("A", None), ("B", "A"), (None, "B"), ("A", None)])

    def test_update(self):
        self.pm("milestone", "add", "Launch", "--target", "2099-01-01")
        self.pm("milestone", "add", "Other")
        self.assertIn("nothing to change", self.fails("milestone", "update",
                                                      "Launch"))
        self.assertEqual(self.pm("milestone", "update", "Launch", "--name",
                                 "Launch v1", "--target", "-").strip(),
                         "updated milestone Launch v1: name, target")
        out = self.j("milestone", "update", "Launch v1", "--goal", "Ship it")
        self.assertEqual((out["changed"], out["goal"], out["target"]),
                         (["goal"], "Ship it", None))
        self.assertEqual(self.pm("milestone", "update", "Launch v1", "--goal",
                                 "Ship it").strip(),
                         "milestone Launch v1: nothing changed")
        self.assertIn("already exists", self.fails(
            "milestone", "update", "Launch v1", "--name", "Other"))
        self.assertIn("YYYY-MM-DD", self.fails(
            "milestone", "update", "Launch v1", "--target", "2099-13-01"))
        self.assertIn("no milestone", self.fails("milestone", "update",
                                                 "Launch", "--goal", "x"))
        ev = [e for e in self.events() if e["kind"] == "milestone_update"]
        self.assertEqual(ev[0]["data"]["from"], "Launch")
        self.assertEqual(len(ev), 2)  # the no-op wrote nothing

    def test_close_refused_while_a_sprint_is_open_then_force(self):
        self.pm("milestone", "add", "Launch")
        self.pm("sprint", "add", "S1", "--milestone", "Launch")
        self.pm("sprint", "add", "S2", "--milestone", "Launch")
        self.pm("task", "add", "a", "A", "--sprint", "S1")
        self.pm("task", "move", "a", "done")
        err = self.fails("milestone", "close", "Launch")
        self.assertEqual(err, "milestone 'Launch' still has 2 open sprints "
                              "(S1, S2); close them first, or pass --force")
        self.assertEqual(self.j("milestone", "show", "Launch")["status"],
                         "open")
        self.pm("sprint", "start", "S1")
        self.pm("sprint", "close", "S1")
        self.assertIn("1 open sprint (S2); close it first", self.fails(
            "milestone", "close", "Launch"))
        out = self.j("milestone", "close", "Launch", "--force")
        self.assertEqual(out["status"], "closed")
        self.assertTrue(out["closed"])
        ev = [e for e in self.events() if e["kind"] == "milestone_close"][-1]
        self.assertEqual(ev["data"], {"milestone": "Launch", "forced": True,
                                      "open_sprints": ["S2"]})
        self.assertIn("already closed", self.fails("milestone", "close",
                                                   "Launch", "--force"))
        # A closed milestone takes no new sprint; listed after open ones.
        self.assertIn("is closed; reopen it first", self.fails(
            "sprint", "add", "S3", "--milestone", "Launch"))
        self.pm("sprint", "add", "S3")
        self.assertIn("is closed; reopen it first", self.fails(
            "sprint", "set", "S3", "--milestone", "Launch"))
        self.pm("milestone", "add", "Later")
        self.assertEqual([m["name"] for m in self.j("milestone", "list")[
            "milestones"]], ["Later", "Launch"])
        self.assertEqual([m["name"] for m in self.j("milestone", "list",
                                                    "--open")["milestones"]],
                         ["Later"])
        self.assertIn("closed: ", self.pm("milestone", "show", "Launch"))
        self.assertEqual(self.pm("milestone", "reopen", "Launch").strip(),
                         "reopened milestone Launch")
        self.assertIn("already open", self.fails("milestone", "reopen",
                                                 "Launch"))
        # Closing with every sprint closed needs no --force.
        self.pm("sprint", "set", "S2", "--milestone", "-")
        self.assertTrue(self.pm("milestone", "close", "Launch").startswith(
            "closed milestone Launch (closed): 1 of 1 sprint closed"))

    def test_remove_and_move(self):
        for n in ("A", "B", "C"):
            self.pm("milestone", "add", n)
        self.pm("sprint", "add", "S1", "--milestone", "B")
        self.assertEqual(self.pm("milestone", "move", "C", "--top").strip(),
                         "moved milestone C to the top; order: C, A, B")
        self.assertEqual(self.pm("milestone", "move", "C", "--top").strip(),
                         "milestone C: already there")
        out = self.j("milestone", "move", "A", "--after", "B")
        self.assertEqual((out["moved"], out["milestones"]),
                         (True, ["C", "B", "A"]))
        out = self.j("milestone", "move", "A", "--before", "C")
        self.assertEqual(out["milestones"], ["A", "C", "B"])
        self.j("milestone", "move", "A", "--bottom")
        self.assertEqual([m["name"] for m in self.j("milestone", "list")[
            "milestones"]], ["C", "B", "A"])
        self.assertIn("next to itself", self.fails("milestone", "move", "A",
                                                   "--before", "A"))
        self.assertIn("no milestone 'Z'", self.fails("milestone", "move", "A",
                                                     "--before", "Z"))
        code, _, err = self.run_pm("milestone", "move", "A")
        self.assertEqual(code, 2)
        self.assertIn("one of the arguments --before --after --top --bottom",
                      err)
        moves = [e["data"] for e in self.events()
                 if e["kind"] == "milestone_move"]
        self.assertEqual(len(moves), 4)  # "already there" wrote nothing
        self.assertEqual(moves[0], {"milestone": "C", "top": True,
                                    "position": 1})
        # Open milestones stay first: a closed one moved to the top doesn't
        # lead the list.
        self.pm("milestone", "close", "C")
        self.pm("milestone", "move", "C", "--top")
        self.assertEqual([m["name"] for m in self.j("milestone", "list")[
            "milestones"]], ["B", "A", "C"])
        out = self.pm("milestone", "remove", "B").strip()
        self.assertEqual(out, "removed milestone B; S1 now in no milestone")
        self.assertIsNone(self.j("sprint", "show", "S1")["milestone"])
        self.assertIn("no milestone 'B'", self.fails("milestone", "remove",
                                                     "B"))


class SprintMilestonesApi(S10Case, ApiMixin):
    """The /api routes that serve milestones, against the CLI's view."""

    def setUp(self):
        super().setUp()
        self.init_project()
        self.pm("milestone", "add", "Launch", "--goal", "Ship")
        self.pm("sprint", "add", "S1", "--milestone", "Launch")
        self.pm("sprint", "add", "S2")
        self.pm("task", "add", "a", "A", "--sprint", "S1")
        self.serve()

    def test_get_equals_the_cli(self):
        api = self.api("GET", "/api/milestones/demo")
        self.assertEqual(api, self.j("milestone", "list"))
        self.err("GET", "/api/milestones/nope", status=404)

    def test_writes_need_the_page_token(self):
        for method, path, body in (
                ("POST", "/api/milestones/demo", {"name": "X"}),
                ("POST", "/api/milestones/demo/1", {"goal": "x"}),
                ("POST", "/api/milestones/demo/1/close", {"force": True}),
                ("POST", "/api/milestones/demo/1/move", {"top": True}),
                ("POST", "/api/sprint-milestone/demo",
                 {"sprint": "S2", "milestone": "Launch"})):
            code, headers, doc = self.raw(method, path, body, token=None)
            self.assertEqual(code, 403, (path, doc))
            self.assertEqual(headers.get("X-PM-Token-Refused"), "missing")
            code, headers, doc = self.raw(method, path, body,
                                          token="not-the-token")
            self.assertEqual(code, 403, (path, doc))
            self.assertEqual(headers.get("X-PM-Token-Refused"), "wrong")
            self.assertNotIn("not-the-token", json.dumps(doc))
        # Nothing was written.
        self.assertEqual([m["name"] for m in self.j("milestone", "list")[
            "milestones"]], ["Launch"])
        self.assertEqual(self.j("milestone", "show", "Launch")["goal"],
                         "Ship")

    def test_add_update_and_errors(self):
        code, _, m = self.raw("POST", "/api/milestones/demo",
                              {"name": "Polish", "target": "2099-02-01"})
        self.assertEqual(code, 201, m)
        self.assertEqual((m["name"], m["target"], m["tasks"]["total"]),
                         ("Polish", "2099-02-01", 0))
        self.assertEqual(self.j("milestone", "show", "Polish")["target"],
                         "2099-02-01")
        self.err("POST", "/api/milestones/demo", {"name": ""}, field="name")
        self.err("POST", "/api/milestones/demo", {"name": "Polish"},
                 field="name")
        self.err("POST", "/api/milestones/demo", {"name": "Q",
                                                  "target": "2099-02-30"},
                 field="target")
        self.err("POST", "/api/milestones/demo", {"name": "Q", "x": 1})
        self.err("POST", "/api/milestones/demo", {"name": 3}, field="name")
        self.err("POST", "/api/milestones/nope", {"name": "Q"}, status=404)
        mid = m["id"]
        out = self.api("POST", "/api/milestones/demo/%d" % mid,
                       {"name": "Polish 2", "target": ""})
        self.assertEqual((out["name"], out["target"], out["changed"]),
                         ("Polish 2", None, ["name", "target"]))
        self.err("POST", "/api/milestones/demo/%d" % mid, {})
        self.err("POST", "/api/milestones/demo/999", {"goal": "x"},
                 status=404)
        self.err("POST", "/api/milestones/demo/abc", {"goal": "x"},
                 status=404)
        self.err("POST", "/api/milestones/demo/%d" % mid, {"name": "Launch"},
                 field="name")

    def test_close_reopen_move_and_sprint_milestone(self):
        mid = self.j("milestone", "show", "Launch")["id"]
        doc = self.err("POST", "/api/milestones/demo/%d/close" % mid, {},
                       status=409)
        self.assertEqual(doc["error"], "Launch still has 1 open sprint: S1.")
        self.err("POST", "/api/milestones/demo/%d/close" % mid,
                 {"force": "yes"}, field="force")
        out = self.api("POST", "/api/milestones/demo/%d/close" % mid,
                       {"force": True})
        self.assertEqual(out["status"], "closed")
        self.assertEqual(self.j("milestone", "show", "Launch")["status"],
                         "closed")
        self.err("POST", "/api/milestones/demo/%d/close" % mid,
                 {"force": True})
        # README: putting a sprint in a closed milestone is a 400.
        self.err("POST", "/api/sprint-milestone/demo",
                 {"sprint": "S2", "milestone": "Launch"}, field="milestone")
        out = self.api("POST", "/api/milestones/demo/%d/reopen" % mid, {})
        self.assertEqual(out["status"], "open")
        self.err("POST", "/api/milestones/demo/%d/reopen" % mid, {})
        # sprint-milestone: put, move, take out, errors.
        out = self.api("POST", "/api/sprint-milestone/demo",
                       {"sprint": "S2", "milestone": "Launch"})
        self.assertEqual((out["sprint"], out["milestone"]), ("S2", "Launch"))
        self.assertEqual(self.j("sprint", "show", "S2")["milestone"],
                         "Launch")
        out = self.api("POST", "/api/sprint-milestone/demo",
                       {"sprint": "S2", "milestone": None})
        self.assertIsNone(out["milestone"])
        self.err("POST", "/api/sprint-milestone/demo",
                 {"sprint": "Nope", "milestone": "Launch"}, status=404,
                 field="sprint")
        self.err("POST", "/api/sprint-milestone/demo",
                 {"sprint": "S2", "milestone": "Nope"}, status=404,
                 field="milestone")
        self.err("POST", "/api/sprint-milestone/demo",
                 {"sprint": "", "milestone": "Launch"}, field="sprint")
        self.err("POST", "/api/sprint-milestone/demo",
                 {"sprint": "S2", "milestone": 4}, field="milestone")
        # move by id.
        other = self.raw("POST", "/api/milestones/demo",
                         {"name": "Next"})[2]["id"]
        out = self.api("POST", "/api/milestones/demo/%d/move" % other,
                       {"before": mid})
        self.assertTrue(out["moved"])
        self.assertEqual([m["name"] for m in out["milestones"]],
                         ["Next", "Launch"])
        self.assertEqual([m["name"] for m in self.j("milestone", "list")[
            "milestones"]], ["Next", "Launch"])
        out = self.api("POST", "/api/milestones/demo/%d/move" % other,
                       {"top": True})
        self.assertFalse(out["moved"])
        self.err("POST", "/api/milestones/demo/%d/move" % other,
                 {"before": 999}, status=404, field="before")
        self.err("POST", "/api/milestones/demo/%d/move" % other,
                 {"before": "Launch"}, field="before")
        self.err("POST", "/api/milestones/demo/%d/move" % other,
                 {"top": "yes"}, field="top")
        self.err("POST", "/api/milestones/demo/%d/move" % other, {})
        self.err("POST", "/api/milestones/demo/%d/move" % other,
                 {"before": other})


# ================================================================ board-insights

class BoardInsightsApi(S10Case, ApiMixin):
    """GET /api/insights over all (closed) sprints against pm stats
    --sprint all and pm stats --by."""

    def setUp(self):
        super().setUp()
        self.init_project()
        pm = self.pm
        pm("sprint", "add", "S1")
        pm("sprint", "add", "S2")
        pm("sprint", "add", "S3")
        pm("sprint", "start", "S1")
        pm("task", "add", "t1", "One", "--sprint", "S1", "--priority", "P0",
           "--label", "ui")
        pm("task", "add", "t2", "Two", "--sprint", "S1", "--label", "api")
        pm("task", "add", "t3", "Three", "--sprint", "S1")
        pm("task", "add", "t4", "Four", "--sprint", "S1", "--label", "ui")
        self.ran("t1", "ok")
        self.ran("t2", "failed", "ok")   # rework
        pm("task", "move", "t1", "done")
        pm("task", "move", "t2", "done")
        pm("task", "relate", "t4", "duplicate", "t1")
        pm("sprint", "close", "S1", "--carry-to", "S2")
        pm("sprint", "start", "S2")
        pm("task", "add", "t5", "Five", "--sprint", "S2", "--priority", "P2",
           "--label", "ui")
        self.ran("t3", "ok")
        pm("task", "move", "t3", "done")
        pm("task", "move", "t5", "in_progress")
        pm("task", "move", "t5", "done")
        pm("sprint", "close", "S2")
        pm("sprint", "start", "S3")
        pm("task", "add", "t6", "Six", "--sprint", "S3")
        pm("task", "move", "t6", "in_progress")
        pm("task", "move", "t6", "done")
        self.serve()

    def ran(self, slug, *outcomes):
        self.pm("task", "move", slug, "in_progress", "--owner", "worker")
        for o in outcomes:
            self.pm("run", "start", slug)
            self.pm("run", "finish", slug, "--outcome", o)

    def test_insights_agree_with_stats_over_all_sprints(self):
        # pm stats --by: the payload GET /api/insights served until the
        # old Insights page went (insights-page-2).
        ins = self.j("stats", "--by", "label")
        st = self.j("stats", "--sprint", "all")
        self.assertEqual(ins["scope"], {"mode": "closed", "last": None,
                                        "sprints": ["S1", "S2"]})
        self.assertEqual([g["name"] for g in st["sprints"]],
                         ["S1", "S2", "S3"])
        groups = {g["name"]: g for g in st["sprints"]}
        tasks = {t["slug"]: t for t in st["tasks"]}
        for s in ins["sprints"]:
            g = groups[s["name"]]
            with self.subTest(sprint=s["name"]):
                self.assertEqual((s["tasks"], s["done"], s["duplicates"]),
                                 (g["total"], g["done"], g["duplicates"]))
                self.assertEqual(s["rework_tasks"], g["reworked"])
                self.assertEqual(s["rework_rate"], g["rework_rate"])
                self.assertEqual((s["runs"]["ok"], s["runs"]["finished"]),
                                 (g["ok_runs"], g["finished_runs"]))
                cyc = [t["cycle_seconds"] for t in tasks.values()
                       if t["sprint"] == s["name"] and t["status"] == "done"
                       and not t["duplicate"]
                       and t["cycle_seconds"] is not None]
                self.assertEqual(s["cycle"]["n"], len(cyc))
                if cyc:
                    self.assertEqual(s["cycle"]["median"],
                                     statistics.median(cyc))
        s1, s2 = ins["sprints"]
        # t3 was carried on to S2 at close: a sprint's tasks are those in
        # it now.
        self.assertEqual((s1["tasks"], s1["done"], s1["duplicates"],
                          s1["rework_tasks"]), (2, 2, 1, 1))
        self.assertEqual((s2["tasks"], s2["done"]), (2, 2))
        self.assertEqual(s1["done_by_priority"], {"P0": 1, "P1": 1, "P2": 0})
        self.assertEqual(s1["first_pass"], {"n": 2, "ok": 1, "rate": 0.5})
        tot = ins["totals"]
        self.assertEqual(tot["done"], sum(s["done"] for s in ins["sprints"]))
        self.assertEqual(tot["done"], 4)  # t6 (open sprint S3) left out
        self.assertEqual(tot["duplicates"], 1)
        labels = {g["key"]: g for g in ins["groups"]["label"]}
        self.assertEqual(set(labels), {"ui", "api", "(no label)"})
        self.assertEqual((labels["ui"]["tasks"], labels["ui"]["duplicates"]),
                         (2, 1))
        self.assertEqual(labels["api"]["rework_tasks"], 1)
        self.assertNotIn("t4", [t["slug"] for t in ins["slowest"]])
        self.assertNotIn("t6", [t["slug"] for t in ins["slowest"]])
        self.assertEqual(ins["chart_min"], 3)

    def test_stats_by_is_the_same_payload(self):
        api = self.j("stats", "--by", "label")
        for by in ("priority", "model", "squad", "template"):
            cli = self.j("stats", "--by", by)
            self.assertEqual(set(cli["groups"]), {by})
            for k in ("sprints", "totals", "models", "slowest", "scope"):
                self.assertEqual(cli[k], api[k], (by, k))
        text = self.pm("stats", "--by", "label")
        self.assertIn("stats for demo by label (all closed sprints: 2)",
                      text)
        self.assertIn("(a task counts under each of its labels)", text)
        last = self.j("stats", "--by", "priority", "--last", "1")
        self.assertEqual(last["scope"]["sprints"], ["S2"])
        self.assertEqual(self.j("stats", "--by", "label", "--last", "3")[
            "scope"]["sprints"], ["S1", "S2"])
        one = self.j("stats", "--by", "label", "--sprint", "S3")
        self.assertEqual((one["scope"]["mode"], one["totals"]["done"]),
                         ("sprint", 1))
        self.assertEqual(self.j("stats", "--by", "label", "--sprint", "S3")[
            "sprints"], one["sprints"])

    def test_errors(self):
        # GET /api/insights went with the old Insights page (insights-page-2).
        self.err("GET", "/api/insights?project=demo", status=404)
        self.assertIn("--last goes with --by", self.fails("stats", "--last",
                                                          "1"))
        self.assertIn("don't go together", self.fails("stats", "--by",
                                                      "label", "--burnup"))
        self.assertIn("not both", self.fails("stats", "--by", "label",
                                             "--sprint", "S1", "--last", "1"))
        self.assertIn("--last must be 1 or more", self.fails(
            "stats", "--by", "label", "--last", "0"))
        self.assertIn("no sprint 'Nope'", self.fails("stats", "--by", "label",
                                                     "--sprint", "Nope"))
        code, _, err = self.run_pm("stats", "--by", "colour")
        self.assertEqual(code, 2)
        self.assertIn("invalid choice", err)


# ================================================================ sprint updates

class SprintUpdatesCli(S10Case):
    """pm sprint update / updates, pm sprint show's latest update and the
    update pm sprint close posts."""

    def setUp(self):
        super().setUp()
        self.init_project()
        self.pm("sprint", "add", "S1")
        self.pm("sprint", "add", "S2")

    def test_update_and_list(self):
        # No --text and an empty stdin (a pipe, not a terminal).
        self.assertIn("the update text is empty", self.fails(
            "sprint", "update", "S1", "--health", "on-track"))
        # No NAME and no active sprint.
        self.fails("sprint", "update", "--health", "on-track", "--text", "x")
        self.fails("sprint", "updates")
        self.pm("sprint", "start", "S1")
        self.assertEqual(self.pm("sprint", "update", "--health", "at-risk",
                                 "--text", "Slow start").strip(),
                         "posted update #1 on S1: At risk")
        u = self.j("sprint", "update", "S2", "--health", "on-track",
                   "--author", "you", stdin="Planned\nfrom stdin\n")
        self.assertEqual((u["sprint"], u["health"], u["author"], u["body"]),
                         ("S2", "on-track", "you", "Planned\nfrom stdin"))
        self.assertRegex(u["created"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.j("sprint", "update", "--health", "off-track", "--text", "-",
               stdin="Blocked on review")
        d = self.j("sprint", "updates")
        self.assertEqual((d["project"], d["sprint"]), ("demo", "S1"))
        self.assertEqual([x["body"] for x in d["updates"]],
                         ["Blocked on review", "Slow start"])
        text = self.pm("sprint", "updates")
        self.assertTrue(text.startswith("S1 updates (newest first):\n  #3 Off "
                                        "track, by PM, "), text)
        self.assertIn("\n    Slow start", text)
        self.assertEqual(self.pm("sprint", "updates", "S2").splitlines()[1]
                         [:22], "  #2 On track, by you,")
        self.pm("sprint", "add", "S3")
        self.assertEqual(self.pm("sprint", "updates", "S3").strip(),
                         "no updates on S3 yet")
        show = self.j("sprint", "show", "S1")
        self.assertEqual(show["latest_update"]["id"], 3)
        self.assertIsNone(self.j("sprint", "show", "S3")["latest_update"])
        lines = self.pm("sprint", "show", "S1").splitlines()
        at = lines.index("  latest update:")
        self.assertTrue(lines[at + 1].startswith("    #3 Off track, by PM"),
                        lines)
        self.assertEqual(lines[at + 2], "      Blocked on review")
        # Errors.
        self.assertIn("the update text is empty", self.fails(
            "sprint", "update", "--health", "on-track", "--text", "   "))
        self.assertIn("no sprint 'Nope'", self.fails(
            "sprint", "update", "Nope", "--health", "on-track", "--text",
            "x"))
        self.assertIn("no sprint 'Nope'", self.fails("sprint", "updates",
                                                     "Nope"))
        code, _, err = self.run_pm("sprint", "update", "--health", "bad",
                                   "--text", "x")
        self.assertEqual(code, 2)
        self.assertIn("invalid choice", err)
        code, _, err = self.run_pm("sprint", "update", "--text", "x")
        self.assertEqual(code, 2)
        self.assertIn("--health", err)
        evs = [e for e in self.events() if e["kind"] == "sprint_update"]
        self.assertEqual([e["data"]["health"] for e in evs],
                         ["at-risk", "on-track", "off-track"])

    def close(self, name, *extra):
        return self.j("sprint", "close", name, *extra)

    def test_close_posts_an_update_from_the_retro(self):
        self.pm("sprint", "start", "S1")
        for s in ("a", "b", "c"):
            self.pm("task", "add", s, s.upper(), "--sprint", "S1")
        self.pm("task", "move", "a", "done")
        self.pm("task", "move", "c", "blocked")
        retro = self.close("S1", "--carry-to", "S2")
        u = retro["update"]
        self.assertEqual((u["health"], u["author"], u["sprint"]),
                         ("off-track", "pm", "S1"))   # 2 carried > 1 done
        self.assertEqual(u["body"], "Sprint closed: 1 done, 2 carried over "
                                    "to S2, 1 blocked.")
        self.assertEqual(self.j("sprint", "show", "S1")["latest_update"],
                         u)
        # At risk: some carried over but not more than done.
        self.pm("sprint", "start", "S2")
        self.pm("task", "move", "b", "done")
        self.pm("task", "move", "c", "backlog")
        text = self.pm("sprint", "close", "S2")
        self.assertIn("posted update #2: At risk", text)
        self.assertEqual(self.j("sprint", "updates", "S2")["updates"][0][
            "body"], "Sprint closed: 1 done, 1 carried over (unscheduled).")
        # On track: everything done.
        self.pm("sprint", "add", "S3")
        self.pm("sprint", "start", "S3")
        self.pm("task", "update", "c", "--sprint", "S3")
        self.pm("task", "move", "c", "done")
        self.assertEqual(self.close("S3")["update"]["health"], "on-track")

    def test_close_keeps_an_update_posted_in_the_last_minutes(self):
        self.pm("sprint", "start", "S1")
        self.pm("sprint", "update", "--health", "on-track", "--text",
                "Wrapping up", "--author", "you")
        retro = self.close("S1")
        self.assertIsNone(retro["update"])
        self.assertEqual([x["body"] for x in self.j("sprint", "updates", "S1")[
            "updates"]], ["Wrapping up"])
        self.pm("sprint", "start", "S2")
        self.pm("sprint", "update", "--health", "on-track", "--text", "x")
        self.assertIn("update: kept the one posted in the last 5 minutes",
                      self.pm("sprint", "close", "S2"))

    def test_skill_tells_the_pm_to_post_updates(self):
        skill = read("skills", "pm", "SKILL.md")
        self.assertIn("pm sprint update", skill)


class SprintUpdatesApi(S10Case, ApiMixin):
    def setUp(self):
        super().setUp()
        self.init_project()
        self.pm("sprint", "add", "S1")
        self.pm("sprint", "add", "S2")
        self.pm("sprint", "update", "S1", "--health", "at-risk", "--text",
                "By the PM")
        self.serve()

    def test_routes(self):
        d = self.api("GET", "/api/sprint-updates/demo")
        self.assertEqual(d["updates"], self.j("sprint", "updates", "S1")[
            "updates"])
        self.err("GET", "/api/sprint-updates/nope", status=404)
        self.err("GET", "/api/sprint-updates/demo/Nope", status=404)
        code, _, u = self.raw("POST", "/api/sprint-updates/demo/S1",
                              {"health": "on-track", "body": "Mine"})
        self.assertEqual(code, 201, u)
        self.assertEqual((u["author"], u["sprint"], u["body"]),
                         ("you", "S1", "Mine"))
        self.assertEqual(self.j("sprint", "updates", "S1")["updates"][0],
                         u)
        self.err("POST", "/api/sprint-updates/demo/S1",
                 {"health": "great", "body": "x"}, field="health")
        self.err("POST", "/api/sprint-updates/demo/S1",
                 {"health": "on-track", "body": "  "}, field="body")
        self.err("POST", "/api/sprint-updates/demo/S1",
                 {"health": "on-track", "body": "x", "author": "pm"})
        self.err("POST", "/api/sprint-updates/demo/S1",
                 {"health": "on-track", "body": "x" * (17 * 1024)},
                 field="body")
        self.err("POST", "/api/sprint-updates/demo/Nope",
                 {"health": "on-track", "body": "x"}, status=404)
        code, headers, _ = self.raw("POST", "/api/sprint-updates/demo/S1",
                                    {"health": "on-track", "body": "x"},
                                    token=None)
        self.assertEqual((code, headers.get("X-PM-Token-Refused")),
                         (403, "missing"))
        pm_id = self.j("sprint", "updates", "S1")["updates"][-1]["id"]
        self.err("DELETE", "/api/sprint-updates/demo/S1/%d" % pm_id,
                 status=403)
        self.err("DELETE", "/api/sprint-updates/demo/S2/%d" % u["id"],
                 status=404)
        self.err("DELETE", "/api/sprint-updates/demo/S1/999", status=404)
        self.err("DELETE", "/api/sprint-updates/demo/S1/x", status=404)
        code, headers, _ = self.raw(
            "DELETE", "/api/sprint-updates/demo/S1/%d" % u["id"], token=None)
        self.assertEqual(code, 403)
        out = self.api("DELETE", "/api/sprint-updates/demo/S1/%d" % u["id"])
        self.assertEqual((out["deleted"], out["update"]["id"]),
                         (True, u["id"]))
        self.assertEqual([x["id"] for x in self.j("sprint", "updates", "S1")[
            "updates"]], [pm_id])
        kinds = [e["kind"] for e in self.events()]
        self.assertEqual(kinds.count("sprint_update_delete"), 1)


# ======================================================== plugin-reserved-keys
# (and board-leftovers-6 item 1: plugin pages, page_clash)

PLUGIN_JS = ('export function mount(board) {\n'
             '  board.shortcut({ key: "s", title: "Mine", run: function () {} });\n'
             '}\n')


class PluginReservedKeysAndPages(S10Case, ApiMixin):
    def make_plugin(self, name, provides, js=PLUGIN_JS):
        d = os.path.join(self.tmp, "plugin-src", name)
        os.makedirs(os.path.join(d, "static"))
        manifest = {"manifest": 1, "name": name, "version": "1.0.0",
                    "description": "QA plugin %s" % name, "pm": ">=0.2.0",
                    "api": 1, "entry": "plugin.py", "provides": provides}
        with open(os.path.join(d, "pm-plugin.json"), "w") as f:
            json.dump(manifest, f)
        with open(os.path.join(d, "plugin.py"), "w") as f:
            f.write("def setup(api):\n    pass\n")
        for rel in provides.get("static") or []:
            with open(os.path.join(d, "static", rel), "w") as f:
                f.write(js)
        self.pm("plugin", "add", d, "--enable")
        return d

    def test_reserved_keys_api_and_doctor_key_clash(self):
        self.init_project()
        self.serve()
        r = self.api("GET", "/api/plugins")["reserved_keys"]
        plain = {k["key"]: k["where"] for k in r["keys"]}
        self.assertIn("On a card", plain["i"])  # I pins the peek
        for k in "12345cfgstux":
            self.assertIn(k, plain)
        # "k": G then K opens the Knowledge base (the built-in kb plugin,
        # kb-events.js), a board key since Sprint 15 (updated by
        # qa-s15-tidy). "r": G then R opens the Roadmap since roadmap-view
        # (4a21d0c, merged 821bb4a; updated by qa-s18-tidy).
        self.assertEqual([g["key"] for g in r["go_keys"]],
                         ["i", "k", "n", "r", "s", "t"])
        self.make_plugin("qakeys", {"static": ["k.js"],
                                    "keys": ["i", "g n", "y", "g y"]})
        code, out, err = self.run_pm("--json", "plugin", "doctor")
        self.assertEqual(code, 1, out + err)
        probs = [p for p in json.loads(out)["problems"]
                 if p["kind"] == "key_clash"]
        msgs = sorted(p["message"] for p in probs)
        self.assertEqual(len(msgs), 3, msgs)  # i, g n, s (from k.js)
        self.assertTrue(any(m.startswith("G then N is the board's (Open "
                                         "Insights") for m in msgs), msgs)
        self.assertTrue(any(m.startswith("key I is the board's (On a card")
                            for m in msgs), msgs)
        self.assertTrue(any(m.startswith("key S is the board's") for m in
                            msgs), msgs)
        self.assertFalse(any("key Y" in m or "G then Y" in m for m in msgs))
        code, out, _ = self.run_pm("plugin", "doctor")
        self.assertEqual(code, 1)
        self.assertIn("problem: qakeys (user): key_clash: key I is the "
                      "board's", out)
        # The shipped example has no clash.
        code, out, err = self.run_pm("plugin", "add", os.path.join(
            ROOT, "examples", "plugins", "hello"), "--enable")
        self.assertEqual(code, 0, out + err)
        d = json.loads(self.run_pm("--json", "plugin", "doctor")[1])
        self.assertFalse([p for p in d["problems"] if p.get("plugin") ==
                          "hello"], d["problems"])

    def test_bad_keys_are_refused_by_the_manifest(self):
        self.init_project()
        d = os.path.join(self.tmp, "badkeys")
        os.makedirs(d)
        with open(os.path.join(d, "pm-plugin.json"), "w") as f:
            json.dump({"manifest": 1, "name": "badkeys", "version": "1.0.0",
                       "description": "x", "pm": ">=0.2.0", "api": 1,
                       "entry": "plugin.py",
                       "provides": {"keys": ["Y", "ctrl+k"]}}, f)
        with open(os.path.join(d, "plugin.py"), "w") as f:
            f.write("def setup(api):\n    pass\n")
        err = self.fails("plugin", "add", d)
        self.assertIn("is not a lower-case letter", err)

    def test_pages_served_listed_and_clashes(self):
        self.init_project()
        self.make_plugin("qapages", {"static": ["p.js"],
                                     "pages": ["/qa-page", "/inbox"]},
                         js="export function mount(board) {}\n")
        self.make_plugin("qapages2", {"static": ["q.js"],
                                      "pages": ["/qa-page"]},
                         js="export function mount(board) {}\n")
        d = json.loads(self.run_pm("--json", "plugin", "doctor")[1])
        kinds = {(p["kind"], p.get("plugin")) for p in d["problems"]}
        self.assertIn(("page_clash", "qapages"), kinds, d["problems"])
        clash = [p["message"] for p in d["problems"]
                 if p["kind"] == "page_clash"]
        self.assertTrue(any("/inbox" in m for m in clash), clash)
        self.assertTrue(any("/qa-page" in json.dumps(p) for p in d["problems"]
                            if p.get("plugin") == "qapages2"), d["problems"])
        self.serve()
        plugins = {p["name"]: p for p in self.api("GET", "/api/plugins")[
            "plugins"]}
        self.assertEqual(plugins["qapages"].get("pages"), ["/qa-page"])
        self.assertFalse(plugins["qapages2"].get("pages"))
        code, html = self.page("/qa-page")
        self.assertEqual(code, 200)
        self.assertRegex(html, TOKEN_META_RE)
        self.assertEqual(self.page("/qa-page/")[0], 200)
        code, _, _ = self.raw("GET", "/qa-nothing")
        self.assertEqual(code, 404)
        # /inbox is still the board's own page.
        self.assertEqual(self.page("/inbox")[0], 200)
        # A disabled plugin's page is not served.
        self.pm("plugin", "disable", "qapages")
        self.pm("plugin", "disable", "qapages2")
        self._restart_server()
        code, _, _ = self.raw("GET", "/qa-page")
        self.assertEqual(code, 404)

    def _restart_server(self):
        self.serve()  # a new server (the old one is stopped at cleanup)


# ================================================ carried-over-reopened-duplicates

SPRINT_RUN = r'''
globalThis.__state = { project: "demo", tasks: [] };
const { carriedOver, countTasks } = await import("./sprint.mjs");
const input = JSON.parse(process.argv[2]);
globalThis.__state.tasks = input.tasks;
const out = {};
for (const s of input.sprints) {
  out[s.name] = { carried: carriedOver(s),
                  count: countTasks(input.tasks.filter(t => t.sprint === s.name)) };
}
console.log(JSON.stringify(out));
'''


@unittest.skipUnless(NODE, "node is not installed")
class CarriedOverReopenedDuplicates(S10Case, ApiMixin):
    """sprint.js carriedOver() and countTasks() in Node on /api/sprints and
    /api/tasks of a real closed sprint."""

    def strip(self):
        from tests.test_sprint_carried import CORE, RUNS
        sprints = self.api("GET", "/api/sprints?project=demo")["sprints"]
        tasks = self.api("GET", "/api/tasks?project=demo")["tasks"]
        tmp = os.path.join(self.tmp, "node")
        os.makedirs(tmp, exist_ok=True)
        src = read("pmtool", "static", "sprint.js").replace(
            'from "/core.js"', 'from "./core.mjs"').replace(
            'from "/runs.js"', 'from "./runs.mjs"')
        for name, text in (("sprint.mjs", src), ("core.mjs", CORE),
                           ("runs.mjs", RUNS), ("run.mjs", SPRINT_RUN)):
            with open(os.path.join(tmp, name), "w") as f:
                f.write(text)
        p = subprocess.run([NODE, os.path.join(tmp, "run.mjs"), json.dumps(
            {"sprints": sprints, "tasks": tasks})], capture_output=True,
            text=True, timeout=60, cwd=tmp)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_a_carried_reopened_duplicate_counts(self):
        self.init_project()
        self.pm("sprint", "add", "S1")
        self.pm("sprint", "add", "S2")
        self.pm("sprint", "start", "S1")
        for s in ("a", "b", "c", "d"):
            self.pm("task", "add", s, s.upper(), "--sprint", "S1")
        self.pm("task", "move", "a", "done")
        self.pm("task", "relate", "b", "duplicate", "a")
        self.pm("task", "move", "b", "backlog")   # reopened duplicate
        self.pm("task", "relate", "d", "duplicate", "a")  # done duplicate
        retro = self.j("sprint", "close", "S1", "--carry-to", "S2")
        self.assertEqual(sorted(retro["carried"]), ["b", "c"])
        self.serve()
        out = self.strip()
        self.assertEqual(out["S1"]["carried"], 2)   # b counts again
        self.assertEqual(out["S2"]["count"]["total"], 2)
        # c done as a duplicate later: out of both counts.
        self.pm("task", "relate", "c", "duplicate", "a")
        out = self.strip()
        self.assertEqual(out["S1"]["carried"], 1)
        self.assertEqual(out["S2"]["count"]["total"], 1)
        # The burn-up of the open sprint agrees with the strip.
        self.pm("sprint", "start", "S2")
        burn = self.api("GET", "/api/x/burnup?project=demo&sprint=S2")
        self.assertEqual(burn["totals"]["scope"], out["S2"]["count"]["total"])


# ================================================ flaky-serve-stale-restart
# (and insights-milestones-leftovers item 8: TestStatusStale)

def under_load(token=None):
    """The CPU load of FlakyServeStale.test_under_load: 3 burners (never
    one per CPU), each ending by itself when its parent changes or after
    300 s, in their own process groups (scripts/qa/proc_guard.py)."""
    return proc_guard.Burners(3, seconds=300, token=token)


class FlakyServeStale(unittest.TestCase):
    """The two flaky test_serve_stale tests, 10 times each in one process,
    once alone and once with every CPU busy."""

    NAMES = ("test_serve_stale.TestEnsureRestartsStale."
             "test_text_output_says_restarted",
             "test_serve_stale.TestStatusStale.test_status_reports_stale")

    def run10(self, name):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="qa-s12-stale-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        p = run_product_tests(tmp, [name] * 10)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("Ran 10 tests", p.stderr)
        self.assertRegex(p.stderr, r"\nOK\s*$")

    def test_alone(self):
        for name in self.NAMES:
            with self.subTest(name=name):
                self.run10(name)

    def test_under_load(self):
        # qa-test-under-load-leaves-cpu-burners: this once started one
        # `while True: pass` per CPU and stopped them only in addCleanup; a
        # killed run left 10 of them at full CPU for 9.5 hours. Now 3
        # burners that end by themselves when this process dies or after
        # 5 minutes (tests/qa/test_no_orphans_s20.py SIGKILLs this load).
        burners = under_load().start()
        self.addCleanup(burners.stop)
        for name in self.NAMES:
            with self.subTest(name=name):
                self.run10(name)


# ================================================== requests-count-stops-at-50

class RequestsCountPast50(S10Case, ApiMixin):
    """56 requests, 54 of them failed (no claude to start): the list has the
    newest 50 and ``older`` says what it left out, so the Requests button
    (rows needing you + older.need_you) counts what the Inbox counts."""

    def test_older_counts_every_failed_request(self):
        self.init_project()
        for i in range(2):
            self.pm("request", "add", "Quiet request %d" % i, "--no-assistant")
        missing = os.path.join(self.tmp, "no-such-claude")
        for i in range(54):
            self.pm("request", "add", "Look at export %d" % i,
                    env={"PM_CLAUDE_BIN": missing})
        self.serve()
        d = self.api("GET", "/api/requests?project=demo")
        self.assertEqual(len(d["requests"]), 50)
        ids = [r["id"] for r in d["requests"]]
        self.assertEqual(ids, sorted(ids, reverse=True))  # newest first
        self.assertEqual(min(ids), 7)
        self.assertEqual(d["older"], {"count": 6, "need_you": 4})
        need = sum(1 for r in d["requests"]
                   if r["phase"] in ("waiting", "failed"))
        self.assertEqual(need, 50)
        button = need + d["older"]["need_you"]
        inbox = self.api("GET", "/api/inbox?project=demo&limit=500")
        failed = [i for i in inbox["items"]
                  if i["key"].startswith("request:")
                  and i["section"] == "waiting"]
        self.assertEqual(button, 54)
        self.assertEqual(len(failed), button)
        # pm request list --open lists every request waiting on the PM, no
        # limit: the 54 failed ones and the 2 new ones.
        self.assertEqual(len(self.j("request", "list", "--open")[
            "requests"]), 56)
        js = read("pmtool", "static", "requests.js")
        self.assertIn("older.need_you", js)
        self.assertIn("pm request list shows them all", js)

    # Found by qa-s12-cli: the Requests panel ends with "N older requests
    # not listed ... pm request list shows them all.", but pm request list
    # (text and --json) also stops at the newest 50 (assistant.LIST_LIMIT),
    # with no note that it left any out. qa-bug-request-list-stops-at-50
    # (P2); fixed in cli-fixes-s12 (53e8080), passes since (qa-s13-cli).
    def test_pm_request_list_shows_them_all(self):
        self.init_project()
        for i in range(52):
            self.pm("request", "add", "Request %d" % i, "--no-assistant")
        self.assertEqual(len(self.j("request", "list")["requests"]), 52)

    def test_few_requests_have_nothing_older(self):
        self.init_project()
        self.pm("request", "add", "One", "--no-assistant")
        self.serve()
        d = self.api("GET", "/api/requests?project=demo")
        self.assertEqual(d["older"], {"count": 0, "need_you": 0})
        self.err("GET", "/api/requests?project=nope", status=404,
                 field="project")


# ============================================== insights-milestones-leftovers

class InsightsMilestonesLeftovers(S10Case, ApiMixin):
    """Items 3 (the board.insights pref), 6 (README) and 7 (the
    sprint-milestone route, also in SprintMilestonesApi); item 8 is in
    FlakyServeStale, item 2 in PluginReservedKeysAndPages."""

    def test_insights_pref_round_trip(self):
        self.init_project()
        self.serve()
        body = {"scope": "global", "key": "board.insights",
                "value": {"range": "3", "by": "priority"}}
        code, headers, _ = self.raw("PUT", "/api/prefs", body, token=None)
        self.assertEqual((code, headers.get("X-PM-Token-Refused")),
                         (403, "missing"))
        self.api("PUT", "/api/prefs", body)
        got = self.api("GET", "/api/prefs?project=demo")
        self.assertEqual(got["global"]["board.insights"],
                         {"range": "3", "by": "priority"})
        self.assertEqual(got["prefs"]["board.insights"]["by"], "priority")
        self.assertIn("board.insights", self.pm("prefs", "get",
                                                "board.insights"))
        # The pref moved with the page's window control into
        # insights-findings.js (insights-page-2, b4f89bf): {window} now.
        js = read("pmtool", "static", "insights-findings.js")
        self.assertIn('var PREF = "board.insights"', js)
        for name in ("insights.js", "insights-findings.js"):
            self.assertNotRegex(read("pmtool", "static", name),
                                r"localStorage|sessionStorage")

    def test_readme_settings_sections(self):
        # Every Settings section the board registers (settingsSection({id,
        # title}) in pmtool/static) is named in README's Settings line, and
        # the number the line says matches. Was the exact sentence ("has
        # nine sections, ... Data and Plugins"), which broke each time
        # Settings gained a section (qa-s15-tidy, qa-s19-tidy);
        # qa-unpin-brittle-tests.
        static = os.path.join(ROOT, "pmtool", "static")
        titles = {}
        for name in sorted(os.listdir(static)):
            if name.endswith(".js"):
                for m in re.finditer(r'settingsSection\(\{\s*id:\s*"([^"]+)"'
                                     r',\s*title:\s*"([^"]+)"',
                                     read("pmtool", "static", name)):
                    titles[m.group(1)] = m.group(2)
        self.assertIn("project", titles)
        readme = read("README.md")
        line = [ln for ln in readme.splitlines()
                if "`/settings/<section>`" in ln]
        self.assertEqual(len(line), 1, "README's Settings line")
        for sid, title in sorted(titles.items()):
            self.assertIn(title, line[0], "README's Settings line misses "
                          "the %s section" % sid)
        words = ("one two three four five six seven eight nine ten eleven "
                 "twelve thirteen fourteen fifteen").split()
        said = re.search(r"has (\w+) sections", line[0])
        if said:
            self.assertEqual(said.group(1), words[len(titles) - 1],
                             "the count README says")


# ================================================= tablet-header-leftovers
# (non-UI parts) and qa-bug-squads-direct-load-no-inbox (the served HTML)

class ServedBoardHtml(S10Case, ApiMixin):
    def setUp(self):
        super().setUp()
        self.init_project()
        self.pm("squad", "add", "web", "--scope", "web/**")
        self.serve()

    def test_squads_page_has_the_header_buttons(self):
        code, board = self.page("/?project=demo")
        self.assertEqual(code, 200)
        for path in ("/squads?project=demo", "/squads",
                     "/squad/web?project=demo"):
            with self.subTest(path=path):
                code, html = self.page(path)
                self.assertEqual(code, 200)
                # The very same page as the board (same token): the header
                # buttons are made by inbox.js, triage.js and requests.js.
                self.assertEqual(TOKEN_META_RE.search(html).group(1),
                                 TOKEN_META_RE.search(board).group(1))
                self.assertEqual(html, board)
        self.assertIn('<script type="module" src="/app.js"></script>', board)
        _, mods = self.page("/modules.js")
        for name, made in (("inbox.js", 'btn.id = "inbox-open";'),
                           ("triage.js", 'link.id = "triage-open";'),
                           ("requests.js", 'btn.id = "requests-toggle";')):
            self.assertIn('import "/%s";' % name, mods)
            self.assertIn(made, self.page("/" + name)[1])
        # The fix: the first poll's render runs again once the board is
        # ready, which a direct /squads load never got otherwise.
        code, poll = self.page("/poll.js")
        self.assertEqual(code, 200)
        self.assertRegex(poll, r"state\.ready = true; ui\.render\(\);")

    def test_tablet_header_assets(self):
        _, html = self.page("/")
        head = html[:html.index("</head>")]
        self.assertIn('<script src="/theme.js"></script>', head)
        _, theme = self.page("/theme.js")
        self.assertIn('root.classList.add("activity-rail-hidden")', theme)
        self.assertIn('id="project"', html)  # the hidden select stays
        _, mods = self.page("/modules.js")
        for name in ("project-picker.js", "filters-order.js", "combobox.js"):
            with self.subTest(module=name):
                self.assertEqual(self.page("/" + name)[0], 200)
                self.assertIn('import "/%s";' % name, mods)
        src = read("scripts", "board_shots.py")
        self.assertIn('"--window-size=1280,800"', src)
        # board-leftovers-6 item 6: the two-line search row is by design.
        self.assertIn("From 641 to 839 px (641-899 on touch) it is two lines",
                      " ".join(read("docs", "design", "direction.md").split()))


# ===================== qa-bug-inbox-sprint-change-wording (qa-fixes-s11-a)
# and board-leftovers-6 item 5 (pm request close's note)

@unittest.skipUnless(NODE, "node is not installed")
class InboxWordsLikeTheFeed(S10Case, ApiMixin, FakeAssistantMixin):
    def events(self):
        return self.api("GET", "/api/events?project=demo&limit=500")["events"]

    def titled(self, evs):
        tasks = {t["id"]: t["title"] for t in self.api(
            "GET", "/api/tasks?project=demo")["tasks"]}
        for e in evs:
            e["title"] = tasks.get(e.get("task_id"))
        return evs

    def compare(self):
        inbox = self.api("GET", "/api/inbox?project=demo&limit=500")
        evs = self.titled(self.events())
        by_id = {e["id"]: e for e in evs}
        feed = run_feed(evs)
        compared = {}
        for item in inbox["items"]:
            for ie in item["events"]:
                e = by_id.get(ie["id"])
                if e is None or e["kind"] == "sprint_close":
                    continue
                compared[ie["id"]] = ie["summary"]
                self.assertEqual(ie["summary"], feed[ie["id"]][1],
                                 (item["key"], e["kind"], e["data"]))
        return inbox, evs, feed, compared

    def test_every_sprint_change_reads_the_same(self):
        self.init_project()
        for s in ("Sprint 1", "Sprint 2", "S1", "S2"):
            self.pm("sprint", "add", s)
        self.pm("task", "add", "y1", "Into a sprint")
        self.pm("task", "update", "y1", "--owner", "you", "--sprint",
                "Sprint 1")
        self.pm("task", "add", "y2", "Out of a sprint", "--sprint",
                "Sprint 2")
        self.pm("task", "update", "y2", "--owner", "you", "--sprint", "")
        self.pm("task", "add", "y3", "Short names", "--sprint", "S1")
        self.pm("task", "update", "y3", "--owner", "you", "--sprint", "S2")
        self.pm("task", "add", "y4", "Moved and changed", "--sprint",
                "Sprint 1")
        self.pm("task", "update", "y4", "--owner", "you")
        self.pm("task", "update", "y4", "--sprint", "Sprint 2", "--priority",
                "P0")
        self.serve()
        inbox, evs, feed, compared = self.compare()
        texts = " | ".join(compared.values())
        self.assertNotIn("sprint Sprint", texts)
        self.assertIn("sprint S1 → S2", texts)   # names without "sprint"
        for key in ("task:y1", "task:y2", "task:y3", "task:y4"):
            self.assertIn(key, [i["key"] for i in inbox["items"]])
        y1 = [i for i in inbox["items"] if i["key"] == "task:y1"][0]
        upd = [e for e in evs if e["kind"] == "update"
               and e["task_id"] == "demo--y1"][-1]
        self.assertEqual(y1["summary"], feed[upd["id"]][1])

    def close_rows(self, status):
        """File a request with the fake assistant (it files a task: status
        planned), close it with ``status``; the request's feed rows."""
        self.init_project()
        self.use_fake_assistant()
        rid = self.j("request", "add", "Rename the Done lane")["request"]["id"]
        self.assertEqual(self.settle(rid)["request"]["status"], "planned")
        self.pm("request", "close", str(rid), "--status", status)
        msgs = [e for e in self.sql_events() if e[0] == "request_message"]
        self.assertEqual(msgs[-1][1].get("via"), "close")
        self.serve()
        inbox, evs, feed, _ = self.compare()
        mine = [e for e in evs if e["kind"].startswith("request")
                and e["data"].get("request") == rid]
        note = [e for e in mine if e["kind"] == "request_message"
                and e["data"].get("via") == "close"][0]
        self.assertFalse(feed[note["id"]][0])  # the note has no row
        self.assertEqual(feed[note["id"]][1], "The PM closed request %d"
                         % rid)
        item = [i for i in inbox["items"] if i["key"] == "request:%d" % rid]
        self.assertEqual(len(item), 1)
        for ev in item[0]["events"]:
            self.assertNotIn("The PM replied", ev["summary"])
        shown = [feed[e["id"]][1] for e in mine if feed[e["id"]][0]]
        self.assertFalse([s for s in shown if "The PM replied" in s], shown)
        self.item = item[0]
        return shown, [(e["kind"], e["data"], feed[e["id"]]) for e in mine]

    def test_request_close_note_is_not_a_reply(self):
        shown, why = self.close_rows("declined")
        self.assertEqual(len([s for s in shown if "closed" in s]), 1, why)

    # Found by qa-s12-cli: after pm request close the Inbox item's summary
    # still ends "The PM replied" (pm_heard = "replied": the close's note
    # counts as a reply), e.g. "Request 1 closed. The PM replied", though
    # the PM wrote no reply; board-leftovers-6 item 5 named this symptom.
    # qa-bug-inbox-close-says-pm-replied (P2); fixed in cli-fixes-s12
    # (53e8080), passes since (qa-s13-cli).
    def test_inbox_item_of_a_closed_request_says_no_reply(self):
        self.close_rows("declined")
        self.assertNotIn("The PM replied", self.item["summary"])

    # Found by qa-s12-cli: the common close, a request the assistant already
    # planned (it filed tasks) closed --status planned, changes no status,
    # so update_request logs no request_update; its only event is the
    # thread note, which board-leftovers-6 now leaves out of the feed. The
    # Activity feed then has no row at all for the PM's close (before, it
    # had "The PM replied"). qa-bug-request-close-no-feed-row (P2); fixed
    # in cli-fixes-s12 (53e8080): the close's request_update carries
    # via "close". Passes since (qa-s13-cli).
    def test_request_close_with_the_same_status_has_a_row(self):
        shown, why = self.close_rows("planned")
        self.assertEqual(len([s for s in shown if "closed" in s]), 1, why)

    def sql_events(self):
        return [(k, json.loads(d or "{}")) for k, d in self.sql(
            "SELECT kind, data FROM events ORDER BY id")]


# ============================== write token from the CLI side (pm serve)
# and board-leftovers-6 item 4 (pm serve --status's short check)

HUNG_SERVER = '''#!%s
import os, socket, sys, time
# Ends by itself when the test is gone or after 5 minutes, even if the
# test was killed before its cleanup (qa-test-under-load-leaves-cpu-burners).
ppid, end = os.getppid(), time.monotonic() + 300
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", 0))
s.listen(16)
s.settimeout(0.5)
print(s.getsockname()[1], flush=True)
held = []
while os.getppid() == ppid and time.monotonic() < end:
    try:
        c, _ = s.accept()
    except socket.timeout:
        continue
    held.append(c)  # never answers
'''


class ServeEnsureAndToken(S10Case, ApiMixin):
    """pm serve --ensure / --status / --stop (--json and text) under a temp
    PM_HOME, the page token per server, and pm merge's board check."""

    def setUp(self):
        super().setUp()
        self.init_project()
        self.addCleanup(self.run_pm, "serve", "--stop")

    def state(self):
        with open(os.path.join(self.home, "serve.json")) as f:
            return json.load(f)

    def test_ensure_status_stop_and_the_token(self):
        st = self.j("serve", "--status")
        self.assertEqual((st["running"], st["answering"]), (False, False))
        # The text says not running (was the exact line; it and the running
        # lines below gained words twice: qa-unpin-brittle-tests).
        self.assertRegex(self.pm("serve", "--status"), r"\bnot running\b")
        d = self.j("serve", "--ensure", "--port", "0")
        self.assertEqual((d["reused"], d["restarted"]), (False, False))
        self.assertNotEqual(d["port"], 8765)
        self.base_url = d["url"].rstrip("/")
        again = self.j("serve", "--ensure", "--port", "0")
        self.assertEqual((again["reused"], again["pid"]), (True, d["pid"]))
        self.assertEqual(self.pm("serve", "--ensure").strip(), d["url"])
        st = self.j("serve", "--status")
        self.assertEqual((st["running"], st["answering"], st["stale"],
                          st["pid"]), (True, True, False, d["pid"]))
        self.assertTrue(st["build"])
        # The text says running, the URL and the pid, and (since pm serve
        # --lan, e495a0c) that this loopback server is not on the network.
        # Was the exact two lines, which broke when the second line came
        # (qa-s19-tidy); now the facts, in any wording around them
        # (qa-unpin-brittle-tests).
        text = self.pm("serve", "--status")
        self.assertRegex(text, r"\brunning\b")
        self.assertNotRegex(text, r"\bnot running\b")
        self.assertIn(d["url"], text)
        self.assertIn(str(d["pid"]), text)
        self.assertRegex(text, r"\bnot reachable\b")
        # The token: in the page only; not in /api/info, serve.json or the
        # log; GETs need none, writes do.
        token = self.page_token()
        info = self.api("GET", "/api/info")
        # "self_restart" since board-restarts-itself-when-stale (2599dc8,
        # merged 49f4fbd), "code" (the running checkout) since
        # fix-s18-real-home-guard (9fb78f2, merged 47db96b); updated by
        # qa-s18-tidy.
        self.assertEqual(set(info), {"pid", "db", "url", "build", "code",
                                     "self_restart"})
        self.assertNotIn(token, json.dumps(info))
        self.assertNotIn(token, json.dumps(self.state()))
        with open(os.path.join(self.home, "serve.log"), errors="replace") as f:
            self.assertNotIn(token, f.read())
        code, headers, doc = self.raw("POST", "/api/tasks", {
            "project": "demo", "title": "No token"}, token=None)
        self.assertEqual((code, headers.get("X-PM-Token-Refused")),
                         (403, "missing"))
        self.assertIn("through pm", doc["error"])
        code, _, made = self.raw("POST", "/api/tasks", {"project": "demo",
                                                        "title": "With"})
        self.assertEqual(code, 201, made)
        self.assertEqual(self.j("task", "show", made["slug"])["title"],
                         "With")
        # pm merge checks the recorded server (GET only) and keeps it.
        self.task_branch("m1")
        out = self.j("merge", "m1", "--no-push")
        self.assertEqual(out["board"], {"restarted": False, "url": d["url"],
                                        "reason": None})
        # Stop; a new server has a new token.
        stop = self.j("serve", "--stop")
        self.assertEqual((stop["stopped"], stop["pid"]), (True, d["pid"]))
        self.assertFalse(os.path.exists(os.path.join(self.home,
                                                     "serve.json")))
        self.assertRegex(self.pm("serve", "--stop"), r"\bno board server\b")
        self.assertFalse(self.j("serve", "--status")["running"])
        d2 = self.j("serve", "--ensure", "--port", "0")
        self.base_url = d2["url"].rstrip("/")
        self.assertNotEqual(self.page_token(), token)
        code, headers, _ = self.raw("POST", "/api/tasks", {
            "project": "demo", "title": "Old token"}, token=token)
        self.assertEqual((code, headers.get("X-PM-Token-Refused")),
                         (403, "wrong"))

    def test_ensure_refuses_bad_host_and_port(self):
        self.assertIn("refusing to serve", self.fails(
            "serve", "--ensure", "--host", "0.0.0.0"))
        self.assertIn("invalid port", self.fails("serve", "--ensure",
                                                 "--port", "70000"))
        code, _, err = self.run_pm("serve", "--ensure", "--status")
        self.assertEqual(code, 2)
        self.assertIn("not allowed with", err)

    def test_status_on_a_hung_server_is_quick(self):
        fake = write_exe(os.path.join(self.bin, "pm"), HUNG_SERVER % PY)
        proc = proc_guard.popen([PY, fake, "serve"], deadline_s=300,
                                stdout=subprocess.PIPE, text=True)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.kill)
        port = int(proc.stdout.readline())
        # Reap it as soon as it exits: an unreaped child stays a zombie,
        # which `pm serve --stop` (kill -0) would take for still running.
        threading.Thread(target=proc.wait, daemon=True).start()
        url = "http://127.0.0.1:%d/" % port
        with open(os.path.join(self.home, "serve.json"), "w") as f:
            json.dump({"pid": proc.pid, "port": port, "host": "127.0.0.1",
                       "url": url, "started": "2026-11-27T00:00:00Z",
                       "db": self.db}, f)
        t0 = time.monotonic()
        st = self.j("serve", "--status")
        took = time.monotonic() - t0
        self.assertEqual((st["running"], st["answering"], st["pid"]),
                         (True, False, proc.pid))
        self.assertLess(took, 6, "--status took %.1f s" % took)
        text = self.pm("serve", "--status").strip()
        self.assertEqual(text, "pm: board server at %s (pid %d) is not "
                               "answering (busy or hung); `pm serve --ensure` "
                               "waits up to 10 s for it, then restarts it"
                         % (url, proc.pid))
        self.assertTrue(os.path.exists(os.path.join(self.home, "serve.json")))
        stop = self.j("serve", "--stop")
        self.assertEqual((stop["stopped"], stop["pid"]), (True, proc.pid))
        proc.wait(10)


# ============================== the sprint's own product tests, on this tree

class ProductTestsOfTheSprint(unittest.TestCase):
    """The product modules Sprint 12's fixes added, in a child process with
    temp PM_DB/PM_HOME/HOME (their Chrome classes skip: no
    PM_BROWSER_TESTS)."""

    def test_modules_pass(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="qa-s12-prod-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        p = run_product_tests(tmp, ["test_board_leftovers_5",
                                    "test_board_leftovers_6", "test_insights",
                                    "test_sprint_updates"])
        self.assertEqual(p.returncode, 0, p.stderr[-4000:])
        self.assertRegex(p.stderr, r"\nOK( \(skipped=\d+\))?\s*$")


# ======================================================= README: milestones

class ReadmeMilestones(unittest.TestCase):
    """board-leftovers-6 item 2 added pm milestone move and POST
    /api/milestones/<project>/<id>/move. The CLI and API tables are in
    README_AGENTS.md since readme-split-humans-agents (qa-s14-tidy)."""

    def test_cli_table_names_move(self):
        self.assertIn("pm milestone move NAME", read("README_AGENTS.md"))

    # Found by qa-s12-cli: README's Settings > Milestones paragraph still
    # says "Milestones can't be reordered yet." and its API table has no
    # .../move route. qa-bug-readme-milestones-reorder (P2); fixed in
    # cli-fixes-s12 (53e8080), passes since (qa-s13-cli).
    def test_readme_says_milestones_can_be_reordered(self):
        readme = read("README_AGENTS.md")
        self.assertNotIn("Milestones can't be reordered yet", readme)
        self.assertIn("/move", readme[readme.index("POST /api/milestones"):
                                      readme.index("POST /api/sprint-"
                                                   "milestone")])


if __name__ == "__main__":
    unittest.main()
