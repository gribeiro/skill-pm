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

``ps`` gives three answers here, as in pm (``pmtool.squad_runtime.ps_command``,
tests/test_ps_callers.py): an answer, "no such process", or no answer (it
failed, timed out, or printed only a name in parentheses, ``(Google Chrome
He)``, for a process whose arguments it could not read on a loaded macOS
machine). No answer is never read as "gone" or "nobody uses this profile":
an owner whose start time can't be read counts as alive, and a profile is
removed only after a listing that answered shows nothing still using it;
otherwise it is kept for the next sweep.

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

PS_TIMEOUT = 10


def args_unread(cmd):
    """Whether ``ps`` printed only the process name in parentheses (it
    could not read the process's arguments at that moment): no answer
    about what the process runs (kb ``ps-args-unread-reads-as-dead``)."""
    cmd = (cmd or "").strip()
    return len(cmd) > 2 and cmd[0] == "(" and cmd[-1] == ")"


def start_check(pid):
    """``(state, start time)`` of ``pid`` from ``ps -o lstart=``:
    ``("ok", text)``; ``("gone", None)`` when ps ran and listed no such
    process; ``("unknown", None)`` when it could not be run, timed out or
    failed some other way."""
    try:
        r = subprocess.run(["ps", "-o", "lstart=", "-p", str(int(pid))], capture_output=True,
                           text=True, timeout=PS_TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError, ValueError):
        return "unknown", None
    out = (r.stdout or "").strip()
    if out:
        return "ok", out
    return ("gone", None) if r.returncode == 1 else ("unknown", None)


def start_time(pid):
    """The process's start time as ps prints it, or None (gone, or no
    answer: :func:`start_check` tells them apart)."""
    return start_check(pid)[1]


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
    if not then:
        return True
    state, now = start_check(pid)
    if state == "gone":
        return False        # ended since pid_alive asked
    if state == "unknown":
        return True         # no answer: alive, the next sweep asks again
    return now == then


def _might_be_chrome(cmd):
    return "chrom" in cmd.lower()


def process_list():
    """``(state, [(pid, command line)])`` of this user's processes.
    ``state`` is ``"ok"`` when ``ps`` answered for every process that
    could be a Chrome; ``"unknown"`` when it could not be run, timed out,
    failed, or could not read the arguments of a process named like a
    Chrome (``(Google Chrome He)``): that one may be using any profile.
    The rows are what it could read (none when ps gave nothing)."""
    try:
        r = subprocess.run(["ps", "-axww", "-o", "pid=,uid=,command="], capture_output=True,
                           text=True, timeout=2 * PS_TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return "unknown", []
    me, rows, listed, unread = os.getuid(), [], 0, False
    for line in (r.stdout or "").splitlines():
        parts = line.split(None, 2)
        if len(parts) != 3 or not (parts[0].isdigit() and parts[1].isdigit()):
            continue
        listed += 1
        if int(parts[1]) != me:
            continue
        if args_unread(parts[2]):
            unread = unread or _might_be_chrome(parts[2])
            continue
        rows.append((int(parts[0]), parts[2]))
    if r.returncode != 0 or not listed:   # ps lists itself: empty is no answer
        return "unknown", rows
    return ("unknown" if unread else "ok"), rows


def processes():
    """[(pid, command line)] of this user's processes that ps could read
    (:func:`process_list` without its state: no answer lists fewer, so
    a caller of this one only ever signals less)."""
    return process_list()[1]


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


def profile_in_use(path, listing=None):
    """True when a process still names this profile, False when a
    listing that answered shows none, None when ps gave no answer."""
    state, rows = process_list() if listing is None else listing
    me = os.getpid()
    if any(pid != me and uses_profile(cmd, path) for pid, cmd in rows):
        return True
    return False if state == "ok" else None


def stop_and_remove(path, procs=None, wait=3.0, settle=1.0):
    """Stop every process using this profile (:func:`stop_profile_procs`),
    then remove it once a listing that answered shows nothing still using
    it (waiting up to ``settle`` seconds for the stopped ones to go).
    Returns ``(pids stopped, removed)``: with no answer from ps the
    profile is kept, for the next sweep (its owner is gone by then), never
    removed under a Chrome that may still run."""
    pids = stop_profile_procs(path, procs, wait=wait)
    end = time.monotonic() + settle
    while True:
        used = profile_in_use(path)
        if used is False:
            remove_profile(path)
            return pids, True
        if time.monotonic() >= end:
            return pids, False
        time.sleep(0.1)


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


def sweep(root=None, dry_run=False, kept=None):
    """Stop and remove what owners that are gone left behind. Returns
    [(profile dir, [pids stopped or, with dry_run, to stop])] of the
    profiles removed (with dry_run: to remove). A profile ps could not
    show free (no answer, :func:`stop_and_remove`) is kept for the next
    sweep and appended to ``kept`` (a list) when given."""
    found = leftovers(root)
    if not found:
        return []
    procs = processes()
    done = []
    for path in found:
        if dry_run:
            done.append((path, profile_pids(path, procs)))
            continue
        pids, removed = stop_and_remove(path, procs)
        if removed:
            done.append((path, pids))
        elif kept is not None:
            kept.append((path, pids))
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
    kept = []
    done = sweep(args.root, dry_run=args.dry_run, kept=kept)
    verb = "would remove" if args.dry_run else "removed"
    for path, pids in done:
        print("%s %s (%s)" % (verb, path, ", ".join("pid %d" % p for p in pids) or "no processes"))
    for path, pids in kept:
        print("kept %s: ps gave no answer about what still uses it; the next sweep checks "
              "again" % path)
    if not done and not kept:
        print("no leftover Chrome profiles in %s" % (args.root or root_dir()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
