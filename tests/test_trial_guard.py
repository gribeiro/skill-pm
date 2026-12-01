"""A host trial's project opens only the trial's database
(pmtool/trial_guard.py, the .pm-trial.json that scripts/host_trial.sh
commits; docs/hosts-checklist.md, "Before the trial")."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from pmtool import cli, db, plugin_trust, trial_guard
from tests.test_host_trial import TrialCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TrialGuardCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.trial_db = os.path.join(self.tmp, "trial", "pmhome", "pm.db")
        self.project = os.path.join(self.tmp, "trial", "project")
        os.makedirs(os.path.join(self.project, "pkg", "deep"))
        trial_guard._cache.clear()
        self.addCleanup(trial_guard._cache.clear)

    def mark(self, data=None, raw=None):
        with open(os.path.join(self.project, trial_guard.MARKER), "w") as f:
            f.write(raw if raw is not None else json.dumps(data or {
                "trial": os.path.dirname(self.project),
                "pm_db": self.trial_db,
                "pm": os.path.join(os.path.dirname(self.project), "bin",
                                   "pm")}))


class TrialGuardCheckTest(TrialGuardCase):
    def test_no_marker_no_check(self):
        trial_guard.check("/anywhere/pm.db", start=self.project)

    def test_only_the_trial_database(self):
        self.mark()
        deep = os.path.join(self.project, "pkg", "deep")
        trial_guard.check(self.trial_db, start=deep)
        with self.assertRaises(trial_guard.TrialRefused) as e:
            trial_guard.check(os.path.join(self.tmp, "real", "pm.db"),
                              start=deep)
        msg = str(e.exception)
        self.assertIn("this folder is a SkillPM host trial", msg)
        self.assertIn(self.trial_db, msg)
        self.assertIn(os.path.join(self.tmp, "trial", "bin", "pm"), msg)
        # A link to the trial's database is the trial's database.
        os.makedirs(os.path.dirname(self.trial_db))
        open(self.trial_db, "w").close()
        link = os.path.join(self.tmp, "link.db")
        os.symlink(self.trial_db, link)
        trial_guard.check(link, start=deep)
        # Outside the project: no fence (documented limit).
        trial_guard.check(os.path.join(self.tmp, "real", "pm.db"),
                          start=self.tmp)

    def test_an_unreadable_marker_refuses(self):
        for raw in ("not json", "[]", '{"pm_db": ""}', '{"trial": "x"}'):
            trial_guard._cache.clear()
            self.mark(raw=raw)
            with self.assertRaises(trial_guard.TrialRefused) as e:
                trial_guard.check(self.trial_db, start=self.project)
            self.assertIn("can't be read", str(e.exception))

    def test_a_refusal_is_a_value_error(self):
        self.assertTrue(issubclass(trial_guard.TrialRefused, ValueError))


class TrialGuardCliTest(TrialGuardCase):
    def pm(self, dbfile, *argv):
        env = {k: v for k, v in os.environ.items()
               if k not in plugin_trust.AGENT_ENVS}
        env.update(PM_DB=dbfile, PM_HOME=os.path.dirname(dbfile),
                   GIT_CONFIG_GLOBAL=os.devnull)
        out, err = io.StringIO(), io.StringIO()
        cwd = os.getcwd()
        os.chdir(self.project)
        try:
            with mock.patch.dict(os.environ, env, clear=True), \
                    redirect_stdout(out), redirect_stderr(err):
                rc = cli.main(["-p", "demo"] + list(argv))
        finally:
            os.chdir(cwd)
        return rc, out.getvalue(), err.getvalue()

    def test_a_bare_pm_in_the_project_is_refused(self):
        self.mark()
        other = os.path.join(self.tmp, "real", "pm.db")
        rc, _, err = self.pm(other, "project", "set", "--goal", "g")
        self.assertEqual(rc, 2, err)
        self.assertIn("SkillPM host trial", err)
        self.assertFalse(os.path.exists(other), "the database was created")
        rc, _, err = self.pm(self.trial_db, "project", "set", "--goal", "g")
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.exists(self.trial_db))

    def test_connect_with_a_path_is_checked(self):
        self.mark()
        cwd = os.getcwd()
        os.chdir(self.project)
        self.addCleanup(os.chdir, cwd)
        with self.assertRaises(trial_guard.TrialRefused):
            db.connect(os.path.join(self.tmp, "other.db"))
        db.connect(self.trial_db).close()


class TrialScriptMarkerTest(TrialCase):
    def test_the_script_commits_the_marker(self):
        trial = os.path.join(self.tmp, "trial")
        self.script("--dir", trial, "--host", "antigravity")
        self.assert_no_host_started()
        project = os.path.join(trial, "project")
        with open(os.path.join(project, trial_guard.MARKER)) as f:
            mark = json.load(f)
        self.assertEqual(mark["pm_db"], os.path.join(trial, "pmhome",
                                                     "pm.db"))
        self.assertEqual(mark["pm"], os.path.join(trial, "bin", "pm"))
        tracked = subprocess.run(
            ["git", "-C", project, "ls-files", trial_guard.MARKER],
            env=self.env(), text=True, stdout=subprocess.PIPE).stdout
        self.assertEqual(tracked.strip(), trial_guard.MARKER)
        # The trial's own pm works there; a pm on another database doesn't.
        ok = subprocess.run([os.path.join(trial, "bin", "pm"), "status"],
                            cwd=project, env=self.env(), text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            timeout=120)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        other = os.path.join(self.tmp, "elsewhere", "pm.db")
        bad = subprocess.run(
            [sys.executable, os.path.join(ROOT, "bin", "pm"), "status"],
            cwd=project, env=self.env(PM_DB=other,
                                      PM_HOME=os.path.dirname(other)),
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=120)
        self.assertEqual(bad.returncode, 2, bad.stdout + bad.stderr)
        self.assertIn("SkillPM host trial", bad.stderr)
        self.assertIn(os.path.join(trial, "bin", "pm"), bad.stderr)
        self.assertFalse(os.path.exists(other))


if __name__ == "__main__":
    unittest.main()
