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
  labelled ``qa`` + ``bug`` with no sub-tasks: a parent grouping bugs is
  not one), a plugin refused a merge or run;
* per request to the PM (``request:<id>``): the assistant asked you, failed,
  finished; the PM filed tasks, replied or closed it. Outside "Waiting on
  you" its summary also says whether the PM has picked it up
  (:func:`_request_heard`);
* ``push``: a push failed and auto-push is paused;
* ``squad:<name>``: a squad lead stopped at a cap, with an error, or
  early (exit status 0 with tasks still in progress) and needs a resume
  (``squad_exit`` / ``squad_stop`` with ``stop_reason``);
* ``event:<id>``: a sprint closed (with its retro numbers) or started, the
  project was renamed;
* ``network``: agents a device on your network started or stopped
  (``lan_action``, :mod:`pmtool.lan_rules`), one item for all of them.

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

from pmtool import db, inbox as store, qa, request_waiting, requests_store
from pmtool.sprint_label import sprint_label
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
# A sprint name that already says "sprint" (feed.js changeList()'s test).
SPRINT_NAME = re.compile(r"^sprint\b", re.I | re.A)


# ---------------------------------------------------------------- wording
# The Activity feed's sentences (static/feed.js, requests.js and the
# feature modules), in Python, for the kinds that become items.
# tests/test_board_leftovers_4.py (TestInboxWordsAgreeWithTheFeed) runs both
# on a sample of every kind worded here and fails when they differ.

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
        elif k == "sprint" and pair and SPRINT_NAME.match(
                str(v.get("old") or v.get("new") or "")):
            # feed.js: "Sprint 3 → Sprint 4", not "sprint Sprint 3 →
            # Sprint 4" (names that say "sprint" already; sprint-label.js).
            out.append("%s → %s" % (
                plain(v["old"]) if v.get("old") else "no sprint",
                plain(v["new"]) if v.get("new") else "no sprint"))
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


REQUEST_MESSAGE = {"questions": "The PM assistant asked you about request ",
                   "result": "The PM assistant finished request ",
                   "failed": "The PM assistant failed on request ",
                   "answers": "You answered the questions on request ",
                   "undo": "You undid the tasks of request "}


def _tasks(k):
    return "%d task%s" % (k, "" if k == 1 else "s")


def _closed_text(r, status, k):
    return "Request %s closed%s%s" % (
        r, "" if not status or status == "declined" else " as %s" % status,
        ", %s linked" % _tasks(k) if k > 0 else "")


def request_update_text(d):
    """A request_update's feed sentence, or None when the feed gives it no
    row: static/feed-rows.js requestUpdateText(), in Python
    (tests/test_board_leftovers_4.py checks that the two agree)."""
    c = d.get("changes") if isinstance(d.get("changes"), dict) else {}
    st, r, t = c.get("status"), d.get("request"), c.get("task_slugs")
    k = (len(t.get("new") or []) - len(t.get("old") or [])) \
        if isinstance(t, dict) else 0
    st = st if isinstance(st, dict) else None
    if d.get("via") == "close" and d.get("sprint"):
        # pm request close --sprint: a goal planned into a sprint.
        n = len(d.get("tasks") or [])
        return "Request %s planned as %s%s" % (
            r, sprint_label(str(d["sprint"]), lower=True),
            ": %s" % _tasks(n) if n else "")
    if d.get("via") == "result" and d.get("goal"):
        # A goal result: handed to the PM to plan (request_goal).
        return "Request %s handed to the PM to plan as a sprint" % r
    if d.get("via") == "close":
        # pm request close: always its row, even when the status stayed
        # the same (``status``: the one it closed as).
        return _closed_text(r, d.get("status") or (st or {}).get("new"), k)
    if st and st.get("old") == "working":
        if c.get("pid"):
            return None  # a failed run: its "failed" message is the row
        if k > 0:
            return "The PM assistant filed %s for request %s" % (_tasks(k), r)
        if st.get("new") == "answered":
            return "The PM assistant answered request %s" % r
        return "The PM assistant left notes for the PM on request %s" % r
    if d.get("via") == "result":
        # pm request result on a request no assistant was working on (the
        # --no-assistant path): nobody closed it, a result was filed.
        return "Result filed for request %s%s" % (
            r, ": %s" % _tasks(k) if k > 0 else "")
    if st and st.get("new") != "working":
        if st.get("new") == "new":
            return "Request %s reopened" % r
        return _closed_text(r, st.get("new"), k)
    if not st and k > 0:
        return "%s linked to request %s" % (_tasks(k), r)
    return None
AUTHOR = {"you": "You", "pm": "The PM", "worker": "A worker"}
SQUAD_VERB = {"squad_exit": "exited", "squad_stop": "stopped"}
BOARD_DID = {"start": "started", "resume": "resumed", "stop": "stopped"}


def _squad_board(d):
    """static/squad-actions-feed.js sentence(), in Python."""
    who = "the lead of squad %s" % str(d.get("squad") or "?")
    dev = d.get("device") if isinstance(d.get("device"), dict) else {}
    frm = (" from a device on your network (%s)" % dev["addr"]
           if dev.get("addr") else "")
    if d.get("ok") is False:
        return "You tried to %s %s on the board%s: %s" % (
            d.get("action") if d.get("action") in BOARD_DID else "change",
            who, frm, str(d.get("text") or d.get("why") or "it didn't work"))
    s = "You %s %s on the board%s" % (BOARD_DID.get(d.get("action"),
                                                    "changed"), who, frm)
    if d.get("action") == "stop" and d.get("was_running") is False:
        s += " (it was not running)"
    elif d.get("pid") and d.get("action") != "stop":
        s += " (pid %s)" % d["pid"]
    return s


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
        text = request_update_text(d)
        if text:
            return text
        c = d.get("changes") if isinstance(d.get("changes"), dict) else {}
        return ("The PM replied to request " if c.get("reply")
                else "Assistant run updated on request ") + str(d.get("request"))
    if k == "request_message":
        text = REQUEST_MESSAGE.get(_message_kind(d))
        if text:
            return text + str(d.get("request"))
        if d.get("via") == "close":  # pm request close's note
            return "The PM closed request " + str(d.get("request"))
        return ("The PM replied to request " if d.get("author") == "pm"
                else "New message on request ") + str(d.get("request"))
    if k in ASK_SENTENCE:
        return ASK_SENTENCE[k](d, T)
    if k == "squad_board":
        return _squad_board(d)
    if k == "lan_action":
        from pmtool import lan_rules
        return lan_rules.sentence(d)
    return k


def _asked(d, T):
    qs = d.get("questions") if isinstance(d.get("questions"), list) else []
    q = qs[0].get("question") if qs and isinstance(qs[0], dict) else ""
    who = ("The lead of squad %s" % plain(d.get("squad"))
           if d.get("by") == "lead" else "The PM")
    return "%s asked you about %s%s" % (who, T, ": " + clip(q, TEXT_MAX)
                                        if q else "")


# Needs you as questions (pmtool/needs_ask.py; the board's sentences are
# in needs-ask-feed.js).
ASK_SENTENCE = {
    "task_ask": _asked,
    "task_answer": lambda d, T: "You answered on %s: %s" % (
        T, clip(plain(d.get("words") or d.get("choice")), TEXT_MAX)),
    "task_answer_undo": lambda d, T: "You took back your answer on " + T,
    "task_answer_read": lambda d, T: "The PM read your answer on " + T,
}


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
            # A parent that groups QA bugs is not itself a bug: only leaves.
            if "qa" in labels and "bug" in labels and not task.get("children"):
                return key, "qa_bug", "QA bug filed", False, ""
            return None
        if k == "plugin_veto":
            return key, "plugin_veto", "Plugin refused", False, ""
        if k == "push_failed":
            return "push", "push_failed", "Push failed", True, ""
        return None
    if k == "push_failed":
        return "push", "push_failed", "Push failed", True, ""
    if k == "lan_action":
        return ("network", "network_action",
                "Done from a device on your network", False, "")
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
        if d.get("via") == "close":  # pm request close, whatever status
            label = "Closed by the PM"
        extra = ""
        if d.get("via") == "close" and d.get("sprint"):
            label, extra = "Planned as a sprint", _plan_tasks(d.get("tasks"))
        elif d.get("via") == "result" and d.get("goal"):
            label = "Handed to the PM to plan"
        if label is None and st is None and "reply" in c:
            label = "The PM replied"
        if label is None:
            return None
        return "request:%s" % d.get("request"), "request", label, False, \
            extra
    if k == "request_message":
        author, mk = d.get("author"), _message_kind(d)
        if author == "you" or d.get("via") == "close":
            # pm request close's note: its request_update is the item.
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


def _plan_tasks(slugs, most=5):
    """``. Tasks: a, b and 3 more``: a planned goal's tasks, after its
    sentence in the Inbox."""
    slugs = [plain(x) for x in slugs or [] if isinstance(x, str)]
    if not slugs:
        return ""
    more = len(slugs) - most
    return ". Tasks: " + ", ".join(slugs[:most]) + (
        " and %d more" % more if more > 0 else "")


def _events(conn, project, days):
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    rows = conn.execute(
        "SELECT * FROM events WHERE project = ? AND ts >= ? AND kind NOT"
        " LIKE 'inbox\\_%' ESCAPE '\\' AND kind NOT LIKE 'kb\\_%' ESCAPE"
        " '\\' ORDER BY id DESC LIMIT ?",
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

WAITING, PROBLEMS, RESULTS = "waiting", "problems", "results"
SECTIONS = ((WAITING, "Waiting on you"), (PROBLEMS, "Failures and QA bugs"),
            (RESULTS, "Results"))
SUMMARY_DAYS = 7
KEEP_CLOSED = 2          # closed sprints with their own roll-up
NO_SPRINT, EARLIER = "nosprint:merged", "sprints:earlier:merged"
QUIET = re.compile(r"^(inbox|pref|view|favourite)_")
PROBLEM_KINDS = ("run_failed", "qa_bug", "plugin_veto")
WHY = {"review": "Ready for your review", "blocked": "Blocked",
       "sent_to_you": "Sent to you"}
# Folded into the summary line: (kind, singular, plural).
OTHER = (("comment_pm", "comment from the PM", "comments from the PM"),
         ("comment_worker", "comment from a worker", "comments from workers"),
         ("sent_back", "task sent back after review",
          "tasks sent back after review"),
         ("sprint_started", "sprint started", "sprints started"),
         ("project_renamed", "project rename", "project renames"),
         ("resolved", "problem resolved", "problems resolved"),
         ("routine", "task with routine updates",
          "tasks with routine updates"))


def _now():
    return db.now()


def _request_titles(conn, project):
    try:
        rows = requests_store.list_requests(conn, project)
    except (KeyError, ValueError):
        return {}
    return {str(r["id"]): (clip(r.get("body") or "", TITLE_MAX), r["status"])
            for r in rows}


def rollup_key(sprint):
    """``sprint:<name>:merged`` (whitespace in the name becomes ``_``)."""
    if not sprint:
        return NO_SPRINT
    return "sprint:%s:merged" % re.sub(r"\s+", "_", str(sprint))[:60]


def _ago_ts(now, days):
    t = datetime.strptime(now, "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=timezone.utc) - timedelta(days=days)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _into_state(e, t):
    """Which way ``e`` put task ``t`` in front of you, or None."""
    d = e["data"] if isinstance(e.get("data"), dict) else {}
    if e["kind"] == "status" and d.get("to") in ("review", "blocked"):
        return d["to"]
    ch = d.get("changes") if isinstance(d.get("changes"), dict) else {}
    owner = ch.get("owner")
    if e["kind"] in ("status", "update") and isinstance(owner, dict) \
            and owner.get("new") == "you":
        return "sent_to_you"
    if e["kind"] == "task_add" and d.get("owner") == "you":
        return "sent_to_you"
    return None


def _why(t):
    if t["status"] == "review":
        return "review"
    if t["owner"] == "you":
        return "sent_to_you"
    return "blocked"


def _scan(conn, project, days, now):
    """One pass over the window's events: the raw facts every section is
    built from."""
    tasks = {t["id"]: t for t in db.list_tasks(conn, project)}
    ctx = {"qa_squad": qa.settings(conn, project).get("squad")
           or qa.DEFAULT_SQUAD}
    events = _events(conn, project, days)
    skip = _board_caused(events)
    f = {"tasks": tasks, "events": events, "changed": {}, "rows": {},
         "into": {}, "last_run": {}, "merges": {}, "after": {},
         "squads": {}, "pushes": [], "push_ok": 0, "requests": {},
         "req_last": {}, "closes": {}, "other": [], "vetoes": [], "fixed": [],
         "routine": set(), "network": []}
    since = _ago_ts(now, SUMMARY_DAYS)
    for e in events:
        d = e["data"] if isinstance(e["data"], dict) else {}
        k, tid = e["kind"], e.get("task_id")
        t = tasks.get(tid) if tid else None
        local = d.get("source") == LOCAL
        if t is not None and not local and k != "board_edit":
            f["changed"]["task:" + t["slug"]] = e["ts"]
        if t is not None and _into_state(e, t) and e["id"] not in skip:
            f["into"][tid] = e
        if k == "request_message" and d.get("author") == "you":
            f["req_last"][str(d.get("request"))] = e["id"]
        if t is not None and k in ("merge", "run_start"):
            f["after"].setdefault(tid, {})[k] = e["id"]
        if k == "push":
            f["push_ok"] = e["id"]
        if k in ("squad_launch", "squad_resume", "squad_integrate",
                 "squad_archive") or (
                k in SQUAD_VERB and d.get("stop_reason") not in STOP_REASONS):
            name = str(d.get("squad") or "")
            if f["squads"].get(name, ("",))[0] == "needs":
                f["fixed"].append(f["squads"][name][1])
            f["squads"][name] = ("ok", e)
        if e["id"] in skip:
            continue
        c = classify(e, t, ctx)
        if c is None:
            if t is not None and not local and not QUIET.match(k) \
                    and k != "board_edit" and e["ts"] >= since:
                f["routine"].add(tid)
            continue
        key, kind, label, needs, extra = c
        row = (e, t, kind, label, needs, extra)
        if kind == "comment":
            if e["ts"] >= since:
                f["other"].append(("comment_" + d.get("author"), e))
        elif kind in ("sent_back", "sprint_started", "project_renamed"):
            if e["ts"] >= since:
                f["other"].append((kind, e))
        elif kind in ("merged", "qa_report"):
            f["merges"][tid] = row
        elif kind == "run_failed":
            f["last_run"][tid] = row
        elif kind == "sprint_closed":
            f["closes"][str(d.get("sprint"))] = row
        elif kind == "squad_resume":
            f["squads"][str(d.get("squad") or "")] = ("needs", row)
        elif kind == "push_failed":
            f["pushes"].append(row)
        elif kind == "network_action":
            f["network"].append(row)
        elif kind == "request":
            f["requests"].setdefault(key, []).append(row)
        elif kind == "plugin_veto" and t is None:
            f["vetoes"].append(row)
        if t is not None and kind not in ("merged", "qa_report", "comment",
                                          "sent_back"):
            f["rows"].setdefault(tid, []).append(row)
    for e in events:  # a run that finished fine after a failure
        if e["kind"] == "run_finish" and e.get("task_id") in f["last_run"] \
                and (e["data"] or {}).get("outcome") not in (
                    "failed", "abandoned") \
                and e["id"] > f["last_run"][e["task_id"]][0]["id"]:
            del f["last_run"][e["task_id"]]
    return f, ctx


def _item(key, section, kind, title, summary, e, saved, last_id, now,
          changed=None, task=None, count=1, events=(), since=None):
    s = saved.get(key) or {}
    read_at, until = s.get("read_at"), s.get("snoozed_until")
    change = max(changed or e["ts"], e["ts"])
    snoozed = bool(until and until > now
                   and change <= (s.get("updated") or ""))
    return {"key": key, "section": section, "kind": kind,
            "task": task["slug"] if task else None, "title": title,
            "summary": summary, "time": since or e["ts"],
            "event_id": e["id"],
            "importance": NEEDS_YOU if section == WAITING else FYI,
            "needs_you": section == WAITING,
            "unread": not read_at or (since or e["ts"]) > read_at,
            "new": e["id"] > last_id, "read_at": read_at,
            "snoozed": snoozed, "snoozed_until": until if snoozed else None,
            "count": count, "since": e["ts"] if section == WAITING else None,
            "events": [{"id": r[0]["id"], "kind": r[2], "time": r[0]["ts"],
                        "summary": sentence(r[0], r[1]["title"] if r[1]
                                            else None) + r[5]}
                       for r in list(reversed(list(events)))[:SHOWN_EVENTS]]}


def _waiting(conn, project, f, saved, last_id, now, requests):
    out = []
    asks = _asks(conn, project)
    for tid, t in f["tasks"].items():
        if not db.needs_you(t) or (asks is not None and tid not in asks):
            continue  # "Keep it" in Needs you: it left the list
        why = _why(t)
        e = f["into"].get(tid)
        if e is None:  # it came in before the window: since the last edit
            e = {"id": 0, "ts": t["updated"], "kind": "status", "data": {}}
            summary = "Status %s, owner %s" % (_lane(t["status"]),
                                               plain(t["owner"]))
        else:
            summary = sentence(e, t["title"])
        if why == "blocked" and t.get("notes"):
            summary = "Blocked: " + clip(t["notes"], TEXT_MAX)
        elif why == "review" and t.get("branch"):
            summary = "Branch %s, owner %s" % (plain(t["branch"]),
                                               plain(t["owner"]))
        q = (asks or {}).get(tid)
        if q is not None and q["kind"] == "ask":
            summary = "%s asks: %s" % (q["asker"]["label"],
                                       clip(q["question"], TEXT_MAX))
        title = "%s: %s" % (WHY[why], clip(t["title"], TITLE_MAX))
        key = "task:" + t["slug"]
        out.append(_item(key, WAITING, why, title, summary, e, saved,
                         last_id, now, f["changed"].get(key), t,
                         events=f["rows"].get(tid, ())))
    for key, rows in f["requests"].items():
        e, _, kind, label, needs, extra = rows[-1]
        rid = key.split(":", 1)[1]
        body, status = requests.get(rid, ("", None))
        if not needs or f["req_last"].get(rid, 0) > e["id"] \
                or status in ("answered", "planned", "declined"):
            continue
        out.append(_item(key, WAITING, kind,
                         "%s: %s" % (label, body) if body else label,
                         sentence(e, None), e, saved, last_id, now,
                         count=len(rows), events=rows))
    out += _squad_questions(conn, project, f, saved, last_id, now)
    paused = db.push_paused(conn, project)
    if paused:
        out.append(_item("push", WAITING, "push_failed",
                         "Push failed: auto-push is paused",
                         sentence(paused, None), paused, saved, last_id,
                         now))
    return out


def _asks(conn, project):
    """``{task id: Needs you item}`` (pmtool/needs_ask.py), so a task's
    item reads as the question asked on it and a task you kept leaves the
    list as it does on the board; None if that can't be read."""
    from pmtool import needs_ask
    try:
        return {i["task"]["id"]: i
                for i in needs_ask.task_items(conn, project)[0]}
    except Exception:  # noqa: BLE001 - the rest of the inbox still shows
        return None


def _squad_questions(conn, project, f, saved, last_id, now):
    """A squad lead's open question waits on you (docs/squad-messages.md,
    section 12.7): one item per squad, until you answer it or write to
    the squad."""
    from pmtool import squad_messages
    out = []
    try:
        qs = squad_messages.needs_you(conn, project)
    except Exception:  # noqa: BLE001 - the rest of the inbox still shows
        return out
    for q in qs:
        e = next((x for x in f["events"] if x["kind"] == "squad_message"
                  and isinstance(x.get("data"), dict)
                  and x["data"].get("message") == q["message"]), None)
        if e is None:  # asked before the window
            e = {"id": 0, "ts": q["created"], "kind": "squad_message",
                 "data": {}}
        name = str(q["squad"])
        key = ("squadq:" + name if _SAFE_KEY.match("squadq:" + name)
               else "squadq:%d" % q["message"])
        words = "; ".join(x.get("question", "") for x in q["questions"])
        out.append(_item(key, WAITING, "squad_question",
                         "The lead of squad %s asked you: %s"
                         % (name, clip(words, TITLE_MAX)),
                         "Round %s; answer it on the squad's page or with "
                         "pm squad answer %s" % (q["round"], name),
                         e, saved, last_id, now, since=q["created"]))
    return out


def _problems(f, saved, last_id, now, taken):
    out, resolved = [], list(f["fixed"])
    since = _ago_ts(now, SUMMARY_DAYS)
    for tid, rows in f["rows"].items():
        t = f["tasks"][tid]
        after = f["after"].get(tid, {})
        live, fixed = [], {}
        for r in rows:
            e, kind = r[0], r[2]
            if kind not in PROBLEM_KINDS:
                continue
            if kind == "run_failed" and f["last_run"].get(tid) not in (
                    None, r):
                continue  # an earlier failure of a run still failing
            if kind == "run_failed":
                gone = f["last_run"].get(tid) is not r \
                    or after.get("merge", 0) > e["id"]
            elif kind == "qa_bug":
                gone = t["status"] == "done"
            else:
                act = (e["data"] or {}).get("action")
                gone = after.get("merge" if act == "merge" else "run_start",
                                 0) > e["id"]
            gone = gone or t["status"] == "done"
            if gone:
                fixed[kind] = r  # one resolved problem per task and kind
            else:
                live.append(r)
        resolved += fixed.values()
        key = "task:" + t["slug"]
        if not live or key in taken:
            continue
        e, _, kind, label, _, extra = live[-1]
        text = sentence(e, t["title"]) + extra
        if kind == "qa_bug":  # the title already says what it is
            text = "%s, %s, owner %s" % (plain(t["priority"]),
                                         _lane(t["status"]),
                                         plain(t["owner"]))
        out.append(_item(key, PROBLEMS, kind,
                         "%s: %s" % (label, clip(t["title"], TITLE_MAX)),
                         text, e, saved, last_id,
                         now, f["changed"].get(key), t, len(live), live))
    for name, (state, r) in f["squads"].items():
        if state == "needs":
            e, _, kind, label, _, _ = r
            key = "squad:" + name if _SAFE_KEY.match(name) \
                else "event:%d" % e["id"]
            out.append(_item(key, PROBLEMS, kind, label, sentence(e, None),
                             e, saved, last_id, now))
    for r in f["vetoes"]:
        e = r[0]
        sq = str((e["data"] or {}).get("squad") or "")
        state = f["squads"].get(sq)
        if state and state[0] == "ok" and state[1]["id"] > e["id"]:
            resolved.append(r)
            continue
        out.append(_item("event:%d" % e["id"], PROBLEMS, "plugin_veto",
                         r[3], sentence(e, None), e, saved, last_id, now))
    if f["pushes"] and "push" not in taken:
        e = f["pushes"][-1][0]
        if f["push_ok"] > e["id"]:
            resolved.append(f["pushes"][-1])
        else:
            out.append(_item("push", PROBLEMS, "push_failed", "Push failed",
                             sentence(e, None), e, saved, last_id, now,
                             count=len(f["pushes"])))
    return out, sum(1 for r in resolved if r[0]["ts"] >= since)


def _warned(e):
    d = e["data"] if isinstance(e.get("data"), dict) else {}
    tests = d.get("tests")
    return bool(_len(d.get("warnings"))) or (
        isinstance(tests, dict) and tests.get("returncode") not in (0, None))


def _rollups(conn, project, f, saved, last_id, now):
    """One roll-up per sprint with merged tasks (closed sprints beyond the
    newest :data:`KEEP_CLOSED` share one "Earlier sprints" row)."""
    groups, qa_items = {}, []
    status = {s["name"]: s["status"] for s in db.list_sprints(conn, project)}
    for tid, row in f["merges"].items():
        e, t, kind, label, _, extra = row
        if kind == "qa_report":
            key = "task:" + t["slug"]
            qa_items.append(_item(key, RESULTS, kind, "%s: %s" % (
                label, clip(t["title"], TITLE_MAX)),
                sentence(e, t["title"]), e, saved, last_id, now,
                f["changed"].get(key), t))
            continue
        groups.setdefault(t.get("sprint") or None, []).append(row)
    closed = sorted((n for n in groups if n and status.get(n) == "closed"),
                    key=lambda n: (f["closes"][n][0]["id"]
                                   if n in f["closes"] else 0), reverse=True)
    earlier = closed[KEEP_CLOSED:]
    out = []
    for name in [n for n in groups if n not in earlier]:
        out.append(_rollup(rollup_key(name), name, groups[name],
                           f["closes"].get(name), saved, last_id, now))
    if earlier:
        rows = [r for n in earlier for r in groups[n]]
        it = _rollup(EARLIER, None, rows, None, saved, last_id, now,
                     title="Earlier sprints")
        it["summary"] = ", ".join(reversed(earlier))
        it["unread"], it["new_count"] = False, 0  # aged out: never unread
        out.append(it)
    return out + qa_items


def _rollup(key, name, rows, close, saved, last_id, now, title=None):
    """A roll-up of merged tasks; a member is unread while its merge is
    newer than both the roll-up's read time and its own ``task:<slug>``
    one (the key it had before roll-ups)."""
    rows = sorted(rows, key=lambda r: -r[0]["id"])
    st = saved.get(key) or {}
    members = []
    for e, t, *_ in rows:
        own = (saved.get("task:" + t["slug"]) or {}).get("read_at") or ""
        read = max(st.get("read_at") or "", own)
        members.append({"task": t["slug"], "title": t["title"],
                        "time": e["ts"], "event_id": e["id"],
                        "summary": sentence(e, t["title"]),
                        "warnings": _warned(e), "unread": e["ts"] > read})
    n, warn = len(members), sum(1 for m in members if m["warnings"])
    fresh = sum(1 for m in members if m["unread"])
    head = "%s: %s merged" % (title or name or "No sprint", _n(n, "task"))
    if warn:
        head += ", %d with warnings" % warn
    summary = ", ".join(m["title"] for m in members[:2])
    if n > 2:
        summary += " and %d more" % (n - 2)
    if close is not None:
        summary = sentence(close[0], None) + close[5]
    it = _item(key, RESULTS, "rollup", head, summary, rows[0][0], saved,
               last_id, now, count=n)
    it.update({"sprint": name, "members": members, "events": [],
               "unread": bool(fresh),
               "new": any(m["event_id"] > last_id for m in members),
               "new_count": fresh if st.get("read_at") else 0,
               "warnings": warn})
    return it


def _results(conn, project, f, saved, last_id, now, requests, taken):
    out = _rollups(conn, project, f, saved, last_id, now)
    out = [i for i in out if i["key"] not in taken]
    for key, rows in f["requests"].items():
        if key in taken:
            continue
        e, _, kind, label, needs, extra = rows[-1]
        body = requests.get(key.split(":", 1)[1], ("", None))[0]
        out.append(_item(key, RESULTS, kind,
                         "%s: %s" % (label, body) if body else label,
                         sentence(e, None) + extra, e, saved, last_id, now,
                         count=len(rows), events=rows))
        sprint = _planned_sprint(conn, project, rows)
        if sprint:
            out[-1]["sprint"] = sprint
    rows = f["network"]
    if rows and "network" not in taken:
        e = rows[-1][0]
        out.append(_item("network", RESULTS, "network_action",
                         "%s: %s" % (rows[-1][3], _n(len(rows), "action")),
                         sentence(e, None), e, saved, last_id, now,
                         count=len(rows), events=rows))
    return out


def _planned_sprint(conn, project, rows):
    """The sprint a goal request's newest plan event names (``pm request
    close --sprint``), when it still exists, for the Inbox row's Open
    sprint button; else None."""
    for r in reversed(rows):
        d = r[0].get("data") or {}
        if isinstance(d, dict) and d.get("via") == "close" and \
                d.get("sprint"):
            name = str(d["sprint"])
            return name if db.get_sprint(conn, project, name) else None
    return None


def summary_line(other, resolved, days=SUMMARY_DAYS):
    """The summary line: ``{total, days, counts: {kind: n}, text}``."""
    counts = {}
    for kind, _ in other:
        counts[kind] = counts.get(kind, 0) + 1
    if resolved:
        counts["resolved"] = resolved
    parts = ["%d %s" % (counts[k], one if counts[k] == 1 else many)
             for k, one, many in OTHER if counts.get(k)]
    total = sum(counts.values())
    if not parts:
        text = "No other updates in the last %d days." % days
    else:
        text = (", ".join(parts[:-1]) + " and " + parts[-1]
                if len(parts) > 1 else parts[0])
        text = text[0].upper() + text[1:] + " in the last %d days." % days
    return {"total": total, "days": days, "counts": counts, "text": text,
            "title": _n(total, "other update")}


def _build(conn, project, days=WINDOW_DAYS, now=None):
    require_project(conn, project)
    now = now or _now()
    st = store.inbox_state(conn, project)
    saved, last_id = st["items"], st["last_event_id"] or 0
    f, _ = _scan(conn, project, days, now)
    requests = _request_titles(conn, project) if f["requests"] else {}
    waiting = _waiting(conn, project, f, saved, last_id, now, requests)
    taken = {i["key"] for i in waiting}
    problems, resolved = _problems(f, saved, last_id, now, taken)
    taken |= {i["key"] for i in problems}
    results = _results(conn, project, f, saved, last_id, now, requests,
                       taken)
    _request_heard(conn, project, results, now)
    items = []
    for part in (waiting, problems, results):
        items += sorted(part, key=lambda i: (i["time"], i["event_id"]),
                        reverse=True)
    # Tasks whose only news was routine (moves, runs, pushes...): counted
    # once each, and not when they already show above.
    shown = {i["task"] for i in items if i["task"]}
    shown |= {m["task"] for i in items for m in i.get("members") or ()}
    routine = [("routine", None) for tid in f["routine"]
               if f["tasks"][tid]["slug"] not in shown]
    return {"items": items, "state": st,
            "summary": summary_line(f["other"] + routine, resolved)}


HEARD_WAITING = "The PM hasn't picked this up yet"
HEARD_REPLIED = "The PM replied"


def _request_heard(conn, project, items, now):
    """Add to each request item's summary whether the PM has picked it up
    (``pm_heard``: ``waiting`` / ``replied``), and how long it has waited
    when the PM has been at work since (its own runs, merges, reviews)."""
    mine = [i for i in items if i["key"].startswith("request:")]
    if not mine:
        return
    waiting = request_waiting.waiting_ids(conn, project)
    # A reply of the PM's own: pm request close's note is not one.
    notes = request_waiting.close_note_ids(conn, project)
    replied = {r[0] for r in conn.execute(
        "SELECT m.request_id, m.id FROM request_messages m JOIN requests"
        " r ON r.id = m.request_id WHERE r.project = ? AND m.author = 'pm'",
        (project,)) if r[1] not in notes}
    for i in mine:
        try:
            rid = int(i["key"].split(":", 1)[1])
        except ValueError:
            continue
        if rid in waiting:
            note, i["pm_heard"] = HEARD_WAITING, "waiting"
            mins = request_waiting.minutes_since(waiting[rid], now)
            if mins >= request_waiting.STALE_MINUTES and \
                    request_waiting.pm_active_since(conn, project,
                                                    waiting[rid]):
                note += (": waiting %d min while the PM worked on other "
                         "things" % mins)
        elif rid in replied:
            note, i["pm_heard"] = HEARD_REPLIED, "replied"
        else:
            continue
        i["summary"] = "%s. %s" % (i["summary"], note)


def build(conn, project, days=WINDOW_DAYS, now=None):
    """``(items, state)``: every item of ``project`` (snoozed ones too), in
    section order (:data:`SECTIONS`), newest first inside a section."""
    b = _build(conn, project, days, now)
    return b["items"], b["state"]


def inbox(conn, project, unread=False, limit=DEFAULT_LIMIT, before=None,
          snoozed=False, now=None):
    """``{project, sections: [{id, title, count, unread, items}], summary:
    {total, days, counts, text, title}, waiting, items, unread, needs_you,
    new, snoozed, last_seen, last_event_id, latest_event_id, more}``.

    ``items``: the visible items (not snoozed; with ``snoozed`` only the
    snoozed ones), in section order, at most ``limit``, those after the
    item with event id ``before`` if given (the next page); ``unread`` keeps unread ones; ``sections``
    groups the same items (a section with none is left out). ``waiting``:
    the items waiting on you (section 1), the number the header badge
    shows; ``needs_you`` is the same number. ``unread`` / ``new`` count the
    three sections' visible items (a roll-up counts as one); the summary
    line counts in neither. ``readable``: the unread ones that "mark all
    read" reads (not those waiting on you), so the board knows whether it
    can offer it without asking for every item."""
    b = _build(conn, project, now=now)
    items, st = b["items"], b["state"]
    visible = [i for i in items if i["snoozed"] == bool(snoozed)]
    shown = [i for i in visible if not unread or i["unread"]]
    if before is not None:  # the items after the one with that event id
        at = [n for n, i in enumerate(shown) if i["event_id"] == before]
        shown = shown[at[0] + 1:] if at else [
            i for i in shown if i["event_id"] < before]
    live = [i for i in items if not i["snoozed"]]
    page = shown[:limit]
    sections = []
    for sid, title in SECTIONS:
        rows = [i for i in page if i["section"] == sid]
        if rows:
            sections.append({
                "id": sid, "title": title, "items": rows,
                "count": sum(1 for i in visible if i["section"] == sid),
                "unread": sum(1 for i in visible
                              if i["section"] == sid and i["unread"])})
    waiting = sum(1 for i in live if i["section"] == WAITING)
    return {"project": project, "sections": sections,
            "summary": b["summary"], "waiting": waiting, "items": page,
            "more": len(shown) > limit,
            "unread": sum(1 for i in live if i["unread"]),
            "readable": sum(1 for i in live
                            if i["unread"] and i["section"] != WAITING),
            "needs_you": waiting,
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
        # A roll-up is read while its members are (their task:<slug> keys
        # count too): unread clears those as well.
        for m in item.get("members") or ():
            if not m["unread"]:
                store.mark_read(conn, project, "task:" + m["task"],
                                read=False)
        return store.mark_read(conn, project, key, read=False)
    if not item["unread"]:
        return store.get_item(conn, project, key)
    if item["read_at"]:
        return store._write(conn, project, key, "inbox_read", {},
                            read_at=db.now())
    return store.mark_read(conn, project, key)


def read_all(conn, project, read=True):
    """Mark every visible (unsnoozed) item of the Failures and Results
    sections read, or with ``read=False`` every read one unread. What waits
    on you stays: it needs an action, not a read. Returns the keys
    changed."""
    out = []
    for i in build(conn, project)[0]:
        if i["section"] == WAITING or i["snoozed"] \
                or i["unread"] == (not read) or i["key"] == EARLIER:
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
