"""A project folder with no git repository (pmtool/no_repo.py) and
``pm project init-repo`` (pmtool/init_repo.py; docs/plain-folders.md).

Every folder here, synced-folder look-alikes included, lives in the test's
temporary folder; the home folder is a temporary one too."""

import hashlib
import json
import os
import subprocess
import threading
import urllib.request
from unittest import mock

from pmtool import init_repo, no_repo, plugin_trust
from tests.test_cli import CLITestCase, git


def tree(folder):
    """``{relpath: (sha256, mode, mtime_ns)}`` of every file and link in
    ``folder`` outside ``.git`` folders, and the set of folders."""
    files, dirs = {}, set()
    for top, ds, fs in os.walk(folder):
        ds[:] = [d for d in ds if d != ".git"]
        for d in ds:
            dirs.add(os.path.relpath(os.path.join(top, d), folder))
        for name in fs:
            p = os.path.join(top, name)
            st = os.lstat(p)
            if os.path.islink(p):
                digest = "link:" + os.readlink(p)
            else:
                with open(p, "rb") as f:
                    digest = hashlib.sha256(f.read()).hexdigest()
            files[os.path.relpath(p, folder)] = (digest, st.st_mode,
                                                st.st_mtime_ns)
    return files, dirs


def fake_secret():
    # Built at run time so no source file holds a secret-looking value.
    return "API_KEY=" + "sk-ant-api03-" + "Ab9x" * 20


class PlainFolderCase(CLITestCase):
    """A folder of documents named ``grant``, a temp home, the user at a
    terminal (no agent marker; PM_PLUGIN_TRUST=1 on the temp database)."""

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        env = {"HOME": self.home, "PM_PLUGIN_TRUST": "1",
               "GIT_AUTHOR_NAME": "Test User",
               "GIT_AUTHOR_EMAIL": "test@example.com",
               "GIT_COMMITTER_NAME": "Test User",
               "GIT_COMMITTER_EMAIL": "test@example.com"}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        for k in plugin_trust.AGENT_ENVS:
            os.environ.pop(k, None)
        self.folder = self.documents(os.path.join(self.tmp, "grant"))
        os.chdir(self.folder)

    def documents(self, folder):
        os.makedirs(os.path.join(folder, "docs"))
        with open(os.path.join(folder, "call.md"), "w") as f:
            f.write("# The call\n")
        with open(os.path.join(folder, "docs", "narrative.md"), "w") as f:
            f.write("Our narrative.\n")
        with open(os.path.join(folder, "budget.xlsx"), "wb") as f:
            f.write(b"PK\x03\x04\x00binary")
        with open(os.path.join(folder, ".DS_Store"), "wb") as f:
            f.write(b"\x00\x00\x00\x01Bud1")
        return folder

    def as_agent(self, name, value="1"):
        p = mock.patch.dict(os.environ, {name: value})
        p.start()
        self.addCleanup(p.stop)


class OrientInAPlainFolderTest(PlainFolderCase):
    def test_orient_exits_0_with_git_null(self):
        d = self.j("orient")
        self.assertIsNone(d["git"])
        self.assertEqual(d["project"]["name"], "grant")
        self.assertIs(d["project"]["exists"], False)
        self.assertIsInstance(d["project"]["open_counts"], dict)
        self.assertEqual(d["no_repository"], {
            "folder": self.folder, "command": "pm project init-repo",
            "message": no_repo.sentence(self.folder)})
        self.assertIsNone(d["synced"])
        text = self.ok("orient")
        self.assertIn("folder: %s (no git repository)" % self.folder, text)
        self.assertIn("is not a git repository, so pm can't give workers "
                      "their own copies of it, branches or merges", text)
        self.assertIn("`pm project init-repo`", text)
        self.assertIn("never runs it unasked", text)
        self.assertIn("project grant: not in the DB", text)

    def test_orient_in_a_repository_has_null_extras(self):
        repo = self.make_repo("code")
        d = self.j("--repo", repo, "orient")
        self.assertEqual(d["git"]["base"], "main")
        self.assertIsNone(d["no_repository"])
        self.assertIsNone(d["synced"])

    def test_project_from_the_folder_name_for_writes_too(self):
        # Started on purpose first: a write alone doesn't create it
        # (tests/test_plain_folder_stray_project.py).
        self.ok("project", "set", "--goal", "Win the grant")
        self.ok("task", "add", "draft", "Draft the narrative")
        self.assertEqual(self.j("task", "show", "draft")["project"], "grant")
        self.assertEqual(self.j("orient")["project"]["open_total"], 1)

    def test_home_folder_and_root_give_no_project(self):
        self.assertIsNone(no_repo.folder_project(self.home, home=self.home))
        self.assertIsNone(no_repo.folder_project(self.tmp, home=self.home))
        self.assertIsNone(no_repo.folder_project("/", home=self.home))
        self.assertEqual(no_repo.folder_project(self.folder, self.home),
                         "grant")
        os.chdir(self.home)
        out, err = self.pm_fail("orient")
        self.assertIn("no project", err)


class NeedsARepositoryTest(PlainFolderCase):
    """Commands that need a repository refuse with the one sentence."""

    def assert_refused(self, *argv):
        out, err = self.pm_fail(*argv)
        self.assertIn(" ".join(no_repo.sentence(self.folder).split()), err)
        self.assertNotIn("rev-parse", err)
        self.assertNotIn("fatal:", err)
        self.assertNotIn("Traceback", err)

    def test_work_path_commands_refuse_with_the_sentence(self):
        self.ok("project", "set", "--test-cmd", "true")
        self.ok("task", "add", "draft", "Draft")
        self.ok("task", "move", "draft", "in_progress")
        self.ok("squad", "add", "writing", "--scope", "docs/**",
                "--goal", "Write it")
        self.assert_refused("review", "draft")
        self.assert_refused("test")
        self.assert_refused("gc")
        self.assert_refused("recover")
        self.assert_refused("merge", "draft", "--into", "squad/writing")
        self.assert_refused("squad", "integrate", "writing")
        self.assert_refused("squad", "launch", "writing", "--dry-run")
        brief = os.path.join(self.tmp, "brief.md")
        with open(brief, "w") as f:
            f.write("Draft it.\n")
        self.assert_refused("worker", "launch", "draft", "--runner",
                            "claude", "--dry-run", "--brief", brief)

    def test_the_error_is_a_git_error_with_the_sentence(self):
        from pmtool.gitops import GitError
        e = no_repo.error(self.folder)
        self.assertIsInstance(e, GitError)
        self.assertEqual(str(e), no_repo.sentence(self.folder))


class WorksWithoutARepositoryTest(PlainFolderCase):
    """The task store, the knowledge base and the board need none."""

    def test_task_store_reads_and_writes(self):
        self.ok("project", "set", "--goal", "Win the grant")
        self.ok("sprint", "add", "Sprint 1", "--goal", "Drafts")
        self.ok("sprint", "start", "Sprint 1")
        self.ok("task", "add", "draft", "Draft", "--priority", "P0")
        self.ok("comment", "add", "draft", "Start with the summary")
        self.ok("task", "move", "draft", "in_progress")
        self.assertEqual(self.j("task", "list")["tasks"][0]["slug"], "draft")
        self.assertIn("draft", self.ok("status"))
        self.ok("next")
        self.ok("squad", "add", "writing", "--scope", "docs/**")
        self.assertEqual(self.j("project", "show")["goal"], "Win the grant")

    def test_knowledge_base(self):
        self.ok("project", "set", "--goal", "Win the grant")
        self.ok("kb", "add", "funder-rules", "What the funder wants",
                "--summary", "Ten pages at most.")
        self.assertIn("funder-rules", self.ok("kb", "list"))

    def test_board_serves_the_project(self):
        from pmtool import server
        self.ok("project", "set", "--goal", "Win the grant")
        self.ok("task", "add", "draft", "Draft")
        srv = server.BoardServer("127.0.0.1", 0, db_path=self.dbfile)
        srv.quiet = True
        threading.Thread(target=srv.serve_forever, args=(0.05,),
                         daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        with urllib.request.urlopen(srv.url + "api/tasks?project=grant",
                                    timeout=30) as r:
            self.assertEqual(r.status, 200)
            body = json.loads(r.read().decode())
        self.assertIn("draft", json.dumps(body))


class InitRepoTest(PlainFolderCase):
    def test_dry_run_writes_nothing_and_works_for_an_agent(self):
        with open(os.path.join(self.folder, "keys.env"), "w") as f:
            f.write(fake_secret() + "\n")
        before = tree(self.folder)
        for marker in (None,) + plugin_trust.AGENT_ENVS:
            with mock.patch.dict(os.environ, {marker: "1"} if marker else {}):
                d = self.j("project", "init-repo", "--dry-run")
            self.assertTrue(d["dry_run"])
            self.assertIsNone(d["made"])
        self.assertEqual(tree(self.folder), before)
        self.assertFalse(os.path.lexists(os.path.join(self.folder, ".git")))
        self.assertFalse(os.path.lexists(os.path.join(self.folder,
                                                      ".gitignore")))
        p = d["plan"]
        self.assertEqual(p["files"], 5)
        self.assertEqual(p["commit"]["paths"], [
            "budget.xlsx", "call.md", "docs/narrative.md"])
        self.assertEqual([x["path"] for x in p["left_out"]], ["keys.env"])
        self.assertTrue(p["left_out"][0]["reason"].startswith(
            "it looks like it holds a secret ("))
        self.assertIn(".DS_Store", p["ignored"])
        text = self.ok("project", "init-repo", "--dry-run")
        self.assertIn("would make %s a git repository" % self.folder, text)
        self.assertIn("files in the folder: 5,", text)
        self.assertIn("first commit on branch main: 4 file(s)", text)
        self.assertIn("keys.env: it looks like it holds a secret", text)
        self.assertIn("Nothing was written.", text)

    def test_makes_the_repository_without_touching_the_files(self):
        with open(os.path.join(self.folder, "keys.env"), "w") as f:
            f.write(fake_secret() + "\n")
        os.symlink("call.md", os.path.join(self.folder, "link.md"))
        before = tree(self.folder)
        d = self.j("project", "init-repo")
        after = tree(self.folder)
        # Every file the folder had: same bytes, mode and time; the only
        # new file is the starter .gitignore.
        self.assertEqual({k: v for k, v in after[0].items()
                          if k != ".gitignore"}, before[0])
        self.assertEqual(set(after[0]) - set(before[0]), {".gitignore"})
        self.assertEqual(after[1], before[1])
        self.assertEqual(d["made"]["changed"], [])
        self.assertEqual(sorted(git(self.folder, "ls-files").splitlines()), [
            ".gitignore", "budget.xlsx", "call.md", "docs/narrative.md",
            "link.md"])
        self.assertEqual(git(self.folder, "status", "--porcelain"), "")
        self.assertEqual(git(self.folder, "branch", "--show-current"), "main")
        self.assertEqual(git(self.folder, "config", "pm.project"), "grant")
        self.assertEqual(git(self.folder, "remote"), "")
        self.assertEqual(git(self.folder, "rev-list", "--count", "HEAD"), "1")
        with open(os.path.join(self.folder, ".gitignore")) as f:
            ignore = f.read()
        self.assertEqual(ignore, init_repo.starter_text())
        for pattern in (".DS_Store", "Thumbs.db", "~$*", "*.swp"):
            self.assertIn("\n%s\n" % pattern, ignore)
        with open(os.path.join(self.folder, ".git", "info", "exclude")) as f:
            self.assertIn("\n/keys.env\n", f.read())
        # pm orient now describes the repository.
        o = self.j("orient")
        self.assertEqual(o["git"]["base"], "main")
        self.assertEqual(o["git"]["dirty"], [])
        self.assertIsNone(o["no_repository"])

    def test_a_folder_with_its_own_gitignore_keeps_it(self):
        with open(os.path.join(self.folder, ".gitignore"), "w") as f:
            f.write("drafts/\n")
        os.makedirs(os.path.join(self.folder, "drafts"))
        with open(os.path.join(self.folder, "drafts", "old.md"), "w") as f:
            f.write("old\n")
        before = tree(self.folder)
        d = self.j("project", "init-repo")
        self.assertEqual(d["plan"]["gitignore"], "keep")
        self.assertEqual(tree(self.folder)[0], before[0])
        files = git(self.folder, "ls-files").splitlines()
        self.assertIn(".gitignore", files)
        self.assertIn(".DS_Store", files)  # no starter: theirs decides
        self.assertNotIn("drafts/old.md", files)

    def test_large_files_and_nested_repositories_are_left_out(self):
        with mock.patch.object(init_repo, "LARGE_FILE", 100):
            with open(os.path.join(self.folder, "scan.pdf"), "wb") as f:
                f.write(b"%PDF" + b"x" * 200)
            nested = os.path.join(self.folder, "tool")
            os.makedirs(nested)
            git(nested, "init", "-q")
            before = tree(self.folder)
            d = self.j("project", "init-repo")
        reasons = {x["path"]: x["reason"] for x in d["plan"]["left_out"]}
        self.assertIn("over the", reasons["scan.pdf"])
        self.assertIn("a git repository of its own", reasons["tool/"])
        self.assertEqual(tree(self.folder)[0],
                         dict(before[0], **{".gitignore": tree(
                             self.folder)[0][".gitignore"]}))
        files = git(self.folder, "ls-files").splitlines()
        self.assertNotIn("scan.pdf", files)
        self.assertFalse(any(f.startswith("tool") for f in files))
        self.assertEqual(git(self.folder, "status", "--porcelain"), "")

    def test_an_empty_folder(self):
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        d = self.j("--repo", empty, "project", "init-repo")
        self.assertEqual(d["made"]["committed"], 1)  # the .gitignore
        self.assertEqual(git(empty, "config", "pm.project"), "empty")


class InitRepoWhoMayTest(PlainFolderCase):
    def test_every_agent_marker_is_refused(self):
        for marker in plugin_trust.AGENT_ENVS:
            with self.subTest(marker=marker), \
                    mock.patch.dict(os.environ, {marker: "1"}):
                out, err = self.pm_fail("project", "init-repo")
                self.assertIn("`pm project init-repo` is the user's "
                              "decision", err)
                self.assertIn("%s is set" % marker, err)
                self.assertIn("--dry-run` shows what it would do", err)
                if marker == plugin_trust.AGENT_ENV:
                    self.assertIn("never makes a repository", err)
                else:
                    self.assertIn("Ask the user whether to make", err)
                    self.assertIn("--user-said", err)
                self.assertFalse(os.path.lexists(
                    os.path.join(self.folder, ".git")))

    def test_an_agent_pm_started_is_refused_even_with_the_users_words(self):
        self.as_agent(plugin_trust.AGENT_ENV)
        out, err = self.pm_fail("project", "init-repo", "--user-said",
                                "yes, make it")
        self.assertIn("never makes a repository, even with --user-said", err)
        self.assertFalse(os.path.lexists(os.path.join(self.folder, ".git")))

    def test_the_pm_runs_it_with_the_users_words(self):
        self.as_agent("CLAUDECODE")
        out, err = self.pm_fail("project", "init-repo", "--user-said", " ")
        d = self.j("project", "init-repo", "--user-said",
                   "Yes, make the folder a repository")
        self.assertTrue(d["made"]["commit"])
        msg = git(self.folder, "log", "-1", "--format=%B")
        self.assertIn('at the user\'s word: "Yes, make the folder a '
                      'repository"', msg)

    def test_no_terminal_and_no_override_is_refused(self):
        with mock.patch.dict(os.environ, {"PM_PLUGIN_TRUST": ""}):
            out, err = self.pm_fail("project", "init-repo")
        self.assertIn("so only you can do it", err)
        self.assertIn("not a terminal", err)
        self.assertFalse(os.path.lexists(os.path.join(self.folder, ".git")))

    def test_without_a_name_for_git_nothing_is_made(self):
        cfg = os.path.join(self.tmp, "gitconfig")
        with open(cfg, "w") as f:
            f.write("[user]\n\tuseConfigOnly = true\n")
        drop = ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME",
                "GIT_COMMITTER_EMAIL", "EMAIL")
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": cfg}):
            for k in drop:
                os.environ.pop(k, None)
            out, err = self.pm_fail("project", "init-repo")
        self.assertIn("git doesn't know your name and email", err)
        self.assertFalse(os.path.lexists(os.path.join(self.folder, ".git")))
        self.assertFalse(os.path.lexists(os.path.join(self.folder,
                                                      ".gitignore")))


class InitRepoRefusalsTest(PlainFolderCase):
    def test_an_existing_repository(self):
        repo = self.make_repo("code")
        out, err = self.pm_fail("--repo", repo, "project", "init-repo")
        self.assertIn("is already a git repository: there is nothing to "
                      "make", err)

    def test_a_worktree(self):
        repo = self.make_repo("code")
        wt = os.path.join(self.tmp, "wt")
        git(repo, "worktree", "add", "-q", wt, "-b", "pm/x")
        out, err = self.pm_fail("--repo", wt, "project", "init-repo",
                                "--dry-run")
        self.assertIn("is already a worktree of the repository at", err)

    def test_a_folder_inside_another_repository(self):
        repo = self.make_repo("code")
        inner = os.path.join(repo, "notes")
        os.makedirs(inner)
        out, err = self.pm_fail("--repo", inner, "project", "init-repo")
        self.assertIn("is inside the git repository at %s" % repo, err)
        self.assertFalse(os.path.lexists(os.path.join(inner, ".git")))

    def test_the_home_folder_and_the_disk(self):
        out, err = self.pm_fail("-p", "x", "--repo", self.home, "project",
                                "init-repo", "--dry-run")
        self.assertIn("won't make your home folder", err)
        out, err = self.pm_fail("-p", "x", "--repo", self.tmp, "project",
                                "init-repo", "--dry-run")
        self.assertIn("your home folder is inside it", err)
        out, err = self.pm_fail("-p", "x", "--repo", "/", "project",
                                "init-repo", "--dry-run")
        self.assertIn("it is the top of the disk", err)

    def test_many_files_need_the_flag(self):
        with mock.patch.object(init_repo, "MAX_FILES", 3):
            out, err = self.pm_fail("project", "init-repo")
            self.assertIn("holds more than 3 files", err)
            self.assertIn("--many-files", err)
            self.assertFalse(os.path.lexists(
                os.path.join(self.folder, ".git")))
            d = self.j("project", "init-repo", "--many-files")
        self.assertTrue(d["made"]["commit"])


class SyncedFolderTest(PlainFolderCase):
    CASES = (
        (("Library", "Mobile Documents", "com~apple~CloudDocs", "grant"),
         "iCloud Drive"),
        (("Library", "CloudStorage", "Dropbox", "grant"), "Dropbox"),
        (("Dropbox", "grant"), "Dropbox"),
        (("Dropbox (Work)", "grant"), "Dropbox"),
        (("Library", "CloudStorage", "OneDrive-Personal", "grant"),
         "OneDrive"),
        (("OneDrive - Example", "grant"), "OneDrive"),
        (("Library", "CloudStorage", "GoogleDrive-a@example.com", "My Drive",
          "grant"), "Google Drive"),
        (("Google Drive", "grant"), "Google Drive"),
    )

    def test_patterns(self):
        for parts, service in self.CASES:
            path = os.path.join(self.home, *parts)
            found = no_repo.synced(path, home=self.home)
            self.assertEqual(found and found["service"], service, parts)
        for parts in (("projects", "grant"), ("Documents", "grant"),
                      ("Library", "Caches", "grant")):
            self.assertIsNone(no_repo.synced(os.path.join(self.home, *parts),
                                             home=self.home), parts)
        self.assertIsNone(no_repo.synced(self.folder, home=self.home))

    def test_desktop_and_documents_when_icloud_keeps_them(self):
        path = os.path.join(self.home, "Documents", "grant")
        self.assertIsNone(no_repo.synced(path, home=self.home))
        os.makedirs(os.path.join(self.home, no_repo.ICLOUD_DOCS, "Documents"))
        self.assertEqual(no_repo.synced(path, home=self.home)["service"],
                         "iCloud Drive")

    def test_a_link_into_a_synced_folder(self):
        real = os.path.join(self.home, "Dropbox", "grant")
        os.makedirs(real)
        link = os.path.join(self.tmp, "grant-link")
        os.symlink(real, link)
        self.assertEqual(no_repo.synced(link, home=self.home)["service"],
                         "Dropbox")

    def test_orient_and_init_repo_warn_and_never_block(self):
        folder = self.documents(os.path.join(self.home, "Dropbox", "grant"))
        os.chdir(folder)
        d = self.j("orient")
        self.assertEqual(d["synced"]["service"], "Dropbox")
        w = d["synced"]["warning"]
        self.assertTrue(w.startswith("warning: %s is in Dropbox" % folder))
        self.assertIn("can corrupt it", w)
        self.assertIn("pm's worker copies go to", w)
        self.assertIn("What to do: keep the project in a folder no sync "
                      "service copies", w)
        self.assertIn(w, self.ok("orient"))
        text = self.ok("project", "init-repo", "--dry-run")
        self.assertTrue(text.startswith(w), text)
        before = tree(folder)
        made = self.j("project", "init-repo")
        self.assertEqual(made["plan"]["synced"]["service"], "Dropbox")
        self.assertTrue(made["made"]["commit"])
        self.assertEqual({k: v for k, v in tree(folder)[0].items()
                          if k != ".gitignore"}, before[0])
        # In the repository it made, pm orient still warns.
        self.assertEqual(self.j("orient")["synced"]["service"], "Dropbox")

    def test_worker_copies_in_a_synced_folder(self):
        w = no_repo.sync_warning(os.path.join(self.home, "Dropbox", "g"),
                                 project="g", home=self.home)
        self.assertIn("worker copies go to", w["warning"])
        with mock.patch.object(no_repo, "worktrees_root", lambda p: os.path
                               .join(self.home, "Dropbox", "wt", p)):
            w = no_repo.sync_warning(os.path.join(self.home, "Dropbox", "g"),
                                     project="g", home=self.home)
        self.assertIn("are in Dropbox too", w["warning"])


class NothingElseMakesARepositoryTest(PlainFolderCase):
    def test_only_init_repo_runs_git_init(self):
        # Among pm's own code, git init runs in pmtool/init_repo.py only.
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out = subprocess.run(["grep", "-rlE", r"[\"']init[\"'],",
                              os.path.join(root, "pmtool")],
                             capture_output=True, text=True).stdout
        found = sorted(os.path.relpath(p, root) for p in out.split())
        self.assertEqual(found, [os.path.join("pmtool", "init_repo.py")])
