"""End to end: one SkillPM install and one database serving several
hosts (README.md, "One install, several hosts"; docs/storage.md,
docs/hosts.md, docs/routing.md).

Every step runs the real ``pm`` as a subprocess through the links
``install.sh`` made in a temp ``HOME`` (``$HOME/.local/bin/pm`` ->
``$HOME/.skillpm/app/bin/pm`` -> this checkout), with no ``PM_DB`` or
``PM_HOME``: pm finds its home the way it does on a user's machine.
``PM_HOSTS=1`` is set although the home is a temp one (hosts are on for
the real home anyway; the flag makes that explicit), ``PM_SECRETS=file``
keeps the Keychain out of it, and the host sessions are environment
markers and ids only (docs/hosts.md, "What a session is"):

- Claude Code: ``CLAUDECODE=1`` and ``CLAUDE_CODE_SESSION_ID``;
- Codex: ``CODEX_THREAD_ID`` (marker and id in one); a Codex PM's
  sub-agents also carry ``PM_PARENT_SESSION=codex:<the PM's id>``.

No real ``claude`` or ``codex`` runs: ``PM_CLAUDE_BIN`` and
``PM_CODEX_BIN`` point at a fake that exits, ``PATH`` holds neither, and
workers run on ``command`` models whose command is a fake runner that
records what it got and commits one file.
"""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

from pmtool import cli, hosts, pm_gate
from tests import install_flags, repo_template

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FAKE_RUNNER = r'''#!%(python)s
"""Fake worker runner: records argv and the brief, commits one file."""
import json, os, subprocess, sys
args = sys.argv[1:]
rec = args[args.index("--record") + 1]
brief_file = args[args.index("--brief") + 1]
with open(brief_file, encoding="utf-8") as f:
    brief = f.read()
with open(rec, "a") as f:
    f.write(json.dumps({"argv": args, "cwd": os.getcwd(), "brief": brief,
                        "worker_task": os.environ.get("PM_WORKER_TASK"),
                        "markers": sorted(k for k in os.environ if k in (
                            "CLAUDECODE", "CODEX_THREAD_ID",
                            "CLAUDE_CODE_SESSION_ID"))}) + "\n")
with open("work.txt", "w") as f:
    f.write("done\n")
subprocess.run(["git", "add", "work.txt"], check=True)
subprocess.run(["git", "commit", "-q", "-m", "worker commit"], check=True)
'''

FAKE_CLAUDE = "#!/bin/sh\necho 'fake claude: never meant to run' >&2\nexit 9\n"

# Every PM-only command (pm_gate.PM_ONLY), as a session types it. The
# test checks that this covers PM_ONLY exactly, so a new PM-only command
# needs a line here.
PM_ONLY_ARGV = {
    "pmtool.source_cli.cmd_approve": [("source", "approve", "missing", "0123456789ab")],
    "pmtool.source_cli.cmd_add_folder": [("source", "add-folder", "notes", "/nonexistent", "--content", "notes")],
    "pmtool.source_cli.cmd_pause": [("source", "pause", "missing")],
    "pmtool.source_cli.cmd_resume": [("source", "resume", "missing")],
    "pmtool.source_cli.cmd_remove": [("source", "remove", "missing")],
    "pmtool.cli.cmd_merge": [("merge", "t-ui", "--no-tests")],
    "pmtool.squad_merge.cmd_integrate": [("squad", "integrate", "web")],
    "pmtool.cli.cmd_sprint_start": [("sprint", "start", "Sprint 2")],
    "pmtool.sprint_update_cli.cmd_sprint_close": [("sprint", "close")],
    "pmtool.squad_runtime.cmd_launch": [("squad", "launch", "web")],
    "pmtool.squad_runtime.cmd_resume": [("squad", "resume", "web")],
    "pmtool.squad_runtime.cmd_stop": [("squad", "stop", "web")],
    "pmtool.request_cli.cmd_reply": [("request", "reply", "1", "hi")],
    "pmtool.request_cli.cmd_ack": [("request", "ack", "1")],
    "pmtool.request_cli.cmd_close": [("request", "close", "1", "--status",
                                      "answered")],
    "pmtool.runs_cli.cmd_run_start": [("run", "start", "t-ui")],
    "pmtool.runs_cli.cmd_run_finish": [("run", "finish", "t-ui",
                                        "--outcome", "ok")],
    "pmtool.worker_runtime.cmd_launch": [("worker", "launch", "t-ui",
                                          "--brief", "{brief}")],
    "pmtool.worker_runtime.cmd_stop": [("worker", "stop", "t-ui")],
    "pmtool.cli.cmd_recover": [("recover", "--apply")],
    "pmtool.needs_ask_cli.cmd_ask": [("task", "ask", "t-ui", "--data",
                                      '{"questions": []}')],
    "pmtool.route_cli.cmd_route": [
        ("route", "rule", "add", "--label", "docs", "--model", "fast"),
        ("route", "rule", "update", "1", "--model", "fast"),
        ("route", "rule", "remove", "1"),
        ("route", "rule", "move", "1", "--down")],
    "pmtool.roadmap_cli.cmd_planned": [("roadmap", "planned", "1",
                                        "--sprint", "Sprint 2")],
    "pmtool.roadmap_cli.cmd_ack": [("roadmap", "ack", "1")],
    "pmtool.slots_hold_cli.cmd_hold": [("pm", "hold", "--reason", "x")],
    "pmtool.model_discover_cli.cmd_discover": [("model", "discover", "codex",
                                                "--register")],
    "pmtool.update_cli.cmd_update": [("update",)],
    "pmtool.stale_run_cli.cmd_alive": [("run", "alive", "t-ui")],
    "pmtool.model_slots_cli.cmd_slots": [("project", "slots", "opus", "2")],
}

def assert_pm_refusal(test, handler, stderr, wording, session):
    rule, command, _ = pm_gate.PM_ONLY[handler]
    fixed = pm_gate.fixed_pm_refusal(rule, command)
    if fixed:
        test.assertIn(fixed, stderr)
    else:
        test.assertIn(wording, stderr)
        test.assertIn(session, stderr)


# What a session that isn't the PM still does as a worker or observer
# (docs/hosts.md, "Who may run what": everything else).
WORKER_ARGV = [
    ("status",),
    ("orient",),
    ("pm", "status"),
    ("host", "list"),
    ("next",),
    ("task", "show", "t-docs"),
    ("task", "move", "t-docs", "in_progress", "--owner", "worker",
     "--branch", "pm/t-docs"),
    ("comment", "add", "t-docs", "--author", "worker", "started"),
    ("triage", "add", "Found a typo", "--detail", "README line 3",
     "--from", "t-docs", "--source", "worker"),
    ("route", "t-docs"),
    ("route", "rule", "list"),
    ("kb", "brief", "--task", "t-docs"),
    ("recover",),
    ("worker", "ps"),
    ("run", "list", "t-docs"),
    ("sprint", "list"),
]


def _ago(minutes):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ",
                         time.gmtime(time.time() - minutes * 60))


class ForcePmMessageTest(unittest.TestCase):
    def test_lists_every_pm_only_command(self):
        """--force-pm on a command that isn't PM-only names them all,
        the routing rules included (the list comes from PM_ONLY)."""
        text = pm_gate.pm_only_text()
        for _rule, command, _when in pm_gate.PM_ONLY.values():
            self.assertIn(command, text)
        self.assertIn("pm route rule add/update/remove/move", text)


class StandaloneCase(unittest.TestCase):
    """A temp HOME with SkillPM installed for every host, a git repo
    ``demo`` and fake runners."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        bindir = os.path.join(self.tmp, "fakebin")
        os.makedirs(bindir)
        self.runner = os.path.join(bindir, "fake-runner")
        with open(self.runner, "w") as f:
            f.write(FAKE_RUNNER % {"python": sys.executable})
        self.claude = os.path.join(bindir, "fake-claude")
        with open(self.claude, "w") as f:
            f.write(FAKE_CLAUDE)
        for p in (self.runner, self.claude):
            os.chmod(p, 0o755)
        self.record = os.path.join(self.tmp, "runs.jsonl")
        self.brief = os.path.join(self.tmp, "brief.md")
        with open(self.brief, "w") as f:
            f.write("Do the task. Done when work.txt is committed.\n")
        git_dir = os.path.dirname(shutil.which("git") or "/usr/bin/git")
        self.path = os.pathsep.join(dict.fromkeys(
            [os.path.join(self.home, ".local", "bin"), git_dir, "/usr/bin",
             "/bin", "/usr/sbin", "/sbin"]))
        self.claude_id = str(uuid.uuid4())
        self.codex_id = str(uuid.uuid4())
        self.agy_id = str(uuid.uuid4())
        self.repo = repo_template.init_repo_committed(
            os.path.join(self.tmp, "demo"), "README", "hi\n", "init")

    # ------------------------------------------------------------ running

    def env(self, who="user"):
        # PM_INSIGHTS_AUTO=0, as tests/__init__.py sets it for every other
        # test: a `pm sprint close` here otherwise starts the Insights
        # analyst detached (the fake claude), whose wrapper writes its exit
        # file into this HOME after the test, so the temp folder's cleanup
        # failed with "Directory not empty" (squads-rows-small-leftovers).
        env = {"HOME": self.home, "PATH": self.path, "PM_HOSTS": "1",
               "PM_SECRETS": "file", "PM_CLAUDE_BIN": self.claude,
               "PM_CODEX_BIN": self.claude, "PM_INSIGHTS_AUTO": "0",
               "TMPDIR": os.environ.get("TMPDIR", "/tmp")}
        if who == "claude":
            env.update(CLAUDECODE="1", CLAUDE_CODE_SESSION_ID=self.claude_id)
        elif who == "codex":
            env.update(CODEX_THREAD_ID=self.codex_id)
        elif who.startswith("codex-sub"):
            # A Codex PM's sub-agent, briefed by the skill: its own thread
            # id, and its parent named (docs/hosts.md, "Sub-agents").
            env.update(CODEX_THREAD_ID="%s-%s" % (who, self.codex_id[:8]),
                       PM_PARENT_SESSION="codex:" + self.codex_id)
        elif who == "antigravity":
            env.update(ANTIGRAVITY_AGENT="1",
                       ANTIGRAVITY_CONVERSATION_ID=self.agy_id)
        return env

    def install(self, *flags, home=None):
        proc = subprocess.run(
            ["bash", os.path.join(ROOT, "install.sh")] + list(flags)
            + list(install_flags.FORCE),
            env={"HOME": home or self.home, "PATH": self.path}, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def run_pm(self, who, *argv, rc=0):
        pm = os.path.join(self.home, ".local", "bin", "pm")
        proc = subprocess.run([sys.executable, pm] + list(argv),
                              env=self.env(who), cwd=self.repo, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=60)
        if rc is not None:
            self.assertEqual(proc.returncode, rc, "%s: pm %s\n%s\n%s" % (
                who, " ".join(argv), proc.stdout, proc.stderr))
        return proc

    def j(self, who, *argv, rc=0):
        proc = self.run_pm(who, *(list(argv) + ["--json"]), rc=rc)
        return json.loads(proc.stdout)

    def db_path(self):
        return os.path.join(self.home, ".skillpm", "pm.db")

    def sql(self, statement, *params, db=None):
        conn = sqlite3.connect(db or self.db_path())
        try:
            with conn:
                return conn.execute(statement, params).fetchall()
        finally:
            conn.close()

    # ------------------------------------------------------------ setup

    def seed_project(self, preferred="claude-code"):
        """The user's setup at a terminal: the project, a second sprint,
        two tasks and the preferred PM."""
        self.run_pm("user", "project", "set", "--base", "main",
                    "--test-cmd", "true")
        self.run_pm("user", "sprint", "add", "Sprint 1")
        self.run_pm("user", "sprint", "start", "Sprint 1")
        self.run_pm("user", "sprint", "add", "Sprint 2")
        self.run_pm("user", "task", "add", "t-ui", "Restyle the header",
                    "--detail", "Done when work.txt is committed.",
                    "--label", "ui", "--priority", "P1")
        self.run_pm("user", "task", "add", "t-docs", "Fix the README",
                    "--detail", "Done when the typo is gone.",
                    "--priority", "P2")
        self.run_pm("user", "pm", "set", "--preferred", preferred)

    def add_models(self):
        cmd = [self.runner, "--record", self.record, "--model", "{model}",
               "--brief", "{brief_file}"]
        for name in ("fast", "slow", "gone"):
            self.run_pm("user", "model", "add", name, "--provider",
                        "command", "--model-id", name + "-id", "--runner",
                        "command", "--option", "command=" + json.dumps(cmd))

    def records(self):
        if not os.path.exists(self.record):
            return []
        with open(self.record) as f:
            return [json.loads(line) for line in f]

    def wait_worker(self, slug, n_records, timeout=20):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            ws = {w["slug"]: w for w in
                  self.j("claude", "worker", "ps")["workers"]}
            w = ws.get(slug)
            if w and w["status"] != "running" and \
                    len(self.records()) >= n_records:
                return w
            time.sleep(0.2)
        self.fail("worker for %s did not finish: %s" % (slug, ws))


class FreshInstallTest(StandaloneCase):
    """install.sh with each host flag into its own temp HOME: the host's
    link and the pm link reach the one install, and the installed pm
    finds the neutral home."""

    def test_each_host_flag(self):
        app_rel = os.path.join(".skillpm", "app")
        links = {"--claude": os.path.join(".claude", "skills", "pm"),
                 "--codex": os.path.join(".agents", "skills", "pm"),
                 "--antigravity": os.path.join(".gemini", "config",
                                               "plugins", "skillpm")}
        targets = {"--claude": os.path.join(app_rel, "skills", "pm"),
                   "--codex": os.path.join(app_rel, "skills", "pm"),
                   "--antigravity": app_rel}
        for flag, rel in links.items():
            with self.subTest(flag=flag):
                home = os.path.join(self.tmp, "home" + flag)
                os.makedirs(home)
                out = self.install(flag, home=home)
                self.assertIn("Linked", out)
                link = os.path.join(home, rel)
                self.assertEqual(os.readlink(link),
                                 os.path.join(home, targets[flag]))
                self.assertEqual(os.path.realpath(link), os.path.realpath(
                    os.path.join(ROOT, "skills", "pm")
                    if flag != "--antigravity" else ROOT))
                for other, orel in links.items():
                    if other != flag:
                        self.assertFalse(os.path.lexists(
                            os.path.join(home, orel)), other)
                pm = os.path.join(home, ".local", "bin", "pm")
                self.assertEqual(os.readlink(pm),
                                 os.path.join(home, app_rel, "bin", "pm"))
                env = dict(self.env(), HOME=home)
                proc = subprocess.run(
                    [sys.executable, pm, "home", "status", "--json"],
                    env=env, cwd=home, text=True, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, timeout=60)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                st = json.loads(proc.stdout)
                self.assertEqual((st["home"], st["source"]), (
                    os.path.join(os.path.realpath(home), ".skillpm"),
                    "fresh"))


class TwoHostsOneDatabaseTest(StandaloneCase):
    """A Claude Code session and a Codex session on one project and one
    database; the user prefers Claude Code."""

    def setUp(self):
        super().setUp()
        self.install()
        self.seed_project("claude-code")
        self.add_models()

    def test_preferred_pm_refusals_failover_and_demotion(self):
        # Codex connects first: with the preferred host not connected
        # yet, nothing stops it claiming; the user prefers Claude Code, so
        # make Claude Code connect first, as the user would expect.
        self.run_pm("claude", "status")
        res = self.j("codex", "pm", "claim", rc=1)
        self.assertFalse(res["won"])
        self.assertIn("preferred PM host (Claude Code) is connected",
                      res["reason"])
        res = self.j("claude", "pm", "claim")
        self.assertEqual((res["won"], res["how"]), (True, "preferred"))
        res = self.j("codex", "pm", "claim", rc=1)
        self.assertIn("Claude Code session %s holds it" % self.claude_id[:8],
                      res["reason"])
        # A third host, Antigravity, is refused the same way.
        res = self.j("antigravity", "pm", "claim", rc=1)
        self.assertIn("Claude Code session", res["reason"])
        self.assertIn("is for the PM of demo", self.run_pm(
            "antigravity", "sprint", "close", rc=2).stderr)
        st = self.j("codex", "pm", "status")
        self.assertEqual((st["pm"]["host"], st["you"]["is_pm"],
                          st["preferred"]), ("claude-code", False,
                                             "claude-code"))
        self.assertEqual(sorted(s["host"] for s in st["connected"]),
                         ["antigravity", "claude-code", "codex"])

        # Codex is refused every PM-only command, and nothing changes.
        self.assertEqual(set(PM_ONLY_ARGV), set(pm_gate.PM_ONLY))
        parser = cli.build_parser([], plugins=False)
        events = self.sql("SELECT COUNT(*) FROM events")[0][0]
        for handler, argvs in sorted(PM_ONLY_ARGV.items()):
            for argv in argvs:
                argv = [a.replace("{brief}", self.brief) for a in argv]
                with self.subTest(command=" ".join(argv)):
                    args = parser.parse_args(argv)
                    self.assertEqual(pm_gate.handler_name(args.func), handler)
                    self.assertEqual(pm_gate.rule_for(args), pm_gate.PM_ONLY[handler][:2])
                    proc = self.run_pm("codex", *argv, rc=2)
                    assert_pm_refusal(self, handler, proc.stderr,
                                      "is for the PM of demo", "Claude Code session")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM events")[0][0],
                         events)
        self.assertEqual(self.sql(
            "SELECT status FROM sprints WHERE name = 'Sprint 2'"),
            [("planned",)])
        self.assertEqual(self.records(), [])

        # ... and still works as a worker or observer.
        for argv in WORKER_ARGV:
            with self.subTest(command=" ".join(argv)):
                self.run_pm("codex", *argv)
        self.assertEqual(self.j("codex", "task", "show", "t-docs")["status"],
                         "in_progress")

        # Claude Code goes quiet for longer than the stale window: the
        # next claim by Codex takes the role over.
        old = _ago(120)
        self.sql("UPDATE host_sessions SET last_seen = ? WHERE host ="
                 " 'claude-code'", old)
        self.sql("UPDATE pm_roles SET since = ?", old)
        res = self.j("codex", "pm", "claim")
        self.assertEqual((res["won"], res["how"]), (True, "stale"))
        self.assertEqual(res["replaced"]["host"], "claude-code")
        proc = self.run_pm("codex", "sprint", "close")
        self.assertNotIn("is for the PM", proc.stderr)

        # Claude Code comes back: told once that it was replaced, it
        # claims as the preferred host and Codex is demoted.
        proc = self.run_pm("claude", "status")
        self.assertIn("this session is no longer the PM of demo",
                      proc.stderr)
        self.assertIn("Claude Code is the preferred PM host: run `pm pm "
                      "claim` to take the role back", proc.stderr)
        self.assertNotIn("no longer the PM",
                         self.run_pm("claude", "status").stderr)
        res = self.j("claude", "pm", "claim")
        self.assertEqual((res["won"], res["how"], res["replaced"]["host"]),
                         (True, "preferred", "codex"))
        proc = self.run_pm("codex", "task", "show", "t-docs")
        self.assertIn("this session is no longer the PM of demo",
                      proc.stderr)
        self.assertIn("Act as a worker or observer", proc.stderr)
        proc = self.run_pm("codex", "sprint", "start", "Sprint 2", rc=2)
        self.assertIn("is for the PM of demo", proc.stderr)
        kinds = [r[0] for r in self.sql(
            "SELECT kind FROM events WHERE kind LIKE 'pm\\_%' ESCAPE '\\'"
            " ORDER BY id")]
        self.assertEqual(kinds, ["pm_claim", "pm_demote", "pm_claim",
                                 "pm_demote", "pm_claim"])

    def test_prefs_cannot_change_the_pm_settings_for_agents(self):
        for who in ("claude", "codex"):
            for argv in (("prefs", "set", "hosts.preferred_pm", "codex"),
                         ("prefs", "unset", "hosts.pm_stale_minutes"),
                         ("prefs", "set", "launch.squad.web", "{}")):
                with self.subTest(who=who, argv=argv):
                    proc = self.run_pm(who, *argv, rc=2)
                    self.assertIn("pm pm set" if argv[2].startswith(
                        "hosts.") else "launch claim", proc.stderr)
        self.assertEqual(self.j("user", "pm", "status")["preferred"],
                         "claude-code")
        # The user at a terminal still can.
        self.run_pm("user", "prefs", "set", "hosts.preferred_pm", "codex")
        self.assertEqual(self.j("user", "pm", "status")["preferred"],
                         "codex")

    def test_routing_and_the_knowledge_base_reach_the_worker(self):
        self.j("claude", "pm", "claim")
        # Rules, edited by the PM: rule 1 names a model that is then
        # removed, rule 2 sends ui tasks to "fast".
        self.run_pm("claude", "route", "rule", "add", "--label", "ui",
                    "--model", "gone")
        self.run_pm("claude", "route", "rule", "add", "--label", "ui",
                    "--model", "fast")
        self.run_pm("user", "model", "remove", "gone")
        self.run_pm("user", "model", "update", "fast", "--option",
                    'host_alias={"codex": "gpt-5-codex"}')
        self.run_pm("user", "kb", "add", "header-flicker",
                    "The header flickers on poll", "--summary",
                    "Re-render only changed nodes.", "--link", "t-ui")

        r = self.j("claude", "route", "t-ui")
        self.assertEqual((r["model"], r["by"]), ("fast", "rule"))
        self.assertTrue(any("rule 1 (label ui) skipped: model gone was "
                            "removed" in w for w in r["warnings"]), r)
        # In Codex the routed model maps to its own name.
        hc = self.j("codex", "route", "t-ui")["hosts"]["codex"]
        self.assertEqual((hc["available"], hc["model"]),
                         (True, "gpt-5-codex"))

        # The PM launches the worker: the routed model, its runner, and
        # the knowledge base's brief in the worker's prompt.
        d = self.j("claude", "worker", "launch", "t-ui", "--brief",
                   self.brief)
        self.assertEqual((d["model"], d["runner"], d["routed_by"]),
                         ("fast", "command", "rule 2"))
        self.assertGreater(d["kb_chars"], 0)
        self.wait_worker("t-ui", 1)
        rec = self.records()[0]
        self.assertEqual(rec["argv"][rec["argv"].index("--model") + 1],
                         "fast-id")
        self.assertIn("The header flickers on poll", rec["brief"])
        self.assertIn("Do the task.", rec["brief"])
        self.assertEqual(rec["worker_task"], "t-ui")
        self.assertEqual(rec["markers"], [])  # the host's markers dropped
        run, = self.j("claude", "run", "list", "t-ui")["runs"]
        self.assertEqual(run["outcome"], "ok")

        # A model set on the task wins over the rule.
        self.run_pm("codex", "task", "update", "t-ui", "--model", "slow")
        r = self.j("codex", "route", "t-ui")
        self.assertEqual((r["model"], r["by"]), ("slow", "task"))
        hc = r["hosts"]["codex"]
        self.assertEqual((hc["available"], hc["worker_launch"]),
                         (False, True))
        d = self.j("claude", "worker", "launch", "t-ui", "--brief",
                   self.brief)
        self.assertEqual((d["model"], d["routed_by"]), ("slow", "task"))
        self.wait_worker("t-ui", 2)
        rec = self.records()[1]
        self.assertEqual(rec["argv"][rec["argv"].index("--model") + 1],
                         "slow-id")
        runs = self.j("claude", "run", "list", "t-ui")["runs"]
        self.assertEqual([(x["model"], x["routed_by"]) for x in runs],
                         [("fast", "rule 2"), ("slow", "task")])


class CodexPmWithSubagentsTest(StandaloneCase):
    """A Codex PM (the user prefers Codex) runs two sub-agents briefed
    with PM_PARENT_SESSION: they work as workers, are refused the PM's
    commands, show under the PM, and keep its role from going stale while
    it waits; a Claude Code session can't take the role meanwhile."""

    def setUp(self):
        super().setUp()
        self.install()
        self.seed_project("codex")

    def test_subagents_act_for_the_pm(self):
        res = self.j("codex", "pm", "claim")
        self.assertEqual((res["won"], res["how"]), (True, "preferred"))
        self.run_pm("claude", "status")
        # The sub-agents work as workers...
        for who in ("codex-sub1", "codex-sub2"):
            res = self.j(who, "pm", "claim")
            self.assertEqual((res["won"], res["role"]), (None, "subagent"))
            for argv in WORKER_ARGV:
                with self.subTest(who=who, command=" ".join(argv)):
                    proc = self.run_pm(who, *argv)
                    self.assertNotIn("ignored", proc.stderr)
        # ... and are refused every PM-only command, --force-pm or not.
        events = self.sql("SELECT COUNT(*) FROM events")[0][0]
        for handler, argvs in sorted(PM_ONLY_ARGV.items()):
            for argv in argvs:
                argv = [a.replace("{brief}", self.brief) for a in argv]
                for extra in ((), ("--force-pm",)):
                    with self.subTest(command=" ".join(argv + list(extra))):
                        proc = self.run_pm("codex-sub1", *(argv + list(extra)),
                                           rc=2)
                        assert_pm_refusal(self, handler, proc.stderr, "is for the PM",
                                          "a sub-agent of Codex session %s" % self.codex_id[:8])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM events")[0][0],
                         events)
        # One Codex row, the PM's, with its two sub-agents under it.
        # Connected means seen in the last 10 minutes of wall-clock time,
        # and codex-sub2 was last seen before the refusals above: a machine
        # that sleeps (15 minutes on 2026-12-01) or crawls through them
        # left only codex-sub1, which they kept fresh. The window is wide
        # for this listing, and back to its default for the claims below.
        self.run_pm("user", "pm", "set", "--connected-minutes",
                    str(hosts.MINUTES_RANGE[1]))
        st = self.j("user", "pm", "status")
        codex = [s for s in st["connected"] if s["host"] == "codex"]
        self.assertEqual([(s["session"], s["is_pm"]) for s in codex],
                         [(self.codex_id, True)])
        self.assertEqual(sorted(c["session"][:10] for c in
                                codex[0]["subagents"]),
                         ["codex-sub1", "codex-sub2"])
        out = self.run_pm("user", "host", "list").stdout
        self.assertIn("Codex session %s  (PM)" % self.codex_id[:8], out)
        self.assertEqual(out.count("  sub-agent codex-su"), 2)
        self.run_pm("user", "pm", "set", "--connected-minutes",
                    str(hosts.CONNECTED_MINUTES))

        # The PM waits 90 minutes on them; a sub-agent's command keeps
        # its role fresh, so Claude Code's claim is refused.
        old = _ago(90)
        self.sql("UPDATE host_sessions SET last_seen = ? WHERE host ="
                 " 'codex'", old)
        self.sql("UPDATE pm_roles SET since = ?", old)
        self.run_pm("codex-sub1", "comment", "add", "t-docs", "--author",
                    "worker", "still working")
        res = self.j("claude", "pm", "claim", rc=1)
        self.assertIn("Codex session %s holds it" % self.codex_id[:8],
                      res["reason"])
        self.assertIn("is for the PM of demo", self.run_pm(
            "claude", "sprint", "close", rc=2).stderr)
        # The PM itself carries on.
        self.run_pm("codex", "sprint", "close")

        # A sub-agent briefed with the wrong id counts as itself.
        env = self.env("codex-sub3")
        env["PM_PARENT_SESSION"] = "codex:not-the-pm"
        pm = os.path.join(self.home, ".local", "bin", "pm")
        proc = subprocess.run([sys.executable, pm, "status"], env=env,
                              cwd=self.repo, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("PM_PARENT_SESSION is ignored", proc.stderr)


class MigrationThenBothHostsTest(StandaloneCase):
    """Data from before pm had a home of its own, in ``~/.claude/pm`` of the
    same temp HOME: both hosts work on it, the user migrates, and both
    carry on in ``~/.skillpm`` with the same role."""

    def test_migrate_then_continue(self):
        old = os.path.join(self.home, ".claude", "pm")
        os.makedirs(old)
        # An older pm wrote this home: point a pm at it the old way.
        env = dict(self.env(), PM_DB=os.path.join(old, "pm.db"),
                   PM_HOME=old)
        proc = subprocess.run(
            [sys.executable, os.path.join(ROOT, "bin", "pm"), "project",
             "set", "--base", "main"], env=env, cwd=self.repo, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = self.install()
        self.assertIn("your data is still in ~/.claude/pm", out)

        self.seed_project("claude-code")  # pm finds the old home
        st = self.j("user", "home", "status")
        self.assertEqual((st["source"], st["state"]), ("old", "old"))
        self.assertTrue(self.j("claude", "pm", "claim")["won"])
        self.run_pm("codex", "task", "move", "t-docs", "in_progress",
                    "--owner", "worker")

        self.run_pm("user", "home", "migrate", "--dry-run")
        self.run_pm("user", "home", "migrate")
        st = self.j("user", "home", "status")
        self.assertEqual((st["home"], st["state"]), (
            os.path.join(os.path.realpath(self.home), ".skillpm"),
            "migrated"))
        self.assertNotIn("your data is still in", self.install())

        # Both sessions carry on: the role, tasks and gate came along.
        st = self.j("user", "pm", "status")
        self.assertEqual((st["pm"]["host"], st["pm"]["session"]),
                         ("claude-code", self.claude_id))
        self.run_pm("codex", "comment", "add", "t-docs", "--author",
                    "worker", "still here after the move")
        self.assertIn("is for the PM of demo", self.run_pm(
            "codex", "sprint", "close", rc=2).stderr)
        self.run_pm("claude", "sprint", "close")
        self.assertEqual(self.sql(
            "SELECT status FROM sprints WHERE name = 'Sprint 1'"),
            [("closed",)])
        self.assertEqual(self.j("claude", "task", "show", "t-docs")["status"],
                         "in_progress")
        # The old database refuses writes.
        proc = subprocess.run(
            [sys.executable, os.path.join(ROOT, "bin", "pm"), "task", "add",
             "t-x", "x"], env=env, cwd=self.repo, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertNotEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
