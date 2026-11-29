"""The Insights store (insights-store; pmtool/insights_store.py,
insights_store_cmd.py, routes/insights_store.py, docs/insights-store.md).

- Migration v18: additive and idempotent; a v17 database with data
  upgrades untouched; the registries know the new tables.
- The done definition: a run with 5 insights and 3 reactions round-trips
  through ``pm insights show --json``, and a later run's insight with the
  same key shows "Also on {date}".
- Run states, insight shape refusals, reactions and their fold, the
  check's seam (refused once, dropped the second time).
- Who may do what (you, the analyst run, the PM, a worker), the analyst's
  pm_gate, masking, the API and the feed sentences.
"""

import contextlib
import io
import json
import os
import re
import sqlite3
import sys
import tempfile
import types
import unittest
from unittest import mock

from pmtool import (cli, db, hosts, insights_store as st, pm_gate,
                    plugin_trust, project_rename, secret_columns, text_mask)
from tests import board_files, migration_rows
from tests.test_server import ServerTestCase

MARKERS = tuple(plugin_trust.AGENT_ENVS) + tuple(hosts.SESSION_ENVS.values()) \
    + tuple(hosts.PID_ENVS.values()) + (
        "PM_WORKER_TASK", "PM_WORKER_RUN", "PM_REQUEST", hosts.SQUAD_ENV,
        hosts.ENABLE_ENV, hosts.PARENT_ENV, hosts.ROADMAP_ENV,
        hosts.INSIGHTS_ENV)
SECRET = "ghp_PLANT%sXabcdefghijklmnopqrstuvwxyz0123"


def actor(who, run=1):
    return {"user": {},
            "analyst": {"PM_AGENT": "1", hosts.INSIGHTS_ENV: str(run)},
            "pm": {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "cc-pm-0001"},
            "worker": {"PM_AGENT": "1", "PM_WORKER_TASK": "t1"},
            "owner": {"PM_AGENT": "1", hosts.ROADMAP_ENV: "demo"}}[who]


def clean_env(extra):
    env = {k: v for k, v in os.environ.items() if k not in MARKERS}
    env.update(extra)
    return env


def insight(key, rank=None, **over):
    """A valid insight in the shape the analyst sends (the mock's first,
    shortened)."""
    d = {
        "key": key, "rank": rank,
        "headline": "Work passes review, then fails QA (%s)" % key,
        "facts": "In Sprints 9 to 17 at most {{9%|a1}} of tasks needed a "
                 "second run; QA filed {{113 bugs|a2}}.",
        "why": "QA's reports say {{“none breaks a delivered done "
               "definition”|a3}}.",
        "change": "Have the merge check run the QA modules for the area.",
        "trend": {"type": "rows", "caption": "Per 10 tasks delivered",
                  "x": ["S9", "S10"], "receipt": "a2",
                  "rows": [{"label": "Bugs QA filed", "tone": "strong",
                            "values": [1.6, 1.7]},
                           {"label": "Sent back", "tone": "quiet",
                            "values": [0.3, 0.9]}]},
        "actions": [{"kind": "file_task", "title": "Merge check runs QA",
                     "priority": "P1", "labels": ["qa"],
                     "detail": "Done when: ..."},
                    {"kind": "convention", "title": "Change the method"}],
        "receipts": [
            {"id": "a1", "type": "stat", "title": "Second runs",
             "where": "pm stats --sprint all", "quote": "Sprint 9: 3.2%",
             "sprint": "S9", "measure": "rework_rate"},
            {"id": "a2", "type": "qa", "title": "Bugs per round",
             "where": "docs/qa/sprint-9.md", "quote": "Sprint 9: 10 of 62",
             "path": "docs/qa/sprint-9.md", "line": 1},
            {"id": "a3", "type": "qa", "title": "QA, Sprint 13",
             "where": "docs/qa/sprint-13.md:250",
             "quote": "none breaks a delivered done definition"}]}
    d.update(over)
    return d


def v18_index():
    for i, step in enumerate(db.MIGRATIONS):
        if isinstance(step, str) and "insight_runs" in step:
            return i
    raise AssertionError("no v18 step")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.dbfile = os.path.join(self.tmp, "pm.db")
        p = mock.patch.dict(os.environ, {
            "PM_DB": self.dbfile, "PM_HOME": os.path.join(self.tmp, "home"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
        p.start()
        self.addCleanup(p.stop)
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        cwd = os.getcwd()
        os.chdir(plain)
        self.addCleanup(os.chdir, cwd)
        # These tests are about the store: the check (insights-check,
        # tests/test_insights_check.py) is replaced by one that passes.
        passes = types.ModuleType("pmtool.insights_check")
        passes.check = lambda conn, project, run, ins, repo=None: []
        p = mock.patch.dict(sys.modules, {"pmtool.insights_check": passes})
        p.start()
        self.addCleanup(p.stop)
        self.conn = db.connect(self.dbfile)
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "demo", goal="g")
        db.add_sprint(self.conn, "demo", "S20", goal="first")

    def run_as(self, who, *argv, run=1):
        env = clean_env(actor(who, run) if isinstance(who, str) else who)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = cli.main(["-p", "demo"] + list(argv))
        return rc, out.getvalue(), err.getvalue()

    def ok(self, who, *argv, **kw):
        rc, out, err = self.run_as(who, *argv, **kw)
        self.assertEqual(rc, 0, "pm %s as %s: %s" % (argv, who, err))
        self.assertNotIn("Traceback", err)
        return out

    def j(self, who, *argv, **kw):
        return json.loads(self.ok(who, "--json", *argv, **kw))

    def refuse(self, who, *argv, **kw):
        rc, out, err = self.run_as(who, *argv, **kw)
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(err.startswith("pm: error: "), err)
        self.assertNotIn("Traceback", err)
        return err

    def done_run(self, keys, by_cli=False):
        """A finished run with one insight per key; returns its id."""
        r = st.start_run(self.conn, "demo", sources={"sprints": 24})
        for k in keys:
            if by_cli:
                self.ok("analyst", "insights", "add", "--data",
                        json.dumps(insight(k)), run=r["id"])
            else:
                st.add_insight(self.conn, "demo", r["id"], insight(k))
        if by_cli:
            self.ok("analyst", "insights", "done", run=r["id"])
        else:
            st.finish_run(self.conn, "demo", r["id"])
        return r["id"]


# ---------------------------------------------------------------- migration

class Migration(unittest.TestCase):
    def test_v18_is_additive_and_idempotent(self):
        idx = v18_index()
        self.assertEqual(idx, 17)
        sql = db.MIGRATIONS[idx]
        self.assertNotRegex(sql, r"(?i)\b(DROP|DELETE FROM|UPDATE \w+ SET|"
                                 r"ALTER TABLE|INSERT)\b")
        for stmt in re.findall(r"(?i)\bCREATE (?:UNIQUE )?(?:TABLE|INDEX)"
                               r"\s+(?:IF NOT EXISTS\s+)?\w+", sql):
            self.assertIn("IF NOT EXISTS", stmt.upper())

    def test_v17_db_with_data_upgrades_untouched(self):
        idx = v18_index()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "v17.db")
            old = sqlite3.connect(path, factory=db.Connection)
            old.row_factory = sqlite3.Row
            old.execute("PRAGMA foreign_keys = ON")
            with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:idx]):
                self.assertEqual(db.migrate(old), 17)
                db.upsert_project(old, "legacy", goal="g")
                db.add_task(old, "legacy", "t1", "Task one", detail="d")
                db.add_sprint(old, "legacy", "S1", goal="first")
                old.execute("INSERT INTO roadmap_items (project, position,"
                            " title, proposed_by, created, updated) VALUES"
                            " ('legacy', 1, 'Goal', 'you', 'x', 'x')")
                old.commit()
            tables = [r[0] for r in old.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND"
                " name NOT LIKE 'sqlite_%' ORDER BY name")]
            self.assertNotIn("insight_runs", tables)
            before = [migration_rows.take(old, t) for t in tables]
            old.close()
            conn = db.connect(path)
            try:
                self.assertEqual(conn.execute("PRAGMA user_version")
                                 .fetchone()[0], len(db.MIGRATIONS))
                for snap in before:
                    self.assertEqual(migration_rows.now(conn, snap),
                                     snap.rows, snap.table)
                conn.executescript(db.MIGRATIONS[idx])
                self.assertEqual(db.migrate(conn), len(db.MIGRATIONS))
                self.assertIsNone(st.show(conn, "legacy")["run"])
                r = st.start_run(conn, "legacy")
                st.add_insight(conn, "legacy", r["id"], insight("k-one"))
                st.finish_run(conn, "legacy", r["id"])
                self.assertEqual(len(st.current(conn, "legacy")["insights"]),
                                 1)
                # Deleting a project still works and takes its insights.
                for t in ("events", "tasks", "sprints", "roadmap_items"):
                    conn.execute("DELETE FROM %s" % t)
                conn.execute("DELETE FROM projects WHERE name = 'legacy'")
                conn.commit()
                for t in ("insight_runs", "insights", "insight_reactions"):
                    self.assertEqual(conn.execute(
                        "SELECT COUNT(*) FROM %s" % t).fetchone()[0], 0, t)
            finally:
                conn.close()

    def test_registries_know_the_tables(self):
        for t in ("insight_runs", "insights", "insight_reactions"):
            self.assertIn(t, project_rename.TABLES)
            self.assertIn(t, secret_columns.COLUMNS)
        for fn in ("add_insight", "add_reaction", "start_run", "fail_run",
                   "set_activity"):
            self.assertIn("pmtool.insights_store." + fn, text_mask.WRITERS)


# ---------------------------------------------------------------- done when

class DoneWhen(Base):
    def test_five_insights_and_three_reactions_round_trip(self):
        r = st.start_run(self.conn, "demo", kind="close", sprint="S20",
                         sources={"sprints": 24, "qa_reports": 7})
        keys = ["review-passes-what-qa-fails", "latest-fixes-unchecked",
                "masking-by-form-never-converges", "pm-signals-unread",
                "merge-conflicts-flat"]
        sent = []
        for i, k in enumerate(keys, 1):
            d = insight(k, rank=i)
            sent.append(d)
            out = self.j("analyst", "insights", "add", "--data",
                         json.dumps(d), run=r["id"])
            self.assertEqual((out["insight"]["key"], out["insight"]["rank"]),
                             (k, i))
        # Not shown until the run is done.
        self.assertIsNone(self.j("user", "insights", "show")["run"])
        self.ok("analyst", "insights", "done", run=r["id"])
        db.add_task(self.conn, "demo", "merge-runs-area-qa", "Merge runs QA")
        ids = {i["key"]: i["id"] for i in st.current(self.conn,
                                                     "demo")["insights"]}
        st.add_reaction(self.conn, "demo", ids[keys[0]], "acted", action=0,
                        ref="merge-runs-area-qa")
        st.add_reaction(self.conn, "demo", ids[keys[3]], "wrong",
                        text="The waits are fixed", ref="analyst-corrections")
        st.add_reaction(self.conn, "demo", ids[keys[4]], "dismissed",
                        text="Not now")
        v = self.j("user", "insights", "show")
        self.assertEqual(v["run"]["id"], r["id"])
        self.assertEqual(v["run"]["sources"], {"sprints": 24,
                                               "qa_reports": 7})
        self.assertEqual((v["run"]["kind"], v["run"]["sprint"],
                          v["run"]["state"], v["run"]["insights"]),
                         ("close", "S20", "done", 5))
        self.assertEqual(v["latest"]["id"], r["id"])
        self.assertEqual([i["key"] for i in v["insights"]], keys)
        for got, d in zip(v["insights"], sent):
            for f in ("headline", "facts", "why", "change"):
                self.assertEqual(got[f], d[f])
            self.assertEqual(got["trend"], d["trend"])
            self.assertEqual([x["id"] for x in got["receipts"]],
                             ["a1", "a2", "a3"])
            self.assertEqual(got["receipts"][0]["kind"], "Sprint figures")
            self.assertEqual(got["receipts"][0]["measure"], "rework_rate")
            self.assertEqual([a["label"] for a in got["actions"]],
                             ["File a task", "Add as a convention"])
            self.assertEqual(got["provenance"], [
                {"type": "stat", "kind": "Sprint figures", "n": 1},
                {"type": "qa", "kind": "QA report", "n": 2}])
            self.assertEqual(got["history"], [])
        first, _, _, wrong, dismissed = v["insights"]
        self.assertEqual(first["state"], "open")
        self.assertEqual(first["acted"][0]["followup"], {
            "kind": "task", "slug": "merge-runs-area-qa",
            "status": "backlog"})
        self.assertEqual((wrong["state"], wrong["folded"]["text"],
                          wrong["folded"]["ref"]),
                         ("wrong", "The waits are fixed",
                          "analyst-corrections"))
        self.assertEqual((dismissed["state"], dismissed["folded"]["kind"]),
                         ("dismissed", "dismissed"))
        self.assertEqual(v["counts"], {"insights": 5, "open": 3,
                                       "dismissed": 1, "wrong": 1,
                                       "acted": 1})
        self.assertEqual(sum(len(i["reactions"]) for i in v["insights"]), 3)
        # The text names the reactions.
        text = self.ok("user", "insights", "show")
        self.assertIn("5 conclusions the analyst wrote on", text)
        self.assertIn("filed as merge-runs-area-qa, backlog", text)
        self.assertIn('You marked this wrong on', text)
        self.assertIn('"Not now"', text)
        # Undo unfolds.
        st.add_reaction(self.conn, "demo", dismissed["id"], "undo")
        self.assertEqual(st.get_insight(self.conn, "demo", dismissed["id"])
                         ["state"], "open")

    def test_a_later_run_with_the_same_key_says_also_on(self):
        first = self.done_run(["masking-by-form-never-converges", "other"],
                              by_cli=True)
        self.conn.execute("UPDATE insight_runs SET ended ="
                          " '2026-11-28T02:15:00Z' WHERE id = ?", (first,))
        self.conn.commit()
        dropped = st.current(self.conn, "demo")["insights"][1]
        st.add_reaction(self.conn, "demo", dropped["id"], "dismissed",
                        text="no")
        second = self.done_run(["masking-by-form-never-converges", "new"],
                               by_cli=True)
        v = self.j("user", "insights", "show")
        self.assertEqual(v["run"]["id"], second)
        same, new = v["insights"]
        self.assertEqual(same["history"], [{
            "run": first, "insight": 1, "at": "2026-11-28T02:15:00Z",
            "rank": 1, "headline": same["headline"], "state": "open"}])
        self.assertEqual(new["history"], [])
        text = self.ok("user", "insights", "show")
        self.assertIn("Also on 28 Nov.", text)
        self.assertEqual(text.count("Also on"), 1)
        h = self.j("user", "insights", "history",
                   "masking-by-form-never-converges")
        self.assertEqual([o["run"] for o in h["insights"]], [second, first])
        self.assertIn("in 2 runs", self.ok(
            "user", "insights", "history", "masking-by-form-never-converges"))
        # The older run is still readable by number.
        old = self.j("user", "insights", "show", str(first))
        self.assertEqual(old["run"]["id"], first)
        self.assertEqual(old["insights"][1]["state"], "dismissed")
        # "other" was dismissed in the first run and not raised again.
        self.assertEqual([(d["key"], d["text"], d["run"]) for d in
                          st.dismissed_keys(self.conn, "demo")],
                         [("other", "no", first)])
        runs = self.j("user", "insights", "runs")["runs"]
        self.assertEqual([x["id"] for x in runs], [second, first])
        self.assertIn("run #%d [done]" % second,
                      self.ok("user", "insights", "runs"))


# ---------------------------------------------------------------- states

class States(Base):
    def test_one_running_run_and_its_ends(self):
        r = st.start_run(self.conn, "demo")
        with self.assertRaises(db.Conflict):
            st.start_run(self.conn, "demo")
        st.set_activity(self.conn, "demo", r["id"], "QA reports, 4 of 7")
        self.assertIn("reading: QA reports, 4 of 7",
                      self.ok("user", "insights", "runs"))
        st.add_insight(self.conn, "demo", r["id"], insight("a"))
        v = st.show(self.conn, "demo")
        self.assertEqual((v["run"], v["latest"]["state"]),
                         (None, "running"))
        self.assertIn("The analyst is reading the project",
                      self.ok("user", "insights", "show"))
        f = st.fail_run(self.conn, "demo", r["id"], "it reached its limit "
                                                    "of 40 turns")
        self.assertEqual((f["state"], f["insights"]), ("failed", 0))
        self.assertIn("Nothing it wrote was kept",
                      self.ok("user", "insights", "show"))
        for fn, args in ((st.finish_run, ()), (st.set_activity, ("x",)),
                         (st.add_insight, (insight("b"),)),
                         (st.fail_run, ("again",))):
            with self.assertRaisesRegex(ValueError, "failed, not running"):
                fn(self.conn, "demo", r["id"], *args)
        r2 = st.start_run(self.conn, "demo", model="opus")
        r2 = st.update_run(self.conn, "demo", r2["id"], cost_usd=1.25,
                           turns=12, session="sess-1", commit="abc1234")
        self.assertEqual((r2["cost_usd"], r2["turns"], r2["commit"]),
                         (1.25, 12, "abc1234"))
        st.finish_run(self.conn, "demo", r2["id"])
        self.assertIn("found nothing worth a conclusion",
                      self.ok("user", "insights", "show"))
        acts = [json.loads(d)["action"] for (d,) in self.conn.execute(
            "SELECT data FROM events WHERE kind = 'insight_run' ORDER BY"
            " id")]
        self.assertEqual(acts, ["start", "activity", "add", "failed",
                                "start", "update", "done"])

    def test_the_limits_of_a_run(self):
        r = st.start_run(self.conn, "demo")
        for k in "abcde":
            st.add_insight(self.conn, "demo", r["id"], insight("k" + k))
        with self.assertRaisesRegex(ValueError, "already has 5 insights"):
            st.add_insight(self.conn, "demo", r["id"], insight("kf"))
        r = st.fail_run(self.conn, "demo", r["id"], "test")
        r = st.start_run(self.conn, "demo")
        st.add_insight(self.conn, "demo", r["id"], insight("a", rank=2))
        with self.assertRaisesRegex(ValueError, "key 'a'"):
            st.add_insight(self.conn, "demo", r["id"], insight("a"))
        with self.assertRaisesRegex(ValueError, "rank 2"):
            st.add_insight(self.conn, "demo", r["id"], insight("b", rank=2))
        self.assertEqual(st.add_insight(self.conn, "demo", r["id"],
                                        insight("c"))["rank"], 1)
        with self.assertRaises(ValueError):
            st.start_run(self.conn, "demo", kind="close")
        with self.assertRaises(KeyError):
            st.get_run(self.conn, "demo", 99)

    def test_shape_refusals(self):
        bad = [
            ({"key": "Not A Key"}, "key"),
            ({"rank": 6}, "rank"),
            ({"headline": ""}, "headline"),
            ({"facts": ""}, "facts"),
            ({"facts": "{{12|zz}} bugs"}, "cites receipt 'zz'"),
            ({"receipts": []}, "receipts"),
            ({"receipts": [{"id": "a1", "type": "rumour", "title": "x"}]},
             "type must be"),
            ({"trend": {"type": "pie", "caption": "c", "receipt": "a1"}},
             "trend type"),
            ({"trend": {"type": "bars", "caption": "c", "receipt": "a2",
                        "x": ["a", "b"], "values": [1]}}, "2 values"),
            ({"trend": {"type": "bars", "caption": "c", "receipt": "q",
                        "x": ["a"], "values": [1]}}, "trend's receipt"),
            ({"actions": [{"kind": "launch", "title": "x"}]}, "action"),
            ({"colour": "red"}, "unknown insight field"),
        ]
        for over, msg in bad:
            with self.subTest(over=over):
                d = insight("k")
                d.update(over)
                with self.assertRaisesRegex(ValueError, re.escape(msg)):
                    st.clean_insight(d)
        for t in ({"type": "split", "caption": "c", "receipt": "a1",
                   "bars": [{"label": "Later", "parts": [["worked", 9],
                                                         ["failed", 7]]}]},
                  {"type": "stack", "caption": "c", "receipt": "a1",
                   "x": ["S11"], "series": [{"label": "Security",
                                             "values": [18]}]},
                  {"type": "bars", "caption": "c", "receipt": "a1",
                   "x": ["a"], "values": [42.5], "unit": "%", "n": [127]},
                  None):
            st.clean_insight(insight("k", trend=t))
        self.assertEqual(st.citations("at most {{9%|a1}} and {{x|b2}}"),
                         [("9%", "a1"), ("x", "b2")])

    def test_reaction_rules(self):
        self.done_run(["a"])
        iid = st.current(self.conn, "demo")["insights"][0]["id"]
        for kind, kw, msg in (
                ("wrong", {}, "say what is wrong"),
                ("undo", {}, "nothing to undo"),
                ("acted", {"action": 5, "ref": "x"}, "action must be"),
                ("acted", {"action": 0, "ref": "no-such-task"}, "no task"),
                ("acted", {"action": 1, "ref": "no-entry"},
                 "no knowledge base entry"),
                ("liked", {}, "reaction must be")):
            with self.subTest(kind=kind, kw=kw):
                with self.assertRaisesRegex((ValueError, KeyError), msg):
                    st.add_reaction(self.conn, "demo", iid, kind, **kw)
        db.add_task(self.conn, "demo", "t9", "T")
        st.add_reaction(self.conn, "demo", iid, "acted", action=0, ref="t9")
        with self.assertRaisesRegex(ValueError, "already recorded"):
            st.add_reaction(self.conn, "demo", iid, "acted", action=0,
                            ref="t9")
        st.add_reaction(self.conn, "demo", iid, "dismissed")
        with self.assertRaisesRegex(ValueError, "undo that first"):
            st.add_reaction(self.conn, "demo", iid, "wrong", text="x")
        self.assertEqual([d["key"] for d in st.dismissed_keys(
            self.conn, "demo")], ["a"])
        st.add_reaction(self.conn, "demo", iid, "undo")
        self.assertEqual(st.dismissed_keys(self.conn, "demo"), [])
        # A running run's insights take no reactions.
        r = st.start_run(self.conn, "demo")
        ins = st.add_insight(self.conn, "demo", r["id"], insight("b"))
        with self.assertRaisesRegex(ValueError, "finished run"):
            st.add_reaction(self.conn, "demo", ins["id"], "dismissed")
        kinds = [json.loads(d)["kind"] for (d,) in self.conn.execute(
            "SELECT data FROM events WHERE kind = 'insight_reaction'")]
        self.assertEqual(kinds, ["acted", "dismissed", "undo"])

    def test_the_check_seam_refuses_once_then_drops(self):
        fake = types.ModuleType("pmtool.insights_check")
        fake.check = lambda conn, project, run, ins, repo=None: (
            ["figure 113 has no receipt"] if ins["key"] == "bad" else [])
        with mock.patch.dict(sys.modules, {"pmtool.insights_check": fake}):
            r = st.start_run(self.conn, "demo")
            err = self.refuse("analyst", "insights", "add", "--data",
                              json.dumps(insight("bad")), run=r["id"])
            self.assertIn("figure 113 has no receipt", err)
            self.assertIn("send it once more", err)
            err = self.refuse("analyst", "insights", "add", "--data",
                              json.dumps(insight("bad")), run=r["id"])
            self.assertIn("dropped", err)
            self.ok("analyst", "insights", "add", "--data",
                    json.dumps(insight("good")), run=r["id"])
        self.assertEqual(st.get_run(self.conn, "demo", r["id"])["dropped"], 1)
        self.assertEqual(st.get_run(self.conn, "demo", r["id"])["insights"],
                         1)

    def test_the_check_reads_the_repo_pm_was_given(self):
        # leftovers-s19-views-and-guards (7): pm --repo reaches the check.
        seen = []
        fake = types.ModuleType("pmtool.insights_check")
        fake.check = lambda conn, project, run, ins, repo=None: (
            seen.append(repo) or [])
        with mock.patch.dict(sys.modules, {"pmtool.insights_check": fake}):
            r = st.start_run(self.conn, "demo")
            self.ok("analyst", "--repo", self.tmp, "insights", "add",
                    "--data", json.dumps(insight("good")), run=r["id"])
        self.assertEqual(seen, [self.tmp])


# ---------------------------------------------------------------- rights

class WhoMayDoWhat(Base):
    def test_callers(self):
        def who(env):
            return st.caller(self.conn, "demo", clean_env(env))
        self.assertEqual(who({})["as"], "you")
        self.assertEqual(who(actor("analyst", 7)), {
            "as": "analyst", "who": "the Insights analyst run", "run": 7})
        self.assertEqual(who({hosts.INSIGHTS_ENV: "x"})["run"], 0)
        self.assertEqual(who(actor("pm"))["as"], "pm")
        self.assertEqual(who(actor("worker"))["as"], "agent")
        self.assertEqual(who(actor("owner"))["as"], "agent")
        self.assertEqual(hosts.detect(clean_env(actor("analyst")))["role"],
                         "analyst")

    def test_commands_by_caller(self):
        self.done_run(["a"])
        for who in ("user", "pm", "worker", "analyst"):
            self.ok(who, "insights", "show")
            self.ok(who, "insights", "runs")
            self.ok(who, "insights", "history", "a")
        r = st.start_run(self.conn, "demo")
        data = json.dumps(insight("b"))
        for who in ("user", "pm", "worker"):
            self.assertIn("is for the Insights analyst run", self.refuse(
                who, "insights", "add", "--data", data))
            self.refuse(who, "insights", "say", "x")
        self.refuse("worker", "insights", "done")
        # The analyst writes only into its own run.
        with mock.patch.dict(os.environ, {hosts.INSIGHTS_ENV: "99"}):
            with self.assertRaisesRegex(st.Refused, "not run #%d" % r["id"]):
                st.set_activity(self.conn, "demo", r["id"], "x")
        self.assertIn("no insights run #99", self.refuse(
            "analyst", "insights", "add", "--data", data, run=99))
        self.ok("analyst", "insights", "say", "kb, 3 of 36", run=r["id"])
        self.ok("analyst", "insights", "add", "--data", data, run=r["id"])
        # Store-level guards for callers that pass by= directly.
        with self.assertRaises(st.Refused):
            st.start_run(self.conn, "demo", by=st.ANALYST)
        iid = st.current(self.conn, "demo")["insights"][0]["id"]
        for by in (st.ANALYST, st.PM, st.AGENT):
            with self.assertRaises(st.Refused):
                st.add_reaction(self.conn, "demo", iid, "dismissed", by=by)
        with self.assertRaises(st.Refused):
            st.update_run(self.conn, "demo", r["id"], by=st.ANALYST, turns=1)
        self.ok("user", "insights", "fail", "stuck", "--run", str(r["id"]))

    def test_the_analyst_only_reads_outside_pm_insights(self):
        r = st.start_run(self.conn, "demo")
        for argv in (["task", "list"], ["kb", "list"], ["insights"],
                     ["stats"], ["sprint", "list"]):
            with self.subTest(argv=argv):
                self.ok("analyst", *argv, run=r["id"])
        for argv in (["task", "add", "x", "X"], ["sprint", "add", "S9"],
                     ["roadmap", "say", "hi"], ["sprint", "start", "S20"]):
            with self.subTest(argv=argv):
                err = self.refuse("analyst", *argv, run=r["id"])
                self.assertIn("analyst run", err)
        parser = cli.build_parser([], plugins=True)
        extra = {pm_gate.handler_name(parser.parse_args(a).func)
                 for a in (["insights"], ["stats"], ["triage", "list"],
                           # insights-dialogue: a question's answer
                           ["insights", "answer", "--data", "{}"])}
        self.assertEqual(set(pm_gate.ANALYST_READS),
                         set(pm_gate.OWNER_READS) | extra)
        for a in (["insights", "show"], ["insights", "add", "--data", "{}"],
                  ["insights", "done"]):
            self.assertTrue(pm_gate.handler_name(parser.parse_args(a).func)
                            .startswith(pm_gate.ANALYST_PREFIX), a)


# ---------------------------------------------------------------- masking

class Masking(Base):
    def test_the_analysts_text_is_masked_the_users_kept(self):
        planted = SECRET % "A"
        r = st.start_run(self.conn, "demo")
        d = insight("k", facts="Leaked " + planted + " {{9%|a1}}")
        d["receipts"][2]["quote"] = "token " + planted
        self.ok("analyst", "insights", "add", "--data", json.dumps(d),
                run=r["id"])
        st.finish_run(self.conn, "demo", r["id"])
        dump = "\n".join(str(tuple(x)) for x in self.conn.execute(
            "SELECT * FROM insights"))
        self.assertNotIn(planted, dump)
        self.assertIn(text_mask.MASK, dump)
        iid = st.current(self.conn, "demo")["insights"][0]["id"]
        st.add_reaction(self.conn, "demo", iid, "wrong", text="mine " +
                        planted, writer=text_mask.USER)
        self.assertEqual(self.conn.execute(
            "SELECT text FROM insight_reactions").fetchone()[0],
            "mine " + planted)
        ev = "\n".join(d for (d,) in self.conn.execute(
            "SELECT data FROM events WHERE kind LIKE 'insight_%'"))
        self.assertNotIn(planted, ev)


# ---------------------------------------------------------------- API

class Api(ServerTestCase):
    def test_routes(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        v = self.get("/api/insights/alpha/current")
        self.assertEqual((v["run"], v["latest"], v["insights"]),
                         (None, None, []))
        r = st.start_run(conn, "alpha")
        st.add_insight(conn, "alpha", r["id"], insight("k"))
        st.finish_run(conn, "alpha", r["id"])
        v = self.get("/api/insights/alpha/current")
        self.assertEqual([i["key"] for i in v["insights"]], ["k"])
        self.assertEqual(self.get("/api/insights/alpha/runs?limit=5")
                         ["runs"][0]["id"], r["id"])
        self.assertEqual(self.get("/api/insights/alpha/runs/%d" % r["id"])
                         ["run"]["id"], r["id"])
        h = self.get("/api/insights/alpha/history/k")
        self.assertEqual(len(h["insights"]), 1)
        self.get("/api/insights/alpha/runs/99", 404)
        self.get("/api/insights/nope/current", 404)
        self.get("/api/insights/alpha/history/Bad%20Key", 400)
        self.get("/api/insights/alpha/runs?limit=0", 400)
        # The findings route still wins its own path.
        self.assertIn("findings", self.get(
            "/api/insights/findings?project=alpha"))


class Feed(unittest.TestCase):
    def test_sentences_for_both_kinds(self):
        js = board_files.read("insights-store-feed.js")
        for kind in ("insight_run", "insight_reaction"):
            self.assertIn('eventKind("%s"' % kind, js)
        self.assertIn("feature({", js)


if __name__ == "__main__":
    unittest.main()
