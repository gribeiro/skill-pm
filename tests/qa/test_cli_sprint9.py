"""QA of Sprint 9's CLI and backend tasks (qa-s9-cli).

Every test runs the worktree's ``bin/pm`` in a subprocess against a
throwaway ``PM_DB``/``PM_HOME``/``HOME`` and throwaway git repos; nothing
touches the real database (~/.skillpm/pm.db; the older ~/.servicepm/pm.db
and ~/.claude/pm/pm.db are frozen, and REAL_DB refuses all three) or the live board on port
8765 (merges always pass ``--no-serve --no-push``; the API checks start
their own ``pm serve --port 0``). ``PM_AGENT`` and ``CLAUDECODE`` are
dropped from the child's environment so the plugin trust rules can be
exercised on purpose.

Run from the repo root:
    python3 -m unittest discover -s tests/qa -t .

Report: docs/qa/sprint-9/cli.md (one row per task; each class below names
the task slug it verifies).
"""

import http.server
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
PM = os.path.join(ROOT, "bin", "pm")
if os.path.join(ROOT, "scripts", "qa") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "scripts", "qa"))
import proc_guard  # noqa: E402  (helpers that cannot outlive the test)

REAL_DB = tuple(os.path.realpath(os.path.expanduser(p)) for p in (
    "~/.skillpm/pm.db", "~/.servicepm/pm.db",
    "~/.claude/pm/pm.db"))  # the real DB: the home since skillpm-home, older homes
HELLO = os.path.join(ROOT, "examples", "plugins", "hello")
PLANTED_KEY = "sk-qa-PLANTED-s9-7f3a9c2e1b5d"

GIT_ENV = {"GIT_AUTHOR_NAME": "QA", "GIT_AUTHOR_EMAIL": "qa@example.com",
           "GIT_COMMITTER_NAME": "QA",
           "GIT_COMMITTER_EMAIL": "qa@example.com",
           "GIT_CONFIG_NOSYSTEM": "1"}


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class S9Case(unittest.TestCase):
    """A temp pm home + DB + HOME and one git repo ``self.repo`` (branch
    main, one commit) that is the cwd of every pm call."""

    PROJECT = "demo"

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="qa-s9-cli-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "pmhome")
        os.makedirs(self.home)
        self.db = os.path.join(self.home, "pm.db")
        self.assertNotIn(os.path.realpath(self.db), REAL_DB)
        self.userhome = os.path.join(self.tmp, "home")
        os.makedirs(self.userhome)
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("CODEX_THREAD_ID", "CLAUDECODE", "PM_AGENT", "PM_NO_PLUGINS",
                                 "PM_DB", "PM_HOME")}
        self.env.update(GIT_ENV)
        self.env.update({"PM_DB": self.db, "PM_HOME": self.home,
                         "HOME": self.userhome, "PM_SECRETS": "file",
                         "PM_PLUGIN_TRUST": "1",
                         # pm sprint close never starts the Insights
                         # analyst (insights-analyst-run, e670be5)
                         "PM_INSIGHTS_AUTO": "0"})
        self.repo = self.make_repo(self.PROJECT)

    # -------------------------------------------------------------- git
    def git(self, repo, *argv):
        p = subprocess.run(["git", "-C", repo] + list(argv), env=self.env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, "git %s: %s" % (argv, p.stderr))
        return p.stdout.strip()

    def make_repo(self, name):
        repo = os.path.join(self.tmp, name)
        os.makedirs(repo)
        self.git(repo, "init", "-q", "-b", "main")
        self.git(repo, "config", "commit.gpgsign", "false")
        self.commit(repo, "README.md", "# %s\n" % name)
        return repo

    def commit(self, repo, name, text, msg=None):
        path = os.path.join(repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        self.git(repo, "add", name)
        self.git(repo, "commit", "-q", "-m", msg or "add " + name)

    # --------------------------------------------------------------- pm
    def run_pm(self, *argv, stdin=None, env=None, cwd=None):
        e = dict(self.env)
        for k, v in (env or {}).items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v
        p = subprocess.run([sys.executable, PM] + [str(a) for a in argv],
                           cwd=cwd or self.repo, env=e, text=True,
                           input=stdin if stdin is not None else "",
                           capture_output=True, timeout=300)
        return p.returncode, p.stdout, p.stderr

    def pm(self, *argv, rc=0, **kw):
        code, out, err = self.run_pm(*argv, **kw)
        self.assertEqual(code, rc, "pm %s -> %d\n%s%s"
                         % (" ".join(map(str, argv)), code, out, err))
        return out

    def j(self, *argv, rc=0, **kw):
        return json.loads(self.pm("--json", *argv, rc=rc, **kw))

    def fails(self, *argv, rc=2, **kw):
        """The command fails with ``rc`` both ways: with --json one
        ``{"error": ...}`` document on stdout, without it ``pm: error:`` on
        stderr. Returns the error text."""
        code, out, err = self.run_pm("--json", *argv, **kw)
        self.assertEqual(code, rc, "pm --json %s: %s%s" % (argv, out, err))
        doc = json.loads(out)
        self.assertIsInstance(doc.get("error"), str, out)
        self.assertTrue(doc["error"])
        code2, out2, err2 = self.run_pm(*argv, **kw)
        self.assertEqual(code2, rc, "pm %s: %s%s" % (argv, out2, err2))
        self.assertIn("pm: error:", err2)
        return doc["error"]

    def sql(self, query, *params):
        conn = sqlite3.connect(self.db)
        try:
            rows = conn.execute(query, params).fetchall()
            conn.commit()
            return rows
        finally:
            conn.close()

    def init_project(self, test_cmd="true"):
        self.pm("project", "set", "--base", "main", "--test-cmd", test_cmd)

    def task_branch(self, slug, files=None, priority="P1"):
        """Task ``slug`` in progress with branch pm/<slug> committing
        ``files`` and a finished run, as the merge tests set it up."""
        self.pm("task", "add", slug, "Task " + slug, "--priority", priority)
        self.pm("task", "move", slug, "in_progress", "--branch", "pm/" + slug,
                "--owner", "worker")
        wt = os.path.join(self.tmp, "wt-" + slug)
        self.git(self.repo, "worktree", "add", "-q", wt, "-b", "pm/" + slug,
                 "main")
        for name, text in (files or {slug + ".txt": slug + "\n"}).items():
            self.commit(wt, name, text)
        self.pm("run", "start", slug)
        self.pm("run", "finish", slug, "--outcome", "ok")
        return wt


class ServerMixin:
    """Starts ``pm serve --port 0`` on the temp DB (never port 8765)."""

    def serve(self, *extra):
        e = dict(self.env)
        # Watched: ends with this test process even if it is SIGKILLed.
        proc = proc_guard.popen([sys.executable, PM, "serve", "--port", "0"]
                                + list(extra), cwd=self.repo, env=e,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True)
        self.addCleanup(self._stop, proc)
        line = proc.stdout.readline()
        m = re.search(r"(http://127\.0\.0\.1:(\d+))", line)
        self.assertIsNotNone(m, "pm serve said: %r" % line)
        self.assertNotEqual(m.group(2), "8765")
        self.base_url = m.group(1)
        return self.base_url

    def _stop(self, proc):
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
        proc.stdout.close()

    def page_token(self):
        """The page token of the server at ``self.base_url``: every board
        API write needs it in ``X-PM-Token`` (Sprint 12). A ``pm serve``
        subprocess only hands it out in the board page's
        ``<meta name="pm-write-token">``, so read it from there (our own
        temp server, never the live board). Read afresh each time: a
        restarted server on the same port has a new token."""
        with urllib.request.urlopen(self.base_url + "/", timeout=20) as r:
            page = r.read().decode("utf-8")
        m = re.search(r'<meta name="pm-write-token" content="([^"]+)">', page)
        self.assertIsNotNone(m, "no pm-write-token meta on the board")
        return m.group(1)

    def http(self, method, path, body=None, token=True):
        """``token=False`` sends a write without the page token."""
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base_url + path, data=data,
                                     method=method)
        req.add_header("Origin", self.base_url)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if token and method.upper() != "GET" and path.startswith("/api/"):
            req.add_header("X-PM-Token", self.page_token())
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read()
                return r.status, raw
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read()

    def api(self, method, path, body=None, status=200):
        code, raw = self.http(method, path, body)
        self.assertEqual(code, status, "%s %s -> %d %s" % (method, path, code,
                                                          raw[:500]))
        return json.loads(raw) if raw else None


# ===================================================== storage-foundations

class StorageFoundations(S9Case, ServerMixin):
    TABLES = ("comments", "sprint_updates", "views", "favourites",
              "inbox_state", "prefs", "requests", "request_messages",
              "models")

    def test_tables_seed_and_limits(self):
        self.pm("task", "add", "a", "Task A")
        names = {r[0] for r in self.sql(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        for t in self.TABLES:
            self.assertIn(t, names)
        cols = {r[1] for r in self.sql("PRAGMA table_info(projects)")}
        self.assertIn("archive_after_days", cols)
        mcols = {r[1] for r in self.sql("PRAGMA table_info(models)")}
        self.assertTrue({"has_key", "key_hint"} <= mcols, mcols)
        self.assertFalse({c for c in mcols if "secret" in c or c == "key"})
        seeded = [m["name"] for m in self.j("model", "list")["models"]]
        for name in ("haiku", "opus", "sonnet"):
            self.assertIn(name, seeded)
        self.assertEqual(self.j("project", "show")["archive_after_days"], 14)
        # Size limit on bodies (16 KiB) and author validation.
        err = self.fails("comment", "add", "a", "--author", "worker",
                         stdin="x" * (17 * 1024))
        self.assertRegex(err, r"(?i)too (long|large)|bytes|KiB|limit")
        self.fails("comment", "add", "a", "hi", "--author", "robot")
        self.pm("comment", "add", "a", "hi", "--author", "worker")
        # Cascade with task drop.
        self.pm("task", "drop", "a", "--yes")
        self.assertEqual(self.sql("SELECT count(*) FROM comments"), [(0,)])

    def test_prefs_api_guarded(self):
        self.pm("task", "add", "a", "Task A")
        self.serve()
        d = self.api("PUT", "/api/prefs",
                     {"scope": "project", "project": self.PROJECT,
                      "key": "board.display", "value": {"x": 1}})
        self.assertIsNotNone(d)
        got = self.api("GET", "/api/prefs?project=" + self.PROJECT)
        self.assertIn("board.display", json.dumps(got))
        # Reserved namespace refused over the API too.
        code, _ = self.http("PUT", "/api/prefs",
                            {"scope": "global", "key": "plugins.x",
                             "value": True})
        self.assertGreaterEqual(code, 400)
        code, _ = self.http("PUT", "/api/prefs",
                            {"scope": "project", "project": self.PROJECT,
                             "key": "board.big", "value": "x" * 20000})
        self.assertEqual(code, 400)


# ============================================================ tests-faster

class TestsFaster(unittest.TestCase):
    def test_parallel_runner_and_docs(self):
        p = subprocess.run([sys.executable,
                            os.path.join(ROOT, "scripts", "run_tests.py"),
                            "--help"], capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        for flag in ("--jobs", "--serial"):
            self.assertIn(flag, p.stdout)
        self.assertIn("run_tests.py", read("scripts", "check.sh"))
        # The reference half of the README moved to README_AGENTS.md
        # (readme-split-humans-agents); qa-s14-tidy.
        readme = read("README_AGENTS.md")
        self.assertIn("--serial", readme)
        self.assertIn("--jobs", readme)


# ===================================================== conflict-free-lists

class ConflictFreeLists(unittest.TestCase):
    def test_registries_replace_shared_lists(self):
        self.assertTrue(os.path.isdir(os.path.join(ROOT, "changes")))
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "scripts",
                                                    "changelog.py")))
        self.assertIn("changelog", read("scripts", "check.sh"))
        self.assertTrue(os.path.isdir(os.path.join(ROOT, "pmtool", "routes")))
        css = os.listdir(os.path.join(ROOT, "pmtool", "static", "css"))
        self.assertGreater(len([c for c in css if c.endswith(".css")]), 5)
        self.assertIn("Adding a feature without touching shared files",
                      read("CONTRIBUTING.md"))
        self.assertTrue(os.path.isfile(os.path.join(
            ROOT, "tests", "test_parallel_features.py")))
        # CLI modules are discovered, not listed: every *_cli.py's command
        # shows in pm --help.
        sys.path.insert(0, ROOT)
        try:
            from pmtool import cli
        finally:
            sys.path.remove(ROOT)
        mods = sorted("pmtool." + f[:-3] for f in os.listdir(
            os.path.join(ROOT, "pmtool")) if f.endswith("_cli.py"))
        self.assertEqual(sorted(m for m in cli.PLUGINS if m in mods), mods)


# ============================================================ merge-train

class MergeTrain(S9Case):
    TEST_CMD = ('if [ -e broken.txt ]; then echo BROKEN; exit 1; fi; '
                'echo all good')

    def setUp(self):
        super().setUp()
        self.commit(self.repo, "shared.txt", "base\n")
        self.init_project(self.TEST_CMD)

    def merge(self, *argv, rc=0):
        return self.j("merge", "--no-push", "--no-serve", *argv, rc=rc)

    def test_clean_batch_and_conflict_dropped(self):
        self.task_branch("a", priority="P2")
        self.task_branch("b", priority="P0")
        self.task_branch("c", {"shared.txt": "from c\n"})
        self.task_branch("d", {"shared.txt": "from d\n"})
        before = self.git(self.repo, "rev-parse", "main")
        d = self.merge("a", "b", "c", "d")
        merged = [m["slug"] for m in d["merged"]]
        self.assertEqual(merged[:1], ["b"])  # priority order
        self.assertIn("a", merged)
        self.assertEqual(len(d["dropped"]), 1, d["dropped"])
        self.assertIn(d["dropped"][0]["slug"], ("c", "d"))
        self.assertEqual(d["tests"]["runs"], 1)
        self.assertNotEqual(self.git(self.repo, "rev-parse", "main"), before)
        for slug in merged:
            self.assertEqual(self.j("task", "show", slug)["status"], "done")
        self.assertEqual(self.git(self.repo, "status", "--porcelain"), "")
        kinds = [e["kind"] for e in self.j("log", "--limit", "200")["events"]]
        self.assertEqual(kinds.count("merge_batch"), 1)

    def test_breaking_branch_bisected(self):
        self.task_branch("a")
        self.task_branch("bad", {"broken.txt": "x\n"})
        self.task_branch("c")
        d = self.merge("a", "bad", "c")
        self.assertEqual(sorted(m["slug"] for m in d["merged"]), ["a", "c"])
        self.assertEqual([x["slug"] for x in d["dropped"]], ["bad"])
        self.assertNotEqual(self.j("task", "show", "bad")["status"], "done")
        self.assertFalse(os.path.exists(os.path.join(self.repo,
                                                     "broken.txt")))

    def test_refusals(self):
        self.task_branch("a")
        self.task_branch("b")
        with open(os.path.join(self.repo, "README.md"), "a") as f:
            f.write("dirty\n")
        before = self.git(self.repo, "rev-parse", "main")
        self.fails("merge", "--no-push", "--no-serve", "a", "b")
        self.assertEqual(self.git(self.repo, "rev-parse", "main"), before)
        self.git(self.repo, "checkout", "--", "README.md")
        self.fails("merge", "--no-push", "--no-serve")  # no slugs
        self.fails("merge", "--no-push", "--no-serve", "a", "nope")

    def test_prepare(self):
        self.task_branch("a")
        self.task_branch("b")
        d = self.j("merge", "--prepare", "a", "b")
        self.assertIn("a", json.dumps(d))
        self.assertEqual(self.j("task", "show", "a")["status"], "in_progress")


# ========================================================== merge-off-main

class MergeOffMain(S9Case):
    def test_failing_merge_never_touches_main_checkout(self):
        self.init_project('if [ -e broken.txt ]; then exit 1; fi')
        self.task_branch("bad", {"broken.txt": "x\n"})
        before = self.git(self.repo, "rev-parse", "main")
        code, out, err = self.run_pm("--json", "merge", "bad", "--no-push",
                                     "--no-serve")
        self.assertNotEqual(code, 0, out)
        self.assertEqual(self.git(self.repo, "rev-parse", "main"), before)
        self.assertEqual(self.git(self.repo, "status", "--porcelain"), "")
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".git",
                                                     "MERGE_HEAD")))
        self.assertNotEqual(self.j("task", "show", "bad")["status"], "done")
        wts = self.git(self.repo, "worktree", "list", "--porcelain")
        self.assertEqual(wts.count("worktree "), 2, wts)  # main + wt-bad

    def test_passing_single_merge(self):
        self.init_project()
        self.task_branch("good")
        d = self.j("merge", "good", "--no-push", "--no-serve")
        self.assertEqual(self.j("task", "show", "good")["status"], "done")
        self.assertTrue(os.path.exists(os.path.join(self.repo, "good.txt")))
        self.assertIn("merge", json.dumps(d))


# ============================================== plugins: shared fixtures

GATE_MANIFEST = {
    "manifest": 1, "name": "gate", "version": "1.0.0",
    "description": "QA gate: vetoes slugs starting with veto; a hook that "
                   "raises on comment_add",
    "pm": ">=0.2.0", "api": 1, "entry": "plugin.py",
    "provides": {"hooks": ["before_merge", "before_run_start",
                           "event:comment_add"]},
}
GATE_CODE = '''
from pmtool.plugins import Veto


def setup(api):
    def gate(prefix):
        def check(hctx, req):
            if str(req.get("slug") or "").startswith(prefix):
                return Veto("QA gate refuses " + str(req.get("slug")))
            return None
        return check

    def boom(hctx, event):
        raise RuntimeError("boom in QA hook")

    api.before_merge(gate("veto-merge"))
    api.before_run_start(gate("veto-run"))
    api.on_event("comment_add", boom)
'''


class PluginCase(S9Case):
    def make_plugin(self, name, manifest, code):
        d = os.path.join(self.tmp, "plugin-src", name)  # dir == name
        os.makedirs(d)
        with open(os.path.join(d, "pm-plugin.json"), "w") as f:
            json.dump(manifest, f)
        with open(os.path.join(d, "plugin.py"), "w") as f:
            f.write(code)
        return d

    def plugins(self, *extra):
        return {r["name"]: r for r in self.j("plugin", "list",
                                               *extra)["plugins"]}


# =========================================== plugins-design / xs-readme

class PluginDocs(unittest.TestCase):
    def test_design_doc(self):
        doc = read("docs", "plugins", "design.md")
        for needle in ("pm-plugin.json", "Open questions", "mount",
                       "unmount", "trust", "PM_NO_PLUGINS"):
            self.assertIn(needle, doc)
        self.assertIn("```json", doc)  # an example manifest
        self.assertRegex(doc, r"def setup\(api\)")  # a minimal plugin

    def test_readme_names_docs_plugins(self):
        self.assertIn("docs/plugins/", read("README.md"))

    def test_trust_limits_documented(self):
        doc = read("docs", "plugins", "design.md")
        self.assertIn("PM_AGENT", doc)
        self.assertRegex(doc, r"(?i)determined")

    def test_core_wiring_doc_and_paths(self):
        self.assertTrue(os.path.isfile(os.path.join(
            ROOT, "docs", "plugins", "core-wiring.md")))
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "pmtool",
                                                    "paths.py")))
        self.assertTrue(os.path.isfile(os.path.join(
            ROOT, "docs", "plugins", "authoring.md")))


# ========================================================= plugins-kernel

class PluginsKernel(PluginCase):
    def test_broken_plugins_are_isolated(self):
        bad_import = self.make_plugin("badimport", dict(
            GATE_MANIFEST, name="badimport", provides={"commands": ["bi"]}),
            "raise RuntimeError('broken at import')\n")
        bad_mount = self.make_plugin("badmount", dict(
            GATE_MANIFEST, name="badmount", provides={"commands": ["bm"]}),
            "def setup(api):\n    raise ValueError('broken at mount')\n")
        for path in (bad_import, bad_mount):
            self.pm("plugin", "add", path, "--enable")
        # pm keeps working; doctor reports both and exits 1.
        self.pm("task", "add", "a", "Task A")
        code, out, err = self.run_pm("plugin", "doctor")
        self.assertEqual(code, 1, out + err)
        self.assertIn("broken at import", out + err)
        self.assertIn("broken at mount", out + err)
        d = json.loads(self.run_pm("--json", "plugin", "doctor")[1])
        self.assertIn("badimport", json.dumps(d))

    def test_missing_dependency_and_invalid_manifest(self):
        needy = self.make_plugin("needy", dict(
            GATE_MANIFEST, name="needy", requires={"not-there": ">=1.0.0"},
            provides={}), "def setup(api):\n    pass\n")
        self.pm("plugin", "add", needy)
        err = self.fails("plugin", "enable", "needy")
        self.assertIn("not-there", err)
        broken = os.path.join(self.tmp, "broken-manifest")
        os.makedirs(broken)
        with open(os.path.join(broken, "pm-plugin.json"), "w") as f:
            f.write('{"name": "Bad Name!", "version": 3}')
        self.fails("plugin", "add", broken)

    def test_disabled_plugin_not_imported(self):
        marker = os.path.join(self.tmp, "imported.txt")
        src = self.make_plugin("quiet", dict(
            GATE_MANIFEST, name="quiet", provides={}),
            "open(%r, 'a').write('x')\ndef setup(api):\n    pass\n" % marker)
        self.pm("plugin", "add", src)
        self.pm("task", "add", "a", "A")
        self.pm("plugin", "list")
        self.assertFalse(os.path.exists(marker))


# ============================================================ plugins-cli

class PluginsCli(PluginCase):
    def test_lifecycle(self):
        rows = self.plugins()
        for name in ("burnup", "gitlinks"):
            self.assertEqual(rows[name]["origin"], "builtin")
            self.assertTrue(rows[name]["enabled"])
        self.assertIn("hooks-bridge", self.plugins("--all"))
        self.assertIn("burnup", self.pm("plugin", "list"))
        self.pm("plugin", "add", HELLO)
        self.assertFalse(self.plugins()["hello"]["enabled"])
        self.pm("plugin", "enable", "hello")
        self.assertTrue(self.plugins()["hello"]["enabled"])
        info = self.j("plugin", "info", "hello")
        self.assertIn("hello", json.dumps(info))
        self.assertIn("hello", self.pm("plugin", "info", "hello"))
        # pm --help no longer lists plugin commands (it would open the
        # database; real-db-migration-guard, 604b8cc): its epilog points at
        # pm NAME --help, which works.
        self.assertIn("pm plugin list", self.pm("--help"))
        self.assertIn("who to greet", self.pm("hello", "--help"))
        self.assertEqual(self.pm("plugin", "doctor").count("error"), 0)
        self.pm("plugin", "disable", "hello")
        self.fails("hello")
        self.pm("plugin", "remove", "hello")
        self.assertNotIn("hello", self.plugins("--all"))

    def test_errors(self):
        self.fails("plugin", "info", "nope")
        self.fails("plugin", "enable", "nope")
        self.fails("plugin", "add", os.path.join(self.tmp, "missing"))
        self.fails("plugin", "remove", "burnup")  # built-ins can't go
        self.pm("plugin", "add", HELLO)
        self.fails("plugin", "add", HELLO)  # already there; --replace
        self.pm("plugin", "add", HELLO, "--replace")


# ===================================================== plugins-trust-gaps

class PluginsTrust(PluginCase):
    def test_no_terminal_no_override_refused(self):
        err = self.fails("plugin", "add", HELLO,
                         env={"PM_PLUGIN_TRUST": None})
        self.assertRegex(err, r"(?i)terminal|tty")
        self.assertNotIn("hello", self.plugins("--all"))

    def test_agent_marker_refused_even_with_override(self):
        err = self.fails("plugin", "add", HELLO, env={"PM_AGENT": "1"})
        self.assertRegex(err, r"(?i)agent")
        self.pm("plugin", "add", HELLO)
        self.fails("plugin", "enable", "hello", env={"PM_AGENT": "1"})
        self.fails("plugin", "enable", "hello",
                   env={"CLAUDECODE": "1"})
        self.assertFalse(self.plugins()["hello"]["enabled"])

    def test_trust_gated_settings_refused_by_prefs(self):
        self.fails("prefs", "set", "plugins.hello", "true")
        self.fails("prefs", "set", "plugin.hooks-bridge.files", "[]")
        self.fails("prefs", "set", "plugins.hooks-bridge.files", "[]",
                   "--global")


# ====================================================== plugins-hooks etc.

class PluginsHooks(PluginCase):
    def setUp(self):
        super().setUp()
        self.pm("plugin", "add", self.make_plugin("gate", GATE_MANIFEST,
                                                  GATE_CODE), "--enable")

    def test_run_start_veto_and_force_does_not_bypass(self):
        self.pm("task", "add", "veto-run-me", "Refused")
        err = self.fails("run", "start", "veto-run-me")
        self.assertIn("refused by plugin gate", err)
        self.fails("run", "start", "veto-run-me", "--force")
        kinds = [e["kind"] for e in self.j("log", "--limit", "50")["events"]]
        self.assertIn("plugin_veto", kinds)
        # The escape hatch: no plugins, no veto, and it says so on stderr.
        code, out, err = self.run_pm("--no-plugins", "run", "start",
                                     "veto-run-me")
        self.assertEqual(code, 0, out + err)
        self.assertRegex(err, r"(?i)plugin")
        self.pm("task", "add", "fine", "Allowed")
        self.pm("run", "start", "fine")

    def test_merge_veto(self):
        self.init_project()
        self.task_branch("veto-merge")
        before = self.git(self.repo, "rev-parse", "main")
        err = self.fails("merge", "veto-merge", "--no-push", "--no-serve")
        self.assertIn("refused by plugin gate", err)
        err = self.fails("merge", "veto-merge", "--no-push", "--no-serve",
                         "--force")
        self.assertIn("refused by plugin gate", err)
        self.assertEqual(self.git(self.repo, "rev-parse", "main"), before)
        # In a batch the vetoed task is dropped with reason plugin_veto.
        self.task_branch("ok1")
        d = self.j("merge", "ok1", "veto-merge", "--no-push", "--no-serve")
        self.assertEqual([m["slug"] for m in d["merged"]], ["ok1"])
        self.assertEqual(d["dropped"][0]["slug"], "veto-merge")
        self.assertIn("plugin_veto", json.dumps(d["dropped"][0]))

    def test_hook_exception_is_isolated(self):
        self.pm("task", "add", "a", "A")
        out = self.pm("comment", "add", "a", "hello", "--author", "worker")
        self.assertIn("commented", out)
        self.assertEqual(len(self.j("comment", "list", "a")["comments"]), 1)
        code, out, err = self.run_pm("plugin", "doctor")
        self.assertIn("boom in QA hook", out + err + self.plugin_log())

    def plugin_log(self):
        text = ""
        for root, _, files in os.walk(self.home):
            for f in files:
                if f.endswith(".log"):
                    with open(os.path.join(root, f), errors="replace") as fh:
                        text += fh.read()
        return text

    def test_hooks_json_bridge(self):
        hits = os.path.join(self.tmp, "hits.txt")
        hooks = {"hooks": {
            "PostEvent": [{"matcher": "task_add", "hooks": [
                {"type": "command",
                 "command": "echo \"$PM_EVENT_KIND\" >> '%s'" % hits}]}],
            "PreRunStart": [{"matcher": "*", "hooks": [
                {"type": "command",
                 "command": "echo 'blocked by hooks.json' >&2; exit 2"}]}]}}
        path = os.path.join(self.tmp, "hooks.json")
        with open(path, "w") as f:
            json.dump(hooks, f)
        self.pm("plugin", "enable", "hooks-bridge")
        self.fails("hooks", "add", path, env={"PM_AGENT": "1"})
        self.pm("hooks", "add", path)
        self.assertIn("hooks.json", self.pm("hooks", "list"))
        self.pm("task", "add", "b", "B")
        with open(hits) as f:
            self.assertIn("task_add", f.read())
        err = self.fails("run", "start", "b")
        self.assertIn("blocked by hooks.json", err)
        self.pm("hooks", "remove", path)
        self.pm("run", "start", "b")


# ============================================ plugins-example / core-wiring

class PluginsExample(PluginCase):
    def test_hello_end_to_end(self):
        self.pm("plugin", "add", HELLO)
        self.pm("plugin", "enable", "hello")
        self.pm("plugin", "doctor")
        self.pm("task", "add", "a", "Do A")
        self.assertEqual(self.pm("hello", "Ada").strip(),
                         "Hello, Ada! 1 new task(s) greeted in demo.")
        self.assertEqual(self.j("hello")["greeted"], 1)
        code, out, err = self.run_pm("--no-plugins", "hello")
        self.assertEqual(code, 2)
        code, out, err = self.run_pm("hello", env={"PM_NO_PLUGINS": "1"})
        self.assertEqual(code, 2)
        self.assertRegex(err, r"(?i)plugin")


class PluginsOnTheBoard(PluginCase, ServerMixin):
    def test_builtins_served_and_disable_removes_route(self):
        self.pm("plugin", "add", HELLO, "--enable")
        self.pm("task", "add", "a", "A")
        self.serve()
        rows = {r["name"]: r for r in self.api("GET", "/api/plugins")[
            "plugins"]}
        self.assertIn("/x/hello/hello.js", rows["hello"]["modules"])
        self.assertEqual(self.api("GET", "/api/x/hello/greeted")["greeted"][
            0]["task_id"], "demo--a")
        code, _ = self.http("GET", "/x/hello/hello.js")
        self.assertEqual(code, 200)
        self.assertTrue(rows["burnup"]["modules"])
        self.pm("sprint", "add", "S1")
        self.pm("sprint", "start", "S1")
        code, raw = self.http("GET", "/api/x/burnup?project=demo&sprint=S1")
        self.assertEqual(code, 200, raw[:300])

    def test_disabled_builtin_route_404(self):
        self.pm("plugin", "disable", "burnup")
        self.pm("task", "add", "a", "A")
        self.serve()
        self.pm("sprint", "add", "S1")
        self.pm("sprint", "start", "S1")
        code, _ = self.http("GET", "/api/x/burnup?project=demo&sprint=S1")
        self.assertEqual(code, 404)
        rows = {r["name"]: r for r in self.api("GET", "/api/plugins")[
            "plugins"]}
        self.assertFalse(rows.get("burnup", {}).get("modules"))

    def test_libraries_kept(self):
        for f in ("burnup.py", "gitlinks.py"):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, "pmtool", f)))
        for name in ("burnup", "gitlinks"):
            self.assertTrue(os.path.isfile(os.path.join(
                ROOT, "pmtool", "plugins", "builtin", name, "pm-plugin.json")))


# ========================================================= test-fail-shadow

class TestFailShadow(unittest.TestCase):
    def test_guard_exists_and_passes(self):
        guard = os.path.join(ROOT, "tests", "test_testcase_shadow.py")
        self.assertTrue(os.path.isfile(guard))
        # Same layout as scripts/run_tests.py: tests/ is the top level.
        p = subprocess.run([sys.executable, "-m", "unittest", "discover",
                            "-s", "tests", "-t", "tests", "-p",
                            "test_testcase_shadow.py"], cwd=ROOT,
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])

    def test_this_file_shadows_nothing(self):
        names = set(dir(unittest.TestCase))
        hooks = {"setUp", "tearDown", "setUpClass", "tearDownClass"}
        for obj in list(globals().values()):
            if isinstance(obj, type) and issubclass(obj, unittest.TestCase):
                own = set(vars(obj)) & names - hooks
                own = {n for n in own if not n.startswith("__")}
                self.assertEqual(own, set(), obj.__name__)


# ============================================================= task-labels

class TaskLabels(S9Case, ServerMixin):
    def test_cli(self):
        out = self.pm("task", "add", "a", "A", "--label", "Bug", "--label",
                      "ux")
        self.assertIn("labels: bug,ux", out)
        self.pm("task", "add", "b", "B")
        self.assertEqual([t["slug"] for t in self.j(
            "task", "list", "--label", "bug")["tasks"]], ["a"])
        self.assertEqual([t["slug"] for t in self.j(
            "next", "--label", "bug")["tasks"]], ["a"])
        self.pm("task", "update", "a", "--add-label", "extra",
                "--remove-label", "ux")
        self.assertEqual(self.j("task", "show", "a")["labels"],
                         ["bug", "extra"])
        self.pm("task", "update", "b", "--labels", "x,y")
        self.assertEqual(self.j("task", "show", "b")["labels"], ["x", "y"])
        self.assertIn("labels", self.j("task", "show", "b"))
        self.fails("task", "add", "c", "C", "--label", "x" * 33)
        self.fails("task", "update", "a", "--add-label", "x" * 33)

    def test_api(self):
        self.pm("task", "add", "a", "A", "--label", "bug")
        self.serve()
        t = self.api("GET", "/api/tasks/demo/a")
        self.assertEqual(t["task"]["labels"] if "task" in t else t["labels"],
                         ["bug"])
        self.api("POST", "/api/tasks/demo/a", {"labels": ["ux", "Bug"]})
        self.assertEqual(sorted(self.j("task", "show", "a")["labels"]),
                         ["bug", "ux"])
        code, _ = self.http("POST", "/api/tasks/demo/a",
                            {"labels": ["y" * 40]})
        self.assertEqual(code, 400)


# ============================================================ triage-inbox

class TriageInbox(S9Case):
    def test_flow(self):
        self.pm("task", "add", "a", "A")
        out = self.pm("triage", "add", "found", "--detail", "d", "--from",
                      "a", "--source", "worker")
        self.assertIn("#1", out)
        lst = self.j("triage", "list")
        self.assertEqual(lst["counts"]["new"], 1)
        d = self.j("triage", "accept", "1", "--priority", "P0", "--slug",
                   "tri-a")
        self.assertEqual(d["task"]["status"], "backlog")
        self.assertEqual(d["task"]["priority"], "P0")
        self.pm("triage", "add", "two", "--detail", "d")
        self.fails("triage", "decline", "2")  # --reason is required
        self.assertEqual(self.j("triage", "decline", "2", "--reason",
                                "nope")["status"], "declined")
        self.pm("triage", "add", "three", "--detail", "d")
        self.assertEqual(self.j("triage", "duplicate", "3", "a")["item"][
            "status"], "duplicate")
        self.pm("triage", "add", "four", "--detail", "d")
        self.assertEqual(self.j("triage", "snooze", "4", "--until",
                                "2099-01-01")["status"], "snoozed")
        self.assertEqual(self.j("triage", "list")["items"], [])
        self.assertEqual(self.j("triage", "reopen", "2")["status"], "new")
        self.fails("triage", "accept", "99")
        self.fails("triage", "duplicate", "2", "nope")
        self.fails("triage", "snooze", "2", "--until", "not-a-time")


# ========================================================== task-relations

class TaskRelations(S9Case):
    def test_parent_children_and_next(self):
        self.pm("task", "add", "p", "Parent")
        self.pm("task", "add", "c1", "Child 1", "--parent", "p")
        self.pm("task", "add", "c2", "Child 2")
        self.pm("task", "update", "c2", "--parent", "p")
        nxt = [t["slug"] for t in self.j("next")["tasks"]]
        self.assertNotIn("p", nxt)
        self.assertIn("c1", nxt)
        self.assertEqual(self.j("task", "show", "p")["progress"],
                         {"done": 0, "total": 2})
        self.pm("task", "move", "c1", "done")
        self.pm("task", "move", "c2", "done")
        # pm suggests closing the parent and doesn't close it itself.
        self.assertIn("Ready to close (all sub-tasks done): p",
                      self.pm("status"))
        self.assertEqual(self.j("status")["ready_to_close"], ["p"])
        self.assertEqual(self.j("task", "show", "p")["status"], "backlog")
        # No cycles, one level.
        self.fails("task", "update", "p", "--parent", "c1")
        self.fails("task", "add", "g", "G", "--parent", "c1")
        self.fails("task", "add", "h", "H", "--parent", "nope")

    def test_duplicate_and_related(self):
        self.pm("task", "add", "orig", "Original")
        self.pm("task", "add", "dup", "Dup", "--detail", "keep me")
        self.pm("task", "relate", "dup", "duplicate", "orig")
        t = self.j("task", "show", "dup")
        self.assertEqual((t["status"], t["duplicate_of"], t["detail"]),
                         ("done", "orig", "keep me"))
        self.assertIn("orig", t["notes"])
        self.assertEqual(self.j("task", "show", "orig")["duplicates"], ["dup"])
        self.pm("task", "add", "x", "X")
        self.pm("task", "relate", "x", "related", "orig")
        self.assertIn("orig", json.dumps(self.j("task", "show", "x")[
            "related"]))
        self.pm("task", "unrelate", "x", "orig")
        self.assertEqual(self.j("task", "show", "x")["related"], [])
        self.fails("task", "relate", "x", "related", "x")
        self.fails("task", "relate", "x", "sibling", "orig")
        self.fails("task", "relate", "nope", "related", "x")

    # Bug qa-bug-relate-reverse-duplicate-message (P2): the refusal was
    # right but the message told you to mark d2 a duplicate of d2. Fixed in
    # 63d91ba (qa-fixes-s9-b, merged 53ef29c); re-tested in Sprint 10 QA
    # (qa-s10-cli), so no longer an expectedFailure.
    def test_reverse_duplicate_message(self):
        self.pm("task", "add", "d1", "D1")
        self.pm("task", "add", "d2", "D2")
        self.pm("task", "relate", "d1", "duplicate", "d2")
        err = self.fails("task", "relate", "d2", "duplicate", "d1")
        self.assertNotIn("mark d2 a duplicate of d2", err)


# ========================================================== task-templates

class TaskTemplates(S9Case):
    def test_builtins_and_override(self):
        names = [t["name"] for t in self.j("template", "list")["templates"]]
        for n in ("bug", "feature", "board-feature", "spike", "follow-up"):
            self.assertIn(n, names)
        show = self.j("template", "show", "bug")
        self.assertIn("Done when", json.dumps(show))
        t = self.j("task", "add", "b1", "Crash", "--template", "bug")
        t = t.get("task", t)
        self.assertIn("bug", t["labels"])
        self.assertIn("## Done when", t["detail"])
        t = self.j("task", "add", "b2", "Crash 2", "--template", "bug",
                   "--priority", "P0")
        self.assertEqual(t.get("task", t)["priority"], "P0")
        self.fails("task", "add", "b3", "X", "--template", "nope")
        self.fails("template", "show", "nope")
        # Unfilled [[...]] blanks are caught by lint.
        code, out, err = self.run_pm("task", "lint", "b1")
        self.assertEqual(code, 1, out + err)

    def test_user_and_project_templates(self):
        paths = self.j("template", "path")
        self.assertIn("user", json.dumps(paths))
        user_dir = os.path.join(self.home, "templates", "tasks")
        os.makedirs(user_dir)
        proj_dir = os.path.join(self.repo, ".pm", "templates", "tasks")
        os.makedirs(proj_dir)
        bug = read("pmtool", "templates", "tasks", "bug.md")
        with open(os.path.join(user_dir, "mine.md"), "w") as f:
            f.write(bug.replace("bug", "mine", 1))
        with open(os.path.join(proj_dir, "bug.md"), "w") as f:
            f.write(bug)
        rows = {t["name"]: t for t in self.j("template", "list")["templates"]}
        self.assertEqual(rows["mine"]["origin"], "user")
        self.assertEqual(rows["bug"]["origin"], "project")


# ======================================================= task-auto-archive

class TaskAutoArchive(S9Case):
    def test_archive_period(self):
        self.pm("task", "add", "old", "Old")
        self.pm("task", "add", "new", "New")
        self.pm("task", "move", "old", "done")
        self.pm("task", "move", "new", "done")
        self.sql("UPDATE events SET ts='2026-01-01T00:00:00Z' WHERE "
                 "task_id='demo--old' AND kind='status'")
        lst = self.j("task", "list")
        self.assertEqual([t["slug"] for t in lst["tasks"]], ["new"])
        self.assertEqual(lst["archived"], 1)
        self.assertEqual([t["slug"] for t in self.j(
            "task", "list", "--archived")["tasks"]], ["old"])
        self.assertEqual(len(self.j("task", "list", "--all")["tasks"]), 2)
        self.assertTrue(self.j("task", "show", "old")["archived"])
        self.assertIn("archived", self.pm("task", "show", "old"))
        self.assertNotIn("old", self.pm("status"))
        self.assertIn("old", self.pm("status", "--archived"))
        self.pm("project", "set", "--archive-after", "0")
        self.assertEqual(len(self.j("task", "list")["tasks"]), 2)
        self.fails("project", "set", "--archive-after", "-1")
        self.fails("project", "set", "--archive-after", "abc")
        # Reopening un-archives.
        self.pm("project", "set", "--archive-after", "14")
        self.pm("task", "move", "old", "backlog")
        self.assertFalse(self.j("task", "show", "old")["archived"])


# ========================================================== sprint-updates

class SprintUpdates(S9Case):
    def test_post_and_list(self):
        self.pm("sprint", "add", "S1", "--goal", "g")
        self.pm("sprint", "start", "S1")
        self.pm("sprint", "update", "--health", "at-risk", "--text", "hmm")
        self.pm("sprint", "update", "--health", "on-track",
                stdin="better now\n")
        ups = self.j("sprint", "updates")["updates"]
        self.assertEqual([u["health"] for u in ups], ["on-track", "at-risk"])
        self.assertIn("better now", ups[0]["body"])
        self.assertIn("On track", self.pm("sprint", "show"))
        kinds = [e["kind"] for e in self.j("log")["events"]]
        self.assertIn("sprint_update", kinds)
        self.fails("sprint", "update", "--health", "purple", "--text", "x")
        self.fails("sprint", "update", "NOPE", "--health", "at-risk",
                   "--text", "x")
        self.fails("sprint", "update", "--health", "at-risk", "--text",
                   "x" * (17 * 1024))

    def test_no_active_sprint(self):
        self.pm("task", "add", "a", "A")
        self.fails("sprint", "update", "--health", "on-track", "--text", "x")


# ========================================================== model-registry

class _Stub(http.server.BaseHTTPRequestHandler):
    seen = []
    status = 200

    def do_GET(self):
        auth = self.headers.get("Authorization")
        _Stub.seen.append((self.path, auth))
        if _Stub.status == 200:
            body = json.dumps({"data": [{"id": "stub-1"}]}).encode()
        else:  # a hostile/buggy provider echoing the credentials back
            body = json.dumps({"error": "bad key %s" % auth}).encode()
        self.send_response(_Stub.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class ModelRegistry(S9Case, ServerMixin):
    def stub(self):
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Stub)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        _Stub.seen = []
        _Stub.status = 200
        return "http://127.0.0.1:%d/v1" % srv.server_address[1]

    def test_env_var_wins_and_errors_never_echo_the_key(self):
        base = self.stub()
        self.pm("model", "add", "stub", "--provider", "openai-compatible",
                "--model-id", "stub-1", "--base-url", base, "--api-key-env",
                "QA_S9_KEY")
        self.pm("model", "set-key", "stub", stdin=PLANTED_KEY)
        self.pm("model", "test", "stub", env={"QA_S9_KEY": "sk-from-env-9"})
        self.assertEqual(_Stub.seen[-1][1], "Bearer sk-from-env-9")
        self.pm("model", "test", "stub", env={"QA_S9_KEY": None})
        self.assertEqual(_Stub.seen[-1][1], "Bearer " + PLANTED_KEY)
        _Stub.status = 401
        code, out, err = self.run_pm("model", "test", "stub",
                                     env={"QA_S9_KEY": None})
        self.assertEqual(code, 1, out + err)
        self.assertNotIn(PLANTED_KEY, out + err)
        code, out, err = self.run_pm("--json", "model", "test", "stub",
                                     env={"QA_S9_KEY": None})
        self.assertNotIn(PLANTED_KEY, out + err)

    def test_crud_key_and_stub_test(self):
        outputs = []

        def keep(text):
            outputs.append(text)
            return text

        base = self.stub()
        keep(self.pm("model", "add", "stub", "--provider",
                     "openai-compatible", "--model-id", "stub-1",
                     "--base-url", base))
        keep(self.pm("model", "set-key", "stub", stdin=PLANTED_KEY + "\n"))
        m = self.j("model", "show", "stub")
        keep(json.dumps(m))
        self.assertTrue(m["has_key"])
        self.assertEqual(m["key_hint"], PLANTED_KEY[-4:])
        res = self.j("model", "test", "stub")
        keep(json.dumps(res))
        self.assertEqual(_Stub.seen[-1][0], "/v1/models")
        self.assertEqual(_Stub.seen[-1][1], "Bearer " + PLANTED_KEY)
        keep(self.pm("model", "test", "stub"))
        keep(self.pm("model", "list"))
        keep(self.pm("model", "update", "stub", "--option", "a=1"))
        keep(self.pm("model", "disable", "stub"))
        keep(self.pm("model", "enable", "stub"))
        keep(self.pm("log", "--limit", "100"))
        keep(json.dumps(self.j("log", "--limit", "100")))
        for text in outputs:
            self.assertNotIn(PLANTED_KEY, text)
        with open(self.db, "rb") as f:
            self.assertNotIn(PLANTED_KEY.encode(), f.read())
        secrets = os.path.join(self.home, "secrets.json")
        self.assertTrue(os.path.exists(secrets))
        self.assertEqual(os.stat(secrets).st_mode & 0o777, 0o600)
        self.pm("model", "clear-key", "stub")
        self.assertFalse(self.j("model", "show", "stub")["has_key"])
        self.pm("model", "set-key", "stub", stdin=PLANTED_KEY)
        self.pm("model", "remove", "stub")
        with open(secrets) as f:
            self.assertNotIn(PLANTED_KEY, f.read())

    def test_presets_validation_and_in_use(self):
        m = self.j("model", "add", "loc", "--preset", "ollama",
                   "--model-id", "llama3")
        self.assertEqual(m["base_url"], "http://localhost:11434/v1")
        self.fails("model", "add", "x", "--provider", "openai", "--model-id",
                   "x", "--base-url", "ftp://host")
        self.fails("model", "add", "loc", "--preset", "ollama",
                   "--model-id", "llama3")  # duplicate
        self.fails("model", "show", "nope")
        self.fails("model", "set-key", "loc", stdin="")
        self.pm("model", "disable", "loc")
        self.fails("project", "set", "--worker-model", "loc")
        self.pm("model", "enable", "loc")
        self.pm("project", "set", "--worker-model", "loc")
        self.fails("model", "remove", "loc")
        self.fails("model", "disable", "loc")
        self.fails("model", "set-key", "loc", "sk-on-the-command-line")
        # model test against a dead server exits 1, never prints a key.
        self.pm("model", "add", "dead", "--provider", "openai-compatible",
                "--model-id", "m", "--base-url", "http://127.0.0.1:9/v1")
        code, out, err = self.run_pm("model", "test", "dead")
        self.assertEqual(code, 1, out + err)

    def test_api_key_route_write_only(self):
        self.pm("model", "add", "stub", "--provider", "openai",
                "--model-id", "m")
        self.serve()
        self.api("PUT", "/api/models/stub/key", {"key": PLANTED_KEY})
        code, raw = self.http("GET", "/api/models")
        self.assertEqual(code, 200)
        self.assertNotIn(PLANTED_KEY.encode(), raw)
        self.assertIn(b'"has_key": true', raw.replace(b'"has_key":true',
                                                     b'"has_key": true'))
        code, raw = self.http("GET", "/api/models/stub")
        self.assertNotIn(PLANTED_KEY.encode(), raw)
        self.api("DELETE", "/api/models/stub/key")
        self.assertFalse(self.j("model", "show", "stub")["has_key"])
        code, _ = self.http("POST", "/api/models",
                            {"name": "bad", "provider": "openai",
                             "model_id": "x", "base_url": "file:///etc"})
        self.assertEqual(code, 400)


# ============================================================ worker-runner

FAKE_RUNNER = r'''
import os, sys
wt = sys.argv[1]
key = os.environ.get("PM_WORKER_API_KEY", "")
print("fake runner in", wt)
print("key length", len(key))
print("argv", sys.argv[1:])
if os.environ.get("FAKE_PRINT_KEY"):
    print("leaking", key)
with open(os.path.join(wt, "fake-output.txt"), "w") as f:
    f.write("done\n")
if os.environ.get("FAKE_SLEEP"):
    import time; time.sleep(float(os.environ["FAKE_SLEEP"]))
sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
'''


class WorkerRunner(S9Case):
    def setUp(self):
        super().setUp()
        self.init_project()
        self.runner = os.path.join(self.tmp, "fake_runner.py")
        with open(self.runner, "w") as f:
            f.write(FAKE_RUNNER)
        self.brief = os.path.join(self.tmp, "brief.md")
        with open(self.brief, "w") as f:
            f.write("Do the thing.\n")
        self.pm("model", "add", "fake", "--provider", "command",
                "--model-id", "fake-1", "--option", "command=" + json.dumps(
                    [sys.executable, self.runner, "{worktree}",
                     "{brief_file}"]))
        self.pm("model", "set-key", "fake", stdin=PLANTED_KEY)

    def wait_exit(self, slug, timeout=30):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            rows = self.j("worker", "ps")
            row = [w for w in rows.get("workers", []) if w["slug"] == slug]
            if row and row[0]["status"] != "running":
                return row[0]
            time.sleep(0.3)
        self.fail("worker %s still running" % slug)

    def test_launch_ps_logs(self):
        self.pm("task", "add", "w1", "Worker task")
        dry = self.pm("worker", "launch", "w1", "--model", "fake", "--brief",
                      self.brief, "--dry-run")
        self.assertNotIn(PLANTED_KEY, dry)
        self.assertIn(os.path.join(self.userhome, "projects",
                                   ".pm-worktrees"), dry)
        out = self.pm("worker", "launch", "w1", "--model", "fake", "--brief",
                      self.brief)
        self.assertIn("launched worker w1", out)
        row = self.wait_exit("w1")
        self.assertEqual(row["status"], "exited")
        logs = self.pm("worker", "logs", "w1")
        self.assertIn("key length %d" % len(PLANTED_KEY), logs)
        self.assertNotIn(PLANTED_KEY, logs)
        t = self.j("task", "show", "w1")
        self.assertEqual(t["status"], "in_progress")
        self.assertEqual(len(t["runs"]), 1)
        self.assertNotIn(PLANTED_KEY, json.dumps(t))
        self.assertTrue(os.path.exists(os.path.join(
            self.userhome, "projects", ".pm-worktrees", "demo", "w1",
            "fake-output.txt")))
        self.assertIn("w1", self.pm("worker", "ps"))
        self.assertIn("not running", self.pm("worker", "stop", "w1"))
        self.assertNotIn(PLANTED_KEY, self.pm("recover"))

    def test_failure_and_stop(self):
        self.pm("task", "add", "w2", "Fails")
        self.pm("worker", "launch", "w2", "--model", "fake", "--brief",
                self.brief, env={"FAKE_EXIT": "3"})
        row = self.wait_exit("w2")
        self.assertEqual(row["status"], "failed")
        runs = self.j("task", "show", "w2")["runs"]
        self.assertEqual(runs[-1]["outcome"], "failed")
        self.pm("task", "add", "w3", "Sleeps")
        self.pm("worker", "launch", "w3", "--model", "fake", "--brief",
                self.brief, env={"FAKE_SLEEP": "60"})
        self.pm("worker", "stop", "w3")
        runs = self.j("task", "show", "w3")["runs"]
        self.assertEqual(runs[-1]["outcome"], "abandoned")

    def test_logs_redact_a_key_the_runner_prints(self):
        self.pm("task", "add", "w5", "Leaky runner")
        self.pm("worker", "launch", "w5", "--model", "fake", "--brief",
                self.brief, env={"FAKE_PRINT_KEY": "1"})
        self.wait_exit("w5")
        logs = self.pm("worker", "logs", "w5")
        self.assertIn("leaking", logs)
        self.assertNotIn(PLANTED_KEY, logs)
        self.assertNotIn(PLANTED_KEY, self.pm("worker", "logs", "w5",
                                              "--raw"))

    def test_errors(self):
        self.fails("worker", "launch", "nope", "--model", "fake",
                   "--brief", self.brief)
        self.pm("task", "add", "w4", "W")
        self.fails("worker", "launch", "w4", "--model", "nope", "--brief",
                   self.brief)
        self.fails("worker", "logs", "w4")
        # The docs say which runner CLIs were actually tried.
        self.assertRegex(read("pmtool", "worker_runtime.py"),
                         r"not tried|tried against")


# ===================================================== qa-on-sprint-close

class QaOnSprintClose(S9Case):
    def test_qa_task_created_once(self):
        self.pm("sprint", "add", "Sprint 1", "--goal", "first")
        self.pm("sprint", "start", "Sprint 1")
        self.pm("task", "add", "feat", "Feature", "--sprint", "Sprint 1",
                "--detail", "Done when it works.")
        self.pm("task", "move", "feat", "done")
        out = self.pm("project", "set", "--qa")
        self.assertIn("created QA squad qa", out)
        qa = self.j("project", "show")["qa"]
        self.assertEqual((qa["enabled"], qa["squad"]), (True, "qa"))
        self.assertEqual(qa["scope"], ["tests/qa/**", "docs/qa/**",
                                       "scripts/qa/**"])
        d = self.j("sprint", "close", "Sprint 1")
        self.assertTrue(d["qa"]["created"], d["qa"])
        slug = d["qa"]["task"]
        self.assertEqual(slug, "qa-sprint-1")
        self.assertIn("squad launch qa", d["qa"]["launch_cmd"] or "")
        t = self.j("task", "show", slug)
        self.assertEqual(t["squad"], "qa")
        self.assertIn("feat", t["detail"])
        self.assertIn("Done when it works.", t["detail"])
        self.assertTrue(t["sprint"])
        self.assertNotEqual(t["sprint"], "Sprint 1")
        self.fails("sprint", "close", "Sprint 1")
        self.assertEqual(len([x for x in self.j("task", "list", "--all")[
            "tasks"] if x["slug"].startswith("qa-")]), 1)

    def test_off_switch_and_errors(self):
        self.pm("project", "set", "--qa")
        self.pm("project", "set", "--no-qa")
        qa = self.j("project", "show")["qa"]
        self.assertFalse(qa["enabled"])
        self.assertTrue(qa["squad_exists"])
        self.pm("sprint", "add", "S1")
        self.pm("sprint", "start", "S1")
        self.pm("task", "add", "f", "F", "--sprint", "S1")
        self.pm("task", "move", "f", "done")
        d = self.j("sprint", "close", "S1")
        self.assertFalse((d.get("qa") or {}).get("created"))
        code, out, err = self.run_pm("project", "set", "--qa-scope")
        self.assertEqual(code, 2, out + err)
        self.assertIn("pm: error:", err)
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "docs", "qa",
                                                    "checklist.md")))
        self.assertIn("pm project set --qa", read("README.md"))


# ===================================================== rename-to-servicepm

class RenameToServicePM(unittest.TestCase):
    def test_visible_name(self):
        # The heading is the logo, its alt text the product name.
        first = read("README.md").splitlines()[0]
        self.assertTrue(first.startswith("<h1>"), first)
        self.assertIn('alt="SkillPM"', first)
        self.assertIn("SkillPM (`pm`", read("README.md"))
        self.assertIn("<title>SkillPM", read("pmtool", "static",
                                                "index.html"))
        self.assertRegex(read("pmtool", "secrets_store.py"),
                         r"SERVICE\s*=\s*['\"]claude-pm['\"]")
        p = subprocess.run([sys.executable, PM, "--help"],
                           capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, PM_DB=os.path.join(
                               tempfile.gettempdir(), "qa-s9-unused.db")))
        self.assertEqual(p.returncode, 0)
        self.assertNotIn("claude-pm", p.stdout)
        self.assertTrue(p.stdout.startswith("usage: pm"))


# =================================================== project-rename-command

class ProjectRename(S9Case):
    def test_rename_everything(self):
        self.pm("task", "add", "a", "A")
        self.pm("task", "add", "b", "B", "--dep", "a")
        self.pm("sprint", "add", "S1")
        self.pm("task", "update", "a", "--sprint", "S1")
        self.pm("comment", "add", "a", "hi", "--author", "worker")
        self.pm("triage", "add", "t", "--detail", "d", "--from", "a")
        self.pm("task", "add", "other", "Other", "-p", "keep")
        dry = self.pm("project", "rename", "demo", "renamed", "--dry-run")
        self.assertIn("Nothing was changed", dry)
        self.assertEqual(self.j("project", "show", "-p", "demo")["name"],
                         "demo")
        out = self.pm("project", "rename", "demo", "renamed")
        self.assertIn("Renamed project demo to renamed", out)
        slugs = [t["slug"] for t in self.j("task", "list", "-p", "renamed")[
            "tasks"]]
        self.assertEqual(sorted(slugs), ["a", "b"])
        self.assertEqual(self.j("task", "show", "b", "-p", "renamed")[
            "depends_on"], ["a"])
        self.fails("project", "show", "-p", "demo")
        for table, col in (("tasks", "project"), ("events", "project"),
                           ("sprints", "project"), ("triage", "project")):
            self.assertEqual(self.sql("SELECT count(*) FROM %s WHERE %s=?"
                                      % (table, col), "demo"), [(0,)])
        self.assertEqual(self.sql("SELECT count(*) FROM tasks WHERE id "
                                  "LIKE 'demo--%'"), [(0,)])
        # Inside the repo pm now finds the new id by itself.
        self.assertEqual(self.j("project", "show")["name"], "renamed")
        self.assertEqual(self.j("task", "show", "other", "-p", "keep")[
            "project"], "keep")

    def test_worktrees_move_branches_stay(self):
        self.pm("task", "add", "a", "A")
        old = os.path.join(self.userhome, "projects", ".pm-worktrees", "demo",
                           "a")
        self.git(self.repo, "worktree", "add", "-q", old, "-b", "pm/a")
        self.pm("project", "rename", "demo", "renamed")
        new = os.path.join(self.userhome, "projects", ".pm-worktrees",
                           "renamed", "a")
        self.assertTrue(os.path.isdir(new))
        self.assertFalse(os.path.exists(old))
        self.assertIn(new, self.git(self.repo, "worktree", "list"))
        self.assertIn("pm/a", self.git(self.repo, "branch", "--list", "pm/a"))

    def test_refusals(self):
        self.pm("task", "add", "a", "A")
        self.pm("task", "add", "z", "Z", "-p", "taken")
        self.fails("project", "rename", "demo", "taken")
        self.fails("project", "rename", "demo", "BAD NAME!")
        self.fails("project", "rename", "nope", "fresh")
        self.fails("project", "rename", "demo", "demo")


# ======================================================== feed-quiet-prefs

class FeedQuietPrefs(S9Case, ServerMixin):
    def test_pref_events_logged_but_quiet(self):
        js = read("pmtool", "static", "feed-quiet.js")
        for kind in ("pref_set", "pref_unset", "inbox_read",
                     "favourite_move"):
            self.assertIn('eventKind("%s", { quiet: true })' % kind, js)
        self.pm("task", "add", "a", "A")
        self.pm("prefs", "set", "board.display", '{"dense": true}')
        self.pm("prefs", "unset", "board.display")
        kinds = [e["kind"] for e in self.j("log")["events"]]
        self.assertIn("pref_set", kinds)
        self.assertIn("pref_unset", kinds)
        self.serve()
        d = self.api("GET", "/api/events?project=demo&skip=pref_set,"
                     "pref_unset")
        self.assertNotIn("pref_set", [e["kind"] for e in d["events"]])
        self.assertIn("task_add", [e["kind"] for e in d["events"]])
        self.fails("prefs", "set", "", "1")


# ==================================================== assistant-test-flake

class AssistantTestFlake(unittest.TestCase):
    def test_crash_detail_is_deterministic(self):
        src = read("pmtool", "assistant.py")
        self.assertIn("exit status", src)
        for i in range(5):
            p = subprocess.run(
                [sys.executable, "-m", "unittest",
                 "tests.test_request_assistant.TestRuntime.test_crash"],
                cwd=ROOT, capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, "run %d: %s" % (i, p.stderr))


# ===================================================== liveness-ps-failure

class LivenessPsFailure(S9Case):
    def test_budget_flags(self):
        self.init_project()
        self.pm("squad", "add", "api", "--goal", "build the api", "--scope",
                "api/**")
        d = self.j("squad", "launch", "api", "--dry-run", "--budget", "0")
        self.assertIsNone(d["budget"])
        self.assertNotIn("--max-budget-usd", d["argv"])
        self.assertIn("same as --no-budget", d["budget_note"])
        d = self.j("squad", "launch", "api", "--dry-run", "--no-budget")
        self.assertIsNone(d["budget"])
        d = self.j("squad", "launch", "api", "--dry-run", "--budget", "3")
        self.assertIn("--max-budget-usd", d["argv"])
        self.fails("squad", "launch", "api", "--dry-run", "--budget", "-1")
        self.fails("squad", "launch", "api", "--dry-run", "--budget", "1",
                   "--no-budget")
        self.fails("squad", "launch", "nope", "--dry-run")
        self.fails("squad", "resume", "api", "--no-budget")  # never launched
        self.assertIn("api", self.pm("squad", "ps"))

    def test_lead_rule_documented_and_tested(self):
        self.assertRegex(read("skills", "pm", "SKILL.md"),
                         r"(?i)never end your turn while a worker is running")
        self.assertTrue(os.path.isfile(os.path.join(
            ROOT, "tests", "test_squad_liveness.py")))
        self.assertTrue(os.path.isfile(os.path.join(
            ROOT, "tests", "test_squad_needs_resume.py")))


if __name__ == "__main__":
    unittest.main()
