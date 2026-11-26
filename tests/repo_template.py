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
