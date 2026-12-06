"""Supervisor for one ``pm worker launch`` runner process.

Usage (run by path, ``python3 -I worker_wrap.py``, never imported by the
runner's cwd)::

    worker_wrap.py [--then JSON_ARGV] [--finish JSON_ARGV] [--skill]
                   [--deadline SECONDS] [--check JSON_ARGV]
                   [--check-every SECONDS] EXIT_FILE STDIN_FILE|- -- ARGV...

Runs ``ARGV`` (no shell) with stdin from ``STDIN_FILE`` (``-``: /dev/null)
and the wrapper's own stdout/stderr (the transcript), waits for it, and
writes ``EXIT_FILE`` as JSON: ``{returncode, signal, signals_received,
ended, error}``. ``pm worker launch`` starts it in a new session, so
``pm worker stop`` signals the whole process group; the wrapper itself
only notes the signals it gets and keeps waiting, so the exit file is
written unless it is SIGKILLed. Exits with the runner's return code.
Standard library only; it must not import pmtool (cwd is a worktree).

``--then JSON_ARGV`` (a JSON list): once the exit file is written, and
only when the runner ended on its own (the wrapper received no signal: a
stop is meant), run that command (stdin and stdout on /dev/null, the
wrapper's environment and process group) and wait for it, at most
:data:`THEN_TIMEOUT` seconds. Squad leads use it to run ``pm squad wake
NAME --after-run EXIT_FILE``: a message that came in while the lead was
ending its turn wakes it again (docs/squad-messages.md, section 12.4).

``--finish JSON_ARGV`` runs pm's worker completion callback for every
recorded exit, including a deadline. The watchdog runs it after killing
the process group at a deadline. It has a bounded wait like ``--then``.

``--skill`` (a Skill board saved job segment, docs/skill-board.md section
3): the exit file also records ``elapsed_seconds`` (the runner's time on the
monotonic clock), and after an ordinary exit too the watchdog SIGKILLs
whatever is left in the process group before ``--finish`` runs, so the
finisher sees the group cleaned up. ``--then`` is not used with it.

``--deadline SECONDS``: the runner's time limit (``pm worker launch
--max-minutes``), counted on the monotonic clock, which does not run while
the machine sleeps (a closed lid is not the worker's time). At the limit
the wrapper sends SIGTERM to its process group (the runner and whatever
it started there; the wrapper ignores its own), waits up to
:data:`GRACE` seconds for the runner, SIGKILLs it if it is still there,
writes the exit file with ``"deadline": true``, then has the watchdog
SIGKILL whatever is left in the group (the wrapper included), so nothing
it started outlives the limit. ``--then`` does not run after a deadline.

``--check JSON_ARGV`` (a JSON list) and ``--check-every SECONDS``: while
the runner runs, every that many seconds on the monotonic clock, run that
command (stdin on /dev/null, its stdout read, at most
:data:`CHECK_TIMEOUT` seconds) and wait for it. Exit status
:data:`CHECK_STOP` means "stop it now": the wrapper stops the runner as at
the time limit, and the exit file records ``"cost_cap"`` (the JSON object
the check printed, else true). Any other status, a timeout or a failure to
start it means "carry on". A Codex squad lead with a cost cap uses it with
``pmtool/lead_cost_check.py`` (pmtool/lead_cost_cap.py): pm counts what
the run spent, so the cap doesn't depend on the lead. ``--then`` does not
run after such a stop.

If the wrapper itself dies without finishing (SIGKILL, a crash), the
runner would carry on orphaned while its run is reported lost. So the
wrapper first forks a watchdog in a process group of its own, joined to it
by a pipe: when the pipe closes before the wrapper wrote "done" on it, the
watchdog sends SIGTERM to the wrapper's process group (the runner and
whatever it started there), then SIGKILL after :data:`GRACE` seconds.
What remains possible: killing the watchdog and the wrapper together with
SIGKILL (by pid, not by group) still leaves the runner running, and a
child that moved itself to a new process group or session escapes the
group signal (``pm worker launch`` starts its own workers that way).
"""

import os
import signal
import subprocess
import sys
import time

GRACE = 10.0  # seconds between the watchdog's SIGTERM and SIGKILL
THEN_TIMEOUT = 300.0  # seconds a --then command may take
TICK = 0.2  # seconds between checks while a deadline runs
CHECK_TIMEOUT = 60.0  # seconds a --check command may take
CHECK_STOP = 3  # a --check command's exit status for "stop the runner"


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _state_file():
    """pmtool/state_file.py, loaded by path: this script runs with
    ``python3 -I`` and must not import the pmtool package."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "_pm_state_file", os.path.join(os.path.dirname(
            os.path.abspath(__file__)), "state_file.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write(path, data):
    """Write the exit file through a temp file of this write's own
    (``state_file.write_json``)."""
    _state_file().write_json(path, data, indent=None)


def _watchdog(rfd, pgid, finish):
    """Child side of :func:`_start_watchdog`: never returns."""
    try:
        os.setpgid(0, 0)  # out of the group it will signal
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, signal.SIG_IGN)
        # Hold nothing open the runner's readers wait on (the transcript).
        null = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(null, fd)
        os.closerange(3, rfd)
        os.closerange(rfd + 1, 65536)
        data = b""
        while True:
            try:
                chunk = os.read(rfd, 16)
            except InterruptedError:
                continue
            if not chunk:
                break
            data += chunk
        if data == b"kill":
            # The wrapper's deadline: it has written the exit file; end
            # what is left of the group (the wrapper too) at once.
            try:
                os.killpg(pgid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            _callback(finish)
        elif data != b"done":
            os.killpg(pgid, signal.SIGTERM)
            deadline = time.monotonic() + GRACE
            while time.monotonic() < deadline:
                time.sleep(0.1)
                os.killpg(pgid, 0)  # ProcessLookupError once all are gone
            os.killpg(pgid, signal.SIGKILL)
    except (OSError, ValueError):
        pass
    os._exit(0)


def _start_watchdog(finish):
    """Fork the watchdog; the pipe's write end (write ``done`` to it, then
    exit, when the runner has ended), or None when it can't be started.

    Only a wrapper that leads its own process group (``pm worker launch``,
    the request assistant and squad leads start it in a new session) gets
    one: signalling the group of whoever ran it in the foreground would
    hit that caller too."""
    if not hasattr(os, "fork") or os.getpgid(0) != os.getpid():
        return None
    try:
        rfd, wfd = os.pipe()
        pid = os.fork()
    except OSError:
        return None
    if pid == 0:
        os.close(wfd)
        _watchdog(rfd, os.getppid(), finish)
    os.close(rfd)
    return wfd


def _callback(argv):
    """Run a supervisor callback with a time limit."""
    if not argv:
        return
    try:
        with open(os.devnull, "r+b") as null:
            subprocess.run(argv, stdin=null, stdout=null, stderr=null,
                           close_fds=True, timeout=THEN_TIMEOUT)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        pass


def _check(argv):
    """Run a ``--check`` command: ``(stop, report)``. ``stop`` is True only
    for exit status :data:`CHECK_STOP`; ``report`` is the JSON object it
    printed, else True."""
    try:
        with open(os.devnull, "r+b") as null:
            r = subprocess.run(argv, stdin=null, stdout=subprocess.PIPE,
                               stderr=null, close_fds=True,
                               timeout=CHECK_TIMEOUT)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return False, None
    if r.returncode != CHECK_STOP:
        return False, None
    import json
    try:
        report = json.loads((r.stdout or b"").decode("utf-8", "replace"))
    except ValueError:
        report = None
    return True, report if isinstance(report, dict) else True


def _seconds(value, flag):
    try:
        out = float(value)
    except ValueError:
        out = 0
    if not out > 0:
        raise ValueError("%s takes a number of seconds above 0" % flag)
    return out


def _options(argv):
    """``(then, finish, deadline, skill, check, rest)`` from the leading
    options; ``check`` is ``(argv, every)`` or None."""
    then = finish = deadline = check = None
    every = None
    skill = False
    while argv and argv[0] == "--skill" or len(argv) >= 2 and argv[0] in (
            "--then", "--finish", "--deadline", "--check", "--check-every"):
        if argv[0] == "--skill":
            skill = True
            argv = argv[1:]
            continue
        if argv[0] == "--check-every":
            every = _seconds(argv[1], "--check-every")
        elif argv[0] != "--deadline":
            import json
            try:
                command = json.loads(argv[1])
            except ValueError:
                command = None
            if not (isinstance(command, list) and command
                    and all(isinstance(a, str) for a in command)):
                raise ValueError("%s takes a JSON list of strings" % argv[0])
            if argv[0] == "--then":
                then = command
            elif argv[0] == "--check":
                check = command
            else:
                finish = command
        else:
            deadline = _seconds(argv[1], "--deadline")
        argv = argv[2:]
    if (check is None) != (every is None):
        raise ValueError("--check and --check-every go together")
    return then, finish, deadline, skill, \
        (check, every) if check else None, argv


def main(argv):
    try:
        then, finish, deadline, skill, check, argv = _options(argv)
    except ValueError as e:
        sys.stderr.write("worker_wrap.py: %s\n" % e)
        return 2
    if len(argv) < 4 or argv[2] != "--":
        sys.stderr.write("usage: worker_wrap.py [--then JSON_ARGV] "
                         "[--finish JSON_ARGV] [--skill] [--deadline SECONDS] "
                         "[--check JSON_ARGV --check-every SECONDS] "
                         "EXIT_FILE STDIN_FILE|- -- ARGV...\n")
        return 2
    exit_file, stdin_file, cmd = argv[0], argv[1], argv[3:]
    received = []

    def note(signum, frame):
        received.append(signal.Signals(signum).name)

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, note)
    out = {"returncode": None, "signal": None, "signals_received": received,
           "ended": None, "error": None}
    try:
        stdin = open(stdin_file if stdin_file != "-" else os.devnull, "rb")
    except OSError as e:
        out.update(returncode=126, ended=_now(),
                   error="can't open stdin file: %s" % e.strerror)
        _write(exit_file, out)
        _callback(finish)
        return 126
    watch = _start_watchdog(finish)
    started = time.monotonic()
    try:
        with stdin:
            proc = subprocess.Popen(cmd, stdin=stdin,
                                    restore_signals=True)
    except OSError as e:
        out.update(returncode=127, ended=_now(),
                   error="can't start %s: %s" % (cmd[0], e.strerror))
        if skill:
            out["elapsed_seconds"] = 0
        _write(exit_file, out)
        _callback(finish)
        _done(watch)
        if not received and not skill:
            _callback(then)
        return 127
    stopped = {}
    rc = _wait(proc, deadline, check, stopped)
    if rc is None:  # the time limit, or the --check command said stop
        if "cost_cap" in stopped:
            out["cost_cap"] = stopped["cost_cap"]
        else:
            out["deadline"] = True
        rc = _stop_at_deadline(proc)
    out["returncode"] = rc
    if rc < 0:
        try:
            out["signal"] = signal.Signals(-rc).name
        except ValueError:
            out["signal"] = str(-rc)
    out["ended"] = _now()
    if skill:
        out["elapsed_seconds"] = round(time.monotonic() - started, 3)
    _write(exit_file, out)
    if out.get("deadline") or out.get("cost_cap") or (
            skill and watch is not None):
        # The watchdog ends what is left of the group, then runs --finish.
        _end_group(watch)
        _callback(finish)
        return rc if rc >= 0 else 128 - rc
    if skill:  # no watchdog to clean up: --finish checks the group itself
        _callback(finish)
        return rc if rc >= 0 else 128 - rc
    _callback(finish)
    _done(watch)
    if not received:
        _callback(then)
    return rc if rc >= 0 else 128 - rc


def _wait(proc, deadline, check=None, stopped=None):
    """The runner's return code, or None when ``deadline`` seconds passed
    first on the monotonic clock or the ``check`` command (``(argv,
    every)``) said stop; then ``stopped["cost_cap"]`` holds the check's
    report (no deadline and no check: wait as long as it runs)."""
    if not deadline and not check:
        while True:
            try:
                return proc.wait()
            except InterruptedError:
                continue
    now = time.monotonic()
    end = now + deadline if deadline else None
    due = now + check[1] if check else None
    while True:
        rc = proc.poll()
        if rc is not None:
            return rc
        now = time.monotonic()
        if end is not None and end - now <= 0:
            return None
        if due is not None and now >= due:
            stop, report = _check(check[0])
            if stop and proc.poll() is None:
                if stopped is not None:
                    stopped["cost_cap"] = report
                return None
            due = time.monotonic() + check[1]
            continue
        left = min(x - now for x in (end, due) if x is not None)
        time.sleep(max(0.0, min(TICK, left)))


def _leads_group():
    return os.getpgid(0) == os.getpid()


def _stop_at_deadline(proc):
    """SIGTERM to the wrapper's process group (the wrapper ignores its
    own), then SIGKILL to the runner after :data:`GRACE` seconds if it is
    still there; the runner's return code."""
    if _leads_group():
        old = signal.signal(signal.SIGTERM, signal.SIG_IGN)
        try:
            os.killpg(os.getpgid(0), signal.SIGTERM)
        except OSError:
            pass
        finally:
            signal.signal(signal.SIGTERM, old)
    else:  # never signal the group of whoever ran it in the foreground
        try:
            proc.terminate()
        except OSError:
            pass
    end = time.monotonic() + GRACE
    while proc.poll() is None and time.monotonic() < end:
        time.sleep(TICK)
    if proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass
    while True:
        try:
            return proc.wait()
        except InterruptedError:
            continue


def _end_group(watch):
    """After a deadline: the watchdog SIGKILLs what is left of the
    wrapper's process group (the wrapper too, once its exit file is
    written)."""
    if watch is None:
        return
    try:
        os.write(watch, b"kill")
        os.close(watch)
    except OSError:
        return
    time.sleep(GRACE)  # the watchdog's SIGKILL ends this wait


def _done(watch):
    """Tell the watchdog the runner ended normally."""
    if watch is not None:
        try:
            os.write(watch, b"done")
            os.close(watch)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
