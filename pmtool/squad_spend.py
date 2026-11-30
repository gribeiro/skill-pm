"""What a squad's lead has cost, for the board's polls: session totals of
each lead log, kept per process and read incrementally.

:func:`squad_runtime.session_totals` reads a whole stream-json log; a
squad's log grows to tens of megabytes, and the board polls
``/api/squads`` every few seconds. :func:`totals` keeps each log's
:class:`squad_runtime.SessionTotals` with the log's size, modification
time and inode, and the byte offset read so far:

- unchanged (same size, mtime and inode): nothing is read;
- grown (same inode, larger): only the bytes after the offset are read,
  up to the last complete line (a line the lead is still writing is read
  on the next call);
- anything else (as large or smaller with another mtime, another inode:
  rewritten or replaced): read again from the start.

:func:`lifetime` sums a squad's sessions (each launch starts a new
session and log; each resume appends to its session's log). Standard
library only.
"""

import os
import threading

from pmtool import squad_runtime

CHUNK = 1 << 20
_CACHE = {}             # path -> _Entry
_CACHE_MAX = 512
_LOCK = threading.Lock()
# Bytes and files read, for tests and measurements.
stats = {"reads": 0, "bytes": 0}


class _Entry:
    def __init__(self):
        self.key = None             # (size, mtime_ns, inode) last seen
        self.offset = 0             # bytes fed so far (a line boundary)
        self.acc = squad_runtime.SessionTotals()


def _feed(path, entry, start):
    """Feed ``path`` from byte ``start`` to its last complete line."""
    with open(path, "rb") as f:
        f.seek(start)
        pos, rest = start, b""
        stats["reads"] += 1
        while True:
            chunk = f.read(CHUNK)
            if not chunk:
                break
            stats["bytes"] += len(chunk)
            data = rest + chunk
            lines = data.split(b"\n")
            rest = lines.pop()
            for raw in lines:
                pos += len(raw) + 1
                entry.acc.feed(raw.decode("utf-8", "replace"), end=pos)
    entry.offset = pos


def _entry(path):
    """The cached entry for ``path``, brought up to date; None when the
    log can't be read."""
    try:
        s = os.stat(path)
    except OSError:
        return None
    key = (s.st_size, s.st_mtime_ns, s.st_ino)
    with _LOCK:
        entry = _CACHE.get(path)
        if entry is not None and entry.key == key:
            return entry
        start = 0
        if entry is not None and entry.key and entry.key[2] == s.st_ino \
                and s.st_size >= entry.offset and \
                s.st_size > entry.key[0]:
            start = entry.offset
        else:
            entry = _Entry()
        try:
            _feed(path, entry, start)
        except OSError:
            return None
        entry.key = key
        if path not in _CACHE and len(_CACHE) >= _CACHE_MAX:
            _CACHE.clear()
        _CACHE[path] = entry
        return entry


def totals(path):
    """:func:`squad_runtime.session_totals` of ``path`` (the same dict),
    read only as far as it grew since the last call; None when the log
    doesn't exist."""
    entry = _entry(path) if path else None
    return entry.acc.totals() if entry is not None else None


def cost_since(path, offset):
    """What the session of log ``path`` cost after byte ``offset`` (a
    run's start): None when unknown."""
    entry = _entry(path) if path else None
    if entry is None or entry.acc.cost() is None:
        return None
    return round(entry.acc.cost() - entry.acc.cost_before(offset or 0), 6)


def clear():
    with _LOCK:
        _CACHE.clear()


def lifetime(sessions, exits, runs, current=None, budget=None):
    """A squad's ``spend``: its sessions summed.

    ``sessions``: each lead log of the squad, oldest first (``[path]``);
    ``exits``: ``{path: totals}`` from the squad's exit events, used for a
    log that is gone; ``runs``: launches plus resumes; ``current``:
    ``(path, offset)`` of a run still going (its cost so far:
    ``run_cost_usd``); ``budget``: the stored cap of a run. None when the
    squad never ran. Each log's figures are its session's totals so far:
    a run still going counts up to its last ``result`` line (each segment
    of a run writes one with the session's cost so far)."""
    if not sessions and not runs:
        return None
    cost = None
    turns = denials = 0
    denied = []
    for path in sessions:
        t = totals(path) or exits.get(path)
        if not t:
            continue
        if t.get("cost_usd") is not None:
            cost = round((cost or 0) + t["cost_usd"], 6)
        turns += t.get("turns") or 0
        denials += t.get("denials") or 0
        for d in t.get("denied") or ():
            if d not in denied:
                denied.append(d)
    run_cost = cost_since(*current) if current else None
    return {"cost_usd": cost, "runs": runs, "sessions": len(sessions),
            "turns": turns, "denials": denials,
            "denied": denied[:squad_runtime.DENIED_CAP],
            "run_cost_usd": run_cost, "budget": budget}
