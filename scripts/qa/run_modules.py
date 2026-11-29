#!/usr/bin/env python3
"""Run tests/qa modules one at a time and summarise each.

    python3 scripts/qa/run_modules.py [--browser] OUTDIR test_a.py [...]

``--browser`` sets PM_BROWSER_TESTS=1 for the modules (the Chrome tests).
Agent markers (CLAUDECODE, PM_AGENT) are dropped from the child.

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
    if argv[0] == "--browser":
        # the Chrome tests too (they skip unless PM_BROWSER_TESTS=1)
        env["PM_BROWSER_TESTS"] = "1"
        argv = argv[1:]
    for k in ("CLAUDECODE", "PM_AGENT"):
        env.pop(k, None)
    outdir, mods = os.path.abspath(argv[0]), argv[1:]
    os.makedirs(outdir, exist_ok=True)
    summary = os.path.join(outdir, "summary.txt")
    for mod in mods:
        t0 = time.time()
        log = os.path.join(outdir, mod + ".log")
        with open(log, "w") as f:
            p = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s",
                 os.path.join(ROOT, "tests", "qa"), "-t", ROOT, "-p", mod,
                 "-v"], cwd=ROOT, env=env, stdout=f, stderr=subprocess.STDOUT)
        with open(log) as f:
            c = counts(f.read())
        line = ("%s rc=%d %s ran=%d failures=%d errors=%d skipped=%d "
                "expected_failures=%d unexpected_successes=%d secs=%d" % (
                    mod, p.returncode, c["result"], c["ran"], c["failures"],
                    c["errors"], c["skipped"], c["expected failures"],
                    c["unexpected successes"], time.time() - t0))
        with open(summary, "a") as f:
            f.write(line + "\n")
        print(line, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
