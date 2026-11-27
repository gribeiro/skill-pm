"""The inbox's items: what happened that matters to the user, from events.

The board (``GET /api/inbox``) and the CLI (``pm inbox``) both call
:func:`inbox`, so they always agree. Items are computed from the project's
event log (the last :data:`WINDOW_DAYS` days, at most :data:`SCAN_MAX`
events); :mod:`pmtool.inbox` stores only what the user did with them (read,
snoozed) and how far they have looked (``last_seen``).

Events become items, grouped:

* per task (key ``task:<slug>``, so its stored state goes with the task):
  merged, QA report ready (a QA task merged), ready for your review, sent to
  you (owner became ``you``), blocked, run failed / abandoned, sent back
  after review, a new comment by the PM or a worker, QA bug filed (a task
  labelled ``qa`` + ``bug``), a plugin refused a merge or run;
* per request to the PM (``request:<id>``): the assistant asked you, failed,
  finished; the PM filed tasks, replied or closed it;
* ``push``: a push failed and auto-push is paused;
* ``squad:<name>``: a squad lead stopped at a cap, with an error, or
  early (exit status 0 with tasks still in progress) and needs a resume
  (``squad_exit`` / ``squad_stop`` with ``stop_reason``);
* ``event:<id>``: a sprint closed (with its retro numbers) or started, the
  project was renamed.

An item shows its newest event. Events the user caused on the board (source
``local-board``, and the ``status`` / ``update`` event a board edit logs
just before its ``board_edit``), the user's own comments and requests, and
the inbox's own ``inbox_*`` events are never items.

Importance: ``needs_you`` (it waits on you now: one of the task's events
was ready for review, sent to you or blocked, and the task still needs you
(``db.needs_you``); the assistant asked or failed; auto-push is paused) or
``fyi``. ``unread``: never read, or its
newest event is later than when it was read. ``new``: its newest event came
after ``last_seen``. A snoozed item is hidden until its time, or until its
task (or group) gets a newer event; :data:`UNTIL_CHANGE` is the time used
for "until it changes". Standard library only.
"""

import json
import re
from datetime import datetime, timedelta, timezone

from pmtool import db, inbox as store, qa, requests_store
from pmtool.storage import require_project

WINDOW_DAYS = 30
SCAN_MAX = 5000
DEFAULT_LIMIT = 50
MAX_LIMIT = 500
SHOWN_EVENTS = 5
UNTIL_CHANGE = "9999-12-31T23:59:59Z"
NEEDS_YOU, FYI = "needs_you", "fyi"
LOCAL = "local-board"
TITLE_MAX, TEXT_MAX = 60, 140
STOP_REASONS = ("max_turns", "budget", "error", "ended_early")
_SAFE_KEY = re.compile(r"^[^\s\x00-\x1f\x7f]{1,80}$")
LANE = {"backlog": "backlog", "in_progress": "in progress",
        "review": "review", "blocked": "blocked", "done": "done"}
LONG = re.compile(r"^(notes|detail|goal|conventions|text|verdict)$")


# ---------------------------------------------------------------- wording
# The Activity feed's sentences (static/feed.js, requests.js and the
# feature modules), in Python, for the kinds that become items.

def clip(s, n):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def plain(v):
    if v is None or v == "":
        return "none"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, list):
        return clip(", ".join(plain(x) for x in v), TEXT_MAX) if v else "none"
    if isinstance(v, dict):
        if not v:
            return "none"
        return clip(", ".join("%s %s" % (k, plain(x)) for k, x in v.items()),
                    TEXT_MAX)
    return clip(v, TEXT_MAX)


def _lane(s):
    return LANE.get(s, plain(s))


def _n(count, word):
    return "%d %s%s" % (count, word, "" if count == 1 else "s")


def _len(v):
    if isinstance(v, list):
        return len(v)
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


def _sha(s):
    return str(s)[:7] if s else ""


def duration(seconds):
    """runs.js duration(): 45s, 3m 5s, 2h 10m, 1d 4h."""
    s = max(0, int(seconds))
    if s < 60:
        return "%ds" % s
    m, s = divmod(s, 60)
    if m < 60:
        return "%dm %ds" % (m, s) if s else "%dm" % m
    h, m = divmod(m, 60)
    if h < 24:
        return "%dh %dm" % (h, m)
    return "%dd %dh" % divmod(h, 24)


def change_list(changes):
    if not isinstance(changes, dict):
        return ""
    out = []
    for k, v in changes.items():
        pair = isinstance(v, dict) and "new" in v
        if LONG.match(k):
            out.append(k + " edited")
        elif k == "status":
            out.append("status %s → %s" % (_lane(v.get("old")), _lane(v["new"]))
                       if pair else "status → " + _lane(v))
        else:
            out.append("%s %s → %s" % (k, plain(v.get("old")), plain(v["new"]))
                       if pair else "%s → %s" % (k, plain(v)))
    return ", ".join(out)


def _tests(t):
    if not isinstance(t, dict):
        return ""
    if t.get("returncode") == 0:
        return "tests passed"
    return "tests failed (exit %s)" % plain(t.get("returncode"))


REQUEST_STATUS = {"working": "the PM assistant is on it",
                  "new": "waiting on the PM", "planned": "tasks filed",
                  "answered": "answered", "declined": "closed"}
REQUEST_MESSAGE = {"questions": "The PM assistant asked you about request ",
                   "result": "The PM assistant finished request ",
                   "failed": "The PM assistant failed on request "}
AUTHOR = {"you": "You", "pm": "The PM", "worker": "A worker"}
SQUAD_VERB = {"squad_exit": "exited", "squad_stop": "stopped"}


def _message_kind(d):
    m = re.search(r'"kind": "(\w+)"', str(d.get("preview") or ""))
    return m.group(1) if m else None


def sentence(ev, title):
    """The Activity feed's sentence for ``ev`` (``title``: the task's)."""
    d = ev["data"] if isinstance(ev.get("data"), dict) else {}
    k = ev["kind"]
    T = clip(title or d.get("title") or "a task", TITLE_MAX)
    if k == "merge":
        s = "Merged %s into %s" % (T, plain(d.get("into") or d.get("base")))
        if d.get("merge_sha"):
            s += " (%s)" % _sha(d["merge_sha"])
        x = [_tests(d.get("tests"))]
        if _len(d.get("warnings")):
            x.append(_n(_len(d["warnings"]), "warning"))
        x = [y for y in x if y]
        return s + (", " + ", ".join(x) if x else "")
    if k == "status":
        s = "Moved %s %s → %s" % (T, _lane(d.get("from")), _lane(d.get("to")))
        x = change_list(d.get("changes"))
        return s + ("; " + x if x else "")
    if k == "update":
        x = change_list(d.get("changes"))
        return "Updated %s: %s" % (T, x) if x else "Updated " + T
    if k == "run_finish":
        s = "Run %s on %s finished: %s" % (plain(d.get("run")), T,
                                            plain(d.get("outcome")))
        if d.get("verdict"):
            s += " — " + plain(d["verdict"])
        if isinstance(d.get("seconds"), (int, float)) and \
                not isinstance(d.get("seconds"), bool):
            s += " (%s)" % duration(d["seconds"])
        return s
    if k == "comment_add":
        return "%s commented on %s%s" % (
            AUTHOR.get(d.get("author"), "Someone"), T,
            ": " + clip(d["preview"], TEXT_MAX) if d.get("preview") else "")
    if k == "task_add":
        x = [plain(d.get("priority")), "owner " + plain(d.get("owner"))]
        if d.get("sprint"):
            x.append(plain(d["sprint"]))
        if d.get("squad"):
            x.append("squad " + plain(d["squad"]))
        return "Added %s (%s)" % (T, ", ".join(x))
    if k == "push_failed":
        s = "Push of %s to %s failed; auto-push is paused" % (
            plain(d.get("branch")), plain(d.get("remote")))
        return s + (": " + plain(d["error"]) if d.get("error") else "")
    if k == "plugin_veto":
        who = "Plugin %s refused the " % plain(d.get("plugin") or "?")
        if d.get("action") == "integrate":
            s = who + "integration of " + plain(
                d.get("branch") or "squad/%s" % (d.get("squad") or "?"))
            if d.get("target"):
                s += " into " + plain(d["target"])
        else:
            s = who + {"merge": "merge of ", "run_start": "worker run on "}.get(
                d.get("action"), plain(d.get("action") or "action") + " of ") + T
        return s + (": " + plain(d["reason"]) if d.get("reason") else "")
    if k in SQUAD_VERB:
        s = "Squad %s lead %s" % (plain(d.get("squad")), SQUAD_VERB[k])
        r = d.get("result")
        if isinstance(r, dict) and r.get("subtype"):
            s += ": " + plain(r["subtype"]) + (
                ", with an error" if r.get("is_error") else "")
        return s
    if k == "sprint_close":
        s = "%s closed: %d done" % (plain(d.get("sprint")), _len(d.get("done")))
        if _len(d.get("carried")):
            s += ", %d carried to %s" % (_len(d["carried"]),
                                         plain(d.get("carried_to")))
        if _len(d.get("blocked")):
            s += ", %d blocked" % _len(d["blocked"])
        return s
    if k == "sprint_start":
        return plain(d.get("sprint")) + " started"
    if k == "project_rename":
        return "Project renamed from %s to %s" % (d.get("from") or "?",
                                                  d.get("to") or "?")
    if k == "request_update":
        c = d.get("changes") or {}
        if isinstance(c.get("status"), dict):
            new = c["status"].get("new")
            return "Request %s: %s" % (d.get("request"),
                                       REQUEST_STATUS.get(new, new))
        if "reply" in c:
            return "The PM replied to request %s" % d.get("request")
        return "Request %s: assistant run updated" % d.get("request")
    if k == "request_message":
        text = REQUEST_MESSAGE.get(_message_kind(d))
        if text:
            return text + str(d.get("request"))
        return ("The PM replied on request " if d.get("author") == "pm"
                else "New message on request ") + str(d.get("request"))
    return k


# ---------------------------------------------------------------- events

def _retro_text(d):
    x = []
    if _len(d.get("rework")):
        x.append(_n(_len(d["rework"]), "task") + " reworked")
    avg = d.get("cycle_time_avg_s")
    if isinstance(avg, (int, float)) and not isinstance(avg, bool):
        x.append("average cycle time " + duration(avg))
    return "; " + ", ".join(x) if x else ""


def classify(ev, task, ctx):
    """``(group key, kind, label, needs, extra)`` for an event that is an
    inbox item, else None. ``task``: its task (None if gone or none),
    ``ctx``: {qa_squad}. ``needs``: whether the event waits on the user
    (task items also check the task still needs them)."""
    d = ev["data"] if isinstance(ev.get("data"), dict) else {}
    k = ev["kind"]
    if d.get("source") == LOCAL:
        return None
    if ev.get("task_id"):
        if task is None:
            return None  # deleted: nothing to open, no state to keep
        key = "task:" + task["slug"]
        if k == "merge":
            if qa.is_qa_task(task, ctx["qa_squad"]):
                return key, "qa_report", "QA report ready", False, ""
            return key, "merged", "Merged", False, ""
        if k in ("status", "update"):
            ch = d.get("changes") or {}
            owner = ch.get("owner") if isinstance(ch, dict) else None
            to_you = isinstance(owner, dict) and owner.get("new") == "you"
            if k == "status":
                to, frm = d.get("to"), d.get("from")
                if to == "review":
                    return key, "review", "Ready for your review", True, ""
                if to == "blocked":
                    return key, "blocked", "Blocked", True, ""
                if frm == "review" and to in ("in_progress", "backlog"):
                    return key, "sent_back", "Sent back after review", \
                        False, ""
            if to_you:
                return key, "sent_to_you", "Sent to you", True, ""
            return None
        if k == "run_finish" and d.get("outcome") in ("failed", "abandoned"):
            return key, "run_failed", ("Run failed" if d["outcome"] == "failed"
                                       else "Run abandoned"), False, ""
        if k == "comment_add" and d.get("author") in ("pm", "worker"):
            return key, "comment", ("Comment from the PM" if d["author"] == "pm"
                                    else "Comment from a worker"), False, ""
        if k == "task_add":
            labels = d.get("labels") or []
            if "qa" in labels and "bug" in labels:
                return key, "qa_bug", "QA bug filed", False, ""
            return None
        if k == "plugin_veto":
            return key, "plugin_veto", "Plugin refused", False, ""
        if k == "push_failed":
            return "push", "push_failed", "Push failed", True, ""
        return None
    if k == "push_failed":
        return "push", "push_failed", "Push failed", True, ""
    if k == "plugin_veto":
        return ("event:%d" % ev["id"], "plugin_veto", "Plugin refused",
                False, "")
    if k in SQUAD_VERB and d.get("stop_reason") in STOP_REASONS:
        name = str(d.get("squad") or "")
        key = ("squad:" + name if _SAFE_KEY.match(name)
               else "event:%d" % ev["id"])
        return key, "squad_resume", "Squad %s needs a resume" % name, \
            False, ""
    if k == "sprint_close":
        return ("event:%d" % ev["id"], "sprint_closed", "Sprint closed",
                False, _retro_text(d))
    if k == "sprint_start":
        return ("event:%d" % ev["id"], "sprint_started", "Sprint started",
                False, "")
    if k == "project_rename":
        return ("event:%d" % ev["id"], "project_renamed", "Project renamed",
                False, "")
    if k == "request_update":
        c = d.get("changes") or {}
        st = c.get("status", {}).get("new") if isinstance(
            c.get("status"), dict) else None
        label = {"planned": "Tasks filed", "answered": "The PM answered",
                 "declined": "Closed by the PM"}.get(st)
        if label is None and st is None and "reply" in c:
            label = "The PM replied"
        if label is None:
            return None
        return "request:%s" % d.get("request"), "request", label, False, ""
    if k == "request_message":
        author, mk = d.get("author"), _message_kind(d)
        if author == "you":
            return None
        if author == "assistant" and mk in ("questions", "failed", "result"):
            label = {"questions": "The assistant asked you",
                     "failed": "The assistant failed",
                     "result": "The assistant finished"}[mk]
            return ("request:%s" % d.get("request"), "request", label,
                    mk != "result", "")
        if author == "pm":
            return ("request:%s" % d.get("request"), "request",
                    "The PM replied", False, "")
    return None


def _events(conn, project, days):
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    rows = conn.execute(
        "SELECT * FROM events WHERE project = ? AND ts >= ? AND kind NOT"
        " LIKE 'inbox\\_%' ESCAPE '\\' ORDER BY id DESC LIMIT ?",
        (project, cutoff, SCAN_MAX)).fetchall()
    out = []
    for r in reversed(rows):
        e = dict(r)
        try:
            e["data"] = json.loads(e["data"]) if e["data"] else {}
        except ValueError:
            e["data"] = {}
        out.append(e)
    return out


def _board_caused(events):
    """Ids of the ``status`` / ``update`` events a board edit logged: the
    task's last such event before its ``board_edit`` (source local-board),
    with no other event of that task between them."""
    skip, last = set(), {}
    for e in events:
        tid = e.get("task_id")
        if not tid:
            continue
        d = e["data"] if isinstance(e["data"], dict) else {}
        if e["kind"] == "board_edit" and d.get("source") == LOCAL:
            prev = last.get(tid)
            if prev is not None and prev["kind"] in ("status", "update"):
                skip.add(prev["id"])
        last[tid] = e
    return skip


# ---------------------------------------------------------------- items

def _now():
    return db.now()


def _request_titles(conn, project):
    try:
        rows = requests_store.list_requests(conn, project)
    except (KeyError, ValueError):
        return {}
    return {str(r["id"]): clip(r.get("body") or "", TITLE_MAX) for r in rows}


def build(conn, project, days=WINDOW_DAYS, now=None):
    """Every item of ``project`` (snoozed ones too), newest first."""
    require_project(conn, project)
    now = now or _now()
    tasks = {t["id"]: t for t in db.list_tasks(conn, project)}
    ctx = {"qa_squad": qa.settings(conn, project).get("squad")
           or qa.DEFAULT_SQUAD}
    st = store.inbox_state(conn, project)
    saved, last_id = st["items"], st["last_event_id"] or 0
    events = _events(conn, project, days)
    skip = _board_caused(events)
    groups, changed = {}, {}
    for e in events:
        if e["id"] in skip:
            continue
        t = tasks.get(e.get("task_id")) if e.get("task_id") else None
        if t is not None and (e["data"] or {}).get("source") != LOCAL \
                and e["kind"] != "board_edit":
            changed["task:" + t["slug"]] = e["ts"]
        c = classify(e, t, ctx)
        if c is None:
            continue
        key, kind, label, needs, extra = c
        groups.setdefault(key, []).append((e, t, kind, label, needs, extra))
    paused = db.push_paused(conn, project)
    requests = None
    items = []
    for key, rows in groups.items():
        e, t, kind, label, needs, extra = rows[-1]
        if t is not None:
            title = "%s: %s" % (label, clip(t["title"], TITLE_MAX))
            # Waits on you while the task does, if any of its events
            # asked for you (a PM comment after "sent to you" keeps it).
            needs = db.needs_you(t) and any(r[4] for r in rows)
            summary = sentence(e, t["title"])
        elif key.startswith("request:"):
            if requests is None:
                requests = _request_titles(conn, project)
            body = requests.get(key.split(":", 1)[1])
            title = "%s: %s" % (label, body) if body else label
            summary = sentence(e, None)
        elif kind in ("sprint_closed", "sprint_started"):
            title = "%s: %s" % (label, plain(e["data"].get("sprint")))
            summary = sentence(e, None)
        elif kind == "push_failed":
            title = "Push failed: auto-push is paused" if paused and \
                paused["id"] == e["id"] else "Push failed"
            needs = bool(paused and paused["id"] == e["id"])
            summary = sentence(e, None)
        else:
            title = label
            summary = sentence(e, None)
        summary += extra
        s = saved.get(key) or {}
        read_at, until = s.get("read_at"), s.get("snoozed_until")
        change = max(changed.get(key, e["ts"]), e["ts"])
        snoozed = bool(until and until > now
                       and change <= (s.get("updated") or ""))
        items.append({
            "key": key, "kind": kind, "task": t["slug"] if t else None,
            "title": title, "summary": summary, "time": e["ts"],
            "event_id": e["id"],
            "importance": NEEDS_YOU if needs else FYI,
            "needs_you": bool(needs),
            "unread": not read_at or e["ts"] > read_at,
            "new": e["id"] > last_id,
            "read_at": read_at, "snoozed": snoozed,
            "snoozed_until": until if snoozed else None,
            "count": len(rows),
            "events": [{"id": r[0]["id"], "kind": r[2], "time": r[0]["ts"],
                        "summary": sentence(r[0], r[1]["title"] if r[1]
                                            else None) + r[5]}
                       for r in reversed(rows[-SHOWN_EVENTS:])],
        })
    items.sort(key=lambda i: -i["event_id"])
    return items, st


def inbox(conn, project, unread=False, limit=DEFAULT_LIMIT, before=None,
          snoozed=False, now=None):
    """``{project, items, unread, needs_you, new, snoozed, last_seen,
    last_event_id, latest_event_id, more}``: the visible items (not
    snoozed; with ``snoozed`` only the snoozed ones), newest first, at most
    ``limit``, those older than event id ``before`` if given; ``unread``
    keeps unread ones. The counts are over every visible item."""
    items, st = build(conn, project, now=now)
    visible = [i for i in items if i["snoozed"] == bool(snoozed)]
    shown = [i for i in visible if not unread or i["unread"]]
    if before is not None:
        shown = [i for i in shown if i["event_id"] < before]
    live = [i for i in items if not i["snoozed"]]
    return {"project": project, "items": shown[:limit],
            "more": len(shown) > limit,
            "unread": sum(1 for i in live if i["unread"]),
            "needs_you": sum(1 for i in live if i["unread"] and i["needs_you"]),
            "new": sum(1 for i in live if i["new"]),
            "snoozed": sum(1 for i in items if i["snoozed"]),
            "last_seen": st["last_seen"],
            "last_event_id": st["last_event_id"],
            "latest_event_id": db.latest_event_id(conn, project)}


# ---------------------------------------------------------------- writes

def find(conn, project, key):
    """The item ``key`` of ``project`` (snoozed or not), or KeyError."""
    store.check_item_key(key)
    for i in build(conn, project)[0]:
        if i["key"] == key:
            return i
    raise KeyError("no inbox item %r in project %r" % (key, project))


def set_read(conn, project, key, read=True, item=None):
    """Mark one item read (now) or unread; returns the item's stored state.
    Reading an item whose newest event is later than its last read moves
    the read time on (``inbox.mark_read`` alone would keep the old one)."""
    item = item or find(conn, project, key)
    if not read:
        return store.mark_read(conn, project, key, read=False)
    if not item["unread"]:
        return store.get_item(conn, project, key)
    if item["read_at"]:
        return store._write(conn, project, key, "inbox_read", {},
                            read_at=db.now())
    return store.mark_read(conn, project, key)


def read_all(conn, project, read=True):
    """Mark every visible (unsnoozed) item read, or with ``read=False``
    every read one unread. Returns the keys changed."""
    out = []
    for i in build(conn, project)[0]:
        if i["snoozed"] or i["unread"] == (not read):
            continue
        set_read(conn, project, i["key"], read, item=i)
        out.append(i["key"])
    return out


def snooze(conn, project, key, until=None, until_change=False):
    """Snooze an item until ``until`` (UTC timestamp), or with
    ``until_change`` until its task or group gets a newer event; neither:
    un-snooze. Returns the stored state."""
    find(conn, project, key)
    if until_change:
        until = UNTIL_CHANGE
    return store.snooze(conn, project, key, until)
