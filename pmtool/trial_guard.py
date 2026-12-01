"""A host trial's project opens only the trial's database (task
codex-transcripts-and-host-on-events; docs/hosts-checklist.md, "Before
the trial").

``scripts/host_trial.sh`` gives Codex and Claude Code the trial's
``PM_HOME``/``PM_DB`` in their environment, but Antigravity opens the
folder with no environment from the trial: a bare ``pm`` there (the
installed app, on the user's ``HOME``) would reach the user's real data,
and only the prompt and ``AGENTS.md``/``GEMINI.md`` said not to. So the
script also commits :data:`MARKER` at the trial project's root:
``{"trial": <folder>, "pm_db": <the trial's database>, "pm": <its
wrapper>}``. :func:`check`, asked by every ``db.connect``, finds the
marker from the working directory up (the project, and the workers'
worktrees, which check the commit out too) and refuses any other
database there: "this folder is a SkillPM host trial; run <wrapper>".

It only takes rights away: a marker can make pm refuse a database, never
open one it would not have opened. A marker that can't be read refuses
too (the trial meant to fence this folder). What it does not cover: a
bare ``pm`` run from a folder outside the trial project (``cd ~``), and
code that opens the database without ``db.connect``; the prompt's rule
still applies there. Cached per working directory. Standard library
only.
"""

import json
import os

MARKER = ".pm-trial.json"

_cache = {}


class TrialRefused(ValueError):
    """Not the trial's database, inside a trial project (pm exits 2)."""


def find(start=None):
    """``(marker path, data or None)`` of the nearest :data:`MARKER` from
    ``start`` (the working directory) up, or None. ``data`` is None when
    the file isn't a JSON object naming ``pm_db``."""
    try:
        here = os.path.realpath(start or os.getcwd())
    except OSError:
        return None
    if here in _cache:
        return _cache[here]
    got, d = None, here
    while True:
        p = os.path.join(d, MARKER)
        if os.path.isfile(p):
            got = (p, _read(p))
            break
        up = os.path.dirname(d)
        if up == d:
            break
        d = up
    _cache[here] = got
    return got


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("pm_db"), str) \
            or not data["pm_db"].strip():
        return None
    return data


def _same(a, b):
    try:
        if os.path.exists(a) and os.path.exists(b):
            return os.path.samefile(a, b)
    except OSError:
        pass
    return os.path.realpath(a) == os.path.realpath(b)


def check(db_file, start=None):
    """Refuse (:class:`TrialRefused`) ``db_file`` when the working
    directory is in a host trial's project and ``db_file`` is not that
    trial's database."""
    got = find(start)
    if got is None:
        return
    marker, data = got
    if data is None:
        raise TrialRefused(
            "%s marks this folder as a SkillPM host trial, but it can't be "
            "read (it must be JSON naming pm_db), so pm opens no database "
            "here. Run the trial's own bin/pm, or remove the file if this "
            "is no longer a trial" % marker)
    want = os.path.expanduser(data["pm_db"])
    if _same(os.path.abspath(os.path.expanduser(str(db_file))), want):
        return
    wrapper = data.get("pm") if isinstance(data.get("pm"), str) else None
    raise TrialRefused(
        "this folder is a SkillPM host trial (%s): pm here uses only the "
        "trial's database %s, not %s. Run %s instead of a bare pm, and put "
        "the same path in every worker's brief" % (
            marker, want, db_file,
            wrapper or os.path.join(os.path.dirname(os.path.dirname(want)),
                                    "bin", "pm")))
