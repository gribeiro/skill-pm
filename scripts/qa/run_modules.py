#!/usr/bin/env python3
"""Run tests/qa modules one at a time and summarise each.

    python3 scripts/qa/run_modules.py [--browser] [-k NAME ...] OUTDIR test_a.py [...]

``--browser`` sets PM_BROWSER_TESTS=1 for the modules (the Chrome tests).
``-k NAME`` (repeatable) is passed to unittest: only matching tests run.
Agent markers (CLAUDECODE, PM_AGENT, PM_SQUAD) and the session's PM_DB
and PM_HOME are dropped from the child.

Each module runs as ``python3 -m unittest discover -s <root>/tests/qa -t
<root> -p <module> -v`` with cwd = this checkout's root (so imports resolve
here, not to another checkout), its output kept in ``OUTDIR/<module>.log``.
A line per module (ran / failures / errors / skipped / expected failures /
unexpected successes / seconds) is appended to ``OUTDIR/summary.txt`` as it
finishes. The modules set their own temp PM_DB / PM_HOME / HOME.
"""

import os
import re
import subprocess
import sys
import time

import proc_guard

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))


def counts(text):
    ran = re.search(r"^Ran (\d+) tests? in", text, re.M)
    out = {"ran": int(ran.group(1)) if ran else -1}
    tail = re.search(r"^(OK|FAILED)(?: \((.*)\))?\s*$", text, re.M)
    out["result"] = tail.group(1) if tail else "NO RESULT"
    for k in ("failures", "errors", "skipped", "expected failures",
              "unexpected successes"):
        # anchored: "failures=" must not match inside "expected failures="
        m = re.search(r"(?:^|, )%s=(\d+)" % k, tail.group(2) or "") if tail else None
        out[k] = int(m.group(1)) if m else 0
    return out


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    env = dict(os.environ)
    only = []
    while argv and argv[0] in ("--browser", "-k"):
        if argv[0] == "--browser":
            # the Chrome tests too (they skip unless PM_BROWSER_TESTS=1)
            env["PM_BROWSER_TESTS"] = "1"
            argv = argv[1:]
        else:
            only += ["-k", argv[1]]
            argv = argv[2:]
    # Agent markers, and the session's own PM_DB / PM_HOME / PM_SQUAD (an
    # agent session may carry the real PM_DB): the modules set their own.
    for k in ("CLAUDECODE", "PM_AGENT", "PM_SQUAD", "PM_DB", "PM_HOME"):
        env.pop(k, None)
    outdir, mods = os.path.abspath(argv[0]), argv[1:]
    os.makedirs(outdir, exist_ok=True)
    summary = os.path.join(outdir, "summary.txt")
    for mod in mods:
        t0 = time.monotonic()
        log = os.path.join(outdir, mod + ".log")
        argv = [sys.executable, "-m", "unittest", "discover", "-s",
                os.path.join(ROOT, "tests", "qa"), "-t", ROOT, "-p", mod,
                "-v"] + only
        with open(log, "w") as f, proc_guard.popen(
                argv, cwd=ROOT, env=env, stdout=f, stderr=subprocess.STDOUT) as p:
            p.wait()
        with open(log) as f:
            c = counts(f.read())
        line = ("%s rc=%d %s ran=%d failures=%d errors=%d skipped=%d "
                "expected_failures=%d unexpected_successes=%d secs=%d" % (
                    mod, p.returncode, c["result"], c["ran"], c["failures"],
                    c["errors"], c["skipped"], c["expected failures"],
                    c["unexpected successes"], time.monotonic() - t0))
        with open(summary, "a") as f:
            f.write(line + "\n")
        print(line, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
