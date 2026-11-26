"""Restart the board server after a merge changed its code.

``pm merge`` (one task or a batch) and ``pm squad integrate`` update the
files in the main checkout, but a detached ``pm serve --ensure`` server
keeps running the Python it started with. After a successful merge into
the base, :func:`after_merge` runs the same check as ``pm serve --ensure``
on the server recorded for this DB (``<state dir>/serve.json``, see
:mod:`pmtool.server`): when its ``build`` differs from the code on disk, it
is stopped and started again on the same port. Open board pages notice the
new build and reload themselves (``static/stale.js``).

* No recorded, answering server for this DB: nothing happens (a server is
  never started here). Tests run on a temp ``PM_DB``, whose state dir has
  no ``serve.json``, so this is a no-op there unless a test starts one.
* The server serves the ``pmtool`` package it was started from
  (``server.BIN_PM``), the same one this CLI runs. A merge in a project
  whose checkout isn't that package leaves the fingerprint unchanged, so
  the check says "current" and nothing restarts.
* It never fails or undoes the merge: an error becomes a warning.
* ``--no-serve`` skips it.
"""

import os

from pmtool import db, server


def refresh():
    """``{restarted, url, reason}`` for the recorded board server of this
    DB, restarting it when it runs other code than the files on disk, or
    None when no such server is running. Raises ``cli.PMError`` (or
    ``OSError``) when a stale server can't be restarted."""
    state = server.running_server()
    if state is None:
        return None
    dbfile = os.path.abspath(str(db.db_path()))
    if not server._same_db(state.get("db"), dbfile):
        return None  # another DB's board: not ours to restart
    new, _reused, reason = server._reuse_or_restart(state, dbfile)
    return {"restarted": reason is not None, "url": new["url"],
            "reason": reason}


def after_merge(args, data, lines):
    """Set ``data["board"]`` after a merge into the base, appending a text
    line when the server restarted and a warning when it couldn't be."""
    if getattr(args, "no_serve", False):
        data["board"] = None
        return
    try:
        board = refresh()
    except Exception as e:  # never fail a merge that already happened
        state = server.read_state() or {}
        msg = ("the board server could not be restarted after the merge "
               "(%s); run `pm serve --ensure`" % (" ".join(str(e).split())
                                                   or type(e).__name__))
        data["board"] = {"restarted": False, "url": state.get("url"),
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
