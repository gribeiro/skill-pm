import os
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class InstallTest(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
