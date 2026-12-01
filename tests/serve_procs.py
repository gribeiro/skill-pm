"""``pm serve`` processes a test left behind, found by the temp folder their
command line names (test-leaves-detached-board-servers).

A board server a test starts names that test's temp folder on its command
line: ``pm --repo <temp> serve ...`` (``pm serve --ensure`` passes its
working directory on as ``--repo``) or a copy of ``bin/pm`` in it. Only
such processes are ever looked at, so the user's own board, another
project's and other workers' test servers are never touched.

* :func:`stop_under` stops them: a test's cleanup, registered first thing
  in ``setUp`` so it also runs when ``setUp`` fails.
* :func:`left_under` lists them: scripts/run_tests.py calls it once per
  test process after it ended, stops what it finds and fails the run.

Standard library only, no pmtool import: scripts/run_tests.py loads this
file by path (importing the ``tests`` package would change its own
environment).
"""

import os
import signal
import subprocess
import time


def is_serve_cmd(command):
    """``command`` runs pm (``.../pm`` or ``-m pmtool``) with a ``serve``
    argument after it (pmtool.server._is_serve_cmd: not "serve" anywhere,
    so a test runner naming test_serve_ensure is not one)."""
    words = command.split()
    for i, w in enumerate(words):
        if (os.path.basename(w) == "pm"
                or (w == "pmtool" and i and words[i - 1] == "-m")):
            return "serve" in words[i + 1:]
    return False


def _spellings(folders):
    """Each folder as given and resolved (``/var/...`` is
    ``/private/var/...`` on macOS), without a trailing slash."""
    out = set()
    for f in folders:
        if not f:
            continue
        for p in (os.path.abspath(f), os.path.realpath(f)):
            p = p.rstrip(os.sep)
            if len(p) > 1:
                out.add(p)
                if p.startswith("/private/"):  # /var, /tmp on macOS
                    out.add(p[len("/private"):])
    return out


def _names(command, spellings):
    for s in spellings:
        i = command.find(s)
        while i != -1:
            end = i + len(s)
            if end == len(command) or command[end] in (os.sep, " ", "\t"):
                return True
            i = command.find(s, end)
    return False


def _ps():
    try:
        out = subprocess.run(["ps", "-Ao", "pid=,command="],
                             capture_output=True, text=True, timeout=30,
                             stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    rows = []
    for line in out.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and parts[0].isdigit():
            rows.append((int(parts[0]), parts[1]))
    return rows


def left_under(*folders, rows=None):
    """``[(pid, command)]`` of the ``pm serve`` processes whose command line
    names one of ``folders``. One ``ps`` call."""
    spellings = _spellings(folders)
    if not spellings:
        return []
    me = os.getpid()
    return [(pid, cmd) for pid, cmd in (_ps() if rows is None else rows)
            if pid != me and is_serve_cmd(cmd) and _names(cmd, spellings)]


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:  # a zombie of ours is gone for every purpose here
        done, _ = os.waitpid(pid, os.WNOHANG)
        return done == 0
    except ChildProcessError:
        return True


def stop(pids, wait=5.0):
    """SIGTERM ``pids``, then SIGKILL what is left after ``wait`` seconds;
    the pids that were still running when asked."""
    asked = []
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
            asked.append(pid)
        except OSError:
            pass
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline and any(_alive(p) for p in asked):
        time.sleep(0.05)
    for pid in asked:
        if _alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    return asked


def stop_under(*folders):
    """Stop every ``pm serve`` naming one of ``folders``; ``[(pid,
    command)]`` of those found. For a test's ``addCleanup``."""
    found = left_under(*folders)
    stop([pid for pid, _ in found])
    return found


def settle(folders, wait=3.0):
    """:func:`left_under`, giving servers asked to stop just before (a
    cleanup that sent SIGTERM without waiting) ``wait`` seconds to go."""
    deadline = time.monotonic() + wait
    found = left_under(*folders)
    while found and time.monotonic() < deadline:
        time.sleep(0.1)
        found = left_under(*folders)
    return found
