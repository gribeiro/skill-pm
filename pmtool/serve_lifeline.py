"""When a detached board server ends by itself (test-leaves-detached-board-servers).

A server ``pm serve --ensure`` starts (``--detached``) has no terminal and
no parent that waits for it: started by a test that is then killed, it
would serve a deleted temp folder for ever (three did, for 29 hours). So
on each tick of its self-restart watcher (:mod:`pmtool.serve_handover`,
every few seconds, no thread of its own) it asks :func:`Lifeline.why_end`
and stops when one of these holds:

* its home folder (where ``serve.json`` lives, ``$PM_HOME`` or the
  database's folder) is gone: a test's temp folder was removed. A real
  home is never removed under a running board (``pm home migrate`` leaves
  the old folder in place, frozen);
* the deadline has passed: ``$PM_SERVE_MAX_S`` seconds after the first
  server of the chain started. Only tests set it (``tests/__init__.py``);
  a server passes the absolute time on to a successor it hands over to
  as ``$PM_SERVE_DEADLINE`` (:meth:`Lifeline.env_for_successor`), so the
  chain keeps one deadline;
* the test process that started it is gone: ``$PM_TEST_PID`` names it
  (tests/__init__.py and scripts/run_tests.py set it to the test
  process; the variable passes on to a successor with the environment).
  So a test that is SIGKILLed takes its servers with it within a tick,
  not at the deadline.

With none of these (the user's board: its home exists, nothing sets the
variables) nothing changes. One ``stat`` per tick.

A foreground ``pm serve`` (a terminal's, or a test's child) has no such
tick; :func:`watch_foreground` gives it the same checks on a sleeping
thread, but only when a deadline or a test process is set, so only in
tests.
"""

import os
import sys
import threading
import time

MAX_ENV = "PM_SERVE_MAX_S"
DEADLINE_ENV = "PM_SERVE_DEADLINE"
OWNER_ENV = "PM_TEST_PID"


def owner_from(env):
    """The pid of the test process this server must not outlive, or
    None."""
    try:
        pid = int(env.get(OWNER_ENV) or "")
    except ValueError:
        return None
    return pid if pid > 1 else None


def pid_gone(pid):
    """Whether no process has ``pid`` (one of another user's counts as
    there)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


def deadline_from(env, now=None):
    """The epoch time this server must stop at, or None: ``env``'s
    ``DEADLINE_ENV``, else ``MAX_ENV`` seconds from ``now``."""
    now = time.time() if now is None else now
    try:
        at = float(env.get(DEADLINE_ENV) or "")
        if at > 0:
            return at
    except ValueError:
        pass
    try:
        max_s = float(env.get(MAX_ENV) or "")
    except ValueError:
        return None
    if max_s <= 0:
        return None
    return now + max_s


class Lifeline:
    def __init__(self, home_dir, env=None):
        env = os.environ if env is None else env
        self.home = os.path.abspath(home_dir) if home_dir else None
        self.deadline = deadline_from(env)
        self.owner = owner_from(env)
        if self.owner == os.getpid():
            self.owner = None   # a test serving in its own process

    def why_end(self, now=None):
        """Why the server should stop now, or None."""
        if self.home and not os.path.isdir(self.home):
            return "its home folder %s is gone" % self.home
        if self.deadline is not None and \
                (time.time() if now is None else now) >= self.deadline:
            return "its deadline (%s) has passed" % DEADLINE_ENV
        if self.owner is not None and pid_gone(self.owner):
            return "the test process that started it (%s=%d) is gone" % (
                OWNER_ENV, self.owner)
        return None

    def env_for_successor(self, env):
        """``env`` with this server's deadline, for the server it hands
        over to."""
        if self.deadline is not None:
            env[DEADLINE_ENV] = "%.3f" % self.deadline
        return env


def watch_foreground(srv, home_dir, tick_s, env=None):
    """For a foreground server: when a deadline or a test process is set,
    a daemon thread that checks every ``tick_s`` seconds and stops
    ``srv``; else nothing (None)."""
    line = Lifeline(home_dir, env)
    if line.deadline is None and line.owner is None:
        return None

    def run():
        while True:
            time.sleep(tick_s)
            if srv.socket.fileno() < 0:
                return  # stopped (closed) by other means
            why = line.why_end()
            if why:
                sys.stderr.write("pm serve: stopping: %s\n" % why)
                sys.stderr.flush()
                srv.shutdown()
                return
    t = threading.Thread(target=run, name="pm-serve-lifeline", daemon=True)
    t.start()
    return t
