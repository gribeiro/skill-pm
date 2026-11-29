#!/usr/bin/env python3
"""Run one product test module (tests/test_*.py) with its Chrome classes on.

    python3 scripts/qa/run_product_browser.py MODULE [-k NAME ...]

e.g. ``python3 scripts/qa/run_product_browser.py test_insights_page -k
TestInsightsPageInChrome``. Sets PM_BROWSER_TESTS=1 (the product's Chrome
tests skip without it), PM_SECRETS=file and PM_INSIGHTS_AUTO=0, and drops
the agent markers and PM_DB / PM_HOME from the child, so a headless QA
session needs no env prefix and ``tests/__init__.py`` always gives the run
its own temp HOME, PM_HOME and PM_DB. Runs ``python3 -m unittest -v
tests.MODULE`` with cwd = this checkout's root. QA only runs product
tests, never edits them.
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main(argv):
    if not argv or argv[0].startswith("-"):
        print(__doc__)
        return 2
    mod = argv[0][:-3] if argv[0].endswith(".py") else argv[0]
    env = dict(os.environ)
    env["PM_BROWSER_TESTS"] = "1"
    env["PM_SECRETS"] = "file"
    env["PM_INSIGHTS_AUTO"] = "0"
    # PM_DB and PM_HOME dropped so tests/__init__.py always isolates (a
    # session may carry the real PM_DB); agent markers dropped too.
    for k in ("CLAUDECODE", "PM_AGENT", "PM_SQUAD", "PM_DB", "PM_HOME"):
        env.pop(k, None)
    cmd = [sys.executable, "-m", "unittest", "-v", "tests." + mod] + argv[1:]
    return subprocess.run(cmd, cwd=ROOT, env=env).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
