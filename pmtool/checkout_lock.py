"""Whether a git checkout is settled: no ``pm merge`` working in it, no git
merge, rebase or index write half done.

``pm merge`` changes the files of the checkout it merges into, and with
``merge.test_in_checkout`` it even runs the tests there on a merge that is
reset when they fail. While it works, it holds :func:`busy` on that
checkout: an exclusive ``flock`` on ``<git dir>/pm-checkout-busy.lock``,
which the kernel drops when the process ends, however it ends. The board
server's self-restart (:mod:`pmtool.serve_handover`) asks
:func:`unsettled` before it starts the new code, so a board never comes up
on files a rolled-back merge is about to take away.

Standard library only; imports nothing from ``pmtool``.
"""

import contextlib
import fcntl
import os
import subprocess

NAME = "pm-checkout-busy.lock"

_HELD = {}  # lock path -> [open file, depth] (this process; reentrant)


def git_dir(path):
    """The absolute git dir of the checkout at ``path`` (``.git``, or
    ``.git/worktrees/<name>`` for a linked worktree), or None."""
    try:
        out = subprocess.run(["git", "-C", path, "rev-parse",
                              "--absolute-git-dir"], capture_output=True,
                             text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    d = out.stdout.strip()
    return d if out.returncode == 0 and d and os.path.isdir(d) else None


@contextlib.contextmanager
def busy(path, what="pm merge"):
    """Hold the checkout at ``path`` busy (see the module docstring) for the
    ``with`` block. Reentrant in one process. A path that is not a git
    checkout, or a lock that can't be written, holds nothing."""
    gd = git_dir(path)
    lock = os.path.join(gd, NAME) if gd else None
    if lock in _HELD:
        _HELD[lock][1] += 1
        try:
            yield
        finally:
            _HELD[lock][1] -= 1
        return
    f = None
    if lock:
        try:
            f = open(lock, "a+", encoding="utf-8")
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            f.seek(0)
            f.truncate()
            f.write("pid %d: %s\n" % (os.getpid(), what))
            f.flush()
            _HELD[lock] = [f, 1]
        except OSError:
            if f is not None:
                f.close()
            f = None
    try:
        yield
    finally:
        if f is not None:
            _HELD.pop(lock, None)
            try:
                f.seek(0)
                f.truncate()
            except OSError:
                pass
            f.close()


def _locked(path):
    try:
        f = open(path, "r", encoding="utf-8")
    except OSError:
        return False
    try:
        fcntl.flock(f.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError:
        return True
    finally:
        f.close()
    return False


# What is half done in a git dir, and how to say it.
_MARKERS = (("MERGE_HEAD", "a git merge is in progress"),
            ("rebase-merge", "a git rebase is in progress"),
            ("rebase-apply", "a git rebase or am is in progress"),
            ("CHERRY_PICK_HEAD", "a git cherry-pick is in progress"),
            ("REVERT_HEAD", "a git revert is in progress"),
            ("index.lock", "git is writing the index"))


def unsettled(gd):
    """Why the checkout whose git dir is ``gd`` is not settled, or None.
    ``gd`` None (not a git checkout) is always settled."""
    if not gd:
        return None
    if _locked(os.path.join(gd, NAME)):
        return "pm merge is working in the checkout"
    for name, why in _MARKERS:
        if os.path.exists(os.path.join(gd, name)):
            return why
    return None
