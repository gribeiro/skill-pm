"""README_AGENTS.md's generated regions (scripts/reference.py, reference/).

The command tables, the JSON API table and the shared lists are assembled
from per-feature fragments in a stated order; prose stays hand-written.
The real git merge of two branches is in tests/test_reference_merge.py.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import reference  # noqa: E402

SCRIPT = os.path.join(ROOT, "scripts", "reference.py")

AGENTS = textwrap.dedent("""\
    # Doc

    Prose before.

    {table}
    | command | does |
    |---|---|
    | `pm a` | first |
    | `pm c` | third |

    {notes}
    - note a
      - under a
    - note c
    Prose after.
    """)


def doc(table_digest=None, notes_digest=None):
    t = ["| `pm a` | first |", "| `pm c` | third |"]
    n = ["- note a", "  - under a", "- note c"]
    return AGENTS.format(
        table=reference.marker("x.commands", table_digest or reference.digest(t)),
        notes=reference.marker("x.notes", notes_digest or reference.digest(n)))


BASE_FRAGMENT = textwrap.dedent("""\
    ## x.commands

    10 | `pm a` | first |

    20 | `pm c` | third |

    ## x.notes

    10 - note a
      - under a

    20 - note c
    """)


class Repo:
    """A throwaway root with README_AGENTS.md and reference/."""

    def __init__(self, test, agents, fragments):
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        self.root = tmp.name
        os.makedirs(os.path.join(self.root, "reference"))
        self.write("README_AGENTS.md", agents)
        for name, text in fragments.items():
            self.write("reference/" + name, text)

    def write(self, rel, text):
        with open(os.path.join(self.root, rel), "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, rel="README_AGENTS.md"):
        with open(os.path.join(self.root, rel), encoding="utf-8") as f:
            return f.read()

    def run(self, *args):
        return subprocess.run([sys.executable, SCRIPT, "--root", self.root]
                              + list(args), capture_output=True, text=True,
                              timeout=60)


class Generate(unittest.TestCase):
    def test_current_file_is_unchanged(self):
        r = Repo(self, doc(), {"base.md": BASE_FRAGMENT})
        text, report = reference.generate(r.read(), reference.load_entries(r.root))
        self.assertEqual(text, doc())
        self.assertEqual(report, {"hand_edited": [], "behind": []})

    def test_entries_sort_by_key_then_file_never_by_merge_order(self):
        r = Repo(self, doc(), {
            "base.md": BASE_FRAGMENT,
            "zeta.md": "## x.commands\n\n15 | `pm b2` | z |\n",
            "alpha.md": "## x.commands\n\n15 | `pm b1` | a |\n\n"
                        "## x.notes\n\n15.5 - note b\n  - under b\n",
            "late.md": "## x.commands\n\n5 | `pm 0` | first of all |\n",
        })
        text = reference.agents_text(r.root)
        rows = [l for l in text.splitlines() if l.startswith("| `pm")]
        self.assertEqual(rows, ["| `pm 0` | first of all |", "| `pm a` | first |",
                                "| `pm b1` | a |", "| `pm b2` | z |",
                                "| `pm c` | third |"])
        self.assertIn("- note a\n  - under a\n- note b\n  - under b\n- note c\n"
                      "Prose after.", text)
        self.assertIn("Prose before.", text)

    def test_numbers_sort_as_numbers(self):
        r = Repo(self, doc(), {"base.md": BASE_FRAGMENT,
                               "n.md": "## x.commands\n\n9 | `pm 9` | |\n\n"
                                       "100 | `pm 100` | |\n"})
        rows = [l for l in reference.agents_text(r.root).splitlines()
                if l.startswith("| `pm")]
        self.assertEqual(rows[0], "| `pm 9` | |")
        self.assertEqual(rows[-1], "| `pm 100` | |")

    def test_behind_passes_the_check_with_a_note_and_write_catches_up(self):
        r = Repo(self, doc(), {"base.md": BASE_FRAGMENT,
                               "new.md": "## x.commands\n\n25 | `pm d` | new |\n"})
        res = r.run("--check")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("behind reference/ in x.commands", res.stdout)
        self.assertEqual(r.run("--check", "--strict").returncode, 1)
        self.assertEqual(r.run("--write").returncode, 0)
        self.assertIn("| `pm c` | third |\n| `pm d` | new |\n", r.read())
        res = r.run("--check", "--strict")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertNotIn("behind", res.stdout)

    def test_a_hand_edit_inside_a_region_fails(self):
        r = Repo(self, doc().replace("| `pm c` | third |", "| `pm c` | edited |"),
                 {"base.md": BASE_FRAGMENT})
        res = r.run("--check")
        self.assertEqual(res.returncode, 1)
        self.assertIn("edited by hand inside the generated region(s) x.commands",
                      res.stderr)
        self.assertEqual(r.run("--write").returncode, 1)   # never drops it silently
        self.assertEqual(r.run("--write", "--force").returncode, 0)
        self.assertIn("| `pm c` | third |", r.read())

    def test_prose_edits_are_free(self):
        r = Repo(self, doc().replace("Prose before.", "Prose, edited."),
                 {"base.md": BASE_FRAGMENT})
        self.assertEqual(r.run("--check", "--strict").returncode, 0)

    def test_problems(self):
        cases = {
            "## x.commands\n\n| `pm z` | no key |\n": "expected `## REGION`",
            "10 | `pm z` | |\n": "before any `## REGION`",
            "## nope\n\n10 - x\n": "no region nope",
            "## x.commands\n\n10 - a list item in a table\n": "is a table",
            "## x.notes\n\n10 | `pm z` | a row in a list |\n": "is a list",
            "## x.commands\n\n30 | `pm a` | first |\n": "the same line",
            "  - indented first\n": "no entry above it",
        }
        for text, want in cases.items():
            with self.subTest(want=want):
                r = Repo(self, doc(), {"base.md": BASE_FRAGMENT, "bad.md": text})
                res = r.run("--check")
                self.assertEqual(res.returncode, 1, res.stdout)
                self.assertIn(want, res.stderr)
        r = Repo(self, doc(), {"base.md": BASE_FRAGMENT, "Bad Name.md": "x"})
        self.assertIn("a fragment is <name>.md", r.run("--check").stderr)

    def test_a_marker_needs_a_table_or_list(self):
        r = Repo(self, "# D\n\n%s\nprose\n" % reference.marker("y.list", "0" * 8), {})
        self.assertIn("must be followed by a table", r.run("--check").stderr)

    def test_list_shows_regions_and_keys(self):
        r = Repo(self, doc(), {"base.md": BASE_FRAGMENT})
        out = r.run("--list").stdout
        self.assertIn("x.commands", out)
        self.assertIn("x.notes", out)
        out = r.run("--list", "x.commands").stdout.splitlines()
        self.assertEqual([l.split()[0] for l in out], ["10", "20"])


class TheRealReadme(unittest.TestCase):
    def test_the_check_passes(self):
        res = subprocess.run([sys.executable, SCRIPT, "--check"], cwd=ROOT,
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_regions_are_tables_and_lists_of_the_reference(self):
        text = reference.read_agents()
        regs = reference.regions(text.split("\n"))
        for name in ("json-api.routes", "docs.list", "development.list",
                     "runs-and-stats.commands", "runs-and-stats.notes"):
            self.assertIn(name, regs)
        self.assertGreater(len(reference.load_entries()), 300)


if __name__ == "__main__":
    unittest.main()
