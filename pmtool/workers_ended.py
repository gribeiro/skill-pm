"""Read the launched workers the PM should hear about.

The wrapper records the end and hands back the card. This module only
reads the result: status and request wait must work without changing runs
or cards. A completed worker is shown while it is the task's latest run
and the task is in progress or review. Older wrappers can still report
an exit for their open run until it is closed.

Request wait wakes once per run (gate/told). It also watches exit files
so it can report exits from older wrappers that do not write to the DB.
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
    that say ``running`` and whose exit file does not exist yet, and the
    per-segment exit stamps of Skill board saved job runs still running
    (:func:`skill_exit_paths`)."""
    return [p for p in (_exit_file(st) for _, st in _states(project)
                        if st.get("status") == "running")
            if p and not _exists(p)] + skill_exit_paths()


def skill_exit_paths():
    """``<PM_HOME>/skills/runs/<id>/<segment>/exit.json`` for each segment
    folder whose wrapper started (``wrapper.log``) and has not written its
    exit stamp yet. Files only: settlement itself is
    :func:`pmtool.skill_runtime.reconcile`."""
    base = os.path.join(paths.state_dir(), "skills", "runs")
    out = []
    try:
        runs = os.listdir(base)
    except OSError:
        return out
    for run in runs:
        if not run.isdigit():
            continue
        for seg in ("1", "2"):
            folder = os.path.join(base, run, seg)
            stamp = os.path.join(folder, "exit.json")
            if _exists(os.path.join(folder, "wrapper.log")) and \
                    not _exists(stamp):
                out.append(stamp)
    return out


def appeared(paths_):
    """Whether any of ``paths_`` (from :func:`watch_paths`) exists now: a
    worker ended since the last full check. One ``os.stat`` each."""
    return any(_exists(p) for p in paths_)


def _latest_run(conn, project, slug):
    """The latest run, or None for a missing task or run."""
    from pmtool import runs
    try:
        latest = runs.list_runs(conn, project, slug)[-1:]
    except KeyError:
        return None
    return latest[0] if latest else None


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _ref(v):
    """A git ref name read from a state file, or None when it could pose
    as an option or isn't text."""
    return v if isinstance(v, str) and v and not v.startswith("-") and \
        "\n" not in v else None


def commits(conn, project, st, slug):
    """Count commits since launch. For older states, count over the base."""
    if "commits" in st:
        return _int(st["commits"])
    wt = st.get("worktree")
    branch = _ref(st.get("branch")) or "pm/" + slug
    if not (isinstance(wt, str) and os.path.isdir(wt)):
        return None
    from pmtool import db, gitops
    try:
        base = _ref(st.get("start_head"))
        if base is None:
            proj = db.get_project(conn, project) or {}
            base = _ref(proj.get("base")) or _ref(gitops.default_branch(wt))
        if base is None:
            return None
        return int(gitops.run_git(wt, "rev-list", "--count", "%s..%s" % (
            base, branch), "--", timeout=GIT_TIMEOUT))
    except (gitops.GitError, ValueError, OSError):
        return None


def for_needs_pm(conn, project):
    """Read ended worker items, by slug."""
    from pmtool import db

    out = []
    for slug, st in _states(project):
        status = st.get("status")
        ex = _exit_file(st)
        if status == "running" and (not ex or not _exists(ex)):
            continue
        run = _int(st.get("run"))
        latest = _latest_run(conn, project, slug) if run is not None else None
        if not latest or latest["run"] != run:
            continue
        task_status = None
        if latest["finished"] is not None:
            if ("start_head" not in st or latest["outcome"] == "abandoned"
                    or not (latest["verdict"] or "").startswith("pm worker: ")):
                continue
            task = db.get_task(conn, project, slug)
            if not task or task["status"] not in ("in_progress", "review"):
                continue
            task_status = task["status"]
        elif "start_head" in st:
            # This wrapper will write the finish event. Wait for that before
            # reporting the card's lane to the PM.
            continue

        code = (_int(state_file.read_json(ex).get("returncode"))
                if status == "running" else _int(st.get("exit_code")))
        shown = "exited" if status == "exited" or (
            task_status and latest["outcome"] == "ok") else "ended"
        item = {"slug": slug, "run": run,
                "model": st.get("model") if isinstance(
                    st.get("model"), str) else None,
                "runner": st.get("runner") if isinstance(
                    st.get("runner"), str) else None,
                "status": shown, "exit_code": code,
                "commits": commits(conn, project, st, slug),
                "transcript": st.get("transcript") if isinstance(
                    st.get("transcript"), str) else None}
        if task_status:
            item["task_status"] = task_status
        out.append(item)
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
    """Remember notifications for currently reported and latest launches.

    Keep a completed worker's key if its card temporarily leaves Review
    or In progress. Limit remembered keys to the latest launch per task.
    """
    import sqlite3
    from pmtool import db
    keys = {_key(i) for i in items}
    latest = {_key(dict(st, slug=slug)) for slug, st in _states(project)
              if "start_head" in st}
    try:
        with db.write_tx(conn):
            keys.update(_told_keys(conn, project) & latest)
            value = json.dumps({"told": sorted(keys)}, sort_keys=True)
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

TODO = "check each ended worker"


def ended_how(item):
    """``exit 0``, ``exit 3`` or ``no exit code``."""
    code = item.get("exit_code")
    return "exit %s" % code if code is not None else "no exit code"


def line(item, user=None):
    """Render the worker's exit and the card's lane when known."""
    from pmtool import ref_fence
    n = item.get("commits")
    count = ("%d commit%s" % (n, "" if n == 1 else "s")) if isinstance(
        n, int) else "an unknown number of commits"
    head = "worker %s (%s, %s) ended with %s (%s)" % (
        ref_fence.ident(item.get("slug"), user=user),
        ref_fence.ident(item.get("model") or "?", user=user),
        ref_fence.ident(item.get("runner") or "?", user=user),
        count, ended_how(item))
    if item.get("task_status") == "review":
        return head + ": task is in review"
    if item.get("task_status") == "in_progress":
        return head + ": task is in progress"
    return head + ": run pm worker ps --json, then review it"
