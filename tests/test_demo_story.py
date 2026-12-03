"""The demo story (scripts/demo_story.py): the believable project the
README's demos come from. Each board feature has content, the same
``now`` gives the same data, the history ends just before ``now``, and
seeding stays fast. No Chrome."""

import contextlib
import datetime as dt
import importlib.util
import io
import pathlib
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest

from pmtool import (comments, db, insights_store as ist, kb, milestones,
                    needs_ask, qa, relations, requests_store, roadmap as rm,
                    runs, sprint_updates, squad_messages as sm, squads,
                    triage)

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load(name):
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            name, ROOT / "scripts" / ("%s.py" % name))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[name]


story = _load("demo_story")
shots = _load("board_shots")
P = story.PROJECT
NOW = dt.datetime(2026, 11, 29, 15, 0, tzinfo=dt.timezone.utc)
# Seconds the story may take to seed (it takes well under one on an idle
# machine; the suite runs up to 8 of these processes at once).
STORY_BUDGET_S = 8.0
SEED_BUDGET_S = 2.0       # board_shots.seed(), the tests' default


def _seeded(now=NOW):
    tmp = tempfile.mkdtemp()
    conn = db.connect(pathlib.Path(tmp) / "story.db")
    story.seed_story(conn, now=now)
    return tmp, conn


class StoryShape(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp, cls.conn = _seeded()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        shutil.rmtree(cls.tmp, True)

    def tasks(self, **kw):
        return [t for t in db.list_tasks(self.conn, P)
                if all(t[k] == v for k, v in kw.items())]

    def test_one_project_with_distinct_plain_titles(self):
        self.assertEqual([p["name"] for p in db.list_projects(self.conn)], [P])
        titles = [t["title"] for t in self.tasks()]
        self.assertGreaterEqual(len(titles), 30)
        self.assertEqual(len(titles), len(set(titles)))
        for t in titles:
            self.assertNotRegex(t, r"(?i)lorem|\btask \d|\(\d\)$|demo")

    def test_sprints_milestone_and_lanes(self):
        sp = {s["name"]: s for s in db.list_sprints(self.conn, P)}
        self.assertEqual([sp[n]["status"] for n in (story.S1, story.S2,
                                                     story.S3)],
                         ["closed", "active", "planned"])
        for s in sp.values():
            self.assertTrue(s["goal"] and "work" not in s["goal"].lower(),
                            s["goal"])
        retro = sp[story.S1]["retro"]
        self.assertEqual(len(retro["done"]), 8)
        self.assertEqual(retro["carried"], ["stop-double-bookings"])
        lanes = {}
        for t in self.tasks(sprint=story.S2):
            lanes[t["status"]] = lanes.get(t["status"], 0) + 1
        self.assertEqual(set(lanes), set(db.STATUSES))
        self.assertGreater(lanes["done"], lanes["review"])
        self.assertGreater(lanes["backlog"], lanes["blocked"])
        self.assertTrue(self.tasks(sprint=story.S3))
        self.assertTrue(self.tasks(sprint=None))
        m = milestones.list_milestones(self.conn, P)
        self.assertEqual([x["name"] for x in m], [story.MILESTONE])
        self.assertEqual(len(milestones.sprints_of(self.conn, P,
                                                    m[0]["id"])), 3)
        ups = sprint_updates.list_sprint_updates(self.conn, P)
        self.assertEqual({u["sprint"] for u in ups}, {story.S1, story.S2})

    def test_squads_one_archived_and_qa(self):
        sq = {s["name"]: s for s in squads.list_squads(self.conn, P)}
        self.assertEqual(sorted(sq), ["api", "import", "qa", "web"])
        self.assertEqual([n for n, s in sq.items() if s["archived"]],
                         ["import"])
        self.assertTrue(all(s["scope"] for s in sq.values()))
        self.assertTrue(qa.settings(self.conn, P)["enabled"])
        qa_task = db.get_task(self.conn, P, qa.task_slug(story.S1))
        self.assertEqual(qa_task["status"], "done")
        merged = [e for e in db.list_events(self.conn, P, qa_task["id"],
                                            limit=100) if e["kind"] == "merge"]
        self.assertEqual(len(merged), 1)
        bugs = [t for t in self.tasks() if {"qa", "bug"} <= set(t["labels"])]
        self.assertEqual(len(bugs), 2)

    def test_needs_you_is_a_merge_and_a_decision(self):
        items = needs_ask.items(self.conn, P)["items"]
        self.assertEqual(len(items), 2, items)
        questions = [q["question"] for i in items for q in i["questions"]]
        self.assertIn("Merge this?", questions)
        choices = [i for i in items if i.get("source") == "squad"
                   or i.get("squad")]
        self.assertTrue(choices, items)

    def test_squad_thread_has_an_open_question(self):
        v = sm.view(self.conn, P, "web")
        self.assertGreaterEqual(len(v["messages"]), 3)
        self.assertEqual({m["author"] for m in v["messages"]},
                         {"you", "lead"})
        self.assertEqual(len(sm.needs_you(self.conn, P)), 1)

    def test_request_with_the_pms_reply(self):
        reqs = requests_store.list_requests(self.conn, P)
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0]["status"], "answered")
        msgs = requests_store.list_messages(self.conn, P, reqs[0]["id"])
        self.assertEqual([m["author"] for m in msgs], ["pm"])
        self.assertGreater(reqs[0]["cost_usd"], 0)

    def test_roadmap_in_every_state(self):
        v = rm.view(self.conn, P)
        self.assertTrue(v["vision"])
        msgs = rm.list_messages(self.conn, P)
        self.assertGreaterEqual(len(msgs), 5)
        states = sorted(i["state"] for i in rm.list_items(self.conn, P))
        self.assertEqual(states, ["approved", "planned", "proposed",
                                  "proposed", "removed"])
        self.assertEqual([len(v) for v in rm.linked_tasks(self.conn, P)
                          .values()], [4])

    def test_insights_run(self):
        cur = ist.current(self.conn, P)
        self.assertEqual(cur["run"]["state"], "done")
        self.assertGreater(cur["run"]["cost_usd"], 0)
        ins = {i["key"]: i for i in cur["insights"]}
        self.assertEqual(len(ins), 3)
        self.assertTrue(all(i["receipts"] for i in ins.values()))
        states = sorted((i["state"], bool(i["acted"])) for i in ins.values())
        self.assertEqual(states, [("dismissed", False), ("open", False),
                                  ("open", True)])
        asked = [q for i in ins.values() for q in i["thread"]]
        self.assertEqual([q["state"] for q in asked], ["answered"])
        filed = ins["double-booking-fixes-dont-hold"]["acted"][0]["ref"]
        self.assertIsNotNone(db.get_task(self.conn, P, filed))

    def test_knowledge_base(self):
        entries = kb.list_entries(self.conn, P)
        self.assertGreaterEqual(len(entries), 5)
        spikes = [e for e in entries if "spike" in e["tags"]]
        self.assertEqual(len(spikes), 1)
        self.assertTrue(spikes[0]["summary"].startswith("Decision:"))
        bases = set()
        for e in entries:
            for a in kb.get_entry(self.conn, P, e["slug"])["attempts"]:
                for i in range(len(a["outcomes"])):
                    bases.add(kb.outcome_basis(a, i)[0])
        self.assertEqual(bases, {"claimed", "observed"})

    def test_triage_tasks_and_runs(self):
        self.assertEqual(triage.counts(self.conn, P)["new"], 3)
        self.assertEqual(triage.counts(self.conn, P)["declined"], 1)
        tasks = self.tasks()
        self.assertTrue(any(t["parent"] for t in tasks))
        self.assertTrue(any(t["depends_on"] for t in tasks))
        self.assertTrue(any(db.done_duplicate(t) for t in tasks))
        self.assertEqual({t["owner"] for t in tasks}, set(db.OWNERS))
        self.assertEqual({t["priority"] for t in tasks}, set(db.PRIORITIES))
        self.assertTrue(any(t["labels"] for t in tasks))
        for t in tasks:  # a label never repeats the squad's name (but
            # the QA task has the qa label pm gives it)
            if t["squad"] and t["squad"] != "qa":
                self.assertNotIn(t["squad"], t["labels"])
        all_runs = [r for t in tasks for r in runs.list_runs(self.conn, P,
                                                             t["slug"])]
        self.assertGreaterEqual(len(all_runs), 15)
        outcomes = {r["outcome"] for r in all_runs}
        self.assertTrue({"ok", "failed", None} <= outcomes, outcomes)
        self.assertTrue(all(r["verdict"] for r in all_runs if r["outcome"]))
        self.assertGreaterEqual(sum(comments.comment_counts(
            self.conn, P).values()), 5)
        self.assertTrue(relations.open_children(self.conn, P,
                                                "offer-freed-slot"))

    def test_history_spreads_over_two_weeks_and_ends_before_now(self):
        evs = self.conn.execute("SELECT ts FROM events WHERE project = ?"
                                " ORDER BY id", (P,)).fetchall()
        ts = [e[0] for e in evs]
        self.assertEqual(ts, sorted(ts), "event times follow event order")
        first = dt.datetime.strptime(ts[0], "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=dt.timezone.utc)
        last = dt.datetime.strptime(ts[-1], "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=dt.timezone.utc)
        self.assertGreater(NOW - first, dt.timedelta(days=13))
        self.assertLess(NOW - last, dt.timedelta(hours=1))
        self.assertGreater(NOW - last, dt.timedelta(0))
        self.assertGreater(len(set(t[:10] for t in ts)), 10)  # days


class Determinism(unittest.TestCase):
    def dump(self, conn):
        out = {}
        for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE"
                                    " type = 'table' ORDER BY name"):
            out[name] = [tuple(r) for r in conn.execute(
                "SELECT * FROM \"%s\" ORDER BY rowid" % name)]
        return out

    def test_same_now_same_data(self):
        # Rows a new database already has (the built-in models, dated when
        # it was created) are not the story's.
        e_tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, e_tmp, True)
        empty = db.connect(pathlib.Path(e_tmp) / "empty.db")
        own = {k for k, v in self.dump(empty).items() if v}
        empty.close()
        a_tmp, a = _seeded()
        b_tmp, b = _seeded()
        try:
            da, dbb = self.dump(a), self.dump(b)
            self.assertGreater(len([n for n in da if da[n]]), 20)
            for name in set(da) - own:
                self.assertEqual(da[name], dbb[name], name)
        finally:
            a.close()
            b.close()
            shutil.rmtree(a_tmp, True)
            shutil.rmtree(b_tmp, True)

    def test_times_follow_now(self):
        later = NOW + dt.timedelta(days=40)
        tmp, conn = _seeded(later)
        try:
            last = conn.execute("SELECT max(ts) FROM events").fetchone()[0]
            self.assertTrue(last.startswith(later.strftime("%Y-%m-%d")) or
                            last.startswith((later - dt.timedelta(days=1))
                                            .strftime("%Y-%m-%d")), last)
        finally:
            conn.close()
            shutil.rmtree(tmp, True)

    def test_the_real_clock_is_restored(self):
        real = db.now
        tmp, conn = _seeded()
        conn.close()
        shutil.rmtree(tmp, True)
        self.assertIs(db.now, real)


class Speed(unittest.TestCase):
    def test_budgets(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        conn = db.connect(pathlib.Path(tmp) / "a.db")
        t0 = time.perf_counter()
        story.seed_story(conn, now=NOW)
        took = time.perf_counter() - t0
        conn.close()
        self.assertLess(took, STORY_BUDGET_S)
        conn = db.connect(pathlib.Path(tmp) / "b.db")
        t0 = time.perf_counter()
        shots.seed(conn)
        took = time.perf_counter() - t0
        conn.close()
        self.assertLess(took, SEED_BUDGET_S)


class BoardShotsFlags(unittest.TestCase):
    def test_story_db(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        path = shots.prepare_db(tmp, story=True)
        conn = sqlite3.connect(path)
        try:
            self.assertEqual(conn.execute("SELECT name FROM projects")
                             .fetchall(), [(P,)])
        finally:
            conn.close()

    def test_args(self):
        a = shots.parse_args(["--readme"])
        self.assertTrue(a.readme)
        self.assertIsNone(a.out)
        for bad in (["--story"], ["--out", "x", "--story", "--roadmap"],
                    ["--readme", "--path", "/squads"],
                    ["--out", "x", "--story", "--db", "y"]):
            with self.subTest(bad=bad), self.assertRaises(SystemExit), \
                    contextlib.redirect_stderr(io.StringIO()):
                shots.parse_args(bad)

    def test_readme_demos_exist_and_loop(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for filename in ("request-to-done.gif", "needs-you.gif", "roadmap.gif"):
            with self.subTest(filename=filename):
                rel = "docs/design/shots/readme/" + filename
                self.assertIn("](%s)" % rel, readme)
                data = (ROOT / rel).read_bytes()
                self.assertEqual(data[:6], b"GIF89a")
                self.assertEqual(int.from_bytes(data[6:8], "little"), 1440)
                self.assertLess(len(data), 600_000)
                self.assertIn(b"\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00", data)


if __name__ == "__main__":
    unittest.main()
