"""The ``codex`` runner's sandbox (pmtool/codex_sandbox.py): no Codex
sandbox by default so a worker can commit; ``options.sandbox`` on the
model sets one, with a warning; a bad value is refused before anything
exists; ``--model`` only when the model has a model id.

The ``codex`` here is a fake (``PM_CODEX_BIN``) that prints its argv and
the brief it read, then exits 0: no real codex, claude or provider, no
network.
"""

import json
import os
import subprocess
import sys
from unittest import mock

from pmtool import codex_sandbox, db, models, worker_runtime
from tests.test_worker_runtime import WorkerCase

FAKE_CODEX = r'''#!%(python)s
import json, os, sys
if sys.argv[1:3] == ["login", "status"]:  # the login check: logged in
    sys.exit(0)
brief = sys.stdin.read()
print(json.dumps({"argv": sys.argv[1:], "brief": brief}), flush=True)
rec = os.environ.get("FAKE_RECORD")
if rec:
    with open(rec, "a") as f:
        f.write(json.dumps({"argv": sys.argv, "cwd": os.getcwd(),
                            "stdin": brief}) + "\n")
'''


class CodexSandboxCase(WorkerCase):
    def setUp(self):
        super().setUp()
        self.codex = os.path.join(self.tmp, "bin", "codex")
        with open(self.codex, "w") as f:
            f.write(FAKE_CODEX % {"python": sys.executable})
        os.chmod(self.codex, 0o755)
        os.environ["PM_CODEX_BIN"] = self.codex

    def add_sol(self, *extra):
        return self.pm("model", "add", "gpt-6.2-sol", "--preset", "codex",
                       *extra)

    def argv(self, model_id=True):
        return [self.codex, "exec"] + (
            ["--model", "gpt-6.2-sol"] if model_id else []) + [
            "--cd", self.wt(), "--sandbox", "danger-full-access", "--json",
            "--skip-git-repo-check", "-"]

    def set_sandbox(self, value):
        """Write options.sandbox straight into the table (pm model update
        refuses a bad value; an old row may still have one)."""
        conn = db.connect()
        try:
            m = models.get_model(conn, "gpt-6.2-sol")
            opts = dict(m["options"] or {}, sandbox=value)
            models.update_model(conn, "gpt-6.2-sol", options=opts)
        finally:
            conn.close()

    def branches(self):
        return subprocess.run(
            ["git", "-C", self.repo, "branch", "--list", "pm/*"],
            capture_output=True, text=True, check=True).stdout.strip()


class CodexPresetTest(CodexSandboxCase):
    def test_preset_with_model_id(self):
        text = self.add_sol("--model-id", "gpt-6.2-sol")
        self.assertIn("runner: codex", text)
        self.assertIn("provider: openai", text)
        self.assertIn("  " + codex_sandbox.FULL_ACCESS + "\n", text)
        self.assertIn("  " + codex_sandbox.CONFINES + "\n", text)
        self.assertIn("sub-agent in: Codex as gpt-6.2-sol", text)
        m = self.pj("model", "show", "gpt-6.2-sol")
        self.assertEqual((m["provider"], m["runner"], m["model_id"]),
                         ("openai", "codex", "gpt-6.2-sol"))
        self.assertEqual(m["options"], {"sandbox": "none", "host_alias":
                                        {"codex": "gpt-6.2-sol"}})
        self.assertEqual(m["sandbox"], "none")
        self.assertFalse(m["api_key_env"])
        self.assertIn(codex_sandbox.FULL_ACCESS,
                      self.pm("model", "show", "gpt-6.2-sol"))

    def test_preset_without_model_id(self):
        self.add_sol()
        m = self.pj("model", "show", "gpt-6.2-sol")
        self.assertEqual(m["model_id"], "")
        self.assertEqual(m["options"], {"sandbox": "none"})
        # Other presets still need one.
        _, err = self.pfail("model", "add", "x", "--preset", "openai")
        self.assertIn("a model id is required", err)

    def test_preset_options_given_win(self):
        self.add_sol("--model-id", "gpt-6.2-sol", "--option",
                     "sandbox=workspace-write", "--host-alias", "codex=sol")
        m = self.pj("model", "show", "gpt-6.2-sol")
        self.assertEqual(m["options"], {"sandbox": "workspace-write",
                                        "host_alias": {"codex": "sol"}})
        text = self.pm("model", "show", "gpt-6.2-sol")
        self.assertIn("sandbox: workspace-write", text)
        self.assertIn("can't commit", text)
        self.assertNotIn(codex_sandbox.FULL_ACCESS, text)

    def test_bad_value_refused_by_the_registry(self):
        self.add_sol("--model-id", "gpt-6.2-sol")
        _, err = self.pfail("model", "update", "gpt-6.2-sol", "--option",
                            "sandbox=danger-full-access")
        self.assertIn("options.sandbox must be none, workspace-write or "
                      "read-only", err)
        self.assertEqual(self.pj("model", "show", "gpt-6.2-sol")["sandbox"],
                         "none")

    def test_no_sandbox_line_for_other_runners(self):
        text = self.pm("model", "show", "opus")
        self.assertNotIn("sandbox", text)
        self.assertNotIn("sandbox", self.pj("model", "show", "opus"))


class CodexLaunchTest(CodexSandboxCase):
    def dry(self, *extra):
        return self.pj("worker", "launch", "t1", "--model", "gpt-6.2-sol",
                       "--brief", self.brief, "--dry-run", *extra)

    def real(self):
        rc, out, err = self.run_pm(*self.P, "--json", "worker", "launch",
                                   "t1", "--model", "gpt-6.2-sol", "--brief",
                                   self.brief)
        self.assertEqual(rc, 0, err)
        d = json.loads(out)
        self.pids.append(d["pid"])
        return d, err

    def ran(self):
        """The fake codex's argv and stdin, once it has exited."""
        r = self.wait_ended()
        self.assertEqual((r["status"], r["exit_code"]), ("exited", 0))
        return self.records()[0]

    def test_dry_run_and_launch_have_no_sandbox(self):
        self.add_sol("--model-id", "gpt-6.2-sol")
        d = self.dry()
        self.assertEqual(d["argv"], self.argv())
        self.assertEqual(d["sandbox"], "none")
        self.assertNotIn("warning", d)
        text = self.pm("worker", "launch", "t1", "--model", "gpt-6.2-sol",
                       "--brief", self.brief, "--dry-run")
        self.assertIn("argv: " + " ".join(self.argv()), text)
        for line in (codex_sandbox.FULL_ACCESS, codex_sandbox.CONFINES,
                     "note: --max-turns does not apply to the codex "
                     "runner"):
            self.assertIn("\n" + line + "\n", text + "\n")
        self.assertFalse(os.path.exists(self.wt()))

        d, err = self.real()
        self.assertEqual(err, "")
        self.assertEqual((d["sandbox"], d["argv"]), ("none", self.argv()))
        self.assertNotIn("warning", d)
        rec = self.ran()
        self.assertEqual(rec["argv"], self.argv())
        self.assertTrue(self.own(rec["stdin"]).startswith("Do task one."))
        self.assertEqual(os.path.realpath(rec["cwd"]),
                         os.path.realpath(self.wt()))
        with open(d["transcript"]) as f:
            printed = json.loads(f.readline())
        self.assertEqual(printed["argv"], self.argv()[1:])
        self.assertEqual(self.events("run_start")[0]["data"]["argv"],
                         self.argv())

    def test_launch_text_says_full_access(self):
        self.add_sol("--model-id", "gpt-6.2-sol")
        rc, out, err = self.run_pm(*self.P, "worker", "launch", "t1",
                                   "--model", "gpt-6.2-sol", "--brief",
                                   self.brief)
        self.assertEqual(rc, 0, err)
        self.pids.append(self.row()["pid"])
        self.assertIn("\n  " + codex_sandbox.FULL_ACCESS + "\n  "
                      + codex_sandbox.CONFINES, out)
        self.ran()

    def test_no_model_id_no_model_flag(self):
        self.add_sol()
        self.assertEqual(self.dry()["argv"], self.argv(model_id=False))
        d, _ = self.real()
        self.assertEqual(d["argv"], self.argv(model_id=False))
        self.assertEqual(self.ran()["argv"], self.argv(model_id=False))

    def check_sandboxed(self, value, tail):
        self.add_sol("--model-id", "gpt-6.2-sol", "--option",
                     "sandbox=" + value)
        argv = [value if a == "danger-full-access" else a
                for a in self.argv()]
        warning = ("sandbox %s: Codex keeps .git read-only there, so this "
                   "worker can't commit; its work stays uncommitted in %s "
                   "and pm can't review or merge it%s"
                   % (value, self.wt(), tail))
        d = self.dry()
        self.assertEqual((d["argv"], d["sandbox"], d["warning"]),
                         (argv, value, warning))
        text = self.pm("worker", "launch", "t1", "--model", "gpt-6.2-sol",
                       "--brief", self.brief, "--dry-run")
        self.assertIn("\nwarning: " + warning + "\n", text)
        self.assertNotIn(codex_sandbox.FULL_ACCESS, text)
        d, err = self.real()
        self.assertEqual(err, "pm: warning: " + warning + "\n")
        self.assertEqual((d["argv"], d["sandbox"], d["warning"]),
                         (argv, value, warning))
        self.assertEqual(self.ran()["argv"], argv)

    def test_workspace_write_launches_with_the_warning(self):
        self.check_sandboxed("workspace-write", "")

    def test_read_only_launches_with_the_warning(self):
        self.check_sandboxed("read-only", ", and can't change files")

    def test_bad_value_refused_before_anything_exists(self):
        self.add_sol("--model-id", "gpt-6.2-sol")
        self.set_sandbox("danger-full-access")
        refusal = ("model gpt-6.2-sol options.sandbox must be none, "
                   "workspace-write or read-only")
        self.assertIn("sandbox: " + refusal,
                      self.pm("model", "show", "gpt-6.2-sol"))
        from pmtool import gitops, launch_claim
        never = mock.Mock(side_effect=AssertionError("got past the check"))
        with mock.patch.object(launch_claim, "claim", never), \
                mock.patch.object(gitops, "ensure_worktree", never):
            for extra in ((), ("--dry-run",)):
                _, err = self.pfail("worker", "launch", "t1", "--model",
                                    "gpt-6.2-sol", "--brief", self.brief,
                                    *extra)
                self.assertIn(refusal, err)
        never.assert_not_called()
        self.assertFalse(os.path.exists(self.wt()))
        self.assertEqual(self.branches(), "")
        self.assertEqual(self.events("run_start"), [])
        self.assertEqual(self.pj("worker", "ps")["workers"], [])
        self.assertFalse(os.path.exists(
            worker_runtime.worker_dir("demo")))
        self.assertEqual(self.records(), [])
        t = self.pj("task", "show", "t1")
        self.assertEqual((t["status"], t["branch"]), ("backlog", ""))
        conn = db.connect()
        try:
            claims = conn.execute(
                "SELECT key FROM prefs WHERE key LIKE ?",
                (launch_claim.PREFIX + "%",)).fetchall()
        finally:
            conn.close()
        self.assertEqual(claims, [])

    def test_options_command_replaces_the_template(self):
        self.add_sol("--model-id", "gpt-6.2-sol", "--option",
                     "command=" + json.dumps([self.codex, "{model}"]))
        d = self.dry()
        self.assertEqual((d["argv"], d["sandbox"]),
                         ([self.codex, "gpt-6.2-sol"], None))
        text = self.pm("worker", "launch", "t1", "--model", "gpt-6.2-sol",
                       "--brief", self.brief, "--dry-run")
        self.assertIn("options.sandbox is not applied", text)
        self.assertNotIn("sandbox", self.pj("model", "show", "gpt-6.2-sol"))

    def test_other_runners_have_no_sandbox(self):
        d = self.pj("worker", "launch", "t1", "--brief", self.brief,
                    "--dry-run")
        self.assertEqual((d["runner"], d["sandbox"]), ("command", None))
        self.assertNotIn("warning", d)
