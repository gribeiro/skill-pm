"""Starting, stopping and resuming a squad's lead from the board, as you
(the user): ``pmtool/routes/squad_actions.py`` is the API, README_AGENTS.md
"Launching leads" the contract.

Each action runs the CLI's own command in this process
(:func:`squad_runtime.cmd_launch`, ``cmd_resume``, ``cmd_stop``), so the
guards, the launch claim (:mod:`pmtool.launch_claim`) and the refusal
sentences are the CLI's. It runs in a thread of its own, so the request
answers at once with "starting" and the page reads what happened from the
squad's row (``lead_action``).

One board action per squad at a time: a "board action" record (a prefs
row, key ``launch.board.<name>``: pm's internal keys, no migration) is
written in one :func:`db.write_tx` only when no board action, no launch
claim (``pm squad launch|resume|wake`` under way) and no pending wake
(a message just woke the lead) is there; the loser is refused with the
first one's state. The thread drops the record and logs one
``squad_board`` event (``source: local-board``) with the result, in one
transaction; ``device`` names the network device that asked
(:func:`pmtool.lan_rules.public`), when one did. A record whose thread is gone (the board stopped or
restarted meanwhile) is settled by the next reader, once, the same way.

Standard library only.
"""

import argparse
import os
import socket
import threading
import time
import uuid

from pmtool import db, launch_claim, squads

KIND = "squad_board"          # the event every action logs
SOURCE = "local-board"
ACTIONS = ("start", "stop", "resume")
DOING = {"start": "starting", "resume": "starting", "stop": "stopping"}
DONE = {"start": "running", "resume": "running", "stop": "stopped"}
MESSAGE_MAX = 2000            # characters of a resume message
EARLY_S = 2.0                 # a lead that exits this soon failed to start
# A record older than this whose process is not this one counts as lost:
# a launch claim's life plus pm squad stop's longest wait.
STALE_S = launch_claim.TTL_S + 30
BOOT = uuid.uuid4().hex       # this process's board actions
_RUNNING = {}                 # token -> thread, this process's actions
_LOCK = threading.Lock()

# What a stop does, said before (the route's doc, README_AGENTS.md) and
# after it (the result's text).
STOP_SAYS = ("Asks the lead to stop (SIGINT, then SIGTERM and SIGKILL if it "
             "doesn't). Its workers' uncommitted work stays in their "
             "worktrees, and tasks in progress stay in progress: the squad "
             "then shows them as cut off, with a resume to restart them.")
RESUME_HEAD = ("The user resumed you from the board with this message. "
               "Take it into account, then carry on.")


class Busy(Exception):
    """Another start or stop of this lead is under way; ``.action`` is
    its state (or None when it isn't a board action); ``.held`` the launch
    claim's holder (:func:`launch_claim.held_info`) when that is what
    blocks it."""

    def __init__(self, text, action=None, held=None):
        super().__init__(text)
        self.action = action
        self.held = held


# ---------------------------------------------------------------- record

def _key(name):
    return launch_claim.key("board", name)


def record(conn, project, name):
    """The board action under way for squad ``name``, or None."""
    return launch_claim._read(conn, project, _key(name))


def _put(conn, project, name, rec):
    import json
    conn.execute(
        "INSERT INTO prefs (scope, project, key, value, updated) VALUES "
        "('project', ?, ?, ?, ?) ON CONFLICT (scope, project, key) DO "
        "UPDATE SET value = excluded.value, updated = excluded.updated",
        (project, _key(name), json.dumps(rec, sort_keys=True), db.now()))


def _drop(conn, project, name, token):
    return conn.execute(
        "DELETE FROM prefs WHERE scope = 'project' AND project = ? AND key = ?"
        " AND json_extract(value, '$.token') = ?",
        (project, _key(name), token)).rowcount


def live(rec, now=None):
    """Whether board action ``rec`` is still under way: this process's
    thread is running it, or another process that is still alive started
    it less than :data:`STALE_S` ago."""
    if not rec or not rec.get("token"):
        return False
    if rec.get("boot") == BOOT:
        with _LOCK:
            return rec["token"] in _RUNNING
    try:
        age = (time.time() if now is None else now) - float(rec.get("t"))
    except (TypeError, ValueError):
        return False
    if not 0 <= age < STALE_S:
        return False
    if rec.get("host") == socket.gethostname():
        return launch_claim._pid_alive(rec.get("pid"))
    return True


def in_progress(rec):
    """The page's view of a board action under way."""
    verb = DOING[rec["action"]]
    return {"action": rec["action"], "state": verb, "ok": None,
            "started": rec.get("started"), "finished": None,
            "source": SOURCE,
            "text": "%s the lead." % verb.capitalize()}


def _look(conn, project, sq):
    """The squad's launch claim as read before the write lock, with what
    ``ps`` says of its holder (:func:`launch_claim.look`). ``ps`` is never
    asked under the lock."""
    return launch_claim.look(conn, project, launch_claim.key("squad",
                                                             sq["name"]))


def _other_start(conn, project, sq, look=None):
    """``(why, held)``: why a start that isn't the board's blocks this
    one, or None: a launch claim (``pm squad launch|resume|wake``; then
    ``held`` is its :func:`launch_claim.held_info`) or a wake that a
    message started and that hasn't reported yet. ``look``:
    :func:`_look`, read before the lock."""
    from pmtool import squad_reach
    held = launch_claim._read(conn, project, launch_claim.key("squad",
                                                              sq["name"]))
    # Under the lock: judged with what look saw, never asking ps.
    info = launch_claim.judged(held, look)
    if info is not None:
        return launch_claim.busy_text("squad", sq["name"], held, info), info
    pend = squad_reach.pending(conn, project, sq["name"])
    if pend and squad_reach._pending_open(
            pend, squad_reach._wake_events(conn, project, sq)):
        return ("the lead of squad %s is being woken by a message (pm squad "
                "wake, since %s); nothing was started"
                % (sq["name"], pend.get("started"))), None
    return None, None


def begin(conn, project, sq, action, device=None):
    """Write the board action record for ``action`` on squad ``sq``
    (``device``: the network device that asked, or None); raises
    :class:`Busy` (nothing written) when one is under way."""
    from pmtool import squad_reach
    squad_reach.settle(conn, project, sq)  # a wake that died: said first
    settle(conn, project, sq["name"])
    rec = {"token": uuid.uuid4().hex, "boot": BOOT, "action": action,
           "t": time.time(), "started": db.now(), "host": socket.gethostname(),
           "pid": os.getpid()}
    if device:
        rec["device"] = device
    # Counted as this process's running action before it is written: a
    # request of this process that reads it meanwhile sees it live.
    with _LOCK:
        _RUNNING[rec["token"]] = None
    look = _look(conn, project, sq)
    try:
        _write(conn, project, sq, rec, look)
    except BaseException:
        with _LOCK:
            _RUNNING.pop(rec["token"], None)
        raise
    return rec


def _write(conn, project, sq, rec, look=None):
    with db.write_tx(conn):
        cur = record(conn, project, sq["name"])
        if cur is not None and cur.get("token") != rec["token"] and \
                live(cur):
            raise Busy("the lead of squad %s is already %s from the board "
                       "(since %s); nothing new was done"
                       % (sq["name"], DOING.get(cur.get("action"), "busy"),
                          cur.get("started")), in_progress(cur))
        why, held = _other_start(conn, project, sq, look)
        if why:
            raise Busy(why, held=held)
        rec["event"] = conn.execute("SELECT COALESCE(MAX(id), 0) FROM "
                                    "events").fetchone()[0]
        _put(conn, project, sq["name"], rec)


def _finish(conn, project, name, rec, data):
    """Drop ``rec`` and log the action's ``squad_board`` event, in one
    transaction; the event id."""
    data = dict(data, squad=name, action=rec["action"], source=SOURCE,
                by="you", started=rec.get("started"))
    if rec.get("device"):
        data["device"] = rec["device"]
    with db.write_tx(conn):
        _drop(conn, project, name, rec["token"])
        return db.log_event(conn, project, KIND, None, data)


LEAD_KINDS = ("squad_launch", "squad_resume", "squad_stop", "squad_exit",
              "squad_wake")


def settle(conn, project, name):
    """If squad ``name`` has a board action record whose thread is gone,
    log what became of it, once (a lead start or stop recorded since it
    began counts as done). True when it did. Never raises."""
    try:
        rec = record(conn, project, name)
        if not rec or not rec.get("token") or live(rec):
            return False
        with db.write_tx(conn):
            cur = record(conn, project, name)
            if not cur or cur.get("token") != rec.get("token") or live(cur):
                return False
            want = ("squad_stop", "squad_exit") if rec.get("action") == \
                "stop" else ("squad_launch", "squad_resume")
            row = conn.execute(
                "SELECT data FROM events WHERE project = ? AND id > ? AND"
                " kind IN (%s) AND json_extract(data, '$.squad') = ? ORDER BY"
                " id DESC LIMIT 1" % ",".join("?" * len(want)),
                (project, rec.get("event") or 0) + want + (name,)).fetchone()
            if row is not None:
                import json
                d = json.loads(row[0] or "{}")
                out = {"ok": True, "state": DONE.get(rec.get("action")),
                       "pid": d.get("pid"), "session": d.get("session"),
                       "text": done_text(rec.get("action"), d)}
            else:
                out = dict(failed("lost", None, name, rec.get("action")),
                           ok=False, state="failed")
            _drop(conn, project, name, rec["token"])
            data = dict(out, squad=name, action=rec.get("action"),
                        source=SOURCE, by="you", started=rec.get("started"))
            if rec.get("device"):
                data["device"] = rec["device"]
            db.log_event(conn, project, KIND, None, data)
        return True
    except Exception:  # noqa: BLE001 - the row still shows
        return False


# ---------------------------------------------------------------- words

def done_text(action, d):
    if action == "stop":
        if d.get("was_running") is False:
            return ("The lead was not running; it is marked stopped. Nothing "
                    "else changed.")
        return "Stopped the lead. " + STOP_SAYS.split(". ", 1)[1]
    return "The lead is running%s." % (" (pid %s)" % d["pid"]
                                        if d.get("pid") else "")


def failed(reason, why, name, action, held=None):
    """``{reason, why, text, fix}`` for a failure: ``why`` is the CLI's
    sentence, ``text`` says it for the page, ``fix`` is the command to run
    in a terminal when there is one. ``held``: for ``busy``, the launch
    claim's holder (:func:`launch_claim.held_info`), which the page then
    names, with how to stop it when it looks stuck."""
    from pmtool import pm_gate
    if reason == "busy" and held:
        text, fix = launch_claim.page_text(held)
        return {"reason": reason, "why": why, "text": text, "fix": fix}
    text, fix = {
        "archived": ("This squad is archived, so its lead can't be started. "
                     "Restore it first.", "pm squad restore %s" % name),
        "running": ("The lead is already running. Stop it first to start it "
                    "again.", None),
        "unknown": ("The computer is too busy to tell whether the lead is "
                    "running, so nothing was done. Try again in a minute.",
                    None),
        "busy": ("Another start of this lead was already under way (by the "
                 "PM, a message to the squad or another tab), so nothing new "
                 "was started. Wait a moment, then look again.", None),
        "no_claude": ("The claude command is not installed on this computer "
                      "(or the board can't find it), so the lead can't run. "
                      "Install Claude Code, restart the board, then try "
                      "again.", None),
        "no_codex": (pm_gate.LEAD_NO_CODEX_PAGE, None),
        "no_goal": ("The squad has no goal, and a lead needs one. Give it a "
                    "goal in a terminal, then start it.",
                    'pm squad update %s --goal "..."' % name),
        "no_session": ("This lead was never started, so there is nothing to "
                       "resume. Use Start instead.", None),
        "folder": ("The folder the lead last worked in is gone, and its "
                   "session can only be resumed from there. Start a new "
                   "lead instead.", None),
        "no_repo": ("The board doesn't know where this project's checkout "
                    "is, so it can't start the lead there. Start it once "
                    "from a terminal in the checkout.",
                    "pm squad launch %s" % name),
        "not_lead": ("The process recorded for this lead is not the lead any "
                     "more, so nothing was stopped. Clear the record in a "
                     "terminal, then try again.",
                     "pm squad update %s --clear-lead --status stopped"
                     % name),
        "stuck": ("The lead did not stop, even after SIGINT, SIGTERM and "
                  "SIGKILL. Look at it in a terminal.", "pm squad ps"),
        "exited": ("The lead stopped right after it started. Its log may say "
                   "why.", "pm squad logs %s" % name),
        "plugin": ("A plugin refused it.", None),
        "other_db": ("This board serves another database than pm's own, so "
                     "it can't start leads. Start it from a terminal.",
                     "pm squad %s %s" % ("launch" if action == "start"
                                         else action, name)),
        "lost": ("The board stopped before this finished (it may have "
                 "restarted). Check the squad's state and try again.", None),
    }.get(reason, ("It didn't work: %s." % (why or "unknown error")
                   .rstrip("."), None))
    if reason in ("exited", "plugin") and why:
        text = "%s %s." % (text, why[0].upper() + why[1:].rstrip("."))
    return {"reason": reason, "why": why, "text": text, "fix": fix}


def classify(e):
    """The reason code of a CLI refusal ``e`` (an exception)."""
    from pmtool import squad_runtime as sr
    msg = str(e.args[0] if isinstance(e, KeyError) and e.args else e)
    if isinstance(e, squads.Archived) or (isinstance(e, db.Conflict) and
                                          "is archived" in msg):
        return "archived", msg
    if isinstance(e, db.Conflict):
        return "busy", msg
    if msg.startswith(sr.BUSY_TEXT.split("%r")[0]):
        return "unknown", msg
    for reason, part in (("running", "is already running (pid "),
                         ("no_goal", "no goal:"),
                         ("no_session", "has no lead session to resume"),
                         ("not_lead", "refusing to signal pid"),
                         ("stuck", "did not exit after"),
                         ("plugin", "refused by plugin")):
        if part in msg:
            return reason, msg
    if "claude executable" in msg and "not found" in msg:
        return "no_claude", msg
    if msg.startswith("codex executable ") and "not found" in msg:
        return "no_codex", msg
    return "error", msg


# ---------------------------------------------------------------- run

def _args(name, action, message=None):
    if action == "stop":
        return argparse.Namespace(name=name)
    # The board passes no flag: the stored ones apply (no cap unless one
    # was stored, the launch's model, turns and trust), and a QA squad's
    # lead runs at the project's QA cap: the board has no way past it
    # (pmtool/qa.py, launch_gate).
    return argparse.Namespace(name=name, goal=None, message=message,
                              model=None, max_turns=None, budget=None,
                              no_budget=False, trust=None, allow=[],
                              dry_run=False)


def resume_prompt(conn, project, name, message):
    """The resume prompt for the board's optional ``message``: None (the
    CLI's default, or its cut-off message when tasks are in progress, as
    ``needs_resume``'s command says), else the message after a fixed
    head, so it never starts with ``-``."""
    from pmtool import squad_runtime as sr
    busy = sr.squad_in_progress(conn, project, name)
    tail = (sr.cut_off_message(name, busy) if busy
            else sr.DEFAULT_RESUME_MESSAGE.format(name=name))
    if not message:
        return tail if busy else None
    return "%s\n\n%s\n\n%s" % (RESUME_HEAD, message.strip(), tail)


def _early_exit(info, name):
    """The failure of a lead that exited within :data:`EARLY_S` with a
    non-zero status, else None."""
    from pmtool import squad_runtime as sr
    exit_file = info.get("exit_file")
    deadline = time.monotonic() + EARLY_S
    while exit_file and time.monotonic() < deadline:
        if os.path.exists(exit_file):
            sr.pid_exists(info.get("pid"))  # reap our wrapper
            ex = sr.exit_record(exit_file)
            if ex and ex.get("returncode") not in (0, None) or \
                    (ex or {}).get("error"):
                line = None
                for x in sr._tail_lines(info.get("err") or "", 4096):
                    if x.strip():
                        line = x.strip()[:300]
                why = sr.exit_text(ex) or "it exited"
                return failed("exited", "%s%s" % (why, ": " + line if line
                                                  else ""), name, "start")
            return {"ended": True}
        time.sleep(0.1)
    return None


def _run(db_path, project, name, rec, repo, message, no_plugins):
    from pmtool import cli, squad_runtime as sr
    conn = db.connect(db_path)
    ctx = cli.Context(argparse.Namespace(project=project, repo=repo,
                                         json=True, no_plugins=no_plugins))
    ctx._conn = conn
    action = rec["action"]
    out = None
    try:
        try:
            if action == "stop":
                data, _text = sr.cmd_stop(ctx, _args(name, action))
                out = {"ok": True, "state": "stopped",
                       "pid": data.get("pid"),
                       "was_running": data.get("was_running"),
                       "signals": data.get("signals")}
                out["text"] = done_text("stop", out)
            else:
                fn = sr.cmd_launch if action == "start" else sr.cmd_resume
                msg = resume_prompt(conn, project, name, message) \
                    if action == "resume" else None
                info, _text = fn(ctx, _args(name, action, msg))
                out = _early_exit(info, name)
                ended = out is not None and out.pop("ended", False)
                if out:
                    out.update(ok=False, state="failed", pid=info.get("pid"))
                else:
                    out = {"ok": True, "state": "running",
                           "pid": info.get("pid"),
                           "session": info.get("session"),
                           "budget": info.get("budget")}
                    out["text"] = done_text(action, out)
                    if ended:
                        out["text"] = ("The lead started and ended at once "
                                       "(exit status 0). Its log says what "
                                       "it did.")
                        out["fix"] = "pm squad logs %s" % name
        except Exception as e:  # noqa: BLE001 - every failure is said
            reason, why = classify(e)
            out = dict(failed(reason, why, name, action,
                              held=getattr(e, "info", None)), ok=False,
                       state="failed")
        squads.clear_liveness_cache()
        _finish(conn, project, name, rec, out)
    finally:
        with _LOCK:
            _RUNNING.pop(rec["token"], None)
        conn.close()


def start(server, project, sq, action, message=None, device=None):
    """Begin ``action`` on squad ``sq`` as the board (``device``: the
    network device that asked, or None); returns ``(rec, thread)``. Raises :class:`Busy` (one is under way),
    :class:`squads.Archived`, or :class:`Refusal` for what is known before
    anything starts."""
    from pmtool import squad_reach, squad_runtime as sr
    name = sq["name"]
    if action != "stop":
        squads.refuse_if_archived(sq)
    conn = server.connect()
    try:
        if os.path.abspath(str(db.db_path())) != \
                os.path.abspath(str(server.db_path)):
            raise Refusal("other_db", None)
        st = sr.read_state(project, name)
        repo = None
        if action == "resume" and sq.get("lead_session"):
            gone = squad_reach._folder_gone(st, name)
            if gone:
                r = Refusal("folder", gone[0])
                r.fix = gone[1]
                raise r
            repo = st["cwd"]
        elif action == "start":
            repo = squad_reach.wake_repo(conn, project, st,
                                         getattr(server, "repo_hint", None))
            if repo is None:
                raise Refusal("no_repo", None)
        else:
            repo = st.get("cwd") or getattr(server, "repo_hint", None)
        rec = begin(conn, project, sq, action, device)
    finally:
        conn.close()
    try:
        return rec, _thread(server, project, name, rec, repo, message)
    except BaseException:
        with _LOCK:
            _RUNNING.pop(rec["token"], None)
        raise


def _thread(server, project, name, rec, repo, message):
    t = threading.Thread(target=_run, name="pm-squad-%s-%s" % (rec["action"], name),
                         args=(server.db_path, project, name, rec, repo,
                               message, bool(getattr(server, "no_plugins",
                                                     False))),
                         daemon=True)
    with _LOCK:
        _RUNNING[rec["token"]] = t
    t.start()
    return t


class Refusal(Exception):
    """Known before anything starts: ``reason`` and the CLI's ``why``."""

    def __init__(self, reason, why):
        super().__init__(why or reason)
        self.reason, self.why, self.fix = reason, why, None


# ---------------------------------------------------------------- read

def _latest(conn, project):
    """{squad: (id of its newest squad_board event, newest lead event id)}."""
    out = {}
    for kind, name, mx in conn.execute(
            "SELECT kind, json_extract(data, '$.squad'), MAX(id) FROM events"
            " WHERE project = ? AND kind IN (?, %s) GROUP BY kind,"
            " json_extract(data, '$.squad')" % ",".join("?" * len(LEAD_KINDS)),
            (project, KIND) + LEAD_KINDS):
        board, lead = out.get(name, (0, 0))
        if kind == KIND:
            board = max(board, mx)
        else:
            lead = max(lead, mx)
        out[name] = (board, lead)
    return out


def _board_state(conn, project):
    """``(_latest, _records, lead models)`` in one statement (the board
    polls the squads: its reads have a statement budget,
    tests/test_batch_reads.py); lead models: ``{squad: lead model}`` of
    :func:`pmtool.squad_lead_codex.stored_all`, read with the records."""
    import json
    from pmtool import squad_lead_codex as lc
    latest, recs, lead_rows = {}, {}, []
    for kind, name, mx, value in conn.execute(
            "SELECT kind, json_extract(data, '$.squad'), MAX(id), NULL FROM"
            " events WHERE project = ? AND kind IN (?, %s) GROUP BY kind,"
            " json_extract(data, '$.squad') UNION ALL SELECT NULL, key, NULL,"
            " value FROM prefs WHERE scope = 'project' AND project = ? AND"
            " (key LIKE ? OR key LIKE ?)" % ",".join("?" * len(LEAD_KINDS)),
            (project, KIND) + LEAD_KINDS + (project, _key("") + "%",
                                            lc.LIKE)):
        if kind is None and lc.is_key(name):
            lead_rows.append((name, value))
            continue
        if kind is None:
            try:
                recs[name] = json.loads(value)
            except ValueError:
                recs[name] = {}
            continue
        board, lead = latest.get(name, (0, 0))
        if kind == KIND:
            board = max(board, mx)
        else:
            lead = max(lead, mx)
        latest[name] = (board, lead)
    return latest, recs, lc.parse_all(lead_rows)


_UNREAD = object()


def action_for(conn, project, name, latest=None, rec=_UNREAD):
    """``lead_action`` of squad ``name``'s row: the board action under way,
    else the last one's result (``current``: nothing happened to the lead
    since), else None. ``latest`` (:func:`_latest`) and ``rec`` (its
    record, or None) when already read: one statement per board, not per
    squad."""
    import json
    if rec is _UNREAD:
        rec = record(conn, project, name)
    if rec is not None and not live(rec):
        if settle(conn, project, name):
            latest = None
        rec = record(conn, project, name)
    if rec is not None and live(rec) and rec.get("action") in DOING:
        return in_progress(rec)
    latest = _latest(conn, project) if latest is None else latest
    board, lead = latest.get(name, (0, 0))
    if not board:
        return None
    row = conn.execute("SELECT ts, data FROM events WHERE id = ?",
                       (board,)).fetchone()
    d = json.loads(row["data"] or "{}")
    keep = ("action", "state", "ok", "pid", "session", "was_running",
            "signals", "reason", "why", "text", "fix", "started", "source",
            "device")
    out = {k: d.get(k) for k in keep}
    out.update({"finished": row["ts"], "event": board,
                "current": lead < board})
    return out


def controls(sq, row, project, may=True, conn=None):
    """``lead_controls``: which of start, stop and resume apply now, the
    lead's liveness and its stored budget (and a cap it stopped at), and
    ``type_refusal`` (:func:`type_refusal`: start and resume don't apply).
    ``may``: whether the client asking may start and stop agents at all
    (:func:`pmtool.lan_rules.allowed`). ``conn``: read only for a lead
    that stopped at its budget cap, for the QA cap (no fix goes past it)."""
    from pmtool import squad_reach, squad_runtime as sr
    # One source: the row's liveness, from board_rows' one ps for every
    # lead (pmtool/squad_state.py); checked here only for a row without it.
    liveness, alive = row.get("liveness"), row.get("alive")
    if liveness is None:
        alive, known = squads.lead_check(sq, ttl=squads.LIVENESS_TTL)
        liveness = "unknown" if not known else ("alive" if alive else "dead")
    st = sr.read_state(project, sq["name"])
    archived = bool(sq.get("archived"))
    out = {"liveness": liveness, "archived": archived,
           "can_start": may and not archived and liveness == "dead",
           "can_resume": (may and not archived and liveness == "dead"
                          and bool(sq.get("lead_session"))),
           "can_stop": may and (liveness != "dead"
                                or sq.get("status") == "running"),
           "budget": st.get("budget"),
           "budget_text": sr.budget_text(st.get("budget")),
           "max_turns": _turns(st),
           "cap": None, "type_refusal": type_refusal(sq["name"],
                                                     row.get("type"))}
    if out["type_refusal"]:
        # Show the type problem before the click. Launch still checks
        # the type in its own checkout.
        out["can_start"] = out["can_resume"] = False
    cap = row.get("stop_reason") if not alive else None
    if cap in squad_reach.CAP_TEXT:
        turns, budget = out["max_turns"], st.get("budget")
        said = ""
        if cap == "budget" and budget:
            said = " (%s)" % sr.budget_text(budget)
        elif cap == "max_turns" and turns:
            said = " (%d turns)" % turns
        # The stored cap, doubled, as a command Copy can run as it is; the
        # thread's failed-wake notice builds it with the same function.
        # Never past the QA cap: only the user raises it (pmtool/qa.py).
        qa_cap = None
        if cap == "budget" and conn is not None:
            from pmtool import qa
            qa_cap = qa.lead_budget(conn, project, sq["name"])
        fix = squad_reach.raise_cap_command(sq["name"], [cap], budget=budget,
                                            max_turns=turns, qa_cap=qa_cap)
        if fix:
            text = ("The lead %s%s. Raise it from a terminal, then resume."
                    % (squad_reach.CAP_TEXT[cap], said))
        elif qa_cap is not None:
            # At the QA cap: Settings is the way; Resume runs at the cap.
            text = ("The lead %s%s. Only you raise the QA cap (%s a "
                    "run), in Settings > Project > QA budget; then Resume "
                    "runs it at the new cap."
                    % (squad_reach.CAP_TEXT[cap], said,
                       sr.budget_text(qa_cap)))
        else:
            # No stored value to double: what to pass, in words.
            text = ("The lead %s. From a terminal, run pm squad resume %s "
                    "with %s." % (squad_reach.CAP_TEXT[cap], sq["name"],
                                  squad_reach.raise_cap_words([cap])))
        # qa_cap: the QA cap a Resume runs at (squad-state.js says it).
        out["cap"] = {"reason": cap, "text": text, "fix": fix,
                      "qa_cap": qa_cap}
    return out


def type_refusal(name, t):
    """``{reason, why, missing}`` when a start or resume of squad
    ``name``'s lead would be refused because of its type ``t`` (the row's
    ``type``, :func:`pmtool.squad_type_use.summary`), else None: ``type``
    when pm can't use it (not accepted, changed since, broken; ``why`` is
    its ``problem``), ``grant`` when it asks for a tool the squad wasn't
    granted (``missing``), and ``type_unknown`` when the board cannot
    check the repository. Nothing is read: the row has it all."""
    from pmtool import squad_grants
    if not t:
        return None
    if t.get("usable") is not True:
        return {"reason": "type_unknown" if t.get("usable") is None else "type",
                "missing": [], "why": t.get("problem") or "pm can't use its type"}
    missing = list(((t.get("grants") or {}).get("missing")) or [])
    if missing:
        return {"reason": "grant", "missing": missing,
                "why": squad_grants.missing_sentence(name, t.get("name"),
                                                     missing)}
    return None


def _turns(st):
    """The turn cap stored for the lead's runs (its last launch or
    resume's ``--max-turns``), or None when none was stored."""
    v = st.get("max_turns")
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 \
        else None


def decorate(conn, project, rows, client=None, registry=None):
    """Add ``lead_action`` and ``lead_controls`` to each squad row of
    :func:`squads.board_rows` (in place; the supervisor row gets None).
    ``client``: the request the rows answer, whose ``can_*`` follow the
    one rule (:func:`pmtool.lan_rules.allowed`). Never raises: the rows
    still show."""
    from pmtool import lan_rules
    may = client is None or lan_rules.allowed(client, "squad_start")
    try:
        latest, recs, settings = _board_state(conn, project)
    except Exception:  # noqa: BLE001
        latest, recs, settings = {}, None, None
    # The host and model each lead runs on, its log and cost, and the
    # lead-model setting (pmtool/squad_lead_codex.py): one statement (the
    # registry; the settings came with the board state above).
    try:
        from pmtool import squad_lead_codex
        leads = squad_lead_codex.summaries(conn, project, [
            dict(r["squad"], project=project) for r in rows
            if not r.get("supervisor") and r.get("squad")], settings, registry)
    except Exception:  # noqa: BLE001
        leads = {}
    for row in rows:
        row["lead_action"] = row["lead_controls"] = None
        row["lead_host"] = leads.get(row["name"])
        sq = row.get("squad")
        if row.get("supervisor") or not sq:
            continue
        try:
            row["lead_action"] = action_for(
                conn, project, row["name"], latest,
                _UNREAD if recs is None else recs.get(_key(row["name"])))
            row["lead_controls"] = controls(dict(sq, project=project), row,
                                            project, may, conn=conn)
        except Exception:  # noqa: BLE001
            pass
    return rows
