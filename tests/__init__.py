"""Session-wide guard: no test reaches a default pm home.

``scripts/run_tests.py`` (and ``scripts/check.sh``) give every test
process a temp ``PM_DB`` and ``PM_HOME``. A module run by hand
(``python3 -m unittest tests.test_x``) gets neither, so the first test
that opened the store would use the user's real database. Importing this
package (unittest imports it before any ``tests.*`` module) sets, when
either variable is unset, a temp ``HOME`` with ``PM_HOME`` and ``PM_DB``
inside it, removed when the process exits. Git keeps the user's global
settings (``GIT_CONFIG_GLOBAL``) so commits in test repositories still
have an identity.
"""

import os


def _isolate():
    if os.environ.get("PM_DB") and os.environ.get("PM_HOME"):
        return None
    import atexit
    import shutil
    import tempfile
    real_home = os.path.expanduser("~")
    tmp = tempfile.mkdtemp(prefix="pm-tests-home-")
    atexit.register(shutil.rmtree, tmp, True)
    gitconfig = os.path.join(real_home, ".gitconfig")
    if "GIT_CONFIG_GLOBAL" not in os.environ and os.path.isfile(gitconfig):
        os.environ["GIT_CONFIG_GLOBAL"] = gitconfig
    os.environ["HOME"] = tmp
    os.environ["PM_HOME"] = os.path.join(tmp, "pm-home")
    os.environ["PM_DB"] = os.path.join(tmp, "pm-home", "pm.db")
    return tmp


ISOLATED_HOME = _isolate()

# No test starts the Insights analyst by closing a sprint: with
# insights.auto on (its default) pm sprint close would spawn `claude`
# (pmtool.insights_run.after_close). tests/test_insights_run.py turns it
# back on, with a fake analyst.
os.environ.setdefault("PM_INSIGHTS_AUTO", "0")
