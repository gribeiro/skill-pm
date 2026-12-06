"""``pm squad launch|ps|stop|logs|resume``: run squad leads as headless
Claude Code sessions. Standard library only.

Design (see ``docs/squads-spike.md``, Recommendation): each lead is a
detached ``claude -p`` process with ``--output-format stream-json``, a
session id chosen here before launch, ``--permission-mode dontAsk`` and an
explicit tool allow-list. The squads table holds ``status``,
``lead_session`` and ``lead_pid``; everything else (log paths, launch
flags, run history) lives in ``<state>/squads/<project>/<name>.json``,
where ``<state>`` is ``$PM_HOME`` if set, else the DB's directory.

The ``claude`` executable is ``$PM_CLAUDE_BIN`` (default ``claude``), so
tests can run a fake one. It runs under :mod:`pmtool.worker_wrap`, which
writes the run's exit record (``exit_file`` in the state); the squad's
``lead_pid`` is the wrapper's, which leads the process group. Liveness
(:func:`lead_check`) is True, False or None (``ps`` failed: unknown, never
taken as dead).
"""

import json
import os
import shlex
import signal
import subprocess
import sys
import time

# shutil, uuid and the masker (transcript_mask, usage_mask) are imported
# where they are used: `pm status` loads this module through
# pmtool.assistant (tests/test_startup_imports.py).
from pmtool import cli, db, squads, state_file

DEFAULT_MAX_TURNS = 400
# How a headless lead must run its workers: a `claude -p` session ends
# when the lead's turn ends, and nothing re-invokes it when a background
# agent finishes, so background workers die with the turn. Said in the
# system prompt and in both resume messages.
FOREGROUND_RULE = (
    "Start your workers with the Agent tool in the foreground: all the "
    "workers that should run in parallel as separate Agent calls in ONE "
    "message, never with run_in_background, so the calls return when the "
    "workers finish. Then review and merge them, and repeat until nothing "
    "is ready; only then end your turn.")
DEFAULT_RESUME_MESSAGE = ("Continue: run pm recover --squad {name} and keep "
                          "going. " + FOREGROUND_RULE + " Don't end your "
                          "turn while a worker is running.")
# Added to the lead's system prompt on every launch and resume (also a
# resume with its own --message): a headless lead that ends its turn kills
# its background workers.
LEAD_RULES = (
    "You are a headless squad lead (squad {name}). Your claude -p session "
    "ends when your turn ends, and nothing re-invokes you when a "
    "background agent finishes, so you can't wait for a completion "
    "notification. " + FOREGROUND_RULE + " Never end your turn while one "
    "of your workers is running: ending it kills the worker and leaves "
    "its task in progress with uncommitted work. Finish only when nothing "
    "of yours is running and nothing is ready. Before finishing, run "
    "`pm squad show {name} --json` and confirm no task of your squad is "
    "in progress (`rollup.in_progress` is empty). Write to the task store "
    "only through `pm`; never call the board's HTTP API, and tell your "
    "workers the same. " + "{messages}")
# How the lead hears from the user and the PM (docs/squad-messages.md,
# section 12): part of LEAD_RULES.
MESSAGE_RULES = (
    "The user and the PM write to you in your squad's thread. New messages "
    "lead the output of pm next, pm status, pm run finish, pm review, pm "
    "merge and pm squad show, fenced; `pm squad thread {name} --unread` "
    "shows them too. Read them between tasks: answer each with `pm squad "
    "say {name} \"...\"` (what you will change, or why not) before you go "
    "on, and change course when they tell you to, within your rules. To "
    "ask the user about one of your squad's tasks, use `pm task ask SLUG "
    "--data '{{\"questions\": [...]}}'`; anything else, `pm squad ask "
    "{name} --data '{{\"questions\": [...]}}'`: real choices, each with a "
    "line on what it does, never a question left in notes. Neither blocks: "
    "keep working, and the answer comes in your thread. Run `pm squad "
    "thread {name} --unread` once "
    "more just before you end your turn.")
# Resume message when the lead stopped with tasks in progress.
CUT_OFF_MESSAGE = (
    "Your previous turn ended while {tasks} {were} in progress, so {its} "
    "worker was probably cut off. Run pm recover --squad {name}; for each "
    "of those tasks check its worktree for uncommitted work, keep it, and "
    "restart its worker in that worktree (tell the worker to continue from "
    "what is there). Then keep going. " + FOREGROUND_RULE + " Don't end "
    "your turn while a worker is running.")
STOP_GRACE = 10.0       # seconds to wait after SIGINT before SIGTERM
TERM_GRACE = 5.0        # seconds to wait after SIGTERM before SIGKILL
TAIL_BYTES = 2 * 1024 * 1024
DENIED_CAP = 10         # distinct denied commands listed by `pm squad ps`
DENIED_SNIP = 100       # characters of a denied Bash command kept

# Variables a Claude Code or Antigravity session sets for its own process
# tree (identity, messaging, IDE bridge, local RPC tokens, child-session
# plumbing). A lead or worker started from inside an agent session must not
# inherit them. Auth and configuration (API keys, CLAUDE_CONFIG_DIR,
# model/provider settings, proxies) are kept. PM_REQUEST (request_goal.ENV)
# is pm's own: it tags the tasks a request's assistant files with that
# request, so a lead or worker started from such a session must not carry
# it (the assistant's launch sets its own).
ENV_DROP = ("CLAUDECODE", "CLAUDE_PID", "CLAUDE_CODE_SESSION_ID",
            "CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_CODE_ENTRYPOINT",
            "CLAUDE_CODE_EXECPATH", "CLAUDE_CODE_SSE_PORT",
            "CODEX_THREAD_ID", "CODEX_SESSION_ID", "CODEX_TOOL_CALL_ID",
            "PM_REQUEST", "PM_LEAD_MODEL")
# PM_LEAD_MODEL (squad_lead_codex.LEAD_MODEL_ENV) is a Codex lead's own:
# set again for each such lead, never passed on to its workers.
ENV_DROP_PREFIXES = ("CLAUDE_CODE_MESSAGING_", "CLAUDE_CODE_CHILD_",
                     "CLAUDE_CODE_BRIDGE_", "ANTIGRAVITY_")

LEAD_TOOLS = ("Bash", "Read", "Write", "Edit", "Glob", "Grep", "Agent",
              "Skill", "ListAgents", "SendMessage", "TaskStop")
TRUST_PROFILES = ("tight", "broad")
# Bash patterns per profile; the non-Bash tools in LEAD_TOOLS are always
# pre-approved too. Neither gets an entry for the project's test_cmd (see
# the note above allow_list).
_BASH_ALLOW = {
    "tight": ("Bash(git *)", "Bash(pm *)"),
    "broad": ("Bash(git *)", "Bash(python3 *)", "Bash(pm *)"),
}
# Never passed, whatever the caller asks for.
FORBIDDEN_FLAGS = ("--dangerously-skip-permissions", "bypassPermissions")

# Popen objects for leads started by this process, so they can be reaped.
_CHILDREN = {}


# ---------------------------------------------------------------- paths

def claude_bin():
    return os.environ.get("PM_CLAUDE_BIN") or "claude"


def state_dir():
    from pmtool import paths
    return paths.state_dir()


def squad_dir(project):
    return os.path.join(state_dir(), "squads", project)


def _state_file(project, name):
    return os.path.join(squad_dir(project), name + ".json")


def read_json(path):
    """The JSON object in ``path``, or ``{}`` (missing, unreadable, not an
    object); only the final file is read, a miss tried once more
    (:mod:`pmtool.state_file`)."""
    return state_file.read_json(path)


def write_json(path, data):
    """Write ``data`` to ``path`` atomically, through a temp file of this
    write's own (:mod:`pmtool.state_file`)."""
    state_file.write_json(path, data)


def read_state(project, name):
    return read_json(_state_file(project, name))


def write_state(project, name, data):
    write_json(_state_file(project, name), data)


def log_paths(project, name, sid):
    base = os.path.join(squad_dir(project), "%s-%s" % (name, sid))
    return base + ".jsonl", base + ".err"


# ---------------------------------------------------------------- processes

PS_TIMEOUT = 10        # seconds before a `ps` call counts as "couldn't check"


def args_unread(cmd):
    """Whether ``ps`` printed only the process name in parentheses, e.g.
    ``(Python)``: macOS's ``ps`` does that when it can't read a live
    process's arguments at that moment (seen on a loaded machine for a
    request or Insights wrapper in the middle of its run, for one call
    in many). It says nothing about what the process runs, so it is no
    answer (flaky-insights-rights-refused: read as "not the wrapper", it
    failed a running Insights run as lost)."""
    return len(cmd) > 2 and cmd[0] == "(" and cmd[-1] == ")" \
        and "(" not in cmd[1:-1] and ")" not in cmd[1:-1]


def ps_command(pid):
    """``(state, cmd)`` for ``pid`` from ``ps -o command=``: ``("ok",
    cmd)``; ``("gone", None)`` when ``ps`` ran and listed no such process;
    ``("unknown", None)`` when ``ps`` could not be run or timed out (a
    loaded machine: it can't fork, or it is too slow), or could not read
    the process's arguments (:func:`args_unread`), which says nothing
    about the process."""
    try:
        r = subprocess.run(["ps", "-o", "command=", "-p", str(int(pid))],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           text=True, timeout=PS_TIMEOUT)
    except (OSError, subprocess.SubprocessError, ValueError):
        return "unknown", None
    out = (r.stdout or "").strip()
    if out and args_unread(out):
        return "unknown", None
    if out:
        return "ok", out
    # ps exits 1 with no output for a pid it doesn't list; anything else
    # (a crash, a signal) is not an answer.
    return ("gone", None) if r.returncode == 1 else ("unknown", None)


_MONTHS = {m: i + 1 for i, m in enumerate(
    "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}


def ps_started(pid):
    """``(state, started)`` for ``pid`` from ``ps -o lstart=``: ``("ok",
    epoch seconds)`` when the process started; ``("gone", None)`` when
    ``ps`` ran and listed no such process; ``("unknown", None)`` when it
    could not be run, timed out or printed something unreadable. With the
    pid it names one process: a later process given the same pid started
    later. A machine sleep does not move it (it is when the process
    started, not how long it has run)."""
    try:
        r = subprocess.run(["ps", "-o", "lstart=", "-p", str(int(pid))],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           text=True, timeout=PS_TIMEOUT,
                           env=dict(os.environ, LC_ALL="C"))
    except (OSError, subprocess.SubprocessError, ValueError):
        return "unknown", None
    out = (r.stdout or "").split()
    if not out:
        return ("gone", None) if r.returncode == 1 else ("unknown", None)
    try:                                # e.g. "Tue Dec  1 12:27:44 2026"
        _wday, mon, day, hms, year = out
        h, m, s = (int(x) for x in hms.split(":"))
        return "ok", int(time.mktime((int(year), _MONTHS[mon], int(day),
                                      h, m, s, 0, 0, -1)))
    except (ValueError, KeyError, OverflowError):
        return "unknown", None


def cmdline(pid):
    """The process's command line (``ps -o command=``), or None (no such
    process, or ``ps`` failed: see :func:`ps_command` to tell them
    apart)."""
    return ps_command(pid)[1]


def _reap(pid):
    """True if ``pid`` has exited (reaping it if it is our child)."""
    proc = _CHILDREN.get(pid)
    if proc is not None:
        if proc.poll() is None:
            return False
        _CHILDREN.pop(pid, None)
        return True
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)
        if done == pid:
            return True
    except ChildProcessError:
        pass
    except OSError:
        pass
    return False


def pid_exists(pid):
    if not pid:
        return False
    if _reap(pid):
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def is_claude(pid):
    cmd = cmdline(pid)
    return bool(cmd) and "claude" in cmd and "<defunct>" not in cmd


WRAP_MARK = "worker_wrap"


def is_lead_cmd(cmd, wrapped):
    """Whether command line ``cmd`` is a lead: its wrapper
    (:mod:`pmtool.worker_wrap`) for a wrapped lead, else something called
    claude (a lead started before leads were wrapped)."""
    mark = WRAP_MARK if wrapped else "claude"
    return bool(cmd) and mark in cmd and "<defunct>" not in cmd


def lead_check(pid, exit_file=None):
    """Whether lead ``pid`` is running: True, False, or None when that
    could not be checked (``ps`` failed or timed out).

    Dead means a positive answer: the exit record ``exit_file`` (written
    by the wrapper when the lead ends) exists, the pid does not exist, or
    ``ps`` lists it running something else (pid reuse) or as a zombie. A
    lead with an ``exit_file`` is wrapped: its pid is the wrapper's.
    """
    if not pid:
        return False
    pre = _lead_precheck(pid, exit_file)
    if pre is not None:
        return pre
    return _lead_judge(ps_command(pid), exit_file)


def _lead_precheck(pid, exit_file):
    """False when lead ``pid`` is known dead without ``ps`` (its exit
    record exists, or the pid is gone); None when ``ps`` must tell."""
    if exit_file and os.path.exists(exit_file):
        pid_exists(pid)                 # reap the wrapper if it is ours
        return False
    if not pid_exists(pid):
        return False
    return None


def _lead_judge(answer, exit_file):
    """:func:`lead_check`'s answer from a ``(state, cmd)`` of ``ps``."""
    state, cmd = answer
    if state == "unknown":
        return None
    return state == "ok" and is_lead_cmd(cmd, bool(exit_file))


def ps_commands(pids):
    """``{pid: (state, cmd)}`` as :func:`ps_command` gives it, for every
    pid in ``pids`` from ONE ``ps`` call (the board checks every lead on
    each poll). When ``ps`` fails or times out, every pid is
    ``("unknown", None)``: never taken as gone; so is one whose arguments
    it could not read (:func:`args_unread`)."""
    pids = sorted({int(p) for p in pids})
    if not pids:
        return {}
    unknown = {p: ("unknown", None) for p in pids}
    try:
        r = subprocess.run(["ps", "-o", "pid=,command=", "-p",
                            ",".join(str(p) for p in pids)],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           text=True, timeout=PS_TIMEOUT)
    except (OSError, subprocess.SubprocessError, ValueError):
        return unknown
    listed = {}
    for line in (r.stdout or "").splitlines():
        bits = line.strip().split(None, 1)
        if bits and bits[0].isdigit():
            listed[int(bits[0])] = bits[1] if len(bits) > 1 else ""
    if not listed and r.returncode != 1:
        return unknown                  # a crash or a signal: no answer
    return {p: (("unknown", None) if args_unread(listed[p]) else
                ("ok", listed[p])) if listed.get(p) else ("gone", None)
            for p in pids}


def lead_alive(pid, exit_file=None, unknown=True):
    """The pid exists and runs a lead (guards pid reuse); see
    :func:`lead_check`. When that can't be checked, returns ``unknown``
    (default True: a busy machine must not make a live lead look dead)."""
    alive = lead_check(pid, exit_file)
    return unknown if alive is None else alive


def lead_exit_file(sq, st=None):
    """The exit record path of squad ``sq``'s current lead run, or None
    (never launched, or launched before leads were wrapped). ``st`` is
    its state file (read when not given; needs ``sq["project"]``)."""
    if st is None:
        if not sq.get("project") or not sq.get("name"):
            return None
        st = read_state(sq["project"], sq["name"])
    if st.get("exit_file") and st.get("pid") == sq.get("lead_pid"):
        return st["exit_file"]
    return None


def exit_record(path):
    """The wrapper's exit record at ``path``: ``{returncode, signal,
    signals_received, ended, error}``, or ``{}``."""
    return read_json(path) if path else {}


def exit_text(ex):
    """One line for an exit record, e.g. ``exit status 0`` or ``killed by
    signal SIGTERM (after SIGINT)``; None for no record."""
    if not ex or (ex.get("returncode") is None and not ex.get("signal")):
        return None
    if ex.get("error"):
        line = "exit status %s: %s" % (ex.get("returncode"), ex["error"])
    elif ex.get("signal"):
        line = "killed by signal %s" % ex["signal"]
    else:
        line = "exit status %s" % ex.get("returncode")
    got = [s for s in ex.get("signals_received") or [] if s]
    if got:
        line += " (after %s)" % ", ".join(got)
    if ex.get("ended"):
        line += " at %s" % ex["ended"]
    return line


def _wait_gone(pid, seconds):
    deadline = time.monotonic() + seconds
    while True:
        if not pid_exists(pid):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)


def terminate(pid, kill=None, graces=None):
    """Send ``pid`` SIGINT, then SIGTERM, then SIGKILL, waiting
    ``STOP_GRACE``/``TERM_GRACE`` seconds after each for it to exit.

    ``kill(pid, sig)`` defaults to ``os.kill`` (``os.killpg`` signals the
    whole process group). Returns ``(gone, signals_sent)``.
    """
    kill = kill or os.kill
    graces = graces or (STOP_GRACE, TERM_GRACE, TERM_GRACE)
    sent = []
    for sig, grace in zip((signal.SIGINT, signal.SIGTERM, signal.SIGKILL),
                          graces):
        try:
            kill(pid, sig)
        except ProcessLookupError:
            return True, sent
        sent.append(signal.Signals(sig).name)
        if _wait_gone(pid, grace):
            return True, sent
    return False, sent


# ---------------------------------------------------------------- stream-json

def _tail_lines(path, max_bytes=TAIL_BYTES):
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            data = f.read()
    except OSError:
        return []
    lines = data.decode("utf-8", "replace").splitlines()
    if size > max_bytes and lines:
        lines = lines[1:]          # first line is probably cut
    return lines


def _events(lines):
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict):
            yield ev


def _denials(ev):
    d = ev.get("permission_denials")
    return [x for x in d if isinstance(x, dict)] if isinstance(d, list) else []


def _result_summary(ev):
    return {"subtype": ev.get("subtype"),
            "is_error": ev.get("is_error"),
            "terminal_reason": ev.get("terminal_reason"),
            "cost_usd": ev.get("total_cost_usd"),
            "num_turns": ev.get("num_turns"),
            "permission_denials": len(_denials(ev))}


def last_result(path):
    """Summary of the last ``result`` event in a stream-json log, or None."""
    found = None
    for ev in _events(_tail_lines(path)):
        if ev.get("type") == "result":
            found = ev
    return _result_summary(found) if found is not None else None


# Why a segment ended, from its ``result`` event. Claude Code 2.1.332's
# result schema has subtypes success, error_during_execution,
# error_max_turns, error_max_budget_usd and
# error_max_structured_output_retries; its terminal_reason values include
# completed, max_turns, budget_exhausted, aborted_tools and
# aborted_streaming (read from the binary's schema, not seen in a live run).
# "ended_early" is not read from the log: the lead exited normally (exit
# status 0) while its squad still had tasks in progress, which is what a
# lead that started its workers in the background does (see
# :func:`ended_early`).
STOP_REASONS = ("max_turns", "budget", "interrupted", "error", "ended_early")
STOP_TEXT = {
    "max_turns": "stopped at the turn cap (pass a higher --max-turns)",
    "budget": "stopped at the budget cap (pass a higher --budget)",
    "interrupted": "interrupted (signal or pm squad stop)",
    "error": "ended with an error (see pm squad logs)",
    "ended_early": "ended early: exited normally while tasks were still in "
                   "progress (its workers were probably started in the "
                   "background and cut off)",
}


def ended_early(reason, ex, in_progress):
    """``"ended_early"`` when a lead's exit record ``ex`` says exit status
    0 (no signal received) while its squad has ``in_progress`` tasks and
    its log gave no other ``reason``; else ``reason``."""
    if reason is not None or not in_progress or not ex:
        return reason
    if ex.get("returncode") != 0 or ex.get("signal") or any(
            ex.get("signals_received") or ()):
        return reason
    return "ended_early"


def squad_in_progress(conn, project, name):
    """Slugs of squad ``name``'s tasks in progress (any sprint)."""
    return [t["slug"] for t in db.list_tasks(conn, project)
            if t.get("squad") == name and t["status"] == "in_progress"]


def stop_reason(summary):
    """Why the segment ``summary`` (:func:`_result_summary`) ended, when
    it was not a normal success: one of :data:`STOP_REASONS`, else None."""
    if not summary:
        return None
    sub, why = summary.get("subtype"), summary.get("terminal_reason")
    if sub == "error_max_turns" or why == "max_turns":
        return "max_turns"
    if sub == "error_max_budget_usd" or why == "budget_exhausted":
        return "budget"
    if sub == "success" and not summary.get("is_error"):
        return None
    if why in ("aborted_tools", "aborted_streaming"):
        return "interrupted"
    return "error"


def lead_log(project, sq, st=None):
    """Path of squad ``sq``'s current lead log (it may not exist), or None."""
    st = read_state(project, sq["name"]) if st is None else st
    log = st.get("log")
    if not log and sq.get("lead_session"):
        log = log_paths(project, sq["name"], sq["lead_session"])[0]
    return log


_STOP_CACHE = {}


def last_stop_reason(project, sq):
    """:func:`stop_reason` of the last ``result`` in squad ``sq``'s lead
    log, or None. Cached per log path, size and mtime, since the board
    asks on every poll. A Codex lead's comes from its exit record."""
    st = read_state(project, sq["name"])
    if st.get("host") == "codex":
        # No result line in a Codex log: its exit record says why
        # (squad_lead_codex.stop_reason: at its cost cap, "budget").
        from pmtool import squad_lead_codex as lc
        return lc.stop_reason(exit_record(lead_exit_file(sq, st)))
    log = lead_log(project, sq, st)
    if not log:
        return None
    try:
        s = os.stat(log)
    except OSError:
        return None
    key = (s.st_size, s.st_mtime_ns)
    hit = _STOP_CACHE.get(log)
    if hit is not None and hit[0] == key:
        return hit[1]
    reason = stop_reason(last_result(log))
    if len(_STOP_CACHE) > 256:
        _STOP_CACHE.clear()
    _STOP_CACHE[log] = (key, reason)
    return reason


def _all_lines(path):
    """Every line of a log, read incrementally (no tail limit)."""
    try:
        with open(path, "rb") as f:
            for raw in f:
                yield raw.decode("utf-8", "replace")
    except OSError:
        return


def _denied_label(d):
    tool = d.get("tool_name") or "?"
    inp = d.get("tool_input")
    if tool == "Bash" and isinstance(inp, dict) and inp.get("command"):
        return "Bash(%s)" % _snip(inp["command"], DENIED_SNIP)
    return str(tool)


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) \
        else None


def session_totals(path):
    """Totals over every ``result`` event in a lead's stream-json log.

    A headless lead writes one ``result`` per turn segment (each
    background-task wake-up) and each resume appends more to the same
    log. ``num_turns`` and ``permission_denials`` are per segment, so they
    are summed. ``total_cost_usd`` is already cumulative for the session,
    across resumes too (seen in real logs), so the cost is its last value;
    should it ever drop (a counter that restarted), the earlier value is
    carried forward instead of lost.
    """
    acc = SessionTotals()
    for line in (_all_lines(path) if path else ()):
        acc.feed(line)
    return acc.totals()


class SessionTotals:
    """:func:`session_totals`, fed one log line at a time, so a reader
    can keep it and feed only the lines a growing log added
    (:mod:`pmtool.squad_spend`). ``marks``: ``(offset, cost)`` after each
    ``result`` line, when :meth:`feed` is given the line's end offset."""

    def __init__(self):
        self.turns = self.segments = self.denials = 0
        self.denied, self.seen_ids = [], set()
        self.base = self.prev = None
        self.last = None
        self.marks = []

    def cost(self):
        if self.prev is None:
            return None
        return self.prev if self.base is None else \
            round(self.base + self.prev, 6)

    def feed(self, line, end=None):
        if '"result"' not in line:      # cheap: most lines are not results
            return
        for ev in _events((line,)):
            if ev.get("type") == "result":
                self._result(ev)
                if end is not None:
                    self.marks.append((end, self.cost()))

    def _result(self, ev):
        self.segments += 1
        self.last = ev
        self.turns += _num(ev.get("num_turns")) or 0
        for d in _denials(ev):
            tid = d.get("tool_use_id")
            if tid and tid in self.seen_ids:
                continue
            if tid:
                self.seen_ids.add(tid)
            self.denials += 1
            label = _denied_label(d)
            if label not in self.denied:
                self.denied.append(label)
        cost = _num(ev.get("total_cost_usd"))
        if cost is not None:
            if self.prev is not None and cost < self.prev:
                self.base = (self.base or 0) + self.prev
            self.prev = cost

    def cost_before(self, offset):
        """The session's cost when the log was ``offset`` bytes long (0
        before its first result)."""
        out = 0
        for end, cost in self.marks:
            if end > offset:
                break
            out = cost if cost is not None else out
        return out

    def totals(self):
        last = _result_summary(self.last) if self.last is not None else None
        return {"turns": self.turns, "denials": self.denials,
                "denied": self.denied[:DENIED_CAP],
                "denied_distinct": len(self.denied),
                "cost_usd": self.cost(), "segments": self.segments,
                "last": last, "stop_reason": stop_reason(last)}


def _snip(text, n=160):
    # Masked before it is cut: a token cut first may no longer look like one.
    from pmtool import transcript_mask
    s = " ".join(str(transcript_mask.mask(str(text))).split())
    return s if len(s) <= n else s[:n - 3] + "..."


def _content_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(c.get("text", "") for c in content
                        if isinstance(c, dict))
    return ""


def summarize(lines):
    """Readable lines for a stream-json log."""
    out = []
    for ev in _events(lines):
        t = ev.get("type")
        who = "sub " if ev.get("parent_tool_use_id") else ""
        if t == "system":
            st = ev.get("subtype")
            if st == "init":
                out.append("init  session %s  model %s  mode %s"
                           % (ev.get("session_id"), ev.get("model"),
                              ev.get("permissionMode")))
            else:
                extra = ev.get("description") or ev.get("status") or ""
                out.append(("%sSYS %s %s" % (who, st, _snip(extra, 80)))
                           .rstrip())
        elif t == "assistant":
            for c in (ev.get("message") or {}).get("content") or []:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "text" and c.get("text", "").strip():
                    out.append("%sSAY %s" % (who, _snip(c["text"])))
                elif c.get("type") == "tool_use":
                    out.append("%sCALL %s %s" % (
                        who, c.get("name"),
                        _snip(json.dumps(c.get("input"), sort_keys=True),
                              120)))
        elif t == "user":
            for c in (ev.get("message") or {}).get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_result":
                    tag = "ERROR" if c.get("is_error") else "OUT"
                    out.append("%s%s %s" % (who, tag, _snip(
                        _content_text(c.get("content")), 120)))
        elif t == "result":
            denials = ev.get("permission_denials") or []
            out.append("RESULT %s  turns %s  cost $%s  denials %d  %s" % (
                ev.get("subtype"), ev.get("num_turns"),
                ev.get("total_cost_usd"), len(denials),
                _snip(ev.get("result") or "", 120)))
    return out


# ---------------------------------------------------------------- argv

# Why no agent's allow list has a Bash entry for the project's test
# command (nor for a squad type's check): an entry is a prefix pattern,
# Bash(<test_cmd>*), and its trailing * matches any text after the
# command, so `make test` also allowed `make test-other` or
# `make test FOO=x`; it also ran only in the lead's folder, since
# `cd X && ...` is denied. Whether the host offers an exact-match pattern
# is not documented here, so nothing depends on one: agents run the tests
# with `pm test <worktree>` (allowed by Bash(pm *)), which runs exactly
# the stored command in that worktree, and pm review / pm merge run it
# themselves.


def allow_list(trust="broad", extra=()):
    if trust not in TRUST_PROFILES:
        raise ValueError("invalid trust profile %r; expected one of: %s"
                         % (trust, ", ".join(TRUST_PROFILES)))
    out = list(_BASH_ALLOW[trust])
    out += [t for t in LEAD_TOOLS if t != "Bash"]
    for a in extra or ():
        a = (a or "").strip()
        if not a:
            continue
        if any(f in a for f in FORBIDDEN_FLAGS):
            raise ValueError("refusing allow entry %r" % a)
        if a not in out:
            out.append(a)
    return out


def cut_off_message(name, slugs):
    """The resume message for a lead that stopped with ``slugs`` in
    progress (see :data:`CUT_OFF_MESSAGE`)."""
    one = len(slugs) == 1
    return CUT_OFF_MESSAGE.format(
        name=name, tasks=("task " if one else "tasks ") + ", ".join(slugs),
        were="was" if one else "were", its="its" if one else "each one's")


def build_argv(prompt, sid, name, model, max_turns, budget, allowed,
               resume=False, rules=None, tools=()):
    """The lead's ``claude`` command line. ``tools``: the tools a granted
    need of the squad's type adds (``pmtool.squad_grants.TOOLS``), after
    :data:`LEAD_TOOLS` in ``--tools`` and after ``allowed`` in
    ``--allowedTools``; none, and the line is what it always was."""
    tools = [t for t in tools or () if t not in LEAD_TOOLS]
    # The prompt is claude's positional argument: one that starts with a
    # dash would be read as an option (pm squad resume --message=-x).
    if prompt.startswith("-"):
        prompt = "\n" + prompt
    argv = [claude_bin(), "-p", prompt]
    argv += ["--resume", sid] if resume else ["--session-id", sid]
    argv += ["--name", name, "--model", model,
             "--max-turns", str(max_turns)]
    if budget is not None:
        argv += ["--max-budget-usd",
                 ("%.4f" % budget).rstrip("0").rstrip(".")]
    if rules:
        argv += ["--append-system-prompt", rules]
    argv += ["--output-format", "stream-json", "--verbose",
             "--permission-mode", "dontAsk", "--strict-mcp-config",
             "--tools", ",".join(list(LEAD_TOOLS) + tools),
             "--allowedTools"] + list(allowed) + [
                 t for t in tools if t not in allowed]
    for a in argv:
        if any(f in a for f in FORBIDDEN_FLAGS):
            raise ValueError("refusing to pass %r to claude" % a)
    return argv


def session_name(project, name):
    return "squad-%s-%s" % (project, name)


# ---------------------------------------------------------------- helpers

def _require_squad(ctx, name):
    ctx.require_project()
    sq = squads.get_squad(ctx.conn, ctx.project, name)
    if sq is None:
        raise KeyError("no squad %r in project %r" % (name, ctx.project))
    return sq


EXIT_TOTALS = ("turns", "denials", "cost_usd", "segments", "stop_reason")


def _mark_exited(ctx, sq, st, kind="squad_exit", totals=None):
    """Set a squad whose lead is gone to stopped and log ``kind`` with the
    last ``result`` segment and the session totals (as ``pm squad ps``).

    ``squad_exit`` (a dead lead noticed by ``pm squad ps``, a launch, the
    board) is a claim: it is written only if the squad is still running
    the lead ``sq`` names, checked under the write lock, so when two
    processes notice the same exit one logs it, and a lead launched
    meanwhile is not marked stopped. ``squad_stop`` always writes."""
    log = lead_log(ctx.project, sq, st)
    if totals is None:
        totals = session_totals(log)
    result = totals["last"]
    with db.write_tx(ctx.conn):
        if kind == "squad_exit":
            now = squads.get_squad(ctx.conn, ctx.project, sq["name"])
            if now is None or now["status"] != "running" or \
                    now.get("lead_pid") != sq.get("lead_pid"):
                return result  # settled by another process
        _log_exit(ctx, sq, st, kind, totals, result)
    return result


def _log_exit(ctx, sq, st, kind, totals, result):
    squads.update_squad(ctx.conn, ctx.project, sq["name"], status="stopped")
    data = {"squad": sq["name"], "session": sq.get("lead_session"),
            "pid": sq.get("lead_pid"), "result": result}
    data.update({k: totals[k] for k in EXIT_TOTALS})
    ex = exit_record(lead_exit_file(sq, st))
    if (st or {}).get("host") == "codex":
        # No result line in a Codex log: the exit record says why, and the
        # log's tokens (priced from the registry) are its cost.
        from pmtool import squad_lead_codex as lc
        data["host"] = lc.HOST_CODEX
        data["stop_reason"] = data["stop_reason"] or lc.stop_reason(ex)
        u = lc.usage(ctx.conn, lead_log(ctx.project, sq, st),
                     st.get("model"))
        if u:
            data.update(tokens=u["tokens"], cost_usd=u["cost_usd"])
        if isinstance(ex.get("cost_cap"), dict):
            data["cost_cap"] = ex["cost_cap"]  # what the wrapper's check saw
    data["stop_reason"] = ended_early(
        data["stop_reason"], ex,
        squad_in_progress(ctx.conn, ctx.project, sq["name"]))
    if ex:
        data["exit"] = {k: ex.get(k) for k in ("returncode", "signal",
                                               "signals_received", "ended")}
    db.log_event(ctx.conn, ctx.project, kind, None, data)


BUSY_TEXT = ("couldn't check whether squad %r's lead (pid %s) is still "
             "running: ps failed or timed out (the machine may be busy)")


def _refuse_if_running(ctx, sq):
    if sq["status"] == "running" and sq.get("lead_pid"):
        st = read_state(ctx.project, sq["name"])
        alive = lead_check(sq["lead_pid"], lead_exit_file(sq, st))
        if alive is None:
            raise cli.PMError((BUSY_TEXT + "; nothing was started, try "
                               "again") % (sq["name"], sq["lead_pid"]))
        if alive:
            from pmtool import usage_mask
            raise cli.PMError(
                "squad %r is already running (pid %s, session %s); stop it "
                "with `pm squad stop %s`" % (sq["name"], sq["lead_pid"],
                                             usage_mask.own(
                                                 sq.get("lead_session")),
                                             sq["name"]))
        _mark_exited(ctx, sq, st)


def _env_dropped(name):
    return name in ENV_DROP or name.startswith(ENV_DROP_PREFIXES)


def lead_env(base=None):
    """``(env, overrides, dropped)`` for a lead process.

    ``env`` is ``base`` (default ``os.environ``) minus the parent Claude
    session's variables (``ENV_DROP``/``ENV_DROP_PREFIXES``), plus
    ``overrides``: ``PM_DB`` (absolute), ``PM_HOME`` (absolute, if set)
    and ``PM_AGENT=1``, which marks the process tree as an agent's so it
    can't grant plugin trust (``pmtool.plugin_trust``). Squad leads,
    ``pm worker`` runs and the request assistant all get this env.
    ``dropped`` is the sorted names removed (never their values).
    """
    base = dict(os.environ if base is None else base)
    dropped = sorted(k for k in base if _env_dropped(k))
    env = {k: v for k, v in base.items() if not _env_dropped(k)}
    overrides = {"PM_DB": os.path.abspath(str(db.db_path())),
                 "PM_AGENT": "1"}
    if base.get("PM_HOME"):
        overrides["PM_HOME"] = state_dir()
    env.update(overrides)
    return env, overrides, dropped


def _spawn(argv, cwd, log, err, env):
    """Start an agent process (detached, its own session); the one place
    pm does. ``argv`` must hold a binary ``agent_guard.which`` approved."""
    from pmtool import agent_guard
    if not agent_guard.approved(argv):
        raise cli.PMError("refusing to start %r: its agent binary did not go "
                          "through pm's agent guard (pmtool/agent_guard.py)"
                          % os.path.basename(str(argv[-1] if argv else "")))
    import shutil
    exe = argv[0]
    resolved = shutil.which(exe)
    if resolved is None:
        raise cli.PMError("claude executable %r not found (set PM_CLAUDE_BIN)"
                          % exe)
    os.makedirs(os.path.dirname(log), exist_ok=True)
    with open(os.devnull, "rb") as stdin, open(log, "ab") as out, \
            open(err, "ab") as errf:
        proc = subprocess.Popen([resolved] + argv[1:], cwd=cwd, env=env,
                                stdin=stdin, stdout=out, stderr=errf,
                                start_new_session=True, close_fds=True)
    _CHILDREN[proc.pid] = proc
    return proc.pid


def _exit_path(project, name, sid, n):
    """Run ``n``'s exit record (a resumed session shares its logs, not
    this)."""
    return os.path.join(squad_dir(project), "%s-%s-%d.exit.json"
                        % (name, sid, n))


def budget_text(budget):
    """``$2.5`` for a cap, ``none`` for an uncapped lead."""
    if budget is None:
        return "none"
    return "$" + ("%.4f" % budget).rstrip("0").rstrip(".")


def _run(ctx, sq, argv, sid, opts, kind, dry_run, notes=(),
         run_extra=None, typed=None, stdin_text=None):
    """Start the lead's process (``argv``) under the wrapper and record it.
    A Codex lead (``opts["host"]``, pmtool/squad_lead_codex.py) gets
    ``stdin_text`` from a prompt file, the model's key in its environment,
    the login check and the time limit, as a Codex worker does."""
    from pmtool import squad_lead_codex as lc
    m = opts.pop("_m", None)        # the registry row: never stored
    codex = opts.get("host") == lc.HOST_CODEX
    cwd = ctx.repo_root()
    log, err = log_paths(ctx.project, sq["name"], sid)
    info = {"squad": sq["name"], "session": sid, "argv": argv, "cwd": cwd,
            "log": log, "err": err, "budget": opts["budget"],
            "host": opts.get("host") or lc.HOST_CLAUDE}
    if typed is not None:
        info["type"] = typed["summary"]
        info["type_chars"] = len(typed["block"])
    if notes:
        info["budget_note"] = " ".join(notes)
    tail = ["budget: %s%s" % (budget_text(opts["budget"]),
                              " (%s)" % info["budget_note"] if notes else "")]
    env, overrides, dropped = lead_env()
    has_key = True
    if codex:
        from pmtool import codex_preflight, worker_runtime
        env, env_set, dropped, has_key = worker_runtime.child_env(
            ctx.conn, m, "codex", {lc.LEAD_MODEL_ENV: opts["model"]})
        info.update(model=opts["model"], max_minutes=opts["max_minutes"],
                    env_set=env_set, limits=lc.limits_text(opts),
                    prompt_chars=len(stdin_text or ""))
        tail[0] += ("; %s" % lc.limits_text(opts))
    if dry_run:
        info.update({"dry_run": True, "env": overrides,
                     "env_dropped": dropped})
        from pmtool import ref_fence  # the prompt holds others' words
        lines = [ref_fence.block(
            "The command line (its prompt carries the goal, the thread and "
            "the knowledge base)", shlex.join(argv),
            "what the user, the PM and agents wrote, in pm's prompt"),
                 "cwd: " + cwd,
                 "env: " + " ".join("%s=%s" % (k, shlex.quote(v))
                                    for k, v in sorted(overrides.items()))]
        if codex:
            info["prompt"] = stdin_text
            lines.append("stdin: the prompt (goal, thread messages and "
                         "rules: %d characters), from a file next to the "
                         "log" % len(stdin_text or ""))
            lines.append("env set (names only): " + " ".join(env_set))
            if not has_key:
                lines.append("note: no API key stored for model %s: the "
                             "launch checks `codex login status` first"
                             % opts["model"])
        if dropped:
            lines.append("env dropped: " + ", ".join(dropped))
        lines += tail
        if typed is not None:
            lines.append(_type_line(typed))
        if kind == "launch":
            info["note"] = ("dry run: --session-id (and the log name) is "
                            "made up for this preview; the real launch "
                            "generates a new one")
            lines.append("note: " + info["note"])
        return info, "\n".join(lines)
    from pmtool import agent_guard
    guard = lc.GUARD_ENV if codex else agent_guard.CLAUDE_ENV
    resolved = agent_guard.which(argv[0], guard)
    if resolved is None:
        raise cli.PMError("%s executable %r not found (set %s)"
                          % ("codex" if codex else "claude", argv[0], guard))
    if codex and codex_preflight.needs_login_check(m, "codex", has_key):
        codex_preflight.check_login(m, resolved, env)  # refused: nothing ran
    st = read_state(ctx.project, sq["name"])
    runs = st.get("runs") or []
    # The lead runs under the wrapper, which records its exit code, signal
    # and end time on disk whoever reaps it; the pid is the wrapper's (it
    # leads the process group, so `pm squad stop` signals the group).
    exit_file = _exit_path(ctx.project, sq["name"], sid, len(runs) + 1)
    from pmtool import squad_reach, worker_runtime
    # When the lead's process ends, pm squad wake --after-run looks for a
    # message that came in meanwhile (docs/squad-messages.md, 12.4).
    then = squad_reach.wake_argv(ctx.project, sq["name"], cwd,
                                 after_run=exit_file)
    stdin_arg, deadline = "-", []
    if codex:
        stdin_arg = lc.prompt_path(ctx.project, sq["name"], sid,
                                   len(runs) + 1)
        lc.write_prompt(stdin_arg, stdin_text or "")
        deadline = ["--deadline", str(codex_preflight.deadline_seconds(
            opts["max_minutes"]))]
        if opts.get("budget") is not None:
            # Its cost cap, checked by the wrapper (pmtool/lead_cost_cap.py)
            from pmtool import lead_cost_cap
            deadline += lead_cost_cap.wrap_args(ctx.project, sq["name"],
                                                exit_file)
    wrap = [sys.executable, "-I", worker_runtime.WRAP, "--then",
            json.dumps(then)] + deadline + [exit_file, stdin_arg, "--",
                                            resolved] + argv[1:]
    try:
        offset = os.path.getsize(log)
    except OSError:
        offset = 0
    # The squad this lead may merge into (pmtool/pm_gate.py, docs/hosts.md).
    env["PM_SQUAD"] = sq["name"]
    try:
        pid = _spawn(wrap, cwd, log, err, env)
    finally:
        env = None                  # it may hold the model's key
    ts = db.now()
    run = {"kind": kind, "pid": pid, "started": ts, "exit_file": exit_file,
           "offset": offset}
    if codex:
        run.update(host=lc.HOST_CODEX, prompt_file=stdin_arg,
                   thread=opts.get("thread"))
    run.update(run_extra or {})
    runs.append(run)
    st.update(opts)
    st.update({"session": sid, "pid": pid, "log": log, "err": err,
               "cwd": cwd, "argv": argv, "started": ts, "runs": runs,
               "exit_file": exit_file})
    write_state(ctx.project, sq["name"], st)
    squads.update_squad(ctx.conn, ctx.project, sq["name"], status="running",
                        lead_session=sid, lead_pid=pid)
    data = {"squad": sq["name"], "session": sid, "pid": pid, "argv": argv,
            "cwd": cwd, "log": log}
    if codex:
        data.update(host=lc.HOST_CODEX, model=opts["model"], offset=offset)
    db.log_event(ctx.conn, ctx.project, "squad_" + kind, None, data)
    info["pid"] = pid
    info["exit_file"] = exit_file
    return info, "%s squad %s: pid %d, session %s%s\n  log: %s\n  %s" % (
        "launched" if kind == "launch" else "resumed", sq["name"], pid, sid,
        " (Codex, model %s)" % opts["model"] if codex else "", log, tail[0])


def _type_line(typed):
    """The dry run's line on the squad's type and what it adds."""
    from pmtool import squad_type_use
    t = typed["res"]["type"]
    tools = ("; tools you granted it add %s" % ", ".join(typed["tools"])
             if typed.get("tools") else "")
    if not typed["block"]:
        return "type: %s (adds nothing to the lead's system prompt)%s" \
            % (t["name"], tools)
    return "type: %s; its block in the lead's system prompt: %d " \
        "characters%s" % (squad_type_use.describe(t), len(typed["block"]),
                          tools)


QA_CAP_NOTE = "the project's QA cap, pm project set --qa-budget"


def _budget(args, base, qa_cap=None):
    """``(budget, notes)``: the cap for this run (None = uncapped) and
    messages about it. ``--no-budget`` or ``--budget 0`` clears it; no
    flag gives the QA squad the project's QA cap (``qa_cap``,
    ``pmtool.qa.lead_budget``) on every launch and resume, and any other
    squad the stored one (the launch's, or the last resume's)."""
    if getattr(args, "no_budget", False):
        return None, ["no cost cap"]
    if args.budget is None:
        if qa_cap is not None:
            return qa_cap, [QA_CAP_NOTE]
        return base.get("budget"), []
    if args.budget < 0:
        raise ValueError("--budget must be a positive amount in USD, or 0 "
                         "(same as --no-budget) for no cap")
    if args.budget == 0:
        return None, ["--budget 0 means no cost cap, same as --no-budget"]
    return args.budget, []


def qa_gate(ctx, sq, args, verb):
    """The QA cap's check of this launch or resume's budget flags
    (:func:`pmtool.qa.launch_gate`): refused (:class:`cli.PMError`) when
    an agent, or a run with no terminal, asks a QA squad's lead to go past
    the cap; the user's override note at a terminal; else None. Called by
    :func:`cmd_launch` and :func:`cmd_resume` before anything is checked,
    claimed or started, and again by :func:`_opts` for every other way in
    (a wake, the board), which pass no flag. ``verb``: ``launched`` or
    ``resumed``, for the refusal."""
    from pmtool import qa
    return qa.launch_gate(ctx.conn, ctx.project, sq["name"],
                          usd=getattr(args, "budget", None),
                          no_budget=getattr(args, "no_budget", False),
                          verb=verb)


def _opts(ctx, sq, args, base=None, verb="launched"):
    base = base or {}
    trust = args.trust or base.get("trust") or "broad"
    allow = list(base.get("allow") or []) + list(args.allow or [])
    # A launch: --model, else the squad's lead-model setting, else its
    # worker_model (pmtool/squad_lead_codex.py); a resume: the session's.
    from pmtool import squad_lead_codex as lc
    model = args.model or base.get("model") or lc.lead_model(
        ctx.conn, ctx.project, sq)
    host, m = lc.host_of(ctx.conn, model)
    if base and (base.get("host") or lc.HOST_CLAUDE) != host:
        raise cli.PMError(
            "squad %r's lead session runs on %s, and %s runs on %s: a "
            "session can't change host. Resume it on its own model, or "
            "start a new lead with `pm squad launch %s --model %s`"
            % (sq["name"], lc.HOST_LABELS[base.get("host") or
                                          lc.HOST_CLAUDE], model,
               lc.HOST_LABELS[host], sq["name"], model))
    host_opts = {"host": host}
    if host != lc.HOST_CODEX and getattr(args, "max_minutes", None):
        raise ValueError("--max-minutes is a Codex lead's time limit, and "
                         "%s runs on Claude Code (cap it with --budget or "
                         "--max-turns)" % model)
    if host == lc.HOST_CODEX:
        # The time limit, as a Codex worker's (pmtool/codex_preflight.py):
        # Codex has no cost or turn cap of its own; pm holds the lead to
        # its budget itself (pmtool/lead_cost_cap.py).
        from pmtool import codex_preflight
        flag = getattr(args, "max_minutes", None)
        if flag is None and base.get("max_minutes"):
            flag = base["max_minutes"]
        host_opts.update(model_id=m.get("model_id") or "",
                         max_minutes=codex_preflight.max_minutes(m, flag),
                         format=lc.FORMAT)
    max_turns = args.max_turns if args.max_turns is not None else \
        base.get("max_turns", DEFAULT_MAX_TURNS)
    if max_turns < 1:
        raise ValueError("--max-turns must be at least 1")
    from pmtool import qa
    over = qa_gate(ctx, sq, args, verb)
    budget, notes = _budget(args, base, qa.lead_budget(ctx.conn, ctx.project,
                                                       sq["name"]))
    if over:
        notes.append(over)
    if host == lc.HOST_CODEX:
        # pm holds a Codex lead to its cap from its tokens' price
        # (pmtool/lead_cost_cap.py): a capped launch needs a price.
        from pmtool import lead_cost_cap
        would_be = qa.lead_budget(ctx.conn, ctx.project, sq["name"])
        if would_be is None:
            would_be = base.get("budget")
        why = lead_cost_cap.launch_refusal(
            ctx.conn, sq["name"], model, budget, would_be,
            getattr(args, "max_minutes", None), verb)
        if why:
            raise cli.PMError(why)
    # Neither the project's test command nor a type's check gets a Bash
    # entry: pm test, pm review and pm merge run them
    # (pmtool/squad_checks.py), and the lead and its workers run them
    # with `pm test <worktree>` (the note above allow_list says why).
    allowed = allow_list(trust, allow)
    out = {"trust": trust, "allow": allow, "model": model,
           "max_turns": max_turns, "budget": budget}
    out.update(host_opts)
    if host == lc.HOST_CODEX:
        out["_m"] = m        # the registry row, for _run; never stored
    return out, allowed, notes


# ---------------------------------------------------------------- commands

def cmd_launch(ctx, args):
    sq = squads.refuse_if_archived(_require_squad(ctx, args.name))
    qa_gate(ctx, sq, args, "launched")  # before anything else
    goal = (args.goal or sq.get("goal") or "").strip()
    if not goal:
        raise ValueError("no goal: pass --goal TEXT (the squad has none)")
    args.typed = _typed(ctx, sq, args)
    if args.dry_run:
        return _launch(ctx, sq, args, goal)
    _refuse_if_running(ctx, sq)
    with _claim(ctx, sq):
        return _launch(ctx, sq, args, goal)


def _typed(ctx, sq, args):
    """The squad's type for this launch or resume, checked before the
    running check and any claim: refused when pm can't use it or it asks
    for a tool the user didn't grant the squad
    (``pmtool.squad_type_use.for_launch``)."""
    from pmtool import squad_type_use
    args.typed = squad_type_use.for_launch(ctx, sq, args.dry_run)
    return args.typed


def _claim(ctx, sq):
    """The "starting" claim on squad ``sq`` (``pmtool.launch_claim``),
    held from after the running check to after the lead is recorded: of
    two launches or resumes at once, one starts a lead and the other is
    refused before it builds a brief or logs anything.

    "Still free" means no lead was recorded since ``sq``, the row the
    running check looked at, was read. (Reading the row again here let a
    launch that read it before another one recorded its lead and released
    its claim pass with that lead in its snapshot: two leads. The status
    isn't compared: the running check may itself mark a dead lead
    stopped.)"""
    from pmtool import launch_claim
    name = sq["name"]
    seen = dict(sq)

    def still_free(conn):
        now = squads.get_squad(conn, ctx.project, name) or {}
        if now.get("archived"):  # archived meanwhile (pm squad archive)
            return squads.archived_text(name) + "; nothing was started"
        if now.get("lead_pid") != seen.get("lead_pid") or \
                now.get("lead_session") != seen.get("lead_session"):
            from pmtool import usage_mask
            return ("squad %r was launched by another pm process meanwhile "
                    "(pid %s, session %s); nothing was started. Check `pm "
                    "squad ps`" % (name, now.get("lead_pid"),
                                   usage_mask.own(now.get("lead_session"))))
        return None
    return launch_claim.held(ctx.conn, ctx.project, "squad", name,
                             still_free)


def _launch(ctx, sq, args, goal):
    from pmtool import squad_messages, squad_reach, squad_type_use
    # The squad's type, checked by cmd_launch before anything is claimed
    # or started (pmtool/squad_type_use.py, pmtool/squad_grants.py).
    typed = getattr(args, "typed", None) or _typed(ctx, sq, args)
    opts, allowed, notes = _opts(ctx, sq, args)
    opts["goal"] = goal
    opts["type"] = squad_type_use.record(typed)
    import uuid
    sid = str(uuid.uuid4())
    from pmtool import squad_lead_codex as lc
    codex = opts.get("host") == lc.HOST_CODEX
    if codex:
        opts["thread"] = None  # read from its log once Codex started one
    # In Codex the skill is named with $pm (README_AGENTS.md, Codex).
    prompt = "%s squad-lead %s: %s" % ("$pm" if codex else "/pm",
                                       sq["name"], goal)
    # What the user and the PM wrote before the launch goes in the first
    # prompt (docs/squad-messages.md, 12.3); claimed for it (the new
    # lead's first commands don't show them again), marked read once it
    # started (pmtool.squad_claim).
    from pmtool import squad_claim
    if args.dry_run:
        p = squad_messages.for_prompt(ctx.conn, ctx.project, sq["name"],
                                      mark=False)
    else:
        p = squad_claim.take(ctx.conn, ctx.project, sq["name"],
                             by=squad_claim.LAUNCH)
    extra = None
    if p["messages"]:
        prompt += "\n\n%s\n\n%s" % (
            squad_reach.LAUNCH_HEAD.format(name=sq["name"]), p["text"])
        extra = {"delivered": {"first": p["messages"][0]["id"],
                               "upto": p["upto"], "by": "launch"}}
    try:
        rules = lead_rules(ctx, sq, goal, args.dry_run, typed["block"],
                           host=opts.get("host"))
        stdin_text = None
        if codex:
            argv = lc.build_argv(opts["_m"], ctx.repo_root())
            stdin_text = lc.prompt(prompt, rules)
        else:
            argv = build_argv(prompt, sid,
                              session_name(ctx.project, sq["name"]),
                              opts["model"], opts["max_turns"],
                              opts["budget"], allowed, rules=rules,
                              tools=typed["tools"])
        out = _run(ctx, sq, argv, sid, opts, "launch", args.dry_run, notes,
                   run_extra=extra, typed=typed, stdin_text=stdin_text)
    except BaseException:
        if extra and not args.dry_run:
            squad_claim.release(p, ctx.conn)
        raise
    if extra and not args.dry_run:
        squad_claim.confirm(p, ctx.conn)
    return out


def cmd_resume(ctx, args):
    sq = squads.refuse_if_archived(_require_squad(ctx, args.name))
    sid = sq.get("lead_session")
    if not sid:
        raise cli.PMError("squad %r has no lead session to resume; use "
                          "`pm squad launch`" % sq["name"])
    qa_gate(ctx, sq, args, "resumed")  # before anything is checked
    args.typed = _typed(ctx, sq, args)
    if args.dry_run:
        return _resume(ctx, sq, args, sid)
    _refuse_if_running(ctx, sq)
    with _claim(ctx, sq):
        return _resume(ctx, sq, args, sid)


def _resume(ctx, sq, args, sid):
    from pmtool import squad_type_use
    # Checked by cmd_resume before any claim; a wake (pmtool.squad_reach)
    # calls this directly, so it is checked here then.
    typed = getattr(args, "typed", None) or _typed(ctx, sq, args)
    st = read_state(ctx.project, sq["name"])
    opts, allowed, notes = _opts(ctx, sq, args, base=st, verb="resumed")
    now = opts["type"] = squad_type_use.record(typed)
    msg = ((args.message or "").strip()
           or DEFAULT_RESUME_MESSAGE.format(name=sq["name"]))
    # The resume passes the system prompt again, with the type's text as
    # it is now; when that is not what the last run started with (a pm
    # update changed a built-in, or the squad's type changed), the lead
    # is told so first, since its session still holds the earlier text.
    changed = squad_type_use.changed_line(st.get("type"), now)
    if changed:
        msg = changed + "\n\n" + msg
    rules = lead_rules(ctx, sq, sq.get("goal") or "", args.dry_run,
                       typed["block"], host=opts.get("host"))
    from pmtool import squad_lead_codex as lc
    stdin_text = None
    if opts.get("host") == lc.HOST_CODEX:
        # Codex names the session it made (thread.started in the log);
        # its rules go in the prompt again (no system-prompt flag).
        thread = lc.thread_id(lead_log(ctx.project, sq, st)) or \
            st.get("thread")
        if not thread:
            raise cli.PMError(
                "squad %r's Codex lead never started a thread (its log "
                "names none), so there is no session to resume: start a "
                "new lead with `pm squad launch %s`" % (sq["name"],
                                                       sq["name"]))
        opts["thread"] = thread
        argv = lc.build_argv(opts["_m"], ctx.repo_root(), thread)
        stdin_text = lc.prompt(msg, rules)
    else:
        argv = build_argv(msg, sid, session_name(ctx.project, sq["name"]),
                          opts["model"], opts["max_turns"], opts["budget"],
                          allowed, resume=True, rules=rules,
                          tools=typed["tools"])
    return _run(ctx, sq, argv, sid, opts, "resume", args.dry_run, notes,
                run_extra=getattr(args, "run_extra", None), typed=typed,
                stdin_text=stdin_text)


def routing_rules(ctx, tasks, codex=False):
    """The lead's routing line: each open task's routed model and why
    (``pmtool.routing``), and how to start its worker on it (``codex``:
    a Codex lead's words, ``squad_lead_codex.routing_line``)."""
    from pmtool import routing
    if not tasks:
        return ""
    route = routing.load(ctx.conn, ctx.project)
    picks = []
    for t in tasks:
        d = routing.decide(route, t)
        picks.append("%s -> %s (%s)" % (t["slug"], d["model"], d["why"]))
    if codex:
        from pmtool import squad_lead_codex as lc
        return lc.routing_line(picks, tasks[0].get("squad"))
    return (" Start each worker on its task's routed model: %s. In Claude "
            "Code pass it as the Agent tool's model when `pm route SLUG` "
            "says the host has it; otherwise use `pm worker launch SLUG` "
            "for a model with its own runner, or the default, and say so "
            "in the run note. `pm next --squad %s --json` carries "
            "routed_model for tasks added later."
            % ("; ".join(picks), tasks[0].get("squad") or "NAME"))


def lead_rules(ctx, sq, goal, dry_run=False, type_block="", host=None):
    """The lead's system-prompt rules: :data:`LEAD_RULES`, the routed
    model of each open task of the squad (:func:`routing_rules`), plus the
    knowledge base's brief for the squad's open tasks and goal when the
    knowledge base is on and has entries (``pmtool.kb_brief``; a dry run
    logs no ``kb_brief``), then ``type_block``, the squad type's framed
    text (``pmtool.squad_type_use.lead_block``; none for ``build``). It
    comes last, so nothing in a type's text can pose as the knowledge
    base's heading and keep the brief out. ``host`` ``codex``: a Codex
    lead's first paragraph and routing line instead
    (``pmtool.squad_lead_codex``: it starts workers with pm worker
    launch, not the Agent tool)."""
    from pmtool import kb_brief
    from pmtool import squad_lead_codex as lc
    codex = host == lc.HOST_CODEX
    messages = MESSAGE_RULES.format(name=sq["name"])
    rules = (lc.rules_head(sq["name"], messages) if codex else
             LEAD_RULES.format(name=sq["name"], messages=messages))
    tasks = [t for t in db.list_tasks(ctx.conn, ctx.project)
             if t.get("squad") == sq["name"] and t["status"] != "done"]
    rules += routing_rules(ctx, tasks, codex=codex)
    kctx = kb_brief.context(
        tasks=[t["slug"] for t in tasks],
        labels=[x for t in tasks for x in t.get("labels") or []],
        title=goal, text="\n".join("%s\n%s" % (t["title"], t["detail"] or "")
                                   for t in tasks))
    knowledge = kb_brief.for_prompt(
        ctx.conn, ctx.project, "lead", ctx=kctx,
        no_plugins=bool(getattr(ctx.args, "no_plugins", False)),
        log=not dry_run)
    from pmtool import squad_type_use
    return squad_type_use.append(kb_brief.inject(rules, knowledge),
                                 type_block)


def _squad_row(ctx, sq):
    st = read_state(ctx.project, sq["name"])
    pid = sq.get("lead_pid")
    # A check that couldn't run (ps failed under load) keeps the last
    # known state and is retried next time; only a positive answer or an
    # exit record marks the lead stopped.
    alive, known = squads.lead_check(sq, st=st)
    log = lead_log(ctx.project, sq, st)
    from pmtool import squad_spend  # kept: the spend read below reuses it
    totals = squad_spend.totals(log) or session_totals(None)
    status = sq["status"]
    exited = False
    if status == "running" and not alive:
        _mark_exited(ctx, sq, dict(st, log=log), totals=totals)
        status, exited = "stopped", True
    runs = st.get("runs")
    exit_file = lead_exit_file(sq, st)
    ex = exit_record(exit_file) if not alive else {}
    row = {"name": sq["name"], "status": status, "pid": pid,
           "alive": alive,
           "liveness": "unknown" if not known else
                       ("alive" if alive else "dead"),
           "session": sq.get("lead_session"), "log": log,
           "model": st.get("model"), "started": st.get("started"),
           "runs": len(runs) if isinstance(runs, list) else None,
           "budget": st.get("budget"), "exit_file": exit_file,
           "exit_code": ex.get("returncode"), "exit_signal": ex.get("signal"),
           "ended": ex.get("ended"), "exit": exit_text(ex)}
    row.update(totals)
    from pmtool import squad_lead_codex as lc
    row["lead_host"] = lc.summary(ctx.conn, ctx.project, sq, st)
    if st.get("host") == lc.HOST_CODEX:
        row["cost_usd"] = (row["lead_host"]["usage"] or {}).get("cost_usd")
        if not alive:
            row["stop_reason"] = row["stop_reason"] or lc.stop_reason(ex)
    if not alive:
        row["stop_reason"] = ended_early(
            row["stop_reason"], ex,
            squad_in_progress(ctx.conn, ctx.project, sq["name"]))
    row["exited_now"] = exited
    return row


def fmt_row(r, stop=None):
    """``stop``: why the lead's last segment stopped, in words
    (squad_cli.stop_words: a QA squad's budget cap is the user's to
    raise); default the plain :data:`STOP_TEXT`."""
    bits = [r["status"]]
    if r["pid"]:
        if r.get("liveness") == "unknown":
            bits.append("pid %s unknown (ps failed; kept as %s, checked "
                        "again next time)" % (r["pid"], "alive" if r["alive"]
                                              else "dead"))
        else:
            bits.append("pid %s %s" % (r["pid"], "alive" if r["alive"]
                                       else "dead"))
    if r["session"]:
        bits.append("session " + r["session"])
    if r.get("archived"):
        bits.insert(0, "archived")
    line = "%s  (%s)" % (r["name"], "; ".join(bits))
    if r.get("state_word"):
        line += "\n  state: " + r["state_word"]
    t = r.get("type")
    if t:  # a stored name that isn't a slug is quoted for an agent
        from pmtool import ref_fence
        line += "\n  type: %s%s" % (
            ref_fence.name(t["name"]) if t["name"] else "(none)",
            "" if t["usable"] else " (can't be used: pm squad show %s)"
            % r["name"])
    if r["session"]:
        line += "\n  budget: " + budget_text(r.get("budget"))
    if r.get("exit"):
        line += "\n  exit: " + r["exit"]
    res = r["last"]
    if res:
        extra = ["%d result%s" % (r["segments"],
                                  "" if r["segments"] == 1 else "s")]
        if r.get("runs"):
            extra.append("%d run%s" % (r["runs"],
                                       "" if r["runs"] == 1 else "s"))
        line += "\n  session: %d turns, $%s, %d denials (%s)" % (
            r["turns"], r["cost_usd"], r["denials"], ", ".join(extra))
        if r["denied"]:
            more = r["denied_distinct"] - len(r["denied"])
            line += "\n  denied: " + "; ".join(r["denied"]) + (
                "; +%d more" % more if more > 0 else "")
        line += "\n  last result: %s, %s turns, $%s, %d denials" % (
            res["subtype"], res["num_turns"], res["cost_usd"],
            res["permission_denials"])
        if r.get("stop_reason") == "ended_early":
            line += "\n  lead: %s" % STOP_TEXT["ended_early"]
        elif r.get("stop_reason"):
            line += "\n  last segment: %s" % (
                stop or STOP_TEXT[r["stop_reason"]])
    elif r.get("stop_reason") in STOP_TEXT and \
            (r.get("lead_host") or {}).get("host") == "codex":
        # A Codex log has no result line: why its last run ended.
        line += "\n  last run: %s" % (stop or STOP_TEXT[r["stop_reason"]])
    if r["log"]:
        line += "\n  log: " + r["log"]
    if r.get("lead_host"):
        from pmtool import squad_lead_codex as lc
        line += "".join("\n  " + x for x in lc.ps_lines(r["lead_host"]))
    if r.get("needs_resume"):
        line += "\n  resume: %s (%s)" % (r["resume_cmd"], r["resume_reason"])
    return line


def cmd_ps(ctx, args):
    ctx.require_project()
    every = squads.list_squads(ctx.conn, ctx.project)
    shown = getattr(args, "archived", False)
    hidden = sum(1 for sq in every if sq["archived"])
    rows = [dict(_squad_row(ctx, sq), archived=sq["archived"],
                 archived_at=sq["archived_at"])
            for sq in every if shown or not sq["archived"]]
    # needs_resume as in `pm status --squads` (active sprint, else all
    # tasks: what the lead's `pm next` sees), with the liveness just read.
    roll = {r["name"]: r for r in squads.rollup(
        ctx.conn, ctx.project, archived=True,
        alive={r["name"]: r["alive"] for r in rows},
        stops={r["name"]: r["stop_reason"] for r in rows})}
    for r in rows:
        x = roll[r["name"]]
        r.update({k: x[k] for k in ("stop_reason", "needs_resume",
                                    "resume_reason", "resume_cmd")})
    # The lead's state as the board has it (pmtool/squad_state.py).
    from pmtool import squad_state
    info = squad_state.lead_rows(
        ctx.conn, ctx.project, [sq for sq in every if sq["name"] in roll
                                and (shown or not sq["archived"])],
        {r["name"]: (r["alive"], r["liveness"] != "unknown") for r in rows},
        roll, squad_state.questions(ctx.conn, ctx.project))
    for r in rows:
        i = info[r["name"]]
        r.update(lead=i["lead"], state_word=i["word"],
                 last_active=i["last_active"], spend=i["spend"])
    # Each squad's type (pmtool/squad_type_use.py), read once for all.
    from pmtool import squad_type_use
    types = squad_type_use.for_squads(ctx.conn, ctx.project,
                                      [r["name"] for r in rows], ctx.repo)
    for r in rows:
        r["type"] = types[r["name"]]
    from pmtool import squad_archive
    from pmtool import squad_cli
    text = "\n".join(fmt_row(r, squad_cli.stop_words(ctx, r))
                     for r in rows) or "no squads"
    text = squad_archive.with_count(text, hidden, shown)
    return {"project": ctx.project, "squads": rows,
            "archived": squad_archive.count_info(hidden, shown)}, text


def cmd_stop(ctx, args):
    sq = _require_squad(ctx, args.name)
    pid = sq.get("lead_pid")
    st = read_state(ctx.project, sq["name"])
    out = {"squad": sq["name"], "pid": pid, "signals": []}
    exit_file = lead_exit_file(sq, st)
    state, cmd = ("gone", None)
    if pid and pid_exists(pid) and not (exit_file
                                        and os.path.exists(exit_file)):
        state, cmd = ps_command(pid)
    if state == "gone":
        out["result"] = _mark_exited(ctx, sq, st, kind="squad_stop")
        out["was_running"] = False
        return out, "squad %s was not running; marked stopped" % sq["name"]
    if state == "unknown":
        raise cli.PMError((BUSY_TEXT + "; nothing was signalled, try again")
                          % (sq["name"], pid))
    if not is_lead_cmd(cmd, bool(exit_file)):
        raise cli.PMError("refusing to signal pid %s: its command line is "
                          "not %s (%r); clear it with `pm squad update "
                          "%s --clear-lead --status stopped`"
                          % (pid, "the lead's wrapper" if exit_file
                             else "claude", cmd, sq["name"]))
    # A wrapped lead leads its process group: signal the group, so claude
    # gets it (the wrapper only notes it and waits).
    gone, out["signals"] = terminate(
        pid, kill=os.killpg if exit_file else None)
    if not gone:
        raise cli.PMError("pid %s did not exit after %s"
                          % (pid, ", ".join(out["signals"])))
    out["was_running"] = True
    out["result"] = _mark_exited(ctx, sq, st, kind="squad_stop")
    return out, "stopped squad %s (pid %s, %s)" % (
        sq["name"], pid, " then ".join(out["signals"]))


def cmd_logs(ctx, args):
    sq = _require_squad(ctx, args.name)
    st = read_state(ctx.project, sq["name"])
    log = lead_log(ctx.project, sq, st)
    if not log or not os.path.exists(log):
        raise cli.PMError("no log for squad %r (launch it first)"
                          % sq["name"])
    if args.lines < 1:
        raise ValueError("--lines must be at least 1")
    raw = _tail_lines(log)
    lines = raw if args.raw else summarize(raw)
    if not args.raw and st.get("host") == "codex":
        from pmtool import codex_preflight  # codex exec --json lines
        lines = codex_preflight.summarize(raw) or raw
    # Masked as one text before the last N are taken (a key block may
    # cross that cut, or the start of the tail read).
    from pmtool import transcript_mask
    lines = transcript_mask.mask_lines(
        lines, transcript_mask.model_keys(ctx.conn))[-args.lines:]
    from pmtool import ref_fence  # the lead's words: fenced for an agent
    return {"squad": sq["name"], "log": log, "raw": bool(args.raw),
            "lines": lines}, (ref_fence.block(
                "Lead log of squad %s, last %d line(s)" % (sq["name"],
                                                          len(lines)),
                "\n".join(lines), "what the lead and its tools wrote")
                if lines else "(log is empty)")


# ---------------------------------------------------------------- parser

def _run_options(p, launch):
    p.add_argument("name")
    if launch:
        p.add_argument("--goal", help="the lead's goal (default: the "
                                      "squad's goal)")
    else:
        p.add_argument("--message", help="prompt for the resumed session "
                                         "(default: %r)"
                       % DEFAULT_RESUME_MESSAGE.format(name="NAME"))
    p.add_argument("--model", help="lead model (default: %s); a model "
                                   "on the codex runner runs the lead as a "
                                   "headless codex exec session"
                   % ("the squad's lead model (pm squad update NAME "
                      "--lead-model M), else its worker_model" if launch
                      else "the session's"))
    p.add_argument("--max-minutes", dest="max_minutes", type=int,
                   metavar="N",
                   help="a Codex lead's time limit in minutes, 1 to 1440 "
                        "(default: the model's options.max_minutes, else "
                        "90; a resume keeps the stored one); pm also stops "
                        "it at its --budget")
    p.add_argument("--max-turns", dest="max_turns", type=int, metavar="N",
                   help="default %d" % DEFAULT_MAX_TURNS)
    b = p.add_mutually_exclusive_group()
    b.add_argument("--budget", type=float, metavar="USD",
                   help="--max-budget-usd, passed to each launch and "
                        "resume (%s; 0 = no cap)"
                        % ("default none" if launch
                           else "default: the stored one"))
    b.add_argument("--no-budget", dest="no_budget", action="store_true",
                   help="no cost cap; stored, so later resumes stay "
                        "uncapped")
    p.add_argument("--trust", choices=TRUST_PROFILES,
                   help="permission profile (default %sbroad, which adds "
                        "Bash(python3 *); tight leaves it out)"
                        % ("" if launch else "the launch's, else "))
    p.add_argument("--allow", action="extend", nargs="+", default=[],
                   metavar="PATTERN",
                   help="extra --allowedTools entry, e.g. 'Bash(npm *)' "
                        "(repeatable)")
    p.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="print the lead's argv (claude, or codex with "
                        "its prompt), cwd and environment changes, and "
                        "exit")


def register(ssub):
    """Add the runtime commands to the ``pm squad`` subparsers."""
    p = cli.add_command(ssub, "launch", cmd_launch,
                        "start a squad lead as a headless claude (or "
                        "codex) session")
    _run_options(p, launch=True)

    p = cli.add_command(ssub, "ps", cmd_ps, "squad leads: status, pid, "
                                            "session totals, last result")
    p.add_argument("--archived", action="store_true",
                   help="also archived squads (left out by default)")

    p = cli.add_command(ssub, "stop", cmd_stop,
                        "stop a squad lead (SIGINT, then SIGTERM)")
    p.add_argument("name")

    p = cli.add_command(ssub, "logs", cmd_logs,
                        "summary (or raw tail) of a lead's stream-json log")
    p.add_argument("name")
    p.add_argument("--lines", type=int, default=40, metavar="N")
    p.add_argument("--raw", action="store_true", help="raw jsonl lines")

    p = cli.add_command(ssub, "resume", cmd_resume,
                        "relaunch a stopped lead with --resume")
    _run_options(p, launch=False)
