"""Launch claims: one ``pm squad launch``/``resume`` or ``pm worker
launch`` at a time per squad or task, and one roadmap product owner run
per project (``pmtool.roadmap_run``).

A launch checks that nothing is running, spawns a process, then records
it (the squad's ``lead_pid``, the task's ``run_start``). A write lock
can't be held across the spawn, so two launches at once could both pass
the check and start two processes. Instead a launch writes a "starting"
claim in one :func:`db.write_tx` before it spawns anything: the claim is
written only if there is no fresh claim already and the caller's
``still_free`` check (run inside the same transaction: "no lead or run
was recorded since I looked") passes. The loser writes nothing, logs
nothing and gets a :class:`db.Conflict` naming the holder. The winner
releases the claim when it is done, whether it succeeded or failed.

A claim whose holder died between claiming and recording (killed, a
crash) would otherwise block the next launch: it is stale, and replaced,
once its process is gone (same host) or :data:`TTL_S` has passed.

:data:`TTL_S` is wall-clock time, and a machine sleep moves the wall clock
while every process is frozen (kb machine-sleep-jumps-the-wall-clock: 15
minutes of every 17 with the lid closed). A launch frozen between its
claim and its record would find its claim "stale" on wake and a second
launch could start a second lead. So a claim past :data:`TTL_S` still
counts while its holder is alive on this host and is the same process:
the claim records the holder's start time (``pstart``, from ``ps``,
:func:`pmtool.squad_runtime.ps_started`), and a pid alone could have been
reused. When that can't be told (another host, a claim without
``pstart``, the holder gone, or ``ps`` gives no answer) the TTL decides,
as it always did.

So a launch that hangs while its process stays alive keeps its claim
until that process ends. A refusal says who holds it and for how long
(:func:`held_info`, :func:`busy_text`, :func:`page_text`): the time it was
claimed, its age by the wall clock and, when it can be told, in awake
time (the claim records :func:`_awake`, a clock that stops while the
machine sleeps; it is compared only while the holder is the same live
process, so on the same boot). A claim held longer than :data:`LONG_S`
(no launch takes that long) by a live pm process on this host is stuck:
the refusal gives the exact command that stops that process, with its
command line as ``ps`` shows it, and ``pm recover`` lists it
(:func:`stuck_claims`, read only). Clearing the row by hand while that
process lives would let a second launch start beside it.

Storage: a row of ``prefs`` (scope ``project``, key ``launch.<kind>.<name>``,
no migration), written and deleted with plain SQL and no event: a claim
lives for the length of one launch. See docs/storage.md, "Making a claim
atomic".
"""

import contextlib
import json
import os
import re
import sys
import time

from pmtool import db

PREFIX = "launch."
TTL_S = 120  # a launch takes seconds; a claim older than this is stale
# ... unless its holder is the same live process (:func:`_holder_here`):
# seconds of difference allowed between two reads of its start time (on
# Linux ``ps`` computes it from the boot time and can differ by one).
START_SLACK_S = 2
# A claim held longer than this (awake time when it can be told, else
# wall clock) by its live holder: no launch takes that long, so the
# refusal says how to stop that process.
LONG_S = 300
KINDS = {"squad": "squad", "worker": "worker for task",
         "roadmap": "product owner run for project",
         "insights": "Insights analyst run for project",
         "insights-ask": "Insights analyst's answer for insight"}
_KEY_RE = re.compile(r"^[a-z0-9._-]{1,64}$")


def key(kind, name):
    """The prefs key of ``kind``'s (``squad``/``worker``) claim on
    ``name``; a name that doesn't fit a pref key is hashed."""
    import hashlib
    k = "%s%s.%s" % (PREFIX, kind, name)
    if _KEY_RE.match(k):
        return k
    return "%s%s.%s" % (PREFIX, kind,
                        hashlib.sha1(name.encode("utf-8")).hexdigest())


def _pid_alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except (PermissionError, ValueError, TypeError, OverflowError):
        return True  # exists (another user's) or unreadable: assume alive
    return True


_OWN_START = {}  # {pid: start time}: this process's, read once


def _own_start():
    """This process's start time (epoch seconds), or None when ``ps``
    gives no answer: the claim then has no ``pstart`` and only the TTL
    can free it, as before."""
    pid = os.getpid()
    if pid not in _OWN_START:
        from pmtool import squad_runtime
        state, t = squad_runtime.ps_started(pid)
        if state != "ok":
            return None
        _OWN_START[pid] = t
    return _OWN_START[pid]


def _holder_state(holder):
    """Whether ``holder``'s process is the one that claimed: ``same`` (on
    this host, alive, and its start time matches the claim's ``pstart``),
    ``gone`` (no such process, or another process now has its pid),
    ``unknown`` (``ps`` gave no answer: check again, never read as gone)
    or ``unchecked`` (another host, or a claim without a pid or
    ``pstart``). Asks ``ps``: never under the write lock."""
    import socket
    if holder.get("host") != socket.gethostname():
        return "unchecked"
    return _start_state(holder)


def _start_state(holder):
    """:func:`_holder_state` on this host (the caller checked it)."""
    try:
        pid = int(holder.get("pid"))
    except (TypeError, ValueError):
        return "unchecked"
    if not _pid_alive(pid):
        return "gone"
    try:
        pstart = float(holder["pstart"])
    except (KeyError, TypeError, ValueError):
        return "unchecked"
    from pmtool import squad_runtime
    state, started = squad_runtime.ps_started(pid)
    if state == "unknown":
        return "unknown"
    return "same" if state == "ok" and \
        abs(started - pstart) <= START_SLACK_S else "gone"


def _holder_here(holder):
    """True when ``holder``'s process (same host) is alive and is the one
    that claimed: its start time matches the claim's ``pstart``. False
    when it is gone, another process now has its pid, the claim has no
    ``pstart`` or ``ps`` gives no answer (the caller then goes by the
    TTL)."""
    return _start_state(holder) == "same"


def _past_ttl(holder, now=None):
    """True when ``holder`` is :data:`TTL_S` old by the wall clock (or
    that far in its future, a clock set back); None for no usable time."""
    now = time.time() if now is None else now
    try:
        age = now - float(holder.get("t", 0))
    except (TypeError, ValueError):
        return None
    return age > TTL_S or age < -TTL_S


def fresh(holder, now=None, same=None):
    """True while ``holder`` (a claim's value) still counts: younger than
    :data:`TTL_S` and, on this host, its process still exists; past
    :data:`TTL_S` (or a wall clock moved back as far), only while its
    holder is that same live process on this host (:func:`_holder_here`,
    or ``same`` when the caller already asked): a machine sleep is not
    time a launch took."""
    import socket
    past = _past_ttl(holder, now)
    if past is None:
        return False
    here = holder.get("host") == socket.gethostname()
    if past:
        return here and (_holder_here(holder) if same is None else same)
    if here:
        return _pid_alive(holder.get("pid"))
    return True


class Held(db.Conflict):
    """A refused claim: another live launch holds it. ``.info`` is
    :func:`held_info`'s description of the holder."""

    def __init__(self, text, info):
        super().__init__(text)
        self.info = info


def _awake():
    """Seconds this machine has been awake since it booted, from a clock
    every process shares that stops while the machine sleeps (macOS
    ``CLOCK_UPTIME_RAW``, Linux ``CLOCK_MONOTONIC``); None elsewhere or
    when it can't be read. Two readings compare only on the same boot."""
    if sys.platform == "darwin":
        clock = getattr(time, "CLOCK_UPTIME_RAW", None)
    elif sys.platform.startswith("linux"):
        clock = getattr(time, "CLOCK_MONOTONIC", None)
    else:
        clock = None
    if clock is None:
        return None
    try:
        return time.clock_gettime(clock)
    except (OSError, ValueError, AttributeError):
        return None


def held_info(holder, same=None, now=None, ask=True):
    """What a refusal says about claim ``holder``: ``{pid, host, here,
    same, claimed, started, wall_s, awake_s, long, board, command,
    stop}``.

    ``same``: whether its holder is the same live process
    (:func:`_holder_here`); with ``ask`` it is asked (``ps``) when not
    given and the claim is past :data:`TTL_S`. ``awake_s`` (its age in
    awake time) only when it is the same process, so the same boot.
    ``long``: held for :data:`LONG_S` or more by that same live process
    on this host; then ``stop`` is the command that stops it and, with
    ``ask``, ``command`` its command line from ``ps`` (None when ``ps``
    gives no answer). Never call it with ``ask`` under the write lock."""
    import socket
    here = holder.get("host") == socket.gethostname()
    now = time.time() if now is None else now
    try:
        t = float(holder.get("t"))
    except (TypeError, ValueError):
        t = None
    try:
        pid = int(holder.get("pid"))
    except (TypeError, ValueError):
        pid = None
    if same is None and ask and here and _past_ttl(holder, now):
        same = _holder_here(holder)
    wall = None if t is None else now - t
    awake = None
    if same and here:
        try:
            a0 = float(holder["awake"])
        except (KeyError, TypeError, ValueError):
            a0 = None
        a1 = _awake() if a0 is not None else None
        if a1 is not None and a1 >= a0:
            awake = a1 - a0
    age = awake if awake is not None else wall
    long = bool(same and here and pid and age is not None and
                age >= LONG_S)
    claimed = None
    if t is not None:
        fmt = "%H:%M" if abs(now - t) < 20 * 3600 else "%Y-%m-%d %H:%M"
        claimed = time.strftime(fmt, time.localtime(t))
    command = None
    if long and ask:
        from pmtool import squad_runtime
        state, cmd = squad_runtime.ps_command(pid)
        command = cmd if state == "ok" else None
    return {"pid": pid, "host": holder.get("host"), "here": here,
            "same": same, "claimed": claimed,
            "started": holder.get("started"), "wall_s": wall,
            "awake_s": awake, "long": long,
            "board": bool(holder.get("board")), "command": command,
            "stop": "kill %d" % pid if long else None}


def counting(holder):
    """:func:`held_info` (no command line) while ``holder`` still counts
    (:func:`fresh`), else None. Asks ``ps`` at most once, only for a claim
    past :data:`TTL_S`; not under the write lock."""
    import socket
    if holder is None:
        return None
    same = None
    if holder.get("host") == socket.gethostname() and _past_ttl(holder):
        same = _holder_here(holder)
    if not fresh(holder, same=same):
        return None
    return held_info(holder, same=same, ask=False)


def _span(s):
    s = max(0, int(round(s)))
    if s < 90:
        n, unit = max(1, s), "second"
    elif s < 90 * 60:
        n, unit = int(round(s / 60.0)), "minute"
    elif s < 48 * 3600:
        n, unit = int(round(s / 3600.0)), "hour"
    else:
        n, unit = int(round(s / 86400.0)), "day"
    return "%d %s%s" % (n, unit, "" if n == 1 else "s")


def since_words(info):
    """When the claim was taken and how long ago, said plainly: ``claimed
    at 14:02, 40 seconds ago``; with a machine sleep in between, the wall
    clock and the awake time both, or the wall clock said as such."""
    wall, awake, at = info.get("wall_s"), info.get("awake_s"), \
        info.get("claimed")
    if wall is None or at is None:
        return "since %s" % info.get("started")
    if wall < 0:
        return ("claimed at %s, later than this computer's clock says it "
                "is now" % at)
    if awake is not None and wall - awake >= 60:
        return ("claimed at %s, %s ago by the clock, of which the machine "
                "was awake for %s" % (at, _span(wall), _span(awake)))
    if awake is None and wall >= LONG_S:
        return ("claimed at %s, %s ago by the clock, which counts time the "
                "machine slept" % (at, _span(wall)))
    return "claimed at %s, %s ago" % (at, _span(wall if awake is None
                                                else awake))


BOARD_NOTE = ("That process is the board's server (pm serve): stopping it "
              "stops the board too, so start the board again afterwards "
              "with `pm serve`.")
COMMAND_HEAD = "It is this process (its command line, as ps shows it)"


def _command_block(info, user, block):
    """What the stuck holder is: its command line as ``ps`` shows it.
    ``block`` (an output of several lines, ``pm recover``): fenced, as
    reference data for an agent (:func:`pmtool.ref_fence.block`); else
    (a refusal: ``pm: error:`` is one line) quoted on the line
    (:func:`pmtool.ref_fence.quote`), each of its words noted as pm's own
    so the error printer doesn't take a path for a generated value
    (:func:`pmtool.usage_mask.own`; secrets are still masked)."""
    from pmtool import ref_fence, usage_mask
    from pmtool.squad_messages import fence
    cmd = info.get("command")
    if not cmd:
        return " (ps did not show its command line just now.)"
    if not block:
        q = ref_fence.quote(cmd, 300, user=user, plain="“%s”")
        for m in usage_mask._TOKEN.finditer(q):
            usage_mask.own(m.group(0).rstrip(".:;!?"))
        return " %s: %s." % (COMMAND_HEAD, q)
    f = fence(cmd)
    plain = "%s:\n%stext\n%s\n%s" % (COMMAND_HEAD, f, cmd, f)
    return "\n" + ref_fence.block(
        COMMAND_HEAD, cmd, "the command line of pm process %s"
        % info.get("pid"), user=user, plain=plain)


def busy_text(kind, name, holder, info=None, user=None, block=False):
    """The refusal of a launch of ``kind`` ``name`` while ``holder``'s
    claim counts: who holds it and since when; wait while it is young;
    held :data:`LONG_S` or more, the command that stops its process.
    ``info``: :func:`held_info` (else worked out without ``ps``);
    ``block``: the command line fenced on lines of its own (see
    :func:`_command_block`)."""
    check = {"squad": "`pm squad ps`", "worker": "`pm worker ps`",
             "roadmap": "`pm roadmap show`",
             "insights": "`pm insights runs`",
             "insights-ask": "`pm insights show`"}[kind]
    if info is None:
        info = held_info(holder, ask=False)
    who = "pid %s" % holder.get("pid")
    if not info["here"] and info.get("host"):
        who += " on %s" % info["host"]
    head = ("%s %r is being launched by another pm process (%s, %s); "
            "nothing was started." % (KINDS[kind], name, who,
                                      since_words(info)))
    if not info["long"]:
        return "%s Wait for it to finish, then check %s" % (head, check)
    out = ("%s A launch takes seconds, so that process looks stuck."
           % head) + _command_block(info, user, block)
    out += ("%sTo free the claim, stop it with `%s`, then run your command "
            "again." % ("\n" if block else " ", info["stop"]))
    if info["board"]:
        out += " " + BOARD_NOTE
    if not block:
        from pmtool import ref_fence
        out = ref_fence.framed(out, user)
    return out


def page_text(info):
    """``(text, fix)`` for the board: a start of a squad's lead refused
    while another holds the claim (``info``: :func:`held_info`). ``fix``
    is the command that stops a stuck holder, else None."""
    from pmtool import ref_fence
    when = since_words(info)
    if not info.get("long"):
        return ("Another start of this lead is under way (by the PM, a "
                "message to the squad or another tab: pm process %s, %s), "
                "so nothing new was started. Wait a moment, then look "
                "again." % (info.get("pid"), when), None)
    what = (" Its command line: %s." % ref_fence.one_line(
        info["command"], 160)) if info.get("command") else ""
    text = ("Another start of this lead has held its claim for too long "
            "(pm process %s, %s). A start takes seconds, so that process "
            "looks stuck.%s Stop it with the command below, then start the "
            "lead again." % (info["pid"], when, what))
    if info.get("board"):
        text += (" That process is the board's own server: stopping it "
                 "stops this board too, so start it again with pm serve "
                 "first.")
    return text, info["stop"]


def wake_text(info):
    """A failed wake's ``why`` (the thread's notice) for a stuck holder
    (``info["long"]``): the command to stop it is in the sentence, where
    the page puts its Copy."""
    from pmtool import ref_fence
    what = (" (%s)" % ref_fence.one_line(info["command"], 160)) \
        if info.get("command") else ""
    board = (", the board's own server: stopping it stops the board too, "
             "so start it again with pm serve afterwards;"
             if info.get("board") else ",")
    return ("another start of this lead has held its claim for too long "
            "(%s) in pm process %s%s%s and a start takes seconds, so that "
            "process looks stuck: stop it with %s"
            % (since_words(info), info["pid"], what, board, info["stop"]))


def retry_text(info, name):
    """What tries again after a wake of squad ``name`` refused by a stuck
    claim (``info``: :func:`held_info`, ``long``): the last clause of the
    thread's notice (the event's ``fix``), and the words the thread's top
    line and the Squads row use (``retry``, ``wake_failed.why``): another
    message alone can't wake the lead while that process holds the
    claim."""
    return ("once pm process %s has stopped (%s), your next message or "
            "Start tries again (or pm squad wake %s)"
            % (info["pid"], info["stop"], name))


PREF_HEAD = ("%s is pm's own launch claim, not a board preference: the "
             "board never changes it.")
PREF_HELP = ("If a launch looks stuck, run `pm recover` in a terminal: it "
             "names the pm process that holds the claim and, once it has "
             "held it too long, the command that stops it. The claim goes "
             "when that process ends; removing it while that process runs "
             "would let a second launch start beside it.")


def pref_refusal(conn, project, k):
    """``PUT /api/prefs``'s refusal of launch claim ``k`` (``project``:
    the request's, or None): what it is and :data:`PREF_HELP`; when that
    claim is held by a stuck process now, who holds it and the command
    that stops it. Reads only; asks ``ps``."""
    text = (PREF_HEAD % k) + " " + PREF_HELP
    held = None
    if project:
        try:
            held = counting(_read(conn, project, k))
        except Exception:  # noqa: BLE001 - the refusal stands without it
            held = None
    if held and held["long"]:
        text += (" Right now pm process %s holds it (%s); a launch takes "
                 "seconds, so that process looks stuck: stop it with `%s`."
                 % (held["pid"], since_words(held), held["stop"]))
        if held["board"]:
            text += " " + BOARD_NOTE
    return text


def unset_check(conn, project, k):
    """Before ``pm prefs unset`` of launch claim ``k``, outside any
    transaction: ``(state, holder, info)``. ``state``: ``none`` (no
    claim), ``live`` (its holder is confirmed running: same host, pid and
    start time; never removed), ``unknown`` (``ps`` gave no answer about
    a live pid: the user decides, ``--force``), ``gone`` or ``unchecked``
    (another host, no start time recorded: removed as before)."""
    holder = _read(conn, project, k)
    if not holder or not holder.get("token"):
        return "none", holder, None
    state = _holder_state(holder)
    state = {"same": "live"}.get(state, state)
    info = None
    if state in ("live", "unknown"):
        info = held_info(holder, same=state == "live")
    return state, holder, info


def unset_text(k, info, state, user=None):
    """``pm prefs unset``'s refusal of launch claim ``k`` while its
    holder lives (``state`` ``live``) or ``ps`` gave no answer about it
    (``unknown``); ``info``: :func:`held_info`."""
    who = "pm process %s (%s)" % (info["pid"], since_words(info))
    if state == "unknown":
        return ("ps gave no answer about %s, which holds launch claim %s, so "
                "pm can't tell whether that launch is still running: "
                "removing the claim while it runs would let a second launch "
                "start beside it. Run the command again to ask ps again, or "
                "add --force to remove it anyway." % (who, k))
    head = ("%s is the launch claim of %s, which is still running: removing "
            "it would let a second launch start beside that one, so it was "
            "kept." % (k, who))
    if not info["long"]:
        return ("%s Wait for that launch to finish: the claim goes when it "
                "ends. If it hangs, `pm recover` names it and, once it has "
                "held the claim too long, the command that stops it."
                % head)
    out = ("%s A launch takes seconds, so that process looks stuck."
           % head) + _command_block(info, user, False)
    out += (" Stop it with `%s`: the claim then no longer counts, and the "
            "next launch replaces it." % info["stop"])
    if info["board"]:
        out += " " + BOARD_NOTE
    from pmtool import ref_fence
    return ref_fence.framed(out, user)


def stuck_claims(conn, project):
    """``[{kind, name, key, ...held_info}]``: the project's launch claims
    held :data:`LONG_S` or more by a live process on this host (``pm
    recover`` lists them). Reads only; asks ``ps``."""
    out = []
    rows = conn.execute(
        "SELECT key, value FROM prefs WHERE scope = 'project' AND project = ?"
        " AND key LIKE ? ORDER BY key", (project, PREFIX + "%")).fetchall()
    for k, v in rows:
        try:
            holder = json.loads(v)
        except (TypeError, ValueError):
            continue
        if not isinstance(holder, dict) or holder.get("kind") not in KINDS:
            continue
        if key(holder["kind"], str(holder.get("name"))) != k:
            continue
        info = held_info(holder)
        if info["long"] and fresh(holder, same=info["same"]):
            out.append(dict(info, kind=holder["kind"],
                            name=holder.get("name"), key=k))
    return out


def stuck_lines(stuck, user=None):
    """``pm recover``'s lines for :func:`stuck_claims`."""
    out = []
    for c in stuck:
        out.append("stuck launch: %s" % busy_text(
            c["kind"], c["name"], {"pid": c["pid"]}, info=c, user=user,
            block=True))
    return out


def _read(conn, project, k):
    row = conn.execute("SELECT value FROM prefs WHERE scope = 'project' AND "
                       "project = ? AND key = ?", (project, k)).fetchone()
    if row is None:
        return None
    try:
        v = json.loads(row[0])
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def look(conn, project, k):
    """Before the write lock: claim ``k`` as it is now, with what ``ps``
    says of its holder, ``{holder, same, info}`` (``same``: whether it is
    the same live process, asked only for a claim past :data:`TTL_S` on
    this host, else None; ``info``: its :func:`held_info`, with the
    command line of a stuck one). Pass it to :func:`judged` under the
    lock. Every caller that judges a claim inside a write transaction
    asks here first: ``ps`` can take seconds, and other writers wait."""
    import socket
    holder = _read(conn, project, k)
    if holder is None or not holder.get("token"):
        return {"holder": holder, "same": None, "info": None}
    same = None
    if holder.get("host") == socket.gethostname() and _past_ttl(holder):
        same = _holder_here(holder)
    return {"holder": holder, "same": same,
            "info": held_info(holder, same=same)}


def judged(cur, seen):
    """Under the write lock, never asking ``ps``: :func:`held_info` of
    claim ``cur`` (read inside the transaction) while it counts, else
    None. ``seen`` (:func:`look`, before the lock) is used only while
    ``cur`` is still the claim it read (the same token). A claim that
    changed since, or crossed :data:`TTL_S` meanwhile, counts while its
    pid exists on this host (a sure answer without ``ps``) and is not
    called stuck, so no stop command is given for a pid ``ps`` did not
    confirm: such a refusal says to wait, and the next try asks ``ps``
    before the lock."""
    if cur is None:
        return None
    seen = seen or {}
    was = seen.get("holder") or {}
    kept = bool(cur.get("token")) and cur.get("token") == was.get("token")
    same = seen.get("same") if kept else None
    if not fresh(cur, same=_pid_alive(cur.get("pid")) if same is None
                 else same):
        return None
    if kept and seen.get("info") is not None:
        return seen["info"]
    return held_info(cur, same=same, ask=False)


def worker_reservations(conn, project, model):
    """Tasks whose pending launch reserves a slot on ``model``.

    Use the same PID check as a newly seen claim under the write lock in
    ``judged``, without running ps.
    """
    rows = conn.execute(
        "SELECT value FROM prefs WHERE scope = 'project' AND project = ?"
        " AND key LIKE 'launch.worker.%' ORDER BY key", (project,))
    slugs = []
    for (raw,) in rows:
        try:
            holder = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if (isinstance(holder, dict) and holder.get("token")
                and holder.get("model") == model
                and isinstance(holder.get("name"), str)
                and fresh(holder, same=_pid_alive(holder.get("pid")))):
            slugs.append(holder["name"])
    return slugs


def worker_reservation_models(conn, project):
    """``[(slug, model)]`` of every pending worker launch that reserves a
    slot (as :func:`worker_reservations`, any model): a Skill board run on
    a model of the shared pool counts them all (pmtool/model_slots.py)."""
    rows = conn.execute(
        "SELECT value FROM prefs WHERE scope = 'project' AND project = ?"
        " AND key LIKE 'launch.worker.%' ORDER BY key", (project,))
    out = []
    for (raw,) in rows:
        try:
            holder = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if (isinstance(holder, dict) and holder.get("token")
                and isinstance(holder.get("model"), str)
                and isinstance(holder.get("name"), str)
                and fresh(holder, same=_pid_alive(holder.get("pid")))):
            out.append((holder["name"], holder["model"]))
    return out


def claim(conn, project, kind, name, still_free=None, *, model=None):
    """Claim the launch of ``kind`` ``name``; returns the claim (pass it to
    :func:`release`). Raises :class:`db.Conflict`, with nothing written,
    when a fresh claim is held or ``still_free(conn)`` (called inside the
    transaction) returns a refusal message."""
    import socket
    import uuid
    if kind not in KINDS:
        raise ValueError("unknown launch kind %r" % kind)
    k = key(kind, name)
    holder = {"pid": os.getpid(), "host": socket.gethostname(),
              "token": uuid.uuid4().hex, "t": time.time(),
              "started": db.now(), "kind": kind, "name": name}
    if model is not None:
        holder["model"] = model
    pstart = _own_start()
    if pstart is not None:
        holder["pstart"] = pstart
    awake = _awake()
    if awake is not None:
        holder["awake"] = awake
    from pmtool import serve_presence
    if serve_presence._HELD:  # this process is a board server
        holder["board"] = True
    # Whether an old claim's holder is still the same process, and a stuck
    # one's command line, ask ps: before taking the write lock, never
    # under it.
    seen = look(conn, project, k)
    with db.write_tx(conn):
        cur = _read(conn, project, k)
        info = judged(cur, seen)
        if info is not None:
            raise Held(busy_text(kind, name, cur, info), info)
        why = still_free(conn) if still_free else None
        if why:
            raise db.Conflict(why)
        conn.execute(
            "INSERT INTO prefs (scope, project, key, value, updated) VALUES "
            "('project', ?, ?, ?, ?) ON CONFLICT (scope, project, key) DO "
            "UPDATE SET value = excluded.value, updated = excluded.updated",
            (project, k, json.dumps(holder, sort_keys=True),
             holder["started"]))
    return dict(holder, project=project, key=k)


def release(conn, c):
    """Drop claim ``c`` if it is still ours (a stale claim taken over by
    another launch is left alone). Never raises for a database error: the
    claim then expires on its own."""
    try:
        with db.write_tx(conn):
            conn.execute("DELETE FROM prefs WHERE scope = 'project' AND "
                         "project = ? AND key = ? AND "
                         "json_extract(value, '$.token') = ?",
                         (c["project"], c["key"], c["token"]))
    except Exception:  # noqa: BLE001 - best effort; the TTL covers it
        pass


@contextlib.contextmanager
def held(conn, project, kind, name, still_free=None, *, model=None):
    """``with held(...):`` claim, run the block (spawn and record), then
    release, also when the block raises."""
    c = claim(conn, project, kind, name, still_free, model=model)
    try:
        yield c
    finally:
        release(conn, c)
