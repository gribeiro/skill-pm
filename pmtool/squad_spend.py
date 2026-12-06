"""What a squad's lead has cost, for the board's polls: session totals of
each lead log, kept per process and read incrementally.

:func:`squad_runtime.session_totals` reads a whole stream-json log; a
squad's log grows to tens of megabytes, and the board polls
its squads every few seconds. :func:`totals` keeps each log's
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

import bisect
import json
import os
import threading

from pmtool import run_usage, squad_runtime

CHUNK = 1 << 20
_CACHE = {}             # (path, codex) -> _Entry
_CACHE_MAX = 512
_LOCK = threading.Lock()
# Bytes and files read, for tests and measurements.
stats = {"reads": 0, "bytes": 0}


class _Entry:
    def __init__(self, codex):
        self.key = None             # (size, mtime_ns, inode) last seen
        self.offset = 0             # bytes fed so far (a line boundary)
        self.acc = _CodexTotals() if codex else squad_runtime.SessionTotals()


class _CodexTotals:
    """Cumulative token counts at complete turns, by byte offset."""

    def __init__(self):
        self.tally = run_usage.Tally()
        self.turns = 0
        self.marks = []

    def feed(self, line, end):
        if '"turn.completed"' not in line:
            return
        try:
            ev = json.loads(line)
        except ValueError:
            return
        if not isinstance(ev, dict) or ev.get("type") != "turn.completed":
            return
        self.turns += 1
        before = self.tally.turns
        self.tally.feed(ev)
        if self.tally.turns is not before:
            self.marks.append((end, self.tally.turns))

    def cost(self, price, start=0, end=None):
        if price is None:
            return None
        lo = bisect.bisect_left(self.marks, (start + 1,))
        hi = len(self.marks) if end is None else bisect.bisect_left(
            self.marks, (end + 1,))
        if hi <= lo:
            return None
        before = self.marks[lo - 1][1] if lo else {}
        after = self.marks[hi - 1][1]
        return run_usage.cost({k: after[k] - before.get(k, 0)
                               for k in run_usage.KEYS}, price)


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


def _entry(path, codex=False):
    """The cached entry for ``path``, brought up to date; None when the
    log can't be read."""
    try:
        s = os.stat(path)
    except OSError:
        return None
    key = (s.st_size, s.st_mtime_ns, s.st_ino)
    cache_key = path, codex
    with _LOCK:
        entry = _CACHE.get(cache_key)
        if entry is not None and entry.key == key:
            return entry
        start = 0
        if entry is not None and entry.key and entry.key[2] == s.st_ino \
                and s.st_size >= entry.offset and \
                s.st_size > entry.key[0]:
            start = entry.offset
        else:
            entry = _Entry(codex)
        try:
            _feed(path, entry, start)
        except OSError:
            return None
        entry.key = key
        if cache_key not in _CACHE and len(_CACHE) >= _CACHE_MAX:
            _CACHE.clear()
        _CACHE[cache_key] = entry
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


def _codex_spend(path, runs, offset, registry):
    entry = _entry(path, codex=True)
    if entry is None:
        return None, None
    # Old resume events may have no offset. When the corresponding state
    # record is gone too, price that part at the last known model.
    segments = {}
    for start, model in runs:
        start = max(segments, default=0) if start is None else start
        segments[start] = model
    starts = sorted(segments)
    costs, current = [], None
    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else None
        _, price = run_usage.find_price(None, segments[start], registry)
        costs.append(entry.acc.cost(price, start, end))
        if end is None and offset is not None:
            current = entry.acc.cost(price, offset)
    known = [c for c in costs if c is not None]
    return {"cost_usd": round(sum(known), 6) if known else None,
            "turns": entry.acc.turns}, current


def clear():
    with _LOCK:
        _CACHE.clear()


def lifetime(sessions, exits, runs, current=None, budget=None,
             codex=None, registry=()):
    """A squad's ``spend``: its sessions summed.

    ``sessions``: each lead log of the squad, oldest first (``[path]``);
    ``exits``: ``{path: totals}`` from the squad's exit events, used for a
    log that is gone; ``runs``: launches plus resumes; ``current``:
    ``(path, offset)`` of a run still going (its cost so far:
    ``run_cost_usd``); ``budget``: the stored cap of a run. None when the
    squad never ran. Each log's figures are its session's totals so far:
    a run still going counts up to its last ``result`` line (each segment
    of a run writes one with the session's cost so far).
    ``codex``: ``{path: [(offset, model)]}`` for Codex sessions, whose
    completed turns are priced from the preloaded ``registry``."""
    if not sessions and not runs:
        return None
    cost = None
    turns = denials = 0
    denied = []
    run_cost = None
    for path in sessions:
        offset = current[1] if current and path == current[0] else None
        if codex and path in codex:
            t, live_cost = _codex_spend(path, codex[path], offset, registry)
        else:
            t = totals(path)
            live_cost = cost_since(path, offset) if offset is not None else None
        if offset is not None:
            run_cost = live_cost
        t = t or exits.get(path)
        if not t:
            continue
        if t.get("cost_usd") is not None:
            cost = round((cost or 0) + t["cost_usd"], 6)
        turns += t.get("turns") or 0
        denials += t.get("denials") or 0
        for d in t.get("denied") or ():
            if d not in denied:
                denied.append(d)
    return {"cost_usd": cost, "runs": runs, "sessions": len(sessions),
            "turns": turns, "denials": denials,
            "denied": denied[:squad_runtime.DENIED_CAP],
            "run_cost_usd": run_cost, "budget": budget}
