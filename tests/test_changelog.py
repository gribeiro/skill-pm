"""Changelog fragments (changes/<slug>.md) and scripts/changelog.py."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import changelog  # noqa: E402

BASE = """# Changelog

## [Unreleased]

Intro.

- one
  continued

### Removed

- old thing

## [0.1.0] - 2026-01-01

- first
"""


class TestFragments(unittest.TestCase):
    def test_repo_fragments_are_valid(self):
        self.assertEqual(changelog.check(), [])

    def test_parse(self):
        self.assertEqual(changelog.parse("- a\n  b\n"), (None, ["- a", "  b"]))
        self.assertEqual(changelog.parse("section: Removed\n- x\n"),
                         ("Removed", ["- x"]))
        for bad in ("", "a line", "- a\n\n- b", "- a\nplain"):
            with self.subTest(text=bad):
                with self.assertRaises(ValueError):
                    changelog.parse(bad)

    def test_merge_places_bullets_in_their_lists(self):
        out = changelog.merged(BASE, [(None, ["- two"]),
                                      ("Removed", ["- gone"]),
                                      ("Fixed", ["- bug"])])
        self.assertIn("- one\n  continued\n- two\n\n### Removed", out)
        self.assertIn("- old thing\n- gone\n\n### Fixed\n\n- bug\n\n## [0.1.0]",
                      out)
        self.assertTrue(out.endswith("- first\n"))

    def test_collect_writes_and_removes(self):
        with tempfile.TemporaryDirectory() as tmp:
            changes = os.path.join(tmp, "changes")
            os.mkdir(changes)
            log = os.path.join(tmp, "CHANGELOG.md")
            with open(log, "w") as f:
                f.write(BASE)
            for name, text in (("b-two.md", "- b\n"), ("a-one.md", "- a\n"),
                               ("README.md", "not a fragment")):
                with open(os.path.join(changes, name), "w") as f:
                    f.write(text)
            script = os.path.join(ROOT, "scripts", "changelog.py")
            run = subprocess.run([sys.executable, script, "collect",
                                  "--changes", changes, "--changelog", log],
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            with open(log) as f:
                self.assertIn("  continued\n- a\n- b\n", f.read())
            self.assertEqual(os.listdir(changes), ["README.md"])
            with open(os.path.join(changes, "bad name.md"), "w") as f:
                f.write("- x\n")
            run = subprocess.run([sys.executable, script, "check",
                                  "--changes", changes], capture_output=True,
                                 text=True)
            self.assertEqual(run.returncode, 1)
            self.assertIn("bad name.md", run.stderr)


if __name__ == "__main__":
    unittest.main()
