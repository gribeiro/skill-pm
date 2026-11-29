"""Refuse to benchmark outside a temp home (the tech-stack spike's scripts).

``check(paths=())`` exits unless ``HOME``, ``PM_HOME`` and ``PM_DB`` are
set to absolute paths outside the user's home folder (the password
database's, which an agent can't change) and outside every real pm home
(:func:`pmtool.install_guard.real_homes`), and ``pmtool.install_guard``
lets this checkout open ``PM_DB`` and each of ``paths`` (the databases
the script was given). Standard library only.
"""

import os
import pathlib
import pwd
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pmtool import install_guard  # noqa: E402


def _under(path, folder):
    p = os.path.realpath(path).rstrip(os.sep)
    f = os.path.realpath(folder).rstrip(os.sep)
    if sys.platform == "darwin":
        p, f = p.lower(), f.lower()
    return p == f or p.startswith(f + os.sep)


def problem(env=None, paths=()):
    """Why this environment is not a temp one, or None."""
    env = os.environ if env is None else env
    try:
        user = [pwd.getpwuid(os.getuid()).pw_dir]
    except (KeyError, OSError):
        user = []
    real = [h for h, _ in install_guard.real_homes(env)]
    for k in ("HOME", "PM_HOME", "PM_DB"):
        v = env.get(k)
        if not v or not os.path.isabs(v):
            return "%s is not set to an absolute temp path" % k
        for h in user + real:
            if h and _under(v, h):
                return "%s=%s is inside your home or a pm home %s" % (k, v, h)
        why = install_guard.home_problem(v, env)
        if why:
            return why
    for p in (env["PM_DB"],) + tuple(paths):
        for h in user + real:
            if h and _under(p, h):
                return "%s is inside your home or a pm home %s" % (p, h)
        why = install_guard.problem(p, env)
        if why:
            return why
    return None


def check(paths=()):
    why = problem(paths=paths)
    if why:
        sys.exit("refusing to run: %s. Set a temp HOME, PM_HOME and PM_DB "
                 "first (README_AGENTS.md, Development)." % why)
