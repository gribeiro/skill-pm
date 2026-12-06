"""Every place pm reads ``ps``, or tells a live process from a gone one
by its pid, is listed here with what "no answer" means there
(worker-wrapper-alive-reads-unknown-as-dead).

``ps`` gives three answers (:func:`pmtool.squad_runtime.ps_command`):
the command line, "no such process", or no answer (it failed, timed out,
or printed only ``(Python)`` on a loaded macOS machine: kb
``ps-args-unread-reads-as-dead``). No answer means "check again", never
"dead": read as dead it failed running worker, Insights and request runs
as lost. Where a caller turns the three answers into two, it says which
way no answer goes and why; a new caller fails the walk until it is
classified here.

``os.kill(pid, 0)`` is the other way pm asks: it answers for sure
(ProcessLookupError is gone; anything else, there). Those functions are
listed too, so a new one is looked at.

The scripts under scripts/ follow the same rule (ps-rule-leftovers):
every direct ps call is listed in :data:`SCRIPT_PS_RUNS` and every
reader of its answers in :data:`SCRIPT_CALLERS`. scripts/qa/ (and tests/qa/,
docs/qa/) belong to the QA squad and are not walked here.
"""

import ast
import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from pmtool import squad_reach, squads

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PMTOOL = os.path.join(ROOT, "pmtool")

# Who may run ps itself. Everyone else asks squad_runtime.
PS_RUNS = {
    ("squad_runtime.py", "ps_command"): "one pid: ok, gone or unknown",
    ("squad_runtime.py", "ps_commands"): "many pids in one call, the same",
    ("squad_runtime.py", "ps_started"):
        "one pid's start time: ok, gone or unknown",
    ("request_wait.py", "_ppid_of"):
        "a parent pid, not a liveness answer: no answer stops the walk up "
        "the ancestors (fewer pids watched), it never ends a wait",
}

# Source calls close a lifeline to a supervisor that owns the source group.
SOURCE_PROCESS_CALLS = {("source_run.py", "fixed_process"),
                        ("source_process.py", "_supervise"),
                        ("source_process.py", "_signal")}

# The functions that read ps's answer, by module, and the names other
# modules import that module under.
READERS = {
    "squad_runtime.py": ({"sr", "squad_runtime"}, {
        "ps_command", "ps_commands", "ps_started", "_lead_judge", "cmdline", "is_claude",
        "lead_check", "lead_alive"}),
    "worker_runtime.py": ({"wr", "worker_runtime"}, {
        "wrapper_check", "wrapper_alive", "running_text"}),
    "server.py": ({"server"}, {"_serve_check", "_is_serve_process"}),
    "assistant.py": ({"assistant"}, {"_wrapper_alive"}),
    "squad_reach.py": (set(), {"_waker", "_lead_now"}),
    "request_wait.py": (set(), {"_ppid_of"}),
    "skill_runtime.py": (set(), {"_wrapper_state"}),
}

UNKNOWN = "passes no answer on (unknown / None)"
# (caller's file, caller's function, what it calls): what no answer
# becomes there.
CALLERS = {
    # squad_runtime: the three answers and the squad lead.
    ("squad_runtime.py", "cmdline", "squad_runtime.ps_command"):
        "None, like gone: only is_claude uses it, before a signal",
    ("squad_runtime.py", "is_claude", "squad_runtime.cmdline"):
        "False: not confirmed, so not signalled",
    ("squad_runtime.py", "lead_check", "squad_runtime.ps_command"): UNKNOWN,
    ("squad_runtime.py", "lead_check", "squad_runtime._lead_judge"): UNKNOWN,
    ("squad_runtime.py", "lead_alive", "squad_runtime.lead_check"):
        "its unknown= argument, default True (running)",
    ("squad_runtime.py", "_refuse_if_running", "squad_runtime.lead_check"):
        "refuses to start a lead: couldn't check, try again",
    ("squad_runtime.py", "cmd_stop", "squad_runtime.ps_command"):
        "pm squad stop refuses: nothing was signalled, try again",
    ("squads.py", "lead_check", "squad_runtime.lead_check"):
        "keeps the last known state, known=False",
    ("squads.py", "lead_checks", "squad_runtime.ps_commands"):
        "keeps the last known state, known=False",
    ("squads.py", "lead_checks", "squad_runtime._lead_judge"):
        "keeps the last known state, known=False",
    ("squads.py", "lead_checks", "squad_runtime.lead_check"):
        "keeps the last known state, known=False",
    ("squad_reach.py", "_waker", "squad_runtime.ps_command"): UNKNOWN,
    ("squad_reach.py", "settle", "squad_reach._waker"):
        "the wake is still going (until WAKE_MAX_S)",
    ("squad_reach.py", "settle", "squad_runtime.lead_check"):
        "nothing recorded: the next reader asks again",
    ("squad_reach.py", "_lead_now", "squad_runtime.lead_check"): UNKNOWN,
    ("squad_reach.py", "kick", "squad_reach._lead_now"):
        "asks again (_ask_again); still no answer starts no wake: a "
        "lead_unknown note, not a failed wake (ps-rule-leftovers)",
    ("squad_reach.py", "_ask_again", "squad_reach._lead_now"): UNKNOWN,
    ("squad_reach.py", "recheck_unknown", "squad_reach._lead_now"):
        "keeps the note: the next reader asks again",
    ("squad_reach.py", "wake", "squad_runtime.lead_check"):
        "asks again (tries); then the resume refuses on no answer",
    # launch claims past their TTL (wall clock: a machine sleep)
    ("launch_claim.py", "_own_start", "squad_runtime.ps_started"):
        "the claim has no start time: only the TTL frees it, as before",
    ("launch_claim.py", "_start_state", "squad_runtime.ps_started"):
        "'unknown', passed on: _holder_here takes it as False (a claim past "
        "TTL_S stops counting, as before: the TTL decides); pm prefs unset "
        "of a launch.* claim says ps gave no answer and removes it only "
        "with --force",
    ("launch_claim.py", "held_info", "squad_runtime.ps_command"):
        "no command line shown (the refusal says ps did not show it); the "
        "holder was already confirmed by its start time, so the stop "
        "command is still given",
    # pm worker
    ("worker_runtime.py", "wrapper_check", "squad_runtime.ps_command"):
        UNKNOWN,
    ("worker_runtime.py", "wrapper_alive", "worker_runtime.wrapper_check"):
        "its unknown= argument, default True (running)",
    ("worker_runtime.py", "refresh", "worker_runtime.wrapper_check"):
        "the run stays running, liveness unknown; pm worker stop refuses",
    ("worker_runtime.py", "running_text", "worker_runtime.wrapper_check"):
        "'may be running': the rename or home move refuses",
    ("home_migrate.py", "running_work", "worker_runtime.running_text"):
        "refuses the move: may be running",
    ("project_rename.py", "blockers", "worker_runtime.running_text"):
        "refuses the rename: may be running",
    # request, Insights and roadmap runs (assistant._running)
    ("assistant.py", "_running", "squad_runtime.lead_alive"):
        "running (lead_alive's default)",
    ("assistant.py", "_running", "assistant._wrapper_alive"): "running",
    ("assistant.py", "_wrapper_alive", "worker_runtime.wrapper_alive"):
        "running (wrapper_alive's default)",
    ("assistant.py", "_settle", "worker_runtime.wrapper_alive"):
        "unknown=False: not confirmed, so not signalled",
    ("assistant.py", "_settle", "squad_runtime.is_claude"):
        "False: not confirmed, so not signalled",
    # Skill board saved job runs, including source jobs, use the same wrapper identity.
    ("skill_runtime.py", "_claim", "squad_runtime.ps_started"):
        "no start time recorded: the wrapper is then known by its pid and "
        "command line only",
    ("skill_runtime.py", "_wrapper_state", "worker_runtime.wrapper_check"):
        "'unknown', passed on",
    ("skill_runtime.py", "_wrapper_state", "squad_runtime.ps_started"):
        "'unknown', passed on",
    ("skill_runtime.py", "settle", "skill_runtime._wrapper_state"):
        "the run stays as it is (running or stopping): the next reader "
        "asks again",
    ("skill_runtime.py", "_signal", "skill_runtime._wrapper_state"):
        "nothing is signalled; Stop reports stopping and a later read "
        "signals once ps answers",
    # the board server
    ("server.py", "_serve_check", "squad_runtime.ps_command"): UNKNOWN,
    ("server.py", "_is_serve_process", "server._serve_check"):
        "its unknown= argument, default False (not confirmed)",
    ("server.py", "running_server", "server._is_serve_process"):
        "unknown=True: a busy server, given the longer health check",
    ("server.py", "recorded_server", "server._is_serve_process"):
        "unknown=True: the record is kept",
    ("server.py", "_adopt", "server._is_serve_process"):
        "unknown=True: /api/info on that port already named this pid",
    ("server.py", "_identified", "server._serve_check"):
        "confirmed only by /api/info naming the pid; else not restarted",
    ("server.py", "stop_server", "server._serve_check"):
        "pm serve --stop refuses and keeps the record: try again",
    ("lan_cli.py", "cmd_off", "server._serve_check"):
        "pm lan off refuses: the board may still be reachable, try again",
    ("request_wait.py", "watched_pids", "request_wait._ppid_of"):
        "0: stops the walk up the ancestors",
}

# Functions that ask os.kill(pid, 0): a sure answer, no ps.
PID_ONLY = {
    ("auto_update.py", "_alive"),
    ("hosts.py", "_alive"),
    ("launch_claim.py", "_pid_alive"),
    ("request_wait.py", "_alive"),
    ("serve_lifeline.py", "pid_gone"),
    ("server.py", "_pid_alive"),
    ("squad_runtime.py", "pid_exists"),
}

STARTS = {"Popen", "run", "call", "check_call", "check_output"}

# ---- scripts/ (not scripts/qa: the QA squad's)

SCRIPTS = os.path.join(ROOT, "scripts")
SCRIPT_SKIP = ("qa", "__pycache__")

SCRIPT_PS_RUNS = {
    ("check_machine.py", "outside_cpu"):
        "one listing of names, groups and usage, or unknown",

    ("chrome_procs.py", "start_check"): "one pid's start time: ok, gone or "
                                        "unknown",
    ("chrome_procs.py", "process_list"):
        "this user's processes: ok, or unknown (failed, timed out, or a "
        "Chrome-named process whose arguments it could not read)",
    ("worker_temp_cleanup.py", "live_commands"):
        "all live command lines, None for incomplete rows, or refusal on failure",
}

# Functions that read ps's answer. Other scripts load chrome_procs
# as ``cp``, ``mod`` or ``chrome_procs()``.
SCRIPT_READERS = {"start_check", "start_time", "owner_alive", "process_list",
                  "processes", "profile_pids", "profile_in_use",
                  "stop_profile_procs", "stop_and_remove", "leftovers",
                  "sweep", "outside_cpu", "snapshot", "live_commands"}
SCRIPT_ALIASES = {"cp", "mod", "chrome_procs", "check_machine"}

FEWER = "no answer lists fewer: fewer signalled, none judged gone"
KEPT = "the profile is kept for the next sweep, never removed"
SCRIPT_CALLERS = {
    ("worker_temp_cleanup.py", "main", "sweep"):
        "reports an incomplete sweep and exits zero, or reports a failure and exits nonzero",
    ("worker_temp_cleanup.py", "sweep", "live_commands"):
        "requires a complete listing before listing or removing any candidates",
    ("check_machine.py", "snapshot", "outside_cpu"):
        "None: the CPU listing was unavailable",
    ("check_machine.py", "<module>", "snapshot"):
        "prints Outside CPU: unavailable",
    ("run_tests.py", "main.machine", "snapshot"):
        "reports effective clock difference and Outside CPU: unavailable",

    ("chrome_procs.py", "start_time", "start_check"):
        "None, like gone: only new_profile uses it",
    ("chrome_procs.py", "new_profile", "start_time"):
        "no start time recorded: owner_alive then goes by the pid alone",
    ("chrome_procs.py", "owner_alive", "start_check"):
        "alive: the next sweep asks again (gone is a positive answer)",
    ("chrome_procs.py", "leftovers", "owner_alive"):
        "not a leftover (owner_alive says alive)",
    ("chrome_procs.py", "processes", "process_list"):
        "the rows ps could read: " + FEWER,
    ("chrome_procs.py", "profile_pids", "processes"): FEWER,
    ("chrome_procs.py", "stop_profile_procs", "profile_pids"): FEWER,
    ("chrome_procs.py", "profile_in_use", "process_list"):
        "None (unknown), never False",
    ("chrome_procs.py", "stop_and_remove", "stop_profile_procs"): FEWER,
    ("chrome_procs.py", "stop_and_remove", "profile_in_use"):
        "removed only on False: " + KEPT,
    ("chrome_procs.py", "sweep", "leftovers"): "not a leftover",
    ("chrome_procs.py", "sweep", "processes"): FEWER,
    ("chrome_procs.py", "sweep", "profile_pids"): "dry run: " + FEWER,
    ("chrome_procs.py", "sweep", "stop_and_remove"): KEPT + " (kept=)",
    ("chrome_procs.py", "main", "sweep"): "prints 'kept ...: ps gave no "
                                          "answer'",
    ("board_shots.py", "Chrome.__init__", "sweep"): KEPT,
    ("board_shots.py", "Chrome.close", "stop_and_remove"):
        KEPT + ": the sweep after this owner is gone removes it",
    ("browser_sweep.py", "stop_chromes", "processes"): FEWER,
    ("browser_sweep.py", "stop_chromes", "stop_and_remove"): KEPT,
    ("browser_sweep.py", "leftovers", "processes"):
        FEWER + "; the job's leftover count may be low on no answer",
    ("proc_watch.py", "_stop_chrome_profile", "stop_and_remove"): KEPT,
    ("run_tests.py", "sweep_chrome", "sweep"): KEPT,
}

SCRIPT_PID_ONLY = {
    ("chrome_procs.py", "pid_alive"),
    ("proc_watch.py", "_exists"),
    # Step 5 of the host trial report: is the board serve.json names
    # still running. It only reads, never signals.
    ("host_trial_report.py", "_pid_alive"),
}

_PARSED = []


def modules():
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


_SCRIPTS_PARSED = []


def script_modules():
    if not _SCRIPTS_PARSED:
        for root, dirs, files in os.walk(SCRIPTS):
            dirs[:] = [d for d in dirs if d not in SCRIPT_SKIP]
            for fn in sorted(files):
                if fn.endswith(".py"):
                    path = os.path.join(root, fn)
                    with open(path, encoding="utf-8") as f:
                        _SCRIPTS_PARSED.append((os.path.relpath(path, SCRIPTS),
                                                ast.parse(f.read())))
    return list(_SCRIPTS_PARSED)


def script_reader(rel, call):
    """The process-listing function ``call`` calls, if it reads ps."""
    f = call.func
    if (rel in ("chrome_procs.py", "check_machine.py", "worker_temp_cleanup.py")
            and isinstance(f, ast.Name) and f.id in SCRIPT_READERS):
        return f.id
    if isinstance(f, ast.Attribute) and f.attr in SCRIPT_READERS:
        v = f.value
        if isinstance(v, ast.Name) and v.id in SCRIPT_ALIASES:
            return f.attr
        if isinstance(v, ast.Call) and isinstance(v.func, ast.Name) \
                and v.func.id == "chrome_procs":
            return f.attr
    return None


def pid_only(call):
    f = call.func
    return (isinstance(f, ast.Attribute) and f.attr == "kill"
            and len(call.args) == 2 and isinstance(call.args[1], ast.Constant)
            and call.args[1].value == 0)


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


def runs_ps(call):
    """Whether ``call`` is subprocess.X([... "ps" ...]) with ps first."""
    f = call.func
    if not (isinstance(f, ast.Attribute) and f.attr in STARTS
            and isinstance(f.value, ast.Name) and f.value.id == "subprocess"
            and call.args and isinstance(call.args[0], (ast.List,
                                                        ast.Tuple))):
        return False
    first = call.args[0].elts[:1]
    return bool(first) and isinstance(first[0], ast.Constant) and \
        os.path.basename(str(first[0].value)) == "ps"


def reader(rel, call):
    """``"module.function"`` when ``call`` calls one of :data:`READERS`."""
    f = call.func
    for mod, (aliases, names) in READERS.items():
        if isinstance(f, ast.Name) and rel == mod and f.id in names:
            return mod[:-3] + "." + f.id
        if (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name)
                and f.value.id in aliases and f.attr in names):
            return mod[:-3] + "." + f.attr
    return None


class PsCallerWalk(unittest.TestCase):
    def test_only_the_listed_functions_run_ps(self):
        found = {(rel, fn) for rel, tree in modules()
                 for fn, call in calls(tree) if runs_ps(call)}
        self.assertEqual(found - set(PS_RUNS), set(),
                         "a new ps call: ask squad_runtime.ps_command or "
                         "ps_commands (ok / gone / unknown) instead")
        self.assertEqual(set(PS_RUNS) - found, set(), "stale PS_RUNS")

    def test_every_reader_of_ps_is_classified(self):
        found = set()
        for rel, tree in modules():
            for fn, call in calls(tree):
                r = reader(rel, call)
                if r:
                    found.add((rel, fn, r))
        self.assertEqual(sorted(found - set(CALLERS)), [],
                         "a new reader of ps's answer: no answer must mean "
                         "'check again', never 'dead'. Say what it becomes "
                         "there in CALLERS")
        self.assertEqual(sorted(set(CALLERS) - found), [], "stale CALLERS")

    def test_source_process_uses_no_ps_or_pid_probe(self):
        found = [(rel, fn, call) for rel, tree in modules() for fn, call in calls(tree)
                 if (rel, fn) in SOURCE_PROCESS_CALLS]
        self.assertTrue(found)
        self.assertFalse(any(runs_ps(call) for _, _, call in found))
        group_calls = {(rel, fn) for rel, fn, call in found
                       if isinstance(call.func, ast.Attribute) and call.func.attr == "killpg"}
        self.assertEqual(group_calls, {("source_process.py", "_signal")})

    def test_every_pid_only_check_is_listed(self):
        found = set()
        for rel, tree in modules():
            for fn, call in calls(tree):
                f = call.func
                if (isinstance(f, ast.Attribute) and f.attr == "kill"
                        and len(call.args) == 2
                        and isinstance(call.args[1], ast.Constant)
                        and call.args[1].value == 0):
                    found.add((rel, fn))
        self.assertEqual(found, PID_ONLY)

    def test_pid_only_checks_take_only_lookup_as_gone(self):
        # Only ProcessLookupError means gone; a PermissionError (another
        # user's process) is a process that is there.
        for rel, tree in modules():
            for node in ast.walk(tree):
                if not (isinstance(node, ast.FunctionDef)
                        and (rel, node.name) in PID_ONLY):
                    continue
                caught = {ast.unparse(h.type) for h in ast.walk(node)
                          if isinstance(h, ast.ExceptHandler) and h.type}
                self.assertIn("ProcessLookupError", caught,
                              "%s %s" % (rel, node.name))


class ScriptsPsCallerWalk(unittest.TestCase):
    """The same rule for scripts/ (not scripts/qa)."""

    def test_only_listed_script_functions_run_ps(self):
        found = {(rel, fn) for rel, tree in script_modules()
                 for fn, call in calls(tree) if runs_ps(call)}
        self.assertEqual(found - set(SCRIPT_PS_RUNS), set(),
                         "a new ps call in scripts/: read ok / gone / "
                         "unknown as chrome_procs does, and list it here")
        self.assertEqual(set(SCRIPT_PS_RUNS) - found, set(),
                         "stale SCRIPT_PS_RUNS")

    def test_every_reader_is_classified(self):
        found = {(rel, fn, r) for rel, tree in script_modules()
                 for fn, call in calls(tree)
                 for r in [script_reader(rel, call)] if r}
        self.assertEqual(sorted(found - set(SCRIPT_CALLERS)), [],
                         "a new reader of ps's answer in scripts/: no answer "
                         "must mean 'check again', never 'gone'. Say what it "
                         "becomes there in SCRIPT_CALLERS")
        self.assertEqual(sorted(set(SCRIPT_CALLERS) - found), [],
                         "stale SCRIPT_CALLERS")

    def test_pid_only_checks(self):
        found = {(rel, fn) for rel, tree in script_modules()
                 for fn, call in calls(tree) if pid_only(call)}
        self.assertEqual(found, SCRIPT_PID_ONLY)
        for rel, tree in script_modules():
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and \
                        (rel, node.name) in SCRIPT_PID_ONLY:
                    caught = {ast.unparse(h.type) for h in ast.walk(node)
                              if isinstance(h, ast.ExceptHandler) and h.type}
                    self.assertIn("ProcessLookupError", caught)

    def test_the_walk_skips_only_the_qa_squads_folder(self):
        rels = {rel for rel, _ in script_modules()}
        self.assertIn("chrome_procs.py", rels)
        self.assertFalse(any(r.startswith("qa" + os.sep) for r in rels))


def _load_chrome_procs():
    spec = importlib.util.spec_from_file_location(
        "pm_chrome_procs_ps_test", os.path.join(SCRIPTS, "chrome_procs.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ps(stdout="", rc=0, raises=None):
    """A stand-in for subprocess.run that answers like ps."""
    def run(argv, **kw):
        if raises:
            raise raises
        return subprocess.CompletedProcess(argv, rc, stdout, "")
    return run


class ChromeProcsNoAnswer(unittest.TestCase):
    """scripts/chrome_procs.py: no answer from ps is never 'gone' or
    'nobody uses this profile'."""

    def setUp(self):
        self.cp = _load_chrome_procs()
        self.root = tempfile.mkdtemp(prefix="ps-callers-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.me = os.getuid()

    def ps(self, **kw):
        return mock.patch.object(self.cp.subprocess, "run", _ps(**kw))

    def listing(self, *rows):
        return "".join("%6d %5d %s\n" % (pid, self.me, cmd)
                       for pid, cmd in rows) + "%6d %5d ps\n" % (1, 0)

    def test_process_list_answers(self):
        with self.ps(stdout=self.listing((10, "/bin/zsh"))):
            self.assertEqual(self.cp.process_list(), ("ok", [(10, "/bin/zsh")]))
        # A process whose arguments ps could not read: one named like a
        # Chrome makes the listing no answer; any other does not.
        with self.ps(stdout=self.listing((10, "/bin/zsh"),
                                         (11, "(Google Chrome He)"))):
            self.assertEqual(self.cp.process_list(),
                             ("unknown", [(10, "/bin/zsh")]))
        with self.ps(stdout=self.listing((10, "/bin/zsh"), (12, "(Python)"))):
            self.assertEqual(self.cp.process_list()[0], "ok")
        for kw in ({"raises": subprocess.TimeoutExpired("ps", 20)},
                   {"raises": OSError("can't fork")},
                   {"stdout": "", "rc": 0}, {"stdout": "", "rc": 1},
                   {"stdout": self.listing((10, "/bin/zsh")), "rc": -9}):
            with self.ps(**kw):
                self.assertEqual(self.cp.process_list()[0], "unknown", kw)

    def test_start_check_answers(self):
        with self.ps(stdout="Mon Dec  1 08:00:00 2026\n"):
            self.assertEqual(self.cp.start_check(5),
                             ("ok", "Mon Dec  1 08:00:00 2026"))
        with self.ps(stdout="", rc=1):
            self.assertEqual(self.cp.start_check(5), ("gone", None))
        with self.ps(raises=subprocess.TimeoutExpired("ps", 10)):
            self.assertEqual(self.cp.start_check(5), ("unknown", None))
        with self.ps(stdout="", rc=-15):
            self.assertEqual(self.cp.start_check(5), ("unknown", None))

    def test_owner_with_no_answer_is_alive(self):
        me = os.getpid()
        path = os.path.join(self.root, "pm-chrome-%d-abc" % me)
        os.makedirs(path)
        self.cp._write_record(path, {"owner_pid": me,
                                     "owner_started": "Thu Jan  1 1970"})
        with self.ps(raises=subprocess.TimeoutExpired("ps", 10)):
            self.assertTrue(self.cp.owner_alive(path, me))
        with self.ps(stdout="Fri Jan  2 1970\n"):
            self.assertFalse(self.cp.owner_alive(path, me))   # pid reused
        with self.ps(stdout="", rc=1):
            self.assertFalse(self.cp.owner_alive(path, me))   # gone since

    def dead_profile(self):
        p = subprocess.Popen(["true"])
        p.wait()
        path = os.path.join(self.root, "pm-chrome-%d-x" % p.pid)
        os.makedirs(path)
        return path

    def test_sweep_keeps_a_profile_ps_could_not_show_free(self):
        path = self.dead_profile()
        orig = self.cp.stop_and_remove
        self.cp.stop_and_remove = lambda p, procs=None: orig(p, procs, wait=0,
                                                             settle=0)
        kept = []
        with self.ps(stdout=self.listing((10, "(Google Chrome He)"))):
            self.assertEqual(self.cp.sweep(self.root, kept=kept), [])
        self.assertTrue(os.path.isdir(path))
        self.assertEqual(kept, [(path, [])])
        with self.ps(raises=subprocess.TimeoutExpired("ps", 20)):
            self.assertEqual(self.cp.sweep(self.root), [])
        self.assertTrue(os.path.isdir(path))
        # An answer that shows nobody uses it: removed.
        with self.ps(stdout=self.listing((10, "/bin/zsh"))):
            self.assertEqual(self.cp.sweep(self.root), [(path, [])])
        self.assertFalse(os.path.exists(path))

    def test_stop_and_remove(self):
        path = os.path.join(self.root, "pm-chrome-1-y")
        os.makedirs(path)
        with self.ps(stdout=self.listing((10, "(chrome_crashpad)"))):
            self.assertEqual(self.cp.stop_and_remove(path, wait=0, settle=0),
                             ([], False))
        self.assertTrue(os.path.isdir(path))
        self.assertIsNone(self.cp.profile_in_use(path, ("unknown", [])))
        self.assertTrue(self.cp.profile_in_use(path, ("unknown", [
            (10, "chrome --user-data-dir=" + path)])))
        self.assertFalse(self.cp.profile_in_use(path, ("ok", [])))


class SettleAsksAgain(unittest.TestCase):
    """squad_reach.settle: a wake that died while the lead's ps gave no
    answer is not recorded as failed; the next reader asks again."""

    def run_settle(self, lead):
        rec = {"token": "t", "t": 0, "pid": 1}
        sq = {"name": "api", "status": "running", "lead_pid": 2, "id": 1}
        fail = mock.Mock(return_value=True)
        sr = mock.Mock(lead_check=mock.Mock(return_value=lead))
        with mock.patch.multiple(
                squad_reach, pending=mock.Mock(return_value=rec),
                _reported=mock.Mock(return_value=False),
                _waker=mock.Mock(return_value=(False, None)),
                _fail_pending=fail, _sr=mock.Mock(return_value=sr)), \
                mock.patch.object(squads, "get_squad",
                                  mock.Mock(return_value=sq)):
            out = squad_reach.settle(None, "demo", sq, now=10 ** 6)
        return out, fail.called

    def test_no_answer_records_nothing(self):
        self.assertEqual(self.run_settle(None), (False, False))

    def test_a_dead_lead_records_the_failure(self):
        self.assertEqual(self.run_settle(False), (True, True))


if __name__ == "__main__":
    unittest.main()
