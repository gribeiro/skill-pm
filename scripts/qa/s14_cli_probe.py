"""Exploratory probe for qa-s14-cli (prints what pm says; asserts nothing).

Each method sets up a throwaway PM_DB/PM_HOME/HOME (tests/qa S10Case) and
prints the CLI's JSON/text, so the findings in docs/qa/sprint-14/cli.md can
be read off. Run one probe from the repo root:

    python3 scripts/qa/s14_cli_probe.py Probe.test_goal_main
"""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
sys.path.insert(0, ROOT)

from tests.qa.test_cli_sprint13 import Base  # noqa: E402
from scripts.qa.s14_cli_lib import GoalMixin  # noqa: E402


def show(label, v):
    if not isinstance(v, str):
        v = json.dumps(v, indent=1, sort_keys=True)
    print("\n----- %s\n%s" % (label, v[:6000]))


class Probe(Base, GoalMixin):
    def test_fake_bad_goal(self):
        for res, fix, slug in (
                ('{"goal": {"title": ""}}', None, None),
                ("", None, None),
                ("not json", '{"goal": {"title": "Fixed"}}', None),
                ('{"goal": {"title": "G"}}', None, "sneaky"),
                ('[]', None, None)):
            self.use_goal_fake(res, fix, slug)
            rid = self.add_request("probe", assistant=True)
            v = self.j("request", "show", str(rid))
            show("%r fix=%r slug=%r" % (res, fix, slug), {
                k: v.get(k) for k in ("phase", "label", "failure", "goal",
                                      "pm_waiting", "tasks", "next")})
            show("calls", self.goal_fake_calls())
            open(self.goal_log, "w").close()
            st = self.j("status")
            show("waiting", [(r["id"], r["reason"]) for r in
                             st["requests_waiting_on_pm"]["requests"]])


    def r(self, *argv):
        code, out, err = self.run_pm(*argv)
        show("pm %s -> %d" % (" ".join(argv), code), out + err)
        return code, out, err

    def test_goal_main(self):
        self.use_fake_assistant()
        self.pm("sprint", "add", "Now", "--goal", "now")
        self.pm("sprint", "start", "Now")
        rid = self.add_request("Make the board work offline [goal]", True)
        v = self.j("request", "show", str(rid))
        show("view keys", sorted(v))
        show("goal/plan/label", {k: v.get(k) for k in (
            "goal", "plan", "label", "phase", "next", "pm_waiting",
            "tasks")})
        st = self.j("status")
        show("status waiting", st["requests_waiting_on_pm"])
        show("goals_to_plan", st["goals_to_plan"])
        self.r("status")
        self.pm("request", "ack", str(rid), "Planning.")
        st = self.j("status")
        show("after ack waiting", st["requests_waiting_on_pm"])
        show("after ack goals", st["goals_to_plan"])
        self.r("request", "list")

    def test_close_edges(self):
        self.pm("sprint", "add", "Now", "--goal", "now")
        self.pm("sprint", "start", "Now")
        self.pm("sprint", "add", "Old")
        self.pm("task", "add", "before", "Before", "--sprint", "Old")
        rid = self.add_request("big goal")
        self.r("request", "result", str(rid), "--data", json.dumps(
            {"goal": {"title": "Big"}}))
        self.r("request", "close", str(rid), "--status", "planned",
               "--sprint", "Nope")
        self.r("request", "close", str(rid), "--status", "declined",
               "--sprint", "Old")
        self.r("request", "close", str(rid), "--status", "planned",
               "--sprint", "Old")
        self.r("request", "show", str(rid))
        self.r("--json", "request", "show", str(rid))
        self.pm("task", "add", "later", "Later", "--sprint", "Old")
        self.r("request", "close", str(rid), "--status", "planned",
               "--sprint", "Now")
        self.r("request", "close", str(rid), "--status", "planned",
               "--sprint", "Old")
        self.r("request", "show", str(rid))
        self.r("request", "close", str(rid), "--status", "declined")
        self.r("request", "show", str(rid))
        self.r("status")

    def plan(self, rid, sprint="Offline", tasks=("cache", "queue")):
        self.pm("request", "ack", str(rid), "Planning this as a sprint.")
        self.pm("sprint", "add", sprint, "--goal", "Offline mode")
        prev = None
        for slug in tasks:
            argv = ["task", "add", slug, "Do " + slug, "--sprint", sprint,
                    "--label", "from-user", "--priority", "P1", "--detail",
                    "Build. Done when tested."]
            if prev:
                argv += ["--dep", prev]
            self.pm(*argv)
            prev = slug
        self.pm("request", "reply", str(rid), "Planned as sprint %s." % sprint)
        return self.r("request", "close", str(rid), "--status", "planned",
                      "--sprint", sprint)

    def test_undo_and_card(self):
        self.use_fake_assistant()
        self.pm("sprint", "add", "Now", "--goal", "now")
        self.pm("sprint", "start", "Now")
        a = self.add_request("Offline please [goal]", True)
        b = self.add_request("Another offline [goal]", True)
        self.plan(a)
        self.serve()
        reqs = self.api("GET", "/api/requests?project=demo")
        show("api requests", reqs)
        show("inbox", [i for i in self.api(
            "GET", "/api/inbox?project=demo&limit=50")["items"]
            if i["key"].startswith("request:")])
        show("undo a", self.api("POST", "/api/requests/demo/%d/undo" % a,
                                {}))
        self.r("sprint", "list")
        self.r("request", "show", str(a))
        self.r("--json", "status")
        show("undo b", self.api("POST", "/api/requests/demo/%d/undo" % b,
                                {}))
        self.r("request", "show", str(b))
        self.r("request", "list", "--waiting")
        show("feed a", self.request_rows(a))
        show("feed b", self.request_rows(b))

    def goal_req(self, body="goal"):
        rid = self.add_request(body)
        self.pm("request", "result", str(rid), "--data", json.dumps(
            {"goal": {"title": "Goal " + body}}))
        return rid

    def test_two_goals_one_sprint(self):
        self.pm("sprint", "add", "Now")
        self.pm("sprint", "start", "Now")
        a, b = self.goal_req("a"), self.goal_req("b")
        self.pm("sprint", "add", "X", "--goal", "both")
        for s in ("a1", "a2"):
            self.pm("task", "add", s, s, "--sprint", "X", "--label",
                    "from-user")
        self.r("request", "close", str(a), "--status", "planned",
               "--sprint", "X")
        for s in ("b1",):
            self.pm("task", "add", s, s, "--sprint", "X", "--label",
                    "from-user")
        self.r("request", "close", str(b), "--status", "planned",
               "--sprint", "X")
        self.serve()
        show("undo b", self.api("POST", "/api/requests/demo/%d/undo" % b,
                                {})["undo"])
        self.r("sprint", "show", "X")
        self.r("request", "show", str(a))

    def test_replan(self):
        self.pm("sprint", "add", "Now")
        self.pm("sprint", "start", "Now")
        a = self.goal_req("a")
        self.pm("sprint", "add", "A")
        self.pm("task", "add", "a1", "a1", "--sprint", "A")
        self.r("request", "close", str(a), "--status", "planned",
               "--sprint", "A")
        self.pm("sprint", "add", "B")
        self.pm("task", "add", "b1", "b1", "--sprint", "B")
        self.r("request", "close", str(a), "--status", "planned",
               "--sprint", "B")
        self.r("--json", "request", "show", str(a))
        self.serve()
        show("undo", self.api("POST", "/api/requests/demo/%d/undo" % a,
                              {})["undo"])
        self.r("sprint", "list")
        self.r("task", "list")

    def test_malformed_goals(self):
        long = "T" * 121
        cases = [
            {"goal": "Offline mode"}, {"goal": ["x"]}, {"goal": {}},
            {"goal": None}, {"goal": ""}, {"goal": {"title": ""}},
            {"goal": {"title": "   "}}, {"goal": {"title": 5}},
            {"goal": {"title": long}}, {"goal": {"title": "T" * 120}},
            {"goal": {"title": "a\n\tb  c"}},
            {"goal": {"title": "x", "outline": "one"}},
            {"goal": {"title": "x", "outline": [""] * 20}},
            {"goal": {"title": "x", "outline": ["s"] * 16}},
            {"goal": {"title": "x", "outline": [1]}},
            {"goal": {"title": "x", "outline": {"a": 1}}},
            {"goal": {"title": "x", "constraints": ["c"] * 11}},
            {"goal": {"title": "x", "outcome": "o" * 1001}},
            {"goal": {"title": "x", "steps": []}},
            {"goal": False}, {"goal": 0}, {"goal": []},
            {"goal": {"title": "x"}, "understood": ""},
            {"goal": {"title": "x"}, "instructions": ["do y"]},
            {"goal": {"title": "x"}, "answer": "an answer"},
            {"goal": {"title": "x"}, "tasks": []},
        ]
        for c in cases:
            rid = self.add_request("goal probe")
            code, out, err = self.run_pm("--json", "request", "result",
                                         str(rid), "--data", json.dumps(c))
            v = self.j("request", "show", str(rid))
            show("%s -> %d" % (json.dumps(c)[:90], code),
                 (out + err)[:300] + "\n  status=%s label=%s goal=%s" % (
                     v["request"]["status"], v["label"],
                     json.dumps(v["goal"])[:150]))

    def test_usage_errors(self):
        import subprocess
        from tests.qa.test_cli_sprint9 import PM
        R = "Zx9kQ2mPw7vLr4Tb"
        KEY = "ghp_" + "a1B2" * 9
        self.pm("task", "add", "a", "A")
        cases = [
            ["task", "add", "b", "B", "--detial", R],
            ["task", "add", "b", "B", "extra", R],
            ["task", "add", "b", "B", KEY],
            [KEY],
            ["request", "close", "1", "--status", R],
            ["squad", "add", "api", "--lead-sesion=" + R],
            ["task", "update", "a", "--pasword", "hunter2"],
            ["task", "update", "a", "--sprint"],
            ["sprint", "delete", "x", "--forse", R],
            ["comment", "add", "a", "--author", "worker", R, R + "2"],
        ]
        for py in ("/usr/bin/python3", sys.executable):
            for argv in cases:
                for j in ([], ["--json"]):
                    p = subprocess.run([py, PM] + j + argv, cwd=self.repo,
                                       env=self.env, capture_output=True,
                                       text=True)
                    show("%s %s %s -> %d" % (py, j, argv, p.returncode),
                         p.stdout + p.stderr)

    def test_sprint_delete(self):
        self.pm("milestone", "add", "M")
        self.pm("sprint", "add", "E", "--goal", "empty")
        self.pm("sprint", "add", "InM", "--milestone", "M")
        self.pm("sprint", "add", "T")
        self.pm("task", "add", "t1", "T1", "--sprint", "T")
        self.pm("sprint", "add", "C")
        self.pm("sprint", "start", "C")
        self.pm("sprint", "close", "C")
        self.pm("sprint", "add", "A")
        self.pm("sprint", "start", "A")
        self.pm("sprint", "add", "Up")
        self.pm("sprint", "update", "Up", "--health", "on-track",
                "--text", "x")
        for name in ("E", "InM", "T", "A", "C", "Up", "Nope", "", "e"):
            self.r("sprint", "delete", name)
            self.r("--json", "sprint", "delete", name)
        self.r("milestone", "show", "M")
        self.r("sprint", "list")
        show("events", self.events("sprint_delete"))


if __name__ == "__main__":
    unittest.main()
