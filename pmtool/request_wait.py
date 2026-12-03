"""``pm request wait``: block until something waits on the PM.

An agent session that waits on background workers isn't running: only a
worker finishing wakes it, so a board request could wait as long as the
longest worker. The PM starts this command in the background whenever it
waits (Claude Code: Bash with ``run_in_background``); the command exits as
soon as something waits on the PM (:func:`pmtool.needs_pm.check`), and its
exit wakes the session. ``--timeout 0`` checks once: the cheap check the
PM runs between its own steps.

Idle worker slots (``needs_pm.idle_slots``) wake it only after a grace
period and once per situation, per pool when models have slots of their
own (:func:`pmtool.idle_slots.wake_pools`, which :func:`_idle_gate`
applies): the line in ``pm status`` shows at once, but a
PM mid-step is not woken for it, and a wait started again right after is
not woken again for the same slots.

A launched worker that ended (``needs_pm.workers_ended``,
:mod:`pmtool.workers_ended`) wakes it once. Older wrappers do not record
that end, so each interval it stats (``os.stat``) the exit file of each
``pm worker`` state that said ``running`` at the last full check; one that
appeared forces a full check; a wait started again is not woken again for
a worker it already told of (:func:`_ended_gate`).

Exit codes: 0 something waits (``needs_pm`` in ``--json``, one line per
item in text); 1 nothing waited before the timeout (text: nothing with
``--timeout 0``, else one line); 3 it stopped because its parent session
is gone; 4 pm's code changed on disk and the wait could not follow it
(``result: "code_changed"``, :mod:`pmtool.request_wait_code`: a merge
changed pm while it waited; it checks once with the new code and, when
nothing waits, re-executes itself on it, so 4 means the new code does not
start or it can't re-execute: start it again); 2 an error, as for every
command.

Built to be left running and forgotten:

* It reads only, as ``pm status`` does: the writes it can make are the
  heartbeat ``pm`` records for a host session at the start (on pm's real
  database only), noticing an assistant run that ended, and, for the PM
  session, one row saying it waits, removed when it ends (the board's
  "the PM is waiting", :mod:`pmtool.pm_presence`). Between checks
  it holds no transaction open, and it asks SQLite's ``PRAGMA
  data_version`` (no table read) whether anyone committed since the last
  check; the full check runs only then, when an assistant run was live at
  the last one (its end writes nothing until someone notices it), and at
  least every :data:`FULL_EVERY` seconds.
* It ends by itself: at ``--timeout`` (default :data:`DEFAULT_TIMEOUT`),
  never later than :data:`MAX_LIFETIME` whatever ``--timeout`` says, and
  as soon as the session that started it is gone: its parent process
  changed (re-parented after the shell died), or one of the processes it
  watches ended: its parent, the parent's parent, the host's own process
  (``CLAUDE_PID`` in Claude Code) and ``--parent-pid``. It never looks for
  other copies of itself (no ``pgrep`` on its own command line): several
  can run at once, each ends on its own.

Standard library only.
"""

import os
import subprocess
import time

from pmtool import needs_pm
from pmtool.request_wait_code import CODE_CHANGED, UPDATED

DEFAULT_TIMEOUT = 1800     # seconds
MAX_LIFETIME = 3600        # seconds: the hard cap on any one wait
DEFAULT_INTERVAL = 20      # seconds between data_version checks
MIN_INTERVAL = 0.05
MAX_INTERVAL = 120         # seconds: never checks less often than this
FULL_EVERY = 300           # seconds: a full check at least this often
ANCESTORS = 2              # parent's parents watched, above the parent

WAITING, TIMEOUT, PARENT_GONE = 0, 1, 3
RESULTS = {WAITING: "waiting", TIMEOUT: "timeout", PARENT_GONE: "parent_gone",
           CODE_CHANGED: "code_changed"}


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (OSError, OverflowError, ValueError):
        return True  # exists but not ours, or can't tell: keep waiting
    return True


def _ppid_of(pid):
    try:
        out = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)],
                             capture_output=True, text=True, timeout=5)
        return int(out.stdout.strip() or 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def watched_pids(parent_pid=None, host_pid=None, ancestors=ANCESTORS):
    """The processes whose end ends the wait: the parent, up to
    ``ancestors`` of its own parents (asked once, at the start; never pid
    1), the host's pid and ``parent_pid``."""
    pids, p = [], os.getppid()
    for _ in range(ancestors + 1):
        if p <= 1 or p in pids:
            break
        pids.append(p)
        p = _ppid_of(p)
    for extra in (host_pid, parent_pid):
        if extra and extra > 1 and extra not in pids:
            pids.append(extra)
    return pids


class Watch:
    """Is the session that started the wait still there?"""

    def __init__(self, pids, ppid=None):
        self.pids = list(pids)
        self.ppid = os.getppid() if ppid is None else ppid

    def gone(self):
        if os.getppid() != self.ppid:
            return "the parent process %d ended" % self.ppid
        for pid in self.pids:
            if not _alive(pid):
                return "process %d ended" % pid
        return None


def _data_version(conn):
    try:
        return conn.execute("PRAGMA data_version").fetchone()[0]
    except Exception:
        return None


def _live_assistant(conn, project):
    return conn.execute("SELECT 1 FROM requests WHERE project = ? AND "
                        "status = 'working' LIMIT 1",
                        (project,)).fetchone() is not None


def _idle_gate(conn, project, n):
    """``(n, wake_entry, due_in)``: ``n`` with its counted ``idle_slots``
    left out unless the wait should return for them now
    (:func:`pmtool.idle_slots.wake`); ``wake_entry`` the entry to record
    as told when it does; ``due_in`` the seconds until it might."""
    items = n.get("idle_slots") or []
    counted = [i for i in items if i.get("counts") is not False]
    if not counted:
        return n, None, None
    from pmtool import idle_slots  # one entry per pool (model_slots)
    es, due_in = idle_slots.wake_pools(conn, project)
    if not es:
        return dict(n, count=n["count"] - len(counted), idle_slots=[
            i for i in items if i.get("counts") is False]), None, due_in
    return dict(n, count=n["count"] - len(counted) + len(es), idle_slots=[
        idle_slots.public(e) for e in es]), es, None


def _ended_gate(conn, project, n):
    """``(n, new)``: ``n`` without its ``workers_ended`` items when the PM
    was told of each already (:func:`pmtool.workers_ended.gate`); ``new``
    the keys it wasn't told of. Only reads."""
    if not n.get("workers_ended"):
        return n, []
    from pmtool import workers_ended
    return workers_ended.gate(conn, project, n)


def _settle_skill_runs(conn, project):
    """A saved job segment's exit stamp woke this check: settle what ended
    (pmtool/skill_runtime.py; reads only start nothing)."""
    try:
        if conn.execute(
                "SELECT 1 FROM skill_runs WHERE project = ? AND state IN"
                " ('starting', 'running', 'waiting', 'stopping') LIMIT 1",
                (project,)).fetchone() is None:
            return  # nothing open: no import, no work
        from pmtool import skill_runtime
        skill_runtime.reconcile(conn, project)
    except Exception:  # noqa: BLE001 - the board and CLI settle it too
        pass


def wait(conn, project, timeout=DEFAULT_TIMEOUT, interval=DEFAULT_INTERVAL,
         hint=None, watch=None, max_lifetime=MAX_LIFETIME,
         clock=time.monotonic, sleep=time.sleep, code_watch=None):
    """Check until something waits on the PM, the timeout passes, the
    watched session is gone or (``code_watch``: a
    :class:`pmtool.request_wait_code.CodeWatch`) pm's code on disk changed
    and the checkout is settled: ``{result, code, needs_pm,
    waited_seconds, checks, timeout, capped, why}``."""
    capped = timeout > max_lifetime
    timeout = max(0.0, min(float(timeout), float(max_lifetime)))
    interval = min(MAX_INTERVAL, max(MIN_INTERVAL, float(interval)))
    start = clock()
    checks, last_full, version, live = 0, None, None, False
    n, ended_all = {"count": 0}, []
    why = idle = idle_at = None
    exits = []  # exit files of the workers running at the last full check
    from pmtool import workers_ended
    while True:
        now = clock()
        v = _data_version(conn)
        full = last_full is None or v != version or live or v is None or \
            now - last_full >= FULL_EVERY or (idle_at is not None and
                                              now >= idle_at) or \
            workers_ended.appeared(exits)
        if code_watch is not None and (full or code_watch.due(now)):
            why = code_watch.changed(now)
            if why:  # checked with the new code by cmd_wait, not this one
                code = CODE_CHANGED
                break
        if full:
            try:
                n = needs_pm.check(conn, project, hint=hint)
                ended_all = n.get("workers_ended") or []
                n, _ = _ended_gate(conn, project, n)
                n, idle, due_in = _idle_gate(conn, project, n)
                _settle_skill_runs(conn, project)
                exits = workers_ended.watch_paths(project)
                idle_at = None if due_in is None else now + due_in
                live = _live_assistant(conn, project)
            except Exception:
                # Old code reading new modules mid-merge: wait for the
                # checkout to settle and check with the new code then.
                if code_watch is None or not code_watch.differs():
                    raise
                n = {"count": 0}
            checks += 1
            last_full, version = now, v
            if n["count"]:
                code = WAITING
                break
        if now - start >= timeout:
            code = TIMEOUT
            break
        why = watch.gone() if watch is not None else None
        if why:
            code = PARENT_GONE
            break
        step = interval
        if code_watch is not None and code_watch.pending():
            step = min(step, max(code_watch.settle_s, MIN_INTERVAL))
        sleep(min(step, max(0.0, timeout - (clock() - start))) or
              MIN_INTERVAL)
    out = {"result": RESULTS[code], "code": code,
           "waited_seconds": round(clock() - start, 1), "checks": checks,
           "timeout": timeout, "capped": capped, "why": why}
    if code == WAITING:
        if ended_all and not n.get("workers_ended"):
            # Woken for something else: the ended workers it told of
            # before are shown again (not counted: not why it woke).
            n = dict(n, workers_ended=[dict(i, counts=False)
                                       for i in ended_all])
        out["needs_pm"] = n
        if n.get("workers_ended"):  # told once: not again for the same run
            workers_ended.told(conn, project, ended_all)
        if idle is not None:  # told once: not again for the same slots
            from pmtool import idle_slots
            idle_slots.told_pools(conn, project, idle)
    return out


def fmt(out, project):
    """Text: one line per waiting item, oldest first; nothing for a
    ``--timeout 0`` check that found nothing."""
    if out["code"] == WAITING:
        n = out["needs_pm"]
        lines = []
        from pmtool import needs_ask, ref_fence
        # What others wrote is quoted for an agent reader
        # (needs_pm.TEXT_DECISIONS); the user reads it as written.
        user = ref_fence.for_user()
        qt = lambda s, cap=ref_fence.QUOTE_CAP: ref_fence.quote(  # noqa: E731
            s, cap=cap, user=user)
        for a in n.get("answers", []):
            lines.append(needs_ask.line(a, user=user))
        for r in n["requests"]:
            what = ("goal to plan as a sprint: %s" % qt(r["goal"])
                    if r.get("goal") else r["reason"])
            body = " ".join(r["body"].split()) if user else qt(r["body"], 300)
            lines.append("request #%d waiting %d min: %s\n    %s" % (
                r["id"], r["minutes"], what, body))
        for t in n["from_user"]:
            lines.append("task %s filed for the user, in no sprint: %s"
                         % (t["slug"], qt(t["title"])))
        for g in n["roadmap_to_plan"]:
            lines.append("roadmap goal #%s approved by the user, to plan: %s"
                         % ((g.get("id"), qt(g.get("title")))
                            if isinstance(g, dict) else ("?", qt(g))))
        from pmtool import roadmap_order_pm
        for o in n.get("roadmap_order", []):
            lines.append(roadmap_order_pm.text(o, user=user))
        for q in n.get("squads", []):
            lines.append("the lead of squad %s wrote %d message%s you haven't "
                         "read (#%d to #%d)" % (
                             q["squad"], q["unread"],
                             "" if q["unread"] == 1 else "s", q["first"],
                             q["last"]))
        from pmtool import idle_slots
        for e in n.get("idle_slots", []):
            lines.append(idle_slots.held_line(e, user=user) if e.get("hold")
                         else e["why"] if e.get("woke_for") == "stale_runs"
                         else idle_slots.facts(e))
        from pmtool import workers_ended
        for w in n.get("workers_ended", []):
            lines.append(workers_ended.line(w, user=user))
        for kind, items in needs_pm.other_kinds(n):
            for item in items:
                lines.append("%s: %s" % (needs_pm.kind_label(kind),
                                         needs_pm.item_quote(item, user)))
        todo = []
        if n.get("answers"):
            todo.append("read the user's answers (pm task answers) and act "
                        "on each")
        if n["requests"]:
            todo.append("reply or ack each request now (pm request "
                        "reply|ack ID)")
        if n["from_user"]:
            todo.append("plan each task into a sprint")
        if n["roadmap_to_plan"]:
            todo.append("ack each roadmap goal now (pm roadmap ack ID "
                        "--note \"when you'll plan it\")")
        if n.get("roadmap_order"):
            todo.append(roadmap_order_pm.TODO)
        if n.get("squads"):
            todo.append("read each squad's thread (pm squad thread NAME) "
                        "and answer its lead (pm squad say NAME \"...\")")
        todo.extend(idle_slots.todos([   # once, however many pools
            e for e in n.get("idle_slots", [])
            if not e.get("hold") and e.get("counts") is not False]))
        if any(w.get("counts") is not False
               for w in n.get("workers_ended", [])):
            todo.append(workers_ended.TODO)
        for kind, _ in needs_pm.other_kinds(n):
            todo.append("handle each %s" % needs_pm.kind_label(kind))
        todo = "; ".join(todo) or "handle each"
        lines.append("%s, then run pm request wait again."
                     % (todo[0].upper() + todo[1:]))
        return ref_fence.framed("\n".join(lines), user=user)
    if out["code"] == PARENT_GONE:
        return "stopped waiting: %s" % out["why"]
    if out["code"] == CODE_CHANGED:
        return "%s (%s)" % (UPDATED, out["why"])
    if not out["timeout"]:
        return ""
    return ("nothing waiting on the PM in %s after %ds%s" % (
        project, int(out["timeout"]),
        " (the most one wait lasts)" if out["capped"] else ""))


def cmd_wait(ctx, args):
    ctx.require_project()
    if args.timeout < 0:
        raise ValueError("--timeout must be 0 or more seconds")
    if args.interval <= 0:
        raise ValueError("--interval must be more than 0 seconds")
    from pmtool import hosts, request_wait_code
    watch = code_watch = None
    if args.timeout > 0:
        watch = Watch(watched_pids(args.parent_pid, hosts.detect()["pid"]))
        if args.parent_pid and not _alive(args.parent_pid):
            raise ValueError("--parent-pid %d names no process"
                             % args.parent_pid)
        code_watch = request_wait_code.CodeWatch()
    # The board's "the PM is waiting" (pmtool.pm_presence): a row while
    # this wait lives. Kept through a re-exec (follow's os.execv never
    # returns, so the finally doesn't run; same pid, the new code
    # rewrites it).
    from pmtool import pm_presence
    key = pm_presence.wait_started(ctx.conn, ctx.project, args.timeout) \
        if args.timeout > 0 else None
    try:
        return _wait_and_report(ctx, args, watch, code_watch)
    finally:  # not a wake-up when its session is gone: no heartbeat
        pm_presence.wait_ended(ctx.conn, ctx.project, key, touch=getattr(
            ctx, "exit_code", None) != PARENT_GONE)


def _wait_and_report(ctx, args, watch, code_watch):
    from pmtool import request_wait_code
    out = wait(ctx.conn, ctx.project, timeout=args.timeout,
               interval=args.interval, hint=ctx.repo, watch=watch,
               code_watch=code_watch)
    if out["code"] == CODE_CHANGED:
        # pm changed under this wait: its own check is the new code's.
        data, text, ctx.exit_code = request_wait_code.follow(ctx, args, out)
        return data, text
    if out["code"] != PARENT_GONE and \
            needs_pm.for_pm(ctx.conn, ctx.project) == "pm":
        needs_pm.pm_checked(ctx.conn, ctx.project,
                            out.get("needs_pm") or {"count": 0})
    ctx.exit_code = out["code"]
    n = request_wait_code.restarts()
    if n:  # this wait followed pm's code through n updates
        out = dict(out, restarts=n)
    return dict(out, project=ctx.project), fmt(out, ctx.project)


def add_parser(rsub, add_command):
    """``pm request wait``'s parser (called from request_cli.register)."""
    w = add_command(rsub, "wait", cmd_wait,
                    "wait until something waits on the PM (exit 0), the "
                    "timeout passes (1), the session is gone (3) or pm was "
                    "updated and the wait can't follow (4)")
    w.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT,
                   metavar="SECONDS",
                   help="give up after this long (default %d, at most %d; "
                        "0: check once)" % (DEFAULT_TIMEOUT, MAX_LIFETIME))
    w.add_argument("--interval", type=float, default=DEFAULT_INTERVAL,
                   metavar="SECONDS",
                   help="seconds between checks (default %d, at most %d)"
                        % (DEFAULT_INTERVAL, MAX_INTERVAL))
    w.add_argument("--parent-pid", dest="parent_pid", type=int, default=None,
                   metavar="PID",
                   help="also stop when this process ends (the parent "
                        "process and the host's own are watched anyway)")
    return w
