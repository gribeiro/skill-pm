"""Supervisor for one ``pm worker launch`` runner process.

Usage (run by path, ``python3 -I worker_wrap.py``, never imported by the
runner's cwd)::

    worker_wrap.py EXIT_FILE STDIN_FILE|- -- ARGV...

Runs ``ARGV`` (no shell) with stdin from ``STDIN_FILE`` (``-``: /dev/null)
and the wrapper's own stdout/stderr (the transcript), waits for it, and
writes ``EXIT_FILE`` as JSON: ``{returncode, signal, signals_received,
ended, error}``. ``pm worker launch`` starts it in a new session, so
``pm worker stop`` signals the whole process group; the wrapper itself
only notes the signals it gets and keeps waiting, so the exit file is
written unless it is SIGKILLed. Exits with the runner's return code.
Standard library only; it must not import pmtool (cwd is a worktree).
"""

import json
import os
import signal
import subprocess
import sys
import time


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, sort_keys=True)
    os.replace(tmp, path)


def main(argv):
    if len(argv) < 4 or argv[2] != "--":
        sys.stderr.write("usage: worker_wrap.py EXIT_FILE STDIN_FILE|- -- "
                         "ARGV...\n")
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
    try:
        with stdin:
            proc = subprocess.Popen(cmd, stdin=stdin,
                                    restore_signals=True)
    except OSError as e:
        out.update(returncode=127, ended=_now(),
                   error="can't start %s: %s" % (cmd[0], e.strerror))
        _write(exit_file, out)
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
    return rc if rc >= 0 else 128 - rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
