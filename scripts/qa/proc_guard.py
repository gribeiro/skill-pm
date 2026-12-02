"""Helper processes that cannot outlive the QA test that started them.

A test process can die before its cleanup runs: a unit timeout in
``scripts/run_tests.py``, a worker stopping its check, Ctrl-C at the wrong
moment, SIGKILL. ``addCleanup``, ``tearDown``, ``finally`` and ``atexit``
then never run, and every helper they were meant to stop lives on with
parent pid 1. On 2026-11-30 ten ``while True: pass`` burners from
``test_under_load`` ran that way for 9.5 hours at a full core each
(kb ``orphaned-test-processes-burn-the-machine``).

So nothing here relies on cleanup alone:

* :class:`Burners`: 2 to 4 busy processes (never one per CPU: the point
  is contention, not saturation). Each one loops only while its parent is
  the process that started it AND before a deadline, in its own session
  (process group) that :meth:`Burners.stop` kills, and a module ``atexit``
  stops whatever is left. Each carries a random token in its argv so a test
  can find it in a process list (:func:`pids_with`), never by name.
* :func:`popen` / :func:`watch`: for helpers whose code is not ours (``pm
  serve``, headless Chrome, a fake lead). The helper runs in its own
  session, and a small watchdog process (its own session too, so a kill of
  the test's process group does not take it along) checks every 0.5 s that
  its parent is still the test process; when the test is gone, or at the
  deadline, it kills the helper's whole group (SIGTERM, then SIGKILL) and
  exits. It exits by itself when the helper's group is gone. ``atexit``
  kills watched groups as well.

Deadlines are counted on the monotonic clock from the child's own start:
a machine sleep (lid closed) freezes every process while time.time()
jumps ~15 minutes, and must not count as the helper's time (kb
machine-sleep-jumps-the-wall-clock; scripts/proc_watch.py had the same
bug).
"""

import atexit
import os
import secrets
import signal
import subprocess
import sys

BURNER_MIN, BURNER_MAX = 2, 4
DEFAULT_BURN_S = 300        # a burner never runs longer than this
DEFAULT_WATCH_S = 1800      # a watched helper never runs longer than this

# argv: <starting parent pid> <seconds to run> <token>
BURN_CODE = (
    "import os, sys, time\n"
    "ppid, end = int(sys.argv[1]), time.monotonic() + float(sys.argv[2])\n"
    "while os.getppid() == ppid and time.monotonic() < end:\n"
    "    pass\n")

# argv: <test pid> <helper pgid> <seconds to the deadline> <token>
WATCH_CODE = r"""
import os, signal, sys, time
parent, pgid = int(sys.argv[1]), int(sys.argv[2])
end = time.monotonic() + float(sys.argv[3])

def alive():
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True

while alive():
    if os.getppid() != parent or time.monotonic() >= end:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(pgid, sig)
            except OSError:
                break
            t = time.monotonic() + 2
            while time.monotonic() < t and alive():
                time.sleep(0.05)
        break
    time.sleep(0.5)
"""

_groups = set()     # pgids this process started (burners, watched helpers)


def new_token(kind="qa"):
    return "%s-%s" % (kind, secrets.token_hex(8))


def kill_group(pgid, sig=signal.SIGKILL):
    try:
        os.killpg(pgid, sig)
    except OSError:
        pass


@atexit.register
def _kill_all():
    for pgid in list(_groups):
        kill_group(pgid)
    _groups.clear()


def watch(pid, deadline_s=DEFAULT_WATCH_S, token=None):
    """Watch process group ``pid`` (a helper already started with
    ``start_new_session=True``, so its pgid is its pid): it is killed when
    this process dies or ``deadline_s`` after the watchdog started (on
    the monotonic clock). Returns the watchdog's Popen."""
    _groups.add(pid)
    return subprocess.Popen(
        [sys.executable, "-c", WATCH_CODE, str(os.getpid()), str(pid),
         repr(float(deadline_s)), token or new_token("qa-watch")],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, start_new_session=True)


def popen(argv, deadline_s=DEFAULT_WATCH_S, **kw):
    """``subprocess.Popen(argv, **kw)`` in its own session, watched
    (:func:`watch`): the helper and everything it starts end when the
    test process dies, even by SIGKILL. ``proc.qa_watchdog`` is the
    watchdog."""
    kw["start_new_session"] = True
    proc = subprocess.Popen(argv, **kw)
    proc.qa_watchdog = watch(proc.pid, deadline_s)
    return proc


def stop(proc, timeout=10):
    """SIGTERM then SIGKILL ``proc``'s group (a :func:`popen` helper)."""
    if proc.poll() is None:
        kill_group(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout)
        except subprocess.TimeoutExpired:
            pass
    kill_group(proc.pid)
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        pass
    _groups.discard(proc.pid)


class Burners:
    """``with Burners(n, seconds):`` ``n`` (clamped to 2..4) busy Python
    processes, each ending by itself when its parent changes or after
    ``seconds``; killed (their process groups) when the block ends."""

    def __init__(self, n=3, seconds=DEFAULT_BURN_S, token=None):
        self.n = max(BURNER_MIN, min(BURNER_MAX, int(n or BURNER_MIN)))
        self.seconds = seconds
        self.token = token or new_token("qa-burner")
        self.procs = []

    @property
    def pids(self):
        return [p.pid for p in self.procs]

    def start(self):
        for _ in range(self.n):
            p = subprocess.Popen(
                [sys.executable, "-c", BURN_CODE, str(os.getpid()),
                 repr(float(self.seconds)), self.token],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True)
            _groups.add(p.pid)
            self.procs.append(p)
        return self

    def stop(self):
        for p in self.procs:
            kill_group(p.pid)
        for p in self.procs:
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                pass
            _groups.discard(p.pid)
        self.procs = []

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()
        return False


def process_list():
    """``[(pid, ppid, command line)]`` of every process (``/bin/ps``)."""
    out = subprocess.run(["/bin/ps", "-axww", "-o", "pid=,ppid=,command="],
                         capture_output=True, text=True, timeout=60).stdout
    rows = []
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            rows.append((int(parts[0]), int(parts[1]),
                         parts[2] if len(parts) > 2 else ""))
    return rows


def pids_with(token):
    """Pids whose command line holds ``token`` (never a match by name)."""
    me = os.getpid()
    return [pid for pid, _pp, cmd in process_list()
            if token in cmd and pid != me]
