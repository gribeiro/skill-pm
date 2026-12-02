"""Read-only git facts for the board: a task's branch, commits and merge.

Backs ``GET /api/x/gitlinks/<project>`` (one small entry per task, for the
cards' "3 commits" / "merged abc1234" chips) and
``GET /api/x/gitlinks/<project>/<slug>`` (the detail sheet's Code
section), both served by the built-in ``gitlinks`` plugin.

* The repository is found like the CLI finds it: the server's working
  directory (or ``pm --repo PATH serve``; ``pm serve --ensure`` passes its
  own ``--repo``/cwd on to the detached server), else a path that the
  project's own events name (a squad lead's ``cwd``, a merge's ``repo``:
  ``pm merge`` records the main checkout), as long as
  :func:`pmtool.cli.detect_project` maps it to the same project. With none,
  ``available`` is false and ``reason`` says why in one line.
* The merge commit comes from the task's newest ``merge`` event, else its
  ``Merged into <base> (<sha>)`` note, else ``git log --merges`` on the base
  for a ``Merge <branch>`` subject (detail only).
* Git runs through :mod:`pmtool.gitops` (argument lists, no shell) under a
  :class:`gitops.time_limit`, and only reads. Branch and base names are
  checked (:func:`valid_ref`) before they reach git, and revision ranges
  are followed by ``--``.
* Results are cached for :data:`TTL` seconds, keyed also by the newest
  event id (and for a task its ``updated``), so any event about the task
  invalidates them at once. Per-branch commit counts are cached by the two
  commit ids, so the chips cost one ``for-each-ref`` per project when
  nothing moved.
"""

import json
import os
import re
import shlex
import threading
import time

from pmtool import cli, db, gitops  # text_mask: where it is used
from pmtool.gitops import GitError

GIT_TIMEOUT = 5.0     # seconds per git call
TTL = 10.0            # seconds a payload is reused while no event arrives
REPO_TTL = 60.0       # seconds a project -> repository lookup is reused
COMMITS_SHOWN = 20    # commits listed in the detail payload
EVENT_PATHS = 40      # recent events scanned for repository paths
PATH_KEYS = ("cwd", "repo", "checkout", "integration_worktree", "worktree")
NO_REPO = ("the board can't find this project's git repository; start "
           "pm serve from inside it to see code")

_REF_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._/+-]{0,199}$")
_SHA_RE = re.compile(r"^[0-9a-f]{4,40}$")
_NOTE_RE = re.compile(r"Merged into (\S+) \(([0-9a-f]{7,40})\)")

_lock = threading.Lock()
_cache = {}    # key -> (expires, sig, value)
_counts = {}   # (base_sha, branch_sha) -> commits on branch not on base
_COUNTS_MAX = 4096


def valid_ref(name):
    """True if ``name`` is a branch name safe to hand to git: no leading
    ``-`` (option injection), no ``..``, ``@{``, ``//``, spaces or control
    characters, no trailing ``/``, ``.`` or ``.lock``."""
    return (isinstance(name, str) and bool(_REF_RE.fullmatch(name))
            and ".." not in name and "//" not in name and "@{" not in name
            and not name.endswith(("/", ".", ".lock"))
            and "/." not in name)


def _cached(key, sig, ttl, compute):
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] > now and hit[1] == sig:
            return hit[2]
    value = compute()
    with _lock:
        if len(_cache) > 512:
            _cache.clear()
        _cache[key] = (now + ttl, sig, value)
    return value


def clear_cache():
    with _lock:
        _cache.clear()
        _counts.clear()


# ---------------------------------------------------------------- repo

def _event_paths(conn, project):
    rows = conn.execute(
        "SELECT data FROM events WHERE project = ? AND (data LIKE '%\"cwd\"%'"
        " OR data LIKE '%worktree\"%' OR data LIKE '%\"repo\"%'"
        " OR data LIKE '%\"checkout\"%') ORDER BY id DESC LIMIT ?",
        (project, EVENT_PATHS)).fetchall()
    out = []
    for r in rows:
        try:
            data = json.loads(r[0]) if r[0] else {}
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        for k in PATH_KEYS:
            v = data.get(k)
            if isinstance(v, str) and os.path.isabs(v):
                out.append(v)
    return out


def _find_repo(conn, project, hint):
    seen = set()
    for path in ([hint] if hint else []) + _event_paths(conn, project):
        path = os.path.abspath(path)
        if path in seen or not os.path.isdir(path):
            continue
        seen.add(path)
        try:
            root = gitops.repo_root(path)
            if root and cli.detect_project(root) == project:
                return gitops.main_worktree(root)
        except GitError:
            continue
    return None


def repo_for(conn, project, hint):
    """Main checkout of ``project``'s repository, or None (cached)."""
    with gitops.time_limit(GIT_TIMEOUT):
        return _cached(("repo", project), hint, REPO_TTL,
                       lambda: _find_repo(conn, project, hint))


# ---------------------------------------------------------------- merges

def _merge_from(data, notes):
    """{sha, into, source} from a merge event's data, else the note."""
    if isinstance(data, dict):
        sha = data.get("merge_sha")
        if isinstance(sha, str) and _SHA_RE.match(sha):
            return {"sha": sha, "into": data.get("into") or data.get("base"),
                    "source": "event"}
    m = _NOTE_RE.search(notes or "")
    if m:
        return {"sha": m.group(2), "into": m.group(1), "source": "note"}
    return None


def _merge_events(conn, project, task_id=None):
    """task id -> data of its newest ``merge`` event."""
    sql = "SELECT task_id, data FROM events WHERE project = ? AND kind = 'merge'"
    args = [project]
    if task_id is not None:
        sql += " AND task_id = ?"
        args.append(task_id)
    out = {}
    for r in conn.execute(sql + " ORDER BY id", args).fetchall():
        try:
            out[r[0]] = json.loads(r[1]) if r[1] else {}
        except ValueError:
            pass
    return out


def _log_merge(repo, base, branch):
    """The newest merge on ``base`` whose subject is ``Merge <branch>``."""
    out = gitops.run_git(repo, "log", "--merges", "--fixed-strings",
                         "--grep=" + branch, "-n", "50",
                         "--format=%H%x00%s", base, "--")
    pat = re.compile(r"^Merge (?:branch ')?%s(?:'|:| |$)" % re.escape(branch))
    for line in out.splitlines():
        sha, _, subject = line.partition("\0")
        if pat.match(subject):
            return {"sha": sha, "into": base, "source": "log"}
    return None


# ---------------------------------------------------------------- git

def _commit_id(repo, rev):
    out = gitops.run_git(repo, "rev-parse", "--verify", "--quiet",
                         rev + "^{commit}", check=False)
    return out or None


def _commits(repo, rng):
    from pmtool import text_mask
    out = gitops.run_git(repo, "log", "--format=%H%x00%s%x00%cI",
                         "-n", str(COMMITS_SHOWN), rng, "--")
    commits = []
    for line in out.splitlines():
        parts = line.split("\0")
        if len(parts) == 3:
            # Agents write commit messages and git history can't be
            # rewritten: masked when read (pmtool/secret_columns.EXTERNAL).
            commits.append({"sha": parts[0], "short": parts[0][:7],
                            "subject": text_mask.mask_text(parts[1]),
                            "time": parts[2]})
    return commits


_STAT_RE = re.compile(r"(\d+) (file|insertion|deletion)")


def _diff(repo, *revs):
    out = gitops.run_git(repo, "diff", "--shortstat", *(list(revs) + ["--"]))
    stat = {"files": 0, "insertions": 0, "deletions": 0}
    for n, kind in _STAT_RE.findall(out):
        stat[{"file": "files", "insertion": "insertions",
              "deletion": "deletions"}[kind]] = int(n)
    return stat


def _base(conn, project, repo):
    proj = db.get_project(conn, project) or {}
    return proj.get("base") or gitops.default_branch(repo)


def _empty(project, slug, branch):
    return {"project": project, "slug": slug, "branch": branch,
            "available": False, "reason": None, "repo": None, "base": None,
            "state": "none",
            "branch_exists": False, "ahead": None, "behind": None,
            "commits": [], "commits_total": 0, "diff": None, "merge": None,
            "diff_command": None}


def task_code(conn, project, slug, hint=None):
    """The Code section's payload for one task (see the module docstring)."""
    t = db.get_task(conn, project, slug)
    if t is None:
        raise KeyError("no task %r in project %r" % (slug, project))
    last = conn.execute("SELECT MAX(id) FROM events WHERE task_id = ?",
                        (t["id"],)).fetchone()[0]
    sig = (t["updated"], t["branch"], t["status"], t["notes"], last, hint)
    return _cached(("task", project, t["slug"]), sig, TTL,
                   lambda: _task_code(conn, project, t, hint))


def _task_code(conn, project, t, hint):
    branch = t["branch"] or "pm/" + t["slug"]
    out = _empty(project, t["slug"], branch)
    merge = _merge_from(_merge_events(conn, project, t["id"]).get(t["id"]),
                        t["notes"])
    if merge:
        out["merge"] = dict(merge, short=merge["sha"][:7], subject=None,
                            time=None, found=False)
    repo = repo_for(conn, project, hint)
    if repo is None:
        out["reason"] = NO_REPO
        return out
    out["repo"] = repo
    try:
        with gitops.time_limit(GIT_TIMEOUT):
            return _fill(conn, project, t, repo, branch, merge, out)
    except GitError as e:
        out["available"] = False
        out["reason"] = "git failed: %s" % (e.stderr or e).splitlines()[0]
        return out


def _fill(conn, project, t, repo, branch, merge, out):
    from pmtool import text_mask
    if not gitops.has_commits(repo):
        out["reason"] = "the repository has no commits yet"
        return out
    base = _base(conn, project, repo)
    if not valid_ref(base):
        out["reason"] = "the base branch name %r is not a plain branch name" % base
        return out
    out["base"] = base
    if not valid_ref(branch):
        out["reason"] = "the branch name %r is not a plain branch name" % branch
        return out
    out["available"] = True
    exists = out["branch_exists"] = gitops.branch_exists(repo, branch)
    if merge is None and not exists and gitops.branch_exists(repo, base):
        merge = _log_merge(repo, base, branch)
        if merge:
            out["merge"] = dict(merge, short=merge["sha"][:7])
    full = _commit_id(repo, merge["sha"]) if merge else None
    if merge and full:
        line = gitops.run_git(repo, "log", "-1", "--format=%s%x00%cI", full, "--")
        subject, _, when = line.partition("\0")
        out["merge"].update(sha=full, short=full[:7],
                            subject=text_mask.mask_text(subject),
                            time=when, found=True)
    rq = shlex.quote(repo)
    if full and (t["status"] == "done" or not exists):
        out["state"] = "merged"
        parents = gitops.run_git(repo, "rev-list", "--parents", "-n", "1",
                                 full, "--").split()
        if len(parents) >= 3:  # a real merge: list the merged side
            rng = "%s..%s" % (parents[1], parents[2])
            out["commits"] = _commits(repo, rng)
            out["commits_total"] = int(gitops.run_git(
                repo, "rev-list", "--count", rng, "--"))
        out["diff"] = _diff(repo, full + "^1", full)
        out["diff_command"] = "git -C %s diff %s^1 %s" % (
            rq, full[:7], full[:7])
    elif exists:
        out["state"] = "branch"
        out["ahead"], out["behind"] = gitops._ahead_behind(repo, base, branch)
        rng = "%s..%s" % (base, branch)
        out["commits"] = _commits(repo, rng)
        out["commits_total"] = out["ahead"] or 0
        out["diff"] = _diff(repo, "%s...%s" % (base, branch))
        out["diff_command"] = "git -C %s diff %s...%s" % (
            rq, shlex.quote(base), shlex.quote(branch))
    return out


# ---------------------------------------------------------------- batch

def project_code(conn, project, hint=None):
    """``{project, available, reason, base, tasks: {slug: entry}}`` where an
    entry is ``{"merged": short sha, "into": branch}`` or ``{"commits": n,
    "branch": name}``; tasks with neither are left out."""
    if db.get_project(conn, project) is None:
        raise KeyError("unknown project %r" % project)
    sig = (db.latest_event_id(conn, project), hint)
    return _cached(("project", project), sig, TTL,
                   lambda: _project_code(conn, project, hint))


def _project_code(conn, project, hint):
    out = {"project": project, "available": False, "reason": None,
           "base": None, "tasks": {}}
    tasks = db.list_tasks(conn, project)
    events = _merge_events(conn, project)
    repo = repo_for(conn, project, hint)
    heads = {}
    if repo is None:
        out["reason"] = NO_REPO
    else:
        try:
            with gitops.time_limit(GIT_TIMEOUT):
                out["base"] = _base(conn, project, repo)
                raw = gitops.run_git(repo, "for-each-ref",
                                     "--format=%(refname:short)%00%(objectname)",
                                     "refs/heads/")
            for line in raw.splitlines():
                name, _, sha = line.partition("\0")
                heads[name] = sha
            out["available"] = True
        except GitError as e:
            out["reason"] = "git failed: %s" % (e.stderr or e).splitlines()[0]
    base = out["base"]
    for t in tasks:
        branch = t["branch"] or "pm/" + t["slug"]
        merge = _merge_from(events.get(t["id"]), t["notes"])
        if merge and (t["status"] == "done" or branch not in heads):
            out["tasks"][t["slug"]] = {"merged": merge["sha"][:7],
                                       "into": merge["into"]}
            continue
        if not (out["available"] and branch in heads and base in heads
                and valid_ref(branch) and valid_ref(base)):
            continue
        n = _count(repo, base, heads[base], branch, heads[branch])
        if n:
            out["tasks"][t["slug"]] = {"commits": n, "branch": branch}
    return out


def _count(repo, base, base_sha, branch, branch_sha):
    key = (base_sha, branch_sha)
    with _lock:
        if key in _counts:
            return _counts[key]
    try:
        with gitops.time_limit(GIT_TIMEOUT):
            n = int(gitops.run_git(repo, "rev-list", "--count",
                                   "%s..%s" % (base_sha, branch_sha), "--"))
    except (GitError, ValueError):
        return None
    with _lock:
        if len(_counts) >= _COUNTS_MAX:
            _counts.clear()
        _counts[key] = n
    return n


# ---------------------------------------------------------------- route

def api(conn, parts, hint=None):
    """``/api/x/gitlinks/<project>`` and ``/api/x/gitlinks/<project>/<slug>``
    (``parts`` is ``[_, project]`` or ``[_, project, slug]``)."""
    if len(parts) == 2:
        return project_code(conn, parts[1], hint)
    if db.get_project(conn, parts[1]) is None:
        raise KeyError("unknown project %r" % parts[1])
    return task_code(conn, parts[1], parts[2], hint)
