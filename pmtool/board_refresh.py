"""Restart the board server after a merge changed its code.

``pm merge`` (one task or a batch) and ``pm squad integrate`` update the
files in the main checkout, but a detached ``pm serve --ensure`` server
keeps running the Python it started with. After a successful merge into
the base, :func:`after_merge` runs the same check as ``pm serve --ensure``
on the server recorded for this DB (``<state dir>/serve.json``, see
:mod:`pmtool.server`): when its ``build`` differs from the code on disk, it
moves to the new code on the same port: a server that restarts itself
hands over (:mod:`pmtool.serve_handover`), an older one is stopped and
started again. Open board pages notice the new build and reload themselves
(``static/stale.js``).

The check runs in a fresh process (``pm serve --refresh``), never in the
``pm merge`` process: that one still runs the code from before the merge,
and importing modules the merge just changed into it mixes old and new
code. On 2026-11-28 the roadmap-store merge did exactly that: importing the
board server after the merge loaded the new ``routes/roadmap.py``, whose
new ``pmtool/roadmap.py`` read ``hosts.ROADMAP_ENV`` from the old
``pmtool.hosts`` already in memory, and ``pm merge`` ended with an
``AttributeError`` traceback and no restart. This module imports nothing
from ``pmtool`` at load time, so callers import it before they merge.

* No recorded, answering server for this DB: nothing happens (a server is
  never started here). Tests run on a temp ``PM_DB``, whose state dir has
  no ``serve.json``, so this is a no-op there unless a test starts one.
* The server serves the ``pmtool`` package it was started from
  (``server.BIN_PM``), the same one this CLI runs. A merge in a project
  whose checkout isn't that package leaves the fingerprint unchanged, so
  the check says "current" and nothing restarts.
* A failed check is tried once more; it never fails or undoes the merge:
  an error becomes a warning (``board.error``), never a traceback.
* ``--no-serve`` skips it.
"""

import json
import os
import subprocess
import sys

BIN_PM = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "bin", "pm")
TIMEOUT = 120  # seconds for one `pm serve --refresh`
TRIES = 2


def refresh():
    """``{restarted, url, reason}`` for the recorded board server of this
    DB, moving it to the code on disk when it runs other code, or None when
    no such server is running. Raises ``cli.PMError`` (or ``OSError``) when
    a stale server can't be restarted. Runs in this process: see
    :func:`refresh_fresh`."""
    from pmtool import db, server
    state = server.running_server()
    if state is None:
        return None
    dbfile = os.path.abspath(str(db.db_path()))
    if not server._same_db(state.get("db"), dbfile):
        return None  # another DB's board: not ours to restart
    new, _reused, reason = server._reuse_or_restart(state, dbfile)
    return {"restarted": reason is not None, "url": new["url"],
            "reason": reason}


def refresh_fresh():
    """:func:`refresh` in a new ``pm serve --refresh`` process, which loads
    the code now on disk; ``(board, None)`` or ``(None, error text)``."""
    try:
        proc = subprocess.run(
            [sys.executable, BIN_PM, "--json", "--no-plugins", "serve",
             "--refresh"], stdin=subprocess.DEVNULL, capture_output=True,
            text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return None, "`pm serve --refresh` did not finish within %ds" % TIMEOUT
    except OSError as e:
        return None, "could not run `pm serve --refresh`: %s" % e
    if proc.returncode == 0:
        try:
            return json.loads(proc.stdout)["board"], None
        except (ValueError, KeyError, TypeError):
            pass
    err = (proc.stderr or proc.stdout or "").strip().splitlines()
    err = [ln for ln in err if ln.strip()]
    text = err[-1] if err else "exit status %d" % proc.returncode
    if text.startswith("pm: error: "):
        text = text[len("pm: error: "):]
    return None, text


def after_merge(args, data, lines):
    """Set ``data["board"]`` after a merge into the base, appending a text
    line when the server restarted and a warning when it couldn't be."""
    if getattr(args, "no_serve", False):
        data["board"] = None
        return
    board = err = None
    try:
        for _ in range(TRIES):
            board, err = refresh_fresh()
            if err is None:
                break
    except Exception as e:  # never fail a merge that already happened
        err = " ".join(str(e).split()) or type(e).__name__
    if err is not None:
        msg = ("the board server could not be restarted after the merge "
               "(%s); run `pm serve --ensure`" % " ".join(err.split()))
        data["board"] = {"restarted": False, "url": _recorded_url(),
                         "reason": None, "error": msg}
        if isinstance(data.get("warnings"), list):
            data["warnings"].append(msg)
        lines.append("warning: " + msg)
        return
    data["board"] = board
    if board and board["restarted"]:
        lines.append("restarted the board server at %s (it ran the code "
                      "from before this merge); open pages reload by "
                      "themselves" % board["url"])


def _recorded_url():
    try:
        from pmtool import paths
        with open(os.path.join(paths.state_dir(), "serve.json")) as f:
            return (json.load(f) or {}).get("url")
    except Exception:
        return None
