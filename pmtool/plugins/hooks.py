"""Event and before hooks: dispatch committed events, ask before-hooks
(design section 7.2).

Post-commit event hooks
    ``db._log`` runs inside the caller's transaction, so it is too early to
    tell plugins. An observer (``db._on_log``, set by
    :func:`install_observer` only while an event hook is mounted) calls
    :func:`note_event` with each new event id; that only appends to a
    **thread-local** list. At a flush point (end of ``cli.main``, end of a
    board request) :func:`flush_events` takes the list, re-reads the rows by
    id on a fresh connection and dispatches what it finds, in id order, to
    the matching hooks in plugin mount order then registration order.
    Rolled-back inserts are simply not found.

Before hooks
    :func:`before` runs the ``before_merge`` / ``before_run_start`` hooks in
    the same order. The first :class:`~pmtool.plugins.Veto` (returned or
    raised) stops the chain and is returned, with ``.plugin`` set. A hook
    that raises or times out is logged and counts as allow, unless it was
    registered with ``on_error="deny"`` (then it vetoes with "plugin NAME
    failed: ...").

Every hook call goes through ``Kernel.guard`` with the hook's timeout, so a
crashing or hanging hook is logged to ``<pm home>/plugins/plugins.log`` and
kept as the plugin's ``error`` (written to ``status.json``), never raised.
Hook failures are also logged as ``plugin_error`` events while
:data:`PLUGIN_ERROR_EVENTS` is on (the default; the feed's sentence is in
``static/plugin-events.js``).

The core never calls this module directly; it goes through the
never-raising wrappers in :mod:`pmtool.plugins.boot`. Standard library only.
"""

import copy
import json
import threading
import time

from pmtool.plugins import Veto

MAX_IDS = 1000          # ids kept per thread between flushes
FLUSH_BUDGET = 15.0     # seconds of hook time per flush
SQL_CHUNK = 500         # ids per SELECT (sqlite's variable limit is 999)

# Switch for logging hook failures as ``plugin_error`` events (the board's
# sentence for them is in ``static/plugin-events.js``; open question 12).
PLUGIN_ERROR_EVENTS = True

POINTS = ("before_merge", "before_run_start")

_local = threading.local()


# ---------------------------------------------------------------- observer

def _state():
    if not hasattr(_local, "ids"):
        _local.ids = []
        _local.dropped = 0
        _local.flushing = False
    return _local


def note_event(event_id, kind=None):
    """Remember a just-inserted (not yet committed) event id for this
    thread's next flush. ``kind``, when the observer passes it, is checked
    at flush time (sqlite may reuse the id of a rolled-back insert). Events
    logged while this thread is flushing are not noted (no feedback loops).
    """
    st = _state()
    if st.flushing or event_id is None:
        return
    st.ids.append((int(event_id), kind))
    if len(st.ids) > MAX_IDS:
        extra = len(st.ids) - MAX_IDS
        del st.ids[:extra]
        st.dropped += extra


def pending():
    """This thread's noted ids, oldest first (for tests and doctor)."""
    return [i for i, _ in _state().ids]


def discard():
    """Forget this thread's noted ids. Returns how many there were."""
    st = _state()
    n = len(st.ids)
    st.ids, st.dropped = [], 0
    return n


def install_observer(kernel):
    """Point ``db._on_log`` at :func:`boot.note_event` while ``kernel`` has
    an event hook mounted, else clear it (pm without event hooks pays
    nothing). Harmless before ``db.py`` reads ``_on_log``."""
    from pmtool import db
    from pmtool.plugins import boot
    want = kernel is not None and bool(kernel.registrations("event"))
    db._on_log = boot.note_event if want else None
    return want


def remove_observer():
    from pmtool import db
    db._on_log = None


# ---------------------------------------------------------------- calling

def _call(func, hctx, payload):
    """Run a hook in the guard's thread; a raised Veto is returned (so the
    guard doesn't count it as a failure) and the lazy connection is closed
    in the thread that opened it."""
    try:
        return func(hctx, payload)
    except Veto as v:
        return v
    finally:
        hctx.close()


def _hook_context(kernel, reg, context, project, repo):
    from pmtool.plugins.api import HookContext
    p = kernel.plugins.get(reg.plugin)
    return HookContext(p.api if p is not None else None, context,
                       project=project, repo=repo)


def plugin_error_events():
    """True when hook failures are also logged as ``plugin_error`` events."""
    return bool(PLUGIN_ERROR_EVENTS)


def record_failure(kernel, plugin, point, exc, project=None, event_id=None):
    """Bookkeeping after a failed hook call (the guard already logged it
    and set the plugin's ``error``): a ``plugin_error`` event when
    :func:`plugin_error_events` is on and a project is known. Never
    raises."""
    if not plugin_error_events() or not project:
        return None
    try:
        from pmtool import db
        conn = db.connect()
        try:
            return db.log_event(conn, project, "plugin_error", None, {
                "plugin": plugin, "point": point,
                "error": "%s: %s" % (type(exc).__name__, exc),
                "event_id": event_id})
        finally:
            conn.close()
    except Exception as e:
        kernel.log("plugin_error event for %s not logged: %s: %s"
                   % (plugin, type(e).__name__, e))
        return None


# ---------------------------------------------------------------- events

def _read_events(conn, ids):
    rows = []
    for i in range(0, len(ids), SQL_CHUNK):
        chunk = ids[i:i + SQL_CHUNK]
        rows.extend(conn.execute(
            "SELECT * FROM events WHERE id IN (%s)"
            % ", ".join("?" * len(chunk)), chunk).fetchall())
    out = []
    for r in sorted(rows, key=lambda r: r["id"]):
        d = dict(r)
        try:
            d["data"] = json.loads(d["data"]) if d["data"] else {}
        except ValueError:
            d["data"] = {"raw": d["data"]}
        out.append(d)
    return out


def flush_events(context="cli", kernel=None, repo=None, budget=None):
    """Dispatch this thread's noted, committed events to the matching
    event hooks of ``kernel`` (default: the current one). Returns
    ``{"events", "calls", "failures", "skipped"}``. Hook failures are
    logged, never raised."""
    from pmtool.plugins import kernel as kernel_mod
    st = _state()
    noted, dropped = st.ids, st.dropped
    st.ids, st.dropped = [], 0
    out = {"events": 0, "calls": 0, "failures": 0, "skipped": 0}
    k = kernel if kernel is not None else kernel_mod.peek()
    if not noted or k is None or not k.registrations("event"):
        return out
    if dropped:
        k.log("flush: %d older event ids dropped (over %d per flush)"
              % (dropped, MAX_IDS))
    kinds = {}  # id -> kinds the observer saw for it (None = unknown)
    for eid, kind in noted:
        kinds.setdefault(eid, set()).add(kind)
    from pmtool import db
    st.flushing = True
    try:
        conn = db.connect()
        try:
            events = _read_events(conn, sorted(kinds))
        finally:
            conn.close()
        budget = FLUSH_BUDGET if budget is None else budget
        deadline = time.monotonic() + budget
        for ev in events:
            want = kinds[ev["id"]]
            if None not in want and ev["kind"] not in want:
                continue  # id reused after a rollback; not our event
            out["events"] += 1
            for reg in k.event_hooks(ev["kind"]):
                left = deadline - time.monotonic()
                if left <= 0:
                    out["skipped"] += 1
                    continue
                point = "event %s" % ev["kind"]
                hctx = _hook_context(k, reg, context, ev["project"], repo)
                ok, value = k.guard(reg.plugin, point, _call, reg.func, hctx,
                                    copy.deepcopy(ev),
                                    timeout=min(reg.timeout, left),
                                    on_timeout=hctx.cancel)
                out["calls"] += 1
                if not ok:
                    out["failures"] += 1
                    record_failure(k, reg.plugin, point, value,
                                   project=ev["project"], event_id=ev["id"])
        if out["skipped"]:
            k.log("flush: %d hook calls skipped, over the %gs budget"
                  % (out["skipped"], budget))
    finally:
        st.flushing = False
        if out["failures"]:
            k._write_status()
    return out


# ---------------------------------------------------------------- before

def before(point, req, context="cli", kernel=None, repo=None):
    """Ask the ``point`` hooks (``"before_merge"``/``"before_run_start"``)
    about ``req`` (the dict of design 7.2). Returns None (allowed) or the
    first :class:`Veto`, with ``.plugin`` set to the refusing plugin."""
    from pmtool.plugins import kernel as kernel_mod
    if point not in POINTS:
        raise ValueError("unknown before-hook point %r" % (point,))
    k = kernel if kernel is not None else kernel_mod.peek()
    if k is None:
        return None
    project = req.get("project") if isinstance(req, dict) else None
    failed = False
    try:
        for reg in k.before_hooks(point):
            hctx = _hook_context(k, reg, context, project, repo)
            ok, value = k.guard(reg.plugin, point, _call, reg.func, hctx,
                                copy.deepcopy(req), timeout=reg.timeout,
                                on_timeout=hctx.cancel)
            veto = None
            if ok:
                if isinstance(value, Veto):
                    veto = value
                elif value is not None:
                    k.log("plugin %s %s hook returned %r; treated as allow "
                          "(return None or Veto)" % (reg.plugin, point,
                                                     type(value).__name__))
            else:
                failed = True
                record_failure(k, reg.plugin, point, value, project=project)
                if reg.on_error == "deny":
                    veto = Veto("plugin %s failed: %s: %s"
                                % (reg.plugin, type(value).__name__, value))
            if veto is not None:
                veto.plugin = reg.plugin
                k.log("plugin %s refused %s: %s" % (reg.plugin, point,
                                                    veto.reason))
                return veto
        return None
    finally:
        if failed:
            k._write_status()


VERBS = {"merge": "merge", "integrate": "integrate", "run_start": "run start"}


def refusal(veto, kind="merge"):
    """The user-facing message for a veto: ``"merge refused by plugin
    NAME: reason"``; ``kind`` is ``merge``, ``integrate`` or
    ``run_start``."""
    msg = "%s refused by plugin %s" % (VERBS.get(kind, kind),
                                       getattr(veto, "plugin", "?"))
    reason = getattr(veto, "reason", "")
    return msg + (": " + reason if reason else "")
