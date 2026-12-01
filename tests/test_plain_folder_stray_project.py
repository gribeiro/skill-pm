"""A plain folder's name is a project for reads, never for a first write
(pmtool/no_repo.py ``stray_sentence``, ``cli.Context.ensure_project``;
docs/plain-folders.md, "A write doesn't start a project"), and the small
fixes around it: ``pm squad archive`` and ``pm kb spike`` in a plain
folder, and ``pm project init-repo``'s identity, hooks and decomposed
file names (pmtool/init_repo.py).

Every folder lives in the test's temporary folder; the home folder and
git's global config are temporary too."""

import json
import os
import re
import sqlite3
import stat
import subprocess
import unicodedata
from unittest import mock

from pmtool import init_repo, no_repo
from tests.test_cli import ROOT
from tests.test_folder_init_repo import PlainFolderCase


def rows_for(dbfile, project):
    """``{table: n}`` of rows naming ``project`` (a ``project`` column, or
    the projects table's ``name``)."""
    out = {}
    if not os.path.exists(dbfile):
        return out
    con = sqlite3.connect(dbfile)
    try:
        for (t,) in con.execute("SELECT name FROM sqlite_master WHERE "
                                "type = 'table'").fetchall():
            cols = [r[1] for r in con.execute("PRAGMA table_info(%s)" % t)]
            col = "name" if t == "projects" else "project"
            if col in cols:
                n = con.execute("SELECT count(*) FROM %s WHERE %s = ?"
                                % (t, col), (project,)).fetchone()[0]
                if n:
                    out[t] = n
    finally:
        con.close()
    return out


def flat(text):
    return " ".join(text.split())


class StrayWriteRefusedTest(PlainFolderCase):
    """In folder ``grant`` with no project ``grant`` yet."""

    WRITES = (
        ("task", "add", "draft", "Draft"),
        ("sprint", "add", "Sprint 1"),
        ("milestone", "add", "M1"),
        ("request", "add", "Look at the budget", "--no-assistant"),
        ("squad", "add", "writing", "--goal", "Write it"),
        ("kb", "add", "funder-rules", "Funder rules", "--summary", "Ten."),
    )

    def test_the_sentence(self):
        self.assertEqual(
            no_repo.stray_sentence("/Users/me/Downloads", "downloads"),
            "/Users/me/Downloads is not a git repository and pm has no "
            "project downloads yet, so pm won't start one from the folder's "
            "name on a write (pm run in the wrong folder would make a stray "
            "project): to start project downloads here on purpose, run `pm "
            "project set --goal \"...\"` in this folder; to write to a "
            "project that exists, pass `-p NAME` or run pm in that "
            "project's folder.")

    def test_each_first_write_is_refused_and_writes_nothing(self):
        want = flat(no_repo.stray_sentence(self.folder, "grant"))
        for argv in self.WRITES:
            with self.subTest(argv=argv):
                out, err = self.pm_fail(*argv)
                self.assertIn(want, flat(err))
                self.assertEqual(rows_for(self.dbfile, "grant"), {})
        self.assertEqual(self.j("project", "list")["projects"], [])
        self.assertFalse(os.path.exists(os.path.join(
            os.environ.get("PM_HOME", self.tmp), "requests", "grant")))

    def test_kb_import_is_refused_but_its_dry_run_reads(self):
        path = os.path.join(self.tmp, "kb.json")
        with open(path, "w") as f:
            json.dump({"format": "pm-kb-import", "version": 1,
                       "entries": [{"slug": "rules", "title": "Rules",
                                    "summary": "Ten pages."}]}, f)
        self.ok("kb", "import", path, "--dry-run")
        out, err = self.pm_fail("kb", "import", path)
        self.assertIn("won't start one from the folder's name", err)
        self.assertEqual(rows_for(self.dbfile, "grant"), {})

    def test_json_error_carries_the_sentence(self):
        out, err = self.pm_fail("--json", "task", "add", "draft", "Draft")
        self.assertEqual(flat(json.loads(out)["error"]),
                         flat(no_repo.stray_sentence(self.folder, "grant")))

    def test_reads_resolve_the_folder_name(self):
        d = self.j("orient")
        self.assertEqual(d["project"]["name"], "grant")
        self.assertIs(d["project"]["exists"], False)
        self.assertIn("project grant: not in the DB (a write here won't "
                      "start it from the folder's name; `pm project set "
                      "--goal \"...\"` starts it on purpose)",
                      self.ok("orient"))
        self.assertIn("not in the DB", self.ok("status"))
        out, err = self.pm_fail("task", "list")
        self.assertIn("unknown project 'grant' (start it here with `pm "
                      "project set`)", err)
        self.assertEqual(rows_for(self.dbfile, "grant"), {})

    def test_a_subfolder_of_the_project_is_refused_too(self):
        self.ok("project", "set", "--goal", "Win the grant")
        os.chdir(os.path.join(self.folder, "docs"))
        out, err = self.pm_fail("task", "add", "draft", "Draft")
        self.assertIn("pm has no project docs yet", err)
        self.assertEqual(rows_for(self.dbfile, "docs"), {})


class StartedOnPurposeTest(PlainFolderCase):
    def test_project_set_starts_it_then_every_write_works(self):
        self.ok("project", "set", "--goal", "Win the grant")
        for argv in StrayWriteRefusedTest.WRITES:
            with self.subTest(argv=argv):
                self.ok(*argv)
        self.assertEqual(self.j("task", "show", "draft")["project"], "grant")

    def test_project_set_with_no_field_starts_it(self):
        self.ok("project", "set")
        self.ok("task", "add", "draft", "Draft")

    def test_an_existing_project_needs_no_set(self):
        self.ok("-p", "grant", "task", "add", "first", "First")
        self.ok("task", "add", "draft", "Draft")
        self.assertEqual(len(self.j("task", "list")["tasks"]), 2)

    def test_explicit_project_flag_still_creates(self):
        self.ok("-p", "other", "task", "add", "draft", "Draft")
        self.assertEqual([p["name"] for p in
                          self.j("project", "list")["projects"]], ["other"])
        self.assertEqual(rows_for(self.dbfile, "grant"), {})

    def test_a_repository_still_creates_on_a_first_write(self):
        # Unchanged inside a repository: its project is created by the
        # first write, as before (docs/plain-folders.md).
        repo = self.make_repo("code")
        self.ok("--repo", repo, "task", "add", "draft", "Draft")
        self.assertIn("projects", rows_for(self.dbfile, "code"))


class OnlyKnownCallersCreateProjectsTest(PlainFolderCase):
    """A new implicit creator would bring the stray project back: every
    ``db.upsert_project`` call is one of these."""

    ALLOWED = {
        ("pmtool/cli.py", "cmd_project_set"),
        ("pmtool/cli.py", "ensure_project"),
        ("pmtool/kb_import.py", "apply"),  # after kb_cli._ensure_project
        ("pmtool/routes/project_settings.py", "set_project"),  # the board
    }

    def test_callers(self):
        found = set()
        for top, dirs, files in os.walk(os.path.join(ROOT, "pmtool")):
            for name in files:
                if not name.endswith(".py"):
                    continue
                path = os.path.join(top, name)
                rel = os.path.relpath(path, ROOT)
                func = None
                with open(path) as f:
                    for line in f:
                        m = re.match(r"\s*def (\w+)", line)
                        if m:
                            func = m.group(1)
                        if "upsert_project(" in line and \
                                not line.lstrip().startswith("def "):
                            found.add((rel, func))
        self.assertEqual(found, self.ALLOWED)


class SquadArchiveInAPlainFolderTest(PlainFolderCase):
    def test_archives_without_yes_there_is_no_branch(self):
        self.ok("project", "set", "--goal", "Win the grant")
        self.ok("squad", "add", "writing", "--goal", "Write it")
        d = self.j("squad", "archive", "writing")
        self.assertEqual([i["kind"] for i in d["open"]], [])
        self.assertNotIn("couldn't be checked", self.ok("squad", "list",
                                                        "--archived"))

    def test_from_another_folder_with_p_it_still_cannot_tell(self):
        self.ok("project", "set", "--goal", "Win the grant")
        self.ok("squad", "add", "writing", "--goal", "Write it")
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        os.chdir(elsewhere)
        out, err = self.pm_fail("-p", "grant", "squad", "archive", "writing")
        self.assertIn("couldn't be checked against the base", err)
        self.ok("-p", "grant", "squad", "archive", "writing", "--yes")


class KbSpikeInAPlainFolderTest(PlainFolderCase):
    def setUp(self):
        super().setUp()
        self.ok("project", "set", "--goal", "Win the grant")
        self.ok("task", "add", "funders", "Which funders", "--template",
                "spike")

    def test_done_spike_says_there_is_no_repository(self):
        self.ok("task", "update", "funders", "--detail",
                "Deliverable: docs/funders.md")
        with open(os.path.join(self.folder, "docs", "funders.md"), "w") as f:
            f.write("# Funders\n\nDecision: Apply to B.\n")
        self.ok("task", "move", "funders", "done")
        rc, out, err = self.run_pm("kb", "spike", "funders")
        self.assertEqual(rc, 1, out + err)
        self.assertIn("there is no git repository to read its deliverable "
                      "docs/funders.md from (pass the file with --from)", out)

    def test_from_a_file_saves_the_page(self):
        self.ok("task", "move", "funders", "done")
        path = os.path.join(self.folder, "docs", "funders.md")
        with open(path, "w") as f:
            f.write("# Funders\n\nDecision: Apply to B.\n")
        self.ok("kb", "spike", "funders", "--from", path)
        self.assertIn("Apply to B.", self.ok("kb", "show", "funders"))


def git_config(path, text):
    with open(path, "w") as f:
        f.write(text)
    return path


class InitRepoIdentityTest(PlainFolderCase):
    DROP = ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME",
            "GIT_COMMITTER_EMAIL", "EMAIL")

    def no_identity(self, cfg_text="", keep=()):
        cfg = git_config(os.path.join(self.tmp, "gitconfig"), cfg_text)
        p = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": cfg})
        p.start()
        self.addCleanup(p.stop)
        for k in self.DROP:
            if k not in keep:
                os.environ.pop(k, None)

    def test_a_guessed_identity_is_refused(self):
        self.no_identity()
        out, err = self.pm_fail("project", "init-repo")
        self.assertIn("git doesn't know your name and email for the first "
                      "commit (it would only guess them", err)
        self.assertFalse(os.path.lexists(os.path.join(self.folder, ".git")))

    def test_author_variables_alone_are_not_enough(self):
        self.no_identity(keep=("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL"))
        self.pm_fail("project", "init-repo")
        self.assertFalse(os.path.lexists(os.path.join(self.folder, ".git")))

    def test_a_configured_identity_makes_it(self):
        self.no_identity("[user]\n\tname = Ada Writer\n"
                         "\temail = ada@example.com\n")
        self.ok("project", "init-repo")
        who = subprocess.run(["git", "-C", self.folder, "log", "-1",
                              "--format=%an <%ae>|%cn <%ce>"],
                             capture_output=True, text=True).stdout.strip()
        self.assertEqual(who, "Ada Writer <ada@example.com>|"
                              "Ada Writer <ada@example.com>")


class InitRepoRunsNoHookTest(PlainFolderCase):
    HOOKS = ("pre-commit", "prepare-commit-msg", "commit-msg", "post-commit",
             "post-index-change", "reference-transaction", "post-checkout")

    def test_a_global_hooks_path_runs_nothing(self):
        hooks = os.path.join(self.tmp, "hooks")
        os.makedirs(hooks)
        marker = os.path.join(self.tmp, "ran.txt")
        for name in self.HOOKS:
            path = os.path.join(hooks, name)
            with open(path, "w") as f:
                f.write("#!/bin/sh\necho %s >> '%s'\nexit 0\n"
                        % (name, marker))
            os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        cfg = git_config(os.path.join(self.tmp, "gitconfig"),
                         "[core]\n\thooksPath = %s\n" % hooks)
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": cfg}):
            # The hooks folder works: a plain git commit runs them.
            probe = os.path.join(self.tmp, "probe")
            subprocess.run(["git", "init", "-q", probe], check=True)
            subprocess.run(["git", "-C", probe, "commit", "-q",
                            "--allow-empty", "-m", "x"], check=True)
            self.assertTrue(os.path.exists(marker))
            os.remove(marker)
            self.ok("project", "init-repo")
        self.assertFalse(os.path.exists(marker),
                         open(marker).read() if os.path.exists(marker)
                         else "")
        self.assertTrue(os.path.isdir(os.path.join(self.folder, ".git")))


class InitRepoDecomposedNamesTest(PlainFolderCase):
    def test_a_decomposed_name_keeps_the_size_limit(self):
        name = unicodedata.normalize("NFD", "résumé.pdf")
        with open(os.path.join(self.folder, name), "wb") as f:
            f.write(b"x" * 100)
        if name not in os.listdir(self.folder):
            self.skipTest("this file system rewrites decomposed names")
        with mock.patch.object(init_repo, "LARGE_FILE", 50):
            p = init_repo.plan(self.folder, "grant", home=self.home)
        left = {unicodedata.normalize("NFC", x["path"]): x["reason"]
                for x in p["left_out"]}
        self.assertIn("résumé.pdf", left)
        self.assertIn("over the", left["résumé.pdf"])
        self.assertNotIn("résumé.pdf", [
            unicodedata.normalize("NFC", x) for x in p["commit"]["paths"]])
