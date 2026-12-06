"""pm starts a real agent only in a real setup (task
no-real-agent-from-a-temp-home; pmtool/agent_guard.py, docs/agent-guard.md).

No real agent is ever started here. The "real" binary is a fake named
``claude`` (or ``codex``) first on a temp ``PATH`` that only writes a
marker file; ``PM_CLAUDE_BIN`` and ``PM_CODEX_BIN`` are unset, as in a
worker's temp project before the brief set them. Every launch site is
refused (the marker must not exist), the same launch goes through when
the binary is named with ``PM_CLAUDE_BIN``, and through for a simulated
real install (nothing temporary, a plain clone's code). ``pm sprint
close`` still closes. A walk over pmtool finds every process pm starts,
so a new launch site that skips the guard fails here.
"""

import ast
import json
import os
import signal
import sys
import tempfile
import unittest
from unittest import mock

from pmtool import agent_guard, cli, db, squad_runtime
from tests import test_insights_ask as tia
from tests import test_insights_run as tir
from tests import test_request_assistant as tra
from tests import test_roadmap_run as trr
from tests import test_squad_runtime as tsr
from tests import test_worker_runtime as twr

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PMTOOL = os.path.join(ROOT, "pmtool")

MARKER_SCRIPT = """#!/bin/sh
echo "$0 $*" >> "%s"
exit 0
"""
REFUSED = "pm did not start the real "


class MarkerAgents:
    """Mixin: fake ``claude`` and ``codex`` first on PATH that write
    ``self.marker``; no ``PM_CLAUDE_BIN``/``PM_CODEX_BIN``, no override,
    no agent marker. Call after the fixture's own setUp."""

    def setup_markers(self):
        d = tempfile.mkdtemp(prefix="agent-guard-")
        self.addCleanup(lambda: __import__("shutil").rmtree(d, True))
        self.marker_dir = os.path.join(d, "path")
        os.makedirs(self.marker_dir)
        self.marker = os.path.join(d, "started.txt")
        for name in ("claude", "codex"):
            p = os.path.join(self.marker_dir, name)
            with open(p, "w") as f:
                f.write(MARKER_SCRIPT % self.marker)
            os.chmod(p, 0o755)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for k in (agent_guard.CLAUDE_ENV, agent_guard.CODEX_ENV,
                  agent_guard.OVERRIDE_ENV, "PM_AGENT", "CLAUDECODE",
                  "ANTIGRAVITY_AGENT", "CODEX_THREAD_ID"):
            os.environ.pop(k, None)
        os.environ["PATH"] = self.marker_dir + os.pathsep + \
            os.environ.get("PATH", "")
        self.real_claude = os.path.join(self.marker_dir, "claude")
        self.real_codex = os.path.join(self.marker_dir, "codex")

    def started(self):
        return os.path.exists(self.marker)

    def assertNotStarted(self):
        self.assertFalse(self.started(), "a default-named agent started")

    def real_install(self):
        """Patches making this look like the user's real setup: nothing is
        in a temporary folder, the code is a plain clone's."""
        clone = tempfile.mkdtemp(prefix="agent-guard-clone-")
        self.addCleanup(lambda: __import__("shutil").rmtree(clone, True))
        os.makedirs(os.path.join(clone, ".git"))
        for p in (mock.patch.object(agent_guard, "temp_roots",
                                    return_value=[]),
                  mock.patch.object(agent_guard, "running_checkout",
                                    return_value=clone)):
            p.start()
            self.addCleanup(p.stop)

    def wait_marker(self, timeout=15):
        import time
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.started():
                return True
            time.sleep(0.05)
        return False


# ---------------------------------------------------------------- the rule

class AgentGuardRuleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="agent-rule-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, True))
        self.exe = "/usr/local/bin/claude"
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for k in ("PM_AGENT", "CLAUDECODE", "ANTIGRAVITY_AGENT",
                  "CODEX_THREAD_ID"):
            os.environ.pop(k, None)

    def clone(self, linked=False):
        c = os.path.join(self.tmp, "clone-%s" % linked)
        os.makedirs(os.path.join(c, "pmtool"), exist_ok=True)
        if linked:
            with open(os.path.join(c, ".git"), "w") as f:
                f.write("gitdir: /somewhere/.git/worktrees/x\n")
        else:
            os.makedirs(os.path.join(c, ".git"), exist_ok=True)
        return c

    def real_env(self, **extra):
        env = {"HOME": "/Users/someone"}
        env.update(extra)
        return env

    def problem(self, env, checkout=None, roots=None):
        with mock.patch.object(agent_guard, "temp_roots",
                               return_value=[self.tmp] if roots is None
                               else roots):
            return agent_guard.problem(self.exe, agent_guard.CLAUDE_ENV,
                                       env, checkout or self.clone())

    def test_a_temp_home_is_refused(self):
        for name in ("HOME", "PM_HOME", "PM_DB"):
            env = self.real_env(**{name: os.path.join(self.tmp, "x")})
            why = self.problem(env)
            self.assertTrue(why.startswith(REFUSED + "claude"), why)
            self.assertIn("its %s (%s) is in a temporary folder"
                          % (name, os.path.join(self.tmp, "x")), why)
            self.assertIn("set PM_ALLOW_REAL_AGENT=1 at your own terminal",
                          why)

    def test_the_sentence(self):
        why = self.problem(self.real_env(HOME=os.path.join(self.tmp, "h")))
        self.assertEqual(why, (
            "pm did not start the real claude (/usr/local/bin/claude): its "
            "HOME (%s/h) is in a temporary folder, so this is not your real "
            "setup; to start it anyway, set PM_ALLOW_REAL_AGENT=1 at your "
            "own terminal" % self.tmp))

    def test_a_linked_worktree_is_refused_a_plain_clone_is_not(self):
        wt = self.clone(linked=True)
        why = self.problem(self.real_env(), wt)
        self.assertIn("its code runs from the git worktree %s" % wt, why)
        self.assertIsNone(self.problem(self.real_env(), self.clone()))

    def test_the_installed_worktree_is_not_refused(self):
        wt = self.clone(linked=True)
        home = os.path.join(self.tmp, "userhome")
        os.makedirs(os.path.join(home, ".skillpm"))
        os.symlink(wt, os.path.join(home, ".skillpm", "app"))
        self.assertIsNone(self.problem(self.real_env(HOME=home), wt,
                                       roots=[]))

    def test_the_user_real_setup_is_not_refused(self):
        # The real install: ~/.skillpm/app links the main checkout (a
        # plain clone), HOME is the user's, PM_HOME unset or a real folder.
        self.assertIsNone(self.problem(self.real_env()))
        self.assertIsNone(self.problem(self.real_env(
            PM_HOME="/Users/someone/pmdata",
            PM_DB="/Users/someone/pmdata/pm.db")))

    def test_a_named_binary_is_the_callers_choice(self):
        env = self.real_env(HOME=os.path.join(self.tmp, "h"),
                            PM_CLAUDE_BIN="claude")
        self.assertIsNone(self.problem(env))
        with mock.patch.object(agent_guard, "temp_roots",
                               return_value=[self.tmp]):
            self.assertIsNone(agent_guard.problem(
                self.exe, None, dict(HOME=os.path.join(self.tmp, "h"))))

    def test_the_override_is_the_users_alone(self):
        env = self.real_env(HOME=os.path.join(self.tmp, "h"),
                            PM_ALLOW_REAL_AGENT="1")
        with mock.patch("sys.stderr") as err:
            self.assertIsNone(self.problem(env))
        self.assertIn("PM_ALLOW_REAL_AGENT=1 is set", "".join(
            c.args[0] for c in err.write.call_args_list))
        os.environ["CLAUDECODE"] = "1"
        why = self.problem(env)
        self.assertIn("PM_ALLOW_REAL_AGENT=1 is only for you at your own "
                      "terminal, and CLAUDECODE is set", why)
        os.environ.pop("CLAUDECODE")
        self.assertIsNotNone(self.problem(dict(env, PM_ALLOW_REAL_AGENT="yes")))

    def test_temp_roots_cover_the_system_temp_folder(self):
        roots = agent_guard.temp_roots()
        self.assertIn(os.path.realpath(tempfile.gettempdir()), roots)
        self.assertTrue(agent_guard._inside(self.tmp, roots))
        self.assertFalse(agent_guard._inside(ROOT, roots)
                         and not ROOT.startswith(tuple(roots)))

    def test_not_found_is_not_a_refusal(self):
        with mock.patch.dict(os.environ, {"HOME": self.tmp}):
            self.assertIsNone(agent_guard.which(
                "no-such-agent-binary-xyz", agent_guard.CLAUDE_ENV))

    def test_the_spawn_refuses_an_unguarded_argv(self):
        log = os.path.join(self.tmp, "log")
        with self.assertRaises(cli.PMError) as cm:
            squad_runtime._spawn([sys.executable, "-c", "pass"], self.tmp,
                                 log, log, dict(os.environ))
        self.assertIn("did not go through pm's agent guard", str(cm.exception))
        self.assertFalse(os.path.exists(log))


# ---------------------------------------------------------------- the walk

# Every process pm starts that is not an agent, and why. A new process
# start fails the walk below until it is listed here or goes through
# squad_runtime._spawn (whose argv must hold an agent_guard.which path).
NOT_AGENTS = {
    ("board_refresh.py", "refresh_fresh"): "pm serve --refresh (pm itself)",
    ("checkout_lock.py", "git_dir"): "git",
    ("codex_preflight.py", "_run"):
        "codex login status / --version / debug models: no session "
        "(agent_guard.which)",
    ("gitops.py", "_git_once"): "git",
    ("gitops.py", "push_branch"): "git",
    ("gitops.py", "run_tests_in_worktree"): "the project's test command",
    ("gitops.py", "_run_cmd"): "the project's test command",
    ("init_repo.py", "_git"): "git",
    ("insights_check.py", "Repo._git"): "git",
    ("insights_run.py", "_git"): "git",
    ("kb_cli.py", "_commit"): "git",
    ("plugin_suggest_arrive.py", "_git"): "git (ls-tree and cat-file)",
    ("plugins/builtin/hooks-bridge/bridge.py", "run_command"):
        "a hook command the user wrote in hooks.json",
    ("request_wait.py", "_ppid_of"): "ps",
    ("request_wait_code.py", "_probe"): "pm itself (the new code's check)",
    ("request_wait_code.py", "follow"): "pm itself (re-exec)",
    ("secrets_store.py", "KeychainBackend._run"): "macOS security",
    ("source_process.py", "_supervise"): "the source program in its own process group",
    ("source_run.py", "fixed_process"): "isolated interpreter for source fetch and map",
    ("serve_handover.py", "Watcher.handover"): "pm serve (pm itself)",
    ("server.py", "_spawn"): "pm serve (pm itself)",
    ("squad_reach.py", "_spawn_detached"):
        "pm squad wake (pm itself; its resume goes through the guard)",
    ("squad_runtime.py", "ps_command"): "ps",
    ("squad_runtime.py", "ps_commands"): "ps",
    ("squad_runtime.py", "ps_started"): "ps",
    ("skill_runtime.py", "_run_model"):
        "a saved job's runner, inside the wrapper squad_runtime._spawn "
        "started with the binary agent_guard.which approved; source jobs also recheck its certified profile",
    ("skill_schedule_install.py", "_run"):
        "launchctl or systemctl for the scheduler's timer: the real ones only "
        "as the installed pm for the account's own home, fakes in tests",
    ("update.py", "_run"): "git",
    ("update.py", "_ssh_configured"): "git",
    ("update.py", "_relink"): "install.sh",
    ("update.py", "apply_in_new_process"): "pm update (pm itself)",
    ("worker_wrap.py", "main"):
        "the wrapped binary, which squad_runtime._spawn's guard approved",
    ("worker_wrap.py", "_callback"):
        "pm squad wake or the worker completion callback (pm itself)",
    ("worker_wrap.py", "_start_watchdog"): "fork of the wrapper",
    ("worker_wrap.py", "_check"):
        "a capped Codex lead's cost check, lead_cost_check.py (pm itself)",
}
AGENT_START = ("squad_runtime.py", "_spawn")
STARTS = {
    "subprocess": {"Popen", "run", "call", "check_call", "check_output",
                   "getoutput", "getstatusoutput"},
    "os": {"system", "popen", "fork", "forkpty", "posix_spawn",
           "posix_spawnp"} | {"exec" + s for s in (
               "l", "le", "lp", "lpe", "v", "ve", "vp", "vpe")} | {
           "spawn" + s for s in ("l", "le", "lp", "lpe", "v", "ve", "vp",
                                 "vpe")},
}


_PARSED = []


def modules():
    """``(path under pmtool/, ast)`` of every module, parsed once."""
    if not _PARSED:
        for root, dirs, files in os.walk(PMTOOL):
            dirs[:] = [d for d in dirs if d not in ("static", "__pycache__")]
            for fn in sorted(files):
                if fn.endswith(".py"):
                    path = os.path.join(root, fn)
                    with open(path, encoding="utf-8") as f:
                        _PARSED.append((os.path.relpath(path, PMTOOL),
                                        ast.parse(f.read())))
    return list(_PARSED)


def calls(tree):
    """``(qualified function name, ast.Call)`` for every call."""
    def walk(node, stack):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef,
                               ast.ClassDef)):
                yield from walk(ch, stack + [ch.name])
                continue
            if isinstance(ch, ast.Call):
                yield ".".join(stack) or "<module>", ch
            yield from walk(ch, stack)
    yield from walk(tree, [])


def dotted(func):
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return func.value.id + "." + func.attr
    if isinstance(func, ast.Name):
        return func.id
    return None


class AgentGuardWalkTest(unittest.TestCase):
    def test_every_process_start_is_known(self):
        found = set()
        for rel, tree in modules():
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module in (
                        "subprocess", "os"):
                    names = {a.name for a in node.names}
                    self.assertFalse(
                        names & STARTS[node.module], "%s imports %s from %s:"
                        " call it as %s.NAME so this walk sees it"
                        % (rel, names & STARTS[node.module], node.module,
                           node.module))
            for fn, call in calls(tree):
                name = dotted(call.func) or ""
                mod, _, attr = name.partition(".")
                if attr in STARTS.get(mod, ()):
                    found.add((rel, fn))
        new = found - set(NOT_AGENTS) - {AGENT_START}
        self.assertFalse(new, "a process start pm doesn't know: if it starts"
                         " an agent, go through squad_runtime._spawn with a "
                         "binary from agent_guard.which; else list it in "
                         "NOT_AGENTS with what it starts")
        self.assertIn(AGENT_START, found)
        self.assertFalse(set(NOT_AGENTS) - found, "stale NOT_AGENTS entries")

    def test_every_agent_launch_asks_the_guard(self):
        sites = []
        for rel, tree in modules():
            by_fn = {}
            for fn, call in calls(tree):
                by_fn.setdefault(fn, []).append(dotted(call.func) or "")
            for fn, names in by_fn.items():
                spawns = [n for n in names if n in (
                    "sr._spawn", "squad_runtime._spawn") or (
                    rel == "squad_runtime.py" and n == "_spawn")]
                if spawns:
                    sites.append((rel, fn))
                    self.assertIn("agent_guard.which", names,
                                  "%s %s starts an agent without "
                                  "agent_guard.which" % (rel, fn))
        self.assertEqual(sorted(sites), sorted([
            ("assistant.py", "_spawn_locked"),
            ("insights_ask_run.py", "_spawn"),
            ("insights_run.py", "_spawn"),
            ("roadmap_run.py", "_spawn"),
            ("skill_draft_run.py", "_spawn"),
            ("skill_runtime.py", "_spawn_segment"),
            ("squad_runtime.py", "_run"),
            ("worker_runtime.py", "cmd_launch"),
        ]))

    def test_only_the_guard_resolves_an_agent_binary(self):
        for rel, tree in modules():
            for fn, call in calls(tree):
                if dotted(call.func) != "shutil.which" or not call.args:
                    continue
                src = ast.dump(call.args[0])
                for agent in ("claude_bin", "codex_bin", "argv"):
                    self.assertFalse(
                        agent in src and rel not in (
                            "agent_guard.py", "model_registry.py") and
                        (rel, fn) != ("worker_runtime.py", "cmd_launch"),
                        "%s %s resolves an agent binary with shutil.which"
                        % (rel, fn))


# ---------------------------------------------------------------- each site

class SquadLaunchGuardTest(MarkerAgents, tsr.SquadRuntimeCase):
    def setUp(self):
        super().setUp()
        self.setup_markers()

    def test_refused_from_a_temp_home(self):
        _, err = self.pfail("squad", "launch", "api")
        self.assertIn(REFUSED + "claude (%s)" % self.real_claude, err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(self.pj("squad", "show", "api")["status"], "idle")
        _, err = self.pfail("squad", "resume", "api")
        self.assertNotStarted()

    def test_dry_run_is_unaffected(self):
        d = self.pj("squad", "launch", "api", "--dry-run")
        self.assertTrue(d["dry_run"])
        self.assertNotStarted()

    def test_named_binary_starts(self):
        os.environ["PM_CLAUDE_BIN"] = self.real_claude
        d = self.pj("squad", "launch", "api")
        self.pids.append(d["pid"])
        self.assertTrue(self.wait_marker())

    def test_simulated_real_install_starts(self):
        self.real_install()
        d = self.pj("squad", "launch", "api")
        self.pids.append(d["pid"])
        self.assertTrue(self.wait_marker())


class WorkerLaunchGuardTest(MarkerAgents, twr.WorkerCase):
    def setUp(self):
        super().setUp()
        self.setup_markers()

    def test_claude_runner_refused(self):
        _, err = self.pfail("worker", "launch", "t1", "--brief", self.brief,
                            "--model", "sonnet", "--runner", "claude")
        self.assertIn(REFUSED + "claude", err)
        self.assertEqual(self.pj("worker", "ps")["workers"], [])
        self.assertNotStarted()

    def test_codex_runner_refused(self):
        self.pm("model", "add", "gpt", "--preset", "openai", "--model-id",
                "gpt-5-codex")
        _, err = self.pfail("worker", "launch", "t1", "--brief", self.brief,
                            "--model", "gpt")
        self.assertIn(REFUSED + "codex (%s)" % self.real_codex, err)
        self.assertNotStarted()

    def test_dry_run_is_unaffected(self):
        d = self.pj("worker", "launch", "t1", "--brief", self.brief,
                    "--model", "sonnet", "--runner", "claude", "--dry-run")
        self.assertTrue(d["exe_found"])
        self.assertNotStarted()

    def test_named_binary_starts(self):
        os.environ["PM_CODEX_BIN"] = self.real_codex
        self.pm("model", "add", "gpt", "--preset", "openai", "--model-id",
                "gpt-5-codex")
        d = self.pj("worker", "launch", "t1", "--brief", self.brief,
                    "--model", "gpt")
        self.pids.append(d["pid"])
        self.assertTrue(self.wait_marker())

    def test_a_models_own_command_starts(self):
        # The fixture's model `local` runs options.command: its choice.
        d = self.launch()
        self.assertTrue(self.wait_for(self.records))
        self.assertTrue(d["pid"])


class AssistantGuardTest(MarkerAgents, tra.CLICase):
    def setUp(self):
        super().setUp()
        self.setup_markers()

    def test_refused_and_said_on_the_request(self):
        rid = self.add("rename the Done lane to Shipped")
        v = self.pj("request", "show", str(rid))
        self.assertEqual(v["failure"]["reason"], "start")
        self.assertIn(REFUSED + "claude", v["failure"]["detail"])
        self.assertNotStarted()

    def test_simulated_real_install_starts(self):
        self.real_install()
        self.add("rename the Done lane to Shipped")
        self.assertTrue(self.wait_marker())


class RoadmapGuardTest(MarkerAgents, trr.Base):
    def setUp(self):
        super().setUp()
        self.setup_markers()

    def test_refused_and_said_on_the_run(self):
        self.vision("Offline first.")
        r = self.propose()
        self.assertEqual((r["state"], r["reason"]), ("failed", "start"))
        self.assertIn(REFUSED + "claude", r["detail"])
        self.assertNotStarted()


class InsightsGuardTest(MarkerAgents, tir.Seeded):
    def setUp(self):
        super().setUp()
        self.setup_markers()

    def test_write_refused(self):
        r = self.write()
        self.assertEqual(r["state"], "failed")
        self.assertTrue(r["reason"].startswith(
            "it was not started: " + REFUSED + "claude"), r["reason"])
        self.assertNotStarted()

    def test_sprint_close_still_closes(self):
        self.ok(*self.P, "sprint", "start", "Sprint 24", "--out-of-order")
        rc, out, err = self.run_pm(*self.P, "sprint", "close")
        self.assertEqual(rc, 0, err)
        self.assertNotIn("Traceback", out + err)
        self.assertIn("  insights: not started: " + REFUSED + "claude", out)
        self.assertNotIn("warning: insights", out)
        sprints = self.j(*self.P, "sprint", "list")
        rows = sprints["sprints"] if isinstance(sprints, dict) else sprints
        s24 = [s for s in rows if s["name"] == "Sprint 24"][0]
        self.assertEqual(s24["status"], "closed")
        self.assertNotStarted()

    def test_sprint_close_with_a_named_binary_starts(self):
        os.environ["PM_CLAUDE_BIN"] = self.real_claude
        self.ok(*self.P, "sprint", "start", "Sprint 24", "--out-of-order")
        out = self.ok(*self.P, "sprint", "close")
        self.assertIn("insights: the analyst is writing insights", out)
        self.assertTrue(self.wait_marker())

    def test_simulated_real_install_starts(self):
        self.real_install()
        r = self.write()
        self.assertEqual(r["state"], "running")
        self.assertTrue(self.wait_marker())


class InsightsAskGuardTest(MarkerAgents, tia.Asking):
    def setUp(self):
        super().setUp()
        self.setup_markers()

    def test_ask_refused(self):
        q = self.ask()
        self.assertEqual(q["state"], "failed")
        self.assertNotStarted()
        conn = db.connect()
        self.addCleanup(conn.close)
        from pmtool import insights_ask_run as qr
        self.assertEqual(qr.launch_info(tia.P, q["id"])["failure"],
                         "refused")


if __name__ == "__main__":
    unittest.main()
