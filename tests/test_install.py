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

    def install(self, path=None):
        env = {"HOME": self.home,
               "PATH": path or "/usr/bin:/bin:/usr/sbin:/sbin"}
        proc = subprocess.run(["bash", os.path.join(ROOT, "install.sh")],
                              env=env, text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def links(self):
        skill = os.path.join(self.home, ".claude", "skills", "pm")
        pm = os.path.join(self.home, ".local", "bin", "pm")
        return skill, pm

    def test_creates_links_and_is_idempotent(self):
        out = self.install()
        skill, pm = self.links()
        self.assertTrue(os.path.islink(skill))
        self.assertTrue(os.path.islink(pm))
        self.assertEqual(os.path.realpath(skill),
                         os.path.realpath(os.path.join(ROOT, "skills", "pm")))
        self.assertEqual(os.path.realpath(pm),
                         os.path.realpath(os.path.join(ROOT, "bin", "pm")))
        self.assertIn("not on your PATH", out)
        out2 = self.install()
        self.assertNotIn("Moved", out2)
        self.assertEqual(sorted(os.listdir(os.path.dirname(pm))), ["pm"])
        self.assertEqual(sorted(os.listdir(os.path.dirname(skill))), ["pm"])
        self.assertTrue(os.path.islink(skill) and os.path.islink(pm))
        # No PATH hint when ~/.local/bin is on PATH.
        out3 = self.install(os.path.join(self.home, ".local", "bin")
                            + ":/usr/bin:/bin")
        self.assertNotIn("not on your PATH", out3)

    def test_installed_pm_runs(self):
        self.install()
        _, pm = self.links()
        env = {"HOME": self.home, "PATH": "/usr/bin:/bin",
               "PM_DB": os.path.join(self.home, "t.db")}
        proc = subprocess.run([pm, "-p", "x", "status"], env=env, text=True,
                              cwd=self.home, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.home, "t.db")))

    def test_backs_up_existing_files(self):
        skill, pm = self.links()
        os.makedirs(skill)
        with open(os.path.join(skill, "SKILL.md"), "w") as f:
            f.write("old skill\n")
        os.makedirs(os.path.dirname(pm))
        with open(pm, "w") as f:
            f.write("old pm\n")
        out = self.install()
        self.assertEqual(out.count("Moved existing"), 2)
        self.assertTrue(os.path.islink(skill) and os.path.islink(pm))
        bdir = os.path.dirname(pm)
        backups = [n for n in os.listdir(bdir) if n.startswith("pm.bak.")]
        self.assertEqual(len(backups), 1)
        with open(os.path.join(bdir, backups[0])) as f:
            self.assertEqual(f.read(), "old pm\n")
        sbackups = [n for n in os.listdir(os.path.dirname(skill))
                    if n.startswith("pm.bak.")]
        self.assertEqual(len(sbackups), 1)


if __name__ == "__main__":
    unittest.main()
