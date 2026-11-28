"""Processes for the request state file race (tests/test_fixes_s14.py,
qa-bug-request-state-tmp-file-race).

Each function runs in a child process started with the ``spawn`` context
(so it imports this module by name) under a temp ``PM_HOME``, never the
real one. Results go to a JSON file per process, read by the parent.
"""

import json
import os

PROJECT = "race"
RID = 1
BARRIER_TIMEOUT = 120  # seconds: a stuck racer fails the test, not hangs it


def writer(n, home, rounds, barrier, out):
    """Write the state ``rounds`` times, as ``pm request show`` and the
    runner do; record every error."""
    os.environ["PM_HOME"] = home
    from pmtool import assistant
    errors = []
    barrier.wait(BARRIER_TIMEOUT)
    for i in range(rounds):
        try:
            assistant.write_state(PROJECT, RID, {"writer": n, "round": i,
                                                 "runs": [{"pad": "x" * 512}]})
        except Exception as e:  # noqa: BLE001 - the test reports them
            errors.append("%s: %s" % (type(e).__name__, e))
    with open(out, "w") as f:
        json.dump({"errors": errors}, f)


def reader(n, home, rounds, barrier, out):
    """Read the state ``rounds`` times; count reads that saw no state once
    the file existed (a torn or missing read)."""
    os.environ["PM_HOME"] = home
    from pmtool import assistant
    empty, errors = 0, []
    barrier.wait(BARRIER_TIMEOUT)
    for _ in range(rounds):
        try:
            if assistant.read_state(PROJECT, RID) == {}:
                empty += 1
        except Exception as e:  # noqa: BLE001
            errors.append("%s: %s" % (type(e).__name__, e))
    with open(out, "w") as f:
        json.dump({"errors": errors, "empty": empty}, f)
