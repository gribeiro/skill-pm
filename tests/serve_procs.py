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
  With ``any_command`` it lists every process naming the folder (a fake
  agent copied into it, its wrapper), not only servers; the watchdogs of
  scripts/proc_watch.py are told apart by :func:`is_watch_cmd`.
* :func:`stop_in` stops every process naming a folder or working in it,
  until none is left: a test class's last cleanup for a folder only its
  own helpers use (tests/test_roadmap_view.py's owner runs).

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


WATCH_TAG = "--pm-proc-watch"   # scripts/proc_watch.py's TAG


def proc_watch():
    """scripts/proc_watch.py, loaded by path once per process: for a test
    to start a helper that ends when the test process is gone
    (``proc_watch().popen(argv)``)."""
    import importlib.util
    import sys
    mod = sys.modules.get("pm_proc_watch")
    if mod is None:
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "scripts", "proc_watch.py")
        spec = importlib.util.spec_from_file_location("pm_proc_watch", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod = sys.modules.setdefault("pm_proc_watch", mod)
    return mod


def is_watch_cmd(command):
    """``command`` is a watchdog of scripts/proc_watch.py."""
    return WATCH_TAG in command.split()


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


def left_under(*folders, rows=None, any_command=False):
    """``[(pid, command)]`` of the ``pm serve`` processes (with
    ``any_command``: of all processes but the watchdogs) whose command
    line names one of ``folders``. One ``ps`` call."""
    spellings = _spellings(folders)
    if not spellings:
        return []
    me = os.getpid()
    return [(pid, cmd) for pid, cmd in (_ps() if rows is None else rows)
            if pid != me and _names(cmd, spellings)
            and ((any_command and not is_watch_cmd(cmd))
                 or is_serve_cmd(cmd))]


def watchers_under(*folders, rows=None):
    """``[(pid, command)]`` of the scripts/proc_watch.py watchdogs whose
    command line names one of ``folders`` (their report file)."""
    spellings = _spellings(folders)
    return [(pid, cmd) for pid, cmd in (_ps() if rows is None else rows)
            if is_watch_cmd(cmd) and _names(cmd, spellings)]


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


def _cwds():
    """``{pid: working directory}`` of this user's processes (``lsof``),
    ``{}`` when it can't tell."""
    try:
        out = subprocess.run(["lsof", "-a", "-d", "cwd", "-u",
                              str(os.getuid()), "-Fpn"],
                             capture_output=True, text=True, timeout=30,
                             stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    cwds, pid = {}, None
    for line in out.splitlines():
        if line.startswith("p") and line[1:].isdigit():
            pid = int(line[1:])
        elif line.startswith("n") and pid is not None:
            cwds[pid] = line[1:]
    return cwds


def running_in(*folders, rows=None, cwds=None):
    """``[(pid, command)]`` of every process (watchdogs included) whose
    command line names one of ``folders`` or whose working directory is
    inside one: what scripts/browser_sweep.py counts as left behind in a
    job's folder. Never this process."""
    spellings = _spellings(folders)
    if not spellings:
        return []
    rows = _ps() if rows is None else rows
    cwds = _cwds() if cwds is None else cwds
    me = os.getpid()
    return [(pid, cmd) for pid, cmd in rows if pid != me and (
        _names(cmd, spellings) or _names(cwds.get(pid, ""), spellings))]


def stop_in(*folders, wait=20.0):
    """Stop (SIGTERM, then SIGKILL) every process :func:`running_in` lists
    for ``folders``, again and again until two looks in a row find none or
    ``wait`` seconds pass: one that was starting while the last was
    stopped is caught too. For a test class's last cleanup, with a folder
    only its own helpers use. ``[(pid, command)]`` of those found."""
    deadline = time.monotonic() + wait
    found, quiet = [], 0
    while quiet < 2 and time.monotonic() < deadline:
        now = running_in(*folders)
        if now:
            quiet = 0
            found += now
            stop([pid for pid, _ in now], wait=3.0)
        else:
            quiet += 1
            time.sleep(0.2)
    return found


def settle(folders, wait=3.0, any_command=False):
    """:func:`left_under`, giving servers asked to stop just before (a
    cleanup that sent SIGTERM without waiting) ``wait`` seconds to go."""
    deadline = time.monotonic() + wait
    found = left_under(*folders, any_command=any_command)
    while found and time.monotonic() < deadline:
        time.sleep(0.1)
        found = left_under(*folders, any_command=any_command)
    return found


def wait_watchers(folders, wait=10.0):
    """Give the watchdogs naming ``folders`` ``wait`` seconds to end (each
    ends once its helper is gone, stopping it first when its owner is
    gone); SIGKILL those still there and return them."""
    deadline = time.monotonic() + wait
    found = watchers_under(*folders)
    while found and time.monotonic() < deadline:
        time.sleep(0.1)
        found = watchers_under(*folders)
    for pid, _ in found:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    return found
