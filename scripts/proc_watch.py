#!/usr/bin/env python3
"""A watchdog that ends a helper process when the process that started it
is gone (test-helpers-cannot-outlive-a-killed-run).

Cleanup code (``addCleanup``, ``atexit``, a signal handler) never runs
when a test process is SIGKILLed or crashes, so a helper it started (a
headless Chrome, a stand-in ``sleep``, a board server) would run on with
parent pid 1; ten such helpers once burned every core for 9.5 hours. The
helper can't always check for itself (Chrome can't), so :func:`watch`
starts this script as a second, tiny process in a session of its own:

* it holds the read end of a pipe whose write end only the owner (the
  process that called :func:`watch`) holds, so the owner's death, however
  it happens, is an end of file here at once; no pid is polled, so a
  reused pid can't fool it;
* then it stops the helper: its whole process group when the helper leads
  one (started with ``start_new_session=True``), else the one pid;
  SIGTERM, and SIGKILL after a grace period. With ``--chrome-profile`` it
  also stops whatever still names that profile and removes it
  (scripts/chrome_procs.py);
* it does the same ``--deadline-s`` seconds after it started, when given,
  on the monotonic clock: a machine sleep jumps the wall clock while every
  process is frozen (kb machine-sleep-jumps-the-wall-clock) and must not
  count as the helper's time;
* it exits by itself as soon as the helper is gone (a normal stop).

When it had to stop a helper and ``--report FILE`` was given (scripts/
run_tests.py sets ``$PM_TEST_LEFTOVERS`` for each test process, and
:func:`watch` passes it on), it appends a line saying so; the runner then
fails that test process.

Usage (from Python; the command line is this module's own business):

    proc_watch = load()            # or import it by path
    proc = subprocess.Popen(cmd, start_new_session=True)
    proc_watch.watch(proc.pid, label="chrome")

:func:`popen` does both. Standard library only, no pmtool import.
"""

import os
import select
import signal
import subprocess
import sys
import time

REPORT_ENV = "PM_TEST_LEFTOVERS"
OFF_ENV = "PM_PROC_WATCH"
TAG = "pm-proc-watch"     # on the watchdog's command line, to tell it apart
TICK_S = 0.25
RELEASE = b"released\n"
GRACE_S = 3.0

_KEEP = []   # (watchdog Popen) per helper: holds the pipe's write end open


def _group_of(pid):
    """``pid``'s process group when it leads one of its own (not ours),
    else None."""
    try:
        pgid = os.getpgid(pid)
    except OSError:
        return None
    if pgid == pid and pgid != os.getpgrp():
        return pgid
    return None


def watch(pid, label="helper", deadline_s=None, chrome_profile=None,
          report=None):
    """Start a watchdog that stops ``pid`` (its group if it leads one) when
    this process is gone, or ``deadline_s`` seconds from now. Returns the
    watchdog's Popen, or None if it couldn't start (the helper is then
    left to its owner's cleanup, as before). ``$PM_PROC_WATCH=0`` turns
    it off (a test of what happens without one)."""
    if os.environ.get(OFF_ENV, "").strip() == "0":
        return None
    if report is None:
        report = os.environ.get(REPORT_ENV) or ""
    group = _group_of(pid)
    cmd = [sys.executable, "-I", os.path.abspath(__file__), "--" + TAG,
           "--pid", str(pid), "--group", str(group or 0),
           "--deadline-s", "%.3f" % (deadline_s or 0), "--label", label]
    if report:
        cmd += ["--report", report]
    if chrome_profile:
        cmd += ["--chrome-profile", str(chrome_profile)]
    try:
        w = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL,
                             start_new_session=True, close_fds=True)
    except OSError:
        return None
    for old in [k for k in _KEEP if k.poll() is not None]:  # reap the done
        _KEEP.remove(old)
        old.stdin.close()
    _KEEP.append(w)
    return w


def release(w):
    """Tell watchdog ``w`` (from :func:`watch`) that its starter stopped the
    helper itself: it then stops what is left of the group (members that
    were killed but not yet reaped still count as in it) without
    reporting it, and exits."""
    if w is None:
        return
    try:
        w.stdin.write(RELEASE)
        w.stdin.close()
    except (OSError, ValueError):
        pass


def popen(cmd, label=None, deadline_s=None, **kw):
    """``subprocess.Popen(cmd, start_new_session=True, **kw)`` plus a
    :func:`watch` on it: a helper that ends when its starter is gone."""
    kw["start_new_session"] = True
    proc = subprocess.Popen(cmd, **kw)
    watch(proc.pid, label or os.path.basename(str(cmd[0])), deadline_s)
    return proc


def is_watch_cmd(command):
    """Whether a ``ps`` command line is one of these watchdogs."""
    return ("--" + TAG) in command.split()


# --------------------------------------------------------- the watchdog side

def _exists(pid, group):
    try:
        if group:
            os.killpg(group, 0)
        else:
            os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _signal(pid, group, sig):
    try:
        if group:
            os.killpg(group, sig)
        else:
            os.kill(pid, sig)
    except OSError:
        pass


def _stop(pid, group):
    _signal(pid, group, signal.SIGTERM)
    end = time.monotonic() + GRACE_S
    while time.monotonic() < end and _exists(pid, group):
        time.sleep(0.05)
    if _exists(pid, group):
        _signal(pid, group, signal.SIGKILL)


def _stop_chrome_profile(path):
    import importlib.util
    here = os.path.dirname(os.path.abspath(__file__))
    spec = importlib.util.spec_from_file_location(
        "pm_chrome_procs", os.path.join(here, "chrome_procs.py"))
    cp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cp)
    cp.stop_and_remove(path, wait=2.0)   # kept when ps gives no answer


def _report(path, line):
    try:
        with open(path, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def watchdog(pid, group, deadline_s, label, report, chrome_profile):
    """The loop: until the helper is gone (exit quietly), the owner is gone
    or ``deadline_s`` (0: none) passed on the monotonic clock (stop the
    helper)."""
    why = None
    deadline = time.monotonic() + deadline_s if deadline_s else 0
    fd = sys.stdin.fileno()
    while _exists(pid, group):
        if deadline and time.monotonic() >= deadline:
            why = "its deadline passed"
            break
        try:
            r, _, _ = select.select([fd], [], [], TICK_S)
        except InterruptedError:
            continue
        if r:
            try:
                data = os.read(fd, 4096)
            except OSError:
                data = b""
            if data.startswith(RELEASE[:1]) and RELEASE.strip() in data:
                _stop(pid, group)   # its starter stopped it: no report
                return 0
            if not data:
                why = "the process that started it is gone"
                break
    else:
        return 0
    if not _exists(pid, group):
        return 0   # it ended while we waited (its starter stopped it, then
        #            ended within the same tick): nothing was left behind
    _stop(pid, group)
    if chrome_profile:
        try:
            _stop_chrome_profile(chrome_profile)
        except Exception:
            pass
    if report:
        _report(report, "%s pid %d%s: stopped by its watchdog, %s"
                % (label, pid, " (process group)" if group else "", why))
    return 0


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--" + TAG, dest="tag", action="store_true",
                    required=True)
    ap.add_argument("--pid", type=int, required=True)
    ap.add_argument("--group", type=int, default=0)
    ap.add_argument("--deadline-s", type=float, default=0)
    ap.add_argument("--label", default="helper")
    ap.add_argument("--report", default="")
    ap.add_argument("--chrome-profile", default="")
    a = ap.parse_args(argv)
    for sig in (signal.SIGHUP, signal.SIGINT):   # a terminal's, not ours
        signal.signal(sig, signal.SIG_IGN)
    return watchdog(a.pid, a.group, a.deadline_s, a.label, a.report,
                    a.chrome_profile)


if __name__ == "__main__":
    sys.exit(main())
