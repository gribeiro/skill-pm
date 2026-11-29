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

Nothing here depends on a PM session being there. Standard library only.
"""

import json
import os
import subprocess
import sys

from pmtool import cli, db, hosts, launch_claim, squads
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
    return ("The lead could not be woken: %s. %s %s still unread for it; "
            "the next message tries again (or pm squad wake %s)."
            % (d.get("why") or "unknown reason", rng[0].upper() + rng[1:],
               "is" if d.get("first") == d.get("upto") else "are",
               d.get("squad")))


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
                    "messages": [d.get("first"), d.get("upto")],
                    "created": e["ts"]})
    return out


def lead_state(conn, project, sq, events=None, ttl=5):
    """``none``, ``running``, ``waking``, ``stopped`` or ``unreachable``
    (section 12.5). Reads only."""
    if not sq.get("lead_session"):
        return "none"
    held = launch_claim._read(conn, project, launch_claim.key("squad",
                                                              sq["name"]))
    if held is not None and launch_claim.fresh(held):
        return "waking"
    if sq.get("status") == "running":
        st = _sr().read_state(project, sq["name"])
        alive, _known = squads.lead_check(sq, ttl=ttl, st=st)
        if alive:
            return "running"
    events = _wake_events(conn, project, sq) if events is None else events
    if events and events[-1]["kind"] == WAKE_KIND and \
            not events[-1]["data"].get("ok"):
        return "unreachable"
    return "stopped"


def extend(conn, project, view):
    """``view`` (a thread, section 3) with ``lead`` and ``notices``."""
    try:
        sq = sm.get(conn, project, view["squad"])
        events = _wake_events(conn, project, sq)
        view["lead"] = lead_state(conn, project, sq, events)
        view["notices"] = notices(conn, project, sq, events)
    except Exception:  # noqa: BLE001 - the thread still shows
        view.setdefault("lead", None)
        view.setdefault("notices", [])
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
    otherwise. Never fails the command."""
    if handler not in LEAD_COMMANDS:
        return data, text
    try:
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
        p = sm.for_prompt(ctx.conn, project, name, mark=False)
        if not p["messages"]:
            return data, text
        if ctx.json:
            if isinstance(data, dict):
                data = dict(data, lead_messages=p)
            sys.stderr.write(p["text"] + "\n")
        else:
            text = p["text"] + ("\n\n" + text if text else "")
        sm.mark_read(ctx.conn, project, name, sm.LEAD, p["upto"])
    except Exception:  # noqa: BLE001 - the command's result comes first
        return data, text
    return data, text


# ---------------------------------------------------------------- kick

def _spawn_detached(argv, cwd, env, log):
    os.makedirs(os.path.dirname(log), exist_ok=True)
    with open(os.devnull, "rb") as null, open(log, "ab") as out:
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=null,
                                stdout=out, stderr=subprocess.STDOUT,
                                start_new_session=True, close_fds=True)
    _sr()._CHILDREN[proc.pid] = proc  # reaped by pid_exists if it is ours
    return proc.pid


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


def kick(conn, project, name):
    """After a message to squad ``name``'s lead was stored: start ``pm
    squad wake`` detached when the lead is stopped and has something
    new. Returns the lead's state as the writer should report it
    (``none``, ``running``, ``waking``, ``stopped``). Never raises."""
    try:
        sq = squads.get_squad(conn, project, name)
        if sq is None:
            return None
        if not sq.get("lead_session"):
            return "none"   # the launch prompt will carry them (12.3)
        sr = _sr()
        st = sr.read_state(project, sq["name"])
        if sq["status"] == "running" and sr.lead_check(
                sq.get("lead_pid"), sr.lead_exit_file(sq, st)) is True:
            return "running"  # 12.1, and the after-run wake (12.4)
        if not sm.unread(conn, project, sq["name"], sm.LEAD):
            return lead_state(conn, project, sq)
        cwd = st.get("cwd") if st.get("cwd") and os.path.isdir(
            st["cwd"]) else None
        env = dict(os.environ, PM_DB=db_file(conn))
        if os.environ.get("PM_HOME"):
            env["PM_HOME"] = sr.state_dir()
        _spawn_detached(wake_argv(project, sq["name"], cwd), cwd or
                        sr.state_dir(), env, wake_log(project, sq["name"]))
        return "waking"
    except Exception:  # noqa: BLE001 - the message is stored; a later
        return None    # message or pm squad wake tries again


def kick_text(state, name):
    """What ``pm squad say|answer`` adds after its line."""
    if state == "waking":
        return ("; its lead had stopped: waking it up with the message "
                "(pm squad thread %s shows its answer)" % name)
    if state == "running":
        return "; its lead is running and reads it between tasks"
    return ""  # never launched: its launch prompt carries it (12.3)


# ---------------------------------------------------------------- wake

RIGHTS = (sm.YOU, sm.PM, sm.LEAD)


def _check_rights(ctx, name):
    c = sm.caller(ctx.conn, ctx.project)
    who = sm.role_for(c, name)
    if who not in RIGHTS:
        raise sm.Refused("`pm squad wake` is for you, the PM or squad %s's "
                         "lead, and this is %s" % (name, c["who"]))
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
    pending = sm.unread(ctx.conn, ctx.project, name, sm.LEAD)
    first, upto = pending[0]["id"], pending[-1]["id"]
    if alive is None:
        why = (sr.BUSY_TEXT % (name, sq.get("lead_pid"))) + \
            ", %d times" % max(1, tries)
        _log_failed(ctx, sq, by, first, upto, why)
        return done(why)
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
            p = sm.for_prompt(ctx.conn, ctx.project, name, mark=False)
            if not p["messages"]:
                return done("nothing new for the lead", "stopped")
            first, upto = p["messages"][0]["id"], p["upto"]
            delivered = {"first": first, "upto": upto, "by": by}
            info, _text = sr._resume(
                ctx, sq, _resume_args(resume_message(ctx, name, p["text"]),
                                      {"delivered": delivered}),
                sq["lead_session"])
            sm.mark_read(ctx.conn, ctx.project, name, sm.LEAD, upto)
            after = _last_message_id(ctx.conn, sq)
            db.log_event(ctx.conn, ctx.project, WAKE_KIND, None, {
                "squad": name, "squad_id": sq["id"], "ok": True, "by": by,
                "first": first, "upto": upto, "after": after,
                "run": info.get("pid")})
    except db.Conflict as e:
        return done("another launch of this squad is under way: %s" % e,
                    "waking")
    except (cli.PMError, ValueError, KeyError, OSError) as e:
        why = str(e.args[0] if isinstance(e, KeyError) and e.args else e)
        _log_failed(ctx, sq, by, first, upto, why)
        return done(why)
    out.update({"woken": True, "run": info.get("pid"),
                "messages": [first, upto], "state": "running",
                "why": None})
    return out


def _log_failed(ctx, sq, by, first, upto, why):
    db.log_event(ctx.conn, ctx.project, WAKE_KIND, None, {
        "squad": sq["name"], "squad_id": sq["id"], "ok": False, "by": by,
        "first": first, "upto": upto, "why": why,
        "after": _last_message_id(ctx.conn, sq)})


# ---------------------------------------------------------------- after a run

def took_a_turn(log, offset=0):
    """Whether the lead's log has an assistant turn of the lead itself
    after byte ``offset`` (where its run began)."""
    sr = _sr()
    try:
        with open(log, "rb") as f:
            f.seek(int(offset or 0))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except (OSError, ValueError, TypeError):
        return False
    return any(ev.get("type") == "assistant" and
               not ev.get("parent_tool_use_id") for ev in sr._events(lines))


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


def after_run(ctx, name, exit_file):
    """The lead's wrapper ran this once the lead's process ended (12.4)."""
    sr = _sr()
    sq = sm.get(ctx.conn, ctx.project, name)
    name = sq["name"]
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
        why = ("its session ended before it took a turn (%s)"
               % (sr.exit_text(ex) or "no exit record"))
        if give_back(ctx.conn, ctx.project, name, d["first"], d["upto"]):
            _log_failed(ctx, sq, AFTER_RUN, d["first"], d["upto"], why)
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
    ctx.require_project()
    sq = sm.get(ctx.conn, ctx.project, args.name)
    by = _check_rights(ctx, sq["name"])
    if args.after_run:
        out = after_run(ctx, sq["name"], args.after_run)
    else:
        out = wake(ctx, sq["name"], by=by)
    if out.get("woken"):
        text = ("woke squad %s's lead with %s (pid %s)"
                % (sq["name"], _range(*out["messages"]), out["run"]))
    else:
        text = "squad %s's lead was not woken: %s" % (sq["name"],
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

def questions_line(qs):
    if not qs:
        return ""
    return ("Questions from squad leads for you: %s; answer with pm squad "
            "answer NAME or on the squad's page" % "; ".join(
                "%s (round %s: %s)" % (q["squad"], q["round"], "; ".join(
                    x.get("question", "") for x in q["questions"]))
                for q in qs))


def add_questions(ctx, data, exists, lines):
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
    line = questions_line(qs)
    if line:
        lines.append(line)


def for_pm(conn, project):
    """needs_pm's ``squads`` kind: squads whose lead wrote messages the
    PM hasn't read, ``[{squad, unread, first, last}]``. One statement."""
    rows = conn.execute(
        "SELECT s.name AS squad, COUNT(*) AS n, MIN(m.id) AS first,"
        " MAX(m.id) AS last FROM squad_messages m"
        " JOIN squads s ON s.id = m.squad_id"
        " LEFT JOIN squad_reads r ON r.squad_id = m.squad_id AND"
        " r.reader = 'pm'"
        " WHERE m.project = ? AND m.author = 'lead' AND"
        " m.id > COALESCE(r.last_read, 0)"
        " GROUP BY s.name ORDER BY MIN(m.id)", (project,)).fetchall()
    return [{"squad": r["squad"], "unread": r["n"], "first": r["first"],
             "last": r["last"]} for r in rows]
