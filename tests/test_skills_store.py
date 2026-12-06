"""Saved job migrations, store, terminal and board contracts."""

import argparse
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from pmtool import cli, db, models, plugin_trust, project_rename, skills, text_mask
from pmtool.plugins import boot
from pmtool.routes.skills import NETWORK_REFUSAL
from tests import migration_rows
from tests.test_cli import CLITestCase
from tests.test_home_skillpm import ThreeHomesCase
from tests.test_lan import LanCase, SECRET_PROJECT
from tests.test_plugin_support import PluginTestCase
from tests.test_server import ServerTestCase

ROOT = Path(__file__).resolve().parent.parent
BODY = {"slug": "weekly", "title": "Weekly review", "instructions": "Read tasks."}
PUBLIC = {"id", "project", "slug", "title", "description", "instructions",
          "commands", "read_folders", "write_folders", "model", "max_minutes",
          "budget_cents", "revision", "builtin", "created", "updated", "deleted",
          "source_ids", "schedule", "schedule_revision"}
JOB_URL = "/api/skills/alpha/jobs/weekly"


def add_run(conn, job, state="waiting"):
    with db.write_tx(conn):
        return conn.execute(
            "INSERT INTO skill_runs (project, job_id, job_revision, snapshot_json,"
            " state, started, updated) VALUES (?, ?, ?, '{}', ?, ?, ?)",
            (job["project"], job["id"], job["revision"], state, db.now(),
             db.now())).lastrowid


class Presets:
    def fixtures(self, directory):
        self.presets = Path(directory) / "presets"
        self.presets.mkdir()
        patcher = mock.patch.object(skills, "PRESET_DIR", self.presets)
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in skills.BUILTIN_KEYS:
            self.preset(key, 1, key)

    def preset(self, key, version, title):
        (self.presets / (key + ".json")).write_text(json.dumps({
            "version": version, "title": title, "instructions": "Fixture recipe.",
            "commands": ["skill done", "skill ask"],
        }), encoding="utf-8")


class SavedJobCLI(CLITestCase):
    def setUp(self):
        super().setUp()
        presets = mock.patch.object(skills, "PRESET_DIR", Path(self.tmp) / "presets")
        presets.start()
        self.addCleanup(presets.stop)
        self.commands = ("-p", "alpha", "skill")
        env = mock.patch.dict(os.environ, {"PM_HOSTS": "0"})
        env.start()
        self.addCleanup(env.stop)
        for name in (*plugin_trust.AGENT_ENVS, *("PM_SKILL_" + suffix
                     for suffix in ("RUN", "SEGMENT", "TOKEN"))):
            os.environ.pop(name, None)
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "alpha")
        db.upsert_project(self.conn, "beta")

    def file(self, data):
        dest = Path(self.tmp) / "job.json"
        dest.write_text(json.dumps(data), encoding="utf-8")
        return str(dest)

    def test_every_command_and_revision_refusals(self):
        self.assertEqual(self.j(*self.commands, "list")["jobs"], [])
        args = (*self.commands, "add", "--file", self.file(BODY))
        self.assertEqual(self.ok(*args), "Saved Weekly review\n")
        original = self.j(*self.commands, "show", "weekly")["job"]
        self.assertEqual(set(original), PUBLIC)
        self.assertEqual(original["revision"], 1)
        diff = self.file({"title": "Revised"})
        edit = (*self.commands, "edit", "weekly", "--file", diff, "--revision", "1")
        self.assertEqual(self.ok(*edit), "Saved Revised\n")
        self.assertEqual(json.loads(self.pm_fail("--json", *edit)[0]),
                         {"error": skills.STALE})
        copied = self.ok(*self.commands, "copy", "weekly", "--slug", "other")
        self.assertEqual(copied, "Copied Revised (copy)\n")
        delete = (*self.commands, "delete", "weekly", "--revision", "2")
        self.assertEqual(self.ok(*delete), "Deleted Revised\n")
        self.pm_fail(*delete)
        self.ok(*self.commands, "delete", "weekly", "--revision", "3")
        active = self.j(*self.commands, "list")["jobs"]
        self.assertEqual([job["slug"] for job in active], ["other"])
        all_jobs = self.j(*self.commands, "list", "--deleted")["jobs"]
        self.assertEqual([job["slug"] for job in all_jobs], ["weekly", "other"])
        self.pm_fail("-p", "beta", "skill", "show", "weekly")
        self.pm_fail("-p", "beta", "skill", "copy", "weekly", "--slug", "mine")
        self.pm_fail("-p", "beta", "skill", "delete", "weekly", "--revision", "3")
        self.pm_fail("-p", "beta", "skill", "edit", "weekly", "--revision", "3",
                     "--file", diff)

    def test_terminal_and_piped_input_use_existing_writer_rules(self):
        fake = "sk-proj-" + "AB12" * 15
        title = "Title"
        with mock.patch("sys.stdin.isatty", return_value=True):
            result = self.j(*self.commands, "add", "--file", self.file(
                dict(BODY, instructions=fake)))["job"]
        self.assertEqual(result["instructions"], fake)
        proc = subprocess.run(
            [sys.executable, str(ROOT / "bin" / "pm"), "--json", *self.commands,
             "add", "--file", "-"], input=json.dumps(
                 dict(BODY, slug="piped", title=title, instructions=fake)),
            capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn(fake, json.loads(proc.stdout)["job"]["instructions"])

    def test_invalid_files_fail_with_field_and_no_change(self):
        path = Path(self.file(BODY))
        for raw in (b"[]", b"{invalid", b"\xff", b" " * (skills.FILE_BYTES + 1)):
            path.write_bytes(raw)
            out, _ = self.pm_fail("--json", *self.commands, "add", "--file", str(path))
            self.assertIn(json.loads(out)["field"], ("file", "definition"))
        self.assertEqual(self.j(*self.commands, "list")["jobs"], [])

    def test_nonhuman_roles_are_refused_with_hosts_off(self):
        path = self.file(BODY)
        self.ok(*self.commands, "add", "--file", path)
        commands = [
            ("add", "--file", path),
            ("edit", "weekly", "--revision", "1", "--file", path),
            ("copy", "weekly", "--slug", "copy"),
            ("delete", "weekly", "--revision", "1"),
        ]
        for role in ({"CLAUDECODE": "1"}, {"CODEX_THREAD_ID": "fixture"},
                     {"PM_AGENT": "1"}, {"PM_AGENT": "1", "PM_WORKER_TASK": "t"},
                     {"PM_AGENT": "1", "PM_REQUEST": "r"},
                     {"PM_AGENT": "1", "PM_ROADMAP": "r"},
                     {"PM_AGENT": "1", "PM_INSIGHTS": "r"}):
            with self.subTest(role=role), mock.patch.dict(os.environ, role):
                for command in commands:
                    _, err = self.pm_fail(*self.commands, *command)
                    self.assertIn("Only you can change saved jobs.", err)
                    self.pm_fail(*self.commands, *command, "--force-pm")
                self.ok(*self.commands, "list")
                self.ok(*self.commands, "show", "weekly")
        # A saved job marker sends pm to the run's own gate (one JSON body,
        # exit 2: skills-run-engine), even an incomplete one.
        with mock.patch.dict(os.environ, {"PM_SKILL_SEGMENT": ""}):
            for command in (*commands, ("show", "weekly"), ("list",)):
                rc, out, _ = self.run_pm(*self.commands, *command)
                self.assertEqual((rc, json.loads(out)), (2, {
                    "error": "This saved job run is no longer accepting "
                             "commands."}))
        self.assertEqual(len(self.j(*self.commands, "list")["jobs"]), 1)


class SavedJobRoutes(Presets, ServerTestCase):
    def setUp(self):
        super().setUp()
        self.fixtures(self._tmp.name)

    def call(self, method, path, body=None, status=200, **kwargs):
        resp, data = self.request(method, path, body=body, **kwargs)
        self.assertEqual(resp.status, status, data)
        return json.loads(data)

    def test_routes_and_cli_share_shapes(self):
        job = self.post("/api/skills/alpha", BODY, status=201)
        self.assertEqual(set(job["job"]), PUBLIC)
        self.assertEqual(job, self.get(JOB_URL))
        result = subprocess.run(
            [sys.executable, str(ROOT / "bin" / "pm"), "--json", "-p", "alpha",
             "skill", "show", "weekly"], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(job, json.loads(result.stdout))
        listing = self.get("/api/skills/alpha")
        self.assertEqual(set(listing), {"project", "jobs", "models"})
        self.assertEqual(set(listing["jobs"][-1]), PUBLIC | {
            "latest_run", "run_disabled_reason"})
        self.assertEqual(listing["jobs"][-1]["run_disabled_reason"], skills.NO_MODEL)
        out = self.call("PATCH", JOB_URL, {"revision": 1, "changes": {"title": "New"}})
        self.assertEqual(out["job"]["revision"], 2)
        copy = self.post(JOB_URL + "/copy", {"slug": "clone"}, status=201)["job"]
        self.assertEqual((copy["title"], copy["builtin"]), ("New (copy)", None))
        self.assertEqual(self.call("DELETE", JOB_URL + "?revision=1", status=409),
                         {"error": skills.STALE})
        deleted = self.call("DELETE", JOB_URL + "?revision=2")["job"]
        self.assertIsNotNone(deleted["deleted"])
        self.assertEqual(deleted["revision"], 3)
        self.assertNotIn("weekly", [job["slug"] for job in self.get(
            "/api/skills/alpha")["jobs"]])
        self.assertIn("weekly", [job["slug"] for job in self.get(
            "/api/skills/alpha?deleted=1")["jobs"]])

    def test_builtin_preview_refusal_and_copy(self):
        url = "/api/skills/alpha/jobs/builtin-sort-triage"
        original = self.get(url)["job"]
        self.assertIsNone(original["id"])
        self.assertEqual(original["revision"], 0)
        saved = self.call("PATCH", url, {"revision": 0, "changes": {}})["job"]
        self.assertEqual(saved["revision"], 1)
        self.preset("sort-triage", 2, "New recipe")
        self.assertEqual(self.call("PATCH", url, {"revision": 1, "changes": {}},
                                   status=409), {"error": skills.STALE})
        preview = self.get(url)["job"]
        self.assertEqual((preview["revision"], preview["title"]), (2, "New recipe"))
        copy = self.post(url + "/copy", {"slug": "recipe", "builtin_version": True},
                         status=201)["job"]
        self.assertEqual(copy["title"], "New recipe (copy)")
        self.assertEqual(self.call("PATCH", url, {"revision": 2, "changes": {}})["job"],
                         self.get(url)["job"])

    def test_cross_project_validation_and_page_token(self):
        self.post("/api/skills/alpha", BODY, status=201)
        for method, suffix, body in (("GET", "", None),
                                     ("PATCH", "", {"revision": 1, "changes": {}}),
                                     ("DELETE", "?revision=1", None),
                                     ("POST", "/copy", {"slug": "another"})):
            self.call(method, "/api/skills/beta/jobs/weekly" + suffix, body, status=404)
        self.get("/api/skills/absent", status=404)
        for field, value in (("revision", True), ("changes", {"slug": "new"}),
                             ("changes", {"max_minutes": 0})):
            body = {"revision": 1, "changes": {}, field: value}
            out = self.call("PATCH", JOB_URL, body, status=400)
            self.assertEqual(set(out), {"error", "field"})
        self.call("POST", "/api/skills/alpha", BODY, status=403,
                  headers={"X-PM-Token": None})

    def test_board_writer_preserves_user_words_and_logs_only_metadata(self):
        fake = "sk-proj-" + "AB12" * 15
        job = self.post("/api/skills/alpha", dict(BODY, instructions=fake),
                        status=201)["job"]
        self.assertEqual(job["instructions"], fake)
        conn = db.connect()
        self.addCleanup(conn.close)
        event = db.list_events(conn, "alpha", limit=1)[0]
        self.assertEqual((event["kind"], event["data"]),
                         ("skill_job_add", {"slug": "weekly", "revision": 1}))


class SavedJobLAN(LanCase):
    def test_session_can_read_but_all_mutations_are_local(self):
        c = self.cookie()
        tok = self.page_token(c)
        root = "/api/skills/" + SECRET_PROJECT
        resp, _ = self.request("GET", root, cookie=c)
        self.assertEqual(resp.status, 200)
        self.assertEqual(self.request("GET", root)[0].status, 401)
        for method, suffix, content in (("POST", "", BODY),
                                       ("PATCH", "/jobs/weekly", {}),
                                       ("POST", "/jobs/weekly/copy", {}),
                                       ("DELETE", "/jobs/weekly?revision=1", None)):
            resp, data = self.request(method, root + suffix, body=content,
                                      cookie=c, headers={"X-PM-Token": tok})
            self.assertEqual((resp.status, json.loads(data)),
                             (403, {"error": NETWORK_REFUSAL}))


class SavedJobStore(Presets, unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.fixtures(tmp.name)
        self.conn = db.connect(os.path.join(tmp.name, "pm.db"))
        self.addCleanup(self.conn.close)
        for project in ("alpha", "beta"):
            db.upsert_project(self.conn, project)

    def add(self, **changes):
        return skills.add(self.conn, "alpha", dict(BODY, **changes),
                          writer=text_mask.USER)["job"]

    def edit(self, job, **changes):
        return skills.edit(self.conn, "alpha", job["slug"],
                           {"revision": job["revision"], "changes": changes},
                           writer=text_mask.USER)["job"]

    def test_defaults_and_normalization(self):
        job = self.add(title=" É ", instructions="read\r\n\tnotes ", commands=[
            "triage list", "skill export"], read_folders=["b", "a/x"],
            write_folders=["dest"])
        self.assertEqual((job["title"], job["description"], job["instructions"]),
                         ("É", "", "read\n\tnotes"))
        self.assertEqual(job["commands"], ["skill export", "triage list"])
        self.assertEqual(job["read_folders"], ["a/x", "b"])
        self.assertEqual(job["max_minutes"], 10)
        for field in ("model", "budget_cents", "builtin", "deleted"):
            self.assertIsNone(job[field])
        self.assertEqual(self.edit(job, title=" É "), job)
        stored = self.conn.execute("SELECT commands_json FROM skill_jobs").fetchone()[0]
        self.assertEqual(stored, '["skill export","triage list"]')

    def test_limits_and_validation(self):
        for field in ("title", "description"):
            with self.subTest(field=field), self.assertRaisesRegex(
                    skills.Invalid, r"^Use a single line\.$"):
                self.add(**{field: "first\r\nsecond"})
        bad = [
            ("slug", "UP"), ("slug", "a--b"), ("slug", "a" * 49),
            ("slug", "builtin-mine"), ("title", "a\n"), ("title", "é" * 41),
            ("title", "\ud800"), ("description", "é" * 121),
            ("instructions", "x" * 8193), ("instructions", "\0"),
            ("commands", ["unknown"]), ("commands", ["task list", "task list"]),
            ("commands", "task list"), ("write_folders", ["/tmp"]),
            ("read_folders", ["a/../b"]), ("read_folders", ["a//b"]),
            ("read_folders", [".local"]), ("read_folders", ["abc/"]),
            ("read_folders", ["a" * 65]), ("model", "missing"),
            ("max_minutes", True), ("max_minutes", 61), ("budget_cents", False),
            ("budget_cents", 10001), ("budget_cents", 1), ("id", 2),
        ]
        for field, value in bad:
            with self.subTest(field=field, value=str(value)[:35]):
                with self.assertRaises(skills.Invalid) as err:
                    self.add(**{field: value})
                self.assertEqual(err.exception.field, field)
        with self.assertRaisesRegex(skills.Invalid, "Choose a write folder"):
            self.add(commands=["skill export"])
        for n in range(100):
            self.add(slug="check-%d" % n)
        with self.assertRaisesRegex(skills.Invalid, "100 active"):
            self.add()
        skills.delete(self.conn, "alpha", "check-0", 1)
        self.add()
        with self.assertRaisesRegex(skills.Invalid, "already in use"):
            self.add(slug="check-0")

    def test_model_options_and_disabled_reason_order(self):
        for name, options in (("cost", {"price": {"input": 1, "output": 2}, "extra": True}),
                              ("no-cost", {"price": {"input": 1}}),
                              ("custom", {"command": "never-called"})):
            models.add_model(self.conn, name, "openai", model_id=name,
                             runner="codex", options=options)
        models.add_model(self.conn, "no-id", "openai", runner="codex")
        models.add_model(self.conn, "endpoint", "openai", model_id="e",
                         runner="codex", base_url="https://example.com")
        options = {m["name"]: m for m in skills.eligible_models(self.conn)}
        self.assertEqual(options["cost"], {"name": "cost", "model_id": "cost",
                                          "runner": "codex", "priced": True})
        self.assertEqual(options["opus"]["runner"], "claude")
        self.assertFalse(options["no-cost"]["priced"])
        self.assertFalse({"custom", "no-id", "endpoint"} & options.keys())
        with self.assertRaisesRegex(skills.Invalid, skills.NO_PRICE):
            self.add(model="no-cost", budget_cents=20)
        job = self.add(model="cost", budget_cents=20)
        models.update_model(self.conn, "cost", enabled=False)
        self.assertEqual(skills.list_jobs(self.conn, "alpha")["jobs"][-1][
            "run_disabled_reason"], skills.NO_MODEL)
        self.assertIsNone(self.edit(job, budget_cents=None)["budget_cents"])

    def test_effective_presets_preserve_edits_deletion_model_and_history(self):
        for project in ("alpha", "beta"):
            jobs = skills.list_jobs(self.conn, project)["jobs"]
            self.assertEqual([j["builtin"]["key"] for j in jobs], list(skills.BUILTIN_KEYS))
            self.assertEqual([j["revision"] for j in jobs], [0] * len(skills.BUILTIN_KEYS))
        jobs = {job["builtin"]["key"]: job for job in skills.list_jobs(self.conn, "alpha")["jobs"]}
        first, second, third = (jobs[key] for key in ("sort-triage", "sprint-status", "tidy-knowledge"))
        copied = skills.copy(self.conn, "alpha", first["slug"], {"slug": "copy"},
                             writer=text_mask.USER)["job"]
        self.assertIsNone(copied["builtin"])
        self.assertIsNone(skills.show(self.conn, "alpha", first["slug"])["job"]["id"])
        first = self.edit(first, model="opus")
        self.assertFalse(first["builtin"]["customized"])
        self.assertEqual(first["revision"], 2)
        third = skills.delete(self.conn, "alpha", third["slug"], 0)["job"]
        second = self.edit(second, title="Mine")
        run = add_run(self.conn, first, "succeeded")
        for key in skills.BUILTIN_KEYS:
            self.preset(key, 2, "Version 2: " + key)
        jobs = skills.list_jobs(self.conn, "alpha", deleted=True)["jobs"]
        preview = jobs[0]
        self.assertEqual(preview["title"], "Version 2: sort-triage")
        self.assertEqual((preview["revision"], preview["model"]), (3, "opus"))
        self.assertEqual(preview["latest_run"]["id"], run)
        self.assertEqual(self.conn.execute("SELECT revision FROM skill_jobs WHERE id = ?",
                                           (first["id"],)).fetchone()[0], 2)
        self.assertEqual(jobs[1]["title"], "Mine")
        self.assertEqual(jobs[1]["builtin"], {"key": "sprint-status", "version": 1,
                                            "customized": True, "available_version": 2})
        self.assertEqual(jobs[2]["deleted"], third["deleted"])
        self.assertEqual(jobs[2]["title"], third["title"])
        copy = skills.copy(self.conn, "alpha", third["slug"],
                           {"slug": "fresh", "builtin_version": True},
                           writer=text_mask.USER)["job"]
        self.assertEqual(copy["title"], "Version 2: tidy-knowledge (copy)")
        with self.assertRaisesRegex(skills.Conflict, skills.STALE):
            self.edit(first)
        saved = self.edit(preview)
        self.assertEqual((saved["id"], saved["revision"], saved["model"]),
                         (first["id"], 3, "opus"))
        self.assertEqual(self.conn.execute("SELECT job_id FROM skill_runs WHERE id = ?",
                                           (run,)).fetchone()[0], first["id"])

    def test_waiting_blocks_edit_delete_and_rename_but_allows_copy(self):
        job = self.add(title="é" * 40)
        run = add_run(self.conn, job)
        with self.assertRaisesRegex(skills.Conflict, skills.OPEN_JOB):
            self.edit(job, title="Change")
        with self.assertRaisesRegex(skills.Conflict, skills.OPEN_JOB):
            skills.delete(self.conn, "alpha", job["slug"], 1)
        with self.assertRaisesRegex(cli.PMError, "open saved job run"):
            project_rename.rename(self.conn, "alpha", "renamed", db_only=True, force=True)
        copy = skills.copy(self.conn, "alpha", job["slug"], {"slug": "duplicate"},
                           writer=text_mask.USER)["job"]
        self.assertEqual(copy["title"], "é" * 36 + " (copy)")
        with self.assertRaises(sqlite3.IntegrityError):
            add_run(self.conn, job, "starting")
        with self.assertRaises(sqlite3.IntegrityError):
            add_run(self.conn, dict(job, project="beta"))
        with self.conn:
            self.conn.execute("UPDATE skill_runs SET state = 'stopped' WHERE id = ?", (run,))
        project_rename.rename_rows(self.conn, "alpha", "renamed")
        self.assertEqual(skills.show(self.conn, "renamed", job["slug"])["job"]["id"], job["id"])
        self.assertEqual(tuple(self.conn.execute(
            "SELECT project, job_id FROM skill_runs").fetchone()), ("renamed", job["id"]))
        with self.conn:
            self.conn.execute("DELETE FROM projects WHERE name = 'renamed'")
        self.assertEqual(self.conn.execute("SELECT count(*) FROM skill_jobs").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM skill_runs").fetchone()[0], 0)


class SavedJobMigration(unittest.TestCase):
    def test_v22_upgrades_without_backfill(self):
        v22 = next(i for i, step in enumerate(db.MIGRATIONS)
                   if "CREATE TABLE skill_jobs" in (step if isinstance(step, str) else step[0]))
        self.assertEqual(v22, 22)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "pm.db")
            with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:v22]):
                with db.connect(path) as old:
                    db.upsert_project(old, "legacy", goal="g", hidden=True)
                    db.add_task(old, "legacy", "one", "Task one")
                    old.execute("INSERT INTO events (ts, project, kind, data)"
                                " VALUES (?, 'legacy', 'old', 'invalid JSON')", (db.now(),))
                    before = [migration_rows.take(old, t, order="rowid") for t in
                              ("projects", "tasks", "events", "images", "sprints")]
                old.close()
            conn = db.connect(path)
            self.addCleanup(conn.close)
            self.assertEqual(db.migrate(conn), len(db.MIGRATIONS))
            for snap in before:
                self.assertEqual(migration_rows.now(conn, snap), snap.rows)
            self.assertEqual(conn.execute("SELECT count(*) FROM skill_jobs").fetchone()[0], 0)
            indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master"
                                                 " WHERE type = 'index'")}
            self.assertTrue({"skill_runs_one_open", "skill_runs_history",
                             "skill_runs_project_open", "skill_run_events"} <= indexes)

    def test_home_migrate_preserves_jobs_and_runs(self):
        case = ThreeHomesCase()
        case.setUp()
        self.addCleanup(case.doCleanups)
        before = case.servicepm_state()
        conn = db.connect(before)
        with conn:
            job = skills.add(conn, "demo", BODY, writer=text_mask.USER)["job"]
            run = add_run(conn, job, "succeeded")
        conn.close()
        case.pm("home", "migrate")
        copied = db.connect(os.path.join(case.new, "pm.db"))
        self.addCleanup(copied.close)
        self.assertEqual(skills.show(copied, "demo", "weekly")["job"], job)
        self.assertEqual(copied.execute("SELECT id FROM skill_runs").fetchone()[0], run)


class SavedJobPluginCollision(PluginTestCase):
    def test_enabled_plugin_cannot_take_pm_skill(self):
        self.plugin("taker", self.mark("taker") + "def setup(api):\n"
                    "    api.command('skill', print)\n",
                    provides={"commands": ["skill"]})
        kernel = self.kernel()
        parser = cli.build_parser(plugins=False)
        commands = next(a for a in parser._actions
                        if isinstance(a, argparse._SubParsersAction))
        with mock.patch("pmtool.plugins.kernel.current", return_value=kernel), \
                mock.patch("pmtool.plugins.state.read", return_value=self.state("taker")):
            self.assertEqual(boot.mount_cli(commands), [])
        self.assertIn("collides with a built-in", kernel.plugins["taker"].error)
        self.assertFalse(self.marked("taker"))
        self.assertEqual(parser.parse_args(["skill", "list"]).func.__name__, "cmd_list")
