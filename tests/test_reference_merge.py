"""Two branches that each add a route, a command, a doc and a changelog
entry, the way CONTRIBUTING.md says, merge with plain ``git merge`` in
either order: no conflict (README_AGENTS.md and the CLI index included), the
same files in both orders, and the checks pass on the result.

And ``pm merge`` regenerates derived files in the merge commit (project
pref ``merge.regenerate``), so the base branch's README_AGENTS.md is
current without anyone rewriting it.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

from tests.test_cli import commit, git
from tests.test_merge_train import TrainTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GIT = shutil.which("git")


def feature_files(name):
    """The new files one feature adds (path -> text): nothing else. Both
    features use the same sort keys: file names break the ties."""
    return {
        "pmtool/routes/%s.py" % name: textwrap.dedent('''\
            """``/api/%(n)s/<project>``: the %(n)s demo feature."""
            from pmtool.routes import route


            @route("GET", "%(n)s/<project>", doc="the %(n)s demo")
            def get_%(n)s(req):
                return {"feature": "%(n)s"}
            ''') % {"n": name},
        "pmtool/%s_cli.py" % name: textwrap.dedent('''\
            """``pm %(n)s``: the %(n)s demo command."""
            from pmtool import cli


            def cmd_%(n)s(ctx, args):
                return {"ok": True}, "%(n)s"


            def register(sub):
                cli.add_command(sub, "%(n)s", cmd_%(n)s, "%(n)s demo")
            ''') % {"n": name},
        "docs/%s.md" % name: "# %s\n\nWhat the %s demo decided.\n" % (name, name),
        "changes/%s.md" % name: "- The %s demo feature.\n" % name,
        "reference/%s.md" % name: textwrap.dedent("""\
            ## runs-and-stats.commands

            225 | `pm %(n)s` | the %(n)s demo command |

            ## json-api.routes

            15 | `GET /api/%(n)s/<project>` | `{feature}`: the %(n)s demo |

            ## docs.list

            15 - `docs/%(n)s.md`: what the %(n)s demo decided.
            """) % {"n": name},
    }


@unittest.skipUnless(GIT, "git is not installed")
class PlainGitMerge(unittest.TestCase):
    def git(self, *args):
        res = subprocess.run([GIT, "-C", self.repo] + list(args),
                             capture_output=True, text=True, timeout=120,
                             env=self.env)
        return res.returncode, res.stdout + res.stderr

    def ok(self, *args):
        rc, out = self.git(*args)
        self.assertEqual(rc, 0, "git %s: %s" % (" ".join(args), out))
        return out

    def run_py(self, *args, timeout=300):
        return subprocess.run([sys.executable] + list(args), cwd=self.repo,
                              capture_output=True, text=True, timeout=timeout,
                              env=self.env)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(tmp.name, "repo")
        shutil.copytree(ROOT, self.repo, ignore=shutil.ignore_patterns(
            ".git", "__pycache__", "*.pyc", ".DS_Store"))
        home = os.path.join(tmp.name, "home")
        os.makedirs(home)
        self.env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t",
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        HOME=home, PM_HOME=os.path.join(home, "pmhome"),
                        PM_DB=os.path.join(home, "pm.db"))
        self.env.pop("PM_CHECK_RUNNING", None)
        self.ok("init", "-q", "-b", "main")
        self.ok("add", "-A")
        self.ok("commit", "-qm", "base")
        self.base = self.ok("rev-parse", "HEAD").strip()
        for name in ("alpha", "beta"):
            self.ok("checkout", "-q", "-b", "pm/" + name, "main")
            for rel, text in feature_files(name).items():
                path = os.path.join(self.repo, *rel.split("/"))
                self.assertFalse(os.path.exists(path), rel)  # new files only
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
            self.ok("add", "-A")
            self.ok("commit", "-qm", "add " + name)
            self.ok("checkout", "-q", "main")

    def merge(self, first, second):
        self.ok("checkout", "-q", "main")
        self.ok("reset", "-q", "--hard", self.base)
        for b in (first, second):
            rc, out = self.git("merge", "--no-edit", "pm/" + b)
            self.assertEqual(rc, 0, "merging pm/%s: %s" % (b, out))
            self.assertNotIn("CONFLICT", out)
        self.assertEqual(self.ok("status", "--porcelain"), "")
        return self.ok("rev-parse", "HEAD^{tree}").strip()

    def test_both_orders_merge_cleanly_to_the_same_files_and_pass(self):
        ab = self.merge("alpha", "beta")
        ba = self.merge("beta", "alpha")
        self.assertEqual(ab, ba)
        # Neither branch touched README_AGENTS.md: it is behind, not wrong.
        self.assertEqual(self.ok("diff", "--name-only", self.base, "HEAD",
                                 "--", "README_AGENTS.md"), "")
        self.assertFalse(os.path.exists(os.path.join(self.repo, "pmtool",
                                                     "cli_index.json")))
        res = self.run_py("scripts/reference.py", "--check")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("behind", res.stdout)
        res = self.run_py("scripts/changelog.py", "check")
        self.assertEqual(res.returncode, 0, res.stderr)
        # The tests that need every route, command and doc named, the CLI
        # index and the reference itself, on the merged tree.
        res = self.run_py("-m", "unittest", "tests.test_readme",
                          "tests.test_readme_api", "tests.test_cli_index",
                          "tests.test_reference", "tests.test_routes")
        self.assertEqual(res.returncode, 0, res.stderr[-3000:])
        out = self.run_py("-m", "pmtool", "beta").stdout.strip()
        self.assertEqual(out, "beta")

        # Regenerating gives one file whatever the merge order.
        res = self.run_py("scripts/reference.py", "--write")
        self.assertEqual(res.returncode, 0, res.stderr)
        with open(os.path.join(self.repo, "README_AGENTS.md"),
                  encoding="utf-8") as f:
            text = f.read()
        res = self.run_py("scripts/reference.py", "--check", "--strict")
        self.assertEqual(res.returncode, 0, res.stderr)
        rows = [l for l in text.splitlines() if "/api/alpha" in l
                or "/api/beta" in l]
        self.assertEqual(len(rows), 2)
        self.assertIn("alpha", rows[0])     # key tie: alpha.md before beta.md
        # The region is its entries by key, then file name.
        listed = self.run_py("scripts/reference.py", "--list",
                             "runs-and-stats.commands").stdout.splitlines()
        keys = [float(l.split()[0]) for l in listed]
        self.assertEqual(keys, sorted(keys))
        names = [l.split()[1] for l in listed]
        i = names.index("alpha.md")
        self.assertEqual(names[i + 1], "beta.md")
        region = text.split("runs-and-stats.commands", 1)[1].split("\n\n")[0]
        cmds = [l for l in region.splitlines() if l.startswith("| `pm")]
        self.assertEqual(len(cmds), len(listed))
        self.assertTrue(cmds[i].startswith("| `pm alpha` |"))
        self.assertTrue(cmds[i + 1].startswith("| `pm beta` |"))
        self.ok("checkout", "-q", "--", "README_AGENTS.md")
        self.merge("alpha", "beta")
        self.run_py("scripts/reference.py", "--write")
        with open(os.path.join(self.repo, "README_AGENTS.md"),
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), text)

    def test_the_old_way_conflicts(self):
        # The control: rows written into README_AGENTS.md itself, next to
        # the same row on both branches, as before reference/.
        path = os.path.join(self.repo, "README_AGENTS.md")
        for name in ("old1", "old2"):
            self.ok("checkout", "-q", "-b", name, self.base)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            row = "| `GET /api/projects/<name>` | one project |\n"
            self.assertIn(row, text)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text.replace(row, row + "| `GET /api/%s` | x |\n"
                                     % name))
            self.ok("commit", "-qam", name)
        self.ok("checkout", "-q", "old1")
        rc, out = self.git("merge", "--no-edit", "old2")
        self.assertNotEqual(rc, 0)
        self.assertIn("CONFLICT (content): Merge conflict in README_AGENTS.md",
                      out)
        self.git("merge", "--abort")


# Regenerates ALL.txt from parts/ (the README_AGENTS.md / reference/ case,
# without this repo's code), and fails while a part says "fail".
REGEN = ("if grep -q fail parts/*.txt; then echo cannot; exit 3; fi; "
         "cat parts/*.txt > ALL.txt")


class PmMergeRegenerates(TrainTestCase):
    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.repo, "parts"))
        commit(self.repo, "parts/base.txt", "base\n")
        commit(self.repo, "ALL.txt", "base\n")
        self.ok(*self.G, "prefs", "set", "merge.regenerate", REGEN)

    def all_txt(self, ref="main"):
        return git(self.repo, "show", "%s:ALL.txt" % ref)

    def test_a_single_merge_regenerates_in_the_merge_commit(self):
        self.task("a", files={"parts/a.txt": "a\n"})
        before = self.main()
        data = self.merge("a")
        self.assertEqual(data["regenerated"]["files"], ["ALL.txt"])
        self.assertEqual(self.all_txt(), "a\nbase")
        # One merge commit, both parents, ALL.txt in it.
        parents = git(self.repo, "rev-list", "--parents", "-n", "1",
                      "main").split()
        self.assertEqual(len(parents), 3)
        self.assertEqual(parents[1], before)
        self.assertIn("ALL.txt", git(self.repo, "show", "--format=",
                                     "--name-only", "-m", "--first-parent",
                                     "main"))

    def test_text_output_says_so(self):
        self.task("t", files={"parts/t.txt": "t\n"})
        code, out, err = self.run_pm(*self.G, "merge", "t")
        self.assertEqual(code, 0, out + err)
        self.assertIn("regenerated ALL.txt (merge.regenerate)", out)

    def test_a_batch_regenerates_after_each_merge(self):
        self.task("b", files={"parts/b.txt": "b\n"})
        self.task("c", files={"parts/c.txt": "c\n"})
        data = self.merge("b", "c")
        self.assertEqual([m["slug"] for m in data["merged"]], ["b", "c"])
        self.assertEqual(self.all_txt(), "b\nbase\nc")
        self.assertEqual(sorted(g["key"] for g in data["regenerated"]),
                         ["b", "c"])
        for m in data["merged"]:
            self.assertIn("ALL.txt", git(self.repo, "show", "--format=",
                                         "--name-only", "--first-parent",
                                         "-m", m["sha"]))

    def test_a_failing_command_leaves_the_merge_as_git_made_it(self):
        self.task("f", files={"parts/f.txt": "fail\n"})
        data = self.merge("f")
        self.assertEqual(data["regenerated"]["returncode"], 3)
        self.assertEqual(self.all_txt(), "base")     # untouched
        self.assertEqual(git(self.repo, "show", "main:parts/f.txt"), "fail")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_without_the_pref_nothing_runs(self):
        self.ok(*self.G, "prefs", "unset", "merge.regenerate")
        self.task("n", files={"parts/n.txt": "n\n"})
        data = self.merge("n")
        self.assertNotIn("regenerated", data)   # the JSON as before
        self.assertEqual(self.all_txt(), "base")


if __name__ == "__main__":
    unittest.main()
