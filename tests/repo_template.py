"""A fresh git repo per test, copied from one made once per process.

``git init`` plus the three ``git config`` calls cost four git processes per
repo; copying a prepared ``.git`` is much cheaper and gives the same repo.
"""

import atexit
import os
import shutil
import subprocess
import tempfile

_TEMPLATES = {}


def _git(repo, *args):
    subprocess.run(["git", "-C", repo] + list(args), check=True,
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _template(branch):
    tpl = _TEMPLATES.get(branch)
    if tpl and os.path.isdir(tpl):
        return tpl
    root = tempfile.mkdtemp(prefix="pm-repo-template-")
    atexit.register(shutil.rmtree, root, True)
    tpl = os.path.join(root, "repo")
    os.makedirs(tpl)
    _git(tpl, "init", "-q", "-b", branch)
    _git(tpl, "config", "user.name", "Test User")
    _git(tpl, "config", "user.email", "test@example.com")
    _git(tpl, "config", "commit.gpgsign", "false")
    _TEMPLATES[branch] = tpl
    return tpl


def init_repo(path, branch="main"):
    """Same as ``git init -b BRANCH`` plus a test user, at ``path``."""
    os.makedirs(path, exist_ok=True)
    if os.path.lexists(os.path.join(path, ".git")):
        _git(path, "init", "-q", "-b", branch)  # re-init, as git would
        _git(path, "config", "user.name", "Test User")
        _git(path, "config", "user.email", "test@example.com")
        _git(path, "config", "commit.gpgsign", "false")
        return path
    shutil.copytree(os.path.join(_template(branch), ".git"),
                    os.path.join(path, ".git"), symlinks=True)
    return path


_COMMITTED = {}


def init_repo_committed(path, name, text, msg, branch="main"):
    """Same as :func:`init_repo` followed by writing ``text`` to ``name``,
    ``git add name`` and ``git commit -q -m msg``: copied from a repo that
    did exactly that once per process (two git processes fewer per repo).
    The copy is a new repo; the template is only ever read."""
    if os.path.lexists(os.path.join(path, ".git")):
        init_repo(path, branch)
        _write_and_commit(path, name, text, msg)
        return path
    key = (branch, name, text, msg, tuple(sorted(
        kv for kv in os.environ.items() if kv[0].startswith("GIT_"))))
    tpl = _COMMITTED.get(key)
    if not (tpl and os.path.isdir(tpl)):
        root = tempfile.mkdtemp(prefix="pm-repo-committed-")
        atexit.register(shutil.rmtree, root, True)
        tpl = init_repo(os.path.join(root, "repo"), branch)
        _write_and_commit(tpl, name, text, msg)
        _COMMITTED[key] = tpl
    os.makedirs(path, exist_ok=True)
    shutil.copytree(tpl, path, symlinks=True, dirs_exist_ok=True)
    return path


def _write_and_commit(repo, name, text, msg):
    with open(os.path.join(repo, name), "w") as f:
        f.write(text)
    # No automatic maintenance: git can run it in the background after a
    # commit, and its lock files would race with the copy of the template.
    # (Command-line settings, so the repo's config is what init_repo makes.)
    quiet = ["-c", "maintenance.auto=false", "-c", "gc.auto=0"]
    _git(repo, *quiet, "add", name)
    _git(repo, *quiet, "commit", "-q", "-m", msg)
