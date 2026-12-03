"""``needs_pm.workers_ended``: a launched worker ended and its run is open.

A host's sub-agent ends back into the PM's session by itself; a worker
started with ``pm worker launch`` (a Codex worker, an Opus worker under a
Codex PM) is a detached process, and nothing tells the PM it ended. So
``pm request wait``, which a waiting PM keeps running, returns for it
(docs/spikes/mixed-model-routing.md, sections 5 and 8, task 4).

:func:`for_needs_pm` is the rule, one place, and it only reads (it never
calls ``worker_runtime.refresh``, never closes or changes a run): a ``pm
worker`` state of the project (``<pm home>/workers/<project>/<slug>.json``)
whose run is still the task's open run and that either

* says ``running`` while its ``exit.json`` exists (the worker ended and
  nobody has looked yet: ``status: "ended"``), or
* says anything else (``exited``: a clean exit 0 that ``pm worker ps``
  noticed, ``status: "exited"``; a ``failed`` state, whatever its stop
  reason, whose run is somehow still open: ``"ended"``).

Each item: ``{slug, run, model, runner, status, exit_code, commits,
transcript}``; ``commits`` is the number of commits on the worker's branch
not on the project's base (one ``git rev-list --count``, run only for an
ended worker; None when git can't say). It clears when the run closes:
``pm worker ps`` closes a failed one (``refresh``), ``pm run finish`` a
reviewed one. A worker killed with no exit record is not seen here (that
takes ``ps``; ``pm worker ps`` and ``pm recover`` find it).

Cheap: no worker folder, no work; otherwise one ``listdir``, one small
JSON read per state, and for ``running`` ones one ``os.stat``. Between full
checks ``pm request wait`` only stats the exit files of the workers that
were running (:func:`watch_paths`, :func:`appeared`).

Once per ended worker: ``pm request wait`` returns for an item only when
the PM was not told of that run before (:func:`gate`, :func:`told`, the
internal project pref :data:`TOLD_KEY`); ``pm status`` and the other
commands ``needs_pm`` leads show every item each time. Standard library
only.
"""

import json
import os

from pmtool import paths, state_file

TOLD_KEY = "slots.workers_ended"  # internal ("slots." prefix, pmtool.prefs)
GIT_TIMEOUT = 10  # seconds for the one rev-list of an ended worker


def worker_dir(project):
    """``worker_runtime.worker_dir``, without importing it (it pulls in
    the CLI; ``pm status`` reads this)."""
    return os.path.join(paths.state_dir(), "workers", project)


def _states(project):
    """``[(slug, state)]``: each readable ``<slug>.json`` that is a JSON
    object, by slug. Anything else (a temp file, a torn or hand-edited
    file) is skipped."""
    folder = worker_dir(project)
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    out = []
    for name in sorted(names):
        if not name.endswith(".json") or name.startswith("."):
            continue
        st = state_file.read_json(os.path.join(folder, name))
        if isinstance(st, dict) and st:
            out.append((name[:-5], st))
    return out


def _exit_file(st):
    p = st.get("exit_file")
    return p if isinstance(p, str) and p else None


def _exists(path):
    try:
        os.stat(path)
    except (OSError, ValueError):
        return False
    return True


def watch_paths(project):
    """The exit files to stat between full checks: those of the states
    that say ``running`` and whose exit file does not exist yet."""
    return [p for p in (_exit_file(st) for _, st in _states(project)
                        if st.get("status") == "running")
            if p and not _exists(p)]


def appeared(paths_):
    """Whether any of ``paths_`` (from :func:`watch_paths`) exists now: a
    worker ended since the last full check. One ``os.stat`` each."""
    return any(_exists(p) for p in paths_)


def _open_run(conn, project, slug):
    """The number of the task's open run (the latest unfinished one), or
    None (no such task, no open run)."""
    from pmtool import runs
    try:
        open_runs = [r for r in runs.list_runs(conn, project, slug)
                     if r["finished"] is None]
    except KeyError:
        return None
    return open_runs[-1]["run"] if open_runs else None


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _ref(v):
    """A git ref name read from a state file, or None when it could pose
    as an option or isn't text."""
    return v if isinstance(v, str) and v and not v.startswith("-") and \
        "\n" not in v else None


def commits(conn, project, st, slug):
    """Commits on the worker's branch that are not on the project's base:
    one ``git rev-list --count BASE..BRANCH`` in its worktree; None when
    git can't say (no worktree, no branch, an error, a timeout)."""
    wt = st.get("worktree")
    branch = _ref(st.get("branch")) or "pm/" + slug
    if not (isinstance(wt, str) and os.path.isdir(wt)):
        return None
    from pmtool import db, gitops
    try:
        base = _ref((db.get_project(conn, project) or {}).get("base"))
    except Exception:
        base = None
    try:
        if base is None:
            base = _ref(gitops.default_branch(wt))
        if base is None:
            return None
        return int(gitops.run_git(wt, "rev-list", "--count", "%s..%s" % (
            base, branch), "--", timeout=GIT_TIMEOUT))
    except (gitops.GitError, ValueError, OSError):
        return None


def for_needs_pm(conn, project):
    """``[{slug, run, model, runner, status, exit_code, commits,
    transcript}]``: the project's launched workers that ended while their
    run is still open (module docstring), by slug. Reads only."""
    out = []
    for slug, st in _states(project):
        status = st.get("status")
        ex = _exit_file(st)
        if status == "running":
            if not ex or not _exists(ex):
                continue  # still running, or killed (no exit record)
            shown = "ended"
            code = _int(state_file.read_json(ex).get("returncode"))
        else:
            shown = "exited" if status == "exited" else "ended"
            code = _int(st.get("exit_code"))
        run = _int(st.get("run"))
        if run is None or _open_run(conn, project, slug) != run:
            continue  # closed (pm worker ps, pm run finish) or superseded
        out.append({"slug": slug, "run": run,
                    "model": st.get("model") if isinstance(
                        st.get("model"), str) else None,
                    "runner": st.get("runner") if isinstance(
                        st.get("runner"), str) else None,
                    "status": shown, "exit_code": code,
                    "commits": commits(conn, project, st, slug),
                    "transcript": st.get("transcript") if isinstance(
                        st.get("transcript"), str) else None})
    return out


# ---------------------------------------------------------------- once

def _key(item):
    return "%s#%s" % (item.get("slug"), item.get("run"))


def _told_keys(conn, project):
    row = conn.execute("SELECT value FROM prefs WHERE scope = 'project' AND"
                       " project = ? AND key = ?",
                       (project, TOLD_KEY)).fetchone()
    try:
        v = json.loads(row[0]) if row and row[0] else None
    except (TypeError, ValueError):
        return set()
    keys = v.get("told") if isinstance(v, dict) else None
    return {k for k in keys if isinstance(k, str)} \
        if isinstance(keys, list) else set()


def gate(conn, project, n):
    """For ``pm request wait``: ``(n, new)``. When an item of ``n``'s
    ``workers_ended`` is one the PM was not told of, ``n`` unchanged and
    ``new`` the keys to record with :func:`told`; else ``n`` without its
    ``workers_ended`` items (not counted) and ``new`` empty."""
    items = n.get("workers_ended") or []
    if not items:
        return n, []
    told_ = _told_keys(conn, project)
    new = [_key(i) for i in items if _key(i) not in told_]
    if new:
        return n, new
    return dict(n, count=max(0, n["count"] - len(items)),
                workers_ended=[]), []


def told(conn, project, items):
    """Record that the PM was told of each of ``items`` (the
    ``workers_ended`` it was woken with): the record keeps those keys only,
    so it never grows past the open runs. Never raises: the wait's answer
    comes first."""
    import sqlite3
    from pmtool import db
    value = json.dumps({"told": sorted({_key(i) for i in items})},
                       sort_keys=True)
    try:
        with conn:
            conn.execute(
                "INSERT INTO prefs (scope, project, key, value, updated)"
                " VALUES ('project', ?, ?, ?, ?) ON CONFLICT (scope,"
                " project, key) DO UPDATE SET value = excluded.value,"
                " updated = excluded.updated",
                (project, TOLD_KEY, value, db.now()))
    except sqlite3.Error:
        try:
            if conn.in_transaction:
                conn.rollback()
        except sqlite3.Error:
            pass


# ---------------------------------------------------------------- text

TODO = "run pm worker ps --json and review each ended worker"


def ended_how(item):
    """``exit 0``, ``exit 3`` or ``no exit code``."""
    code = item.get("exit_code")
    return "exit %s" % code if code is not None else "no exit code"


def line(item, user=None):
    """``worker <slug> (<model>, <runner>) ended with <n> commit(s) (exit
    N): run pm worker ps --json, then review it``. The slug is a checked
    task slug; the model and runner, read from a state file, go through
    :func:`pmtool.ref_fence.ident` (quoted unless one plain word)."""
    from pmtool import ref_fence
    n = item.get("commits")
    count = ("%d commit%s" % (n, "" if n == 1 else "s")) if isinstance(
        n, int) else "an unknown number of commits"
    return ("worker %s (%s, %s) ended with %s (%s): run pm worker ps --json,"
            " then review it" % (
                ref_fence.ident(item.get("slug"), user=user),
                ref_fence.ident(item.get("model") or "?", user=user),
                ref_fence.ident(item.get("runner") or "?", user=user),
                count, ended_how(item)))
