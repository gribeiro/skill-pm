"""scripts/release.py: cut a release (version, changelog, commit, tag, push).

Every test works in a temporary git repository whose ``origin`` is a local
bare repository in the same temp folder, with a temp HOME, PM_HOME and
PM_DB: nothing here commits to, tags or pushes from the real checkout, and
nothing reaches GitHub. The real checkout is only read (the version-places
test greps it; the full-tree test copies its files).
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "release.py")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import changelog  # noqa: E402
import release  # noqa: E402

CHANGELOG = """# Changelog

All notable changes to this project are documented in this file.

## [Unreleased]

In progress; nothing here is promised for a particular release.

- An entry written by hand.

## [0.2.0] - 2026-11-26

### Added

- The first things.
"""

CHECK_SH = """#!/bin/sh
# Stand-in for scripts/check.sh: counts its runs outside the repo.
echo run >> "$CHECK_LOG"
exit "${FAKE_CHECK_RC:-0}"
"""

TRAILERS = "Co-Authored-By: Test <t@example.com>\nClaude-Session: x"


def sh(cwd, *args, env=None, check=True):
    p = subprocess.run(list(args), cwd=cwd, env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, text=True)
    if check and p.returncode != 0:
        raise AssertionError("%s failed: %s%s" % (args, p.stdout, p.stderr))
    return p


class RepoCase(unittest.TestCase):
    """A project repo ``proj`` with a bare ``origin``, pushed."""

    version = "0.2.0"

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="release-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        home = os.path.join(self.tmp, "home")
        pmhome = os.path.join(home, "pmhome")
        os.makedirs(pmhome)
        self.check_log = os.path.join(self.tmp, "check.log")
        self.env = dict(os.environ, HOME=home, PM_HOME=pmhome,
                        PM_DB=os.path.join(pmhome, "pm.db"),
                        GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="T", GIT_AUTHOR_EMAIL="t@example.com",
                        GIT_COMMITTER_NAME="T",
                        GIT_COMMITTER_EMAIL="t@example.com",
                        RELEASE_CHECK_CMD="./check.sh",
                        RELEASE_TRAILERS=TRAILERS, CHECK_LOG=self.check_log)
        for k in ("FAKE_CHECK_RC", "GIT_DIR", "GIT_WORK_TREE",
                  "GIT_INDEX_FILE"):
            self.env.pop(k, None)
        self.bare = os.path.join(self.tmp, "origin.git")
        self.repo = os.path.join(self.tmp, "proj")
        self.git(self.tmp, "init", "-q", "--bare", "-b", "main", self.bare)
        os.makedirs(self.repo)
        self.make_files()
        self.git(self.repo, "init", "-q", "-b", "main")
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-q", "-m", "start")
        self.git(self.repo, "remote", "add", "origin", self.bare)
        self.git(self.repo, "push", "-q", "-u", "origin", "main")

    def make_files(self):
        self.write("pmtool/__init__.py", '__version__ = "%s"\n' % self.version)
        self.write("plugin.json", json.dumps(
            {"name": "x", "version": self.version, "pm": ">=0.1.0"},
            indent=2) + "\n")
        self.write("CHANGELOG.md", CHANGELOG)
        self.write("changes/README.md", "# Changelog fragments\n")
        self.write("changes/alpha.md", "- Alpha: a new thing.\n")
        self.write("changes/beta.md", "section: Fixed\n- Beta: a fix.\n"
                   "  Continued.\n")
        self.write("check.sh", CHECK_SH)
        os.chmod(os.path.join(self.repo, "check.sh"), 0o755)

    # -- helpers

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, rel):
        with open(os.path.join(self.repo, rel), encoding="utf-8") as f:
            return f.read()

    def git(self, cwd, *args, check=True):
        return sh(cwd, "git", *args, env=self.env, check=check)

    def out(self, *args, cwd=None):
        return self.git(cwd or self.repo, *args).stdout.strip()

    def commit_all(self, msg="change"):
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-q", "-m", msg)
        self.git(self.repo, "push", "-q", "origin", "main")

    def release(self, *args, env=None):
        e = dict(self.env, **(env or {}))
        return sh(self.repo, sys.executable, SCRIPT, *args, "--repo",
                  self.repo, "--date", "2026-11-29", env=e, check=False)

    def other_clone(self):
        path = os.path.join(self.tmp, "other")
        self.git(self.tmp, "clone", "-q", self.bare, path)
        return path

    def snapshot(self):
        """Everything a release could change: files, HEAD, index state,
        tags here and on origin, origin's main."""
        files = {}
        for d, dirs, names in os.walk(self.repo):
            dirs[:] = [x for x in dirs if x != ".git"]
            for n in names:
                p = os.path.join(d, n)
                with open(p, "rb") as f:
                    files[os.path.relpath(p, self.repo)] = \
                        hashlib.sha256(f.read()).hexdigest()
        return {"files": files, "head": self.out("rev-parse", "HEAD"),
                "tree": self.out("rev-parse", "HEAD^{tree}"),
                "status": self.out("status", "--porcelain", "--ignored"),
                "tags": self.out("tag", "-l"),
                "origin_tags": self.out("tag", "-l", cwd=self.bare),
                "origin_main": self.out("rev-parse", "main", cwd=self.bare)}

    def check_runs(self):
        try:
            with open(self.check_log) as f:
                return len(f.read().split())
        except OSError:
            return 0

    def assertRefused(self, res, words):
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        err = res.stderr.strip()
        self.assertTrue(err.startswith("release: "), err)
        self.assertIn(words, err)
        self.assertNotIn("Traceback", err)


class ReleaseTest(RepoCase):
    def test_release_end_to_end(self):
        res = self.release("0.3.0")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("released v0.3.0", res.stdout)
        self.assertIn("pushed main and v0.3.0 to origin", res.stdout)
        self.assertIn("origin is not on GitHub", res.stdout)
        # Version bumped everywhere it lives.
        self.assertEqual(release.read_versions(self.repo),
                         {"pmtool/__init__.py": "0.3.0",
                          "plugin.json": "0.3.0"})
        self.assertIn('"pm": ">=0.1.0"', self.read("plugin.json"))
        # The changelog section, in order, and a fresh [Unreleased].
        log = self.read("CHANGELOG.md")
        self.assertIn("## [Unreleased]\n\nIn progress; nothing here is "
                      "promised for a particular release.\n\n"
                      "## [0.3.0] - 2026-11-29\n\n"
                      "3 changes: 2 added, 1 fixed.\n\n### Added\n\n"
                      "- An entry written by hand.\n- Alpha: a new thing.\n\n"
                      "### Fixed\n\n- Beta: a fix.\n  Continued.\n\n"
                      "## [0.2.0] - 2026-11-26", log)
        # Fragments gone, the README stays.
        self.assertEqual(sorted(os.listdir(os.path.join(self.repo,
                                                        "changes"))),
                         ["README.md"])
        # The commit, with the trailers from the environment.
        self.assertEqual(self.out("log", "-1", "--format=%s"),
                         "Release v0.3.0")
        body = self.out("log", "-1", "--format=%b")
        self.assertIn("Co-Authored-By: Test <t@example.com>", body)
        self.assertIn("Claude-Session: x", body)
        self.assertEqual(self.out("status", "--porcelain"), "")
        # An annotated tag on it whose message is the section.
        self.assertEqual(self.out("cat-file", "-t", "v0.3.0"), "tag")
        self.assertEqual(self.out("rev-parse", "v0.3.0^{commit}"),
                         self.out("rev-parse", "HEAD"))
        msg = self.out("for-each-ref", "--format=%(contents)",
                       "refs/tags/v0.3.0")
        self.assertTrue(msg.startswith("## [0.3.0] - 2026-11-29\n"), msg)
        self.assertIn("### Fixed\n\n- Beta: a fix.", msg)
        # Both pushed.
        self.assertEqual(self.out("rev-parse", "main", cwd=self.bare),
                         self.out("rev-parse", "HEAD"))
        self.assertEqual(self.out("rev-parse", "v0.3.0", cwd=self.bare),
                         self.out("rev-parse", "v0.3.0"))
        # The changelog check passes, and a new fragment starts the next
        # unreleased set.
        changes = os.path.join(self.repo, "changes")
        self.assertEqual(changelog.check(changes), [])
        self.write("changes/gamma.md", "- Gamma: after the release.\n")
        _, frags, sections = release.pending(self.repo)
        self.assertEqual(frags, ["gamma.md"])
        self.assertEqual(sections, [("Added",
                                     [["- Gamma: after the release."]])])
        text = changelog.merged(self.read("CHANGELOG.md"),
                                changelog.load(changes))
        un = text.split("## [Unreleased]", 1)[1].split("## [0.3.0]", 1)[0]
        self.assertIn("Gamma", un)
        self.assertNotIn("Alpha", un)

    def test_second_run_refuses_tag_exists(self):
        self.assertEqual(self.release("0.3.0").returncode, 0)
        self.write("changes/gamma.md", "- Gamma.\n")
        self.commit_all()
        before = self.snapshot()
        self.assertRefused(self.release("0.3.0"), "")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.out("log", "--format=%s").count("Release"), 1)

    def test_minor_flag(self):
        res = self.release("--minor", "--no-push")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.out("tag", "-l"), "v0.3.0")

    def test_no_push(self):
        before = self.snapshot()
        res = self.release("0.3.0", "--no-push")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("not pushed (--no-push)", res.stdout)
        cmd = ("git push --atomic origin refs/heads/main:refs/heads/main "
               "refs/tags/v0.3.0:refs/tags/v0.3.0")
        self.assertIn(cmd, res.stdout)
        self.assertEqual(self.out("tag", "-l"), "v0.3.0")
        self.assertEqual(self.out("log", "-1", "--format=%s"),
                         "Release v0.3.0")
        # Origin is untouched until the printed command runs.
        self.assertEqual(self.out("rev-parse", "main", cwd=self.bare),
                         before["origin_main"])
        self.assertEqual(self.out("tag", "-l", cwd=self.bare), "")
        self.git(self.repo, *cmd.split()[1:])
        self.assertEqual(self.out("tag", "-l", cwd=self.bare), "v0.3.0")
        # And a second run refuses: the tag exists.
        self.assertRefused(self.release("0.3.0"), "already exists")

    def test_dry_run_changes_nothing(self):
        before = self.snapshot()
        res = self.release("0.3.0", "--dry-run")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.snapshot(), before)
        o = res.stdout
        self.assertIn("dry run: nothing was changed", o)
        self.assertIn('-__version__ = "0.2.0"', o)
        self.assertIn('+__version__ = "0.3.0"', o)
        self.assertIn('-  "version": "0.2.0",', o)
        self.assertIn("2 fragment(s)", o)
        self.assertIn("## [0.3.0] - 2026-11-29", o)
        self.assertIn("### Fixed", o)
        self.assertIn("tag: v0.3.0 (annotated", o)
        self.assertIn("Release v0.3.0", o)
        self.assertIn("git push --atomic origin refs/heads/main:refs/heads/"
                      "main refs/tags/v0.3.0:refs/tags/v0.3.0", o)

    def test_rejected_push_leaves_no_commit_or_tag(self):
        hook = os.path.join(self.bare, "hooks", "pre-receive")
        with open(hook, "w") as f:
            f.write("#!/bin/sh\necho 'origin moved' >&2\nexit 1\n")
        os.chmod(hook, 0o755)
        before = self.snapshot()
        res = self.release("0.3.0")
        self.assertEqual(res.returncode, 1)
        self.assertIn("removed again", res.stderr)
        self.assertIn("run the release again", res.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.out("tag", "-l"), "")
        self.assertEqual(self.out("tag", "-l", cwd=self.bare), "")
        os.remove(hook)
        # Nothing is left half done: the same release now goes through.
        res = self.release("0.3.0")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.out("tag", "-l", cwd=self.bare), "v0.3.0")

    def test_failed_commit_undoes_the_writes(self):
        hook = os.path.join(self.repo, ".git", "hooks", "pre-commit")
        with open(hook, "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        os.chmod(hook, 0o755)
        before = self.snapshot()
        res = self.release("0.3.0")
        self.assertEqual(res.returncode, 1)
        self.assertIn("release: git commit", res.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_changelog_collect_version_cli(self):
        script = os.path.join(ROOT, "scripts", "changelog.py")
        res = sh(self.repo, sys.executable, script, "collect", "--version",
                 "0.3.0", "--date", "2026-11-30", "--changes",
                 os.path.join(self.repo, "changes"), "--changelog",
                 os.path.join(self.repo, "CHANGELOG.md"), env=self.env)
        self.assertIn("collected", res.stdout)
        log = self.read("CHANGELOG.md")
        self.assertIn("## [0.3.0] - 2026-11-30\n\n3 changes", log)
        self.assertLess(log.index("### Added"), log.index("### Fixed"))
        self.assertEqual(os.listdir(os.path.join(self.repo, "changes")),
                         ["README.md"])

    def test_github_url(self):
        for url in ("https://github.com/o/r.git", "git@github.com:o/r.git",
                    "ssh://git@github.com/o/r", "https://github.com/o/r"):
            self.assertEqual(release.github_url(url, "v1.0.0"),
                             "https://github.com/o/r/tree/v1.0.0", url)
        self.assertIsNone(release.github_url("/tmp/x.git", "v1.0.0"))


class RefusalTest(RepoCase):
    """Each refusal: exit 1, one plain sentence, nothing changed."""

    def refuse(self, words, *args, env=None):
        before = self.snapshot()
        res = self.release(*(args or ("0.3.0",)), env=env)
        self.assertRefused(res, words)
        self.assertEqual(len(res.stderr.strip().splitlines()), 1, res.stderr)
        after = self.snapshot()
        self.assertEqual(after, before)
        return res

    def test_not_on_base(self):
        self.git(self.repo, "checkout", "-q", "-b", "other")
        self.refuse("not on the base branch main")

    def test_dirty(self):
        self.write("CHANGELOG.md", CHANGELOG + "\n")
        self.refuse("uncommitted or untracked")

    def test_untracked(self):
        self.write("changes/new.md", "- New.\n")
        self.refuse("uncommitted or untracked")

    def test_behind(self):
        other = self.other_clone()
        with open(os.path.join(other, "x.txt"), "w") as f:
            f.write("x\n")
        self.git(other, "add", "x.txt")
        self.git(other, "commit", "-q", "-m", "x")
        self.git(other, "push", "-q", "origin", "main")
        self.refuse("behind origin/main")

    def test_diverged(self):
        other = self.other_clone()
        with open(os.path.join(other, "x.txt"), "w") as f:
            f.write("x\n")
        self.git(other, "add", "x.txt")
        self.git(other, "commit", "-q", "-m", "x")
        self.git(other, "push", "-q", "origin", "main")
        self.write("y.txt", "y\n")
        self.git(self.repo, "add", "y.txt")
        self.git(self.repo, "commit", "-q", "-m", "y")
        self.refuse("diverged")

    def test_ahead_is_fine(self):
        self.write("y.txt", "y\n")
        self.git(self.repo, "add", "y.txt")
        self.git(self.repo, "commit", "-q", "-m", "y")
        res = self.release("0.3.0", "--dry-run")
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_bad_version(self):
        for v in ("0.3", "v0.3.0", "0.3.0-rc1", "01.2.3"):
            self.refuse("not a version of the form X.Y.Z", v)

    def test_not_higher(self):
        self.refuse("not higher than the current version 0.2.0", "0.2.0")
        self.refuse("not higher", "0.1.9")

    def test_tag_exists_locally(self):
        self.git(self.repo, "tag", "v0.3.0")
        self.refuse("already exists here")

    def test_tag_exists_on_origin(self):
        other = self.other_clone()
        self.git(other, "tag", "v0.3.0")
        self.git(other, "push", "-q", "origin", "v0.3.0")
        self.refuse("already exists on origin")

    def test_no_origin(self):
        self.git(self.repo, "remote", "remove", "origin")
        self.refuse("no origin remote")

    def test_empty_release(self):
        os.remove(os.path.join(self.repo, "changes", "alpha.md"))
        os.remove(os.path.join(self.repo, "changes", "beta.md"))
        self.write("CHANGELOG.md", CHANGELOG.replace(
            "- An entry written by hand.\n\n", ""))
        self.commit_all()
        self.refuse("nothing to release")

    def test_changelog_check_fails(self):
        self.write("changes/bad.md", "not a bullet\n")
        self.commit_all()
        self.refuse("changelog check fails")

    def test_versions_disagree(self):
        self.write("plugin.json", self.read("plugin.json").replace(
            '"0.2.0"', '"0.2.1"'))
        self.commit_all()
        self.refuse("make them agree")

    def test_check_fails(self):
        res = self.release("0.3.0", env={"FAKE_CHECK_RC": "3"})
        self.assertRefused(res, "./check.sh failed on this commit (exit 3)")
        self.assertEqual(self.check_runs(), 1)
        self.assertEqual(self.out("tag", "-l"), "")
        # A failed check is not recorded as a pass.
        self.release("0.3.0", "--dry-run", env={"FAKE_CHECK_RC": "3"})
        self.assertEqual(self.check_runs(), 2)

    def test_merge_running(self):
        with mock.patch.dict(os.environ, {k: self.env[k] for k in
                                          ("HOME", "PM_HOME", "PM_DB")}):
            from pmtool import merge_train
            with merge_train.merge_lock("proj", ["main"]):
                self.refuse("A `pm merge` into main is running")
                self.refuse("A `pm merge` into main is running",
                            "0.3.0", "--dry-run")
        self.assertEqual(self.check_runs(), 0)

    def test_skip_check_needs_reason(self):
        self.refuse("needs a reason", "0.3.0", "--skip-check", " ")


class CheckEvidenceTest(RepoCase):
    """How the script knows the check passed on this tree."""

    def test_runs_check_once_then_remembers(self):
        res = self.release("0.3.0", "--dry-run")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("check: passed just now", res.stdout)
        self.assertEqual(self.check_runs(), 1)
        res = self.release("0.3.0", "--no-push")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.check_runs(), 1)   # same tree: not again
        rec = os.path.join(self.tmp, "home", "pmhome", "release-checks.json")
        self.assertTrue(os.path.isfile(rec))

    def test_merge_event_on_same_tree(self):
        head = self.out("rev-parse", "HEAD")
        with mock.patch.dict(os.environ, {k: self.env[k] for k in
                                          ("HOME", "PM_HOME", "PM_DB")}):
            from pmtool import db
            conn = db.connect()
            db.upsert_project(conn, "proj", test_cmd="./check.sh")
            db.log_event(conn, "proj", "merge", None, {
                "branch": "pm/x", "base": "main", "merge_sha": head,
                "tests": {"returncode": 0, "seconds": 1}})
            conn.close()
        res = self.release("0.3.0", "--dry-run")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("check: passed in `pm merge` of %s" % head[:7],
                      res.stdout)
        self.assertEqual(self.check_runs(), 0)

    def test_failed_merge_tests_do_not_count(self):
        head = self.out("rev-parse", "HEAD")
        with mock.patch.dict(os.environ, {k: self.env[k] for k in
                                          ("HOME", "PM_HOME", "PM_DB")}):
            from pmtool import db
            conn = db.connect()
            db.upsert_project(conn, "proj", test_cmd="./check.sh")
            db.log_event(conn, "proj", "merge", None, {
                "base": "main", "merge_sha": head, "tests": None})
            conn.close()
        self.release("0.3.0", "--dry-run")
        self.assertEqual(self.check_runs(), 1)

    def test_skip_check_reason_in_commit(self):
        res = self.release("0.3.0", "--no-push", "--skip-check",
                           "the last merge ran it")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.check_runs(), 0)
        self.assertIn("Released without running ./check.sh: the last merge "
                      "ran it", self.out("log", "-1", "--format=%b"))


class SuggestTest(RepoCase):
    def suggest(self):
        res = self.release("--suggest")
        return res.returncode, res.stdout.splitlines()

    def test_minor(self):
        rc, lines = self.suggest()
        self.assertEqual(rc, 0)
        self.assertEqual(lines[0], "0.3.0")
        self.assertIn("minor: 2 added, 1 fixed since 0.2.0", lines[1])

    def test_patch(self):
        os.remove(os.path.join(self.repo, "changes", "alpha.md"))
        self.write("changes/gamma.md", "section: Security\n- Gamma.\n")
        self.write("CHANGELOG.md", CHANGELOG.replace(
            "- An entry written by hand.\n\n", ""))
        rc, lines = self.suggest()
        self.assertEqual(lines[0], "0.2.1")
        self.assertTrue(lines[1].startswith("patch: "), lines)

    def test_breaking_before_1_0_is_minor(self):
        self.write("changes/gamma.md", "section: Breaking\n- Gamma.\n")
        rc, lines = self.suggest()
        self.assertEqual(lines[0], "0.3.0")
        self.assertIn("Breaking before 1.0: a minor", lines[1])
        new, section = changelog.release(release.pending(self.repo)[0],
                                         "0.3.0", "2026-11-29")
        self.assertLess(section.index("### Breaking"),
                        section.index("### Added"))

    def test_nothing_pending(self):
        os.remove(os.path.join(self.repo, "changes", "alpha.md"))
        os.remove(os.path.join(self.repo, "changes", "beta.md"))
        self.write("CHANGELOG.md", CHANGELOG.replace(
            "- An entry written by hand.\n\n", ""))
        rc, lines = self.suggest()
        self.assertEqual(rc, 1)
        self.assertIn("nothing to release", lines[0])


class SkillVersionLineTest(RepoCase):
    """The skill's "written for pm X.Y.Z" line is a version file: a release
    bumps it with the others, and a skill that names another version than
    pmtool is refused like any disagreement (kb-starter-entry-on-setup)."""

    SKILL = ("---\nname: pm\n---\n\n# Project manager\n\nThis text is "
             "written for pm %s. When `pm --version` prints a newer version "
             "than that, re-read the skill.\n")

    def make_files(self):
        super().make_files()
        self.write("skills/pm/SKILL.md", self.SKILL % self.version)

    def test_release_bumps_the_skill_line(self):
        res = self.release("0.3.0")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(release.read_versions(self.repo),
                         {"pmtool/__init__.py": "0.3.0",
                          "plugin.json": "0.3.0",
                          "skills/pm/SKILL.md": "0.3.0"})
        self.assertIn("This text is written for pm 0.3.0. When `pm "
                      "--version`", self.read("skills/pm/SKILL.md"))
        self.assertIn("skills/pm/SKILL.md", self.out(
            "show", "--name-only", "--format=", "HEAD"))

    def test_skill_line_disagreeing_is_refused(self):
        self.write("skills/pm/SKILL.md", self.SKILL % "0.1.9")
        self.commit_all()
        before = self.out("rev-parse", "HEAD")
        self.assertRefused(self.release("0.3.0"), "make them agree")
        self.assertEqual(self.out("rev-parse", "HEAD"), before)


class BreakingAfterOneTest(RepoCase):
    version = "1.2.3"

    def test_breaking_is_major(self):
        self.write("changes/gamma.md", "section: Breaking\n- Gamma.\n")
        res = self.release("--suggest")
        self.assertEqual(res.stdout.splitlines()[0], "2.0.0")


class RealTreeTest(unittest.TestCase):
    """Rules about the real checkout (read only)."""

    def tracked(self):
        res = sh(ROOT, "git", "ls-files", "-co", "--exclude-standard", "-z")
        return [p for p in res.stdout.split("\0")
                if p and os.path.isfile(os.path.join(ROOT, p))]

    def test_version_only_where_the_script_bumps_it(self):
        current = release.read_versions(ROOT)["pmtool/__init__.py"]
        bumped = {rel for rel, _ in release.VERSION_FILES}
        # History and compatibility ranges keep old numbers on purpose.
        allowed_files = {"CHANGELOG.md", "tests/test_release.py"}
        allowed_line = re.compile(
            r"[<>=!]=?\s*" + re.escape(current) +   # a version range
            r"|pm_version=\"|in_range\(\"|this is pm ")
        word = re.compile(r"(?<![\d.])" + re.escape(current) + r"(?![\d])")
        stray = []
        for rel in self.tracked():
            if rel in bumped or rel in allowed_files \
                    or rel.startswith("changes/"):
                continue
            try:
                with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                    lines = f.read().splitlines()
            except (UnicodeDecodeError, OSError):
                continue
            for n, ln in enumerate(lines, 1):
                if word.search(ln) and not allowed_line.search(ln):
                    stray.append("%s:%d: %s" % (rel, n, ln.strip()[:100]))
        self.assertEqual(stray, [], "the version %s appears where "
                         "scripts/release.py does not bump it: add the file "
                         "to VERSION_FILES or stop naming the version there"
                         % current)
        for rel in bumped:
            self.assertEqual(release.read_versions(ROOT)[rel], current, rel)

    def test_no_test_reads_a_fragment_directly(self):
        # A release removes changes/<slug>.md: a test reading its own
        # fragment would fail on the release commit. changelog.entry()
        # falls back to CHANGELOG.md.
        rx = re.compile(r"[\"']changes[\"']\s*,\s*[\"'][a-z0-9-]+\.md|"
                        r"[\"']changes/[a-z0-9-]+\.md[\"']\s*\)")
        bad = []
        for rel in self.tracked():
            if rel.startswith("tests/") and rel.endswith(".py") \
                    and not rel.startswith("tests/qa/") \
                    and rel != "tests/test_release.py":
                with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                    text = f.read()
                for m in rx.finditer(text):
                    bad.append("%s:%d" % (rel, text.count("\n", 0,
                                                          m.start()) + 1))
        self.assertEqual(bad, [], "use changelog.entry(SLUG) instead")

    def test_entry_falls_back_to_changelog(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        os.makedirs(os.path.join(tmp, "changes"))
        with open(os.path.join(tmp, "CHANGELOG.md"), "w") as f:
            f.write("## [0.3.0] - x\n\n- Released thing.\n")
        self.assertIn("Released thing", changelog.entry("gone", root=tmp))
        with open(os.path.join(tmp, "changes", "here.md"), "w") as f:
            f.write("- Pending thing.\n")
        self.assertEqual(changelog.entry("here", root=tmp),
                         "- Pending thing.\n")

    def test_full_tree_release_no_push(self):
        """The real files, copied into a temp repo: 0.3.0 --no-push."""
        tmp = tempfile.mkdtemp(prefix="release-full-")
        self.addCleanup(shutil.rmtree, tmp, True)
        home = os.path.join(tmp, "home")
        os.makedirs(os.path.join(home, "pmhome"))
        env = dict(os.environ, HOME=home, PM_HOME=os.path.join(home, "pmhome"),
                   PM_DB=os.path.join(home, "pmhome", "pm.db"),
                   GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="T",
                   GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="T",
                   GIT_COMMITTER_EMAIL="t@example.com")
        for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
                  "RELEASE_CHECK_CMD", "RELEASE_TRAILERS"):
            env.pop(k, None)
        repo, bare = os.path.join(tmp, "copy"), os.path.join(tmp, "o.git")
        for rel in self.tracked():
            dst = os.path.join(repo, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, rel), dst)

        def g(*a, cwd=repo):
            return sh(cwd, "git", *a, env=env).stdout.strip()
        # Right after a real release the tree has nothing pending, and the
        # script (rightly) refuses an empty release: give the copy one entry.
        pending = [n for n in os.listdir(os.path.join(repo, "changes"))
                   if n.endswith(".md") and n != "README.md"]
        if not pending:
            with open(os.path.join(repo, "changes", "release-copy.md"), "w",
                      encoding="utf-8") as f:
                f.write("- An entry so that the copied tree has something "
                        "to release.\n")
        g("init", "-q", "--bare", "-b", "main", bare, cwd=tmp)
        g("init", "-q", "-b", "main")
        g("add", "-A")
        g("commit", "-q", "-m", "copy")
        g("remote", "add", "origin", bare)
        g("push", "-q", "-u", "origin", "main")
        current = release.read_versions(repo)["pmtool/__init__.py"]
        nxt = release.vstr(release.bump(release.parse_version(current),
                                        "minor"))
        res = sh(repo, sys.executable, os.path.join(repo, "scripts",
                                                    "release.py"),
                 nxt, "--no-push", "--skip-check", "test copy", env=env,
                 check=False)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(set(release.read_versions(repo).values()), {nxt})
        with open(os.path.join(repo, "CHANGELOG.md"), encoding="utf-8") as f:
            self.assertRegex(f.read(), r"\n## \[%s\] - \d{4}-\d\d-\d\d\n"
                             % re.escape(nxt))
        self.assertEqual(os.listdir(os.path.join(repo, "changes")),
                         ["README.md"])
        self.assertEqual(g("tag", "-l"), "v" + nxt)
        self.assertEqual(g("status", "--porcelain"), "")
        self.assertEqual(g("tag", "-l", cwd=bare), "")
        ver = sh(repo, sys.executable, "bin/pm", "--version", env=env)
        self.assertEqual(ver.stdout.strip(), "pm " + nxt)
        for script in (["scripts/changelog.py", "check"],
                       ["scripts/reference.py", "--check"]):
            p = sh(repo, sys.executable, *script, env=env, check=False)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
