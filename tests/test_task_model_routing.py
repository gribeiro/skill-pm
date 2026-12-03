"""Model routing (task-model-routing; pmtool/routing.py, docs/routing.md).

- The decision: a task's own model beats the rules; rules in order, first
  match wins; each condition kind (label, priority, size, squad), all of a
  rule's conditions; the squad and project defaults; a removed or turned
  off model skipped with a warning; checks at write.
- Where it takes effect: ``pm route``, ``pm route rule ...``, ``pm task
  show/next --json``, ``pm run start`` (routed default, both models
  recorded), ``pm worker launch`` on the routed model with a fake runner,
  the board's edit and batch edit, the API routes, squad leads' rules.
- Migration v15 is additive; routing many tasks takes a fixed number of
  statements.
- The board parts in headless Chrome (PM_BROWSER_TESTS=1): the task
  sheet's Model section and Settings > Models' rules at 390, 1024 and 1440
  px, light and dark.

No real claude or provider runs: the worker test uses the fake runner of
tests/test_worker_runtime.py.
"""

import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from pmtool import db, plugin_trust, routing, squad_runtime, squads
from tests import board_files
from tests.test_cli import CLITestCase
from tests.test_worker_runtime import WorkerCase

# Agent markers from their one source of truth, plus the worker variables.
AGENT_VARS = plugin_trust.AGENT_ENVS + (
    "PM_WORKER_TASK", "PM_WORKER_RUN", "PM_WORKER_MODEL")
NODE = shutil.which("node")


class StoreCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.conn = db.connect(os.path.join(self.tmp, "pm.db"))
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p", goal="g")
        self.add("a", labels=["security", "backend"], priority="P0")
        self.add("b", labels=["ui"], priority="P2")
        self.add("c", priority="P1")

    def add(self, slug, **kw):
        return db.add_task(self.conn, "p", slug, "Task " + slug, **kw)

    def task(self, slug):
        return db.get_task(self.conn, "p", slug)

    def route(self, slug):
        return routing.decide(routing.load(self.conn, "p"), self.task(slug),
                              explain=True)

    def picked(self, slug):
        r = self.route(slug)
        return r["model"], r["by"], r["rule"]


class TestDecision(StoreCase):
    def test_no_rules_is_the_project_default(self):
        self.assertEqual(self.picked("a"), ("opus", "project", None))
        self.assertEqual(self.route("a")["why"], "project default")

    def test_override_beats_rules(self):
        routing.add_rule(self.conn, "p", "haiku", labels=["security"])
        self.assertEqual(self.picked("a"), ("haiku", "rule", 1))
        db.update_task(self.conn, "p", "a", model="sonnet")
        r = self.route("a")
        self.assertEqual((r["model"], r["by"], r["why"]),
                         ("sonnet", "task", "set on this task"))
        # "" and "-" route by the rules again.
        db.update_task(self.conn, "p", "a", model="")
        self.assertIsNone(self.task("a")["model"])
        self.assertEqual(self.picked("a"), ("haiku", "rule", 1))

    def test_rule_order_first_match_wins(self):
        routing.add_rule(self.conn, "p", "haiku", labels=["security"])
        routing.add_rule(self.conn, "p", "sonnet", priorities=["P0"])
        self.assertEqual(self.picked("a"), ("haiku", "rule", 1))
        self.assertEqual(self.route("a")["why"], "rule 1: label security")
        routing.move_rule(self.conn, "p", 2, by=-1)
        self.assertEqual(self.picked("a"), ("sonnet", "rule", 1))
        routing.move_rule(self.conn, "p", 1, to=2)
        self.assertEqual(self.picked("a"), ("haiku", "rule", 1))
        # A rule added at a place.
        routing.add_rule(self.conn, "p", "opus", labels=["backend"],
                         position=1)
        self.assertEqual([r["model"] for r in
                          routing.list_rules(self.conn, "p")],
                         ["opus", "haiku", "sonnet"])
        self.assertEqual(self.picked("a"), ("opus", "rule", 1))
        routing.remove_rule(self.conn, "p", 1)
        self.assertEqual([r["rule"] for r in
                          routing.list_rules(self.conn, "p")], [1, 2])
        self.assertEqual(self.picked("a"), ("haiku", "rule", 1))

    def test_each_condition_kind(self):
        # label: any of
        routing.add_rule(self.conn, "p", "haiku", labels=["docs", "ui"])
        self.assertEqual(self.picked("b"), ("haiku", "rule", 1))
        self.assertEqual(self.picked("c")[1], "project")
        routing.remove_rule(self.conn, "p", 1)
        # priority
        routing.add_rule(self.conn, "p", "sonnet", priorities=["P1", "P2"])
        self.assertEqual(self.picked("c"), ("sonnet", "rule", 1))
        self.assertEqual(self.picked("a")[1], "project")
        routing.remove_rule(self.conn, "p", 1)
        # size: a task with no size never matches
        routing.add_rule(self.conn, "p", "haiku", sizes=["S"])
        self.assertEqual(self.picked("c")[1], "project")
        checks = self.route("c")["checks"]
        self.assertIn("size not set", checks[1]["why"])
        db.update_task(self.conn, "p", "c", size="s")
        self.assertEqual(self.task("c")["size"], "S")
        self.assertEqual(self.picked("c"), ("haiku", "rule", 1))
        routing.remove_rule(self.conn, "p", 1)
        # squad
        squads.add_squad(self.conn, "p", "web", scope=["web/"],
                         worker_model="sonnet")
        db.update_task(self.conn, "p", "b", squad="web")
        routing.add_rule(self.conn, "p", "haiku", squads=["web"])
        self.assertEqual(self.picked("b"), ("haiku", "rule", 1))
        self.assertEqual(self.picked("a")[1], "project")

    def test_every_condition_of_a_rule_must_hold(self):
        routing.add_rule(self.conn, "p", "haiku", labels=["security"],
                         priorities=["P2"])
        r = self.route("a")
        self.assertEqual(r["by"], "project")
        self.assertEqual(r["checks"][1]["why"], "priority is P0, not P2")

    def test_squad_default_before_project_default(self):
        squads.add_squad(self.conn, "p", "web", scope=["web/"],
                         worker_model="sonnet")
        db.update_task(self.conn, "p", "b", squad="web")
        r = self.route("b")
        self.assertEqual((r["model"], r["by"], r["why"]),
                         ("sonnet", "squad", "squad web default"))

    def test_removed_or_disabled_model_is_skipped_with_a_warning(self):
        from pmtool import model_registry
        model_registry.add(self.conn, "gpt", provider="openai",
                           model_id="gpt-5")
        model_registry.add(self.conn, "loc", provider="command",
                           model_id="x")
        routing.add_rule(self.conn, "p", "gpt", labels=["security"])
        routing.add_rule(self.conn, "p", "sonnet", priorities=["P0"])
        db.update_task(self.conn, "p", "a", model="loc")
        model_registry.remove(self.conn, "gpt")
        model_registry.set_enabled(self.conn, "loc", False)
        r = self.route("a")
        self.assertEqual((r["model"], r["by"], r["rule"]),
                         ("sonnet", "rule", 2))
        self.assertEqual(len(r["warnings"]), 2)
        self.assertIn("the task's model loc is turned off", r["warnings"][0])
        self.assertIn("rule 1 (label security) skipped: model gpt was "
                      "removed", r["warnings"][1])
        self.assertEqual([c["outcome"] for c in r["checks"]],
                         ["skipped", "skipped", "match"])
        # An unchanged, now disabled task model may stay (no error on an
        # unrelated edit); setting it anew is refused.
        db.update_task(self.conn, "p", "a", model="loc", priority="P1")
        with self.assertRaisesRegex(ValueError, "turned off"):
            db.update_task(self.conn, "p", "b", model="loc")

    def test_checked_at_write(self):
        bad = [
            (dict(model="nope", labels=["x"]), "not a registered model"),
            (dict(model="opus"), "at least one condition"),
            (dict(model="opus", sizes=["XL"]), "invalid size"),
            (dict(model="opus", priorities=["P7"]), "invalid priority"),
            (dict(model="opus", squads=["ghost"]), "no squad 'ghost'"),
            (dict(model="opus", labels=["Not!ok"]), "label"),
            (dict(model="", labels=["x"]), "needs a model"),
        ]
        for kw, msg in bad:
            with self.subTest(kw=kw):
                with self.assertRaisesRegex(ValueError, msg):
                    routing.add_rule(self.conn, "p", kw.pop("model"), **kw)
        self.assertEqual(routing.list_rules(self.conn, "p"), [])
        with self.assertRaisesRegex(ValueError, "not a registered model"):
            db.update_task(self.conn, "p", "a", model="nope")
        with self.assertRaisesRegex(ValueError, "invalid size"):
            db.update_task(self.conn, "p", "a", size="XL")
        with self.assertRaisesRegex(ValueError, "not a registered model"):
            self.add("d", model="nope")
        with self.assertRaises(KeyError):
            routing.remove_rule(self.conn, "p", 3)
        routing.add_rule(self.conn, "p", "opus", labels=["x"])
        with self.assertRaisesRegex(ValueError, "remove the rule instead"):
            routing.update_rule(self.conn, "p", 1, labels=[])

    def test_events(self):
        routing.add_rule(self.conn, "p", "haiku", labels=["ui"])
        routing.add_rule(self.conn, "p", "sonnet", priorities=["P0"])
        routing.update_rule(self.conn, "p", 1, model="sonnet")
        routing.update_rule(self.conn, "p", 1, model="sonnet")  # no change
        routing.move_rule(self.conn, "p", 2, to=1)
        routing.remove_rule(self.conn, "p", 2)
        evs = [e["data"] for e in db.list_events(self.conn, "p", limit=50)
               if e["kind"] == "route_rule"][::-1]
        self.assertEqual([(d["action"], d["rule"]) for d in evs],
                         [("add", 1), ("add", 2), ("update", 1),
                          ("move", 1), ("remove", 2)])
        self.assertEqual(evs[0]["conditions"], {"labels": ["ui"]})
        self.assertEqual(evs[3]["from"], 2)

    def test_annotate_takes_a_fixed_number_of_statements(self):
        routing.add_rule(self.conn, "p", "haiku", labels=["ui"])

        def count(n):
            for i in range(n):
                self.add("x%03d-%d" % (i, n), labels=["ui"] if i % 2 else [])
            tasks = db.list_tasks(self.conn, "p")
            seen = []
            self.conn.set_trace_callback(seen.append)
            try:
                routing.annotate(self.conn, "p", tasks)
            finally:
                self.conn.set_trace_callback(None)
            self.assertTrue(all("routed_model" in t for t in tasks))
            return len(seen)
        self.assertEqual(count(5), count(60))
        self.assertLessEqual(count(1), 4)


class TestHostsAndSize(StoreCase):
    def test_host_choice(self):
        from pmtool import model_registry
        ctx = routing.load(self.conn, "p")
        c = routing.host_choice(ctx, "sonnet", "opus", "claude-code")
        self.assertEqual((c["available"], c["model"], c["text"]),
                         (True, "sonnet", "Agent tool model sonnet"))
        c = routing.host_choice(ctx, "sonnet", "opus", "codex")
        self.assertFalse(c["available"])
        self.assertEqual(c["fallback_model"], "inherit")
        self.assertIn("sonnet is not available in this host", c["text"])
        model_registry.add(self.conn, "gpt", provider="openai",
                           model_id="gpt-5",
                           options={"host_alias": {"codex": "gpt-5-codex"}})
        ctx = routing.load(self.conn, "p")
        c = routing.host_choice(ctx, "gpt", "opus", "codex")
        self.assertEqual((c["available"], c["model"]), (True, "gpt-5-codex"))
        c = routing.host_choice(ctx, "gpt", "opus", "claude-code")
        self.assertFalse(c["available"])
        self.assertTrue(c["worker_launch"])
        self.assertEqual((c["fallback"], c["fallback_model"]),
                         ("opus", "opus"))
        self.assertIn("run it with pm worker launch (runner codex); as a "
                      "sub-agent the task would run on the default opus "
                      "(Agent tool model opus)", c["text"])
        self.assertFalse(c["session_model"])

    def test_worker_path(self):
        ctx = routing.load(self.conn, "p")
        w = routing.worker_path(ctx["models"]["opus"], "opus")
        self.assertFalse(w["ok"])
        self.assertIn("--runner claude", w["text"])

    def test_suggested_size_is_only_a_suggestion(self):
        self.assertEqual(routing.suggest_size(self.task("a"))["size"], "S")
        long = "Change pmtool/a.py, pmtool/b.py and docs/x.md. " * 80
        db.update_task(self.conn, "p", "a", detail=long)
        s = routing.suggest_size(self.task("a"))
        self.assertEqual(s["size"], "L")
        self.assertIn("3 files named", s["why"])
        self.assertEqual(routing.suggest_size(
            {"detail": "x" * 1000, "children": [1, 2]})["size"], "M")
        # Never used for matching.
        routing.add_rule(self.conn, "p", "haiku", sizes=["L"])
        self.assertEqual(self.picked("a")[1], "project")


class TestMigration15(unittest.TestCase):
    def test_v14_db_upgrades_additively(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "v14.db")
        old = sqlite3.connect(path, factory=db.Connection)
        old.row_factory = sqlite3.Row
        old.execute("PRAGMA foreign_keys = ON")
        with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:14]):
            self.assertEqual(db.migrate(old), 14)
            db.upsert_project(old, "legacy", goal="g")
            db.add_task(old, "legacy", "t1", "Task one", labels=["ui"])
        old.close()
        conn = db.connect(path)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0],
                         len(db.MIGRATIONS))
        t = db.get_task(conn, "legacy", "t1")
        self.assertEqual((t["model"], t["size"], t["labels"]),
                         (None, None, ["ui"]))
        self.assertEqual(routing.decide(routing.load(conn, "legacy"),
                                        t)["model"], "opus")
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("UPDATE tasks SET size = 'XL'")
        sql = db.MIGRATIONS[14]
        self.assertNotRegex(sql, r"(?i)\b(DROP|DELETE FROM|UPDATE \w+ SET)\b")


# ------------------------------------------------------------ the CLI

class CLICase(CLITestCase):
    def setUp(self):
        super().setUp()
        env = {k: v for k, v in os.environ.items() if k not in AGENT_VARS}
        env["PM_HOME"] = os.path.join(self.tmp, "home")
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.P = ("-p", "demo")
        self.ok(*self.P, "project", "set", "--goal", "g")
        self.ok(*self.P, "task", "add", "fix-login", "Fix login",
                "--label", "security", "--priority", "P0",
                "--detail", "Edit pmtool/a.py. Done when tests pass.")
        self.ok(*self.P, "task", "add", "tweak", "Tweak", "--size", "S",
                "--label", "ui")

    def pm(self, *argv):
        return self.ok(*self.P, *argv)

    def pj(self, *argv):
        return self.j(*self.P, *argv)


class TestRouteCLI(CLICase):
    def test_rules_and_explanation(self):
        out = self.pm("route", "rule", "add", "--label", "security",
                      "--model", "sonnet")
        self.assertEqual(out.strip(), "added rule 1. label security -> "
                                      "sonnet")
        self.pm("route", "rule", "add", "--size", "S", "--priority", "P1,P2",
                "--model", "haiku")
        rules = self.pj("route", "rule", "list")["rules"]
        self.assertEqual([(r["rule"], r["model"], r["sizes"],
                           r["priorities"]) for r in rules],
                         [(1, "sonnet", [], []), (2, "haiku", ["S"],
                                                  ["P1", "P2"])])
        text = self.pm("route", "tweak")
        self.assertIn("tweak: model haiku (rule 2: priority P1 or P2, size "
                      "S)", text)
        self.assertRegex(text, r"rule 1\s+no\s+sonnet\s+no label security "
                               r"\(it has ui\)")
        self.assertIn("claude-code: Agent tool model haiku", text)
        self.assertIn("codex: haiku is not available in this host", text)
        self.assertIn("size: S", text)
        r = self.pj("route", "fix-login", "--host", "codex")
        self.assertEqual((r["model"], r["by"], r["rule"], r["host"]),
                         ("sonnet", "rule", 1, "codex"))
        self.assertEqual(r["suggested_size"]["size"], "S")
        self.assertEqual(set(r["hosts"]), set(routing.HOSTS))
        text = self.pm("route", "fix-login", "--host", "codex")
        self.assertIn("codex (this host):", text)
        self.assertNotIn("claude-code:", text)
        self.assertIn("rule 2 not checked", text)
        self.assertIn("suggested S", text)
        # Update, move, remove.
        self.pm("route", "rule", "update", "2", "--no-sizes", "--label",
                "ui")
        self.assertEqual(self.pj("route", "rule", "list")["rules"][1]["text"],
                         "label ui, priority P1 or P2 -> haiku")
        self.pm("route", "rule", "move", "2", "--up")
        self.assertEqual(self.pj("route", "tweak")["rule"], 1)
        self.pm("route", "rule", "remove", "1")
        self.assertEqual(len(self.pj("route", "rule", "list")["rules"]), 1)
        # Refusals.
        for argv, msg in (
                (("route", "rule", "add", "--model", "opus"),
                 "at least one condition"),
                (("route", "rule", "move", "1"), "one of --up, --down"),
                (("route", "rule", "remove"), "needs a rule number"),
                (("route", "rule", "frob"), "unknown action"),
                (("route", "tweak", "--model", "opus"),
                 "doesn't take --model"),
                (("route", "rule", "list", "--label", "x"),
                 "doesn't take --label")):
            with self.subTest(argv=argv):
                self.assertIn(msg, self.pm_fail(*self.P, *argv)[1])

    def test_task_fields_show_and_next(self):
        self.pm("route", "rule", "add", "--label", "ui", "--model", "haiku")
        self.pm("task", "update", "fix-login", "--model", "sonnet",
                "--size", "L")
        t = self.pj("task", "show", "fix-login")
        self.assertEqual((t["model"], t["size"], t["routed_model"],
                          t["routed_by"], t["routed_rule"]),
                         ("sonnet", "L", "sonnet", "task", None))
        self.assertIn("model: sonnet (set on this task)",
                      self.pm("task", "show", "fix-login"))
        t = self.pj("task", "show", "tweak")
        self.assertEqual((t["routed_model"], t["routed_by"], t["routed_rule"],
                          t["routed_why"]),
                         ("haiku", "rule", 1, "rule 1: label ui"))
        nxt = {x["slug"]: (x["routed_model"], x["routed_by"])
               for x in self.pj("next")["tasks"]}
        self.assertEqual(nxt, {"fix-login": ("sonnet", "task"),
                               "tweak": ("haiku", "rule")})
        self.assertIn("size: L; model: sonnet",
                      self.pm("task", "list"))
        self.pm("task", "update", "fix-login", "--model", "-", "--size", "")
        t = self.pj("task", "show", "fix-login")
        self.assertEqual((t["model"], t["size"], t["routed_by"]),
                         (None, None, "project"))
        self.assertIn("not a registered model",
                      self.pm_fail(*self.P, "task", "update", "tweak",
                                   "--model", "nope")[1])

    def test_run_start_defaults_to_the_routed_model(self):
        self.pm("route", "rule", "add", "--label", "ui", "--model", "haiku")
        d = self.pj("run", "start", "tweak")
        self.assertEqual((d["model"], d["routed_model"], d["routed_by"]),
                         ("haiku", "haiku", "rule 1"))
        self.assertIn("started run #1 on fix-login (model opus, project "
                      "default)", self.pm("run", "start", "fix-login"))
        # Another model (the routed one wasn't available in the host): the
        # run records both.
        self.pm("run", "finish", "tweak", "--outcome", "failed")
        out = self.pm("run", "start", "tweak", "--model", "opus")
        self.assertIn("routed to haiku, rule 1: label ui", out)
        runs = self.pj("run", "list", "tweak")["runs"]
        self.assertEqual([(r["model"], r["routed_model"], r["routed_by"])
                          for r in runs],
                         [("haiku", "haiku", "rule 1"),
                          ("opus", "haiku", "rule 1")])

    def test_template_size_and_model(self):
        tdir = os.path.join(os.environ["PM_HOME"], "templates", "tasks")
        os.makedirs(tdir)
        with open(os.path.join(tdir, "quick.md"), "w") as f:
            f.write("---\ndescription: a quick fix\nsize: s\nmodel: haiku\n"
                    "---\n## What\n\n[[what]]\n\n## Done when\n\n- it works\n")
        t = self.pj("task", "add", "q1", "Quick one", "--template", "quick")
        self.assertEqual((t["size"], t["model"]), ("S", "haiku"))
        t = self.pj("task", "add", "q2", "Quick two", "--template", "quick",
                    "--size", "M")
        self.assertEqual((t["size"], t["model"]), ("M", "haiku"))

    def test_squad_lead_rules_name_the_routed_models(self):
        self.ok(*self.P, "squad", "add", "web", "--goal", "w", "--scope",
                "web/", "--worker-model", "sonnet")
        self.pm("task", "update", "tweak", "--squad", "web")
        self.pm("route", "rule", "add", "--label", "ui", "--model", "haiku")
        self.ok(*self.P, "task", "add", "w2", "Web two", "--squad", "web")
        from pmtool import cli
        conn = db.connect()
        self.addCleanup(conn.close)
        ctx = mock.Mock(conn=conn, project="demo")
        tasks = [t for t in db.list_tasks(conn, "demo")
                 if t["squad"] == "web"]
        text = squad_runtime.routing_rules(ctx, tasks)
        self.assertIn("tweak -> haiku (rule 1: label ui)", text)
        self.assertIn("w2 -> sonnet (squad web default)", text)
        self.assertIn("pm next --squad web --json", text)
        self.assertTrue(cli)  # imported for the parser's side effects


# ------------------------------------------------------------ the API

class TestAPI(StoreCase):
    def call(self, method, path, body=None):
        from pmtool import routes
        from pmtool.routes import HTTPError
        path, _, q = path.partition("?")
        query = dict(x.split("=", 1) for x in q.split("&") if x)
        req = mock.Mock(conn=self.conn, body=body or {}, query=query,
                        server=None)
        r, req.params = routes.match(method, path.split("/"))
        try:
            res = r.handler(req)
        except HTTPError as e:
            return e.status, {"error": e.message}
        except KeyError as e:
            return 404, {"error": str(e)}
        except ValueError as e:
            return 400, {"error": str(e)}
        if isinstance(res, tuple):
            return res[0], res[1]
        return 200, res

    def test_rules_routes(self):
        st, d = self.call("POST", "route-rules/p",
                          {"labels": ["Security"], "model": "haiku"})
        self.assertEqual(st, 201, d)
        self.assertEqual(d["rules"][0]["labels"], ["security"])
        self.assertEqual(d["rule"]["rule"], 1)
        st, d = self.call("POST", "route-rules/p",
                          {"priorities": ["P0"], "model": "sonnet", "at": 1})
        self.assertEqual([r["model"] for r in d["rules"]],
                         ["sonnet", "haiku"])
        st, d = self.call("POST", "route-rules/p/2/move", {"by": -1})
        self.assertEqual((st, [r["model"] for r in d["rules"]]),
                         (200, ["haiku", "sonnet"]))
        st, d = self.call("POST", "route-rules/p/1", {"model": "opus"})
        self.assertEqual(d["rules"][0]["model"], "opus")
        st, d = self.call("GET", "route-rules/p")
        self.assertEqual((d["default"], d["rules"][0]["model_state"]),
                         ("opus", "ok"))
        st, d = self.call("DELETE", "route-rules/p/1")
        self.assertEqual((st, len(d["rules"]), d["removed"]["model"]),
                         (200, 1, "opus"))
        for method, path, body, want in (
                ("POST", "route-rules/p", {"model": "opus"}, 400),
                ("POST", "route-rules/p", {"labels": "x", "model": "opus"},
                 400),
                ("POST", "route-rules/p", {"labels": ["x"]}, 400),
                ("POST", "route-rules/p/9", {"model": "opus"}, 404),
                ("POST", "route-rules/p/1/move", {"by": 2}, 400),
                ("GET", "route-rules/nope", None, 404),
                ("POST", "route-rules/p", {"labels": ["x"], "model": "opus",
                                           "colour": 1}, 400)):
            with self.subTest(path=path, body=body):
                self.assertEqual(self.call(method, path, body)[0], want)

    def test_route_and_task_edits(self):
        from pmtool.routes.tasks import apply_edit, check_edit
        routing.add_rule(self.conn, "p", "haiku", labels=["ui"])
        st, r = self.call("GET", "route/p/b")
        self.assertEqual((st, r["model"], r["why"]),
                         (200, "haiku", "rule 1: label ui"))
        apply_edit(self.conn, "p", "b", check_edit({"model": "sonnet",
                                                    "size": "M"}))
        t = self.task("b")
        self.assertEqual((t["model"], t["size"]), ("sonnet", "M"))
        st, r = self.call("GET", "route/p/b")
        self.assertEqual((r["model"], r["by"]), ("sonnet", "task"))
        ev = db.list_events(self.conn, "p", limit=1)[0]
        self.assertEqual(ev["kind"], "board_edit")
        self.assertEqual(ev["data"]["fields"], {"model": "sonnet",
                                                "size": "M"})
        self.assertEqual(self.call("GET", "route/p/b?host=x")[0], 400)
        self.assertEqual(self.call("GET", "route/p/b?host=codex")[1]["host"],
                         "codex")

    def test_bulk_edit_sets_model_and_size(self):
        from pmtool.routes import bulk_edit
        req = mock.Mock(conn=self.conn, body={
            "project": "p", "slugs": ["a", "b", "c"],
            "changes": {"model": "haiku", "size": "L"}})
        d = bulk_edit.batch_edit(req)
        self.assertEqual(d["refused"], [])
        self.assertEqual({(t["slug"], t["model"], t["size"])
                          for t in d["updated"]},
                         {("a", "haiku", "L"), ("b", "haiku", "L"),
                          ("c", "haiku", "L")})
        req.body = {"project": "p", "slugs": ["a", "b"],
                    "changes": {"model": "", "size": ""}}
        bulk_edit.batch_edit(req)
        self.assertEqual((self.task("a")["model"], self.task("b")["size"]),
                         (None, None))
        from pmtool.routes import HTTPError
        for changes in ({"model": "nope"}, {"size": "XL"}):
            req.body = {"project": "p", "slugs": ["a"], "changes": changes}
            with self.assertRaises(HTTPError):
                bulk_edit.batch_edit(req)


# ------------------------------------------------------------ pm worker

class TestWorkerLaunchOnTheRoutedModel(WorkerCase):
    """WorkerCase: project worker model "local" (a command runner: the
    fake runner). A rule sends ui tasks to "fast" (the same fake runner,
    another model id); a task model sends one to "slow"."""

    def setUp(self):
        super().setUp()
        for name in ("fast", "slow"):
            self.ok(*self.P, "model", "add", name, "--provider", "command",
                    "--model-id", name + "-id", "--runner", "command",
                    "--option", "command=" + json.dumps(
                        [self.fake, "--model", "{model}"]))
        self.pm("task", "update", "t1", "--add-label", "ui")
        self.pm("route", "rule", "add", "--label", "ui", "--model", "fast")

    def test_launch_uses_the_rule_then_the_task_model(self):
        self.assertEqual(self.pj("route", "t1")["model"], "fast")
        d = self.launch()
        self.assertEqual((d["model"], d["runner"], d["routed_model"],
                          d["routed_by"]), ("fast", "command", "fast",
                                            "rule 1"))
        self.wait_ended()
        self.assertEqual(self.records()[0]["argv"][1:],
                         ["--model", "fast-id"])
        start = self.events("run_start")[0]["data"]
        self.assertEqual((start["model"], start["routed_model"],
                          start["routed_by"]), ("fast", "fast", "rule 1"))
        self.pm("run", "finish", "t1", "--outcome", "failed")
        # The task's own model wins over the rule.
        self.pm("task", "update", "t1", "--model", "slow")
        d = self.launch()
        self.assertEqual((d["model"], d["routed_by"]), ("slow", "task"))
        self.wait_ended()
        self.assertEqual(self.records()[1]["argv"][1:],
                         ["--model", "slow-id"])

    def test_dry_run_names_the_routed_model(self):
        d = self.pj("worker", "launch", "t1", "--brief", self.brief,
                    "--dry-run")
        self.assertEqual((d["model"], d["routed_model"]), ("fast", "fast"))


# ------------------------------------------------------------ the board

class TestBoardFiles(unittest.TestCase):
    def test_feature_files(self):
        found = board_files.features()
        self.assertEqual(found["task-model"][:2], ("task-model.js", 780))
        self.assertEqual(found["settings-routing"][:2],
                         ("settings-routing.js", 781))
        self.assertIn("780-task-model-routing.css", " ".join(
            __import__("pmtool.board_assets").board_assets.stylesheets()))

    def test_css_uses_tokens_only(self):
        path = os.path.join(os.path.dirname(__file__), "..", "pmtool",
                            "static", "css", "780-task-model-routing.css")
        css = re.sub(r"/\*.*?\*/", "", open(path).read(), flags=re.S)
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
        self.assertNotRegex(css, r"border-radius:\s*\d|box-shadow:\s*\d")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_bulk_plan_and_sentences_for_model_and_size(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        src = os.path.join(os.path.dirname(__file__), "..", "pmtool",
                           "static", "bulk-model.js")
        shutil.copy(src, os.path.join(tmp, "bulk-model.mjs"))
        with open(os.path.join(tmp, "run.mjs"), "w") as f:
            f.write("""
import * as m from "./bulk-model.mjs";
var tasks = [{id: "p--a", project: "p", slug: "a", title: "A", model: null, size: "S"},
             {id: "p--b", project: "p", slug: "b", title: "B", model: "haiku", size: null}];
var p = m.plan(tasks, {model: "haiku", size: "S"});
var back = p.entries.map(m.reverse);
console.log(JSON.stringify({entries: p.entries.map(e => e.changes), unchanged: p.unchanged.length,
  back: back.map(e => e.changes), say: m.phrase(m.summary(p.entries), "2 tasks", {}),
  clear: m.phrase({model: "", size: ""}, "2 tasks", {})}));
""")
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["entries"], [{"model": "haiku"}, {"size": "S"}])
        self.assertEqual(out["back"], [{"model": ""}, {"size": ""}])
        self.assertEqual(out["clear"], "Routed 2 tasks by the rules; cleared "
                                       "the size of 2 tasks")
        self.assertEqual(out["say"], "Set the model of 2 tasks to haiku; set "
                                     "the size of 2 tasks to S")


# ------------------------------------------------------------ Chrome

def prepare_routing(conn):
    from pmtool import model_registry
    active = db.active_sprint(conn, "demo")
    db.add_task(conn, "demo", "route-me", "Route me to the right model",
                labels=["security"], priority="P0",
                sprint=active["name"] if active else None,
                detail="Fix pmtool/a.py and pmtool/b.js. Done when tests "
                       "pass.")
    routing.add_rule(conn, "demo", "sonnet", labels=["security"])
    model_registry.add(conn, "gpt", provider="openai", model_id="gpt-5")
    routing.add_rule(conn, "demo", "gpt", priorities=["P2"], sizes=["L"])
    model_registry.remove(conn, "gpt")
    routing.add_rule(conn, "demo", "haiku", labels=["docs", "ui"],
                     priorities=["P1", "P2"])


VIEWS = ((390, 844), (1024, 768), (1440, 900))
OVERFLOW = ("(function (sel) { var d = document.documentElement;"
            " var n = sel ? document.querySelector(sel) : null;"
            " return {page: d.scrollWidth - window.innerWidth,"
            " box: n ? n.scrollWidth - n.clientWidth : 0}; })(%s)")


def _browser():
    from tests.test_board_leftovers_4 import BROWSER, Browser
    return BROWSER, Browser


@unittest.skipUnless(_browser()[0], "set PM_BROWSER_TESTS=1 to run Chrome "
                                    "checks")
class TestRoutingInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = _browser()[1](cls, n_tasks=12, prepare=prepare_routing)

    def scheme(self, s):
        self.b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": s}])

    def overflow(self, sel=None):
        return self.b.js(OVERFLOW % json.dumps(sel))

    def open_sheet(self):
        b = self.b
        b.open("/?project=demo")
        b.wait("!!document.querySelector('.card-title[data-id=\"demo--route-me\"]')")
        b.js("document.querySelector('.card-title[data-id=\"demo--route-me\"]')"
             ".scrollIntoView({block: 'center'}), 1")
        b.click(*b.center('.card-title[data-id="demo--route-me"]'))
        b.wait("document.getElementById('detail').open")
        return b.wait("(document.getElementById('detail-route-why') || {})"
                      ".textContent", timeout=8)

    def test_sheet_and_settings_at_each_width_and_scheme(self):
        b = self.b
        for w, h in VIEWS:
            for s in ("light", "dark"):
                with self.subTest(width=w, scheme=s):
                    b.size(w, h)
                    self.scheme(s)
                    why = self.open_sheet()
                    self.assertEqual(why, "Model: sonnet (rule 1: label "
                                          "security)")
                    b.js("document.getElementById('detail-route')"
                         ".scrollIntoView({block: 'center'}), 1")
                    time.sleep(0.3)
                    self.assertLessEqual(self.overflow()["page"], 0)
                    self.assertLessEqual(self.overflow("#detail-route")["box"],
                                         0)
                    b.shot("route-sheet-%d-%s" % (w, s))
                    b.open("/settings/models?project=demo")
                    b.wait("document.querySelectorAll('#route-rules "
                           ".route-rule').length >= 3", timeout=8)
                    b.js("document.getElementById('route-rules')"
                         ".scrollIntoView({block: 'start'}), 1")
                    time.sleep(0.3)
                    self.assertLessEqual(self.overflow()["page"], 0)
                    self.assertLessEqual(self.overflow("#route-rules")["box"],
                                         0)
                    warn = b.js("document.querySelector('.route-rule"
                                ".is-skipped .route-warn').textContent")
                    self.assertEqual(warn, "Skipped: model gpt was removed")
                    b.shot("route-settings-%d-%s" % (w, s))

    def test_sheet_edits_the_model_and_size(self):
        b = self.b
        b.size(1024, 768)
        self.scheme("light")
        self.open_sheet()
        b.js("var s = document.getElementById('detail-model'); s.focus();"
             " s.value = 'haiku'; s.dispatchEvent(new Event('change')), 1")
        # Asked again once saved, never before (an early answer is stale).
        b.wait("document.getElementById('detail-route-why').textContent"
               " === 'Model: haiku (set on this task)'", timeout=8)
        b.js("var s = document.getElementById('detail-size');"
             " s.value = 'L'; s.dispatchEvent(new Event('change')), 1")
        b.wait("!document.querySelector('#detail-route .route-hint')"
               ".offsetParent", timeout=8)
        b.js("var s = document.getElementById('detail-model');"
             " s.value = ''; s.dispatchEvent(new Event('change')), 1")
        b.wait("document.getElementById('detail-route-why').textContent === "
               "'Model: sonnet (rule 1: label security)'", timeout=8)
        conn = db.connect(b.db_path)
        try:
            t = db.get_task(conn, "demo", "route-me")
        finally:
            conn.close()
        self.assertEqual((t["model"], t["size"]), (None, "L"))
        self.assertEqual(b.js("document.activeElement.id"), "detail-model")
        b.js("document.getElementById('detail-size').value = '';"
             " document.getElementById('detail-size').dispatchEvent("
             "new Event('change')), 1")
        b.wait("!!document.querySelector('#detail-route .route-hint')"
               ".offsetParent", timeout=8)

    def test_settings_add_move_remove_by_keyboard(self):
        b = self.b
        b.size(1440, 900)
        self.scheme("light")
        b.open("/settings/models?project=demo")
        b.wait("document.querySelectorAll('#route-rules .route-rule').length"
               " === 3", timeout=8)
        b.js("document.getElementById('route-add').focus(), 1")
        b.key("Enter")
        b.wait("document.activeElement.id === 'route-form-h'")
        self.assertEqual(b.shown_order(".route-form-actions button"),
                         ["Cancel", "Save rule"])
        b.shot("route-form-1440-light")
        b.js("document.getElementById('route-labels').focus(), 1")
        for ch in "docs":
            b.key(ch)
        b.js("document.getElementById('route-model').value = 'opus', 1")
        b.key("Enter")  # Enter in a text field saves
        b.wait("document.querySelectorAll('#route-rules .route-rule').length"
               " === 4", timeout=8)
        texts = b.shown_order("#route-rules .route-text")
        self.assertEqual(texts[-1], "label docs → opus")
        self.assertTrue(b.js("document.activeElement.dataset.k.startsWith("
                             "'edit:')"))
        # Move it up with the keyboard: focus stays on its Move up.
        b.js("document.querySelectorAll('#route-rules .route-rule')[3]"
             ".querySelector('[data-k^=\"up:\"]').focus(), 1")
        b.key("Enter")
        b.wait("document.querySelectorAll('#route-rules .route-text')[2]"
               ".textContent === 'label docs → opus'", timeout=8)
        self.assertTrue(b.js("document.activeElement.dataset.k.startsWith("
                             "'up:')"))
        # Remove asks first: Keep, then Remove last; Escape keeps it.
        b.js("document.querySelectorAll('#route-rules .route-rule')[2]"
             ".querySelector('[data-k^=\"remove:\"]').focus(), 1")
        b.key("Enter")
        b.wait("!!document.querySelector('.route-confirm')")
        self.assertEqual(b.shown_order(".route-confirm button"),
                         ["Keep", "Remove"])
        b.key("Escape")
        b.wait("!document.querySelector('.route-confirm')")
        b.js("document.querySelectorAll('#route-rules .route-rule')[2]"
             ".querySelector('[data-k^=\"remove:\"]').click(), 1")
        b.wait("!!document.querySelector('.route-confirm')")
        b.js("document.querySelector('.route-confirm [data-k^=\"yes:\"]')"
             ".click(), 1")
        b.wait("document.querySelectorAll('#route-rules .route-rule').length"
               " === 3", timeout=8)
        self.assertEqual(b.js("document.activeElement.id"), "route-add")
