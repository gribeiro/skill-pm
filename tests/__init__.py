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

# A board server a test starts (pm serve --ensure's detached one, or a
# foreground child) ends by itself an hour after it started, even when the
# test was killed before its cleanup ran; it also ends once its home
# folder is gone (pmtool/serve_lifeline.py). Nothing sets this outside the
# tests, so the user's board never has a deadline.
os.environ.setdefault("PM_SERVE_MAX_S", "3600")

# The test process: a helper it starts, directly or through pm, ends by
# itself once this pid is gone (a SIGKILL runs no cleanup). Board servers
# check it on each tick (pmtool/serve_lifeline.py), the fake agents'
# hang modes too (tests/fake_assistant.py). Set here and by
# scripts/run_tests.py, always to this process: a nested test run is the
# owner of its own helpers.
os.environ["PM_TEST_PID"] = str(os.getpid())

# The suite reads pm as the user at a terminal does, whoever runs it: an
# agent running scripts/check.sh (the PM's pm merge, a worker's pm test)
# has agent markers that make pm quote others' words in its text
# (pmtool/ref_fence.py). A test that reads pm as an agent sets them
# itself (tests/test_agent_text_quoted.py, tests/test_status_line_fence.py).
for _name in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PID",
              "PM_AGENT", "ANTIGRAVITY_AGENT", "ANTIGRAVITY_CONVERSATION_ID",
              "CODEX_THREAD_ID", "PM_WORKER_TASK", "PM_WORKER_RUN",
              "PM_REQUEST", "PM_ROADMAP", "PM_INSIGHTS", "PM_SQUAD",
              "PM_PARENT_SESSION", "PM_HOSTS", "AI_AGENT"):
    os.environ.pop(_name, None)
