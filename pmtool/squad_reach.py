"""Reaching a squad's lead with its thread's messages
(docs/squad-messages.md, section 12; the store is
:mod:`pmtool.squad_messages`).

A lead is a headless ``claude -p`` session: it runs ``pm`` commands, and
when its turn ends it is gone until something resumes it (knowledge base
``headless-lead-ends-turn``). So there are two moments a message can
reach it, and both are used:

* **running**: the commands a lead runs between tasks
  (:data:`LEAD_COMMANDS`) lead their output with its unread messages,
  fenced (:func:`decorate`, called by ``cli._main``); the lead's mark
  moves only once the text is part of that output;
* **stopped**: the write path (:func:`kick`, from ``pm squad say|answer``
  and the board's POSTs) starts ``pm squad wake NAME`` detached, which
  resumes the lead with the messages in its prompt (:func:`wake`), under
  the squad's launch claim, and marks them read once the lead started.
  The lead's wrapper runs ``pm squad wake NAME --after-run EXIT_FILE``
  when the lead's process ends (:func:`after_run`), for a message that
  came in while it was ending its turn, and to give back the messages of
  a resume that never took a turn.

A wake that fails is always said in the thread (section 12.8): before it
starts the detached wake, :func:`kick` records it as pending (a prefs
row, :func:`pending`); the wake clears it once it is done, and the first
reader that finds it still there after :data:`WAKE_GRACE_S` with no
waker alive and no ``squad_wake`` event since (:func:`settle`) records
the failure, once. That covers every way the detached start can die
before it reports: it can't be spawned, ``pm`` exits at startup (no
repository, a refusal, a newer schema, an import error), it is killed.

Nothing here depends on a PM session being there. Standard library only.
"""

import json
import os
import re
import subprocess
import sys
import time

from pmtool import cli, db, hosts, launch_claim, squad_claim, squads
from pmtool import squad_messages as sm

# Handlers (pm_gate.handler_name) whose output leads with the lead's
# unread messages. Not the commands whose output a lead pastes into a
# worker's brief (pm kb brief, pm task show): the messages are the lead's.
LEAD_COMMANDS = (
    "pmtool.milestone_cli.cmd_status",   # pm status
    "pmtool.cli.cmd_status",
    "pmtool.cli.cmd_next",
    "pmtool.cli.cmd_orient",
    "pmtool.cli.cmd_review",
    "pmtool.cli.cmd_merge",
    "pmtool.cli.cmd_recover",
    "pmtool.runs_cli.cmd_run_start",
    "pmtool.runs_cli.cmd_run_finish",
    "pmtool.squad_cli.cmd_squad_show",
    "pmtool.squad_runtime.cmd_ps",
    "pmtool.squad_messages_cmd.cmd_say",
)
LEAD_STATES = ("none", "running", "waking", "stopped", "unreachable")
WAKE_KIND = "squad_wake"
AFTER_RUN = "after-run"
BIN_PM = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "bin", "pm")
WAKE_HEAD = (
    "New messages in your squad's thread woke you up: you had stopped. "
    "Read them and answer them in the thread first (pm squad say {name} "
    "\"...\"), then carry on with your squad's work.")
LAUNCH_HEAD = (
    "Before you start: your squad's thread has messages for you. Answer "
    "them in the thread (pm squad say {name} \"...\") and take them into "
    "account.")
BUSY_TRIES = 3          # ps failing: how many times wake checks again
BUSY_SLEEP = 2.0
# A started wake (kick) reports within seconds; one that left no word
# after this, with no waker alive, failed before it could (12.8).
WAKE_GRACE_S = 10.0
WAKE_MAX_S = 600.0      # a waker still running after this is stuck
TOKEN_ENV = "PM_WAKE_TOKEN"   # which pending wake a detached pm is
LOG_TAIL = 4096


# ---------------------------------------------------------------- helpers

def _sr():
    from pmtool import squad_runtime  # imports cli; loaded on use
    return squad_runtime


def db_file(conn):
    """The main database file of ``conn`` (what a detached pm gets as
    ``PM_DB``)."""
    try:
        for row in conn.execute("PRAGMA database_list"):
            if row[1] == "main" and row[2]:
                return row[2]
    except Exception:  # noqa: BLE001 - fall back on the environment
        pass
    return os.path.abspath(str(db.db_path()))


def _range(first, upto):
    return ("message #%d" % first if first == upto
            else "messages #%d to #%d" % (first, upto))


def _last_message_id(conn, sq):
    return conn.execute("SELECT MAX(id) FROM squad_messages WHERE"
                        " squad_id = ?", (sq["id"],)).fetchone()[0] or 0


# ---------------------------------------------------------------- state

def _wake_events(conn, project, sq):
    rows = conn.execute(
        "SELECT id, ts, kind, data FROM events WHERE project = ? AND kind IN"
        " ('squad_wake', 'squad_launch', 'squad_resume') AND"
        " json_extract(data, '$.squad') = ? ORDER BY id",
        (project, sq["name"])).fetchall()
    out = []
    for r in rows:
        try:
            d = json.loads(r["data"] or "{}")
        except ValueError:
            continue
        if r["kind"] == WAKE_KIND and d.get("squad_id") != sq["id"]:
            continue  # a removed squad of the same name
        out.append({"id": r["id"], "ts": r["ts"], "kind": r["kind"],
                    "data": d})
    return out


def notice_text(d):
    rng = _range(d.get("first") or 0, d.get("upto") or 0)
    if d.get("ok"):
        return "Woke the lead with %s." % rng
    then = d.get("fix") or ("the next message tries again (or pm squad "
                            "wake %s)" % d.get("squad"))
    return ("The lead could not be woken: %s. %s %s still unread for it; "
            "%s." % (d.get("why") or "unknown reason",
                     rng[0].upper() + rng[1:],
                     "is" if d.get("first") == d.get("upto") else "are",
                     then))


def notices(conn, project, sq, events=None):
    """The thread's system lines (section 12.5), oldest first."""
    events = _wake_events(conn, project, sq) if events is None else events
    out = []
    for e in events:
        if e["kind"] != WAKE_KIND:
            continue
        d = e["data"]
        out.append({"id": e["id"], "after": d.get("after", 0),
                    "kind": "woken" if d.get("ok") else "wake_failed",
                    "text": notice_text(d),
                    # Why another message won't help (the board's top line
                    # words it, squad-thread-data.js): folder_gone,
                    # folder_unknown, or folder (an older event with a fix).
                    "cause": d.get("cause") or ("folder" if d.get("fix") else None),
                    # The runnable command in the text, for the board's
                    # Copy (raise_cap_command); null when there is none.
                    "command": d.get("command") or None,
                    # A stuck launch claim (cause "stuck"): what tries
                    # again, for the top line (launch_claim.retry_text).
                    "retry": d.get("fix") if d.get("cause") == "stuck"
                    else None,
                    "messages": [d.get("first"), d.get("upto")],
                    "created": e["ts"]})
    return out


def lead_state(conn, project, sq, events=None, ttl=5):
    """``none``, ``running``, ``waking``, ``stopped`` or ``unreachable``
    (section 12.5). Reads only."""
    if not sq.get("lead_session"):
        return "none"
    held = launch_claim.counting(launch_claim._read(
        conn, project, launch_claim.key("squad", sq["name"])))
    # A claim held past LONG_S by a live process is a stuck launch, not a
    # wake under way: the wake it refused said so (its notice).
    if held is not None and not held["long"]:
        return "waking"
    events = _wake_events(conn, project, sq) if events is None else events
    if _pending_open(pending(conn, project, sq["name"]), events):
        return "waking"
    if sq.get("status") == "running":
        st = _sr().read_state(project, sq["name"])
        alive, _known = squads.lead_check(sq, ttl=ttl, st=st)
        if alive:
            return "running"
    if events and events[-1]["kind"] == WAKE_KIND and \
            not events[-1]["data"].get("ok"):
        return "unreachable"
    return "stopped"


def extend(conn, project, view):
    """``view`` (a thread, section 3) with ``lead``, ``notices`` and
    ``held`` (:data:`HELD_NOTE` while the lead, stopped or unreachable, was
    stopped on purpose: :func:`stopped_on_purpose`; else None)."""
    try:
        sq = sm.get(conn, project, view["squad"])
        settle(conn, project, sq)
        recheck_unknown(conn, project, sq)  # after kick() had no answer
        events = _wake_events(conn, project, sq)
        view["lead"] = lead_state(conn, project, sq, events)
        view["notices"] = notices(conn, project, sq, events) + \
            unknown_notices(conn, project, sq)
        # Stopped by you (12.9): a message is stored and wakes nobody; the
        # board says so in the thread's top line and under the messages
        # the lead hasn't read.
        view["held"] = HELD_NOTE if view["lead"] in (
            "stopped", "unreachable") and stopped_on_purpose(
                conn, project, sq["name"]) else None
    except Exception:  # noqa: BLE001 - the thread still shows
        view.setdefault("lead", None)
        view.setdefault("notices", [])
        view.setdefault("held", None)
    return view


# ---------------------------------------------------------------- running

def _project(ctx):
    try:
        project = ctx.project
        ok = ctx.conn.execute("SELECT 1 FROM projects WHERE name = ?",
                              (project,)).fetchone()
    except Exception:  # noqa: BLE001 - no project: nothing to add
        return None
    return project if ok else None


def decorate(ctx, args, data, text, handler):
    """``(data, text)`` of one of :data:`LEAD_COMMANDS`, led by the lead's
    unread messages when the caller is a squad's lead (12.1); unchanged
    otherwise. Never fails the command.

    The messages are claimed for this command alone
    (:func:`pmtool.squad_claim.take`) and the claim is left on
    ``ctx.lead_claim``: ``cli._main`` confirms it (the lead's mark moves)
    once the output was written and flushed, and releases it when that
    failed (:func:`pmtool.squad_claim.deliver`)."""
    if handler not in LEAD_COMMANDS:
        return data, text
    p = None
    try:
        if hosts.role_of() != "lead":
            return data, text  # no session id to check (hosts.role_of)
        actor = hosts.detect()
        if actor["role"] != "lead" or not actor.get("squad") or \
                (os.environ.get(hosts.ROADMAP_ENV) or "").strip():
            return data, text
        project = _project(ctx)
        if project is None:
            return data, text
        name = db.slugify(actor["squad"])
        if squads.get_squad(ctx.conn, project, name) is None:
            return data, text
        p = squad_claim.take(ctx.conn, project, name)
        lead = p["text"] if p["messages"] else squad_claim.held_text(p)
        if not lead:
            return data, text
        if ctx.json:
            if p["messages"] and isinstance(data, dict):
                data = dict(data, lead_messages=squad_claim.public(p))
            sys.stderr.write(lead + "\n")
        else:
            text = lead + ("\n\n" + text if text else "")
        if p["messages"]:
            ctx.lead_claim = p
    except Exception:  # noqa: BLE001 - the command's result comes first
        if p and p.get("token") and getattr(ctx, "lead_claim", None) is not p:
            squad_claim.release(p, ctx.conn)
        return data, text
    return data, text


# ---------------------------------------------------------------- kick

def _spawn_detached(argv, cwd, env, log):
    """Start ``argv`` in a session of its own, output appended to ``log``;
    ``(pid, log_error)``. A log that can't be opened doesn't stop the
    start: the output goes nowhere and ``log_error`` says why."""
    log_error = None
    try:
        os.makedirs(os.path.dirname(log), exist_ok=True)
        out = open(log, "ab")
    except OSError as e:
        out, log_error = open(os.devnull, "ab"), "%s: %s" % (
            log, e.strerror or e)
    with open(os.devnull, "rb") as null, out:
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=null,
                                stdout=out, stderr=subprocess.STDOUT,
                                start_new_session=True, close_fds=True)
    _sr()._CHILDREN[proc.pid] = proc  # reaped by pid_exists if it is ours
    return proc.pid, log_error


def wake_argv(project, name, cwd=None, after_run=None):
    argv = [sys.executable, BIN_PM]
    if cwd:
        argv += ["--repo", cwd]
    argv += ["-p", project, "squad", "wake", name, "--json"]
    if after_run:
        argv += ["--after-run", after_run]
    return argv


def wake_log(project, name):
    return os.path.join(_sr().squad_dir(project), name + "-wake.log")


def _is_repo_of(path, project):
    from pmtool import gitops
    try:
        root = gitops.repo_root(path) if path and os.path.isdir(path) \
            else None
        return root if root and cli.detect_project(root) == project else None
    except Exception:  # noqa: BLE001 - not this project's
        return None


def wake_repo(conn, project, st, hint=None):
    """The repository the detached wake runs in (``--repo``), never the
    cwd: the last run's folder when it is still there, else the writer's
    own checkout of the project (``hint``), else the project's main
    checkout found from its events (:func:`pmtool.gitlinks.repo_for`);
    None when there is none."""
    cwd = st.get("cwd")
    if cwd and os.path.isdir(cwd):
        return cwd
    root = _is_repo_of(hint, project)
    if root:
        return root
    try:
        from pmtool import gitlinks
        return gitlinks.repo_for(conn, project, None)
    except Exception:  # noqa: BLE001 - wake() says what is missing
        return None


# A lead stopped on purpose (``pm squad stop``, the board's Stop) is not
# woken by a message until someone starts or resumes it (12.9). Known
# from the lead's own events: the newest of these is a ``squad_stop``.
STOP_KINDS = ("squad_launch", "squad_resume", "squad_stop", "squad_exit")
HELD = "held"          # kick(): stored, the lead stays stopped
NOT_WOKEN = "not_woken"  # kick(wake=False): stored, nobody woken
HELD_NOTE = ("Stored. The lead was stopped by you and stays stopped. "
             "Resume it to have it read this.")


def stopped_on_purpose(conn, project, name):
    """Whether squad ``name``'s lead was last stopped on purpose: its
    newest start, stop or exit event is a ``squad_stop``. A start or a
    resume (a wake resumes too) clears it. One statement."""
    row = conn.execute(
        "SELECT kind FROM events WHERE project = ? AND kind IN (%s) AND"
        " json_extract(data, '$.squad') = ? ORDER BY id DESC LIMIT 1"
        % ",".join("?" * len(STOP_KINDS)),
        (project,) + STOP_KINDS + (name,)).fetchone()
    return bool(row) and row[0] == "squad_stop"


def kick(conn, project, name, repo=None, wake=True):
    """After a message to squad ``name``'s lead was stored: start ``pm
    squad wake`` detached when the lead is stopped and has something
    new. Returns the lead's state as the writer should report it
    (``none``, ``running``, ``waking``, ``stopped``, ``unreachable``;
    ``held`` when the lead was stopped on purpose, :func:`stopped_on_purpose`,
    and ``not_woken`` when ``wake`` is False: nothing is started then;
    ``unknown``, :data:`LEAD_UNKNOWN`, when the lead's ``ps`` gave no
    answer, also when asked again (:func:`_ask_again`): nothing is
    started, the thread says so, and the next message asks again).
    ``repo``: the writer's checkout, a fallback for ``--repo``. Never
    raises."""
    try:
        sq = squads.get_squad(conn, project, name)
        if sq is None:
            return None
        if not sq.get("lead_session"):
            return "none"   # the launch prompt will carry them (12.3)
        sr = _sr()
        settle(conn, project, sq)   # an earlier wake that died: said first
        st = sr.read_state(project, sq["name"])
        alive = _lead_now(sr, sq, st)
        if alive is True:
            _clear_unknown(conn, project, sq["name"])
            return "running"  # 12.1, and the after-run wake (12.4)
        if stopped_on_purpose(conn, project, sq["name"]):
            return HELD       # read at its next start or resume (12.9)
        if not wake:
            return NOT_WOKEN
        pend = sm.unread(conn, project, sq["name"], sm.LEAD)
        if not pend:
            return lead_state(conn, project, sq)
        if alive is None:
            # ps gave no answer: a wake started now would refuse ("couldn't
            # check ... try again") and read as a failed wake. Ask again,
            # briefly; still no answer is said as that, not as a failure.
            sq, st, alive = _ask_again(conn, project, sq)
            if alive is True:
                _clear_unknown(conn, project, sq["name"])
                return "running"
            if alive is None:
                _note_unknown(conn, project, sq, pend[0]["id"],
                              pend[-1]["id"], repo)
                return LEAD_UNKNOWN
        _clear_unknown(conn, project, sq["name"])
        where = wake_repo(conn, project, st, repo)
        env = dict(os.environ, PM_DB=db_file(conn))
        if os.environ.get("PM_HOME"):
            env["PM_HOME"] = sr.state_dir()
        rec = _add_pending(conn, project, sq, pend[0]["id"], pend[-1]["id"])
        env[TOKEN_ENV] = rec["token"]
    except Exception:  # noqa: BLE001 - the message is stored; a later
        return None    # message or pm squad wake tries again
    try:
        log = wake_log(project, sq["name"])
        pid, log_error = _spawn_detached(
            wake_argv(project, sq["name"], where), where or sr.state_dir(),
            env, log)
    except Exception as e:  # noqa: BLE001 - said in the thread, now
        why = "pm squad wake could not be started: %s" % (
            "%s: %s" % (e.strerror, e.filename) if isinstance(e, OSError)
            and e.strerror and e.filename else e)
        try:
            _fail_pending(conn, project, sq, rec, why)
        except Exception:  # noqa: BLE001 - the next reader says it
            pass
        return "unreachable"
    try:
        _set_pending_pid(conn, project, sq["name"], rec["token"], pid,
                         log_error)
    except Exception:  # noqa: BLE001 - settle() then judges by time
        pass
    return "waking"


# kick(): the lead's ps gave no answer (:data:`ASK_TRIES` times); nothing
# was started. A prefs row (:func:`unknown_note`) holds it until a later
# message asks again (a look at the thread, :func:`recheck_unknown`,
# updates it but starts nothing); the thread shows a ``lead_unknown``
# notice.
LEAD_UNKNOWN = "unknown"
ASK_TRIES = 3            # more checks after the first gave no answer
ASK_SLEEP = 0.5
ASK_BUDGET_S = 5.0       # no new check starts after this many seconds
RECHECK_S = 10.0         # a note younger than this is not checked again


def _lead_now(sr, sq, st):
    """True, False or None (no answer) for squad ``sq``'s lead."""
    if sq.get("status") != "running":
        return False
    return sr.lead_check(sq.get("lead_pid"), sr.lead_exit_file(sq, st))


def _ask_again(conn, project, sq):
    """``(sq, st, alive)`` after asking ps again, up to :data:`ASK_TRIES`
    times :data:`ASK_SLEEP` apart and within :data:`ASK_BUDGET_S`; the
    squad and its state are read again before each check."""
    sr = _sr()
    end = time.monotonic() + ASK_BUDGET_S
    st, alive = None, None
    for _ in range(ASK_TRIES):
        if time.monotonic() + ASK_SLEEP > end:
            break
        time.sleep(ASK_SLEEP)
        sq = squads.get_squad(conn, project, sq["name"]) or sq
        st = sr.read_state(project, sq["name"])
        alive = _lead_now(sr, sq, st)
        if alive is not None:
            break
    if st is None:
        st = sr.read_state(project, sq["name"])
    return sq, st, alive


def _unknown_key(name):
    return launch_claim.key("leadcheck", name)


def unknown_note(conn, project, name):
    """The open "couldn't read the lead's state" note of squad ``name``
    (``{token, t, created, pid, first, upto, after, event, repo}``), or
    None."""
    try:
        return launch_claim._read(conn, project, _unknown_key(name))
    except Exception:  # noqa: BLE001 - read only
        return None


def _note_unknown(conn, project, sq, first, upto, repo=None):
    import uuid
    rec = {"token": uuid.uuid4().hex, "t": time.time(), "created": db.now(),
           "pid": sq.get("lead_pid"), "first": first, "upto": upto,
           "after": _last_message_id(conn, sq), "repo": repo}
    with db.write_tx(conn):
        rec["event"] = conn.execute("SELECT COALESCE(MAX(id), 0) FROM "
                                    "events").fetchone()[0]
        conn.execute(
            "INSERT INTO prefs (scope, project, key, value, updated) VALUES "
            "('project', ?, ?, ?, ?) ON CONFLICT (scope, project, key) DO "
            "UPDATE SET value = excluded.value, updated = excluded.updated",
            (project, _unknown_key(sq["name"]),
             json.dumps(rec, sort_keys=True), db.now()))
    return rec


def _drop_unknown(conn, project, name, token=None):
    """Remove the note (only the one with ``token`` when given); the
    number of rows removed. Never raises."""
    try:
        sql = ("DELETE FROM prefs WHERE scope = 'project' AND project = ? "
               "AND key = ?")
        args = (project, _unknown_key(name))
        if token:
            sql += " AND json_extract(value, '$.token') = ?"
            args += (token,)
        with db.write_tx(conn):
            return conn.execute(sql, args).rowcount
    except Exception:  # noqa: BLE001 - the next reader tries again
        return 0


def _clear_unknown(conn, project, name):
    """The lead's state was read: an open note is done."""
    if unknown_note(conn, project, name):
        _drop_unknown(conn, project, name)


def unknown_text(note, name):
    rng = _range(note.get("first") or 0, note.get("upto") or 0)
    if note.get("stopped"):
        return ("The lead's state could not be read when %s came in (ps gave "
                "no answer for pid %s), so it was not woken. It has stopped "
                "since: %s %s still unread for it; your next message wakes "
                "it (or pm squad wake %s)."
                % (rng, note.get("pid"), rng,
                   "is" if note.get("first") == note.get("upto") else "are",
                   name))
    return ("The lead's state could not be read: ps gave no answer for its "
            "process (pid %s; the machine may be busy), so it was not woken. "
            "%s %s stored; the next message checks again (or pm squad wake "
            "%s)."
            % (note.get("pid"), rng[0].upper() + rng[1:],
               "is" if note.get("first") == note.get("upto") else "are",
               name))


def unknown_notices(conn, project, sq):
    """The thread's ``lead_unknown`` notice while a note is open: [] or
    one notice, placed after the newest message when it was written."""
    note = unknown_note(conn, project, sq["name"])
    if not note or not note.get("token"):
        return []
    # A notice id between the events around it, never an event's own.
    return [{"id": (note.get("event") or 0) + 0.5,
             "after": note.get("after") or 0, "kind": "lead_unknown",
             "text": unknown_text(note, sq["name"]), "cause": None,
             "messages": [note.get("first"), note.get("upto")],
             "created": note.get("created")}]


def recheck_unknown(conn, project, sq, now=None):
    """The next look at the thread after kick() could not read the lead's
    state: ask ps once (when the note is :data:`RECHECK_S` old). It never
    starts anything (a read of the thread starts no agent: the LAN rule,
    tests/test_lan_rules_reach.py): no answer keeps the note; running, or
    a wake or a start since, drops it; stopped marks it ``stopped`` so the
    notice says the next message (or pm squad wake) wakes it. Returns the
    answer it got (True, False or None). Never raises."""
    try:
        note = unknown_note(conn, project, sq["name"])
        if not note or not note.get("token") or note.get("stopped"):
            return None
        age = (time.time() if now is None else now) - float(note.get("t") or 0)
        if age < RECHECK_S:
            return None
        cur = squads.get_squad(conn, project, sq["name"]) or sq
        if any(e["id"] > (note.get("event") or 0)
               for e in _wake_events(conn, project, cur)):
            _drop_unknown(conn, project, cur["name"], note["token"])
            return None
        sr = _sr()
        alive = _lead_now(sr, cur, sr.read_state(project, cur["name"]))
        if alive is True:
            _drop_unknown(conn, project, cur["name"], note["token"])
        elif alive is False:
            with db.write_tx(conn):
                now_note = unknown_note(conn, project, cur["name"])
                if now_note and now_note.get("token") == note["token"]:
                    now_note["stopped"] = True
                    conn.execute(
                        "UPDATE prefs SET value = ?, updated = ? WHERE scope ="
                        " 'project' AND project = ? AND key = ?",
                        (json.dumps(now_note, sort_keys=True), db.now(),
                         project, _unknown_key(cur["name"])))
        return alive
    except Exception:  # noqa: BLE001 - the thread still shows
        return None


def kick_text(state, name):
    """What ``pm squad say|answer`` adds after its line."""
    if state == LEAD_UNKNOWN:
        return ("; stored, but its lead's state could not be read (ps gave "
                "no answer), so it was not woken: the next message checks "
                "again (or pm squad wake %s)" % name)
    if state == "waking":
        return ("; its lead had stopped: waking it up with the message "
                "(pm squad thread %s shows its answer)" % name)
    if state == "running":
        return "; its lead is running and reads it between tasks"
    if state == "unreachable":
        return ("; its lead had stopped and could not be woken (pm squad "
                "thread %s says why)" % name)
    if state == "none":  # its launch prompt carries it (12.3)
        return ("; its lead was never launched: pm squad launch %s puts "
                "it in its first prompt" % name)
    if state == HELD:
        return ("; stored: the lead was stopped on purpose and stays "
                "stopped until it is resumed (pm squad resume %s)" % name)
    if state == NOT_WOKEN:
        return ("; stored without waking the lead: it reads it when it is "
                "next resumed (pm squad resume %s)" % name)
    return ""


# ---------------------------------------------------------------- pending

# A wake kick() started that hasn't reported yet: a prefs row (scope
# project, key launch.wake.<name>: pm's internal keys, no migration)
# {token, t, started, host, pid, first, upto, event, log, offset,
# log_error}. ``event`` is the newest event id when it started: a
# squad_wake (or a lead start) after it is the wake's report.

def _pending_key(name):
    return launch_claim.key("wake", name)


def pending(conn, project, name):
    """The pending wake of squad ``name``, or None."""
    try:
        return launch_claim._read(conn, project, _pending_key(name))
    except Exception:  # noqa: BLE001 - read only
        return None


def _put(conn, project, name, rec):
    conn.execute(
        "INSERT INTO prefs (scope, project, key, value, updated) VALUES "
        "('project', ?, ?, ?, ?) ON CONFLICT (scope, project, key) DO "
        "UPDATE SET value = excluded.value, updated = excluded.updated",
        (project, _pending_key(name), json.dumps(rec, sort_keys=True),
         db.now()))


def _drop(conn, project, name, token):
    return conn.execute(
        "DELETE FROM prefs WHERE scope = 'project' AND project = ? AND key = ?"
        " AND json_extract(value, '$.token') = ?",
        (project, _pending_key(name), token)).rowcount


def _add_pending(conn, project, sq, first, upto):
    import socket
    import uuid
    log = wake_log(project, sq["name"])
    try:
        offset = os.path.getsize(log)
    except OSError:
        offset = 0
    rec = {"token": uuid.uuid4().hex, "t": time.time(), "started": db.now(),
           "host": socket.gethostname(), "pid": None, "first": first,
           "upto": upto, "log": log, "offset": offset}
    with db.write_tx(conn):
        rec["event"] = conn.execute("SELECT COALESCE(MAX(id), 0) FROM "
                                    "events").fetchone()[0]
        _put(conn, project, sq["name"], rec)
    return rec


def _set_pending_pid(conn, project, name, token, pid, log_error=None):
    with db.write_tx(conn):
        cur = pending(conn, project, name)
        if not cur or cur.get("token") != token:
            return  # the wake already reported, or a newer one started
        cur["pid"] = pid
        if log_error:
            cur["log_error"] = log_error
        _put(conn, project, name, cur)


def clear_pending(conn, project, name, token):
    """The detached wake is done (it reported, or had nothing to do)."""
    if not token:
        return
    try:
        with db.write_tx(conn):
            _drop(conn, project, name, token)
    except Exception:  # noqa: BLE001 - settle() sees the report
        pass


def _reported(conn, project, sq, rec):
    """A squad_wake of this squad, or a lead start, since ``rec``."""
    after = rec.get("event") or 0
    return any(e["id"] > after for e in _wake_events(conn, project, sq))


def _pending_open(rec, events):
    """``rec`` still counts as a wake under way: nothing reported since it
    started (settle() removes it once its waker is gone)."""
    if not rec:
        return False
    return not any(e["id"] > (rec.get("event") or 0) for e in events)


def _waker(rec):
    """``(alive, exit status)`` of a pending wake's process: alive is
    True, False, or None (can't tell: ps failed)."""
    import socket
    sr = _sr()
    pid = rec.get("pid")
    if not pid:
        return False, None
    if rec.get("host") not in (None, socket.gethostname()):
        return None, None
    proc = sr._CHILDREN.get(pid)
    rc = proc.poll() if proc is not None else None
    if rc is not None or not sr.pid_exists(pid):
        sr._CHILDREN.pop(pid, None)
        return False, rc
    state, cmd = sr.ps_command(pid)
    if state == "unknown":
        return None, None
    return (state == "ok" and "squad" in cmd and "wake" in cmd and
            "<defunct>" not in cmd), None


def _log_tail(rec):
    """The last line the wake wrote to its log since it started."""
    path = rec.get("log")
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            start = max(int(rec.get("offset") or 0), size - LOG_TAIL)
            f.seek(min(start, size))
            text = f.read().decode("utf-8", "replace")
    except (OSError, TypeError, ValueError):
        return None
    lines = [x.strip() for x in text.splitlines() if x.strip() and
             x.strip() not in ("{", "}")]
    # pm's own error line says it best; else the last thing it wrote
    # (a traceback's last line names the error).
    errs = [x for x in lines if x.startswith("pm: error: ")]
    if errs:
        return errs[-1][len("pm: error: "):][:600]
    # Python that died before pm ran (a broken PYTHONHOME, a missing
    # module): its "Fatal Python error" line, else the error line of a
    # traceback; never a frame or the "Current thread" header.
    fatal = [x for x in lines if x.startswith("Fatal Python error")]
    if fatal:
        return fatal[-1][:600]
    named = [x for x in lines if _ERROR_LINE.match(x)]
    if named:
        return named[-1][:600]
    lines = [x for x in lines if not _NOISE_LINE.match(x)]
    return lines[-1][:600] if lines else None


_ERROR_LINE = re.compile(r"^[A-Za-z_][\w.]*(Error|Exception|Exit|Interrupt|"
                         r"Warning)(:|$)")
_NOISE_LINE = re.compile(r"^(Current thread 0x|Thread 0x|Traceback \(|File "
                         r"\"|Python runtime state:|Extension modules:|"
                         r"\(most recent call first\))")


def _lost_why(rec, rc, stuck):
    if stuck:
        why = ("pm squad wake (pid %s) has been running for more than %d "
               "minutes without reporting; it was left alone"
               % (rec.get("pid"), WAKE_MAX_S // 60))
    elif not rec.get("pid"):
        why = "pm squad wake was started but its process was never recorded"
    else:
        why = "pm squad wake stopped before it reported" + (
            " (exit status %d)" % rc if isinstance(rc, int) and rc >= 0
            else " (signal %d)" % -rc if isinstance(rc, int) else "")
    if rec.get("log_error"):
        return why + "; its output could not be written to " + \
            rec["log_error"]
    tail = _log_tail(rec)
    if tail:
        return "%s: %s (more in %s)" % (why, tail.rstrip("."), rec["log"])
    if stuck:
        return "%s; its log is %s" % (why, rec.get("log"))
    return why + " and wrote nothing (it may have been killed); its log " \
        "is " + str(rec.get("log"))


def _fail_pending(conn, project, sq, rec, why):
    """Record a pending wake's failure, once: the row is dropped and the
    event logged in one transaction, only by whoever still finds it."""
    with db.write_tx(conn):
        if not _drop(conn, project, sq["name"], rec["token"]):
            return False
        if _reported(conn, project, sq, rec):
            return False
        mark = sm.reads(conn, sq["id"])[sm.LEAD]
        left = [m["id"] for m in sm.unread(conn, project, sq["name"], sm.LEAD)
                if m["id"] <= (rec.get("upto") or 0)]
        if not left or mark >= (rec.get("upto") or 0):
            return False    # read meanwhile: nothing waits on this wake
        db.log_event(conn, project, WAKE_KIND, None, {
            "squad": sq["name"], "squad_id": sq["id"], "ok": False,
            "by": "kick", "first": left[0], "upto": left[-1], "why": why,
            "after": _last_message_id(conn, sq)})
    return True


def settle(conn, project, sq, now=None):
    """If a wake kick() started died before it reported (its process is
    gone, or never ran, :data:`WAKE_GRACE_S` after it started; or it is
    still running after :data:`WAKE_MAX_S`), record its failure in the
    thread, once. Returns True when it did. Never raises."""
    try:
        rec = pending(conn, project, sq["name"])
        if not rec or not rec.get("token"):
            return False
        age = (time.time() if now is None else now) - float(rec.get("t") or 0)
        if age < WAKE_GRACE_S:
            return False
        if _reported(conn, project, sq, rec):
            with db.write_tx(conn):
                _drop(conn, project, sq["name"], rec["token"])
            return False
        alive, rc = _waker(rec)
        stuck = age >= WAKE_MAX_S
        if alive is not False and not stuck:
            return False
        cur = squads.get_squad(conn, project, sq["name"]) or sq
        sr = _sr()
        lead = sr.lead_check(cur.get("lead_pid"), sr.lead_exit_file(
            cur, sr.read_state(project, cur["name"]))) \
            if cur.get("status") == "running" else False
        if lead is None:
            return False    # ps gave no answer: the next reader asks again
        if lead:
            with db.write_tx(conn):  # started some other way: no failure
                _drop(conn, project, sq["name"], rec["token"])
            return False
        return _fail_pending(conn, project, sq, rec,
                             _lost_why(rec, rc, stuck))
    except Exception:  # noqa: BLE001 - the thread still shows
        return False


# ---------------------------------------------------------------- wake

RIGHTS = (sm.YOU, sm.PM, sm.LEAD)


def _check_rights(ctx, name):
    c = sm.caller(ctx.conn, ctx.project)
    who = sm.role_for(c, name)
    if who not in RIGHTS:
        raise sm.Refused("`pm squad wake` is for you, the PM or the lead of "
                         "squad %s, and this is %s" % (name, c["who"]))
    return who


def _resume_args(message, run_extra):
    import argparse
    return argparse.Namespace(message=message, model=None, max_turns=None,
                              budget=None, no_budget=False, trust=None,
                              allow=[], dry_run=False, run_extra=run_extra)


def resume_message(ctx, name, text):
    sr = _sr()
    busy = sr.squad_in_progress(ctx.conn, ctx.project, name)
    tail = (sr.cut_off_message(name, busy) if busy
            else sr.DEFAULT_RESUME_MESSAGE.format(name=name))
    return "%s\n\n%s\n\n%s" % (WAKE_HEAD.format(name=name), text, tail)


def wake(ctx, name, by=None, tries=BUSY_TRIES, sleep=None):
    """Resume squad ``name``'s stopped lead with its unread messages
    (12.2). Returns ``{squad, woken, state, why, run?, messages?}``."""
    import time
    sleep = sleep or time.sleep
    sr = _sr()
    sq = sm.get(ctx.conn, ctx.project, name)
    name = sq["name"]
    out = {"squad": name, "woken": False}

    def done(why, state=None):
        out["why"] = why
        out["state"] = state or lead_state(ctx.conn, ctx.project,
                                           squads.get_squad(
                                               ctx.conn, ctx.project, name))
        return out

    if sq.get("archived"):
        # Never woken until restored (README_AGENTS.md, "Archiving a
        # squad"); the claim below checks it again.
        return done(squads.archived_text(name))
    if not sm.unread(ctx.conn, ctx.project, name, sm.LEAD):
        return done("nothing new for the lead")
    if not sq.get("lead_session"):
        return done("the squad's lead was never launched: pm squad launch "
                    "%s puts the messages in its first prompt" % name)
    for i in range(max(1, tries)):
        st = sr.read_state(ctx.project, name)
        alive = (sr.lead_check(sq.get("lead_pid"), sr.lead_exit_file(sq, st))
                 if sq["status"] == "running" else False)
        if alive is not None:
            break
        if i + 1 < tries:
            sleep(BUSY_SLEEP)
        sq = squads.get_squad(ctx.conn, ctx.project, name)
    if alive:
        return done("the lead is running: it reads them between tasks",
                    "running")
    unread = sm.unread(ctx.conn, ctx.project, name, sm.LEAD)
    first, upto = unread[0]["id"], unread[-1]["id"]
    if alive is None:
        why = (sr.BUSY_TEXT % (name, sq.get("lead_pid"))) + \
            ", %d times" % max(1, tries)
        _log_failed(ctx, sq, by, first, upto, why)
        return done(why)
    gone = _folder_gone(st, name)
    if gone:
        _log_failed(ctx, sq, by, first, upto, gone[0], fix=gone[1], cause=gone[2])
        return done(gone[0])
    try:
        sr._refuse_if_running(ctx, sq)
    except cli.PMError as e:
        # Launched meanwhile (it is running now), or ps failed this time.
        if lead_state(ctx.conn, ctx.project, squads.get_squad(
                ctx.conn, ctx.project, name), ttl=0) == "running":
            return done("the lead is running: it reads them between tasks",
                        "running")
        _log_failed(ctx, sq, by, first, upto, str(e))
        return done(str(e))
    try:
        with sr._claim(ctx, sq):
            # Claimed for this prompt (pmtool.squad_claim): the woken
            # lead's first commands don't show them again while it starts;
            # confirmed once it started, released if it couldn't be.
            p = squad_claim.take(ctx.conn, ctx.project, name,
                                 by=squad_claim.WAKE)
            if not p["messages"]:
                if p["held"] and p["held"].get("n"):
                    return done("its new messages are being shown by "
                                "another pm process (pid %s) right now"
                                % p["held"].get("pid"))
                return done("nothing new for the lead", "stopped")
            first, upto = p["messages"][0]["id"], p["upto"]
            delivered = {"first": first, "upto": upto, "by": by}
            try:
                info, _text = sr._resume(
                    ctx, sq, _resume_args(resume_message(ctx, name,
                                                         p["text"]),
                                          {"delivered": delivered}),
                    sq["lead_session"])
            except BaseException:
                squad_claim.release(p, ctx.conn)
                raise
            squad_claim.confirm(p, ctx.conn)
            after = _last_message_id(ctx.conn, sq)
            db.log_event(ctx.conn, ctx.project, WAKE_KIND, None, {
                "squad": name, "squad_id": sq["id"], "ok": True, "by": by,
                "first": first, "upto": upto, "after": after,
                "run": info.get("pid")})
    except db.Conflict as e:
        held = getattr(e, "info", None)
        if held and held.get("long"):
            # Stuck, not under way: said in the thread with the command
            # that stops it (launch_claim.LONG_S).
            # Another message alone won't help while it holds the claim:
            # the notice, its top line and the Squads row say what will
            # (launch_claim.retry_text, the event's fix; cause "stuck").
            why = launch_claim.wake_text(held)
            _log_failed(ctx, sq, by, first, upto, why,
                        fix=launch_claim.retry_text(held, name),
                        cause="stuck", command=held["stop"])
            return done("another launch of this squad has held its claim "
                        "for too long: %s" % e)
        return done("another launch of this squad is under way: %s" % e,
                    "waking")
    except Exception as e:  # noqa: BLE001 - any failure is said (12.8)
        why = str(e.args[0] if isinstance(e, KeyError) and e.args else e) \
            or type(e).__name__
        _log_failed(ctx, sq, by, first, upto, why)
        return done(why)
    out.update({"woken": True, "run": info.get("pid"),
                "messages": [first, upto], "state": "running",
                "why": None})
    return out


def _folder_gone(st, name):
    """``(why, fix, cause)`` when the folder the lead's last run worked in is
    gone (a removed worktree) or was never recorded: ``claude --resume``
    finds a session only from its own folder, and the lead must not carry
    on in another checkout. None when it is there."""
    cwd = st.get("cwd")
    if cwd and os.path.isdir(cwd):
        return None
    if cwd:
        why = ("the folder its last run worked in, %s, is gone (a removed "
               "worktree?), and its session can only be resumed from there"
               % cwd)
    else:
        why = ("pm has no record of the folder its last run worked in, and "
               "its session can only be resumed from there")
    fix = ("pm squad launch %s, run in the squad's checkout, starts a new "
           "lead with them in its first prompt%s" % (
               name, " (or recreate that folder and run pm squad wake %s)"
               % name if cwd else ""))
    return why, fix, "folder_gone" if cwd else "folder_unknown"


def _log_failed(ctx, sq, by, first, upto, why, fix=None, cause=None,
                command=None):
    data = {"squad": sq["name"], "squad_id": sq["id"], "ok": False,
            "by": by, "first": first, "upto": upto, "why": why,
            "after": _last_message_id(ctx.conn, sq)}
    if fix:
        data["fix"] = fix
    if command:
        data["command"] = command
    if cause:
        data["cause"] = cause
    db.log_event(ctx.conn, ctx.project, WAKE_KIND, None, data)


# ---------------------------------------------------------------- after a run

def took_a_turn(log, offset=0):
    """Whether the lead's log has an assistant turn of the lead itself
    after byte ``offset`` (where its run began): a Claude lead's
    ``assistant`` line, or an item a Codex lead completed
    (``squad_lead_codex.took_a_turn``)."""
    from pmtool import squad_lead_codex
    if squad_lead_codex.took_a_turn(log, offset):
        return True
    sr = _sr()
    try:
        with open(log, "rb") as f:
            f.seek(int(offset or 0))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except (OSError, ValueError, TypeError):
        return False
    return any(ev.get("type") == "assistant" and
               not ev.get("parent_tool_use_id") for ev in sr._events(lines))


# A resumed lead that stopped at a cap before its first turn: said as the
# cap, as pm squad ps says it (squad_runtime.STOP_TEXT), not "exit status 0".
CAP_TEXT = {"budget": "stopped at its budget cap",
            "max_turns": "stopped at its turn cap"}
CAP_FLAG = {"budget": "--budget", "max_turns": "--max-turns"}


def _cap_value(cap, v):
    """``v`` as cap ``cap``'s stored value, or None when it isn't one."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
        return None
    if cap == "max_turns" and v != int(v):
        return None
    return v


def raise_cap_command(name, caps, budget=None, max_turns=None, qa_cap=None):
    """The command that resumes squad ``name``'s lead with each cap in
    ``caps`` (``budget``, ``max_turns`` or both) raised to twice the
    stored value it stopped at (``budget`` in USD, ``max_turns`` in
    turns), written so Copy can run it as it is: ``pm squad resume web
    --budget 40`` for a $20 cap, ``--max-turns 800`` for 400 turns, the
    name shell-quoted when it needs it. None when a cap's value is unknown
    (none stored): there is then no number to write, and the caller words
    it with :func:`raise_cap_words`. One function for the Squads row's cap
    note (squad_actions.controls) and the thread's failed-wake notice
    (:func:`after_run`).

    ``qa_cap``: the project's QA cap when ``name`` is a QA squad
    (:func:`pmtool.qa.lead_budget`). No budget command goes past it, since
    an agent's would be refused (:func:`pmtool.qa.launch_gate`): twice the
    stored value up to the cap, and None when the run already had the cap
    (the user raises it: :func:`qa_cap_words`)."""
    import shlex
    parts = ["pm", "squad", "resume", shlex.quote(str(name))]
    for cap in CAP_FLAG:
        if cap not in caps:
            continue
        v = _cap_value(cap, budget if cap == "budget" else max_turns)
        if v is None:
            return None
        if cap == "budget":
            more = v * 2
            if qa_cap is not None:
                if v >= qa_cap:
                    return None
                more = min(more, qa_cap)
            parts += [CAP_FLAG[cap], _sr().budget_text(more).lstrip("$")]
        else:
            parts += [CAP_FLAG[cap], "%d" % (int(v) * 2)]
    return " ".join(parts)


def raise_cap_words(caps):
    """``a higher --budget`` (and/or ``--max-turns``): what to pass when
    :func:`raise_cap_command` has no number to write."""
    return "a higher " + " and ".join(CAP_FLAG[c] for c in CAP_FLAG
                                      if c in caps)


def qa_cap_words(name, qa_cap):
    """What raises a QA squad's lead that stopped at the project's QA cap
    (``qa_cap``, USD): only the user, in Settings > Project > QA budget;
    then a resume with no budget flag runs at the new cap. Names no
    command an agent would be refused (pmtool/qa.py, launch_gate)."""
    import shlex
    return ("the QA cap (%s a run) is the user's to raise, in Settings > "
            "Project > QA budget; then pm squad resume %s, with no budget "
            "flag, runs it at the new cap"
            % (_sr().budget_text(qa_cap), shlex.quote(str(name))))


def stop_text(conn, project, name, reason, budget=None):
    """Why squad ``name``'s lead stopped (``reason``, a
    :data:`squad_runtime.STOP_REASONS` value), as ``pm squad ps``, ``pm
    status --squads`` and the rollup's ``resume_reason`` say it:
    :data:`squad_runtime.STOP_TEXT`, except a QA squad's lead at its
    budget cap, which never says "pass a higher --budget" past the QA
    cap (an agent's would be refused, pmtool/qa.py launch_gate): the
    command up to the cap (:func:`raise_cap_command`, as the thread's
    notice and the Squads row's cap note), or, at the cap, that the user
    raises it (:func:`qa_cap_words`). ``budget``: the run's stored cap
    (the state file's, read when None). Reads only for a budget stop."""
    sr = _sr()
    text = sr.STOP_TEXT.get(reason, reason)
    if reason != "budget" or conn is None:
        return text
    from pmtool import qa
    qa_cap = qa.lead_budget(conn, project, name)
    if qa_cap is None:
        return text
    if budget is None:
        budget = sr.read_state(project, name).get("budget")
    command = raise_cap_command(name, ["budget"], budget=budget,
                                qa_cap=qa_cap)
    if command:
        return ("stopped at the budget cap (%s raises it; no agent passes "
                "more than the QA cap of %s a run)"
                % (command, sr.budget_text(qa_cap)))
    return "stopped at the budget cap: " + qa_cap_words(name, qa_cap)


def cap_reached(log, offset=0):
    """``budget`` or ``max_turns`` when the lead's log has, after byte
    ``offset``, a ``result`` event saying the run stopped at that cap;
    else None."""
    sr = _sr()
    try:
        with open(log, "rb") as f:
            f.seek(int(offset or 0))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except (OSError, ValueError, TypeError):
        return None
    found = None
    for ev in sr._events(lines):
        if ev.get("type") == "result":
            found = ev
    if found is None:
        return None
    why = sr.stop_reason(sr._result_summary(found))
    return why if why in CAP_TEXT else None


@db.atomic
def give_back(conn, project, name, first, upto):
    """The lead's mark goes back to just before ``first``, when it is
    still within ``first..upto`` (what a run that never took a turn was
    given): the one case a mark moves back (section 12.4)."""
    sq = sm.get(conn, project, name)
    mark = sm.reads(conn, sq["id"])[sm.LEAD]
    if not first or mark < first or mark > upto:
        return False
    conn.execute("UPDATE squad_reads SET last_read = ?, updated = ? WHERE"
                 " squad_id = ? AND reader = ?",
                 (first - 1, db.now(), sq["id"], sm.LEAD))
    return True


RECORDING_POLL_S = 0.1


def wait_recorded(conn, project, name, poll=None):
    """Wait while another live pm process holds squad ``name``'s launch
    claim: the launch, resume or wake that started the run that just
    ended records it (the run in the state file, the squad's lead pid)
    and moves the lead's mark only after the lead started, all under the
    claim. A lead that ends at once (a cap before its first turn) can
    end before that. Ends when the claim goes or stops counting
    (:func:`launch_claim.fresh`: its holder died, or :data:`TTL_S`), and
    at the latest after :data:`TTL_S` seconds of waiting by the monotonic
    clock, which a machine sleep does not move (a live holder's claim
    counts past :data:`TTL_S` of wall clock); returns True when it
    waited."""
    k = launch_claim.key("squad", name)
    waited = False
    end = time.monotonic() + launch_claim.TTL_S
    while True:
        try:
            held = launch_claim._read(conn, project, k)
        except Exception:  # noqa: BLE001 - judge on what is recorded
            return waited
        if held is None or held.get("pid") == os.getpid() or \
                not launch_claim.fresh(held) or time.monotonic() > end:
            return waited
        waited = True
        time.sleep(poll or RECORDING_POLL_S)


def after_run(ctx, name, exit_file):
    """The lead's wrapper ran this once the lead's process ended (12.4)."""
    sr = _sr()
    sq = sm.get(ctx.conn, ctx.project, name)
    name = sq["name"]
    if wait_recorded(ctx.conn, ctx.project, name):
        sq = sm.get(ctx.conn, ctx.project, name)
    st = sr.read_state(ctx.project, name)
    run = next((r for r in st.get("runs") or []
                if r.get("exit_file") == exit_file), None)
    out = {"squad": name, "woken": False, "after_run": exit_file}
    if run is None:
        return dict(out, why="not a run of this squad's lead",
                    state=lead_state(ctx.conn, ctx.project, sq))
    ex = sr.exit_record(exit_file)
    d = run.get("delivered")
    if d and not took_a_turn(st.get("log") or "", run.get("offset", 0)):
        cap = cap_reached(st.get("log") or "", run.get("offset", 0))
        exit_line = sr.exit_text(ex) or "no exit record"
        fix = command = None
        if cap:
            why = ("its session %s before it took a turn (%s)"
                   % (CAP_TEXT[cap], exit_line))
            # The caps this run had (squad_runtime._run stores them).
            from pmtool import qa
            qa_cap = qa.lead_budget(ctx.conn, ctx.project, name) \
                if cap == "budget" else None
            command = raise_cap_command(name, [cap], budget=st.get("budget"),
                                        max_turns=st.get("max_turns"),
                                        qa_cap=qa_cap)
            if command:
                fix = ("%s resumes it with a higher cap, and it reads them "
                       "at its first pm command" % command)
            elif qa_cap is not None:
                # At the QA cap: no agent goes past it (qa.launch_gate).
                fix = ("%s, and it reads them at its first pm command"
                       % qa_cap_words(name, qa_cap))
            else:
                fix = ("pm squad resume %s with %s resumes it, and it reads "
                       "them at its first pm command"
                       % (name, raise_cap_words([cap])))
        else:
            why = "its session ended before it took a turn (%s)" % exit_line
        if give_back(ctx.conn, ctx.project, name, d["first"], d["upto"]):
            _log_failed(ctx, sq, AFTER_RUN, d["first"], d["upto"], why,
                        fix=fix, cause=cap, command=command)
        return dict(out, why=why, state=lead_state(ctx.conn, ctx.project,
                                                   sq))
    if ex.get("signal") or any(ex.get("signals_received") or ()):
        return dict(out, why="the lead was stopped on purpose",
                    state=lead_state(ctx.conn, ctx.project, sq))
    if sq.get("lead_pid") != run.get("pid"):
        return dict(out, why="a newer run of the lead started",
                    state=lead_state(ctx.conn, ctx.project, sq))
    return dict(wake(ctx, name, by=AFTER_RUN), after_run=exit_file)


# ---------------------------------------------------------------- command

def cmd_wake(ctx, args):
    # The pending wake this process is, when kick() started it (12.8); not
    # passed on to the lead it starts.
    token = os.environ.pop(TOKEN_ENV, None)
    ctx.require_project()
    sq = sm.get(ctx.conn, ctx.project, args.name)
    by = _check_rights(ctx, sq["name"])
    if not args.after_run:
        squads.refuse_if_archived(sq)
    if args.after_run:
        out = after_run(ctx, sq["name"], args.after_run)
    elif token and stopped_on_purpose(ctx.conn, ctx.project, sq["name"]):
        # Started by a message, and the lead was stopped meanwhile.
        out = {"squad": sq["name"], "woken": False, "why": "the lead was "
               "stopped on purpose and stays stopped until it is resumed",
               "state": "stopped"}
    else:
        out = wake(ctx, sq["name"], by=by)
    # Done: it reported (an event) or had nothing to do. A wake that
    # raised leaves the row, and settle() says what its log says.
    clear_pending(ctx.conn, ctx.project, sq["name"], token)
    if out.get("woken"):
        text = ("woke the lead of squad %s with %s (pid %s)"
                % (sq["name"], _range(*out["messages"]), out["run"]))
    else:
        text = "the lead of squad %s was not woken: %s" % (sq["name"],
                                                      out.get("why"))
    return out, text


def register(ssub):
    p = cli.add_command(ssub, "wake", cmd_wake,
                        "resume a stopped squad lead with the messages it "
                        "hasn't read (the write path runs it)")
    p.add_argument("name")
    p.add_argument("--after-run", dest="after_run", metavar="EXIT_FILE",
                   help="run by the lead's wrapper when that run ended")


# ---------------------------------------------------------------- needs you

def questions_line(qs, user=True):
    """The leads' questions to the user, for ``pm status`` and ``pm
    orient``; each question (a lead's words) quoted when an agent reads
    it (``user`` False; :mod:`pmtool.ref_fence`)."""
    if not qs:
        return ""
    from pmtool import ref_fence
    return ("Questions from squad leads for you: %s; answer with pm squad "
            "answer NAME or on the squad's page" % "; ".join(
                "%s (round %s: %s)" % (q["squad"], q["round"], "; ".join(
                    ref_fence.quote(x.get("question", ""), user=user)
                    for x in q["questions"]))
                for q in qs))


def add_questions(ctx, data, exists, lines, user=True):
    """``squad_questions`` (``needs_you()``) and its line, for ``pm
    status`` and ``pm orient``; no key when no question was ever asked in
    the project."""
    if not exists:
        return
    try:
        # One statement in the usual case (no question was ever asked);
        # the key is left out then, so the output is as before.
        if ctx.conn.execute("SELECT 1 FROM squad_messages WHERE project = ?"
                            " AND kind = 'question' LIMIT 1",
                            (ctx.project,)).fetchone() is None:
            return
        qs = sm.needs_you(ctx.conn, ctx.project)
    except Exception:  # noqa: BLE001 - the status still shows
        return
    data["squad_questions"] = qs
    line = questions_line(qs, user=user)
    if line:
        lines.append(line)


def for_pm(conn, project):
    """needs_pm's ``squads`` kind: squads whose lead wrote messages the
    PM hasn't read, ``[{squad, unread, first, last}]`` (archived squads
    left out). One statement when there is none, three otherwise."""
    rows = conn.execute(
        "SELECT s.name AS squad, COUNT(*) AS n, MIN(m.id) AS first,"
        " MAX(m.id) AS last FROM squad_messages m"
        " JOIN squads s ON s.id = m.squad_id"
        " LEFT JOIN squad_reads r ON r.squad_id = m.squad_id AND"
        " r.reader = 'pm'"
        " WHERE m.project = ? AND m.author = 'lead' AND"
        " m.id > COALESCE(r.last_read, 0)"
        " GROUP BY s.name ORDER BY MIN(m.id)", (project,)).fetchall()
    if not rows:
        return []
    gone = {s["name"] for s in squads.list_squads(conn, project,
                                                   archived="only")}
    return [{"squad": r["squad"], "unread": r["n"], "first": r["first"],
             "last": r["last"]} for r in rows if r["squad"] not in gone]
