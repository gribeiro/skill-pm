"""Processes for the state file races (tests/test_state_file.py,
knowledge base ``file-state-tmp-rename-race``).

Each function runs in a child process started with the ``spawn`` context
(so it imports this module by name) under a temp ``PM_HOME``, never the
real one. ``kind`` names the state file: ``squad`` (squad_runtime's
state), ``wrap`` (worker_wrap's exit file, read as squad_runtime reads it),
``serve`` (the board server's serve.json) and ``request`` (the request
assistant's state). Results go to a JSON file per process.
"""

import importlib.util
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BARRIER_TIMEOUT = 120  # seconds: a stuck racer fails the test, not hangs it
KINDS = ("squad", "wrap", "serve", "request")


def _wrap_module():
    spec = importlib.util.spec_from_file_location(
        "worker_wrap_for_race", os.path.join(ROOT, "pmtool", "worker_wrap.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def path_of(kind, home):
    """The state file ``kind`` writes under ``home``."""
    if kind == "squad":
        return os.path.join(home, "squads", "race", "lead.json")
    if kind == "wrap":
        return os.path.join(home, "runs", "exit.json")
    if kind == "serve":
        return os.path.join(home, "serve.json")
    return os.path.join(home, "requests", "race", "1.json")


def accessors(kind, home):
    """``(write(data), read() -> dict)`` for ``kind``, as pm uses them."""
    os.environ["PM_HOME"] = home
    path = path_of(kind, home)
    if kind == "squad":
        from pmtool import squad_runtime as sr
        return (lambda d: sr.write_state("race", "lead", d),
                lambda: sr.read_state("race", "lead"))
    if kind == "wrap":
        from pmtool import squad_runtime as sr
        wrap = _wrap_module()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        return (lambda d: wrap._write(path, d), lambda: sr.read_json(path))
    if kind == "serve":
        from pmtool import server
        return server._write_state, lambda: server.read_state() or {}
    from pmtool import assistant
    return (lambda d: assistant.write_state("race", 1, d),
            lambda: assistant.read_state("race", 1))


def writer(kind, n, home, rounds, barrier, out):
    """Write the state ``rounds`` times; record every error."""
    write, _ = accessors(kind, home)
    errors = []
    barrier.wait(BARRIER_TIMEOUT)
    for i in range(rounds):
        try:
            write({"writer": n, "round": i, "pad": "x" * 2048})
        except Exception as e:  # noqa: BLE001 - the test reports them
            errors.append("%s: %s" % (type(e).__name__, e))
    with open(out, "w") as f:
        json.dump({"errors": errors[:5], "n_errors": len(errors)}, f)


def reader(kind, n, home, rounds, barrier, out):
    """Read the state ``rounds`` times; count reads that saw no state once
    the file existed (a torn or missing read)."""
    _, read = accessors(kind, home)
    empty, errors = 0, []
    barrier.wait(BARRIER_TIMEOUT)
    for _ in range(rounds):
        try:
            if not read():
                empty += 1
        except Exception as e:  # noqa: BLE001
            errors.append("%s: %s" % (type(e).__name__, e))
    with open(out, "w") as f:
        json.dump({"errors": errors[:5], "n_errors": len(errors),
                   "empty": empty}, f)


def spawner(n, home, dbfile, rounds, barrier, out):
    """Call ``assistant._spawn`` ``rounds`` times on request 1 of project
    ``race``, with a runner that isn't on PATH (``PM_CLAUDE_BIN``): each
    call adds one finished run to the state, nothing is started."""
    os.environ.update(PM_HOME=home, PM_DB=dbfile,
                      PM_CLAUDE_BIN="pm-no-such-runner-for-tests")
    from pmtool import assistant, db
    conn = db.connect()
    errors = []
    barrier.wait(BARRIER_TIMEOUT)
    for i in range(rounds):
        try:
            assistant._spawn(conn, "race", 1, "start", "p",
                             "s-%d-%d" % (n, i), False, None, dbfile)
        except Exception as e:  # noqa: BLE001
            errors.append("%s: %s" % (type(e).__name__, e))
    conn.close()
    with open(out, "w") as f:
        json.dump({"errors": errors[:5], "n_errors": len(errors)}, f)
