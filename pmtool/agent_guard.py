"""pm starts a real agent only in a real setup (docs/agent-guard.md).

On 2026-11-30 a worker ran ``pm sprint close`` in its temp project (a temp
``HOME`` and ``PM_HOME``, pm's code from its worktree). The close started
the Insights analyst, which launched the real ``claude`` it found on
``PATH``. It had no credentials and exited at once, but it was a real
launch. This is the mirror of :mod:`pmtool.install_guard` (a checkout's
code never opens the real home): code under test never starts the user's
real agent.

One question, :func:`problem`, asked by :func:`which`, the one way pm
resolves an agent binary it is about to start (a squad lead's launch,
resume and wake, a ``pm worker`` run on any runner, the request
assistant, the roadmap's product owner, the Insights analyst and its
questions). ``squad_runtime._spawn``, the one place those processes are
started, refuses an argv that holds no binary :func:`which` approved, and
``tests/test_agent_guard.py`` walks pmtool for process starts so a new
launch site can't skip it.

The rule: pm refuses to start an agent binary when all of these hold:

1. The binary was found on ``PATH`` under its default name (``claude``,
   ``codex``), not named by the caller: ``PM_CLAUDE_BIN`` /
   ``PM_CODEX_BIN`` set, or a model's own ``options.command`` (or a
   ``command`` runner), is the caller's choice and is started (that is
   how tests run a fake). A binary that isn't found is not refused here:
   the caller's usual "not found" applies.
2. This is plainly not the user's real setup, either of:

   a. a temporary home: ``HOME``, ``PM_HOME`` or ``PM_DB`` is inside a
      temporary folder (``TMPDIR``, the system's temp folder, ``/tmp``,
      ``/var/tmp``, ``/var/folders`` on macOS), by real path;
   b. pm's code runs from a linked git worktree (``.git`` is a file next
      to ``pmtool``) that is not the installed app
      (``install_guard.real_homes``' link names it).

   A plain clone, the installed checkout and a ``PM_HOME`` or ``PM_DB``
   the user set to a real folder are none of these, so they keep working.
3. :data:`OVERRIDE_ENV` is not set to ``1`` by the user: refused under an
   agent marker (:func:`pmtool.plugin_trust.agent_problem`), announced on
   stderr once per process when used.

A refusal is :class:`Refused`, a ``cli.PMError``: the CLI prints the
sentence (no traceback), and the board's launchers record it as a run
that could not be started, where the user reads why (the Insights page,
the request's or roadmap's thread). ``pm sprint close`` still closes.
Standard library only.
"""

import os
import shutil
import sys

from pmtool import cli

OVERRIDE_ENV = "PM_ALLOW_REAL_AGENT"
CLAUDE_ENV = "PM_CLAUDE_BIN"
CODEX_ENV = "PM_CODEX_BIN"

_announced = []


class Refused(cli.PMError):
    """pm would not start a real agent binary here (the CLI prints the
    sentence; a launcher records it as a start that failed)."""


class Approved(str):
    """A binary path :func:`which` resolved and allowed. Only
    ``squad_runtime._spawn`` looks for it: an argv without one is a launch
    that skipped the guard."""


# ---------------------------------------------------------------- facts

def temp_roots(env=None):
    """Real paths of the folders that hold temporary files."""
    import tempfile
    env = os.environ if env is None else env
    cands = [env.get("TMPDIR"), tempfile.gettempdir(), "/tmp", "/var/tmp"]
    if sys.platform == "darwin":
        cands.append("/var/folders")
    out = []
    for c in cands:
        if c:
            r = os.path.realpath(c)
            if r not in out and r != os.sep:
                out.append(r)
    return out


def _inside(path, roots):
    p = os.path.realpath(os.path.abspath(os.path.expanduser(path)))
    return any(p == r or p.startswith(r.rstrip(os.sep) + os.sep)
               for r in roots)


def temp_home(env=None):
    """``(variable, value)`` of the first of ``HOME``, ``PM_HOME``,
    ``PM_DB`` inside a temporary folder, else None."""
    env = os.environ if env is None else env
    roots = temp_roots(env)
    for name in ("HOME", "PM_HOME", "PM_DB"):
        v = (env.get(name) or "").strip()
        if v and _inside(v, roots):
            return name, v
    return None


def running_checkout():
    """Real path of the folder holding the running ``pmtool``."""
    return os.path.dirname(os.path.realpath(
        os.path.dirname(os.path.abspath(__file__))))


def linked_worktree(checkout=None, env=None):
    """``checkout`` (default: the running one) when it is a linked git
    worktree that is not the installed app, else None."""
    checkout = checkout or running_checkout()
    if not os.path.isfile(os.path.join(checkout, ".git")):
        return None
    from pmtool import install_guard
    pkg = os.path.join(checkout, "pmtool")
    for _folder, app in install_guard.real_homes(env):
        if not os.path.islink(app):
            continue
        have = install_guard._app_package(app)
        if have is not None and install_guard._same(have, pkg):
            return None
    return checkout


# ---------------------------------------------------------------- the rule

def problem(exe, var, env=None, checkout=None):
    """Why pm may not start the agent binary ``exe`` (a resolved path)
    here, or None. ``var`` is the variable that names it explicitly
    (``PM_CLAUDE_BIN``), or None when the caller named it (a model's
    command): then nothing is refused."""
    env = os.environ if env is None else env
    if var is None or (env.get(var) or "").strip():
        return None
    tmp = temp_home(env)
    wt = None if tmp else linked_worktree(checkout, env)
    if tmp is None and wt is None:
        return None
    override = (env.get(OVERRIDE_ENV) or "").strip()
    if override == "1":
        from pmtool import plugin_trust
        agent = plugin_trust.agent_problem()
        if agent is None:
            _announce(exe)
            return None
        return ("pm did not start %s: %s=1 is only for you at your own "
                "terminal, and %s" % (exe, OVERRIDE_ENV, agent))
    where = ("its %s (%s) is in a temporary folder" % tmp if tmp else
             "its code runs from the git worktree %s" % wt)
    return ("pm did not start the real %s (%s): %s, so this is not your "
            "real setup; to start it anyway, set %s=1 at your own terminal"
            % (os.path.basename(exe), exe, where, OVERRIDE_ENV))


def _announce(exe):
    if exe in _announced:
        return
    _announced.append(exe)
    sys.stderr.write("pm: %s=1 is set: starting the real %s outside your "
                     "real setup\n" % (OVERRIDE_ENV, exe))


def which(name, var, env=None):
    """The one way pm resolves an agent binary it is about to start:
    ``shutil.which(name)`` as an :class:`Approved` path, None when it is
    not found (the caller's "not found" applies), or :class:`Refused`
    when :func:`problem` says why."""
    found = shutil.which(name)
    if found is None:
        return None
    why = problem(found, var, env)
    if why:
        raise Refused(why)
    return Approved(found)


def approved(argv):
    """Whether ``argv`` holds a binary :func:`which` approved."""
    return any(isinstance(a, Approved) for a in argv)
