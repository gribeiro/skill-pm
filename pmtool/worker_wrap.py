"""Supervisor for one ``pm worker launch`` runner process.

Usage (run by path, ``python3 -I worker_wrap.py``, never imported by the
runner's cwd)::

    worker_wrap.py [--then JSON_ARGV] EXIT_FILE STDIN_FILE|- -- ARGV...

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


def _watchdog(rfd, pgid):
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
        if data != b"done":
            os.killpg(pgid, signal.SIGTERM)
            deadline = time.monotonic() + GRACE
            while time.monotonic() < deadline:
                time.sleep(0.1)
                os.killpg(pgid, 0)  # ProcessLookupError once all are gone
            os.killpg(pgid, signal.SIGKILL)
    except (OSError, ValueError):
        pass
    os._exit(0)


def _start_watchdog():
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
        _watchdog(rfd, os.getppid())
    os.close(rfd)
    return wfd


def _then(argv, received):
    """Run ``argv`` (``--then``) unless a signal was received; never
    raises."""
    if not argv or any(received):
        return
    try:
        with open(os.devnull, "r+b") as null:
            subprocess.run(argv, stdin=null, stdout=null, stderr=null,
                           close_fds=True, timeout=THEN_TIMEOUT)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        pass


def main(argv):
    then = None
    if len(argv) >= 2 and argv[0] == "--then":
        import json
        try:
            then = json.loads(argv[1])
        except ValueError:
            then = None
        if not (isinstance(then, list) and then
                and all(isinstance(a, str) for a in then)):
            sys.stderr.write("worker_wrap.py: --then takes a JSON list of "
                             "strings\n")
            return 2
        argv = argv[2:]
    if len(argv) < 4 or argv[2] != "--":
        sys.stderr.write("usage: worker_wrap.py [--then JSON_ARGV] "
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
        return 126
    watch = _start_watchdog()
    try:
        with stdin:
            proc = subprocess.Popen(cmd, stdin=stdin,
                                    restore_signals=True)
    except OSError as e:
        out.update(returncode=127, ended=_now(),
                   error="can't start %s: %s" % (cmd[0], e.strerror))
        _write(exit_file, out)
        _done(watch)
        _then(then, received)
        return 127
    while True:
        try:
            rc = proc.wait()
            break
        except InterruptedError:
            continue
    out["returncode"] = rc
    if rc < 0:
        try:
            out["signal"] = signal.Signals(-rc).name
        except ValueError:
            out["signal"] = str(-rc)
    out["ended"] = _now()
    _write(exit_file, out)
    _done(watch)
    _then(then, received)
    return rc if rc >= 0 else 128 - rc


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
