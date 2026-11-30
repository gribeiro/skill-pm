"""The knowledge base (kb-design-store): the v12 migration, pmtool/kb.py,
``pm kb`` (pmtool/kb_cli.py) and the built-in plugin ``kb``
(pmtool/plugins/builtin/kb/). Design: docs/kb/design.md.

What the task's "Done when" asks for, in order: append-only history,
failed attempts kept, provenance on every write, masking with a planted
key, plugin off, export of an entry as Markdown."""

import contextlib
import inspect
import json
import os
import pathlib
import re
import sqlite3
import tempfile
import time
import unittest
from unittest import mock

from pmtool import db, kb, plugin_trust, project_rename, runs, text_mask
from pmtool.plugins import kernel as kernel_mod
from pmtool.plugins import state as state_mod
from tests import migration_rows
from tests.test_cli import CLITestCase
from tests.test_plugin_board import BoardPluginTestCase
from tests.test_plugin_support import REAL_BUILTIN_DIR
from tests.test_text_mask import planted

AGENT_VARS = plugin_trust.AGENT_ENVS + (
    "PM_WORKER_TASK", "PM_WORKER_RUN", "PM_WORKER_MODEL", "PM_NO_PLUGINS")
ROOT = pathlib.Path(__file__).resolve().parent.parent


def v12_index():
    for i, step in enumerate(db.MIGRATIONS):
        sql = step if isinstance(step, str) else step[0]
        if "CREATE TABLE IF NOT EXISTS kb_entries" in sql:
            return i
    raise AssertionError("no v12 migration")


def clean_env(**extra):
    """The environment without agent and worker variables, plus ``extra``."""
    env = {k: v for k, v in os.environ.items() if k not in AGENT_VARS}
    env.update(extra)
    return mock.patch.dict(os.environ, env, clear=True)


@contextlib.contextmanager
def as_user():
    """``pm`` run by the user at a terminal."""
    with clean_env(), mock.patch.object(text_mask, "cli_writer",
                                        return_value=text_mask.USER):
        yield


class KBTestCase(CLITestCase):
    """A project ``demo`` with a task, the real built-in plugins, and no
    agent variables unless a test sets them."""

    def setUp(self):
        super().setUp()
        p = mock.patch.object(kernel_mod, "BUILTIN_DIR", REAL_BUILTIN_DIR)
        p.start()
        self.addCleanup(p.stop)
        env = clean_env(CLAUDECODE="1")
        env.start()
        self.addCleanup(env.stop)
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "demo")
        db.add_task(self.conn, "demo", "flaky", "Fix flaky tests")

    def pm(self, *argv):
        return self.ok("-p", "demo", *argv)

    def pj(self, *argv):
        return self.j("-p", "demo", *argv)

    def pm_err(self, *argv):
        return self.pm_fail("-p", "demo", *argv)[1]

    def problem(self, slug="merge-lock"):
        return self.pj("kb", "add", slug, "Merge lock times out",
                       "--summary", "index.lock left by a crashed merge",
                       "--tag", "git")

    def rows(self, table):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM %s ORDER BY rowid" % table)]

    def events(self, prefix="kb_"):
        return [(r["kind"], json.loads(r["data"])) for r in self.conn.execute(
            "SELECT kind, data FROM events WHERE kind LIKE ? ORDER BY id",
            (prefix + "%",))]


# ---------------------------------------------------------------- migration

class TestMigration(unittest.TestCase):
    def test_v12_is_additive_and_idempotent(self):
        idx = v12_index()
        self.assertEqual(idx, 11)
        sql = db.MIGRATIONS[idx]
        self.assertIsInstance(sql, str)
        self.assertNotRegex(sql, r"(?i)\b(DROP|DELETE FROM|UPDATE \w+ SET|"
                                 r"ALTER TABLE)\b")
        for stmt in re.findall(r"(?i)\bCREATE (?:UNIQUE )?(?:TABLE|INDEX)"
                               r"\s+(?:IF NOT EXISTS\s+)?\w+", sql):
            self.assertIn("IF NOT EXISTS", stmt.upper())

    def test_v11_db_with_data_upgrades_untouched(self):
        idx = v12_index()
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "v11.db"
            old = sqlite3.connect(str(path))
            old.row_factory = sqlite3.Row
            old.execute("PRAGMA foreign_keys = ON")
            with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:idx]):
                self.assertEqual(db.migrate(old), 11)
                db.upsert_project(old, "legacy", goal="g")
                db.add_task(old, "legacy", "t1", "Task one", detail="d")
            before = [migration_rows.take(old, t)
                      for t in ("projects", "tasks", "events")]
            old.close()
            conn = db.connect(path)
            try:
                self.assertEqual(conn.execute("PRAGMA user_version")
                                 .fetchone()[0], len(db.MIGRATIONS))
                for snap in before:
                    self.assertEqual(migration_rows.now(conn, snap),
                                     snap.rows, snap.table)
                # Running the step again (a half-applied copy) is harmless.
                conn.executescript(db.MIGRATIONS[idx])
                self.assertEqual(db.migrate(conn), len(db.MIGRATIONS))
                kb.add_entry(conn, "legacy", "x", "X")
                self.assertEqual(len(kb.list_entries(conn, "legacy")), 1)
            finally:
                conn.close()

    def test_rename_plan_knows_the_tables(self):
        for t in ("kb_entries", "kb_attempts", "kb_outcomes", "kb_links",
                  "kb_history"):
            self.assertIn(t, project_rename.TABLES)


# ---------------------------------------------------------------- history

class TestAppendOnly(KBTestCase):
    def test_storage_never_updates_attempts_outcomes_or_history(self):
        src = inspect.getsource(kb)
        for table in ("kb_attempts", "kb_outcomes", "kb_history",
                      "kb_links"):
            self.assertNotRegex(src, r"UPDATE\s+%s\b" % table)
        for table in ("kb_attempts", "kb_outcomes", "kb_history"):
            self.assertNotRegex(src, r"DELETE FROM\s+%s\b" % table)
        # The only DELETE of an entry is purge (the user's, of a removed
        # entry); links are removed by unlink, recorded in the history.
        self.assertEqual(re.findall(r"DELETE FROM (\w+)", src),
                         ["kb_links", "kb_entries"])
        public = [n for n, f in inspect.getmembers(kb, inspect.isfunction)
                  if not n.startswith("_") and f.__module__ == kb.__name__]
        self.assertFalse([n for n in public if re.match(
            r"(edit|update|set|change)_(attempt|outcome)", n)])

    def test_attempts_append_in_order_and_outcome_is_recorded_once(self):
        self.problem()
        a1 = self.pj("kb", "attempt", "merge-lock", "--change", "retry git",
                     "--rationale", "the lock is transient",
                     "--predicted", "test_merge passes 20 of 20")
        a2 = self.pj("kb", "attempt", "merge-lock", "--change",
                     "delete stale locks")
        self.assertEqual((a1["seq"], a2["seq"]), (1, 2))
        self.assertIsNone(a1["outcome"])
        self.pj("kb", "outcome", "merge-lock", "1", "failed", "--observed",
                "18 of 20")
        err = self.pm_err("kb", "outcome", "merge-lock", "1", "worked")
        self.assertIn("already has an outcome", err)
        self.assertIn("--correct", err)
        self.assertIn("no outcome to correct",
                      self.pm_err("kb", "outcome", "merge-lock", "2", "worked",
                                "--correct"))
        fixed = self.pj("kb", "outcome", "merge-lock", "1", "mixed",
                        "--observed", "only while the process lives",
                        "--correct")
        self.assertEqual([o["status"] for o in fixed["outcomes"]],
                         ["failed", "mixed"])
        self.assertEqual(fixed["outcome"]["status"], "mixed")
        self.assertEqual(fixed["outcomes"][1]["corrects"],
                         fixed["outcomes"][0]["id"])
        # A second correction corrects the current one, never an old one.
        again = self.pj("kb", "outcome", "merge-lock", "1", "worked",
                        "--correct")
        self.assertEqual(again["outcomes"][2]["corrects"],
                         again["outcomes"][1]["id"])
        # The attempt's text is as first written.
        e = self.pj("kb", "show", "merge-lock")
        self.assertEqual(e["attempts"][0]["change"], "retry git")
        self.assertEqual(e["attempts"][0]["predicted"],
                         "test_merge passes 20 of 20")
        # The database refuses a second first outcome too.
        att = self.rows("kb_attempts")[0]["id"]
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO kb_outcomes (attempt_id, status, writer, author,"
                " host, created) VALUES (?, 'worked', 'agent', 'agent',"
                " 'script', 'x')", (att,))

    def test_agents_appending_at_once_get_distinct_numbers(self):
        import threading
        self.problem()
        errors = []

        def append(n):
            conn = db.connect()
            try:
                for i in range(15):
                    kb.add_attempt(conn, "demo", "merge-lock",
                                   "w%d-%d" % (n, i))
            except Exception as e:  # noqa: BLE001 - reported below
                errors.append(e)
            finally:
                conn.close()
        threads = [threading.Thread(target=append, args=(n,))
                   for n in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        self.assertEqual(errors, [])
        seqs = [r["seq"] for r in self.rows("kb_attempts")]
        self.assertEqual(sorted(seqs), list(range(1, 46)))

    def test_failed_attempts_are_kept_everywhere(self):
        self.problem()
        self.pm("kb", "attempt", "merge-lock", "--change", "retry",
                "--outcome", "failed", "--observed", "still flaky")
        self.pm("kb", "attempt", "merge-lock", "--change", "stale-lock "
                "cleanup", "--outcome", "worked")
        e = self.pj("kb", "show", "merge-lock")
        self.assertEqual([a["outcome"]["status"] for a in e["attempts"]],
                         ["failed", "worked"])
        self.assertEqual(e["counts"]["failed"], 1)
        listed = self.pj("kb", "list")["entries"][0]
        self.assertEqual((listed["attempts"], listed["counts"]["failed"],
                          listed["latest"]), (2, 1, {"seq": 2,
                                                     "status": "worked",
                                                     "basis": "claimed"}))
        md = self.pm("kb", "export", "merge-lock")
        self.assertIn("### 1. failed (claimed): retry", md)
        self.assertIn("still flaky", md)
        self.assertIn("### 2. worked (claimed, not yet observed): "
                      "stale-lock cleanup", md)
        hits = self.pj("kb", "search", "flaky")["results"]
        self.assertEqual([h["slug"] for h in hits], ["merge-lock"])

    def test_edits_are_recorded_with_before_and_after(self):
        self.problem()
        self.pm("kb", "edit", "merge-lock", "--title", "Merge lock races",
                "--tag", "ci", "--untag", "git")
        out = self.pm("kb", "edit", "merge-lock", "--title",
                      "Merge lock races")
        self.assertIn("nothing changed", out)
        self.pm("kb", "link", "merge-lock", "flaky")
        self.pm("kb", "unlink", "merge-lock", "flaky")
        h = self.pj("kb", "show", "merge-lock", "--history")["history"]
        self.assertEqual([x["action"] for x in h],
                         ["add", "edit", "link", "unlink"])
        self.assertEqual(h[1]["before"], {"title": "Merge lock times out",
                                          "tags": ["git"]})
        self.assertEqual(h[1]["after"], {"title": "Merge lock races",
                                         "tags": ["ci"]})
        # Replaying the history from the add rebuilds the entry.
        state = dict(h[0]["after"])
        for x in h[1:]:
            if x["action"] == "edit":
                state.update(x["after"])
        e = self.pj("kb", "show", "merge-lock")
        for k in ("title", "summary", "tags", "kind"):
            self.assertEqual(state[k], e[k], k)
        # Writes only: an agent's `pm kb show` also logs a quiet kb_read
        # (kb-briefs; tests/test_kb_brief.py).
        ev = [x for x in self.events() if x[0] != "kb_read"]
        self.assertEqual([k for k, _ in ev],
                         ["kb_add", "kb_edit", "kb_link", "kb_unlink"])
        self.assertEqual(ev[1][1]["before"]["title"], "Merge lock times out")
        md = self.pm("kb", "show", "merge-lock", "--history")
        self.assertIn("edited tags, title by agent", md)

    def test_remove_restore_purge_are_the_users(self):
        self.problem()
        self.pm("kb", "attempt", "merge-lock", "--change", "x")
        self.assertIn("the user's action",
                      self.pm_err("kb", "remove", "merge-lock"))
        with as_user():
            self.assertIn("pm kb restore merge-lock",
                          self.pm("kb", "remove", "merge-lock"))
            self.assertEqual(self.pj("kb", "list")["entries"], [])
            self.assertEqual(self.pj("kb", "search", "merge")["results"], [])
            self.assertEqual([e["slug"] for e in self.pj(
                "kb", "list", "--removed")["entries"]], ["merge-lock"])
        self.assertIn("was removed", self.pm_err("kb", "attempt", "merge-lock",
                                               "--change", "y"))
        self.assertIn("removed", self.pm_err("kb", "add", "merge-lock", "X"))
        self.assertIn("the user's action",
                      self.pm_err("kb", "restore", "merge-lock"))
        with as_user():
            self.pm("kb", "restore", "merge-lock")
            self.assertIn("remove entry", self.pm_err("kb", "remove",
                                                    "merge-lock", "--purge"))
            self.pm("kb", "remove", "merge-lock")
            self.assertIn("for good", self.pm("kb", "remove", "merge-lock",
                                              "--purge"))
        for t in ("kb_entries", "kb_attempts", "kb_history", "kb_links"):
            self.assertEqual(self.rows(t), [], t)
        self.assertEqual([k for k, _ in self.events()],
                         ["kb_add", "kb_attempt", "kb_remove", "kb_restore",
                          "kb_remove", "kb_purge"])


# ---------------------------------------------------------------- provenance

class TestProvenance(KBTestCase):
    def all_prov_rows(self):
        out = []
        for t in ("kb_attempts", "kb_outcomes", "kb_history"):
            out += [(t, r) for r in self.rows(t)]
        return out

    def test_every_write_has_provenance(self):
        self.problem()
        self.pm("kb", "attempt", "merge-lock", "--change", "c",
                "--outcome", "failed")
        self.pm("kb", "outcome", "merge-lock", "1", "mixed", "--correct")
        self.pm("kb", "edit", "merge-lock", "--summary", "s2")
        self.pm("kb", "link", "merge-lock", "flaky")
        with as_user():
            self.pm("kb", "remove", "merge-lock")
            self.pm("kb", "restore", "merge-lock")
        rows = self.all_prov_rows()
        self.assertEqual(len(rows), 8)
        for t, r in rows:
            with self.subTest(table=t, row=r["id"]):
                self.assertIn(r["writer"], ("user", "agent"))
                self.assertIn(r["author"], kb.AUTHORS)
                self.assertIn(r["host"], kb.HOSTS)
                self.assertTrue(r["created"])
        agent = [r for _, r in rows if r["writer"] == "agent"]
        self.assertTrue(all((r["author"], r["host"]) == ("agent",
                                                         "claude-code")
                            for r in agent))
        user = [r for _, r in rows if r["writer"] == "user"]
        self.assertEqual([(r["author"], r["host"]) for r in user],
                         [("you", "terminal")] * 2)
        for kind, data in self.events():
            self.assertIn("author", data, kind)
            self.assertIn("writer", data, kind)

    def test_worker_variables_fill_task_run_and_model(self):
        conn = self.conn
        runs.start_run(conn, "demo", "flaky", model="opus")
        with clean_env(CLAUDECODE="1", PM_AGENT="1", PM_WORKER_TASK="flaky",
                       PM_WORKER_RUN="1", PM_WORKER_MODEL="claude-opus-5"):
            self.problem()
            a = self.pj("kb", "attempt", "merge-lock", "--change", "c",
                        "--commit", "ABCDEF1")
        self.assertEqual(a["provenance"], {
            "writer": "agent", "author": "worker", "host": "claude-code",
            "task": "flaky", "run": 1, "model": "claude-opus-5",
            "commit": "abcdef1"})
        e = self.pj("kb", "show", "merge-lock")
        self.assertEqual(e["created_by"]["task"], "flaky")
        self.assertEqual(self.events()[1][1]["run"], 1)

    def test_provenance_is_checked(self):
        self.problem()
        attempt = ("kb", "attempt", "merge-lock", "--change", "c")
        self.assertIn("no task 'nope'",
                      self.pm_err(*attempt, "--task", "nope"))
        self.assertIn("has no run #3",
                      self.pm_err(*attempt, "--task", "flaky", "--run", "3"))
        self.assertIn("needs its task", self.pm_err(*attempt, "--run", "1"))
        self.assertIn("not a commit", self.pm_err(*attempt, "--commit",
                                                "not-a-ref"))
        self.assertIn('author "you" is for the user',
                      self.pm_err(*attempt, "--author", "you"))
        # A host session counts as the PM while hosts are off (a temp
        # database); PM_AGENT alone is a squad lead pm started.
        for host, var, author in (("codex", "CODEX_THREAD_ID", "pm"),
                                  ("antigravity", "ANTIGRAVITY_AGENT", "pm"),
                                  ("pm-agent", "PM_AGENT", "lead")):
            with clean_env(**{var: "1"}):
                a = self.pj(*attempt, "--author", author)
            self.assertEqual((a["provenance"]["host"],
                              a["provenance"]["author"]), (host, author))
        with clean_env():
            # No terminal and no agent variable: an agent's script.
            a = self.pj(*attempt)
        self.assertEqual((a["provenance"]["writer"], a["provenance"]["host"]),
                         ("agent", "script"))


# ---------------------------------------------------------------- masking

class TestMasking(KBTestCase):
    def test_agent_text_is_masked_everywhere(self):
        secret, mark = planted(0)
        s = "see " + secret
        self.pm("kb", "add", "leak", "Title " + secret, "--summary", s,
                "--body", s)
        self.pm("kb", "attempt", "leak", "--change", s, "--rationale", s,
                "--predicted", s, "--outcome", "failed", "--observed", s)
        self.pm("kb", "attempt", "leak", "--change", "c2")
        self.pm("kb", "outcome", "leak", "2", "unknown", "--observed", s)
        self.pm("kb", "edit", "leak", "--title", "New " + secret,
                "--summary", "x " + secret)
        dump = "\n".join(
            "\n".join(str(v) for v in r)
            for t in ("kb_entries", "kb_attempts", "kb_outcomes",
                      "kb_history", "events")
            for r in self.conn.execute("SELECT * FROM %s" % t))
        self.assertNotIn(mark, dump)
        self.assertIn(text_mask.MASK, dump)
        self.assertNotIn(mark, self.pm("kb", "export", "--history"))

    def test_user_text_is_stored_as_typed_with_a_warning(self):
        secret, mark = planted(1)
        with as_user():
            rc, out, err = self.run_pm("-p", "demo", "kb", "add", "mine",
                                       "Mine", "--body", "key " + secret)
        self.assertEqual(rc, 0, err)
        self.assertIn("warning: This looks like it contains a secret", err)
        self.assertIn(mark, self.rows("kb_entries")[0]["body"])
        # Events are masked whoever wrote them.
        self.assertNotIn(mark, json.dumps(self.events()))

    def test_identifiers_with_a_secret_are_refused(self):
        aws = "AKIA" + "IOSFODNN7EXAMPLE"
        self.problem()
        for argv in (("kb", "add", "x-" + aws.lower(), "T"),
                     ("kb", "add", "ok", "T", "--tag", aws.lower()),
                     ("kb", "attempt", "merge-lock", "--change", "c",
                      "--file", "keys/" + aws + ".pem"),
                     ("kb", "edit", "merge-lock", "--tag", aws.lower())):
            with self.subTest(argv=argv):
                err = self.pm_err(*argv)
                self.assertIn("looks like it contains a secret", err)
                self.assertNotIn(aws, err)
                self.assertNotIn(aws.lower(), err)
        self.assertEqual(len(self.rows("kb_entries")), 1)

    def test_doctor_secrets_finds_and_fixes_kb_rows(self):
        secret, mark = planted(2)
        with as_user():
            self.pm("kb", "add", "mine", "Mine", "--summary", secret)
            self.pm("kb", "attempt", "mine", "--change", "c", "--outcome",
                    "failed", "--observed", secret)
        rc, out, _ = self.run_pm("--json", "doctor", "secrets")
        self.assertEqual(rc, 1)
        found = json.loads(out)
        self.assertIn('"kb_entries"', json.dumps(found))
        self.assertIn('"demo"', json.dumps(found))
        with as_user():
            self.ok("doctor", "secrets", "--fix")
        self.assertNotIn(mark, self.rows("kb_entries")[0]["summary"])
        self.assertNotIn(mark, self.rows("kb_outcomes")[0]["observed"])
        self.assertNotIn(mark, json.dumps(self.rows("kb_history")))


# ---------------------------------------------------------------- plugin

class TestPluginOff(KBTestCase):
    def test_on_by_default(self):
        self.assertTrue(kb.enabled(self.conn, "demo"))
        m = json.loads((ROOT / "pmtool/plugins/builtin/kb/pm-plugin.json")
                       .read_text(encoding="utf-8"))
        self.assertTrue(m["default_enabled"])
        # No CLI provides: a plain pm command builds no plugin kernel (the
        # board page added board-only ones: kb-board-page).
        self.assertEqual(sorted(k for k, v in m["provides"].items() if v),
                         ["css", "pages", "routes", "static"])

    def test_off_for_one_project_says_so_and_keeps_the_data(self):
        self.problem()
        db.upsert_project(self.conn, "other")
        with as_user():  # turning a plugin off is the user's
            self.ok("-p", "demo", "plugin", "disable", "kb", "--this-project")
        self.assertFalse(kb.enabled(self.conn, "demo"))
        self.assertTrue(kb.enabled(self.conn, "other"))
        for argv in (("kb", "list"), ("kb", "show", "merge-lock"),
                     ("kb", "search", "lock"), ("kb", "add", "y", "Y"),
                     ("kb", "export")):
            with self.subTest(argv=argv):
                err = self.pm_err(*argv)
                self.assertIn("the knowledge base is off", err)
                self.assertIn("disabled for project demo", err)
                self.assertIn("pm plugin enable kb", err)
        self.ok("-p", "other", "kb", "list")
        self.assertEqual(len(self.rows("kb_entries")), 1)
        state_mod.undisable(self.conn, "kb", "demo")
        self.assertEqual(len(self.pj("kb", "list")["entries"]), 1)

    def test_off_globally_and_in_safe_mode(self):
        state_mod.disable(self.conn, "kb")
        self.assertIn("plugin kb is disabled", self.pm_err("kb", "list"))
        state_mod.undisable(self.conn, "kb")
        self.pm("kb", "list")
        rc, _, err = self.run_pm("-p", "demo", "--no-plugins", "kb", "list")
        self.assertEqual(rc, 2)
        self.assertIn("the knowledge base is off: plugins are off for this "
                      "run", err)
        with clean_env(PM_NO_PLUGINS="1"):
            self.assertFalse(kb.enabled(self.conn, "demo"))


class TestRoutes(BoardPluginTestCase):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(kernel_mod, "BUILTIN_DIR", REAL_BUILTIN_DIR)
        p.start()
        self.addCleanup(p.stop)
        conn = db.connect()
        try:
            kb.add_entry(conn, "alpha", "merge-lock", "Merge lock",
                         summary="stale index.lock", tags=["git"])
            kb.add_attempt(conn, "alpha", "merge-lock", "retry",
                           outcome="failed", observed="no")
        finally:
            conn.close()

    def test_read_routes_match_the_cli_shapes(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        data = self.json("GET", "/api/x/kb/alpha")
        self.assertEqual(data, json.loads(json.dumps(
            {"project": "alpha", "entries": kb.list_entries(conn, "alpha")})))
        found = self.json("GET", "/api/x/kb/alpha?q=index")
        self.assertEqual([r["slug"] for r in found["results"]],
                         ["merge-lock"])
        one = self.json("GET", "/api/x/kb/alpha/merge-lock?history=1"
                        "&markdown=1")
        self.assertEqual(one["attempts"][0]["outcome"]["status"], "failed")
        self.assertIn("### 1. failed (claimed): retry", one["markdown"])
        self.assertEqual(one["history"][0]["action"], "add")
        self.assertEqual(self.request("GET", "/api/x/kb/alpha/nope")[0].status, 404)
        self.assertEqual(self.request("GET", "/api/x/kb/nope")[0].status, 404)

    def test_off_is_404(self):
        conn = db.connect()
        try:
            state_mod.disable(conn, "kb", "alpha")
        finally:
            conn.close()
        self.assertEqual(self.request("GET", "/api/x/kb/alpha")[0].status, 404)


# ---------------------------------------------------------------- reading

class TestReadAndExport(KBTestCase):
    def test_export_markdown(self):
        self.pm("kb", "add", "merge-lock", "Merge lock times out",
                "--summary", "index.lock left behind", "--tag", "git",
                "--link", "flaky")
        self.pm("kb", "attempt", "merge-lock", "--change", "retry with "
                "backoff", "--rationale", "transient", "--predicted",
                "20 of 20", "--file", "pmtool/gitops.py", "--outcome",
                "failed", "--observed", "18 of 20")
        self.pm("kb", "add", "branches", "Branch naming", "--kind", "page",
                "--body", "Branches are pm/<slug>.")
        md = self.pm("kb", "export", "merge-lock")
        for line in ("# Merge lock times out",
                     "`merge-lock` · problem · tags: git · tasks: flaky",
                     "## Diagnosis", "index.lock left behind",
                     "## Attempts", "1 attempt: 1 failed.",
                     "### 1. failed (claimed): retry with backoff",
                     "- **Change:** retry with backoff",
                     "- **Why:** transient", "- **Predicted:** 20 of 20",
                     "- **Files:** `pmtool/gitops.py`",
                     "- **Outcome:** failed (claimed). 18 of 20 (agent (claude-code)"):
            self.assertIn(line, md)
        both = self.j("-p", "demo", "kb", "export")
        self.assertEqual(both["markdown"].count("\n---\n"), 1)
        self.assertIn("## Page\n\nBranches are pm/<slug>.", both["markdown"])
        path = os.path.join(self.tmp, "kb.md")
        out = self.j("-p", "demo", "kb", "export", "branches", "--out", path)
        self.assertEqual(out["path"], path)
        with open(path, encoding="utf-8") as f:
            self.assertTrue(f.read().startswith("# Branch naming\n"))

    def test_json_shapes(self):
        e = self.problem()
        for k in ("slug", "kind", "title", "summary", "body", "tags",
                  "tasks", "attempts", "counts", "removed", "created",
                  "updated", "created_by"):
            self.assertIn(k, e)
        a = self.pj("kb", "attempt", "merge-lock", "--change", "c")
        self.assertEqual(sorted(a), ["awaiting", "basis", "basis_label",
                                     "change", "created", "entry", "files",
                                     "outcome", "outcomes", "predicted",
                                     "provenance", "rationale", "seq",
                                     "status_label"])
        self.assertEqual(sorted(a["provenance"]),
                         ["author", "commit", "host", "model", "run", "task",
                          "writer"])
        o = self.pj("kb", "outcome", "merge-lock", "1", "worked")
        self.assertEqual(sorted(o["outcome"]), ["basis", "check",
                                                "corrects", "created",
                                                "expected_observer", "id",
                                                "label", "observed",
                                                "observer", "provenance",
                                                "status"])
        row = self.pj("kb", "list")["entries"][0]
        self.assertEqual(sorted(row), [
            "attempts", "claims", "counts", "created", "kind", "latest",
            "removed", "slug", "summary", "tags", "tasks", "title",
            "updated"])
        self.assertEqual(sorted(row["counts"]), ["claimed", "failed",
                                                 "mixed", "pending",
                                                 "unknown", "worked"])
        hit = self.pj("kb", "search", "lock")
        self.assertEqual(sorted(hit), ["project", "query", "results"])
        self.assertEqual(sorted(set(hit["results"][0]) - set(row)),
                         ["matched", "score", "snippet"])

    def test_list_filters_and_text(self):
        self.problem()
        self.pm("kb", "add", "branches", "Branch naming", "--kind", "page",
                "--tag", "docs", "--link", "flaky")
        self.assertEqual([e["slug"] for e in self.pj(
            "kb", "list", "--kind", "page")["entries"]], ["branches"])
        self.assertEqual([e["slug"] for e in self.pj(
            "kb", "list", "--tag", "git")["entries"]], ["merge-lock"])
        self.assertEqual([e["slug"] for e in self.pj(
            "kb", "list", "--task", "flaky")["entries"]], ["branches"])
        text = self.pm("kb", "list")
        # An agent reads the title quoted (pmtool/ref_fence.py).
        self.assertRegex(text, r"page\s+branches\s+“?Branch naming”?  "
                               r"\[docs\]")
        db.upsert_project(self.conn, "other")
        self.assertIn("no knowledge base entries yet",
                      self.ok("-p", "other", "kb", "list"))

    def test_search_ranks_title_over_attempts(self):
        self.pm("kb", "add", "a-body", "Something else", "--summary",
                "mentions flaky once")
        self.pm("kb", "add", "b-title", "Flaky merge")
        self.pm("kb", "add", "c-attempt", "Third")
        self.pm("kb", "attempt", "c-attempt", "--change", "fixed a flaky "
                "test")
        self.pm("kb", "add", "d-none", "Unrelated")
        res = self.pj("kb", "search", "FLAKY")["results"]
        self.assertEqual([r["slug"] for r in res],
                         ["b-title", "a-body", "c-attempt"])
        self.assertEqual(res[0]["matched"], ["title"])
        self.assertEqual(res[2]["matched"], ["attempts"])
        self.assertIn("flaky", res[2]["snippet"])
        # Every word must match; % and _ are not wildcards.
        self.assertEqual(self.pj("kb", "search", "flaky", "merge")
                         ["results"][0]["slug"], "b-title")
        self.assertEqual(self.pj("kb", "search", "flaky", "zzz")["results"],
                         [])
        self.assertIn("at least one word", self.pm_err("kb", "search", "%"))

    def test_hundreds_of_entries_stay_fast(self):
        # 300 entries with 30 attempts each, written directly.
        ts = db.now()
        prov = ("agent", "agent", "script", None, None, None, None)
        for i in range(300):
            cur = self.conn.execute(
                "INSERT INTO kb_entries (project, slug, kind, title, summary,"
                " body, tags, created, updated) VALUES ('demo', ?, 'problem',"
                " ?, ?, '', '[\"x\"]', ?, ?)",
                ("e%03d" % i, "Entry %d" % i, "summary text " * 20, ts, ts))
            self.conn.executemany(
                "INSERT INTO kb_attempts (entry_id, seq, change, rationale,"
                " predicted, files, writer, author, host, task, run, model,"
                " commit_sha, created) VALUES (?, ?, ?, ?, ?, '[]', ?, ?, ?,"
                " ?, ?, ?, ?, ?)",
                [(cur.lastrowid, n + 1, "change %d " % n + "words " * 60,
                  "because " * 30, "predicts " * 20) + prov + (ts,)
                 for n in range(30)])
        self.conn.commit()
        t0 = time.monotonic()
        rows = kb.list_entries(self.conn, "demo")
        hits = kb.search(self.conn, "demo", "Entry 29")
        miss = kb.search(self.conn, "demo", "nothingmatches")
        took = time.monotonic() - t0
        self.assertEqual((len(rows), rows[0]["attempts"]), (300, 30))
        self.assertTrue(hits)
        self.assertEqual(miss, [])
        self.assertLess(took, 10.0)


if __name__ == "__main__":
    unittest.main()
