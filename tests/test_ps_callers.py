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
"""

import ast
import os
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
    "squad_reach.py": (set(), {"_waker"}),
    "request_wait.py": (set(), {"_ppid_of"}),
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
    ("squad_reach.py", "kick", "squad_runtime.lead_check"):
        "starts the wake, which asks again and refuses to start a second "
        "lead on no answer",
    ("squad_reach.py", "wake", "squad_runtime.lead_check"):
        "asks again (tries); then the resume refuses on no answer",
    # launch claims past their TTL (wall clock: a machine sleep)
    ("launch_claim.py", "_own_start", "squad_runtime.ps_started"):
        "the claim has no start time: only the TTL frees it, as before",
    ("launch_claim.py", "_holder_here", "squad_runtime.ps_started"):
        "False: a claim past TTL_S stops counting, as before (the TTL "
        "decides)",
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
