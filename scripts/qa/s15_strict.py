#!/usr/bin/env python3
"""Run the expected failures of tests/qa/test_cli_s15.py and
test_security_s15.py as plain tests (qa-s15-cli-security).

An ``expectedFailure`` also swallows an error in the test itself; this
runs each one with the marker off and prints, per test, whether it fails
on an assertion (the bug, as intended), errors (a broken test) or
passes (the bug is fixed: drop the marker). Exit 1 when one errors.

    python3 scripts/qa/s15_strict.py [test_cli_s15|test_security_s15 ...]
"""

import importlib
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
sys.path.insert(0, ROOT)


def xfails(mod):
    for name in dir(mod):
        cls = getattr(mod, name)
        if not (isinstance(cls, type) and issubclass(cls, unittest.TestCase)):
            continue
        for attr in sorted(dir(cls)):
            f = getattr(cls, attr)
            if attr.startswith("test") and getattr(
                    f, "__unittest_expecting_failure__", False):
                yield cls, attr, f


def main(argv):
    mods = argv or ["test_cli_s15", "test_security_s15"]
    broken = 0
    for m in mods:
        mod = importlib.import_module("tests.qa." + m)
        if hasattr(mod, "setUpModule"):
            mod.setUpModule()
        try:
            for cls, attr, f in xfails(mod):
                f.__unittest_expecting_failure__ = False
                suite = unittest.TestSuite([cls(attr)])
                res = unittest.TestResult()
                suite.run(res)
                f.__unittest_expecting_failure__ = True
                bug = (f.__doc__ or "").rsplit("[bug ", 1)[-1].rstrip("]")
                if res.errors:
                    broken += 1
                    what = "ERROR " + res.errors[0][1].strip().splitlines()[-1]
                elif res.failures:
                    what = "fails (bug %s)" % bug
                else:
                    what = "PASSES: bug %s fixed?" % bug
                print("%s.%s.%s: %s" % (m, cls.__name__, attr, what[:200]),
                      flush=True)
        finally:
            if hasattr(mod, "tearDownModule"):
                mod.tearDownModule()
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
