"""QA of Sprint 13's CLI fixes (qa-s13-cli): the re-test of the Sprint 12
CLI bugs cli-fixes-s12 (53e8080) fixed, board-leftovers-6's request close
row (2f4b40a), and the regressions most likely from them: ``pm request
list`` at 0/1/50/51/120 requests with every filter, ``pm request close`` in
every status with the Activity feed (static/feed.js in Node) and the Inbox,
and duplicate counts across every counter.

Every test runs the worktree's ``bin/pm`` in a subprocess against a
throwaway ``PM_DB``/``PM_HOME``/``HOME`` and a throwaway git repo (the
``S10Case`` fixture); servers are ``pm serve --port 0`` on that DB, never
the live board on port 8765 or the real DB, ~/.servicepm/pm.db (the old
~/.claude/pm/pm.db is frozen; the guards refuse both). tests/fake_assistant.py
is ``claude`` where a request needs the assistant. Board JS (feed.js,
sprint.js, insights-geom.js) runs in Node on real API data.

Run from the repo root:
    python3 -m unittest discover -s tests/qa -t . -p 'test_cli_sprint13.py'

Report: docs/qa/sprint-13/cli.md. Bugs found here are expectedFailure tests
naming their slug.
"""

import json
import os
import re
import subprocess
import tempfile
import shutil
import unittest

from tests.qa.test_cli_sprint9 import read
from tests.qa.test_cli_sprint10 import NODE, S10Case
from tests.qa.test_cli_sprint11 import FakeAssistantMixin, run_feed
from tests.qa.test_cli_sprint12 import SPRINT_RUN, ApiMixin

ROW_RE = re.compile(r"^#(\d+)  ", re.M)


class Base(S10Case, ApiMixin, FakeAssistantMixin):
    def setUp(self):
        super().setUp()
        self.init_project()

    # ------------------------------------------------------------ helpers
    def feed(self):
        """``(events, {id: (inFeed, sentence)})`` of /api/events through
        the real feed.js in Node (with task titles, as the board has)."""
        evs = self.api("GET", "/api/events?project=demo&limit=500")["events"]
        titles = {t["id"]: t["title"] for t in self.api(
            "GET", "/api/tasks?project=demo")["tasks"]}
        for e in evs:
            e["title"] = titles.get(e.get("task_id"))
        return evs, run_feed(evs)

    def request_rows(self, rid):
        """The feed rows shown for request ``rid``: [(kind, data, text)]."""
        evs, feed = self.feed()
        return [(e["kind"], e["data"], feed[e["id"]][1]) for e in evs
                if e["kind"].startswith("request")
                and e["data"].get("request") == rid and feed[e["id"]][0]]

    def inbox_item(self, rid):
        inbox = self.api("GET", "/api/inbox?project=demo&limit=500")
        items = [i for i in inbox["items"] if i["key"] == "request:%d" % rid]
        self.assertEqual(len(items), 1, [i["key"] for i in inbox["items"]])
        return items[0]

    def add_request(self, text, assistant=False):
        argv = ("request", "add", text) + (() if assistant else
                                           ("--no-assistant",))
        rid = self.j(*argv)["request"]["id"]
        if assistant:
            self.settle(rid)
        return rid


# ===================================================== the fixed bugs, re-tested

class RetestFixedBugs(Base):
    """Each Sprint 13 fix by the steps of its own bug's detail."""

    def test_request_list_stops_at_50(self):
        # qa-bug-request-list-stops-at-50: 52 requests --no-assistant;
        # pm request list --json and text; the panel's last line.
        for i in range(52):
            self.pm("request", "add", "Request %d" % i, "--no-assistant")
        d = self.j("request", "list")
        self.assertEqual(len(d["requests"]), 52)
        self.assertEqual(d["more"], 0)
        text = self.pm("request", "list")
        self.assertEqual(len(ROW_RE.findall(text)), 52)
        self.assertNotIn("not listed", text)
        self.serve()
        api = self.api("GET", "/api/requests?project=demo")
        self.assertEqual(len(api["requests"]) + api["older"]["count"], 52)
        self.assertEqual(api["older"]["count"], 2)
        self.assertIn("pm request list shows them all",
                      read("pmtool", "static", "requests.js"))

    @unittest.skipUnless(NODE, "node is not installed")
    def test_request_close_no_feed_row(self):
        # qa-bug-request-close-no-feed-row: the assistant planned it; close
        # --status planned; one row for the PM's close.
        self.use_fake_assistant()
        rid = self.add_request("Rename the Done lane", assistant=True)
        self.assertEqual(self.j("request", "show", str(rid))["request"][
            "status"], "planned")
        self.pm("request", "close", str(rid), "--status", "planned")
        self.serve()
        rows = self.request_rows(rid)
        closed = [r for r in rows if "closed" in r[2]]
        self.assertEqual([r[2] for r in closed],
                         ["Request %d closed as planned" % rid], rows)
        self.assertEqual(closed[0][1].get("via"), "close")
        self.assertFalse([r for r in rows if "The PM replied" in r[2]], rows)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_inbox_close_says_pm_replied(self):
        # qa-bug-inbox-close-says-pm-replied: planned by the assistant,
        # closed --status declined; the Inbox item says no reply.
        self.use_fake_assistant()
        rid = self.add_request("Rename the Done lane", assistant=True)
        self.pm("request", "close", str(rid), "--status", "declined")
        self.serve()
        item = self.inbox_item(rid)
        self.assertNotIn("The PM replied", item["summary"])
        self.assertIsNone(item.get("pm_heard"))
        for ev in item["events"]:
            self.assertNotIn("The PM replied", ev["summary"])
        v = self.j("request", "show", str(rid))
        self.assertIsNone(v["pm_heard"])
        self.assertEqual(v["pm_replies"], [])
        # The note is still in the thread, as kind close.
        self.assertEqual([m["kind"] for m in v["messages"]
                          if m["author"] == "pm"], ["close"])
        self.assertIn("pm (", self.pm("request", "show", str(rid)))

    def test_readme_milestones_reorder(self):
        # qa-bug-readme-milestones-reorder: the Settings > Milestones
        # paragraph and the API table (in README_AGENTS.md since
        # readme-split-humans-agents; qa-s14-tidy).
        readme = read("README_AGENTS.md")
        self.assertNotIn("can't be reordered", readme)
        self.assertRegex(readme, r"Move up.{0,40}Move down|Move up / Move "
                                 r"down")
        self.assertIn("/api/milestones/<project>/<id>/move", readme)
        self.assertIn("pm milestone move NAME", readme)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_reopened_duplicate_in_milestone_progress(self):
        # reopened-duplicate-in-milestone-progress: a reopened duplicate in
        # a milestone's sprint; the strip and the milestone line agree.
        self.pm("milestone", "add", "M")
        self.pm("sprint", "add", "S1", "--milestone", "M")
        self.pm("sprint", "start", "S1")
        for s in "abc":
            self.pm("task", "add", s, s.upper(), "--sprint", "S1")
        self.pm("task", "move", "a", "done")
        self.pm("task", "relate", "b", "duplicate", "a")
        self.pm("task", "move", "b", "backlog")
        self.serve()
        m = self.j("milestone", "show", "M")
        strip = Counters(self).strip()["S1"]["count"]
        self.assertEqual((m["tasks"]["total"], m["tasks"]["done"]),
                         (strip["total"], strip["done"]))
        self.assertEqual(m["tasks"], {"done": 1, "total": 3, "duplicates": 0})
        st = self.j("stats", "--sprint", "S1")["totals"]
        self.assertEqual((st["total"], st["done"], st["duplicates"]),
                         (3, 1, 0))

    @unittest.skipUnless(NODE, "node is not installed")
    def test_close_on_a_waiting_request_one_row(self):
        # activity-feed-pm-request-close-on-a-waiting-requ: a request
        # waiting on the PM, pm request close; one row, not two.
        rid = self.add_request("Please look at the export")
        self.assertTrue(self.j("request", "show", str(rid))["pm_waiting"])
        self.pm("request", "close", str(rid), "--status", "planned")
        self.serve()
        rows = self.request_rows(rid)
        self.assertEqual([r[2] for r in rows if r[0] != "request_add"],
                         ["Request %d closed as planned" % rid], rows)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_leftovers_dur_short_in_days(self):
        # leftovers-from-board-leftovers-5 item 5 (durShort shows long
        # times as hours). Items 2 and 4 are re-run in test_cli_sprint12
        # (SprintMilestonesCli.test_remove_and_move, SprintMilestonesApi,
        # ServeEnsureAndToken.test_status_on_a_hung_server_is_quick);
        # items 1, 3 and 6 are the board's (qa-s13-board).
        tmp = tempfile.mkdtemp(dir=self.tmp)
        with open(os.path.join(tmp, "g.mjs"), "w") as f:
            f.write(read("pmtool", "static", "insights-geom.js"))
        with open(os.path.join(tmp, "run.mjs"), "w") as f:
            f.write('const { durShort } = await import("./g.mjs");\n'
                    'console.log(JSON.stringify([5, 600, 3600, 5400, 86400, '
                    '172800, 216 * 3600, 777600 + 3 * 3600, null]'
                    '.map(durShort)));\n')
        p = subprocess.run([NODE, os.path.join(tmp, "run.mjs")],
                           capture_output=True, text=True, timeout=60,
                           cwd=tmp)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout),
                         ["5s", "10m", "1h", "1h 30m", "24h", "2d", "9d",
                          "9d 3h", "–"])


# ========================================================== pm request list

class RequestList(Base):
    """pm request list (text and --json) at 0, 1, 50, 51 and 120 requests,
    --limit, --status and --waiting/--open; GET /api/requests and the
    Requests panel's line against it."""

    def check_all(self, n):
        d = self.j("request", "list")
        ids = [r["id"] for r in d["requests"]]
        self.assertEqual(ids, list(range(n, 0, -1)))  # every one, newest first
        self.assertEqual(d["more"], 0)
        text = self.pm("request", "list")
        self.assertEqual([int(x) for x in ROW_RE.findall(text)], ids)
        self.assertNotIn("not listed", text)
        if n == 0:
            self.assertEqual(text.strip(), "no requests")
        return d

    def add(self, upto):
        have = len(self.j("request", "list")["requests"])
        for i in range(have, upto):
            self.pm("request", "add", "Request %d" % (i + 1), "--no-assistant")

    def test_counts_0_1_50_51_120(self):
        self.check_all(0)
        self.assertEqual(self.j("request", "list", "--waiting")["requests"],
                         [])
        self.assertEqual(self.pm("request", "list", "--waiting").strip(),
                         "no requests waiting on the PM")
        for n in (1, 50, 51, 120):
            with self.subTest(n=n):
                self.add(n)
                self.check_all(n)
                w = self.j("request", "list", "--waiting")
                self.assertEqual(len(w["requests"]), n)
                self.assertEqual(w["requests"], self.j("request", "list",
                                                       "--open")["requests"])
                self.assertTrue(w["waiting"] and w["open"])
        # --limit at 120: the newest N and a line saying how many more.
        d = self.j("request", "list", "--limit", "50")
        self.assertEqual([r["id"] for r in d["requests"]],
                         list(range(120, 70, -1)))
        self.assertEqual(d["more"], 70)
        text = self.pm("request", "list", "--limit", "50")
        self.assertEqual(len(ROW_RE.findall(text)), 50)
        self.assertTrue(text.rstrip().endswith(
            "70 older requests not listed: raise --limit (now 50) or drop it "
            "to list them all."), text[-300:])
        self.assertIn("1 older request not listed", self.pm(
            "request", "list", "--limit", "119"))
        self.assertEqual(self.j("request", "list", "--limit", "120")["more"],
                         0)
        self.assertEqual(self.j("request", "list", "--limit", "500")["more"],
                         0)
        self.assertIn("at least 1", self.fails("request", "list", "--limit",
                                               "0"))
        self.assertIn("doesn't go with --open", self.fails(
            "request", "list", "--waiting", "--limit", "5"))
        code, _, err = self.run_pm("request", "list", "--limit", "x")
        self.assertEqual(code, 2)
        self.assertIn("invalid int", err)
        # --status: close some, filter, filter with --limit.
        for rid, st in ((3, "declined"), (5, "declined"), (7, "answered"),
                        (9, "planned")):
            self.pm("request", "close", str(rid), "--status", st)
        dec = self.j("request", "list", "--status", "declined")
        self.assertEqual([r["id"] for r in dec["requests"]], [5, 3])
        self.assertEqual(dec["more"], 0)
        lim = self.j("request", "list", "--status", "declined", "--limit",
                     "1")
        self.assertEqual(([r["id"] for r in lim["requests"]], lim["more"]),
                         ([5], 1))
        self.assertEqual(len(self.j("request", "list", "--status", "new")[
            "requests"]), 116)
        self.assertEqual(self.pm("request", "list", "--status",
                                 "working").strip(), "no requests")
        code, _, err = self.run_pm("request", "list", "--status", "declined",
                                   "--waiting")
        self.assertEqual(code, 2)
        self.assertIn("not allowed with", err)
        # The closed ones no longer wait.
        self.assertEqual(len(self.j("request", "list", "--waiting")[
            "requests"]), 116)
        # The board: 50 rows + older; "pm request list shows them all"
        # holds: its rows are the CLI's newest 50, and "K need you" (waiting
        # on the user's answer, or failed; not waiting on the PM) is what
        # the full CLI list holds past them.
        self.serve()
        api = self.api("GET", "/api/requests?project=demo")
        self.assertEqual(len(api["requests"]), 50)
        self.assertEqual(api["older"]["count"], 70)
        cli = self.j("request", "list")["requests"]
        self.assertEqual(len(api["requests"]) + api["older"]["count"],
                         len(cli))
        self.assertEqual([r["id"] for r in api["requests"]],
                         [r["id"] for r in cli[:50]])
        self.assertEqual(api["older"]["need_you"], sum(
            1 for r in cli[50:] if r["phase"] in ("waiting", "failed")))


# ========================================================= pm request close

@unittest.skipUnless(NODE, "node is not installed")
class RequestClose(Base):
    """pm request close for every status, on a waiting and a non-waiting
    request, in the status it already had, twice, with --task, on an
    unknown id; the feed (one row per close, no 'The PM replied' unless the
    PM replied) and the Inbox item."""

    def closed_text(self, rid, st, linked=0):
        return "Request %d closed%s%s" % (
            rid, "" if st == "declined" else " as " + st,
            ", %d task%s linked" % (linked, "" if linked == 1 else "s")
            if linked else "")

    def test_every_status_waiting_or_not(self):
        cases = {}
        for st in ("planned", "declined", "answered"):
            w = self.add_request("Waiting, close as " + st)
            n = self.add_request("Acked, close as " + st)
            self.pm("request", "ack", str(n))
            self.assertTrue(self.j("request", "show", str(w))["pm_waiting"])
            self.assertFalse(self.j("request", "show", str(n))["pm_waiting"])
            for rid in (w, n):
                out = self.pm("request", "close", str(rid), "--status", st)
                self.assertEqual(out.strip(), "closed request #%d as %s"
                                 % (rid, st))
                v = self.j("request", "show", str(rid))
                self.assertEqual(v["request"]["status"], st)
                self.assertIsNone(v["pm_waiting"])
            cases[w] = (st, False)
            cases[n] = (st, True)   # the ack is a reply of the PM's
        self.serve()
        evs, feed = self.feed()
        for rid, (st, replied) in cases.items():
            with self.subTest(request=rid, status=st, replied=replied):
                rows = [(e["kind"], feed[e["id"]][1]) for e in evs
                        if e["kind"].startswith("request")
                        and e["data"].get("request") == rid
                        and feed[e["id"]][0]]
                closes = [r for r in rows if "closed" in r[1]]
                self.assertEqual(closes, [("request_update",
                                           self.closed_text(rid, st))], rows)
                said = [r for r in rows if "The PM replied" in r[1]]
                self.assertEqual(len(said), 1 if replied else 0, rows)
                item = self.inbox_item(rid)
                self.assertEqual("The PM replied" in item["summary"], replied,
                                 item["summary"])
                self.assertEqual(item.get("pm_heard"),
                                 "replied" if replied else None)
                # Each Inbox event reads as its feed row.
                for ie in item["events"]:
                    if ie["id"] in feed:
                        self.assertEqual(ie["summary"], feed[ie["id"]][1])
                row = [r for r in self.j("request", "list")["requests"]
                       if r["id"] == rid][0]
                self.assertEqual(row["pm_replied"], replied)
                self.assertFalse(row["waiting_on_pm"])

    def test_twice_same_status_task_and_errors(self):
        a = self.add_request("Close me twice")
        self.pm("request", "close", str(a), "--status", "declined")
        self.pm("request", "close", str(a), "--status", "declined")
        b = self.add_request("Change my mind")
        self.pm("request", "close", str(b), "--status", "declined")
        self.pm("request", "close", str(b), "--status", "answered")
        self.pm("task", "add", "t1", "Linked one")
        self.pm("task", "add", "t2", "Linked two")
        c = self.add_request("With tasks")
        out = self.j("request", "close", str(c), "--status", "planned",
                     "--task", "t1", "--task", "t2", "--task", "t1")
        self.assertEqual(out["request"]["task_slugs"], ["t1", "t2"])
        # One close note only (the first close; the request then stops
        # waiting), and the thread keeps it.
        notes = [m for m in self.j("request", "show", str(a))["messages"]
                 if m["kind"] == "close"]
        self.assertEqual(len(notes), 1)
        before = len(self.events())
        for argv in (("999",), ("abc",), ("0",), (str(c), "--task", "nope")):
            with self.subTest(argv=argv):
                code, out, err = self.run_pm("--json", "request", "close",
                                             argv[0], "--status", "planned",
                                             *argv[1:])
                self.assertNotEqual(code, 0, out)
                doc = json.loads(out)
                self.assertIn(argv[-1], doc["error"])
                code, _, err = self.run_pm("request", "close", argv[0],
                                           "--status", "planned", *argv[1:])
                self.assertIn("pm: error:", err)
                self.assertNotIn("Traceback", err)
        code, _, err = self.run_pm("request", "close", str(c), "--status",
                                   "new")
        self.assertEqual(code, 2)
        self.assertIn("invalid choice", err)
        self.assertEqual(len(self.events()), before)  # refusals wrote nothing
        self.serve()
        rows = self.request_rows(a)
        self.assertEqual([r[2] for r in rows if "closed" in r[2]],
                         [self.closed_text(a, "declined")] * 2, rows)
        rows = self.request_rows(b)
        self.assertEqual([r[2] for r in rows if "closed" in r[2]],
                         [self.closed_text(b, "declined"),
                          self.closed_text(b, "answered")], rows)
        rows = self.request_rows(c)
        self.assertEqual([r[2] for r in rows if "closed" in r[2]],
                         [self.closed_text(c, "planned", 2)], rows)
        for rid in (a, b, c):
            self.assertNotIn("The PM replied", self.inbox_item(rid)[
                "summary"])

    def test_assistant_statuses_closed_as_they_are(self):
        # Already in the closing status: planned (filed a task) and
        # answered ([instruction]); each still gets exactly its close row.
        self.use_fake_assistant()
        p = self.add_request("Rename the Done lane", assistant=True)
        i = self.add_request("[instruction] pause the export work",
                             assistant=True)
        got = {rid: self.j("request", "show", str(rid))["request"]["status"]
               for rid in (p, i)}
        self.assertEqual(got[p], "planned")
        st_i = got[i]
        self.pm("request", "close", str(p), "--status", "planned")
        self.pm("request", "close", str(i), "--status", st_i
                if st_i in ("planned", "declined", "answered") else "answered")
        self.serve()
        for rid, st in ((p, "planned"), (i, st_i if st_i in (
                "planned", "declined", "answered") else "answered")):
            with self.subTest(request=rid, status=st):
                rows = self.request_rows(rid)
                self.assertEqual([r[2] for r in rows if "closed" in r[2]],
                                 [self.closed_text(rid, st)], rows)
                self.assertFalse([r for r in rows
                                  if "The PM replied" in r[2]], rows)
                item = self.inbox_item(rid)
                self.assertNotIn("The PM replied", item["summary"])

    def test_reply_then_close(self):
        rid = self.add_request("Reply first")
        self.pm("request", "reply", str(rid), "On it, filing a task.")
        self.pm("request", "close", str(rid), "--status", "planned")
        v = self.j("request", "show", str(rid))
        self.assertEqual(v["pm_heard"], "replied")
        self.assertEqual([r["body"] for r in v["pm_replies"]],
                         ["On it, filing a task."])
        # No close note: the reply had already stopped it waiting.
        self.assertEqual([m["kind"] for m in v["messages"]
                          if m["author"] == "pm"], ["text"])
        self.serve()
        rows = self.request_rows(rid)
        texts = [r[2] for r in rows if r[0] != "request_add"]
        self.assertEqual(texts.count(self.closed_text(rid, "planned")), 1,
                         rows)
        self.assertEqual(len([t for t in texts if "The PM replied" in t]), 1,
                         rows)
        item = self.inbox_item(rid)
        self.assertTrue(item["summary"].endswith("The PM replied"),
                        item["summary"])


# ============================================ duplicate counts, every counter

class Counters:
    """Every counter for one sprint: ``{name: (total, done, duplicates)}``
    (duplicates None where the counter doesn't report them)."""

    def __init__(self, case):
        self.c = case

    def strip(self):
        from tests.test_sprint_carried import CORE, RUNS
        c = self.c
        sprints = c.api("GET", "/api/sprints?project=demo")["sprints"]
        tasks = c.api("GET", "/api/tasks?project=demo")["tasks"]
        tmp = tempfile.mkdtemp(dir=c.tmp)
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
        c.assertEqual(p.returncode, 0, p.stderr)
        shutil.rmtree(tmp, True)
        return json.loads(p.stdout)

    def of(self, sprint, milestone=None):
        c = self.c
        out = {}
        show = c.j("sprint", "show", sprint)
        out["pm sprint show"] = (sum(show["counts"].values()),
                                 show["counts"]["done"], show["duplicates"])
        text = [l for l in c.pm("sprint", "show", sprint).splitlines()
                if l.startswith("  ") and " backlog, " in l][0]
        m = re.search(r"(\d+) done(?:, (\d+) duplicates? left out)?$", text)
        out["pm sprint show (text)"] = (None, int(m.group(1)),
                                        int(m.group(2) or 0))
        row = [s for s in c.j("sprint", "list")["sprints"]
               if s["name"] == sprint][0]
        out["pm sprint list"] = (sum(row["counts"].values()),
                                 row["counts"]["done"], row["duplicates"])
        line = [l for l in c.pm("sprint", "list").splitlines()
                if l.strip().startswith(sprint + " (")][0]
        m = re.search(r"(\d+) task\(s\), (\d+) done(?:, (\d+) duplicates? "
                      r"left out)?", line)
        out["pm sprint list (text)"] = (int(m.group(1)), int(m.group(2)),
                                        int(m.group(3) or 0))
        st = c.j("stats", "--sprint", sprint)["totals"]
        out["pm stats"] = (st["total"], st["done"], st["duplicates"])
        ins = [s for s in c.api("GET", "/api/insights?project=demo&sprint="
                                + sprint.replace(" ", "%20"))["sprints"]
               if s["name"] == sprint][0]
        out["/api/insights"] = (ins["tasks"], ins["done"], ins["duplicates"])
        if milestone:
            ms = c.j("milestone", "show", milestone)
            srow = [s for s in ms["sprints"] if s["name"] == sprint][0]
            out["pm milestone show (sprint row)"] = (srow["total"],
                                                     srow["done"], None)
        strip = self.strip()[sprint]
        out["sprint.js countTasks"] = (strip["count"]["total"],
                                       strip["count"]["done"], None)
        out["_carried"] = strip["carried"]
        return out


@unittest.skipUnless(NODE, "node is not installed")
class DuplicateCounts(Base):
    """Duplicates open (reopened), done, done again, moved between sprints
    and milestones; every counter against one expected count."""

    ONE_RULE = ("pm sprint show", "pm sprint list", "pm sprint list (text)",
                "pm stats", "/api/insights", "pm milestone show (sprint row)",
                "sprint.js countTasks")

    def setUp(self):
        super().setUp()
        pm = self.pm
        pm("milestone", "add", "M1")
        pm("milestone", "add", "M2")
        pm("sprint", "add", "S1", "--milestone", "M1")
        pm("sprint", "add", "S2", "--milestone", "M2")
        pm("sprint", "add", "S3")
        pm("sprint", "start", "S1")
        for s in "abcdefgh":
            pm("task", "add", s, s.upper(), "--sprint", "S1")
        pm("task", "move", "a", "done")
        pm("task", "relate", "b", "duplicate", "a")    # done duplicate
        pm("task", "move", "c", "in_progress")
        pm("task", "relate", "d", "duplicate", "c")    # dup of an open task
        pm("task", "move", "e", "review")
        pm("task", "relate", "g", "duplicate", "a")
        self.serve()
        self.counters = Counters(self)
        self.log = []

    def agree(self, step, sprint, milestone, want):
        got = self.counters.of(sprint, milestone)
        self.log.append((step, sprint, got))
        for name in self.ONE_RULE:
            if name not in got:
                continue
            exp = tuple(w if g is not None else None
                        for w, g in zip(want, got[name]))
            self.assertEqual(got[name], exp, "%s: %s on %s: %s" % (
                step, name, sprint, got))
        t = got["pm sprint show (text)"]
        self.assertEqual(t[1:], want[1:], (step, got))
        return got

    def milestone(self, name, want):
        ms = self.j("milestone", "show", name)
        self.assertEqual(ms["tasks"], dict(zip(("total", "done", "duplicates"),
                                               want)), (name, ms))
        lst = [m for m in self.j("milestone", "list")["milestones"]
               if m["name"] == name][0]
        self.assertEqual(lst["tasks"], ms["tasks"])
        text = self.pm("milestone", "show", name)
        self.assertRegex(text, r"\b%d of %d tasks? done" % (want[1], want[0]))
        if want[2]:
            self.assertIn("closed as duplicates (not counted): %d" % want[2],
                          text)
        return ms

    def test_open_done_reopened_moved(self):
        # S1: a done; b, d, g done duplicates; c, e, f, h open.
        self.agree("start", "S1", "M1", (5, 1, 3))
        self.milestone("M1", (5, 1, 3))
        self.assertIn("1 done, 3 duplicates left out",
                      self.pm("sprint", "show", "S1"))
        burn = self.api("GET", "/api/x/burnup?project=demo&sprint=S1")
        self.assertEqual((burn["totals"]["scope"], burn["totals"]["completed"]),
                         (5, 1))
        # Reopen b and h-as-duplicate: open duplicates count again.
        self.pm("task", "move", "b", "in_progress")
        self.pm("task", "relate", "h", "duplicate", "a")
        self.pm("task", "move", "h", "backlog")
        self.agree("reopened", "S1", "M1", (6, 1, 2))
        self.milestone("M1", (6, 1, 2))
        # Move the done duplicate d and the reopened b to S2 (milestone M2).
        self.pm("task", "update", "d", "--sprint", "S2")
        self.pm("task", "update", "b", "--sprint", "S2")
        self.agree("moved to S2", "S1", "M1", (5, 1, 1))
        self.agree("moved to S2", "S2", "M2", (1, 0, 1))
        self.milestone("M1", (5, 1, 1))
        self.milestone("M2", (1, 0, 1))
        # S2 moved to milestone M1: M1 holds both sprints.
        self.pm("sprint", "set", "S2", "--milestone", "M1")
        self.milestone("M1", (6, 1, 2))
        self.milestone("M2", (0, 0, 0))
        # b done again: a done duplicate again, out of every count.
        self.pm("task", "move", "b", "done")
        self.agree("b done again", "S2", "M1", (0, 0, 2))
        self.milestone("M1", (5, 1, 3))
        # pm sprint close: the retro; the closed sprint's counters.
        retro = self.j("sprint", "close", "S1", "--carry-to", "S2")
        self.assertEqual(retro["done"], ["a"])
        self.assertEqual(sorted(retro["carried"]), ["c", "e", "f", "h"])
        self.assertEqual(retro["duplicates"], ["g"])
        self.assertIn("Closed as duplicates: g", self.pm("sprint", "show",
                                                         "S1"))
        got = self.agree("closed", "S1", "M1", (1, 1, 1))
        # The strip of a closed sprint adds what it carried over: as the
        # burn-up's scope at the close and the retro's done + carried.
        burn = self.api("GET", "/api/x/burnup?project=demo&sprint=S1")
        self.assertEqual(got["sprint.js countTasks"][0] + got["_carried"],
                         burn["totals"]["scope"])
        self.assertEqual(burn["totals"]["scope"],
                         len(retro["done"]) + len(retro["carried"]))
        self.assertEqual(burn["totals"]["completed"], len(retro["done"]))
        ins_all = {s["name"]: s for s in self.api(
            "GET", "/api/insights?project=demo&range=all")["sprints"]}
        self.assertEqual((ins_all["S1"]["tasks"], ins_all["S1"]["done"],
                          ins_all["S1"]["duplicates"]), (1, 1, 1))
        self.agree("carried", "S2", "M1", (4, 0, 2))
        self.pm("sprint", "start", "S2")
        burn2 = self.api("GET", "/api/x/burnup?project=demo&sprint=S2")
        self.assertEqual(burn2["totals"]["scope"], 4)
        self.milestone("M1", (5, 1, 3))
        # A done duplicate reopened after its sprint closed: the live
        # counters take it back; the retro is the close's record.
        self.pm("task", "move", "g", "backlog")
        got = self.agree("g reopened after close", "S1", "M1", (2, 1, 0))
        self.assertEqual(self.j("sprint", "show", "S1")["retro"][
            "duplicates"], ["g"])
        self.milestone("M1", (6, 1, 2))
        burn = self.api("GET", "/api/x/burnup?project=demo&sprint=S1")
        self.log.append(("g reopened after close", "burn-up S1",
                         burn["totals"]))
        # Scope: the strip (2 in S1 + 4 carried) and the burn-up agree. Done:
        # the burn-up is as of the close, the strip is now (g is open), so
        # they differ by that rule. The burn-up used to count g, closed as a
        # duplicate at the close, as completed then (2) where the retro said
        # 1 done (triage #58 from qa-s13-cli, task
        # burnup-duplicate-reopened-after-close); since board-fixes-s13
        # (merge 7f4ccb3) it says 1, as the retro. Updated by qa-s14-tidy.
        self.assertEqual(got["sprint.js countTasks"][0] + got["_carried"],
                         burn["totals"]["scope"])
        self.assertEqual((burn["totals"]["scope"],
                          burn["totals"]["completed"]), (6, 1))
        self.assertEqual(self.j("sprint", "show", "S1")["retro"]["done"],
                         ["a"])
        # Moved to S3 (no milestone): out of M1.
        self.pm("task", "update", "g", "--sprint", "S3")
        self.agree("g to S3", "S3", None, (1, 0, 0))
        self.milestone("M1", (5, 1, 2))
        if os.environ.get("QA_S13_DUMP"):
            print(json.dumps(self.log, indent=1, default=str))

    def status_counts(self, sprint):
        d = self.j("status", "--sprint", sprint)
        return d["total"], d["counts"]["done"], d

    def test_pm_status_lane_counts(self):
        # pm status lists every task in its lane (the board's lanes show
        # the done duplicates in Done too); since board-fixes-s13 its head
        # line notes how many of the done are closed as duplicates
        # (cli._fmt_counts), and --json has "duplicates". Pinned by
        # qa-s14-tidy.
        total, done, d = self.status_counts("S1")
        self.assertEqual((total, done), (8, 4))
        self.assertEqual(d["duplicates"], 3)
        self.assertEqual(sorted(t["slug"] for t in d["columns"]["done"]),
                         ["a", "b", "d", "g"])
        self.assertEqual(d["milestone"]["tasks"], {"done": 1, "total": 5,
                                                   "duplicates": 3})
        lines = self.pm("status").splitlines()
        self.assertEqual(lines[0], "S1 (active)")
        self.assertTrue(lines[1].startswith(
            "Milestone M1 (open): 0 of 1 sprint closed, 1 of 5 tasks done "
            "(20%)"), lines[1])
        self.assertEqual(lines[2], "demo: 0 blocked, 1 review, 1 in "
                                   "progress, 2 backlog, 4 done (3 closed "
                                   "as duplicates)")

    # Found by qa-s13-cli: pm status counted a done duplicate as done ("4
    # done" for S1) right under its own milestone line "1 of 5 tasks done",
    # with no note on its head line. qa-bug-status-counts-done-duplicates
    # (P2); fixed in board-fixes-s13 (106a182, merge 7f4ccb3: the head line
    # now says "(3 closed as duplicates)"); marker removed by qa-s14-tidy.
    def test_pm_status_head_agrees_with_its_milestone_line(self):
        # (The exact lines are pinned in test_pm_status_lane_counts.)
        lines = self.pm("status").splitlines()
        head = lines[2]
        done = int(re.search(r"(\d+) done", head).group(1))
        ms = re.search(r"(\d+) of (\d+) tasks done", lines[1])
        self.assertTrue(done == int(ms.group(1))
                        or "duplicate" in head, (head, lines[1]))


if __name__ == "__main__":
    unittest.main()
