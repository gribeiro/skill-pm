import os
import shutil
import subprocess
import tempfile
import unittest

from pmtool import plugin_trust
from tests.install_flags import FORCE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _InstallCase(unittest.TestCase):
    """Runs install.sh with HOME pointed at a temp dir."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = os.path.realpath(self._tmp.name)

    def install(self, path=None, *args, rc=0):
        env = {"HOME": self.home,
               "PATH": path or "/usr/bin:/bin:/usr/sbin:/sbin"}
        proc = subprocess.run(["bash", os.path.join(ROOT, "install.sh"), *args,
                               *FORCE],
                              env=env, text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
        self.assertEqual(proc.returncode, rc, proc.stderr)
        return proc.stdout

    def links(self):
        skill = os.path.join(self.home, ".claude", "skills", "pm")
        agy = os.path.join(self.home, ".gemini", "config", "plugins",
                           "skillpm")
        pm = os.path.join(self.home, ".local", "bin", "pm")
        return skill, agy, pm


class InstallTest(_InstallCase):
    def test_creates_links_and_is_idempotent(self):
        out = self.install()
        skill, agy, pm = self.links()
        self.assertTrue(os.path.islink(skill))
        self.assertTrue(os.path.islink(agy))
        self.assertTrue(os.path.islink(pm))
        self.assertEqual(os.path.realpath(skill),
                         os.path.realpath(os.path.join(ROOT, "skills", "pm")))
        self.assertEqual(os.path.realpath(agy), os.path.realpath(ROOT))
        self.assertEqual(os.path.realpath(pm),
                         os.path.realpath(os.path.join(ROOT, "bin", "pm")))
        self.assertIn("not on your PATH", out)
        out2 = self.install()
        self.assertNotIn("Moved", out2)
        self.assertEqual(sorted(os.listdir(os.path.dirname(pm))), ["pm"])
        self.assertEqual(sorted(os.listdir(os.path.dirname(skill))), ["pm"])
        self.assertEqual(sorted(os.listdir(os.path.dirname(agy))),
                         ["skillpm"])
        self.assertTrue(os.path.islink(skill) and os.path.islink(agy)
                        and os.path.islink(pm))
        # No PATH hint when ~/.local/bin is on PATH.
        out3 = self.install(os.path.join(self.home, ".local", "bin")
                            + ":/usr/bin:/bin")
        self.assertNotIn("not on your PATH", out3)

    def test_host_selection_flags(self):
        skill, agy, pm = self.links()
        self.install(None, "--antigravity")
        self.assertFalse(os.path.exists(skill))
        self.assertTrue(os.path.islink(agy))
        self.assertTrue(os.path.islink(pm))
        os.unlink(agy)
        self.install(None, "--claude")
        self.assertTrue(os.path.islink(skill))
        self.assertFalse(os.path.exists(agy))
        self.assertTrue(os.path.islink(pm))
        self.install(None, "--bogus", rc=2)

    def test_codex_skill_install(self):
        skill, agy, pm = self.links()
        codex = os.path.join(self.home, ".agents", "skills", "pm")
        self.install(None, "--claude")
        self.assertFalse(os.path.lexists(codex))
        os.unlink(skill)
        self.install(None, "--codex")
        self.assertFalse(os.path.lexists(skill))
        self.assertFalse(os.path.lexists(agy))
        self.assertTrue(os.path.islink(pm))
        self.assertEqual(os.path.realpath(codex), os.path.join(ROOT, "skills", "pm"))
        os.unlink(codex)
        self.install()
        self.assertTrue(os.path.islink(codex))

    def test_installed_pm_runs(self):
        self.install()
        _, _, pm = self.links()
        env = {"HOME": self.home, "PATH": "/usr/bin:/bin",
               "PM_DB": os.path.join(self.home, "t.db")}
        proc = subprocess.run([pm, "-p", "x", "status"], env=env, text=True,
                              cwd=self.home, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.home, "t.db")))

    def test_backs_up_existing_files(self):
        skill, agy, pm = self.links()
        os.makedirs(skill)
        with open(os.path.join(skill, "SKILL.md"), "w") as f:
            f.write("old skill\n")
        os.makedirs(agy)
        with open(os.path.join(agy, "plugin.json"), "w") as f:
            f.write("{}\n")
        os.makedirs(os.path.dirname(pm))
        with open(pm, "w") as f:
            f.write("old pm\n")
        out = self.install()
        self.assertEqual(out.count("Moved existing"), 3)
        self.assertTrue(os.path.islink(skill) and os.path.islink(agy)
                        and os.path.islink(pm))
        bdir = os.path.dirname(pm)
        backups = [n for n in os.listdir(bdir) if n.startswith("pm.bak.")]
        self.assertEqual(len(backups), 1)
        with open(os.path.join(bdir, backups[0])) as f:
            self.assertEqual(f.read(), "old pm\n")
        sbackups = [n for n in os.listdir(os.path.dirname(skill))
                    if n.startswith("pm.bak.")]
        self.assertEqual(len(sbackups), 1)
        abackups = [n for n in os.listdir(os.path.dirname(agy))
                    if n.startswith("skillpm.bak.")]
        self.assertEqual(len(abackups), 1)


class OneInstallTest(_InstallCase):
    """The one install under ~/.skillpm and the thin host links."""

    def test_hosts_link_to_the_one_install(self):
        self.install()
        app = os.path.join(self.home, ".skillpm", "app")
        self.assertEqual(os.readlink(app), os.path.realpath(ROOT))
        skill, agy, pm = self.links()
        self.assertEqual(os.readlink(skill), os.path.join(app, "skills", "pm"))
        self.assertEqual(os.readlink(agy), app)
        self.assertEqual(os.readlink(pm), os.path.join(app, "bin", "pm"))
        self.assertEqual(os.readlink(os.path.join(
            self.home, ".agents", "skills", "pm")),
            os.path.join(app, "skills", "pm"))

    def test_upgrades_the_old_links(self):
        """The links the old install.sh made (straight into the checkout)
        are replaced, without a backup (they are links)."""
        skill, agy, pm = self.links()
        for target, src in ((skill, os.path.join(ROOT, "skills", "pm")),
                            (agy, ROOT), (pm, os.path.join(ROOT, "bin", "pm"))):
            os.makedirs(os.path.dirname(target), exist_ok=True)
            os.symlink(src, target)
        out = self.install()
        self.assertNotIn("Moved", out)
        self.assertIn(".skillpm/app", os.readlink(skill))

    def test_uninstall_removes_only_its_links(self):
        self.install()
        skill, agy, pm = self.links()
        codex = os.path.join(self.home, ".agents", "skills", "pm")
        os.unlink(codex)
        os.symlink("/somewhere/else", codex)  # not ours
        data = os.path.join(self.home, ".skillpm", "pm.db")
        with open(data, "w") as f:
            f.write("data")
        out = self.install(None, "--uninstall", "--claude")
        self.assertFalse(os.path.lexists(skill))
        self.assertTrue(os.path.islink(agy) and os.path.islink(pm))
        out = self.install(None, "--uninstall")
        self.assertIn("Left %s" % codex, out)
        for p in (agy, pm, os.path.join(self.home, ".skillpm", "app")):
            self.assertFalse(os.path.lexists(p), p)
        self.assertTrue(os.path.islink(codex))
        with open(data) as f:
            self.assertEqual(f.read(), "data")
        self.install(None, "--uninstall")  # again: nothing to do

    def test_notes_unmoved_data(self):
        os.makedirs(os.path.join(self.home, ".claude", "pm"))
        open(os.path.join(self.home, ".claude", "pm", "pm.db"), "w").close()
        self.assertIn("still in ~/.claude/pm", self.install())
        # Moved on to ~/.servicepm, not to ~/.skillpm yet: that is named.
        open(os.path.join(self.home, ".claude", "pm", "moved.json"),
             "w").close()
        os.makedirs(os.path.join(self.home, ".servicepm"))
        open(os.path.join(self.home, ".servicepm", "pm.db"), "w").close()
        out = self.install()
        self.assertIn("still in ~/.servicepm", out)
        self.assertIn("to move it to ~/.skillpm", out)
        open(os.path.join(self.home, ".servicepm", "moved.json"),
             "w").close()
        open(os.path.join(self.home, ".skillpm", "migrated.json"),
             "w").close()
        self.assertNotIn("pm home migrate", self.install())


class UpgradeFromServicePMTest(_InstallCase):
    """An install from before the rename: ~/.servicepm/app, host links
    through it and the Antigravity folder plugins/servicepm."""

    def old_install(self, target=ROOT):
        old_app = os.path.join(self.home, ".servicepm", "app")
        os.makedirs(os.path.dirname(old_app), exist_ok=True)
        os.symlink(target, old_app)
        skill, _, pm = self.links()
        codex = os.path.join(self.home, ".agents", "skills", "pm")
        old_agy = os.path.join(self.home, ".gemini", "config", "plugins",
                               "servicepm")
        for t, src in ((skill, old_app + "/skills/pm"),
                       (codex, old_app + "/skills/pm"),
                       (old_agy, old_app), (pm, old_app + "/bin/pm")):
            os.makedirs(os.path.dirname(t), exist_ok=True)
            os.symlink(src, t)
        return old_app, old_agy, codex

    def test_reinstall_moves_every_link_to_the_skillpm_app(self):
        old_app, old_agy, codex = self.old_install()
        out = self.install()
        app = os.path.join(self.home, ".skillpm", "app")
        skill, agy, pm = self.links()
        self.assertEqual(os.readlink(app), os.path.realpath(ROOT))
        for t, want in ((skill, app + "/skills/pm"),
                        (codex, app + "/skills/pm"), (agy, app),
                        (pm, app + "/bin/pm")):
            self.assertEqual(os.readlink(t), want, t)
        # The old Antigravity folder is gone (no plugin loaded twice), and
        # nothing dangles; the old app link stays, at the same checkout.
        self.assertFalse(os.path.lexists(old_agy))
        self.assertIn("Removed %s" % old_agy, out)
        self.assertEqual(os.listdir(os.path.dirname(agy)), ["skillpm"])
        self.assertEqual(os.readlink(old_app), os.path.realpath(ROOT))
        for t in (skill, codex, agy, pm, old_app):
            self.assertTrue(os.path.exists(t), t)  # resolves: not dangling

    def test_reinstall_from_another_checkout_repoints_the_old_link(self):
        other = os.path.join(self.home, "other-checkout")
        os.makedirs(other)
        old_app, _, _ = self.old_install(other)
        out = self.install()
        self.assertEqual(os.readlink(old_app), os.path.realpath(ROOT))
        self.assertIn("kept for older pm versions", out)

    def test_a_foreign_old_antigravity_folder_is_left(self):
        old_agy = os.path.join(self.home, ".gemini", "config", "plugins",
                               "servicepm")
        os.makedirs(old_agy)
        out = self.install()
        self.assertTrue(os.path.isdir(old_agy))
        self.assertIn("not a link this script made", out)

    def test_uninstall_removes_the_old_links_too(self):
        old_app, old_agy, codex = self.old_install()
        data = os.path.join(self.home, ".servicepm", "pm.db")
        with open(data, "w") as f:
            f.write("data")
        # Uninstall straight from the old install (never re-installed).
        out = self.install(None, "--uninstall")
        skill, agy, pm = self.links()
        for t in (skill, codex, old_agy, pm, old_app):
            self.assertFalse(os.path.lexists(t), t)
        self.assertIn("Removed %s" % old_app, out)
        # Re-installed, then uninstalled: nothing of either is left.
        self.old_install()
        self.install()
        self.install(None, "--uninstall")
        for t in (skill, codex, old_agy, agy, pm, old_app,
                  os.path.join(self.home, ".skillpm", "app")):
            self.assertFalse(os.path.lexists(t), t)
        with open(data) as f:
            self.assertEqual(f.read(), "data")


class InstallHomeTest(unittest.TestCase):
    """install.sh refuses a HOME that would make it link outside a home
    directory (unset, empty, "/", relative, not a directory). PATH starts
    with stub mkdir/ln/mv that only record their arguments, so even a
    broken guard writes nothing outside the temp dir."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        self.stubs = os.path.join(self.tmp, "stubs")
        self.calls = os.path.join(self.tmp, "calls")
        os.makedirs(self.stubs)
        for cmd in ("mkdir", "ln", "mv"):
            path = os.path.join(self.stubs, cmd)
            with open(path, "w") as f:
                f.write('#!/bin/sh\necho "%s $*" >> "%s"\n' % (cmd, self.calls))
            os.chmod(path, 0o755)

    def run_install(self, home, *args):
        env = {"PATH": self.stubs + ":/usr/bin:/bin:/usr/sbin:/sbin"}
        if home is not None:
            env["HOME"] = home
        return subprocess.run(["bash", os.path.join(ROOT, "install.sh"),
                               *args, *FORCE], env=env, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def recorded(self):
        if not os.path.exists(self.calls):
            return ""
        with open(self.calls) as f:
            return f.read()

    def test_refuses_bad_home(self):
        not_dir = os.path.join(self.tmp, "file")
        with open(not_dir, "w") as f:
            f.write("x")
        cases = [(None, "HOME is not set"), ("", "HOME is not set"),
                 ("/", "HOME is /"), ("//", "HOME is /"),
                 (not_dir, "is not a directory"),
                 (os.path.join(self.tmp, "missing"), "is not a directory")]
        for home, msg in cases:
            with self.subTest(home=home):
                if os.path.exists(self.calls):
                    os.unlink(self.calls)
                proc = self.run_install(home)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertIn(msg, proc.stderr)
                self.assertNotIn("Linked", proc.stdout)
                self.assertEqual(self.recorded(), "")

    def test_refuses_relative_home(self):
        """A relative HOME (an existing folder under the cwd) is refused
        before any write: each link's relative text would resolve from the
        link's own folder, so every host link dangled
        (qa-bug-install-relative-home-dangling-links)."""
        os.makedirs(os.path.join(self.tmp, "home"))
        rm = os.path.join(self.stubs, "rm")
        with open(rm, "w") as f:
            f.write('#!/bin/sh\necho "rm $*" >> "%s"\n' % self.calls)
        os.chmod(rm, 0o755)
        env = {"PATH": self.stubs + ":/usr/bin:/bin:/usr/sbin:/sbin"}
        for home in ("home", "./home", "home/../home", "~/home"):
            for args in ((), ("--claude",), ("--uninstall",)):
                with self.subTest(home=home, args=args):
                    proc = subprocess.run(
                        ["bash", os.path.join(ROOT, "install.sh"), *args],
                        env=dict(env, HOME=home), cwd=self.tmp, text=True,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    self.assertEqual(proc.returncode, 2, proc.stdout)
                    self.assertIn("is a relative path", proc.stderr)
                    self.assertEqual(proc.stdout, "")
                    self.assertEqual(self.recorded(), "")
        self.assertEqual(os.listdir(os.path.join(self.tmp, "home")), [])

    def test_help_works_without_home(self):
        for home in (None, ""):
            proc = self.run_install(home, "--help")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("Usage: ./install.sh", proc.stdout)

    def test_temp_home_still_links(self):
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        proc = self.run_install(home, "--claude")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rec = self.recorded()
        self.assertIn("ln -sfn %s %s/.skillpm/app"
                      % (os.path.realpath(ROOT), home), rec)
        self.assertIn("ln -sfn %s/.skillpm/app/skills/pm %s/.claude/skills/pm"
                      % (home, home), rec)

    def test_each_flag_with_stubs(self):
        """Every flag's commands, recorded by the stubs: each host gets a
        link to the one install, nothing outside the temp HOME."""
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        app = home + "/.skillpm/app"
        hosts = {
            "--claude": "ln -sfn %s/skills/pm %s/.claude/skills/pm" % (app, home),
            "--codex": "ln -sfn %s/skills/pm %s/.agents/skills/pm" % (app, home),
            "--antigravity": "ln -sfn %s %s/.gemini/config/plugins/skillpm"
                             % (app, home),
        }
        common = ["ln -sfn %s %s" % (os.path.realpath(ROOT), app),
                  "ln -sfn %s/bin/pm %s/.local/bin/pm" % (app, home)]
        for flag in [None] + sorted(hosts):
            with self.subTest(flag=flag):
                if os.path.exists(self.calls):
                    os.unlink(self.calls)
                proc = self.run_install(home, *([flag] if flag else []))
                self.assertEqual(proc.returncode, 0, proc.stderr)
                lns = [ln for ln in self.recorded().splitlines()
                       if ln.startswith("ln ")]
                want = common[:1] + ([hosts[flag]] if flag else
                                     [hosts[k] for k in ("--codex", "--claude",
                                                         "--antigravity")]) \
                    + common[1:]
                self.assertEqual(lns, want)
                for line in self.recorded().splitlines():
                    for word in line.split()[1:]:
                        if word.startswith("/"):
                            self.assertTrue(word.startswith(self.tmp)
                                            or word.startswith(
                                                os.path.realpath(ROOT)), line)
        if os.path.exists(self.calls):
            os.unlink(self.calls)
        rm = os.path.join(self.stubs, "rm")
        with open(rm, "w") as f:
            f.write('#!/bin/sh\necho "rm $*" >> "%s"\n' % self.calls)
        os.chmod(rm, 0o755)
        os.makedirs(home + "/.claude/skills")
        os.symlink(app + "/skills/pm", home + "/.claude/skills/pm")
        os.makedirs(home + "/.agents/skills")
        os.symlink("/somewhere/else", home + "/.agents/skills/pm")
        proc = self.run_install(home, "--uninstall")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.recorded().strip(),
                         "rm -f %s/.claude/skills/pm" % home)
        self.assertIn("Left %s/.agents/skills/pm" % home, proc.stdout)

    def test_upgrade_and_uninstall_with_stubs(self):
        """From an install before the rename (real links into
        ~/.servicepm/app, the Antigravity folder plugins/servicepm), with
        stub mkdir/ln/mv/rm: what install.sh and --uninstall would run, all
        inside the temp HOME."""
        home = os.path.join(self.tmp, "home")
        old_app = home + "/.servicepm/app"
        other = os.path.join(self.tmp, "other-checkout")
        os.makedirs(other)
        links = {old_app: other,
                 home + "/.claude/skills/pm": old_app + "/skills/pm",
                 home + "/.agents/skills/pm": old_app + "/skills/pm",
                 home + "/.gemini/config/plugins/servicepm": old_app,
                 home + "/.local/bin/pm": old_app + "/bin/pm"}
        for t, src in links.items():
            os.makedirs(os.path.dirname(t), exist_ok=True)
            os.symlink(src, t)
        rm = os.path.join(self.stubs, "rm")
        with open(rm, "w") as f:
            f.write('#!/bin/sh\necho "rm $*" >> "%s"\n' % self.calls)
        os.chmod(rm, 0o755)
        root = os.path.realpath(ROOT)
        app = home + "/.skillpm/app"
        proc = self.run_install(home)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Moving the install %s from %s to %s" % (
            old_app, other, root), proc.stdout)
        rec = [ln for ln in self.recorded().splitlines()
               if ln.startswith(("ln ", "rm ", "mv "))]
        self.assertEqual(rec, [
            "ln -sfn %s %s" % (root, app),
            "ln -sfn %s %s" % (root, old_app),
            "ln -sfn %s/skills/pm %s/.agents/skills/pm" % (app, home),
            "ln -sfn %s/skills/pm %s/.claude/skills/pm" % (app, home),
            "ln -sfn %s %s/.gemini/config/plugins/skillpm" % (app, home),
            "rm -f %s/.gemini/config/plugins/servicepm" % home,
            "ln -sfn %s/bin/pm %s/.local/bin/pm" % (app, home)])
        os.unlink(self.calls)
        # The stubs changed nothing: ~/.servicepm/app still points at the
        # other checkout, so --uninstall from this one removes none of its
        # links and says why for each.
        proc = self.run_install(home, "--uninstall")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.recorded(), "")
        for t in links:
            self.assertIn("Left %s (" % t, proc.stdout)
        self.assertIn("run ./install.sh --uninstall in %s" % other,
                      proc.stdout)
        # Pointed at this checkout (what the real ln would have done), they
        # are all removed.
        os.unlink(old_app)
        os.symlink(root, old_app)
        proc = self.run_install(home, "--uninstall")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(sorted(self.recorded().splitlines()), sorted(
            "rm -f " + t for t in links))
        for line in self.recorded().splitlines():
            self.assertTrue(line.split()[-1].startswith(self.tmp), line)


class WorktreeAndAgentInstallTest(unittest.TestCase):
    """install.sh never moves the one install to a worktree's unmerged
    code, never lets an agent move or remove it, and --uninstall removes
    only links that point at the checkout it runs from
    (install-from-worktree-moves-install). A throwaway repository holding a
    copy of install.sh is the main clone, a second one another full clone,
    and ``git worktree add`` of the first the worktree; HOME is a temp
    folder and mkdir, ln, mv and rm are stubs that only record their
    arguments, so a broken check changes nothing anywhere."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.stubs = os.path.join(self.tmp, "stubs")
        self.calls = os.path.join(self.tmp, "calls")
        os.makedirs(self.stubs)
        for cmd in ("mkdir", "ln", "mv", "rm"):
            path = os.path.join(self.stubs, cmd)
            with open(path, "w") as f:
                f.write('#!/bin/sh\necho "%s $*" >> "%s"\n' % (cmd, self.calls))
            os.chmod(path, 0o755)
        git = shutil.which("git")
        self.path = os.pathsep.join(dict.fromkeys(
            [self.stubs, os.path.dirname(git), "/usr/bin", "/bin",
             "/usr/sbin", "/sbin"]))
        self.genv = {"PATH": "/usr/bin:/bin:" + os.path.dirname(git),
                     "HOME": self.home, "GIT_CONFIG_NOSYSTEM": "1",
                     "GIT_CONFIG_GLOBAL": os.devnull,
                     "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@x",
                     "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@x"}
        self.main = self.clone("main")
        self.other = self.clone("other")
        self.wt = os.path.join(self.tmp, "wt")
        self.git(self.main, "worktree", "add", "-q", self.wt, "-b", "pm/x")
        self.app = os.path.join(self.home, ".skillpm", "app")
        self.old_app = os.path.join(self.home, ".servicepm", "app")

    def git(self, cwd, *args):
        subprocess.run(["git", *args], cwd=cwd, env=self.genv, check=True,
                       stdin=subprocess.DEVNULL, capture_output=True)

    def clone(self, name):
        repo = os.path.join(self.tmp, name)
        os.makedirs(repo)
        shutil.copy2(os.path.join(ROOT, "install.sh"), repo)
        self.git(repo, "init", "-q", "-b", "main")
        self.git(repo, "add", "install.sh")
        self.git(repo, "commit", "-q", "-m", "init")
        return repo

    def run_from(self, checkout, *args, env=None):
        if os.path.exists(self.calls):
            os.unlink(self.calls)
        e = {"PATH": self.path, "HOME": self.home}
        e.update(env or {})
        return subprocess.run(["bash", os.path.join(checkout, "install.sh"),
                               *args], env=e, text=True, cwd=self.tmp,
                              stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def recorded(self):
        if not os.path.exists(self.calls):
            return []
        with open(self.calls) as f:
            return f.read().splitlines()

    def link(self, target, src):
        os.makedirs(os.path.dirname(target), exist_ok=True)
        os.symlink(src, target)

    def assertRefused(self, proc, *words):
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertTrue(proc.stderr.startswith("install.sh: refused: "),
                        proc.stderr)
        self.assertTrue(proc.stderr.rstrip().endswith("Nothing was changed."),
                        proc.stderr)
        for w in words:
            self.assertIn(w, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertEqual(self.recorded(), [])

    # -- a linked worktree

    def test_from_a_worktree_refused_unless_force(self):
        self.link(self.app, self.main)
        for args in ((), ("--claude",)):
            with self.subTest(args=args):
                p = self.run_from(self.wt, *args)
                self.assertRefused(
                    p, "%s is a linked git worktree of %s, and installing "
                    "from it would make its unmerged code the installed app "
                    "(%s). Run ./install.sh in %s instead, or ./install.sh "
                    "--force here if you mean to install this worktree."
                    % (self.wt, self.main, self.app, self.main))
        self.assertEqual(os.readlink(self.app), self.main)
        # --force, by a person: it moves the install, saying so first.
        p = self.run_from(self.wt, "--force")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("Moving the install %s from %s to %s" % (
            self.app, self.main, self.wt), p.stdout)
        self.assertIn("ln -sfn %s %s" % (self.wt, self.app), self.recorded())

    def test_a_full_clone_is_not_a_worktree(self):
        p = self.run_from(self.main)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("ln -sfn %s %s" % (self.main, self.app), self.recorded())

    def test_uninstall_from_a_worktree_removes_only_its_own_links(self):
        self.link(self.app, self.main)
        self.link(os.path.join(self.home, ".claude", "skills", "pm"),
                  self.app + "/skills/pm")
        p = self.run_from(self.wt, "--uninstall")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.recorded(), [])
        self.assertIn("Left %s (it points at %s, not at this checkout; run "
                      "./install.sh --uninstall in %s to remove it)"
                      % (self.app, self.main, self.main), p.stdout)

    # -- an agent

    def test_agent_markers_are_pms(self):
        """install.sh's list of agent markers is plugin_trust's, in the
        same order (one place each, kept equal here)."""
        with open(os.path.join(ROOT, "install.sh")) as f:
            line = [x for x in f.read().splitlines()
                    if x.startswith("AGENT_ENVS=")]
        self.assertEqual(len(line), 1, line)
        names = tuple(line[0].split("=", 1)[1].strip('"').split())
        self.assertEqual(names, plugin_trust.AGENT_ENVS)

    def test_agent_may_not_move_the_install_even_with_force(self):
        self.link(self.app, self.other)
        for name in plugin_trust.AGENT_ENVS:
            for args in ((), ("--force",), ("--claude", "--force")):
                with self.subTest(marker=name, args=args):
                    p = self.run_from(self.main, *args, env={name: "1"})
                    self.assertRefused(
                        p, "an agent is running this (%s is set), and it "
                        "would move the install %s from %s to %s"
                        % (name, self.app, self.other, self.main),
                        "Only the user moves the install: ask them to run "
                        "./install.sh in %s themselves, at a terminal."
                        % self.main)
                    if "--force" in args:
                        self.assertIn("(--force does not change this for "
                                      "an agent)", p.stderr)
        # The same for the link from before the rename.
        os.unlink(self.app)
        self.link(self.old_app, self.other)
        p = self.run_from(self.main, env={"CLAUDECODE": "1"})
        self.assertRefused(p, "would move the install %s" % self.old_app)
        # A dangling app link counts as another install.
        os.unlink(self.old_app)
        self.link(self.app, os.path.join(self.tmp, "gone"))
        p = self.run_from(self.main, env={"CLAUDECODE": "1"})
        self.assertRefused(p, "(which does not exist)")

    def test_agent_from_a_worktree_refused_even_with_force(self):
        for args in ((), ("--force",)):
            with self.subTest(args=args):
                p = self.run_from(self.wt, *args, env={"PM_AGENT": "1"})
                self.assertRefused(
                    p, "an agent is running this (PM_AGENT is set) from %s, "
                    "a linked git worktree of %s" % (self.wt, self.main),
                    "Merge the work, then ask the user to run ./install.sh "
                    "in %s." % self.main)
        self.assertFalse(os.path.lexists(self.app))

    def test_agent_may_not_uninstall(self):
        self.link(self.app, self.main)
        for args in (("--uninstall",), ("--uninstall", "--force"),
                     ("--uninstall", "--claude")):
            with self.subTest(args=args):
                p = self.run_from(self.main, *args,
                                  env={"CODEX_THREAD_ID": "t"})
                self.assertRefused(
                    p, "an agent is running this (CODEX_THREAD_ID is set), "
                    "and removing the install's links is yours to do",
                    "Run ./install.sh --uninstall yourself, at a terminal, in "
                    "the checkout the install points at.")

    def test_agent_may_install_first_or_again_from_the_install(self):
        """The README's setup prompt has an agent run ./install.sh: a
        first install, or again from the checkout the install points at,
        changes no install, so it runs."""
        p = self.run_from(self.main, env={"CLAUDECODE": "1"})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("ln -sfn %s %s" % (self.main, self.app), self.recorded())
        self.link(self.app, self.main)
        p = self.run_from(self.main, "--claude", env={"CLAUDECODE": "1"})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("Moving", p.stdout)

    # -- a person moving the install between full clones

    def test_person_moves_the_install_and_is_told_first(self):
        self.link(self.app, self.other)
        p = self.run_from(self.main)
        self.assertEqual(p.returncode, 0, p.stderr)
        lines = p.stdout.splitlines()
        self.assertEqual(lines[0], "Moving the install %s from %s to %s (to "
                         "move it back, run ./install.sh in %s)."
                         % (self.app, self.other, self.main, self.other))
        self.assertEqual(self.recorded()[:2], [
            "mkdir -p %s" % os.path.dirname(self.app),
            "ln -sfn %s %s" % (self.main, self.app)])

    # -- --uninstall from another checkout

    def test_uninstall_from_another_checkout_leaves_the_install(self):
        """QA's case: --uninstall run from a checkout that is not the
        install removes nothing of it, and says which links it left and
        why; data is never touched."""
        hosts = {os.path.join(self.home, ".claude", "skills", "pm"):
                 self.app + "/skills/pm",
                 os.path.join(self.home, ".agents", "skills", "pm"):
                 self.app + "/skills/pm",
                 os.path.join(self.home, ".gemini", "config", "plugins",
                              "skillpm"): self.app,
                 os.path.join(self.home, ".local", "bin", "pm"):
                 self.app + "/bin/pm"}
        self.link(self.app, self.main)
        self.link(self.old_app, self.main)
        for t, src in hosts.items():
            self.link(t, src)
        p = self.run_from(self.other, "--uninstall")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.recorded(), [])
        for t in hosts:
            self.assertIn("Left %s (it goes through %s, which points at %s, "
                          "not at this checkout)" % (t, self.app, self.main),
                          p.stdout)
        for a in (self.app, self.old_app):
            self.assertIn("Left %s (it points at %s, not at this checkout; "
                          "run ./install.sh --uninstall in %s to remove it)"
                          % (a, self.main, self.main), p.stdout)
        self.assertIn("Your data is left as it is", p.stdout)
        # From the checkout the install points at: every link goes.
        p = self.run_from(self.main, "--uninstall")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(sorted(self.recorded()), sorted(
            "rm -f " + t for t in list(hosts) + [self.app, self.old_app]))

    def test_uninstall_leaves_a_dangling_app_link_with_how_to_remove_it(self):
        gone = os.path.join(self.tmp, "gone")
        self.link(self.app, gone)
        p = self.run_from(self.main, "--uninstall")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.recorded(), [])
        self.assertIn("Left %s (it points at %s, which does not exist; if "
                      "that checkout is gone, remove the link yourself: rm "
                      "%s)" % (self.app, gone, self.app), p.stdout)

    def test_help_names_force(self):
        p = self.run_from(self.main, "--help")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("[--force]", p.stdout)
        self.assertIn("only the ones that point at this", p.stdout)


if __name__ == "__main__":
    unittest.main()
