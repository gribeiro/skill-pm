"""``pm request wait`` follows pm's own code when a merge changes it.

A wait is a long-running process: it keeps the code it started with. On
2026-11-29 a wait started one minute before the Needs you feature merged
knew nothing of the new ``answers`` kind and slept through the user's
answers until its timeout, 51 minutes later. Every merge that adds or
changes what wakes the PM would do the same to a wait already running,
and the PM merges many times an hour. So the wait watches the code on
disk itself, instead of relying on the PM to restart it:

* :class:`CodeWatch` takes the signature of the ``pmtool`` package when
  the wait starts (:func:`pmtool.server.code_signature`, the board
  server's: path, size and mtime of each file, ``static/`` left out since
  the wait loads none of it; about 3 ms) and compares it on every full
  check and at least every :data:`CODE_EVERY` seconds. ``pm merge`` writes
  events, so a merge reaches the wait on its next tick.
* A change counts only once the checkout is settled, as for the board
  server's self-restart (:mod:`pmtool.serve_handover`): no ``pm merge``
  working in it (:mod:`pmtool.checkout_lock`, held through the merge, its
  tests in the checkout and a rollback), no git merge, rebase or index
  write half done, and the same files on two looks at least
  :data:`SETTLE_S` seconds apart. While it is not settled, the wait goes
  on with the old code.
* Then (:func:`follow`) one full check runs with the NEW code: a child
  ``pm --json request wait --timeout 0``. If something waits, the wait
  ends with it (exit 0) at once: the user's answer reaches the PM now, in
  the new code's words, not on the next round.
* Nothing waits: the wait re-executes itself in place (``os.execv`` of
  ``bin/pm request wait`` with the time left). Re-exec rather than exit,
  because what the PM wants is to stay asleep with a wait that knows the
  new kinds: an exit would wake it for nothing, many times an hour, and
  would depend on it starting the wait again. The process id, its parent
  and its output stay the same, so the host still sees one background
  command. It is safe: the child check just ran the new code end to end
  (a build that cannot start fails there, and the wait then exits
  :data:`CODE_CHANGED` with the error instead), the time left never grows
  (``--timeout`` is what remains of the first one, so :data:`MAX_LIFETIME
  <pmtool.request_wait.MAX_LIFETIME>` still holds), and at most
  :data:`MAX_RESTARTS` re-execs follow one another
  (:data:`RESTARTS_ENV` counts them), so it never loops.
* It exits :data:`CODE_CHANGED` (4, ``result: "code_changed"``) when it
  can't follow: the new code does not start, too many restarts, or this
  process was not started as ``bin/pm`` (``python -m pmtool``, a test
  calling ``cli.main``), where re-executing could replace something else.
  The PM starts the wait again (skills/pm/SKILL.md, *Requests while you
  work*).

Timings can be set with ``PM_REQUEST_WAIT_SETTLE_S`` and
``PM_REQUEST_WAIT_CODE_EVERY`` (tests). Standard library only.
"""

import json
import os
import subprocess
import sys
import time

from pmtool import checkout_lock


def _env_s(name, default):
    try:
        v = float(os.environ.get(name, ""))
    except ValueError:
        return default
    return v if v > 0 else default


CODE_CHANGED = 4
SETTLE_S = _env_s("PM_REQUEST_WAIT_SETTLE_S", 3.0)
CODE_EVERY = _env_s("PM_REQUEST_WAIT_CODE_EVERY", 60.0)
MAX_RESTARTS = 5
RESTARTS_ENV = "PM_REQUEST_WAIT_RESTARTS"
PROBE_S = 120      # the new code's one check has this long
MIN_LEFT_S = 1.0   # less than this left: report the check, don't re-exec

PKG_DIR = os.path.dirname(os.path.realpath(__file__))
BIN_PM = os.path.join(os.path.dirname(PKG_DIR), "bin", "pm")

UPDATED = "pm was updated: start pm request wait again"


def _trace(line):
    """Tests: a line in the file ``PM_REQUEST_WAIT_TRACE`` names, when set
    (so a test knows the wait took its signature before it changes code)."""
    path = os.environ.get("PM_REQUEST_WAIT_TRACE")
    if path:
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


def signature(pkg=PKG_DIR):
    """The board server's code signature of ``pkg``, without ``static/``."""
    from pmtool import server
    return tuple(e for e in server.code_signature(pkg)
                 if not e[0].startswith("static/"))


def restarts(environ=None):
    try:
        return max(0, int((environ or os.environ).get(RESTARTS_ENV, "0")))
    except ValueError:
        return 0


class CodeWatch:
    """Has pm's code on disk changed since the wait loaded it, and is the
    checkout settled? (module docstring)."""

    def __init__(self, pkg=PKG_DIR, settle_s=None, every_s=None):
        self.pkg = pkg
        self.settle_s = SETTLE_S if settle_s is None else settle_s
        self.every_s = CODE_EVERY if every_s is None else every_s
        self.base = signature(pkg)
        self._gitdir = None
        self.candidate = None   # (signature, time first seen settled)
        self.waiting = None     # why the checkout isn't settled
        self.last = None        # when it last looked
        _trace("watching %d" % os.getpid())

    def gitdir(self):
        if self._gitdir is None:
            self._gitdir = checkout_lock.git_dir(os.path.dirname(self.pkg)) \
                or ""
        return self._gitdir or None

    def differs(self):
        return signature(self.pkg) != self.base

    def due(self, now):
        return (self.last is None or self.candidate is not None
                or self.waiting is not None or now - self.last >= self.every_s)

    def pending(self):
        """A change seen, waiting to settle: look again soon."""
        return self.candidate is not None or self.waiting is not None

    def changed(self, now):
        """None while the code is the one loaded, or changed but not
        settled yet; else one line saying what changed."""
        self.last = now
        sig = signature(self.pkg)
        if sig == self.base:
            self.candidate = self.waiting = None
            return None
        why = checkout_lock.unsettled(self.gitdir())
        if why:
            self.candidate, self.waiting = None, why
            return None
        self.waiting = None
        if self.candidate is None or self.candidate[0] != sig:
            self.candidate = (sig, now)
            return None
        if now - self.candidate[1] < self.settle_s:
            return None
        old, new = dict((e[0], e[1:]) for e in self.base), \
            dict((e[0], e[1:]) for e in sig)
        n = sum(1 for k in set(old) | set(new) if old.get(k) != new.get(k))
        return ("pm's code changed on disk since this wait started (%d "
                "file%s)" % (n, "" if n == 1 else "s"))


def can_exec(argv0=None):
    """Was this process started as this checkout's ``bin/pm``? Only then
    does re-executing it run the same command."""
    argv0 = sys.argv[0] if argv0 is None else argv0
    try:
        return os.path.realpath(argv0) == os.path.realpath(BIN_PM)
    except (OSError, ValueError):
        return False


def _globals(ctx, args):
    out = ["-p", ctx.project]
    if getattr(args, "repo", None):
        out += ["--repo", args.repo]
    if getattr(args, "no_plugins", False):
        out.append("--no-plugins")
    return out


def _probe(argv, as_json):
    """Run the new code's one check: ``(rc, stdout, error or None)``."""
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=PROBE_S)
    except subprocess.TimeoutExpired:
        return None, "", "its check took more than %d s" % PROBE_S
    except OSError as e:
        return None, "", "it could not be started: %s" % (e.strerror or e)
    if as_json:
        try:
            d = json.loads(p.stdout)
        except ValueError:
            d = None
        if not isinstance(d, dict) or d.get("code") != p.returncode or \
                p.returncode not in (0, 1):
            tail = (p.stderr or p.stdout or "").strip().splitlines()[-3:]
            return p.returncode, p.stdout, (
                "pm request wait --timeout 0 exited %s: %s" % (
                    p.returncode, " | ".join(tail) or "no output"))
    elif p.returncode not in (0, 1):
        tail = (p.stderr or p.stdout or "").strip().splitlines()[-3:]
        return p.returncode, p.stdout, "exited %s: %s" % (
            p.returncode, " | ".join(tail) or "no output")
    return p.returncode, p.stdout, None


def follow(ctx, args, out):
    """The wait ended because pm's code changed (``out`` from
    :func:`pmtool.request_wait.wait`, code :data:`CODE_CHANGED`): check
    once with the new code and report what waits, else re-exec, else exit
    :data:`CODE_CHANGED`. Returns ``(data, text, exit code)`` when it does
    not re-exec."""
    n = restarts()
    base = [sys.executable, BIN_PM] + _globals(ctx, args)
    check = base + ["--json", "request", "wait", "--timeout", "0"]
    rc, stdout, error = _probe(check, True)

    def changed(text, **extra):
        d = dict(out, project=ctx.project, result="code_changed",
                 code=CODE_CHANGED, restarts=n, **extra)
        return d, text, CODE_CHANGED

    if error:
        return changed("pm was updated, but the new code does not start "
                       "(%s): fix it, then start pm request wait again"
                       % error, error=error)
    d = json.loads(stdout)
    if rc == 0:  # something waits: say it now, in the new code's words
        d = dict(d, updated=out["why"], restarts=n)
        text = None
        if not ctx.json:
            trc, ttext, terr = _probe(base + ["request", "wait", "--timeout",
                                              "0"], False)
            if trc == 0 and not terr:
                text = ttext.rstrip("\n")
        if text is None:
            from pmtool import request_wait
            text = request_wait.fmt(d, ctx.project)
        return d, text, 0
    left = out["timeout"] - out["waited_seconds"]
    if left < MIN_LEFT_S:
        from pmtool import request_wait
        d = dict(out, project=ctx.project, result="timeout", code=1,
                 updated=out["why"], restarts=n)
        return d, request_wait.fmt(d, ctx.project), 1
    if n >= MAX_RESTARTS:
        return changed("%s (it followed %d updates already)" % (UPDATED, n))
    if not can_exec():
        return changed("%s (%s)" % (UPDATED, out["why"]))
    argv = base + (["--json"] if ctx.json else []) + [
        "request", "wait", "--timeout", "%.1f" % left,
        "--interval", "%g" % args.interval]
    if args.parent_pid:
        argv += ["--parent-pid", str(args.parent_pid)]
    sys.stderr.write("pm request wait: %s; waiting on with the new code "
                     "(%d s left)\n" % (out["why"], int(left)))
    try:
        sys.stdout.flush()
        sys.stderr.flush()
        ctx.close()
        os.environ[RESTARTS_ENV] = str(n + 1)
        os.execv(sys.executable, argv)
    except OSError as e:
        os.environ[RESTARTS_ENV] = str(n)
        return changed("%s (re-executing failed: %s)"
                       % (UPDATED, e.strerror or e), error=str(e))
    raise AssertionError("unreachable")  # pragma: no cover
