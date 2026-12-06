"""Batch merges ("merge train") and parallel preparation for ``pm merge``.

``pm merge SLUG`` (one slug) merges one branch (see
:func:`pmtool.cli.cmd_merge` and :func:`pmtool.gitops.merge_branch`): the
merge is built and tested in a temporary worktree and the main checkout's
``<base>`` is only fast-forwarded to it once the tests pass, unless the
project pref ``merge.test_in_checkout`` is on (:func:`test_in_checkout`).
This module adds:

``pm merge SLUG SLUG... | --ready`` (a batch)
    The candidates are merged, in priority order then age, onto ``<base>``
    in a temporary worktree on a temporary branch (``pm-train/<id>``),
    never in the main checkout. Each merge is ``--no-ff`` with the same
    message as a single ``pm merge`` (``Merge pm/<slug>: <title>``), so the
    history keeps one merge commit per task. A branch that conflicts with
    what is already on the train is dropped (``reason: "conflict"``) and
    the rest continue. A task a plugin's before_merge hook refuses is
    dropped before the train starts (``reason: "plugin_veto"``, with
    ``plugin``, ``error`` and ``message``; ``--force`` doesn't skip it).
    ``test_cmd`` runs once on the combined tree. If it
    fails, the train is bisected by halves (test the first half of the
    merges, then a half of the failing half, ...) to find the first merge
    that breaks the tests; that branch is dropped (``reason:
    "tests_failed"`` with a failure summary and output tail), the merges
    before it are kept, the ones after it are re-merged on top of them and
    the rest is tested again. The number of test runs is bounded
    (``--max-test-runs``, default :func:`default_max_runs`); when the budget
    runs out, only merges known to pass are kept and the others are dropped
    as ``untested``. Finally the main checkout's ``<base>`` is
    fast-forwarded to the train (``git merge --ff-only``), the tasks are
    marked done, their branches and worktrees removed, and ``<base>`` is
    pushed once (``auto_push``).

``pm merge --ready``
    Candidates are the tasks that are ready to land: in the active sprint
    (all tasks when no sprint is active), status ``in_progress`` or
    ``review``, owner not ``you``, not in a squad (squad tasks go to
    ``squad/<name>`` with ``--into``), whose latest worker run finished
    with outcome ``ok`` (no open run), and whose branch exists with commits
    not on ``<base>``. That is the state ``pm run finish --outcome ok``
    leaves a reviewed task in (SKILL.md step 4).

``pm merge --prepare SLUG... | --prepare --ready``
    For each task, concurrently (``--jobs N``, default the CPU count):
    merge ``<base>`` into the task's branch in its worker worktree (a
    temporary one when no worktree has the branch checked out), run
    ``test_cmd`` there, and commit the merge (git's usual ``Merge branch
    '<base>' into pm/<slug>`` message) only when it is clean and the tests
    pass. A conflicting merge or failing tests leave the branch exactly as
    it was. A worker worktree with uncommitted changes to tracked files (or
    a merge in progress) is refused. The main checkout is never touched.

Safety: a batch refuses, changing nothing, when the main checkout is
dirty or not on ``<base>``, or when a named task is held (owner ``you``,
``backlog``/``blocked``) or done, unless ``--force``. The main checkout is
only ever fast-forwarded at the very end, after checking again that it is
clean, on ``<base>`` and that ``<base>`` has not moved; any error leaves it
as it was and removes the temporary worktree and branch.

Locks: every merge holds a lock file next to the DB per ref it writes
(:func:`merge_lock`, ``merge-<project>-<ref>.lock``): the branch it merges
into (the base, or ``squad/NAME`` for ``--into``) and each task branch it
merges (a merge deletes it). ``pm squad integrate NAME`` holds the base's
and ``squad/NAME``'s. ``--prepare`` writes only task branches, so it holds
only their locks: it must exclude a merge (or another prepare) of the same
task, not merges of other tasks into the base (a base that moves meanwhile
only means the branch was tested against a slightly older base). So merges
into different branches run at the same time; a second one into the same
branch fails at once, or waits with ``--wait [SECONDS]``.

Exit codes: 0 when at least one task merged (or, for ``--prepare``, at
least one task is clean); 1 when nothing merged (or nothing is clean);
2 for errors (refusals, lock held, git failures), as for every command.
"""

import contextlib
import math
import os
import re
import threading

# concurrent.futures, shutil, tempfile and uuid are imported where a merge
# uses them: every pm call imports this module to register pm merge's
# --wait (tests/test_startup_imports.py).
from pmtool import cli, db, flaky, gitops, runs
from pmtool.cli import PMError
from pmtool.gitops import GitError, MergeError, _git, run_git

try:
    import fcntl
except ImportError:  # pragma: no cover - not POSIX
    fcntl = None

TRAIN_PREFIX = "pm-train/"
TAIL_LINES = 30
EVENT_TAIL_CHARS = 1000
PRIORITY_RANK = {"P0": 0, "P1": 1, "P2": 2}


# ---------------------------------------------------------------- lock

LOCK_POLL_S = 0.25
LOCK_SAY_EVERY_S = 30.0
DEFAULT_WAIT_S = 600.0


def _safe_project(project):
    return re.sub(r"[^A-Za-z0-9._-]", "_", project) or "_"


def _enc_target(ref):
    """``ref`` as a file-name part with no ``-`` in it: every byte outside
    ``[A-Za-z0-9._]`` becomes ``%XX`` (``squad/qa`` -> ``squad%2Fqa``), so
    the part after a lock file's last ``-`` is always the ref."""
    return "".join(c if re.match(r"[A-Za-z0-9._]", c) else
                   "".join("%%%02X" % b for b in c.encode("utf-8"))
                   for c in ref) or "%00"


def _lock_dir():
    return os.path.dirname(os.path.abspath(str(db.db_path())))


def lock_path(project, target=None):
    """The lock file for merges of ``project`` into (or out of) the ref
    ``target``, next to the DB: ``merge-<project>-<target>.lock``. Without
    ``target``, the old per-project file ``merge-<project>.lock`` (no
    longer taken; :func:`lock_files` still finds it)."""
    name = "merge-%s" % _safe_project(project)
    if target is not None:
        name += "-" + _enc_target(target)
    return os.path.join(_lock_dir(), name + ".lock")


def lock_files(project, folder=None, others=()):
    """The existing lock files of ``project`` in ``folder`` (default: the
    DB's folder): the old per-project one and one per target ref. A name
    in ``others`` (other projects) whose old per-project file looks like
    one of ours (``merge-a-b.lock`` for project ``a-b``, not ``a``'s lock
    on ``b``) is left out."""
    folder = folder or _lock_dir()
    safe = _safe_project(project)
    theirs = {_safe_project(o) for o in others} - {safe}
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    out = []
    for n in names:
        if not (n.startswith("merge-") and n.endswith(".lock")):
            continue
        stem = n[len("merge-"):-len(".lock")]
        if stem in theirs:
            continue
        if stem == safe or stem.rpartition("-")[0] == safe:
            out.append(os.path.join(folder, n))
    return out


def renamed_lock_path(path, old, new):
    """Where lock file ``path`` of project ``old`` goes for project
    ``new`` (same folder, same target part)."""
    folder, n = os.path.split(path)
    stem = n[len("merge-"):-len(".lock")]
    rest = stem[len(_safe_project(old)):]
    return os.path.join(folder, "merge-%s%s.lock" % (_safe_project(new),
                                                     rest))


def lock_held(path):
    """Whether some process holds the ``flock`` on ``path``."""
    if fcntl is None or not os.path.exists(path):
        return False
    try:
        with open(path, "a+") as f:
            try:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    except OSError:
        return False
    return False


def parse_wait(value):
    """``--wait`` as seconds: None (not given) -> 0, fail fast; ``""``
    (given alone) -> :data:`DEFAULT_WAIT_S`; else a number >= 0. Returns
    ``(seconds, leftover)``: a value that is not a number is a positional
    argparse put after a bare ``--wait`` (``pm merge --wait SLUG``), handed
    back as ``leftover`` with the default wait."""
    if value is None:
        return 0.0, None
    if value == "":
        return DEFAULT_WAIT_S, None
    try:
        secs = float(value)
    except ValueError:
        return DEFAULT_WAIT_S, value
    if secs < 0 or secs != secs:
        raise ValueError("--wait must be a number of seconds, at least 0")
    return secs, None


def add_wait_arg(p):
    """``--wait [SECONDS]`` on a merging command's parser."""
    p.add_argument("--wait", nargs="?", const="", default=None,
                   metavar="SECONDS",
                   help="if another merge into the same branch is running, "
                        "wait for it (up to SECONDS, default %d) instead of "
                        "failing at once" % DEFAULT_WAIT_S)


def _holder(f):
    try:
        f.seek(0)
        return f.read().strip() or "unknown holder"
    except OSError:
        return "unknown holder"


def _say(text):
    import sys
    print("pm: " + text, file=sys.stderr, flush=True)


def _same_file(f, path):
    try:
        a, b = os.fstat(f.fileno()), os.stat(path)
    except OSError:
        return False
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


def _acquire(project, ref, path, drop, deadline, wait, say):
    """Open and ``flock`` ``path``; the open file. PMError when it is held
    and ``deadline`` passes (at once without a wait)."""
    import time
    started, said = time.monotonic(), None
    while True:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        f = open(path, "a+", encoding="utf-8")
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            holder = _holder(f)
            f.close()
            now = time.monotonic()
            if now >= deadline:
                if wait:
                    raise PMError(
                        "gave up after %gs waiting for the merge into %s of "
                        "project %s to finish (%s; lock file %s)"
                        % (wait, ref, project, holder, path))
                raise PMError(
                    "another `pm merge` into %s is running for project %s "
                    "(%s); pass --wait to wait for it (lock file %s)"
                    % (ref, project, holder, path))
            if said is None or now - said >= LOCK_SAY_EVERY_S:
                said = now
                say("waiting for the merge into %s to finish (%s; waited "
                    "%ds of %gs)" % (ref, holder, int(now - started), wait))
            time.sleep(min(LOCK_POLL_S, max(0.0, deadline - now)))
            continue
        if drop and not _same_file(f, path):
            # The holder removed the file as we got it: take the new one.
            f.close()
            continue
        return f


def _what():
    import sys
    argv = [a for a in sys.argv[1:]]
    text = " ".join(["pm"] + argv) if argv else "pm"
    return text[:200]


@contextlib.contextmanager
def merge_lock(project, targets, wait=0, branches=(), say=None):
    """Hold the merge locks of ``project`` for every ref in ``targets``
    (branches merged into: the base, ``squad/NAME``) and ``branches`` (task
    branches merged or prepared; their lock files are removed afterwards).

    Each is an ``flock`` on :func:`lock_path`, released when the process
    exits, so a crashed merge never leaves one stuck. They are taken in
    one fixed order (by file name) so two commands needing overlapping
    sets never deadlock. When one is held: PMError at once (``wait`` 0),
    or wait up to ``wait`` seconds, saying who holds it and since when
    (``say``, default stderr) every :data:`LOCK_SAY_EVERY_S` seconds."""
    import time
    say = say or _say
    want = {}
    for ref in targets:
        want[lock_path(project, ref)] = (ref, False)
    for ref in branches:
        path = lock_path(project, ref)
        if path not in want:
            want[path] = (ref, True)
    held = []
    deadline = time.monotonic() + (wait or 0)
    try:
        if fcntl is not None:
            for path in sorted(want):
                ref, drop = want[path]
                f = _acquire(project, ref, path, drop, deadline, wait, say)
                held.append((path, f, drop))
                f.seek(0)
                f.truncate()
                f.write("pid %d since %s: %s\n" % (os.getpid(), db.now(),
                                                     _what()))
                f.flush()
        yield [p for p, _, _ in held] or sorted(want)
    finally:
        for path, f, drop in reversed(held):
            try:
                if drop:
                    if _same_file(f, path):
                        os.unlink(path)
                else:
                    f.seek(0)
                    f.truncate()
            except OSError:
                pass
            f.close()


# ---------------------------------------------------------------- prefs

TEST_IN_CHECKOUT_PREF = "merge.test_in_checkout"


def test_in_checkout(ctx):
    """Whether single merges and squad integrations of ``ctx.project`` run
    ``test_cmd`` in the real checkout (pref ``merge.test_in_checkout``,
    project or global) instead of a temporary worktree. Off by default:
    the old behaviour, for tests that need the checkout's untracked files,
    briefly leaves the base pointing at an untested merge that is reset
    if the tests fail."""
    from pmtool import prefs
    try:
        v = prefs.get_pref(ctx.conn, TEST_IN_CHECKOUT_PREF, ctx.project)
    except KeyError:  # project not registered yet
        v = prefs.get_pref(ctx.conn, TEST_IN_CHECKOUT_PREF)
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    return bool(v)


REGENERATE_PREF = "merge.regenerate"


def regenerate_cmd(ctx):
    """The project's (or global) pref ``merge.regenerate``: a shell command
    every merge onto a branch runs in the merged tree right after the merge
    commit, before the tests; the tracked files it changes join that
    commit (:func:`pmtool.gitops.regenerate`). None when unset. This repo
    sets it to ``python3 scripts/reference.py --write`` (README_AGENTS.md
    from ``reference/``)."""
    from pmtool import prefs
    try:
        v = prefs.get_pref(ctx.conn, REGENERATE_PREF, ctx.project)
    except KeyError:  # project not registered yet
        v = prefs.get_pref(ctx.conn, REGENERATE_PREF)
    return v.strip() or None if isinstance(v, str) else None


# ---------------------------------------------------------------- git

def default_max_runs(n):
    """Test-run budget for a train of ``n`` merges: the combined run, a
    bisection and a re-test for up to two offending branches."""
    return max(4, 2 + 2 * math.ceil(math.log2(n + 1)))


def _tail(output, lines=TAIL_LINES):
    return "\n".join((output or "").splitlines()[-lines:])


_dirty = gitops.dirty_files
_merging = gitops.merge_in_progress


def require_base_checkout(root, base):
    """MergeError unless the main checkout ``root`` is on ``base`` with no
    uncommitted changes to tracked files (the checks ``pm merge`` makes)."""
    gitops.require_clean_checkout(root, base)


class _Train:
    """The temporary worktree a batch is built and tested in."""

    def __init__(self, root, test_cmd, timeout, max_runs, regen=None):
        import tempfile
        self.root = root
        self.test_cmd = test_cmd
        self.regen = regen
        self.regenerated = []   # regenerate() infos with files or errors
        self.timeout = timeout
        self.max_runs = max_runs
        self.runs = 0
        self.seconds = 0.0
        self.flaky = []
        self.failed_runs = []
        self.machine = []
        import uuid
        self.tmp = tempfile.mkdtemp(prefix="pm-train-")
        self.wt = os.path.join(self.tmp, "wt")
        self.branch = TRAIN_PREFIX + uuid.uuid4().hex[:12]

    def open(self, start):
        _git(self.root, ["worktree", "add", "-q", "-b", self.branch,
                         self.wt, start])

    def close(self):
        import shutil
        gitops._remove_worktree(self.root, self.wt)
        _git(self.root, ["branch", "-D", self.branch], check=False)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def reset(self, sha):
        _git(self.wt, ["reset", "-q", "--hard", sha])
        _git(self.wt, ["clean", "-fdxq"], check=False)

    def stack(self, start, items):
        """Merge ``items`` one by one on top of ``start``. Returns
        ``(stack, dropped)``: ``stack`` is ``[(item, sha)]`` for the merges
        made, ``dropped`` the items that could not be merged."""
        self.reset(start)
        stack, dropped, head = [], [], start
        for it in items:
            proc = _git(self.wt, ["merge", "--no-ff", "--no-edit", "-m",
                                  it["message"], it["branch"]], check=False)
            if proc.returncode == 0:
                head = run_git(self.wt, "rev-parse", "HEAD")
                head, info = gitops.regenerate(self.wt, self.regen, head)
                if info and (info["files"] or info["returncode"]):
                    self.regenerated.append(dict(info, key=it["key"]))
                stack.append((it, head))
                continue
            out = _git(self.wt, ["diff", "--name-only", "--diff-filter=U"],
                       check=False).stdout
            files = sorted(l for l in out.splitlines() if l)
            _git(self.wt, ["merge", "--abort"], check=False)
            self.reset(head)
            if files:
                dropped.append(dict(_drop(it, "conflict"), files=files))
            else:
                msg = (proc.stderr or proc.stdout).strip().splitlines()
                dropped.append(dict(_drop(it, "merge_failed"),
                                    error=msg[-1] if msg else
                                    "exit %s" % proc.returncode))
        return stack, dropped

    def test(self, sha):
        """Return a failure record, or None when the tested prefix passes."""
        self.reset(sha)
        res = gitops._run_cmd(self.wt, self.test_cmd, self.timeout)
        self.runs += 1
        self.seconds += res["seconds"]
        self.machine.extend(res.get("machine", []))
        if res["returncode"] == 0:
            # Every passing run is of a prefix that gets merged.
            self.flaky = flaky.merge_lists(self.flaky,
                                           flaky.parse(res["output"]))
            return None
        failure = dict(run=self.runs, sha=sha, returncode=res["returncode"],
                       output_tail=_tail(res["output"]),
                       **res.get("_failure", {"failed_tests": []}))
        self.failed_runs.append(failure)
        return failure

    def budget_left(self):
        return self.runs < self.max_runs


def _drop(it, reason):
    return {"key": it["key"], "branch": it["branch"], "reason": reason}


def run_train(repo, base, items, test_cmd=None,
              timeout=gitops.DEFAULT_TEST_TIMEOUT, max_runs=None,
              regenerate=None):
    """Merge ``items`` (``[{key, branch, message}]``, in merge order) onto
    ``base`` in a temporary worktree, test, bisect, and fast-forward the
    main checkout's ``base`` to the passing result.

    Returns ``{head_before, head_after, merged: [{key, branch, sha}],
    dropped: [{key, branch, reason, ...}], tests: {runs, seconds,
    max_runs, exhausted, failed_runs?}, regenerated}``. Failed runs carry
    their run number, tested SHA, exit code, test names and output tail.
    The ``merge.regenerate`` command runs after each merge of the stack. Raises
    MergeError (nothing changed) when the main checkout is not clean on
    ``base`` or ``base`` moved meanwhile.
    """
    root = gitops.main_worktree(repo)
    if not gitops.branch_exists(root, base):
        raise MergeError("branch %r does not exist in %s" % (base, root))
    require_base_checkout(root, base)
    head = run_git(root, "rev-parse", "refs/heads/" + base)
    if max_runs is None:
        max_runs = default_max_runs(len(items))
    dropped, pending = [], []
    for it in items:
        if not gitops.branch_exists(root, it["branch"]):
            dropped.append(_drop(it, "no_branch"))
        elif gitops.branch_commits(root, head, it["branch"]) == 0:
            dropped.append(_drop(it, "no_commits"))
        else:
            pending.append(it)
    accepted, exhausted = [], False
    train = _Train(root, test_cmd, timeout, max_runs, regen=regenerate)
    try:
        if pending:
            train.open(head)
        good = head
        while pending:
            stack, lost = train.stack(good, pending)
            dropped += lost
            pending = []
            if not stack:
                break
            if not test_cmd:
                accepted += stack
                break
            if not train.budget_left():
                exhausted = True
                dropped += [_drop(it, "untested") for it, _ in stack]
                break
            fail = train.test(stack[-1][1])
            if fail is None:
                accepted += stack
                break
            # Bisect: prefix ``lo`` is known to pass (0 = what is already
            # accepted), prefix ``hi`` is known to fail.
            lo, hi = 0, len(stack)
            while hi - lo > 1:
                if not train.budget_left():
                    exhausted = True
                    break
                mid = (lo + hi) // 2
                failure = train.test(stack[mid - 1][1])
                if failure is None:
                    lo = mid
                else:
                    hi, fail = mid, failure
            accepted += stack[:lo]
            if lo:
                good = stack[lo - 1][1]
            if exhausted:
                dropped += [_drop(it, "untested") for it, _ in stack[lo:]]
                break
            dropped.append(dict(_drop(stack[lo][0], "tests_failed"), **fail))
            pending = [it for it, _ in stack[lo + 1:]]
        tip = accepted[-1][1] if accepted else head
        if accepted:
            _fast_forward(root, base, head, tip)
    finally:
        train.close()
    return {
        "head_before": head,
        "head_after": tip,
        "merged": [{"key": it["key"], "branch": it["branch"], "sha": sha}
                   for it, sha in accepted],
        "dropped": dropped,
        "tests": {"runs": train.runs, "seconds": round(train.seconds, 3),
                  "max_runs": max_runs, "exhausted": exhausted,
                  **({"machine": train.machine} if train.machine else {}),
                  **({"failed_runs": train.failed_runs}
                     if train.failed_runs else {})},
        "flaky": train.flaky if accepted else [],
        "regenerated": [g for g in train.regenerated
                        if g["key"] in {it["key"] for it, _ in accepted}],
    }


def _fast_forward(root, base, head, tip):
    """Fast-forward the main checkout from ``head`` to ``tip``; MergeError
    (checkout unchanged) if it is no longer clean on ``base`` at ``head``."""
    gitops.fast_forward(root, base, head, tip,
                        what="the batch was being built", to="the batch")


def cleanup_branch(root, branch):
    """After a merge: remove the worktree that has ``branch`` checked out
    (never forced) and delete the branch (``-d``). Returns ``(worktree,
    removed, deleted, warnings)``, like ``gitops.merge_branch``."""
    warnings = []
    wt = gitops.worktree_for_branch(root, branch)
    removed = deleted = False
    if wt is not None:
        p = _git(root, ["worktree", "remove", wt], check=False)
        removed = p.returncode == 0
        if not removed:
            warnings.append("could not remove worktree %s: %s"
                            % (wt, p.stderr.strip()))
    p = _git(root, ["branch", "-d", branch], check=False)
    deleted = p.returncode == 0
    if not deleted:
        warnings.append("could not delete branch %s: %s"
                        % (branch, p.stderr.strip()))
    return wt, removed, deleted, warnings


# ---------------------------------------------------------------- prepare

_wt_lock = threading.Lock()


def prepare_branch(root, base, branch, test_cmd=None,
                   timeout=gitops.DEFAULT_TEST_TIMEOUT):
    """Merge ``base`` into ``branch`` in its worktree, test, and commit the
    merge only if it is clean and the tests pass. Thread-safe.

    Returns ``{branch, status, ...}`` with ``status`` one of ``clean``
    (``merged_base``: whether a merge commit was made; ``sha``),
    ``conflict`` (``files``), ``tests_failed`` (``returncode``,
    ``output_tail``), ``dirty`` (``files``), ``no_branch`` or ``error``.
    """
    import tempfile
    import shutil
    out = {"branch": branch}
    if not gitops.branch_exists(root, branch):
        return dict(out, status="no_branch")
    wt, tmp = gitops.worktree_for_branch(root, branch), None
    out["worktree"] = wt
    if wt is not None and os.path.realpath(wt) == os.path.realpath(root):
        return dict(out, status="error",
                    error="%s is checked out in the main checkout; "
                          "--prepare never touches it" % branch)
    try:
        if wt is None:
            tmp = tempfile.mkdtemp(prefix="pm-prepare-")
            wt = os.path.join(tmp, "wt")
            with _wt_lock:
                _git(root, ["worktree", "add", "-q", wt, branch])
        dirty = _dirty(wt)
        if dirty or _merging(wt):
            return dict(out, status="dirty",
                        files=dirty or ["(merge in progress)"])
        before = run_git(wt, "rev-parse", "HEAD")
        behind = _git(wt, ["merge-base", "--is-ancestor", base, "HEAD"],
                      check=False).returncode != 0
        if behind:
            proc = _git(wt, ["-c", "gc.auto=0", "merge", "--no-ff",
                             "--no-commit", base], check=False)
            if proc.returncode != 0:
                files = sorted(l for l in _git(
                    wt, ["diff", "--name-only", "--diff-filter=U"],
                    check=False).stdout.splitlines() if l)
                _git(wt, ["merge", "--abort"], check=False)
                if files:
                    return dict(out, status="conflict", files=files)
                msg = (proc.stderr or proc.stdout).strip().splitlines()
                return dict(out, status="error",
                            error=msg[-1] if msg else "git merge failed")
        tests = None
        if test_cmd:
            res = gitops._run_cmd(wt, test_cmd, timeout)
            tests = {"returncode": res["returncode"],
                     "seconds": res["seconds"]}
            if res["returncode"] != 0:
                if behind:
                    _git(wt, ["merge", "--abort"], check=False)
                return dict(out, status="tests_failed", tests=tests,
                            returncode=res["returncode"],
                            output_tail=_tail(res["output"]))
        if behind:
            proc = _git(wt, ["-c", "gc.auto=0", "commit", "-q", "--no-edit"],
                        check=False)
            if proc.returncode != 0:
                _git(wt, ["merge", "--abort"], check=False)
                return dict(out, status="error",
                            error=(proc.stderr or proc.stdout).strip())
        sha = run_git(wt, "rev-parse", "HEAD")
        return dict(out, status="clean", merged_base=behind, sha=sha,
                    sha_before=before, tests=tests)
    except GitError as e:
        return dict(out, status="error", error=str(e))
    finally:
        if tmp is not None:
            with _wt_lock:
                gitops._remove_worktree(root, wt)
            shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- CLI

def _order(tasks):
    return sorted(tasks, key=lambda t: (PRIORITY_RANK.get(t["priority"], 3),
                                        t["created"]))


def _branch(t):
    return t["branch"] or "pm/" + t["slug"]


def ready_tasks(ctx, root, base):
    """Tasks ready to land (see the module docstring), in merge order."""
    sprint = db.active_sprint(ctx.conn, ctx.project)
    out = []
    for t in db.list_tasks(ctx.conn, ctx.project):
        if sprint is not None and t.get("sprint") != sprint["name"]:
            continue
        if t["status"] not in ("in_progress", "review"):
            continue
        if t["owner"] == "you" or t.get("squad"):
            continue
        rs = runs.list_runs(ctx.conn, ctx.project, t["slug"])
        if not rs or rs[-1]["finished"] is None or rs[-1]["outcome"] != "ok":
            continue
        br = _branch(t)
        if not gitops.branch_exists(root, br):
            continue
        if gitops.branch_commits(root, base, br) == 0:
            continue
        out.append(t)
    return _order(out)


def _candidates(ctx, args, root, base):
    if args.ready:
        if args.slugs:
            raise PMError("pass task slugs or --ready, not both")
        return ready_tasks(ctx, root, base)
    seen, tasks = set(), []
    for s in args.slugs:
        t = cli._get_task(ctx, s)
        if t["slug"] in seen:
            continue
        seen.add(t["slug"])
        if not args.force:
            cli._merge_guard(t)
        _squad_refusal(ctx, args, t)
        tasks.append(t)
    return _order(tasks)


def _squad_refusal(ctx, args, t):
    """A squad task in a batch or ``--prepare``: refused when its squad's
    type can't be used, when the type has a check of its own (one test
    command runs for the whole batch: merge it on its own), and, for a
    batch, when the type asks for the user's acceptance and it wasn't
    given (pmtool/squad_checks.py). ``--force`` skips none of these."""
    if not t.get("squad"):
        return
    from pmtool import squad_checks
    p = squad_checks.for_task(ctx, t, "pm merge", skip=args.no_tests)
    if p["source"] == squad_checks.TYPE:
        raise PMError("task %s belongs to squad %s, whose type %s has its "
                      "own check: a batch runs one test command for every "
                      "task, so merge it on its own (`pm merge %s --into "
                      "squad/%s`)" % (t["slug"], p["squad"], p["type"],
                                      t["slug"], p["squad"]))
    if not args.prepare and p["user"]:
        why = squad_checks.acceptance_problem(
            ctx.conn, ctx.project, t, gitops.main_worktree(ctx.repo_root()),
            p)
        if why:
            raise PMError(why)


def cmd_merge_many(ctx, args):
    """``pm merge`` with several slugs, ``--ready`` or ``--prepare``."""
    if getattr(args, "into", None):
        raise PMError("--into takes a single task; merge squad tasks one "
                      "at a time")
    if args.jobs is not None and args.jobs < 1:
        raise ValueError("--jobs must be at least 1")
    if args.max_test_runs is not None and args.max_test_runs < 1:
        raise ValueError("--max-test-runs must be at least 1")
    if not args.slugs and not args.ready:
        raise PMError("pm merge needs a task slug (several for a batch) or "
                      "--ready")
    root = gitops.main_worktree(ctx.repo_root())
    base = cli._base_branch(ctx, root)
    wait = getattr(args, "wait_s", 0)
    # Candidates are read before locking, so that every lock is taken in
    # one go in the fixed order; the train re-checks each branch.
    tasks = _candidates(ctx, args, root, base)
    branches = [_branch(t) for t in tasks]
    if args.prepare:
        with merge_lock(ctx.project, (), wait=wait, branches=branches):
            return _prepare(ctx, args, root, base, tasks)
    from pmtool import board_refresh  # before the merge (its docstring)
    with merge_lock(ctx.project, [base], wait=wait, branches=branches):
        data, text = _batch(ctx, args, root, base, tasks)
    if not data["merged"]:
        return data, text
    lines = [text]
    board_refresh.after_merge(args, data, lines)
    return data, "\n".join(lines)


def _prepare_plans(ctx, args, tasks):
    """Each task's command for ``--prepare``: a squad task's comes from
    ``squad_checks.plan``, as on every other path (a type with no check
    runs the project's test command, or nothing, saying so; a type with a
    check was refused by :func:`_squad_refusal`); ``None`` for a task in
    no squad (the project's command)."""
    from pmtool import squad_checks
    return [squad_checks.for_task(ctx, t, "pm merge", skip=args.no_tests)
            if t.get("squad") else None for t in tasks]


def _prepare(ctx, args, root, base, tasks):
    proj = db.get_project(ctx.conn, ctx.project) or {}
    test_cmd = None if args.no_tests else (proj.get("test_cmd") or None)
    jobs = args.jobs or os.cpu_count() or 2
    plans = _prepare_plans(ctx, args, tasks)
    from pmtool import test_timeout
    limit = test_timeout.for_ctx(ctx)
    results = []
    if tasks:
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(
                max_workers=min(jobs, len(tasks))) as ex:
            futs = [ex.submit(prepare_branch, root, base, _branch(t),
                              p["cmd"] if p else test_cmd, limit)
                    for t, p in zip(tasks, plans)]
            results = [f.result() for f in futs]
    out, lines = [], []
    from pmtool import squad_checks
    for t, r, p in zip(tasks, results, plans):
        r = dict(r, slug=t["slug"])
        if p is not None and p["shown"]:
            r["check"] = squad_checks.public(p)
        out.append(r)
        if r["status"] == "clean" and r.get("merged_base"):
            db.log_event(ctx.conn, ctx.project, "merge_prepare", t["id"], {
                "branch": r["branch"], "base": base, "sha": r["sha"],
                "sha_before": r["sha_before"]})
        lines.append("  " + _prepare_line(r, base))
        if p is not None and p["shown"]:
            lines.append("    " + squad_checks.source_line(p))
    clean = sum(1 for r in out if r["status"] == "clean")
    head = ("prepare %d task(s) against %s (%d job(s)): %d clean"
            % (len(out), base, min(jobs, max(1, len(out))), clean))
    if clean == 0:
        ctx.exit_code = 1
    return ({"project": ctx.project, "base": base, "jobs": jobs,
             "test_cmd": test_cmd, "tasks": out},
            "\n".join([head] + lines))


def _prepare_line(r, base):
    s, st = r["slug"], r["status"]
    if st == "clean":
        what = ("merged %s (%s)" % (base, r["sha"][:7]) if r["merged_base"]
                else "already up to date with %s" % base)
        return "clean %s: %s" % (s, what)
    if st in ("conflict", "dirty"):
        return "%s %s: %s" % (st, s, _files(r["files"]))
    if st == "tests_failed":
        return "tests failed %s (rc %s):\n%s" % (
            s, r["returncode"], _indent(r["output_tail"]))
    if st == "no_branch":
        return "no branch %s: %s does not exist" % (s, r["branch"])
    return "error %s: %s" % (s, r.get("error"))


def _indent(text, pad="      "):
    """The failing test output under its line: indented for the user,
    inside a reference-data fence for an agent (pmtool/ref_fence.py)."""
    from pmtool import ref_fence
    if not ref_fence.for_user():
        return ref_fence.wrap(pad + "test output", text,
                              "what the branch's tests printed")
    return "\n".join(pad + l for l in text.splitlines())


def _files(files):
    """File names a branch's author chose: quoted for an agent."""
    from pmtool import ref_fence
    return ", ".join(ref_fence.name(f) for f in files)


def _plugin_vetoes(ctx, args, tasks):
    """Ask the plugins' before_merge hooks about each task (``--force``
    doesn't skip them): ``(allowed tasks, dropped entries)``, a vetoed task
    dropped with reason ``plugin_veto``."""
    from pmtool.plugins import boot
    kept, vetoed = [], []
    for t in tasks:
        v = boot.merge_veto(ctx, t, args)
        if v is None:
            kept.append(t)
        else:
            vetoed.append(dict(_drop({"key": t["slug"], "branch": _branch(t)},
                                     "plugin_veto"),
                               plugin=v["plugin"], error=v["reason"],
                               message=v["message"]))
    return kept, vetoed


def _batch(ctx, args, root, base, tasks):
    proj = db.get_project(ctx.conn, ctx.project) or {}
    test_cmd = None if args.no_tests else (proj.get("test_cmd") or None)
    by_slug = {t["slug"]: t for t in tasks}
    allowed, vetoed = _plugin_vetoes(ctx, args, tasks)
    items = [{"key": t["slug"], "branch": _branch(t),
              "message": "Merge %s: %s" % (_branch(t), t["title"])}
             for t in allowed]
    mode = "ready" if args.ready else "batch"
    if items:
        from pmtool import test_timeout
        r = run_train(root, base, items, test_cmd=test_cmd,
                      timeout=test_timeout.for_ctx(ctx),
                      max_runs=args.max_test_runs,
                      regenerate=regenerate_cmd(ctx))
    else:
        head = gitops.run_git(root, "rev-parse", base)
        r = {"head_before": head, "head_after": head, "merged": [],
             "dropped": [], "tests": {"runs": 0, "seconds": 0,
                                      "max_runs": 0, "exhausted": False}}
    r["dropped"] = vetoed + r["dropped"]
    tests = dict(r["tests"], test_cmd=test_cmd)
    event_tests = {key: tests[key] for key in ("runs", "seconds", "machine")
                   if key in tests}
    import uuid
    batch_id = uuid.uuid4().hex[:12]
    from pmtool import kb_run_records
    warnings, merged, lines = [], [], []
    for m in r["merged"]:
        t = by_slug[m["key"]]
        short = m["sha"][:7]
        db.update_task(ctx.conn, ctx.project, t["slug"], status="done",
                       notes="Merged into %s (%s)" % (base, short))
        wt, removed, deleted, warns = cleanup_branch(root, m["branch"])
        warnings += warns
        db.log_event(ctx.conn, ctx.project, "merge", t["id"], {
            "branch": m["branch"], "base": base, "merge_sha": m["sha"],
            "head_before": r["head_before"], "batch": batch_id, "repo": root,
            "tests": event_tests,
            "worktree": wt, "worktree_removed": removed,
            "branch_deleted": deleted, "warnings": warns})
        entry = {"slug": t["slug"], "branch": m["branch"], "sha": m["sha"],
                 "worktree_removed": removed, "branch_deleted": deleted}
        close_lines = []
        tested_sha = r["head_after"] if test_cmd and tests["runs"] else None
        cli._close_run_after_merge(ctx, t, entry, close_lines,
                                   tested_sha=tested_sha)
        warnings += [l[len("warning: "):] for l in close_lines
                     if l.startswith("warning: ")]
        merged.append(entry)
        lines.append("  merged %s (%s)" % (t["slug"], short))
        # The rest (a spike's "saved page X" line) under its task: the
        # warnings are listed at the end.
        lines += ["    " + l for l in close_lines
                  if not l.startswith("warning: ")]
    dropped = []
    for d in r["dropped"]:
        d = dict(d, slug=d.pop("key"))
        dropped.append(d)
        lines.append("  dropped " + _drop_line(d))
        if d["reason"] == "tests_failed":
            d["kb_reminder"] = kb_run_records.merge_failure(
                ctx, by_slug[d["slug"]], d["branch"], base, d)
            if d["kb_reminder"]:
                lines.append("    " + d["kb_reminder"]["text"])
    failed_runs = tests.get("failed_runs", ())
    attributed = {d["run"] for d in dropped if d["reason"] == "tests_failed"}
    for failure in failed_runs:
        if failure["run"] not in attributed:
            lines.append("  Test run %d failed (rc %s):"
                         % (failure["run"], failure["returncode"]))
            lines.extend(_failure_lines(failure))
    if merged or dropped:
        batch_tests = dict(event_tests)
        if failed_runs:
            batch_tests["failed_runs"] = [
                dict(failure,
                     output_tail=failure["output_tail"][-EVENT_TAIL_CHARS:])
                for failure in failed_runs]
        db.log_event(ctx.conn, ctx.project, "merge_batch", None, {
            "batch": batch_id, "base": base, "mode": mode,
            "head_before": r["head_before"], "head_after": r["head_after"],
            "merged": [m["slug"] for m in merged],
            "dropped": [{key: d[key] for key in
                         ("slug", "reason", "run", "failed_tests", "flaky")
                         if key in d} for d in dropped],
            "tests": batch_tests})
    push = None
    if merged and proj.get("auto_push") and not args.no_push:
        pr = {"merge_sha": r["head_after"], "warnings": warnings}
        push = cli._push_base(ctx, root, base, None, pr)
    if not merged:
        ctx.exit_code = 1
    data = {"project": ctx.project, "base": base, "mode": mode,
            "candidates": [t["slug"] for t in tasks],
            "head_before": r["head_before"], "head_after": r["head_after"],
            "merged": merged, "dropped": dropped, "tests": tests,
            "push": push, "warnings": warnings}
    if test_cmd is None:
        ttext = "tests skipped" if args.no_tests else "no test_cmd"
    else:
        ttext = "tests: %d run(s) of at most %d, %ss%s" % (
            tests["runs"], tests["max_runs"], tests["seconds"],
            " (budget used up)" if tests["exhausted"] else "")
    head = ("merge %s onto %s: %d merged, %d dropped; %s"
            % (mode, base, len(merged), len(dropped), ttext))
    if not tasks:
        head = "merge %s onto %s: nothing to merge" % (mode, base)
    if r.get("regenerated"):     # only with the pref merge.regenerate
        data["regenerated"] = r["regenerated"]
    out = [head] + lines
    for g in data.get("regenerated", ()):
        out.append("  %s: %s" % (g["key"], gitops.regenerate_note(g)
                                 or "merge.regenerate changed nothing"))
    if push and push["pushed"]:
        out.append("pushed %s to %s" % (base, push["remote"]))
    out += ["warning: " + w for w in warnings]
    flaky.report(ctx, args, data, out, r.get("flaky") or [],
                 "pm merge %s (batch %s onto %s, %s)"
                 % (" ".join(m["slug"] for m in merged), batch_id, base,
                    r["head_after"][:7]))
    return data, "\n".join(out)


def _failure_lines(failure):
    from pmtool import merge_test_failures
    lines = []
    if not failure["failed_tests"]:
        lines.append(_indent(failure["output_tail"]))
    lines.extend("      " + line for line in
                 merge_test_failures.text_lines(failure))
    return lines


def _drop_line(d):
    s, why = d["slug"], d["reason"]
    if why == "conflict":
        return "%s: conflicts in %s" % (s, _files(d["files"]))
    if why == "tests_failed":
        head = ("%s: tests failed (rc %s) with it on the batch:"
                % (s, d["returncode"]))
        return "\n".join([head] + _failure_lines(d))
    if why == "untested":
        return "%s: not tested (test-run budget used up); merge it again" % s
    if why == "no_branch":
        return "%s: branch %s does not exist" % (s, d["branch"])
    if why == "plugin_veto":
        return "%s: %s" % (s, d["message"])
    if why == "no_commits":
        return "%s: %s has no commits that are not on the base" % (
            s, d["branch"])
    return "%s: %s (%s)" % (s, why, d.get("error"))
