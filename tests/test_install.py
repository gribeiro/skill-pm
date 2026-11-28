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
                           "servicepm")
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
                         ["servicepm"])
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
                    if n.startswith("servicepm.bak.")]
        self.assertEqual(len(abackups), 1)


class OneInstallTest(_InstallCase):
    """The one install under ~/.servicepm and the thin host links."""

    def test_hosts_link_to_the_one_install(self):
        self.install()
        app = os.path.join(self.home, ".servicepm", "app")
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
        self.assertIn(".servicepm/app", os.readlink(skill))

    def test_uninstall_removes_only_its_links(self):
        self.install()
        skill, agy, pm = self.links()
        codex = os.path.join(self.home, ".agents", "skills", "pm")
        os.unlink(codex)
        os.symlink("/somewhere/else", codex)  # not ours
        data = os.path.join(self.home, ".servicepm", "pm.db")
        with open(data, "w") as f:
            f.write("data")
        out = self.install(None, "--uninstall", "--claude")
        self.assertFalse(os.path.lexists(skill))
        self.assertTrue(os.path.islink(agy) and os.path.islink(pm))
        out = self.install(None, "--uninstall")
        self.assertIn("Left %s" % codex, out)
        for p in (agy, pm, os.path.join(self.home, ".servicepm", "app")):
            self.assertFalse(os.path.lexists(p), p)
        self.assertTrue(os.path.islink(codex))
        with open(data) as f:
            self.assertEqual(f.read(), "data")
        self.install(None, "--uninstall")  # again: nothing to do

    def test_notes_unmoved_data(self):
        os.makedirs(os.path.join(self.home, ".claude", "pm"))
        open(os.path.join(self.home, ".claude", "pm", "pm.db"), "w").close()
        self.assertIn("pm home migrate", self.install())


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
        self.assertIn("ln -sfn %s %s/.servicepm/app"
                      % (os.path.realpath(ROOT), home), rec)
        self.assertIn("ln -sfn %s/.servicepm/app/skills/pm %s/.claude/skills/pm"
                      % (home, home), rec)

    def test_each_flag_with_stubs(self):
        """Every flag's commands, recorded by the stubs: each host gets a
        link to the one install, nothing outside the temp HOME."""
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        app = home + "/.servicepm/app"
        hosts = {
            "--claude": "ln -sfn %s/skills/pm %s/.claude/skills/pm" % (app, home),
            "--codex": "ln -sfn %s/skills/pm %s/.agents/skills/pm" % (app, home),
            "--antigravity": "ln -sfn %s %s/.gemini/config/plugins/servicepm"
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


if __name__ == "__main__":
    unittest.main()
