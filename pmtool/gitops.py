"""Git helpers for the pm CLI.

Standard library only. Every function takes a ``repo`` path (any path inside a
work tree) and shells out to ``git -C repo ...``. Results are plain dicts,
lists and scalars. Failures raise :class:`GitError` carrying git's stderr.
"""

import os
import re
import shutil
import signal
import subprocess
import tempfile
import time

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
    "list_worktrees",
    "worktree_dirty",
    "remove_worktree",
    "prune_worktrees",
    "delete_branch",
    "review",
]

OUTPUT_LIMIT = 20000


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


def _git(repo, args, check=True):
    """Run git and return the CompletedProcess (stdout/stderr as text)."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo)] + list(args),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
        )
    except OSError as e:  # git missing, bad cwd, ...
        raise GitError(args, -1, str(e))
    if check and proc.returncode != 0:
        raise GitError(args, proc.returncode, proc.stderr)
    return proc


def run_git(repo, *args, check=True):
    """Run ``git -C repo *args`` and return stripped stdout."""
    return _git(repo, args, check=check).stdout.strip()


def repo_root(path):
    """Top-level directory of the work tree containing ``path``, or None."""
    if not os.path.isdir(str(path)):
        return None
    proc = _git(path, ["rev-parse", "--show-toplevel"], check=False)
    if proc.returncode != 0:
        return None
    root = proc.stdout.strip()
    return root or None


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
    cur = _current_branch(repo)
    if cur:
        return cur
    # Detached HEAD with no main/master: fall back to "main" as a name.
    return "main"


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
    """Snapshot of the repo state for the PM."""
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
            pm_branches.append({"name": name, "sha": sha,
                                "ahead": ahead, "behind": behind})
    return {
        "root": root,
        "base": base,
        "current_branch": _current_branch(root),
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
    out = _git(repo, ["version"]).stdout
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", out)
    if not m:
        return (0, 0, 0)
    return tuple(int(x or 0) for x in m.groups())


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


def run_tests_in_worktree(repo, branch, cmd, timeout=900):
    """Run shell ``cmd`` in a temporary detached worktree of ``branch``.

    Returns ``{returncode, output, seconds}``; ``output`` is combined
    stdout+stderr truncated to the last 20000 characters. On timeout the
    process group is killed and ``returncode`` is -1. The worktree is always
    removed.
    """
    tmp = tempfile.mkdtemp(prefix="pm-test-")
    wt = os.path.join(tmp, "wt")
    start = time.monotonic()
    try:
        _git(repo, ["worktree", "add", "--detach", wt, branch])
        popen_kw = {}
        if os.name == "posix":
            popen_kw["start_new_session"] = True
        proc = subprocess.Popen(
            cmd, shell=True, cwd=wt,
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
            note = "\n[pm] test command timed out after %s seconds and was killed\n" % timeout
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


def review(repo, base, branch, test_cmd=None):
    """Everything the PM needs to review ``branch`` against ``base``."""
    log_out = run_git(repo, "log", "--oneline", "%s..%s" % (base, branch))
    return {
        "branch": branch,
        "base": base,
        "commits": branch_commits(repo, base, branch),
        "log": [l for l in log_out.splitlines() if l],
        "files": changed_files(repo, base, branch),
        "diff_stat": diff_stat(repo, base, branch),
        "merge": merge_check(repo, base, branch),
        "tests": (run_tests_in_worktree(repo, branch, test_cmd)
                  if test_cmd else None),
    }
