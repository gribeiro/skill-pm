import os
import subprocess
import tempfile
import unittest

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
        proc = subprocess.run(["bash", os.path.join(ROOT, "install.sh"), *args],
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
                               *args], env=env, text=True,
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
        proc = self.run_install(home, "--uninstall")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(sorted(self.recorded().splitlines()), sorted(
            "rm -f " + t for t in links))
        for line in self.recorded().splitlines():
            self.assertTrue(line.split()[-1].startswith(self.tmp), line)


if __name__ == "__main__":
    unittest.main()
