"""The flags a test passes when it runs this checkout's ``install.sh``.

``install.sh`` refuses to install from a linked git worktree unless
``--force`` (task install-from-worktree-moves-install). Workers and merges
run the tests in worktrees, so a test that runs this checkout's
``install.sh`` into its temp ``HOME`` passes :data:`FORCE`: ``("--force",)``
in a linked worktree, nothing in a main checkout (where the default path
is the one tested). Only for temp homes: the refusal itself is tested in
tests/test_install.py with a throwaway clone and worktree.
"""
import os
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def linked_worktree(path):
    """Whether ``path`` is a linked git worktree (``git worktree add``):
    its git dir is not the common one."""
    if not os.path.isfile(os.path.join(path, ".git")):
        return False
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    p = subprocess.run(["git", "rev-parse", "--git-dir", "--git-common-dir"],
                       cwd=path, env=env, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=60)
    dirs = p.stdout.splitlines()
    if p.returncode != 0 or len(dirs) != 2:
        return True
    gd, gcd = (os.path.realpath(os.path.join(path, d)) for d in dirs)
    return gd != gcd


FORCE = ("--force",) if linked_worktree(ROOT) else ()
