"""Can this session write the repository's git folder? (docs/hosts.md,
"Codex: a PM needs .git writable").

Every part of pm's work path writes the repository's common git folder:
``git worktree add`` (a branch under ``refs/heads``, a folder under
``worktrees``), a worker's commits (objects), ``pm merge`` (the base
branch's ref). A host sandbox can keep that folder read-only while the
rest of the checkout is writable: Codex's ``workspace-write`` sandbox
protects ``<root>/.git`` (and the git folder a ``.git`` pointer file names)
even inside a writable root. Then nothing pm does with branches can work,
and a session left to itself works around it in clones pm cannot see.

:func:`check` finds that out once, cheaply, before any worker starts: one
``access(2)`` call, then one temporary file created and removed in the git
folder (a sandbox may allow ``access`` and still refuse the write). Nothing
is left behind. ``pm orient`` prints :func:`sentence` when it fails.

Standard library only, and ``tempfile`` only when a repository is
checked: ``pm orient`` in a plain folder stays cheap to import
(tests/test_startup_imports.py).
"""

import errno
import os

PREFIX = ".pm-write-check-"


def probe(git_dir):
    """None when ``git_dir`` takes a new file, else the reason (the OS's
    error text). The file is removed at once."""
    if not os.access(git_dir, os.W_OK):
        return os.strerror(errno.EACCES)
    import tempfile  # not at import time: it loads shutil
    try:
        fd, path = tempfile.mkstemp(prefix=PREFIX, dir=git_dir)
    except OSError as e:
        return e.strerror or str(e)
    os.close(fd)
    try:
        os.unlink(path)
    except OSError:
        pass
    return None


def sentence(git_dir, host=None):
    """One plain line: what fails, the likely cause and the fix."""
    if host == "codex":
        cause = ("Codex's workspace-write sandbox keeps .git read-only "
                 "even in a writable folder")
    else:
        cause = ("the likely cause is a host sandbox that keeps .git "
                 "read-only (Codex's workspace-write does), else the "
                 "folder's permissions")
    return ("pm can't write this repository's git folder (%s): %s, so "
            "worktrees, commits, review and merge will all fail. Fix: "
            "restart the session with .git writable (SkillPM's "
            "docs/hosts.md, \"Codex: a PM needs .git writable\") or fix "
            "the folder's permissions; start no workers, and never work in "
            "clones, until `pm orient` stops saying this."
            % (git_dir, cause))


def check(repo, environ=None):
    """``None`` when the repository's common git folder is writable (or
    pm can't find it), else ``{path, reason, host, message}``."""
    from pmtool import gitops, plugin_trust
    git_dir = gitops.common_dir(repo)
    if not git_dir:
        return None
    if not os.path.isabs(git_dir):
        git_dir = os.path.join(gitops.repo_root(repo) or str(repo), git_dir)
    reason = probe(git_dir)
    if reason is None:
        return None
    host = plugin_trust.host_kind(environ)
    return {"path": git_dir, "reason": reason, "host": host,
            "message": sentence(git_dir, host)}
