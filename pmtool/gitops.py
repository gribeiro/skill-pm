"""Git helpers for the pm CLI.

Standard library only. Every function takes a ``repo`` path (any path inside a
work tree) and shells out to ``git -C repo ...``. Results are plain dicts,
lists and scalars. Failures raise :class:`GitError` carrying git's stderr.
"""

import os
import re
import signal
import subprocess
import threading
import time

from pmtool import checkout_lock

# shutil and tempfile are imported by the merges and test runs that use
# them: every pm call imports this module (tests/test_startup_imports.py).

__all__ = [
    "GitError",
    "run_git",
    "repo_root",
    "default_branch",
    "has_commits",
    "orient",
    "branch_exists",
    "branch_commits",
    "diff_stat",
    "changed_files",
    "merge_check",
    "run_tests_in_worktree",
    "run_tests_on_merge",
    "list_worktrees",
    "worktree_dirty",
    "remove_worktree",
    "prune_worktrees",
    "delete_branch",
    "review",
    "push_branch",
    "ensure_worktree",
    "merge_branch",
    "dirty_files",
    "merge_in_progress",
    "require_clean_checkout",
    "fast_forward",
    "main_worktree",
    "worktree_for_branch",
    "time_limit",
]

OUTPUT_LIMIT = 20000
# Seconds a test command may run before it is killed, unless the caller
# passes its own (the project setting, pmtool/test_timeout.py).
DEFAULT_TEST_TIMEOUT = 900
TIMEOUT_RAISE_COMMAND = "pm project set --test-timeout SECONDS"
# The sentence after "[pm] test command timed out ...": how to allow more.
TIMEOUT_HINT = "To allow longer, run: %s" % TIMEOUT_RAISE_COMMAND


class GitError(Exception):
    """A git command failed. ``str(err)`` includes git's stderr."""

    def __init__(self, args, returncode, stderr):
        self.git_args = list(args)
        self.returncode = returncode
        self.stderr = (stderr or "").strip()
        msg = "git %s failed (exit %s)" % (" ".join(self.git_args), returncode)
        if self.stderr:
            msg += ": " + self.stderr
        super().__init__(msg)


_limits = threading.local()


class time_limit:
    """``with time_limit(5):`` gives every git call made by this thread
    inside the block a timeout (seconds) unless it passes its own."""

    def __init__(self, seconds):
        self.seconds = seconds

    def __enter__(self):
        self.prev = getattr(_limits, "seconds", None)
        _limits.seconds = self.seconds
        return self

    def __exit__(self, *exc):
        _limits.seconds = self.prev
        return False


# git refuses at once when another git process holds one of its lock
# files (``index.lock``, ``packed-refs.lock``, a ref's or the config's
# ``.lock``): pm merges into different branches run at the same time, so
# such a refusal is retried for a few seconds (:data:`LOCK_RETRY_DELAYS`).
# The command changed nothing (git takes the lock before writing), so
# running it again is safe; a lock that stays (a crashed git) still fails.
_TRANSIENT_LOCK = re.compile(
    r"(Unable to create '[^'\n]+\.lock'|could not lock config file)"
    r"[^\n]*File exists")
LOCK_RETRY_DELAYS = (0.05, 0.1, 0.2, 0.4, 0.8, 1.0, 1.0, 1.0)


def transient_lock_error(stderr):
    """Whether git's ``stderr`` says it only found another git's lock."""
    return bool(_TRANSIENT_LOCK.search(stderr or ""))


def _git(repo, args, check=True, timeout=None):
    """Run git and return the CompletedProcess (stdout/stderr as text).

    ``timeout`` (seconds; default: the thread's :class:`time_limit`, else
    none) raises :class:`GitError` when git takes longer. A refusal because
    another git process holds a lock file is retried (see
    :data:`LOCK_RETRY_DELAYS`).
    """
    if timeout is None:
        timeout = getattr(_limits, "seconds", None)
    for delay in LOCK_RETRY_DELAYS + (None,):
        proc = _git_once(repo, args, timeout)
        if (proc.returncode == 0 or delay is None
                or not transient_lock_error(proc.stderr)):
            break
        time.sleep(delay)
    if check and proc.returncode != 0:
        raise GitError(args, proc.returncode, proc.stderr)
    return proc


def _git_once(repo, args, timeout):
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo)] + list(args),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise GitError(args, -1, "timed out after %s seconds" % timeout)
    except OSError as e:  # git missing, bad cwd, ...
        raise GitError(args, -1, str(e))
    return proc


def run_git(repo, *args, check=True, timeout=None):
    """Run ``git -C repo *args`` and return stripped stdout."""
    return _git(repo, args, check=check, timeout=timeout).stdout.strip()


# ---------------------------------------------------------------- cache
#
# Answers that can't change while one ``pm`` command runs, kept for that
# command only: ``cli.main`` opens an :func:`invocation_cache` and drops it
# when the command ends, so the next command (or the next call of
# ``cli.main`` in the same process) asks git again. Outside one (the board
# server's requests, library callers) nothing is cached. Per thread.
#
# What is kept, and why it can't go stale within one command:
# - ``where(path)``: the work tree's top level and the repository's common
#   git dir for ``path`` (one ``rev-parse`` for both). pm never moves a
#   repository during a command; a work tree it removes (a merge's
#   worktree) fails the ``isdir`` check on a hit and is asked again.
# - ``default_branch(repo)``, only when found from ``origin/HEAD`` or an
#   existing ``main``/``master`` (pm never deletes the base branch or
#   changes ``origin/HEAD``). The fallbacks (the current branch, "main" as
#   a name) are asked each time: an unborn repo's answer can change.
# - ``_git_version()``: the git binary doesn't change.
# Never cached: refs, branches, worktree lists, status, config values (pm
# sets ``pm.project`` itself), anything a merge or a commit changes.

_cache_local = threading.local()


class invocation_cache:
    """``with invocation_cache():`` caches the answers above for this
    thread until the block ends. Nested blocks share the outer cache."""

    def __enter__(self):
        self.outer = getattr(_cache_local, "cache", None) is not None
        if not self.outer:
            _cache_local.cache = {}
        return self

    def __exit__(self, *exc):
        if not self.outer:
            _cache_local.cache = None
        return False


def _cache():
    return getattr(_cache_local, "cache", None)


def where(path):
    """``(top_level, common_git_dir)`` of the work tree containing
    ``path`` (both absolute; the common dir may be ``""`` on a git without
    ``--path-format``), or None outside a work tree."""
    path = str(path)
    if not os.path.isdir(path):
        return None
    cache = _cache()
    key = ("where", os.path.abspath(path))
    if cache is not None:
        hit = cache.get(key)
        if hit is not None and os.path.isdir(hit[0]):
            return hit
    proc = _git(path, ["rev-parse", "--show-toplevel",
                       "--path-format=absolute", "--git-common-dir"],
                check=False)
    lines = proc.stdout.splitlines() if proc.returncode == 0 else []
    if not lines and "not a git repository" not in (proc.stderr or ""):
        # A git without --path-format (before 2.31): the top level alone.
        proc = _git(path, ["rev-parse", "--show-toplevel"], check=False)
        lines = proc.stdout.splitlines()[:1] if proc.returncode == 0 else []
    root = lines[0].strip() if lines else ""
    if not root:
        return None
    common = os.path.normpath(lines[1].strip()) if len(lines) > 1 and \
        lines[1].strip() else ""
    out = (root, common)
    if cache is not None:
        cache[key] = out
        cache[("where", os.path.abspath(root))] = out
    return out


def repo_root(path):
    """Top-level directory of the work tree containing ``path``, or None."""
    w = where(path)
    return w[0] if w else None


def common_dir(path):
    """The repository's common git dir (absolute) for ``path``, or ""."""
    w = where(path)
    return w[1] if w else ""


def _ref_exists(repo, ref):
    proc = _git(repo, ["rev-parse", "--verify", "--quiet", ref + "^{commit}"],
                check=False)
    return proc.returncode == 0


def branch_exists(repo, branch):
    """True if local branch ``branch`` exists."""
    proc = _git(repo, ["show-ref", "--verify", "--quiet", "refs/heads/" + branch],
                check=False)
    return proc.returncode == 0


def _current_branch(repo):
    """Current branch name (works on unborn branches), or None if detached."""
    proc = _git(repo, ["symbolic-ref", "--quiet", "--short", "HEAD"], check=False)
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def default_branch(repo):
    """Base branch: origin/HEAD target, else main/master, else current branch."""
    cache = _cache()
    key = ("default_branch", os.path.abspath(str(repo)))
    if cache is not None and key in cache:
        return cache[key]
    found = _default_branch_found(repo)
    if found is not None:
        if cache is not None:
            cache[key] = found
        return found
    cur = _current_branch(repo)
    if cur:
        return cur
    # Detached HEAD with no main/master: fall back to "main" as a name.
    return "main"


def _default_branch_found(repo):
    """origin/HEAD's target, else an existing main/master, else None."""
    proc = _git(repo, ["symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"],
                check=False)
    if proc.returncode == 0 and proc.stdout.strip():
        ref = proc.stdout.strip()
        prefix = "refs/remotes/origin/"
        if ref.startswith(prefix):
            return ref[len(prefix):]
    for name in ("main", "master"):
        if branch_exists(repo, name):
            return name
    return None


def has_commits(repo):
    """True if HEAD points at a commit."""
    return _ref_exists(repo, "HEAD")


def _ahead_behind(repo, base, branch):
    """(ahead, behind) of ``branch`` relative to ``base``, or (None, None)."""
    if not (_ref_exists(repo, base) and _ref_exists(repo, branch)):
        return None, None
    out = run_git(repo, "rev-list", "--left-right", "--count",
                  "%s...%s" % (base, branch))
    behind, ahead = (int(x) for x in out.split())
    return ahead, behind


def orient(repo):
    """Snapshot of the repo state for the PM. Branch names come from git
    (anyone can make one): masked when read, for display."""
    from pmtool import text_mask
    root = repo_root(repo)
    if root is None:
        raise GitError(["rev-parse", "--show-toplevel"], 128,
                       "not a git repository: %s" % repo)
    base = default_branch(root)
    status = _git(root, ["status", "--porcelain"]).stdout
    dirty = [line for line in status.splitlines() if line.strip()]
    pm_branches = []
    if has_commits(root):
        out = run_git(root, "for-each-ref", "--format=%(refname:short) %(objectname)",
                      "refs/heads/pm/")
        for line in out.splitlines():
            if not line.strip():
                continue
            name, sha = line.rsplit(" ", 1)
            ahead, behind = _ahead_behind(root, base, name)
            pm_branches.append({"name": text_mask.mask_text(name),
                                "sha": sha,
                                "ahead": ahead, "behind": behind})
    return {
        "root": root,
        "base": base,
        "current_branch": text_mask.mask_text(_current_branch(root)),
        "has_commits": has_commits(root),
        "dirty": dirty,
        "pm_branches": pm_branches,
    }


def branch_commits(repo, base, branch):
    """Number of commits on ``branch`` that are not on ``base``."""
    return int(run_git(repo, "rev-list", "--count", "%s..%s" % (base, branch)))


def diff_stat(repo, base, branch):
    """``git diff --stat base...branch``."""
    return run_git(repo, "diff", "--stat", "%s...%s" % (base, branch))


def changed_files(repo, base, branch):
    """Paths changed on ``branch`` since it forked from ``base``."""
    out = run_git(repo, "diff", "--name-only", "%s...%s" % (base, branch))
    return [line for line in out.splitlines() if line]


def _git_version(repo="."):
    cache = _cache()
    if cache is not None and "git_version" in cache:
        return cache["git_version"]
    out = _git(repo, ["version"]).stdout
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", out)
    version = tuple(int(x or 0) for x in m.groups()) if m else (0, 0, 0)
    if cache is not None:
        cache["git_version"] = version
    return version


def _merge_check_merge_tree(repo, base, branch):
    proc = _git(repo, ["merge-tree", "--write-tree", "--name-only",
                       "--no-messages", base, branch], check=False)
    if proc.returncode not in (0, 1) or not proc.stdout.strip():
        raise GitError(["merge-tree", "--write-tree", base, branch],
                       proc.returncode, proc.stderr)
    lines = [l for l in proc.stdout.splitlines() if l.strip()]
    # First line is the resulting tree OID; with conflicts, the conflicted
    # paths follow (one per line thanks to --name-only).
    conflicts = sorted(set(lines[1:])) if proc.returncode == 1 else []
    return {"clean": proc.returncode == 0, "conflicts": conflicts}


def _merge_check_worktree(repo, base, branch):
    """Fallback for git < 2.38: dry merge inside a throwaway worktree."""
    import shutil
    import tempfile
    tmp = tempfile.mkdtemp(prefix="pm-merge-")
    wt = os.path.join(tmp, "wt")
    try:
        _git(repo, ["worktree", "add", "--detach", wt, base])
        proc = _git(wt, ["-c", "user.name=pm", "-c", "user.email=pm@localhost",
                         "merge", "--no-commit", "--no-ff", branch], check=False)
        conflicts = []
        if proc.returncode != 0:
            out = run_git(wt, "diff", "--name-only", "--diff-filter=U")
            conflicts = sorted(l for l in out.splitlines() if l)
            if not conflicts:
                raise GitError(["merge", branch], proc.returncode,
                               proc.stderr or proc.stdout)
        return {"clean": not conflicts, "conflicts": conflicts}
    finally:
        _remove_worktree(repo, wt)
        shutil.rmtree(tmp, ignore_errors=True)


def merge_check(repo, base, branch):
    """Would merging ``branch`` into ``base`` conflict?

    Does not modify any checkout, index or ref (merge-tree only writes
    unreferenced objects to the object store).
    """
    # merge-tree exits 1 both for conflicts and for unknown revisions, so
    # validate the refs up front.
    for ref in (base, branch):
        if not _ref_exists(repo, ref):
            raise GitError(["rev-parse", "--verify", ref], 128,
                           "unknown revision: %s" % ref)
    if _git_version(repo) >= (2, 38, 0):
        return _merge_check_merge_tree(repo, base, branch)
    return _merge_check_worktree(repo, base, branch)


def _remove_worktree(repo, path):
    import shutil
    _git(repo, ["worktree", "remove", "--force", "--force", path], check=False)
    if os.path.exists(path):
        shutil.rmtree(path, ignore_errors=True)
    _git(repo, ["worktree", "prune"], check=False)


def _kill_group(proc):
    try:
        if hasattr(os, "killpg"):
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except OSError:
            pass


def run_tests_in_worktree(repo, branch, cmd, timeout=DEFAULT_TEST_TIMEOUT):
    """Run shell ``cmd`` in a temporary detached worktree of ``branch``.

    Returns ``{returncode, output, seconds}``; ``output`` is combined
    stdout+stderr truncated to the last 20000 characters. On timeout the
    process group is killed and ``returncode`` is -1. The worktree is always
    removed.
    """
    import shutil
    import tempfile
    tmp = tempfile.mkdtemp(prefix="pm-test-")
    wt = os.path.join(tmp, "wt")
    start = time.monotonic()
    try:
        _git(repo, ["worktree", "add", "--detach", wt, branch])
        popen_kw = {}
        if os.name == "posix":
            popen_kw["start_new_session"] = True
        from pmtool import test_only  # never an inherited PM_TEST_ONLY
        proc = subprocess.Popen(
            cmd, shell=True, cwd=wt, env=test_only.env(),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, **popen_kw)
        try:
            out, _ = proc.communicate(timeout=timeout)
            returncode = proc.returncode
            note = ""
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            try:
                out, _ = proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                out = b""
            returncode = -1
            note = _timeout_note(timeout, TIMEOUT_HINT)
        except BaseException:
            _kill_group(proc)
            proc.wait()
            raise
        output = (out or b"").decode("utf-8", errors="replace") + note
        if len(output) > OUTPUT_LIMIT:
            output = output[-OUTPUT_LIMIT:]
        return {
            "returncode": returncode,
            "output": output,
            "seconds": round(time.monotonic() - start, 3),
        }
    finally:
        _remove_worktree(repo, wt)
        shutil.rmtree(tmp, ignore_errors=True)


def run_tests_on_merge(repo, base, branch, cmd,
                       timeout=DEFAULT_TEST_TIMEOUT):
    """Run shell ``cmd`` on the result of merging ``branch`` into ``base``.

    Creates a temporary detached worktree at ``base``, merges ``branch``
    there with ``--no-ff`` under a throwaway identity, and runs ``cmd``.
    Returns ``{returncode, output, seconds, target}`` with ``target`` set to
    ``"merge"``. If the merge fails (e.g. conflicts) it is aborted and the
    branch alone is tested instead: ``target`` is ``"branch"`` and ``note``
    says why. Same output/timeout/cleanup guarantees as
    :func:`run_tests_in_worktree`; no ref, index or other checkout changes
    (the merge commit is an unreferenced object in the detached worktree).
    """
    import shutil
    import tempfile
    for ref in (base, branch):
        if not _ref_exists(repo, ref):
            raise GitError(["rev-parse", "--verify", ref], 128,
                           "unknown revision: %s" % ref)
    tmp = tempfile.mkdtemp(prefix="pm-test-")
    wt = os.path.join(tmp, "wt")
    start = time.monotonic()
    try:
        _git(repo, ["worktree", "add", "--detach", wt, base])
        proc = _git(wt, ["-c", "user.name=pm", "-c", "user.email=pm@localhost",
                         "-c", "commit.gpgsign=false",
                         "merge", "--no-ff", "--no-edit", branch], check=False)
        target, note = "merge", None
        if proc.returncode != 0:
            out = _git(wt, ["diff", "--name-only", "--diff-filter=U"],
                       check=False).stdout
            conflicts = sorted(l for l in out.splitlines() if l)
            _git(wt, ["merge", "--abort"], check=False)
            if conflicts:
                note = ("merging %s into %s conflicts in: %s; tested the "
                        "branch alone" % (branch, base, ", ".join(conflicts)))
            else:
                msg = (proc.stderr or proc.stdout).strip().splitlines()
                note = ("merging %s into %s failed (%s); tested the branch "
                        "alone" % (branch, base,
                                   msg[-1] if msg else "exit %s"
                                   % proc.returncode))
            _git(wt, ["checkout", "-q", "--force", "--detach", branch])
            _git(wt, ["clean", "-fdq"], check=False)
            target = "branch"
        res = _run_cmd(wt, cmd, timeout, start=start)
        res.pop("_failure", None)
        res["target"] = target
        if note:
            res["note"] = note
        return res
    finally:
        _remove_worktree(repo, wt)
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- worktrees

def list_worktrees(repo):
    """Worktrees of the repo, from ``git worktree list --porcelain``.

    Returns ``[{path, branch, head, detached, locked, prunable}]``; the main
    worktree comes first. ``branch`` is the short name (``pm/x``) or None
    when detached/bare; ``locked``/``prunable`` are booleans.
    """
    out = _git(repo, ["worktree", "list", "--porcelain"]).stdout
    entries, cur = [], None
    for line in out.splitlines() + [""]:
        if not line.strip():
            if cur is not None:
                entries.append(cur)
                cur = None
            continue
        key, _, value = line.partition(" ")
        if key == "worktree":
            if cur is not None:
                entries.append(cur)
            cur = {"path": value, "branch": None, "head": None,
                   "detached": False, "locked": False, "prunable": False}
        elif cur is None:
            continue
        elif key == "HEAD":
            cur["head"] = value
        elif key == "branch":
            prefix = "refs/heads/"
            cur["branch"] = value[len(prefix):] if value.startswith(prefix) \
                else value
        elif key == "detached":
            cur["detached"] = True
        elif key == "locked":
            cur["locked"] = True
        elif key == "prunable":
            cur["prunable"] = True
    return entries


def _last_head(path):
    """Last commit HEAD pointed at in this worktree (from its reflog), or None.

    Used when HEAD's branch was deleted, so HEAD itself no longer resolves.
    """
    proc = _git(path, ["rev-parse", "--path-format=absolute",
                       "--git-path", "logs/HEAD"], check=False)
    log = proc.stdout.strip()
    if proc.returncode != 0 or not log or not os.path.isfile(log):
        return None
    try:
        with open(log, encoding="utf-8", errors="replace") as f:
            lines = [l for l in f.read().splitlines() if l.strip()]
    except OSError:
        return None
    for line in reversed(lines):
        parts = line.split()
        if len(parts) >= 2 and _ref_exists(path, parts[1]) and \
                parts[1].strip("0"):
            return parts[1]
    return None


def worktree_dirty(path):
    """True if the worktree at ``path`` has uncommitted or untracked changes.

    If HEAD no longer resolves (its branch was deleted), the index is
    compared with the last commit in the worktree's HEAD reflog instead
    (any staged content counts as dirty when there is no reflog).
    """
    out = _git(path, ["status", "--porcelain"]).stdout
    lines = [l for l in out.splitlines() if l.strip()]
    if _ref_exists(path, "HEAD"):
        return bool(lines)
    # Unborn HEAD: every tracked file shows as staged ("A "); only worktree
    # changes (second column) and untracked files are meaningful here.
    if any(l.startswith("??") or l[1:2] not in (" ", "") for l in lines):
        return True
    last = _last_head(path)
    if last is None:
        return bool(lines)
    proc = _git(path, ["diff", "--cached", "--quiet", last], check=False)
    return proc.returncode != 0


def worktree_changes(path):
    """Paths with uncommitted or untracked changes in the worktree at
    ``path`` (from ``git status --porcelain -z``), in git's order.

    Untracked directories are listed as one ``dir/`` entry. If HEAD no
    longer resolves, staged-only entries are left out (every tracked file
    shows as staged then); see ``worktree_dirty`` for the yes/no answer.
    """
    out = _git(path, ["status", "--porcelain", "-z"]).stdout
    head = _ref_exists(path, "HEAD")
    parts = out.split("\0")
    paths, i = [], 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        xy, name = entry[:2], entry[3:]
        if xy[0] in "RC":
            i += 1  # the rename/copy source follows as its own field
        if not head and xy != "??" and xy[1] == " ":
            continue
        paths.append(name)
    return paths


def remove_worktree(repo, path, force=False):
    """``git worktree remove path``.

    Without ``force`` git refuses worktrees with changes. ``force=True``
    passes a single ``--force`` (needed when the branch was deleted, since
    git then sees every file as staged); it still refuses locked worktrees.
    """
    _git(repo, ["worktree", "remove"] + (["--force"] if force else [])
         + [path])


def prune_worktrees(repo):
    """``git worktree prune``."""
    _git(repo, ["worktree", "prune"])


def delete_branch(repo, branch):
    """``git branch -d branch`` (safe delete: refuses unmerged branches)."""
    _git(repo, ["branch", "-d", branch])


def _own_since(repo, branch, refs):
    """Commit the branch's own changes are measured from, or None.

    The newest commits ``branch`` shares with any of ``refs`` are the
    independent merge bases of ``branch`` with each ref. A single one (the
    usual case: cut from the base, or from the squad branch) is returned
    as is. Several (the branch merged a ref the other ref lacks, or a
    criss-cross) are folded into one unreferenced synthetic merge commit,
    so ``diff <point> <branch>`` shows only what the branch adds on top of
    all of them, conflict resolutions included. None when there is no
    common history, or several points on a git without
    ``merge-tree --write-tree`` (< 2.38).
    """
    tips = set()
    for ref in refs:
        proc = _git(repo, ["merge-base", "--all", ref, branch], check=False)
        tips.update(proc.stdout.split())
    if not tips:
        return None
    tips = run_git(repo, "merge-base", "--independent",
                   *sorted(tips)).split()
    if len(tips) == 1:
        return tips[0]
    if _git_version(repo) < (2, 38, 0):
        return None
    cur = tips[0]
    for other in tips[1:]:
        proc = _git(repo, ["merge-tree", "--write-tree", "--no-messages",
                           cur, other], check=False)
        if proc.returncode not in (0, 1) or not proc.stdout.strip():
            raise GitError(["merge-tree", "--write-tree", cur, other],
                           proc.returncode, proc.stderr)
        tree = proc.stdout.split()[0]
        cur = run_git(repo, "-c", "user.name=pm", "-c",
                      "user.email=pm@localhost", "commit-tree", tree,
                      "-p", cur, "-p", other,
                      "-m", "pm review: synthetic base")
    return cur


def _sync_merges(repo, branch, refs, excl):
    """Merge commits on ``branch`` (not in ``refs``) that pull a ref in.

    A merge counts as a sync merge when one of its non-first parents is
    reachable from one of ``refs`` (the worker merged the base or the
    squad branch to catch up or resolve a conflict). Merges of other
    work (a squad branch merging task branches) are not sync merges.
    """
    out = run_git(repo, "rev-list", "--merges", "--parents", branch, *excl)
    sync = set()
    for line in out.splitlines():
        sha, _first, *others = line.split()
        for p in others:
            if any(_git(repo, ["merge-base", "--is-ancestor", p, ref],
                        check=False).returncode == 0 for ref in refs):
                sync.add(sha)
                break
    return sync


def review(repo, base, branch, test_cmd=None, test_target="merge",
           upstream=None, timeout=DEFAULT_TEST_TIMEOUT):
    """Everything the PM needs to review ``branch`` against ``base``.

    ``base`` is the merge target; ``upstream`` is the project's base
    branch when the target is another branch (a squad branch), default
    ``base``. The merge check and tests are against ``base``.
    ``commits``, ``log``, ``files`` and ``diff_stat`` describe only the
    branch's own work: its commits reachable from neither
    ``base`` nor ``upstream``, and the diff from :func:`_own_since` to the
    branch, so upstream commits the target lacks (and merges a worker made
    to pull them in) are never attributed to the branch.
    ``sync_merges`` counts those catch-up merges (:func:`_sync_merges`,
    left out of ``commits`` and ``log``); ``base_commits`` counts the upstream commits the merge
    would also bring into ``base`` (0 when they are the same branch).

    With ``test_cmd``, tests run on ``branch`` merged into ``base``
    (:func:`run_tests_on_merge`, falling back to the branch alone on
    conflicts); ``test_target="branch"`` tests the branch alone, each
    killed after ``timeout`` seconds.
    """
    if test_target not in ("merge", "branch"):
        raise ValueError("test_target must be 'merge' or 'branch'")
    tests = None
    if test_cmd and test_target == "merge":
        tests = run_tests_on_merge(repo, base, branch, test_cmd, timeout)
    elif test_cmd:
        tests = run_tests_in_worktree(repo, branch, test_cmd, timeout)
        tests["target"] = "branch"
    merge = merge_check(repo, base, branch)
    refs = [base] if upstream in (None, base) else [base, upstream]
    excl = ["--not"] + refs
    ahead = run_git(repo, "rev-list", branch, *excl).split()
    sync = _sync_merges(repo, branch, refs, excl)
    own = [c for c in ahead if c not in sync]
    base_commits = 0
    if len(refs) > 1:
        reach = int(run_git(repo, "rev-list", "--count", branch,
                            "--not", base))
        base_commits = reach - len(ahead)
    log_out = run_git(repo, "log", "--oneline", branch, *excl)
    from pmtool import text_mask  # commit subjects: masked when read
    log = [text_mask.mask_text(l) for l in log_out.splitlines()
           if l and not any(c.startswith(l.split()[0]) for c in sync)]
    since = _own_since(repo, branch, refs)
    if since is not None:
        out = run_git(repo, "diff", "--name-only", since, branch)
        files = [l for l in out.splitlines() if l]
        stat = run_git(repo, "diff", "--stat", since, branch)
    elif own:
        # Several fork points on an old git: the files the own commits
        # touch, with their diff from the target's fork point.
        out = run_git(repo, "log", "--no-merges", "--name-only",
                      "--format=", branch, *excl)  # sync merges skipped
        files = sorted(set(l for l in out.splitlines() if l))
        fork = run_git(repo, "merge-base", base, branch)
        stat = run_git(repo, "diff", "--stat", fork, branch, "--", *files)
    else:
        files = changed_files(repo, base, branch)
        stat = diff_stat(repo, base, branch)
    return {
        "branch": branch,
        "base": base,
        "commits": len(own),
        "sync_merges": len(sync),
        "base_commits": base_commits,
        "log": log,
        "files": files,
        "diff_stat": stat,
        "merge": merge,
        "tests": tests,
    }


# ---------------------------------------------------------------- merge

class MergeError(GitError):
    """``merge_branch`` refused or rolled back; ``str(err)`` says why."""

    def __init__(self, message, **info):
        Exception.__init__(self, message)
        self.git_args = ["merge"]
        self.returncode = 1
        self.stderr = message
        self.info = info


def _timeout_note(timeout, hint):
    """The line a killed test command's output ends with; ``hint`` says
    how to allow more time (None: nothing)."""
    n = "%g" % timeout if isinstance(timeout, float) else str(timeout)
    note = "\n[pm] test command timed out after %s second%s and was killed" % (
        n, "" if n == "1" else "s")
    return note + (". %s\n" % hint if hint else "\n")


def _run_cmd(cwd, cmd, timeout=DEFAULT_TEST_TIMEOUT, start=None,
             hint=TIMEOUT_HINT, only=None):
    """Run shell ``cmd`` in ``cwd``; ``{returncode, output, seconds}``.
    On timeout the output ends with :func:`_timeout_note` (``hint``: how
    to allow longer). ``only``: checked test names for ``pm test --only``,
    in ``$PM_TEST_ONLY`` (:mod:`pmtool.test_only`); without it the
    variable is never set, even when pm's own environment has it.
    Machine diagnostics and failure summaries are read before trimming."""
    from pmtool import check_output, test_only
    if start is None:
        start = time.monotonic()
    popen_kw = {}
    if os.name == "posix":
        popen_kw["start_new_session"] = True
    proc = subprocess.Popen(
        cmd, shell=True, cwd=cwd, env=test_only.env(only),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL, **popen_kw)
    try:
        out, _ = proc.communicate(timeout=timeout)
        returncode = proc.returncode
        note = ""
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        try:
            out, _ = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            out = b""
        returncode = -1
        note = _timeout_note(timeout, hint)
    except BaseException:
        _kill_group(proc)
        proc.wait()
        raise
    output = (out or b"").decode("utf-8", errors="replace") + note
    machine = check_output.machine_diagnostics(output)
    failure = {}
    if returncode:
        from pmtool import merge_test_failures
        failure = {"_failure": merge_test_failures.parse(output)}
    return {
        "returncode": returncode,
        **failure,
        "output": output[-OUTPUT_LIMIT:],
        "seconds": round(time.monotonic() - start, 3),
        **({"machine": machine} if machine else {}),
    }


def _worktrees(repo):
    """``git worktree list --porcelain`` as a list of dicts (path, branch)."""
    out = run_git(repo, "worktree", "list", "--porcelain")
    trees, cur = [], None
    for line in out.splitlines():
        if line.startswith("worktree "):
            cur = {"path": line[len("worktree "):], "branch": None}
            trees.append(cur)
        elif cur is not None and line.startswith("branch "):
            ref = line[len("branch "):]
            if ref.startswith("refs/heads/"):
                ref = ref[len("refs/heads/"):]
            cur["branch"] = ref
    return trees


def main_worktree(repo):
    """Path of the main checkout of the repository containing ``repo``."""
    trees = _worktrees(repo)
    if not trees:
        raise GitError(["worktree", "list"], 128,
                       "no worktrees found for %s" % repo)
    return trees[0]["path"]


def worktree_for_branch(repo, branch):
    """Path of the worktree that has ``branch`` checked out, or None."""
    for t in _worktrees(repo):
        if t["branch"] == branch:
            return t["path"]
    return None


def ensure_worktree(repo, branch, path, start_point):
    """A checkout of ``branch``, creating the branch and worktree if needed.

    If some worktree already has ``branch`` checked out, that one is used.
    Otherwise ``branch`` is created from ``start_point`` when missing and
    checked out at ``path`` (``git worktree add path branch``). Returns
    ``{path, branch, created_branch, created_worktree}``.
    """
    root = main_worktree(repo)
    _git(root, ["worktree", "prune"], check=False)
    created_branch = created_wt = False
    wt = worktree_for_branch(root, branch)
    if wt is None:
        if not branch_exists(root, branch):
            if not _ref_exists(root, start_point):
                raise GitError(["rev-parse", "--verify", start_point], 128,
                               "unknown revision: %s" % start_point)
            _git(root, ["branch", branch, start_point])
            created_branch = True
        if os.path.exists(path) and os.listdir(path):
            raise GitError(["worktree", "add", path, branch], 128,
                           "%s exists and is not a worktree of %s; move it "
                           "away first" % (path, branch))
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        _git(root, ["worktree", "add", path, branch])
        created_wt = True
        wt = worktree_for_branch(root, branch) or path
    return {"path": wt, "branch": branch, "created_branch": created_branch,
            "created_worktree": created_wt}


def _checkout_state(path):
    """``(branch or None if detached, HEAD sha, dirty tracked files)`` of
    the checkout ``path``, from one ``git status``."""
    out = _git(path, ["status", "--porcelain=v2", "--branch",
                      "--untracked-files=no"]).stdout
    branch = oid = None
    dirty = []
    for line in out.splitlines():
        if line.startswith("# branch.head "):
            branch = line[len("# branch.head "):]
        elif line.startswith("# branch.oid "):
            oid = line[len("# branch.oid "):]
        elif line[:2] in ("1 ", "2 ", "u "):
            n = {"1": 8, "2": 9, "u": 10}[line[0]]
            dirty.append(line.split(" ", n)[n].split("\t")[0])
    if branch == "(detached)":
        branch = None
    return branch, oid, dirty


def dirty_files(path):
    """Tracked files with uncommitted changes in the checkout ``path``."""
    return _checkout_state(path)[2]


def merge_in_progress(path):
    """Whether the checkout ``path`` has a merge in progress."""
    return _git(path, ["rev-parse", "-q", "--verify", "MERGE_HEAD"],
                check=False).returncode == 0


def _require_state(path, branch, label):
    current, oid, dirty = _checkout_state(path)
    if current != branch:
        raise MergeError("%s %s is on %s, not %s; check out %s first"
                         % (label, path, current or "a detached HEAD",
                            branch, branch))
    if dirty:
        raise MergeError("%s %s has uncommitted changes (%s); "
                         "commit or stash them first"
                         % (label, path, ", ".join(dirty[:5])))
    return oid


def require_clean_checkout(path, branch, label="main checkout"):
    """MergeError unless the checkout ``path`` is on ``branch`` with no
    uncommitted changes to tracked files and no merge in progress (the
    checks every ``pm merge`` makes before touching ``branch``). Returns
    its HEAD sha."""
    oid = _require_state(path, branch, label)
    if merge_in_progress(path):
        raise MergeError("%s %s has a merge in progress; finish or abort it "
                         "first" % (label, path))
    return oid


def fast_forward(path, branch, head, tip, label="main checkout",
                 what="the merge was being tested", to="the tested merge"):
    """Fast-forward ``branch``, checked out at ``path``, from ``head`` to
    ``tip`` (``git merge --ff-only``). MergeError, leaving the checkout as
    it was, if it is no longer clean on ``branch`` at ``head`` (git itself
    refuses while a merge is in progress)."""
    with checkout_lock.busy(path, "pm merge: fast-forward %s" % branch):
        _fast_forward(path, branch, head, tip, label, what, to)


def _fast_forward(path, branch, head, tip, label, what, to):
    now = _require_state(path, branch, label)
    if now != head:
        raise MergeError("%s moved from %s to %s while %s; nothing was "
                         "merged, run it again"
                         % (branch, head[:7], (now or "?")[:7], what))
    proc = _git(path, ["merge", "--ff-only", "-q", tip], check=False)
    if proc.returncode != 0:
        if run_git(path, "rev-parse", "HEAD") != head:
            _git(path, ["reset", "-q", "--hard", head], check=False)
        raise MergeError("could not fast-forward %s in %s to %s (%s): %s; "
                         "nothing was merged"
                         % (branch, path, to, tip[:7],
                            (proc.stderr or proc.stdout).strip()))


def _merge_here(where, branch, head, msg):
    """``git merge --no-ff`` in ``where``; its sha, or MergeError (undone)."""
    proc = _git(where, ["merge", "--no-ff", "--no-edit", "-m", msg, branch],
                check=False)
    if proc.returncode != 0:
        _git(where, ["merge", "--abort"], check=False)
        if run_git(where, "rev-parse", "HEAD") != head:
            _git(where, ["reset", "--hard", head], check=False)
        raise MergeError("git merge %s failed: %s"
                         % (branch, _others((proc.stderr or proc.stdout)
                                            .strip())))
    return run_git(where, "rev-parse", "HEAD")


REGENERATE_TIMEOUT = 300


def regenerate(where, cmd, sha, timeout=REGENERATE_TIMEOUT):
    """Run ``cmd`` (the project pref ``merge.regenerate``) in ``where``
    right after a merge commit, and fold the tracked files it changes into
    that commit (``git commit --amend``: the merge keeps its parents and
    message). For files generated from others (README_AGENTS.md from
    ``reference/``), which feature branches leave alone so that they never
    touch the same lines. A failing ``cmd`` changes nothing (the merge stays
    as git made it) and is reported, never fatal.

    Returns ``(sha, info)``: ``info`` is None without ``cmd``, else
    ``{cmd, returncode, files, output?}`` (``output``: its tail, on
    failure). ``sha`` is the merge commit (HEAD)."""
    if not cmd:
        return sha, None
    res = _run_cmd(where, cmd, timeout, hint=None)
    info = {"cmd": cmd, "returncode": res["returncode"], "files": []}
    if res["returncode"] != 0:
        _git(where, ["reset", "-q", "--hard", sha], check=False)
        info["output"] = "\n".join(res["output"].splitlines()[-10:])
        return sha, info
    out = _git(where, ["diff", "--name-only"], check=False).stdout
    info["files"] = sorted(l for l in out.splitlines() if l)
    if info["files"]:
        _git(where, ["commit", "-q", "-a", "--amend", "--no-edit",
                     "--no-verify"])
        sha = run_git(where, "rev-parse", "HEAD")
    return sha, info


def regenerate_note(info):
    """One line about :func:`regenerate`'s ``info``, or None."""
    if not info:
        return None
    if info["returncode"] != 0:
        return ("warning: merge.regenerate (%s) failed (rc %s); the merge "
                "is as git made it" % (info["cmd"], info["returncode"]))
    if info["files"]:
        return "regenerated %s (merge.regenerate)" % ", ".join(info["files"])
    return None


def _others(text, cap=600):
    """Output that carries a branch's words (git's conflict lines, the
    tests' output) inside one of pm's messages: quoted for an agent
    reader, as it is for the user (pmtool/ref_fence.py)."""
    from pmtool import ref_fence
    return ref_fence.quote(text, cap)


def _tests_failed(branch, tests, what):
    tail = "\n".join(tests["output"].splitlines()[-30:])
    return MergeError("tests failed after merging %s (rc %s); %s, branch "
                      "kept. Test output tail:\n%s"
                      % (branch, tests["returncode"], what, _others(tail)),
                      tests=tests)


def _merge_tested_aside(root, where, target, label, branch, head, msg,
                        test_cmd, timeout, regen=None):
    """Build the merge in a temporary detached worktree at ``head`` (with
    ``regen``, see :func:`regenerate`), run ``test_cmd`` there, and only if
    it passes fast-forward ``target`` (in ``where``) to it. ``target`` never
    points at an untested merge. Returns ``(merge_sha, tests, regen
    info)``."""
    import shutil
    import tempfile
    tmp = tempfile.mkdtemp(prefix="pm-merge-")
    wt = os.path.join(tmp, "wt")
    try:
        _git(root, ["worktree", "add", "-q", "--detach", wt, head])
        merge_sha, regen_info = regenerate(
            wt, regen, _merge_here(wt, branch, head, msg))
        tests = _run_cmd(wt, test_cmd, timeout)
        if tests["returncode"] != 0:
            raise _tests_failed(branch, tests, "%s not moved (still %s; the "
                                "merge was tested in a temporary worktree)"
                                % (target, head[:7]))
        fast_forward(where, target, head, merge_sha, label=label)
        return merge_sha, tests, regen_info
    finally:
        if _git(root, ["worktree", "remove", "--force", "--force", wt],
                check=False).returncode != 0:
            _remove_worktree(root, wt)
        shutil.rmtree(tmp, ignore_errors=True)


def merge_branch(repo, base, branch, test_cmd=None, message=None,
                 timeout=DEFAULT_TEST_TIMEOUT, into=None, keep_branch=False,
                 test_in_checkout=False, regenerate_cmd=None):
    """Merge ``branch`` into ``base`` (or ``into``) with ``--no-ff``.

    By default the target is ``base``, checked out in the main checkout.
    With ``into`` (a target branch other than ``base``) it is the worktree
    that has ``into`` checked out (see :func:`ensure_worktree`); the main
    checkout is not touched.

    Refuses (raising :class:`MergeError`, changing nothing) unless that
    checkout is on the target with no uncommitted changes to tracked files
    and ``merge_check`` is clean. With a ``test_cmd`` the merge commit is
    built and tested in a temporary detached worktree, and the target
    checkout is only fast-forwarded to it once the tests pass (checking
    again that it is clean and has not moved): the target ref never points
    at an untested or rejected merge. If the tests fail it raises with the
    output tail, nothing changed. ``test_in_checkout`` restores the old
    behaviour (merge in the target checkout, test there, reset on failure)
    for projects whose tests need the checkout's untracked files. Without a
    ``test_cmd`` the merge is made directly in the target checkout. On
    success removes a worktree that has ``branch`` checked out (never
    forced) and deletes the branch with ``git branch -d``, unless
    ``keep_branch``. ``regenerate_cmd`` runs right after the merge commit,
    before the tests, and what it changes joins that commit
    (:func:`regenerate`; the result's ``regenerated``).
    """
    root = main_worktree(repo)
    target = into or base
    for ref in (target, branch):
        if not branch_exists(root, ref):
            raise MergeError("branch %r does not exist in %s" % (ref, root))
    if target == base:
        where, label = root, "main checkout"
    else:
        where = worktree_for_branch(root, target)
        if where is None:
            raise MergeError("no worktree has %s checked out; create one "
                             "first" % target)
        label = "%s worktree" % target
    head = _require_state(where, target, label)
    check = merge_check(root, target, branch)
    if not check["clean"]:
        raise MergeError("merging %s into %s would conflict in: %s"
                         % (branch, target, ", ".join(check["conflicts"])),
                         conflicts=check["conflicts"])
    if branch_commits(root, target, branch) == 0:
        raise MergeError("%s has no commits that are not on %s"
                         % (branch, target))

    msg = message or "Merge %s" % branch
    tests = None
    # The checkout is busy until the merge is final (tested, or reset after
    # failed tests): a board server that restarts itself on new code waits
    # for it (pmtool.checkout_lock, pmtool.serve_handover).
    with checkout_lock.busy(where, "pm merge %s into %s" % (branch, target)):
        if test_cmd and not test_in_checkout:
            merge_sha, tests, regen_info = _merge_tested_aside(
                root, where, target, label, branch, head, msg, test_cmd,
                timeout, regen=regenerate_cmd)
        else:
            merge_sha, regen_info = regenerate(
                where, regenerate_cmd, _merge_here(where, branch, head, msg))
            if test_cmd:
                tests = _run_cmd(where, test_cmd, timeout)
                if tests["returncode"] != 0:
                    _git(where, ["reset", "--hard", head])
                    raise _tests_failed(branch, tests, "%s reset to %s"
                                        % (target, head[:7]))

    warnings = []
    wt = None if keep_branch else worktree_for_branch(root, branch)
    removed = deleted = False
    if wt is not None:
        p = _git(where, ["worktree", "remove", wt], check=False)
        removed = p.returncode == 0
        if not removed:
            warnings.append("could not remove worktree %s: %s"
                            % (wt, p.stderr.strip()))
    if not keep_branch:
        # Run from the target checkout so -d judges "merged" against it.
        p = _git(where, ["branch", "-d", branch], check=False)
        deleted = p.returncode == 0
        if not deleted:
            warnings.append("could not delete branch %s: %s"
                            % (branch, p.stderr.strip()))
    return {
        "repo": root,
        "checkout": where,
        "branch": branch,
        "base": base,
        "target": target,
        "head_before": head,
        "merge_sha": merge_sha,
        "tests": tests,
        "tested_in": (None if not test_cmd else
                      "checkout" if test_in_checkout else "worktree"),
        "worktree": wt,
        "worktree_removed": removed,
        "branch_deleted": deleted,
        "warnings": warnings,
        "regenerated": regen_info,
    }


# ---------------------------------------------------------------- push

def push_branch(repo, branch, timeout=300):
    """Push local ``branch`` (only it, never forced) to its upstream.

    The target is the branch's upstream (``branch.<name>.remote`` /
    ``.merge``); without one, ``origin`` and the same branch name. Returns
    ``{pushed, remote, output, skipped}``: ``skipped`` is True when there is
    nowhere to push (no upstream and no ``origin``); ``output`` is git's
    output minus hints (the error when ``pushed`` is False). Never raises for a
    failed or rejected push.
    """
    remote = _git(repo, ["config", "--get", "branch.%s.remote" % branch],
                  check=False).stdout.strip()
    dest = _git(repo, ["config", "--get", "branch.%s.merge" % branch],
                check=False).stdout.strip()
    if not remote or remote == "." or not dest:
        remotes = _git(repo, ["remote"], check=False).stdout.split()
        if "origin" not in remotes:
            why = ("no remote configured" if not remotes else
                   "%s has no upstream and there is no origin remote "
                   "(remotes: %s)" % (branch, ", ".join(remotes)))
            return {"pushed": False, "remote": None, "output": why,
                    "skipped": True}
        remote, dest = "origin", "refs/heads/" + branch
    # Explicit refspec without "+": just this branch, fast-forward only.
    args = ["git", "-C", str(repo), "push", remote,
            "refs/heads/%s:%s" % (branch, dest)]
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        proc = subprocess.run(
            args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
            env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"pushed": False, "remote": remote, "skipped": False,
                "output": "git push timed out after %s seconds" % timeout}
    except OSError as e:
        return {"pushed": False, "remote": remote, "output": str(e),
                "skipped": False}
    # git's hints ("hint: ...") are advice for humans; drop them.
    output = "\n".join(
        l.rstrip() for l in (proc.stdout + "\n" + proc.stderr).splitlines()
        if l.strip() and not l.startswith("hint:"))
    return {"pushed": proc.returncode == 0, "remote": remote,
            "output": output[-OUTPUT_LIMIT:], "skipped": False}
