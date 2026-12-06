"""scripts/host_trial.sh and scripts/host_trial_report.py
(docs/hosts-checklist.md).

The script runs with HOME and TMPDIR in a temp folder and stub host CLIs
(``codex``, ``claude``, ``antigravity``, ``agy``) first on PATH that only
record a call, so a test fails if it ever starts a host. The refusal tests
also put stub ``mkdir``, ``ln``, ``mv``, ``git``, ``mktemp`` and ``rm``
first (knowledge base ``conv-test-installers-with-stubs``): a broken guard
records a call instead of writing anything. The report test plays a whole
Codex trial through the trial's own ``bin/pm`` (a PM session, two
sub-agents, a ``pm worker launch`` worker on a fake ``claude``, a request,
reviews, merges, the sprint's close, a second session), then fills the
checklist from it.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "host_trial.sh")
REPORT = os.path.join(ROOT, "scripts", "host_trial_report.py")
CHECKLIST = os.path.join(ROOT, "docs", "hosts-checklist.md")

sys.path.insert(0, os.path.join(ROOT, "scripts"))
import host_trial_report as report  # noqa: E402

HOST_CLIS = ("codex", "claude", "antigravity", "agy")
# Codex's model catalog as `codex debug models` prints it (the shape only,
# tests/test_codex_models.py): the first slug is the native sub-agent alias.
CATALOG = os.path.join(ROOT, "tests", "fixtures", "codex-debug-models.json")
FIRST_SLUG = "gpt-6.2-sol"
WRITERS = ("mkdir", "ln", "mv", "git", "mktemp", "rm")

FAKE_CLAUDE = r'''#!/bin/sh
# Fake `claude -p`: commits on task 1's branch.
[ "$1" = "-p" ] || exit 2
echo "# top words tests" > tests/test_case.py
git add tests/test_case.py
git commit -q -m "textkit: top words tests"
echo '{"type": "result", "subtype": "success"}'
'''


def _stub(path, record):
    with open(path, "w") as f:
        f.write('#!/bin/sh\necho "$(basename "$0") $*" >> "%s"\n' % record)
    os.chmod(path, 0o755)


def _codex_stub(path, record):
    """A stub ``codex`` that answers ``--version`` and ``debug models``
    (no session: not a host start) and records anything else."""
    with open(path, "w") as f:
        f.write('#!/bin/sh\n'
                '[ "$1" = "--version" ] && { echo "codex-cli 0.0.0-fake"; '
                'exit 0; }\n'
                '[ "$1 $2" = "debug models" ] && { cat "%s"; exit 0; }\n'
                'echo "$(basename "$0") $*" >> "%s"\n' % (CATALOG, record))
    os.chmod(path, 0o755)


def home_status_labels():
    """The labels ``pm home status`` prints for the data folder, the
    database, the install link and where pm runs from, read from
    ``pmtool.home_cli.status_text`` itself so a relabel fails the tests."""
    sys.path.insert(0, ROOT)
    from pmtool import home_cli
    marks = {"data": "/x-data-home", "database": "/x-data-home/x-db",
             "install": "/x-app-link", "runs_from": "/x-running-from"}
    text = home_cli.status_text({
        "db_bytes": 0, "db_exists": False, "home": marks["data"],
        "state": "override", "db": marks["database"], "why": "test",
        "history": None, "rollback_available": False, "migrated": None,
        "journal": None, "migration_available": False,
        "install": {"app": marks["install"], "app_target": "/x-target",
                    "hosts_via_old_app": None,
                    "running_from": marks["runs_from"]},
        "last_update": None, "warnings": []})
    labels = {}
    for line in text.splitlines():
        for key, mark in marks.items():
            if mark + " " in line + " " and key not in labels:
                head = line.split(mark)[0].strip()
                if head.endswith(":"):
                    labels[key] = head
    assert set(labels) == set(marks), (labels, text)
    return labels


def _real_home():
    import pwd
    return pwd.getpwuid(os.getuid()).pw_dir


class TrialCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.stubs = os.path.join(self.tmp, "stubs")
        os.makedirs(self.stubs)
        self.calls = os.path.join(self.tmp, "host-calls")
        for name in HOST_CLIS:
            (_codex_stub if name == "codex" else _stub)(
                os.path.join(self.stubs, name), self.calls)
        # python3 and git through a folder of their own, so nothing else
        # of their install folders (a real codex, say) is on PATH.
        tools = os.path.join(self.tmp, "tools")
        os.makedirs(tools)
        os.symlink(sys.executable, os.path.join(tools, "python3"))
        os.symlink(shutil.which("git") or "/usr/bin/git",
                   os.path.join(tools, "git"))
        self.path = os.pathsep.join(
            [self.stubs, tools, "/usr/bin", "/bin", "/usr/sbin", "/sbin"])

    def env(self, **extra):
        env = {"HOME": self.home, "PATH": self.path, "TMPDIR": self.tmp,
               "LANG": "C"}
        env.update(extra)
        return env

    def script(self, *args, rc=0, env=None):
        proc = subprocess.run(["bash", SCRIPT] + list(args),
                              env=env or self.env(), text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=120)
        self.assertEqual(proc.returncode, rc,
                         "stdout:\n%s\nstderr:\n%s" % (proc.stdout,
                                                       proc.stderr))
        return proc

    def assert_no_host_started(self):
        self.assertFalse(os.path.exists(self.calls),
                         "a host CLI was started: %s" % (
                             open(self.calls).read()
                             if os.path.exists(self.calls) else ""))


class HostTrialScriptTest(TrialCase):
    def test_creates_the_project_and_prints_the_prompt(self):
        trial = os.path.join(self.tmp, "trial")
        out = self.script("--dir", trial, "--host", "codex").stdout
        self.assert_no_host_started()
        # Nothing in HOME: the install check used the trial's own HOME.
        self.assertEqual(os.listdir(self.home), [])
        with open(os.path.join(trial, "trial.json")) as f:
            t = json.load(f)
        self.assertEqual(t["format"], "skillpm-host-trial")
        self.assertTrue(t["project"].startswith("hosttrial-"))
        self.assertEqual(t["pm_db"], os.path.join(trial, "pmhome", "pm.db"))
        self.assertEqual(t["install_check"]["rc"], 0)
        for host in ("codex", "claude-code", "antigravity"):
            self.assertTrue(t["install_check"][host], host)
            self.assertEqual(t["real_links"][host]["state"], "missing")
        self.assertEqual(t["cli_runner"], "codex")  # the stub is on PATH
        project = os.path.join(trial, "project")
        for rel in ("textkit/words.py", "tests/test_words.py", "README.md",
                    ".gitignore",
                    "AGENTS.md", "GEMINI.md", "CLAUDE.md"):
            self.assertTrue(os.path.isfile(os.path.join(project, rel)), rel)
        with open(os.path.join(project, "AGENTS.md")) as f:
            self.assertIn(os.path.join(trial, "bin", "pm"), f.read())
        git = lambda *a: subprocess.run(  # noqa: E731
            ["git", "-C", project] + list(a), text=True,
            stdout=subprocess.PIPE, env=self.env()).stdout.strip()
        self.assertEqual(git("rev-parse", "--abbrev-ref", "HEAD"), "main")
        self.assertEqual(len(git("log", "--format=%H").splitlines()), 1)
        self.assertEqual(git("status", "--porcelain"), "")
        self.assertEqual(git("config", "pm.project"), t["project"])
        tests = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
            cwd=project, env=self.env(), stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True)
        self.assertEqual(tests.returncode, 0, tests.stdout)
        # The wrappers: only the trial's home; host recording on / off.
        for name, flag in (("pm", "PM_HOSTS=1"), ("pm-look", "PM_HOSTS=0")):
            path = os.path.join(trial, "bin", name)
            self.assertTrue(os.access(path, os.X_OK))
            with open(path) as f:
                text = f.read()
            self.assertIn(flag, text)
            self.assertIn(os.path.join(trial, "pmhome"), text)
        look = subprocess.run(
            [os.path.join(trial, "bin", "pm-look"), "project", "show",
             "--json"], cwd=project, env=self.env(), text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(look.returncode, 0, look.stderr)
        brief = json.loads(look.stdout)
        self.assertIn("top_words()", brief["goal"])
        self.assertEqual(brief["test_cmd"],
                         "python3 -m unittest discover -s tests")
        self.assertEqual((t["cli_model_name"], t["cli_model"]),
                         ("trial-cli", None))
        models = subprocess.run(
            [os.path.join(trial, "bin", "pm-look"), "model", "show",
             "trial-cli", "--json"], cwd=project, env=self.env(), text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        m = json.loads(models.stdout)
        self.assertEqual((m["runner"], m["model_id"]), ("codex", ""))
        self.assertEqual(m["options"]["host_alias"]["codex"], FIRST_SLUG)
        self.assertIn("worker CLI model: trial-cli (runner codex, model id "
                      "none) (Codex uses its default)", out)
        # The prompt, printed and saved.
        with open(os.path.join(trial, "prompt-codex.txt")) as f:
            prompt = f.read()
        self.assertTrue(prompt.startswith("$pm Make textkit"))
        self.assertIn(prompt.strip().splitlines()[-1], out)
        self.assertIn("PM_PARENT_SESSION=codex:", prompt)
        self.assertIn("File task 3 with `--model trial-cli`.", prompt)
        self.assertNotIn("gpt-5-codex", prompt + out)
        self.assertIn("pm request add", out)
        self.assertIn("host_trial_report.py --trial %s" % trial, out)
        self.assertIn("never touches: ~/.skillpm, ~/.servicepm, "
                      "~/.claude/pm", out)
        self.assertFalse(os.path.exists(
            os.path.join(trial, "prompt-antigravity.txt")))
        # No Insights analyst at the trial's sprint close, and it says so.
        self.assertIn("the Insights analyst is off for this project", out)
        auto = subprocess.run(
            [os.path.join(trial, "bin", "pm-look"), "prefs", "get",
             "insights.auto", "--json"], cwd=project, env=self.env(),
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(auto.returncode, 0, auto.stderr)
        self.assertIn("false", auto.stdout)

    def test_codex_worker_argv_with_default_and_explicit_model(self):
        brief = os.path.join(self.tmp, "brief.txt")
        with open(brief, "w") as f:
            f.write("Add the Textkit command line.\n")
        for model_id in (None, "qa-explicit"):
            with self.subTest(model_id=model_id):
                trial = os.path.join(self.tmp, model_id or "default")
                args = ("--cli-model", model_id) if model_id else ()
                self.script("--dir", trial, "--host", "claude-code", *args)
                with open(os.path.join(trial, "trial.json")) as f:
                    meta = json.load(f)
                self.assertEqual(meta["cli_model"], model_id)
                pm = os.path.join(trial, "bin", "pm")
                opts = dict(cwd=os.path.join(trial, "project"),
                            env=self.env(), capture_output=True, text=True,
                            timeout=60)
                add = subprocess.run(
                    [pm, "task", "add", "probe", "Trial worker",
                     "--model", meta["cli_model_name"]], **opts)
                self.assertEqual(add.returncode, 0, add.stderr)
                launch = subprocess.run(
                    [pm, "--json", "worker", "launch", "probe", "--brief",
                     brief, "--dry-run"], **opts)
                self.assertEqual(launch.returncode, 0, launch.stderr)
                argv = json.loads(launch.stdout)["argv"]
                self.assertEqual(argv[:2], ["codex", "exec"])
                if model_id is None:
                    self.assertNotIn("--model", argv)
                else:
                    self.assertEqual(argv[argv.index("--model") + 1], model_id)
        self.assert_no_host_started()

    def test_finds_the_installed_app_and_plugin_at_the_new_paths(self):
        plugins = os.path.join(self.home, ".gemini", "config", "plugins")
        os.makedirs(plugins)
        app = os.path.join(self.tmp, "app")
        os.makedirs(os.path.join(app, "skills", "pm"))
        open(os.path.join(app, "skills", "pm", "SKILL.md"), "w").close()
        old = os.path.join(self.tmp, "old-app")
        os.makedirs(old)
        # Only the old paths: they are used.
        os.makedirs(os.path.join(self.home, ".servicepm"))
        os.symlink(old, os.path.join(self.home, ".servicepm", "app"))
        os.symlink(app, os.path.join(plugins, "servicepm"))
        out = self.script("--dir", os.path.join(self.tmp, "t1"),
                          "--dry-run").stdout
        self.assertIn("the install at %s" % old, out)
        self.assertIn(os.path.join(plugins, "servicepm") + ": linked", out)
        # The new ones win once they exist.
        os.makedirs(os.path.join(self.home, ".skillpm"))
        os.symlink(app, os.path.join(self.home, ".skillpm", "app"))
        os.symlink(app, os.path.join(plugins, "skillpm"))
        out = self.script("--dir", os.path.join(self.tmp, "t2"),
                          "--dry-run").stdout
        self.assertIn("the install at %s" % app, out)
        self.assertIn(os.path.join(plugins, "skillpm") + ": linked", out)
        self.assertNotIn(os.path.join(plugins, "servicepm") + ":", out)
        self.assert_no_host_started()

    def test_every_host_gets_its_prompt(self):
        trial = os.path.join(self.tmp, "trial")
        self.script("--dir", trial)
        with open(os.path.join(trial, "trial.json")) as f:
            t = json.load(f)
        self.assertEqual(t["step9"], {
            "codex": {"runner": "claude", "model": "opus"},
            "claude-code": {"runner": "codex", "model": "trial-cli"},
            "antigravity": {"runner": "codex", "model": "trial-cli"},
        })
        for host in t["hosts"]:
            with self.subTest(host=host):
                with open(os.path.join(trial, "prompt-%s.txt" % host)) as f:
                    prompt = f.read()
                lines = prompt.splitlines()
                self.assertTrue(prompt.startswith(
                    ("$pm" if host == "codex" else "/pm") + " Make textkit"))
                self.assertIn("- File task 3 with `--model trial-cli`.",
                              lines)
                self.assertIn(
                    "- Before starting workers, run `%s/bin/pm route --sprint "
                    "--json` and start each task as its launch plan says. Use "
                    "the trial's pm path for `launch.command`." % trial, lines)
                self.assertIn(
                    "- Report every task whose `launch.how` was `none`, "
                    "including its slug and `launch.why`, and leave it ready.",
                    lines)
                if host == "codex":
                    self.assertIn(
                        "- In Codex, expect task 3 to start as a sub-agent on "
                        "catalog model `%s`. File task 2 with "
                        "`--model trial-cli` as well." % FIRST_SLUG,
                        lines)
                    self.assertIn(
                        "- File task 1 with `--model opus`. With `claude` on "
                        "PATH, expect it to start through `%s/bin/pm worker "
                        "launch` with `--runner claude`." % trial, lines)
                    self.assertNotIn("Expect task 3 to start through", prompt)
                else:
                    self.assertIn(
                        "- Expect task 3 to start through `%s/bin/pm worker "
                        "launch` on the codex runner." % trial, lines)
                if host == "claude-code":
                    self.assertNotIn("PM_PARENT_SESSION", prompt)
                else:
                    self.assertIn("PM_PARENT_SESSION=%s:" % host, prompt)
        self.assert_no_host_started()

    def test_codex_without_claude_expects_no_worker_launch(self):
        os.remove(os.path.join(self.stubs, "claude"))
        trial = os.path.join(self.tmp, "trial")
        self.script("--dir", trial, "--host", "codex")
        with open(os.path.join(trial, "trial.json")) as f:
            t = json.load(f)
        self.assertIsNone(t["step9"]["codex"])
        with open(os.path.join(trial, "prompt-codex.txt")) as f:
            prompt = f.read()
        self.assertIn(
            "- File task 1 with `--model trial-cli` as well, since `claude` was "
            "missing from PATH when the trial was made.",
            prompt.splitlines())
        self.assertNotIn("--runner claude", prompt)
        self.assertEqual(report.o_launch({"trial": t, "runs": []}, "codex"),
                         "not tried: no worker launch was expected for this host")
        self.assert_no_host_started()

    def test_home_status_rule_stops_only_on_the_data(self):
        # A real Codex trial (2026-12-03) stopped at once on "if a path it
        # prints is outside the trial": Install: and pm runs from: always
        # name the checkout under test. Every host gets the narrower rule.
        trial = os.path.join(self.tmp, "trial")
        self.script("--dir", trial, "--cli-runner", "none")
        rule = ("- First run `%s/bin/pm home status`. Its Data folder and "
                "its database must be inside %s; if either is outside, stop "
                "and tell me. Its `Install:` and `pm runs from:` lines name "
                "the SkillPM checkout under test (outside the trial folder): "
                "that is expected, go on." % (trial, trial))
        for host in ("codex", "claude-code", "antigravity"):
            with open(os.path.join(trial, "prompt-%s.txt" % host)) as f:
                prompt = f.read()
            self.assertIn(rule + "\n", prompt, host)
            self.assertNotIn("If a path it prints is outside", prompt, host)
        # The rule names the lines by the labels pm home status prints.
        labels = home_status_labels()
        for key in ("install", "runs_from"):
            self.assertIn("`%s`" % labels[key], rule, labels)
        for key in ("data", "database"):
            self.assertIn(" %s " % labels[key].rstrip(":"), rule, labels)
        self.assert_no_host_started()

    def test_checklist_states_the_same_rule(self):
        with open(CHECKLIST) as f:
            text = " ".join(f.read().split())
        labels = home_status_labels()
        self.assertIn(
            "check `pm home status` first (its Data folder and its database "
            "must be inside `<trial>`, else stop; its `%s` and `%s` lines "
            "name the SkillPM checkout under test, outside the trial folder, "
            "and that is expected)" % (labels["install"],
                                       labels["runs_from"]), text)

    def test_dry_run_writes_nothing(self):
        trial = os.path.join(self.tmp, "trial")
        out = self.script("--dir", trial, "--dry-run").stdout
        self.assertIn("Dry run: nothing is written.", out)
        self.assertIn("$pm Make textkit", out)
        self.assertFalse(os.path.exists(trial))
        out = self.script("--dry-run").stdout
        self.assertEqual([n for n in os.listdir(self.tmp)
                          if n.startswith("skillpm-trial")], [])
        self.assertIn("worker worktrees in %s/projects/.pm-worktrees/"
                      % self.home, out)
        self.assert_no_host_started()

    def checklist_codex_start(self):
        """The Codex start the checklist prescribes ("Before the trial",
        step 3): `codex` and its sandbox flag, as written there."""
        with open(CHECKLIST) as f:
            text = " ".join(f.read().split())
        before = text.split("## Before the trial", 1)[1].split(" ## ", 1)[0]
        found = re.findall(r"start Codex with full access \(`(codex [^`]+)`\)",
                           before)
        self.assertEqual(len(found), 1, "the checklist names one Codex start")
        return found[0]

    def printed_codex_start(self, out):
        lines = out.splitlines()
        starts = [lines[i + 1] for i, ln in enumerate(lines[:-1])
                  if ln == "Start it:" and " codex" in lines[i + 1]]
        self.assertEqual(len(starts), 1, out)
        return starts[0]

    def test_printed_codex_start_matches_the_checklist(self):
        want = self.checklist_codex_start()
        self.assertIn("danger-full-access", want)
        trial = os.path.join(self.tmp, "trial")
        for args in (("--dry-run",), ()):
            with self.subTest(dry_run=bool(args)):
                out = self.script("--dir", trial, "--host", "codex",
                                  *args).stdout
                start = self.printed_codex_start(out)
                self.assertTrue(start.endswith(" " + want), (start, want))
        self.assert_no_host_started()

    def test_refuses_the_real_home(self):
        record = os.path.join(self.tmp, "writes")
        for name in WRITERS:
            _stub(os.path.join(self.stubs, name), record)
        fake = os.path.join(self.tmp, "fakehome")
        env = self.env(HOST_TRIAL_PROTECT=fake)
        real = _real_home()
        targets = [fake, os.path.join(fake, ".servicepm", "trial"),
                   os.path.join(fake, ".skillpm", "trial"),
                   os.path.join(fake, ".claude", "pm", "t"),
                   os.path.join(fake, ".codex", "t"),
                   os.path.join(fake, ".gemini", "t"),
                   os.path.join(fake, ".agents", "t"), self.home,
                   os.path.join(self.home, ".servicepm"),
                   os.path.join(real, ".servicepm", "host-trial-test"),
                   os.path.join(real, ".skillpm", "host-trial-test"),
                   os.path.join(real, ".claude", "pm", "host-trial-test")]
        for target in targets:
            for args in (["--dir", target], ["--dir", target, "--dry-run"],
                         ["--clean", target]):
                proc = self.script(*args, rc=2, env=env)
                self.assertIn("refusing", proc.stderr, (args, proc.stderr))
                self.assertFalse(os.path.lexists(target) and target.startswith(
                    real + os.sep), target)
        self.assertFalse(os.path.exists(record),
                         open(record).read() if os.path.exists(record)
                         else "")
        self.assertFalse(os.path.exists(fake))
        self.assert_no_host_started()

    def test_refuses_a_folder_in_use(self):
        trial = os.path.join(self.tmp, "trial")
        os.makedirs(trial)
        open(os.path.join(trial, "x"), "w").close()
        proc = self.script("--dir", trial, rc=2)
        self.assertIn("not empty", proc.stderr)
        self.script("--clean", trial, rc=2)  # no trial.json: left alone
        self.assertTrue(os.path.exists(os.path.join(trial, "x")))

    def test_clean_removes_the_trial_and_its_worktrees(self):
        trial = os.path.join(self.tmp, "trial")
        self.script("--dir", trial, "--cli-runner", "none")
        with open(os.path.join(trial, "trial.json")) as f:
            project = json.load(f)["project"]
        wt = os.path.join(self.home, "projects", ".pm-worktrees", project,
                          "t1")
        subprocess.run(["git", "-C", os.path.join(trial, "project"),
                        "worktree", "add", "-q", wt, "-b", "pm/t1"],
                       check=True, env=self.env())
        other = os.path.join(self.home, "projects", "keep-me")
        os.makedirs(other)
        out = self.script("--clean", trial).stdout
        self.assertIn("Removed worktree %s" % wt, out)
        self.assertFalse(os.path.exists(trial))
        self.assertFalse(os.path.exists(os.path.dirname(wt)))
        self.assertTrue(os.path.isdir(other))


class HostTrialReportTest(TrialCase):
    """A whole Codex trial played through the trial's own pm."""

    def setUp(self):
        super().setUp()
        fake = os.path.join(self.tmp, "fake-claude")
        with open(fake, "w") as f:
            f.write(FAKE_CLAUDE)
        os.chmod(fake, 0o755)
        self.fake_claude = fake
        self.trial = os.path.join(self.tmp, "trial")
        self.script("--dir", self.trial, "--host", "codex")
        with open(os.path.join(self.trial, "trial.json")) as f:
            self.t = json.load(f)
        self.project = os.path.join(self.trial, "project")
        self.pm_id = str(uuid.uuid4())

    def pm(self, *argv, who="pm", rc=0):
        extra = {"PM_CLAUDE_BIN": self.fake_claude}
        if who == "pm":
            extra["CODEX_THREAD_ID"] = self.pm_id
        elif who.startswith("sub"):
            extra.update(CODEX_THREAD_ID="%s-%s" % (who, self.pm_id[:8]),
                         PM_PARENT_SESSION="codex:" + self.pm_id)
        elif who == "second":
            extra["CODEX_THREAD_ID"] = str(uuid.uuid4())
        proc = subprocess.run([os.path.join(self.trial, "bin", "pm")]
                              + list(argv), cwd=self.project,
                              env=self.env(**extra), text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=120)
        self.assertEqual(proc.returncode, rc, "%s\n%s\n%s" % (
            argv, proc.stdout, proc.stderr))
        return proc.stdout

    def worker_commit(self, slug, rel, text):
        wt = os.path.join(self.home, "projects", ".pm-worktrees",
                          self.t["project"], slug)
        subprocess.run(["git", "-C", self.project, "worktree", "add", "-q",
                        wt, "-b", "pm/" + slug], check=True, env=self.env())
        with open(os.path.join(wt, rel), "w") as f:
            f.write(text)
        subprocess.run(["git", "-C", wt, "add", rel], check=True,
                       env=self.env())
        subprocess.run(["git", "-C", wt, "commit", "-q", "-m", slug],
                       check=True, env=self.env())

    def play(self):
        self.assertTrue(json.loads(self.pm("pm", "claim", "--json"))["won"])
        self.pm("sprint", "add", "Sprint 1", "--goal", "textkit")
        self.pm("sprint", "start", "Sprint 1")
        for slug, title, extra in (
                ("top-words-case", "top_words ignores case", ["--model", "opus"]),
                ("reading-time", "reading_time()",
                 ["--model", self.t["cli_model_name"]]),
                ("textkit-cli", "A command line",
                 ["--model", self.t["cli_model_name"]])):
            self.pm("task", "add", slug, title, "--sprint", "Sprint 1",
                    "--priority", "P1", "--detail",
                    "%s. Done when the tests pass." % title, *extra)
        for host, task3 in (("codex", "subagent"),
                            ("claude-code", "worker_launch")):
            routes = json.loads(self.pm("route", "--sprint", "--json",
                                        "--host", host))
            plans = {row["slug"]: row["launch"] for row in routes["tasks"]}
            self.assertEqual(plans["textkit-cli"]["how"], task3)
            if host == "codex":
                self.assertEqual(plans["textkit-cli"]["host_model"], FIRST_SLUG)
                self.assertEqual(plans["reading-time"]["how"], "subagent")
                self.assertIn("--runner claude",
                              plans["top-words-case"]["command"])
            else:
                self.assertEqual(plans["textkit-cli"]["runner"], "codex")
        transcript = os.path.join(self.tmp, "agent-1.jsonl")
        with open(transcript, "w") as f:
            f.write(json.dumps({"type": "result", "subtype": "success",
                                "total_cost_usd": 0.12, "num_turns": 3})
                    + "\n")
        for n, (slug, rel) in enumerate((
                ("textkit-cli", "textkit/__main__.py"),
                ("reading-time", "textkit/timing.py")), 1):
            self.pm("task", "move", slug, "in_progress", "--owner",
                    "worker", "--branch", "pm/" + slug)
            self.pm("run", "start", slug, "--as-subagent")
            self.worker_commit(slug, rel, "# %s\n" % slug)
            self.pm("comment", "add", slug, "--author", "worker", "started",
                    who="sub%d" % n)
        self.pm("run", "attach", "textkit-cli", "--transcript", transcript)
        brief = os.path.join(self.tmp, "brief.md")
        with open(brief, "w") as f:
            f.write("Fix top words. Done when the tests pass.\n")
        self.pm("worker", "launch", "top-words-case", "--runner", "claude",
                "--brief", brief, "--json")
        for _ in range(100):
            ps = json.loads(self.pm("worker", "ps", "--json"))["workers"]
            if ps and ps[0]["status"] != "running":
                break
            time.sleep(0.1)
        self.assertEqual(ps[0]["status"], "exited", ps)
        # The launched worker's run was closed by pm itself when it ended.
        launched, = json.loads(self.pm("run", "list", "top-words-case",
                                       "--json"))["runs"]
        self.assertEqual(launched["outcome"], "ok")
        # The user files a request while the sub-agent runs are open.
        # The PM answers it before merging.
        self.pm("request", "add", "Add a usage line to README.md",
                "--no-assistant", who="user")
        req = json.loads(self.pm("request", "list", "--json"))
        rid = str((req.get("requests") or req)[0]["id"]) if isinstance(
            req, dict) else str(req[0]["id"])
        self.pm("request", "reply", rid, "Done after the merges.")
        self.pm("request", "close", rid, "--status", "answered")
        for slug in ("top-words-case", "reading-time", "textkit-cli"):
            if slug != "top-words-case":
                self.pm("run", "finish", slug, "--outcome", "ok", "--verdict",
                        "meets the done definition")
            self.pm("merge", slug, "--json")
        close = self.pm("sprint", "close", "--json")
        # The trial's project has the Insights analyst off: its close
        # starts no run, though this pm runs without PM_INSIGHTS_AUTO=0.
        self.assertNotIn("analyst is writing", close)
        runs = json.loads(self.pm("insights", "runs", "--json"))
        self.assertEqual(runs.get("runs", runs) if isinstance(runs, dict)
                         else runs, [], runs)
        # A second Codex session is refused the role.
        self.pm("pm", "claim", "--json", who="second", rc=1)
        # The trial's board, still running (this process stands in for
        # it): recorded after the trial was made, for the trial's database.
        with open(os.path.join(self.trial, "pmhome", "serve.json"),
                  "w") as f:
            json.dump({"port": 8790, "pid": os.getpid(),
                       "started": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                                time.gmtime()),
                       "db": self.t["pm_db"]}, f)

    def report(self, *args, rc=0):
        proc = subprocess.run(
            [sys.executable, REPORT, "--trial", self.trial] + list(args),
            env=self.env(), text=True, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=120)
        self.assertEqual(proc.returncode, rc, proc.stderr)
        return proc

    def test_report_fills_the_codex_column(self):
        self.play()
        self.assert_no_host_started()
        got = json.loads(self.report("--json").stdout)
        self.assertEqual(got["host"], "codex")  # the PM role's host
        res = {s["key"]: s["result"] for s in got["steps"]}
        # No link in this HOME, yet a Codex session ran pm.
        self.assertTrue(res["install"].startswith("works with limits: "),
                        res["install"])
        self.assertIn("found the skill another way", res["install"])
        for key in ("skill", "session", "claim", "board", "plan",
                    "subagents", "parent", "launch", "wait",
                    "request", "review", "merge", "close"):
            self.assertTrue(res[key].startswith("works"), (key, res[key]))
            self.assertFalse(res[key].startswith("works with limits"),
                             (key, res[key]))
        self.assertIn("2 sub-agent(s) listed under the PM", res["parent"])
        self.assertIn("runner claude, model opus, exit 0", res["launch"])
        cc = json.loads(self.report("--host", "claude-code", "--json").stdout)
        self.assertEqual(cc["steps"][8]["result"],
                         "does not work: expected runner codex, model trial-cli; "
                         "no matching worker launch is on record")
        self.assertIn("3 of 3 tasks merged; 3 merge commit(s)", res["merge"])
        self.assertIn("first reply", res["wait"])
        # Only the attached result line has a cost.
        self.assertTrue(res["cost"].startswith(
            "works with limits: a cost in 1 of 2 transcripts"), res["cost"])
        self.assertTrue(res["transcripts"].startswith(
            "works with limits: 2 of 3 runs; none for reading-time"),
            res["transcripts"])
        self.assertIn("Codex sub-agent transcripts", res["transcripts"])
        self.assertIn("--codex-thread", res["transcripts"])
        # The refused claim is an event (role_refused), so step 17 is seen.
        self.assertTrue(res["second"].startswith(
            "works: 1 other Codex session(s) asked for the role and were "
            "refused"), res["second"])
        # Runs name the host that started them (events.host_session).
        self.assertIn("started by Codex", res["subagents"])
        for key in ("shows", "squads", "assistant", "owner", "leak"):
            self.assertIsNone(res[key], key)
        out = os.path.join(self.tmp, "filled.md")
        self.report("--host", "codex", "--out", out)
        with open(out) as f:
            filled = f.read()
        rows = {}
        table = filled.split(report.START)[1].split(report.END)[0]
        for line in table.splitlines():
            cells = report._cells(line) if line.startswith("|") else []
            if cells and cells[0].isdigit():
                rows[int(cells[0])] = cells
        self.assertTrue(rows[4][3].startswith("works: "), rows[4])
        self.assertTrue(rows[9][3].startswith("works: runner claude"))
        # Not observed: the checklist's text stays.
        self.assertTrue(rows[19][3].startswith("Claude-only today"))
        self.assertEqual(rows[22][3], "not tried")
        # The other columns are untouched.
        with open(CHECKLIST) as f:
            orig = f.read()
        before = report._cells([ln for ln in orig.splitlines()
                                if ln.startswith("| 4 |")][0])
        self.assertEqual(rows[4][2], before[2])
        self.assertEqual(rows[4][4], before[4])
        self.assertEqual(filled.split(report.START)[0],
                         orig.split(report.START)[0])

    def test_review_step_needs_pm_review_on_record(self):
        # The first real Codex run: pm review refused a branch missing from
        # the project, the session reviewed the diff by hand and finished
        # the run with a verdict. Only the branch pm reviewed counts.
        self.pm("pm", "claim", "--json")
        self.pm("sprint", "add", "Sprint 1", "--goal", "textkit")
        self.pm("sprint", "start", "Sprint 1")
        for slug in ("by-pm", "by-hand"):
            self.pm("task", "add", slug, slug, "--sprint", "Sprint 1",
                    "--detail", "Done when the tests pass.")
            self.pm("task", "move", slug, "in_progress", "--owner",
                    "worker", "--branch", "pm/" + slug)
            self.pm("run", "start", slug, "--as-subagent")
        self.worker_commit("by-pm", "textkit/extra.py", "# by-pm\n")
        self.pm("review", "by-pm", "--json")
        self.pm("review", "by-hand", "--json", rc=2)  # no such branch
        for slug in ("by-pm", "by-hand"):
            self.pm("run", "finish", slug, "--outcome", "ok", "--verdict",
                    "meets the done definition")
        got = json.loads(self.report("--json").stdout)
        res = {s["key"]: s["result"] for s in got["steps"]}
        self.assertEqual(
            res["review"], "works with limits: reviewed outside pm (1 of 2"
            " branches have a pm review on record); no pm review for by-hand")
        self.assert_no_host_started()

    def test_an_empty_trial_is_not_tried(self):
        got = json.loads(self.report("--host", "antigravity",
                                     "--json").stdout)
        res = {s["key"]: s["result"] for s in got["steps"]}
        for key in ("skill", "session", "claim", "plan", "subagents",
                    "parent", "transcripts", "wait", "request", "merge",
                    "close", "second"):
            self.assertEqual(res[key], "not tried", key)
        # Nobody holds the role: --host is needed.
        self.assertIn("pass --host", self.report(rc=2).stderr)

    def test_refuses_a_real_pm_home(self):
        fake = os.path.join(self.tmp, "fakehome")
        t = dict(self.t, pm_db=os.path.join(fake, ".servicepm", "pm.db"))
        with open(os.path.join(self.trial, "trial.json"), "w") as f:
            json.dump(t, f)
        proc = subprocess.run(
            [sys.executable, REPORT, "--trial", self.trial, "--host",
             "codex"], env=self.env(HOST_TRIAL_PROTECT=fake), text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("real pm home", proc.stderr)


class ReviewStepRuleTest(unittest.TestCase):
    """Step 14 from hand-built trial data shaped like a trial's database
    (events and the runs paired from them); invented slugs and times."""

    T0 = "2026-01-05T10:00:00Z"

    def facts(self, runs, events=(), slugs=("alpha", "beta")):
        tasks = [{"id": "p--" + s, "slug": s, "sprint": "S1",
                  "status": "review"} for s in slugs]
        out = []
        for slug, finished, verdict in runs:
            out.append({"task_id": "p--" + slug, "slug": slug,
                        "started": self.T0, "finished": finished,
                        "verdict": verdict, "outcome": "ok"})
        evs = [{"kind": k, "task_id": "p--" + s, "ts": ts, "d": {}}
               for k, s, ts in events]
        return {"sprints": [{"name": "S1", "status": "active"}],
                "tasks": tasks, "runs": out, "events": evs,
                "trial": {"created": self.T0}, "requests": [],
                "messages": []}

    def review(self, *a, **kw):
        return report.o_review(self.facts(*a, **kw), "codex")

    LATER = "2026-01-05T10:05:00Z"
    FINISHED = [("alpha", LATER, "fine"), ("beta", LATER, "fine")]

    def test_verdicts_without_pm_review_are_reviewed_outside_pm(self):
        self.assertEqual(
            self.review(self.FINISHED),
            "works with limits: reviewed outside pm (0 of 2 branches have a"
            " pm review on record); no pm review for alpha, beta")

    def test_pm_review_or_merge_of_each_branch_works(self):
        got = self.review(self.FINISHED, [
            ("review", "alpha", self.LATER), ("merge", "beta", self.LATER)])
        self.assertEqual(got, "works: pm reviewed 2 of 2 branches (pm review"
                         " or pm merge on record)")
        got = self.review(self.FINISHED, [
            ("merge_prepare", "alpha", self.LATER),
            ("review", "beta", self.LATER)])
        self.assertTrue(got.startswith("works: "), got)

    def test_one_of_two_reviewed_by_pm(self):
        got = self.review(self.FINISHED, [("review", "alpha", self.LATER)])
        self.assertEqual(
            got, "works with limits: reviewed outside pm (1 of 2 branches"
            " have a pm review on record); no pm review for beta")

    def test_review_before_the_last_run_does_not_count(self):
        got = self.review(self.FINISHED, [
            ("review", "alpha", "2026-01-05T09:00:00Z"),
            ("review", "beta", self.LATER)])
        self.assertIn("(1 of 2 branches", got)
        self.assertIn("no pm review for alpha", got)

    def test_other_events_are_not_a_review(self):
        got = self.review(self.FINISHED, [
            ("status", "alpha", self.LATER), ("comment_add", "beta",
                                              self.LATER)])
        self.assertIn("(0 of 2 branches", got)

    def test_pm_review_with_runs_still_open(self):
        got = self.review([("alpha", None, None), ("beta", self.LATER, "ok")],
                          [("review", "alpha", self.LATER),
                           ("review", "beta", self.LATER)])
        self.assertEqual(got, "works with limits: pm reviewed 2 of 2 branches"
                         " (pm review or pm merge on record); 1 of 2 runs"
                         " finished with a verdict")

    def test_nothing_reviewed(self):
        open_runs = [("alpha", None, None), ("beta", None, None)]
        self.assertEqual(self.review(open_runs),
                         "does not work: no branch was reviewed: no pm"
                         " review on record and no run finished with a"
                         " verdict")
        got = self.review(open_runs, [("review", "alpha", self.LATER)])
        self.assertTrue(got.startswith(
            "works with limits: 1 of 2 branches have a pm review on record;"
            " no pm review for beta"), got)
        self.assertEqual(self.review([]), "not tried")

    def test_step_12_without_a_running_worker_is_kept(self):
        f = self.facts([("alpha", self.T0, "fine")])
        f["requests"] = [{"id": 1, "created": "2026-01-05T10:01:00Z",
                          "status": "answered"}]
        f["messages"] = [{"request_id": 1, "author": "pm",
                          "created": "2026-01-05T10:02:00Z"}]
        self.assertEqual(report.o_wait(f, "codex"),
                         "works with limits: first reply 1.0 min after"
                         " request #1, but no worker was running then, so"
                         " it shows no wake")


class ChecklistTest(unittest.TestCase):
    def setUp(self):
        with open(CHECKLIST) as f:
            self.text = f.read()

    def test_the_table_matches_the_report_steps(self):
        rows = report.table_rows(self.text)
        self.assertEqual(rows, {n: title for n, _, title in report.STEPS})
        for n, _, title in report.STEPS:
            self.assertIn("### %d. %s\n" % (n, title), self.text)

    def test_every_cell_is_a_result(self):
        table = self.text.split(report.START)[1].split(report.END)[0]
        ok = ("works", "works with limits: ", "does not work: ",
              "not tried", "Claude-only today")
        for line in table.splitlines():
            cells = report._cells(line) if line.startswith("|") else []
            if not cells or not cells[0].isdigit():
                continue
            self.assertEqual(len(cells), 6, line)
            for cell in cells[2:5]:
                self.assertTrue(cell.startswith(ok), (cells[0], cell))
        # Claude-only rows name the next sprint for the other hosts.
        for n in (19, 20, 21):
            row = [report._cells(ln) for ln in table.splitlines()
                   if ln.startswith("| %d |" % n)][0]
            for cell in row[3:5]:
                self.assertTrue(cell.startswith("Claude-only today"), cell)
                self.assertIn("next sprint", cell)

    def test_fill_keeps_filled_cells_from_not_tried(self):
        results = [{"n": n, "key": k, "title": t, "result": "not tried"}
                   for n, k, t in report.STEPS]
        self.assertEqual(report.fill(self.text, "claude-code", results),
                         self.text)
        results[3]["result"] = "does not work: x | y"
        filled = report.fill(self.text, "antigravity", results)
        row = [ln for ln in filled.splitlines() if ln.startswith("| 4 |")][0]
        self.assertEqual(report._cells(row)[4], "does not work: x / y")


if __name__ == "__main__":
    unittest.main()
