#!/usr/bin/env python3
"""Headless Chrome's temp profiles and processes: start-up bookkeeping,
cleanup at exit and on a signal, and a sweep of leftovers.

Usage:
    scripts/chrome_procs.py [--dry-run] [--root DIR]

Every Chrome that scripts/board_shots.py starts (and so every Chrome the
tests and QA scripts start) gets a fresh profile directory named

    <root>/pm-chrome-<owner pid>-<random>

with ``pm-chrome-owner.json`` in it: the pid and start time of the process
that started it (the owner) and Chrome's pid. ``<root>`` is
``$PM_CHROME_ROOT``, or ``/tmp/pm-chrome-<uid>``: a fixed place, not
``$TMPDIR``, because the test runner gives each test process its own TMPDIR
and deletes it, which used to leave Chromes running with no profile and no
way to tell whose they were.

Cleanup, in the owner: ``Chrome.close()`` stops Chrome's process group and
every process still using the profile, and removes the profile. Chromes
not closed are closed at interpreter exit (atexit: normal exit, an
uncaught exception, Ctrl-C) and on SIGTERM or SIGHUP (when nothing else
handles them, a handler closes them and then dies of the signal as it
would have).

The sweep (this script, ``sweep()``; run by scripts/run_tests.py after a
run and before every Chrome start) is for owners that could not clean up
(SIGKILL, a crash). It only looks at directories in ``<root>`` with the
naming scheme, owned by this user, whose owner is gone (its pid is dead, or
reused by a process with another start time). It stops only processes whose
command line names that exact profile (``--user-data-dir=<dir>``): never by
process name, so the user's own Chrome and other runs' Chromes are safe.

Standard library only.
"""

import argparse
import atexit
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

PREFIX = "pm-chrome-"
OWNER_FILE = "pm-chrome-owner.json"
NAME_RE = re.compile(r"^pm-chrome-(\d+)-[A-Za-z0-9_]+$")

_LIVE = []              # Chromes started by this process and not closed yet
_LOCK = threading.RLock()   # re-entrant: the signal handler may run while it is held
_HOOKED = False
_SIGNALS = ("SIGTERM", "SIGHUP")


# ---------------------------------------------------------------- the root

def root_dir(env=None):
    env = os.environ if env is None else env
    if env.get("PM_CHROME_ROOT"):
        return env["PM_CHROME_ROOT"]
    base = "/tmp" if os.path.isdir("/tmp") else tempfile.gettempdir()
    return os.path.join(base, "pm-chrome-%d" % os.getuid())


def ensure_root(root=None):
    """The root, created 0700 if missing; refuses one that is a symlink or
    belongs to another user (a shared /tmp)."""
    root = root or root_dir()
    os.makedirs(root, mode=0o700, exist_ok=True)
    st = os.lstat(root)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise OSError("chrome profile root %s is not a directory of this user" % root)
    return root


def new_profile(root=None):
    """A fresh profile directory with its owner record (Chrome's pid is
    added by :func:`set_chrome_pid` once it is started)."""
    root = ensure_root(root)
    path = tempfile.mkdtemp(prefix="%s%d-" % (PREFIX, os.getpid()), dir=root)
    _write_record(path, {"owner_pid": os.getpid(), "owner_started": start_time(os.getpid()),
                         "created": time.time(), "chrome_pid": None})
    return path


def set_chrome_pid(path, pid):
    rec = read_record(path) or {}
    rec["chrome_pid"] = pid
    _write_record(path, rec)


def _write_record(path, rec):
    tmp = os.path.join(path, OWNER_FILE + ".tmp")
    with open(tmp, "w") as f:
        json.dump(rec, f)
    os.replace(tmp, os.path.join(path, OWNER_FILE))


def read_record(path):
    try:
        with open(os.path.join(path, OWNER_FILE)) as f:
            rec = json.load(f)
        return rec if isinstance(rec, dict) else None
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- processes

def start_time(pid):
    """The process's start time as ps prints it, or None."""
    try:
        out = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True,
                             text=True, timeout=10, stdin=subprocess.DEVNULL).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return out or None


def pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def owner_alive(path, name_pid):
    """Whether the process that made this profile is still running. Errs on
    the side of alive: only a dead pid, or one now held by a process that
    started at another time, counts as gone."""
    rec = read_record(path) or {}
    pid = rec.get("owner_pid")
    if pid != name_pid:
        pid = name_pid   # no record, or a record that doesn't match the name
        rec = {}
    if not pid_alive(pid):
        return False
    then = rec.get("owner_started")
    now = start_time(pid) if then else None
    return not (then and now and now != then)


def processes():
    """[(pid, command line)] of this user's processes."""
    try:
        out = subprocess.run(["ps", "-axww", "-o", "pid=,uid=,command="], capture_output=True,
                             text=True, timeout=20, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    me, rows = os.getuid(), []
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit() and int(parts[1]) == me:
            rows.append((int(parts[0]), parts[2]))
    return rows


def uses_profile(cmd, path):
    """Whether the command line passes exactly this --user-data-dir."""
    for p in {path, os.path.realpath(path)}:
        flag = "--user-data-dir=" + p
        i = cmd.find(flag)
        while i >= 0:
            end = i + len(flag)
            if end == len(cmd) or cmd[end] == " ":
                return True
            i = cmd.find(flag, end)
    return False


def profile_pids(path, procs=None):
    me = os.getpid()
    return [pid for pid, cmd in (processes() if procs is None else procs)
            if pid != me and uses_profile(cmd, path)]


def stop_profile_procs(path, procs=None, wait=3.0):
    """SIGTERM, then SIGKILL, every process using this profile; returns
    their pids. Each pid is checked against a fresh listing before SIGKILL,
    so a pid that ended and was reused is never signalled."""
    pids = profile_pids(path, procs)
    for pid in pids:
        _signal(pid, signal.SIGTERM)
    end = time.monotonic() + wait
    while pids and time.monotonic() < end:
        if not any(pid_alive(p) for p in pids):
            break
        time.sleep(0.05)
    for pid in profile_pids(path) if any(pid_alive(p) for p in pids) else ():
        _signal(pid, signal.SIGKILL)
    return pids


def _signal(pid, sig):
    try:
        os.kill(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def remove_profile(path):
    shutil.rmtree(path, ignore_errors=True)


# ---------------------------------------------------------------- sweep

def leftovers(root=None):
    """Profile directories in the root whose owner is gone."""
    root = root or root_dir()
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    me, out = os.getuid(), []
    for name in names:
        m = NAME_RE.match(name)
        if not m:
            continue
        path = os.path.join(root, name)
        try:
            st = os.lstat(path)
        except OSError:
            continue
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != me:
            continue
        if not owner_alive(path, int(m.group(1))):
            out.append(path)
    return out


def sweep(root=None, dry_run=False):
    """Stop and remove what owners that are gone left behind. Returns
    [(profile dir, [pids stopped or, with dry_run, to stop])]."""
    found = leftovers(root)
    if not found:
        return []
    procs = processes()
    done = []
    for path in found:
        if dry_run:
            done.append((path, profile_pids(path, procs)))
            continue
        done.append((path, stop_profile_procs(path, procs)))
        remove_profile(path)
    return done


# ---------------------------------------------------------------- the owner

def register(chrome):
    """Track a started Chrome (anything with .close() and .owner_pid) so it
    is closed at exit or on SIGTERM/SIGHUP."""
    with _LOCK:
        _LIVE.append(chrome)
    _hook()


def unregister(chrome):
    with _LOCK:
        if chrome in _LIVE:
            _LIVE.remove(chrome)


def close_all():
    """Close every Chrome this process started (not a parent's, after a fork)."""
    with _LOCK:
        mine = [c for c in _LIVE if getattr(c, "owner_pid", None) == os.getpid()]
    for c in reversed(mine):
        try:
            c.close()
        except Exception:
            pass


def _on_signal(signum, frame):
    close_all()
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)


def _hook():
    global _HOOKED
    if _HOOKED:
        return
    _HOOKED = True
    atexit.register(close_all)
    if threading.current_thread() is not threading.main_thread():
        return
    for name in _SIGNALS:
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            # Only when nothing else handles it: a handler of the caller's
            # (board_shots.main's raises KeyboardInterrupt) unwinds through
            # its own cleanup, and atexit still runs.
            if signal.getsignal(sig) is signal.SIG_DFL:
                signal.signal(sig, _on_signal)
        except (ValueError, OSError):
            pass


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="list what would be removed")
    ap.add_argument("--root", help="the profile root (default: $PM_CHROME_ROOT or /tmp/pm-chrome-<uid>)")
    args = ap.parse_args(argv)
    done = sweep(args.root, dry_run=args.dry_run)
    verb = "would remove" if args.dry_run else "removed"
    for path, pids in done:
        print("%s %s (%s)" % (verb, path, ", ".join("pid %d" % p for p in pids) or "no processes"))
    if not done:
        print("no leftover Chrome profiles in %s" % (args.root or root_dir()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
