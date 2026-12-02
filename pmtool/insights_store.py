"""The Insights store: analyst runs, the insights each run wrote, and what
the user did about them (tables ``insight_runs``, ``insights``,
``insight_reactions``, migration v18). The contract the analyst run, the
check, the reactions and the board page code against is
``docs/insights-store.md``; this docstring is the short version.

A **run** is one session of the AI analyst (design note
``docs/design/insights-2.md``)::

    start_run -> running --finish_run--> done
                 running --fail_run----> failed   (its insights deleted)

At most one run per project is ``running``. While it runs the analyst
writes insights into it (:func:`add_insight`, after the check of
:func:`verify`) and says what it is reading (:func:`set_activity`). The
page shows the newest ``done`` run (:func:`current`): a run is atomic,
the previous run's insights stay until the next one is done.

An **insight** is ``{key, rank, headline, facts, why, change, trend,
actions, receipts}``; prose cites receipts as ``{{text|receipt id}}``.
The ``key`` is the analyst's stable name for a conclusion, so the same
conclusion in later runs is recognised (:func:`history`: "Also on
{date}").

A **reaction** is the user's: ``acted`` (an action of the insight was
taken: a task filed, a convention or goal added), ``dismissed``,
``wrong`` (folds the insight) and ``undo`` (unfolds it). They are folded
into each insight as the page needs (:func:`fold`).

Who may do what comes from who the caller is (:func:`caller`), never from
a flag: :data:`ALLOWED`. The analyst run is marked by ``PM_INSIGHTS=<run
id>`` (:data:`pmtool.hosts.INSIGHTS_ENV`) and writes only into that run;
only the user reacts; the PM and every other agent read.

Text: the analyst's always masked (:mod:`pmtool.text_mask`), JSON by
value; the user's reaction text stored as typed (the CLI warns). Events:
``insight_run`` (``action``), ``insight_reaction``. Standard library
only.
"""

import json
import os
import re

from pmtool import db, hosts, sprint_text, text_mask
from pmtool.storage import (check_id, clean_body, clean_name, dump_json,
                            load_json, preview, require_project)

ENV = hosts.INSIGHTS_ENV       # PM_INSIGHTS=<run id>: the analyst run

YOU, PM, ANALYST, AGENT = "you", "pm", "analyst", "agent"
RUN_KINDS = ("close", "manual")
RUN_STATES = ("running", "done", "failed")
REACTIONS = ("acted", "dismissed", "wrong", "undo")
STATES = ("open", "dismissed", "wrong")      # an insight's folded state
# Receipt type -> the word the page shows (design note 5.1). The fields
# each type resolves with are in docs/insights-store.md, section 3.
RECEIPT_TYPES = {"finding": "Finding", "stat": "Sprint figures",
                 "qa": "QA report", "kb": "Knowledge base", "doc": "Doc",
                 "code": "In the code", "task": "Task"}
RECEIPT_REFS = {"finding": str, "sprint": str, "measure": str,
                "entry": str, "attempt": int, "path": str, "line": int,
                "task": str}
TREND_TYPES = ("rows", "stack", "split", "bars")
TONES = ("strong", "quiet")
ACTION_KINDS = {"file_task": "File a task",
                "convention": "Add as a convention",
                "goal": "Add a roadmap goal",
                "setting": "Change the setting"}
PRIORITIES = ("P0", "P1", "P2")

MAX_INSIGHTS = 5               # per run (design note 3.3, 4)
KEY_MAX, HEADLINE_MAX, PROSE_MAX = 60, 160, 4000
RECEIPTS_MAX, ACTIONS_MAX, QUOTE_MAX = 30, 4, 1000
TEXT_MAX = 2000                # a reaction's text
ACTIVITY_MAX, REASON_MAX = 200, 500
JSON_MAX = 64 * 1024           # receipts, trend, actions: each
HISTORY_MAX = 20               # earlier runs listed per insight

KEY_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
RECEIPT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,16}$")
CITE_RE = re.compile(r"\{\{([^{}|]+)\|([^{}|]+)\}\}")

# action -> who may do it (``caller()["as"]``); docs/insights-store.md,
# section 5, has the table.
ALLOWED = {
    "show": (YOU, PM, ANALYST, AGENT),
    "start": (YOU, PM),
    "activity": (ANALYST,),
    "add": (ANALYST,),
    "finish": (ANALYST, YOU, PM),
    "fail": (ANALYST, YOU, PM),
    "record": (YOU, PM),
    "react": (YOU,),
    # Recording that an action of an insight was taken (a task filed from
    # it): the user, and the PM, which reads the insights at a sprint
    # close and files what it agrees with. Dismissing, marking wrong and
    # undoing stay the user's (insights-reactions).
    "act": (YOU, PM),
}
COMMANDS = {"show": "pm insights show", "start": "pm insights write",
            "activity": "pm insights say", "add": "pm insights add",
            "finish": "pm insights done", "fail": "pm insights fail",
            "record": "insights_store.update_run",
            "react": "pm insights dismiss|wrong|undo",
            "act": "pm insights act"}
_WHO = {YOU: "you", PM: "the PM", ANALYST: "the Insights analyst run",
        AGENT: "an agent"}
_HINT = {
    "add": "only the analyst run writes insights; it is started with pm "
           "insights write, or by a sprint close",
    "activity": "only the analyst run says what it is reading",
    "react": "only the user reacts to an insight: on the board's Insights "
             "page, or with %s in a terminal",
    "start": "the user or the PM starts the analyst",
    "act": "the user or the PM records what was done about an insight (pm "
           "task add --insight-run RUN --insight KEY, or %s); dismissing "
           "and marking wrong are the user's",
}


class Refused(ValueError):
    """This caller may not do this (exit 2 in the CLI, 403 on the
    board)."""


# ---------------------------------------------------------------- who

def marked_run(environ=None):
    """The run id in ``PM_INSIGHTS``, None when it isn't set, 0 when it is
    set but isn't a run id (such a caller is the analyst and may write
    nowhere)."""
    env = os.environ if environ is None else environ
    raw = (env.get(ENV) or "").strip()
    if not raw:
        return None
    return int(raw) if raw.isdigit() and int(raw) > 0 else 0


def caller(conn, project, environ=None):
    """Who this process is for the Insights store: ``{"as":
    you|pm|analyst|agent, "who": a plain label, "run": the analyst's run
    id or None}``.

:func:`pmtool.hosts.detect`: the user (no agent marker) is ``you``; a
    host session is ``pm`` when it holds the project's PM role, or when
    hosts are off (a test or temp database); everyone else (a sub-agent,
    a host session that isn't the PM, a lead, a worker, the request
    assistant, the product owner run) is ``agent`` and reads only.

    ``PM_INSIGHTS`` (:data:`ENV`) can only narrow what is allowed, never
    widen it: it makes the analyst run of a process pm started for it
    (``hosts.detect`` says ``analyst``) and of the user's own process (no
    agent marker, no ``PM_ROADMAP``); anyone else that sets it (the PM, a
    worker, the assistant, the product owner run, a sub-agent) reads
    only, as ``agent``."""
    env = os.environ if environ is None else environ
    run = marked_run(env)
    actor = hosts.detect(env)
    if (run is not None and actor["role"] in ("user", "analyst")
            and not (env.get(hosts.ROADMAP_ENV) or "").strip()):
        return {"as": ANALYST, "who": _WHO[ANALYST], "run": run}
    c = _unmarked(conn, project, env, actor)
    if run is not None:
        return {"as": AGENT, "run": None,
                "who": "%s with %s set (it only narrows)" % (c["who"], ENV)}
    return c


def _unmarked(conn, project, env, actor):
    """:func:`caller` as if ``PM_INSIGHTS`` weren't set."""
    role = actor["role"]
    if role == "user":
        return {"as": YOU, "who": "you", "run": None}
    if role == "host":
        actor = hosts.resolve(conn, project, actor)
        if actor["role"] == "subagent":
            return {"as": AGENT, "run": None,
                    "who": "a sub-agent of %s" % hosts.label(
                        actor["parent"]["host"], actor["parent"]["session"])}
        if not hosts.active(env):
            return {"as": PM, "who": _WHO[PM], "run": None}
        me = hosts.whoami(hosts.get_role(conn, project), actor)
        if me["is_pm"]:
            return {"as": PM, "who": _WHO[PM], "run": None}
        return {"as": AGENT, "run": None,
                "who": "a %s session that isn't the PM of %s"
                       % (hosts.LABELS.get(actor["host"], "host"), project)}
    return {"as": AGENT, "run": None,
            "who": {"lead": "a squad lead", "worker": "a pm worker run",
                    "assistant": "the request assistant",
                    "owner": "the product owner run"}.get(role, "an agent")}


def board_caller():
    """The board writes as the user."""
    return {"as": YOU, "who": "you", "run": None}


def check(c, project, action):
    """``c["as"]``, or raise :class:`Refused` unless ``c`` may do
    ``action`` (the analyst's run is checked by the store functions)."""
    who = c["as"]
    if who in ALLOWED[action]:
        return who
    allowed = " or ".join(_WHO[x] for x in ALLOWED[action])
    hint = _HINT.get(action) or "it may read insights with pm insights show"
    if "%s" in hint:
        hint = hint % COMMANDS[action]
    raise Refused("`%s` is for %s, and this is %s: %s"
                  % (COMMANDS[action], allowed, c["who"], hint))


def _by(by, action):
    """``by`` checked against :data:`ALLOWED` (the store's own guard)."""
    if by not in ALLOWED[action] or by == AGENT:
        raise Refused("%s may not %s insights" % (_WHO.get(by, repr(by)),
                                                   action))
    return by


def _own_run(by, run, environ=None):
    """The analyst writes only into the run its marker names."""
    if by != ANALYST:
        return
    mine = marked_run(environ)
    if mine is not None and mine != run["id"]:
        raise Refused("this analyst run is run #%s (%s), not run #%d"
                      % (mine or "?", ENV, run["id"]))


# ---------------------------------------------------------------- runs

def _run(row, count=None):
    d = dict(row)
    d["commit"] = d.pop("commit_sha")
    d["by"] = d.pop("started_by")
    d["sources"] = load_json(d["sources"], {})
    if count is not None:
        d["insights"] = count
    keys = ("id", "project", "kind", "sprint", "state", "reason",
            "activity", "sources", "model", "session", "commit", "cost_usd",
            "turns", "dropped", "insights", "by", "started", "ended")
    return {k: d.get(k) for k in keys}


def _count(conn, rid):
    return conn.execute("SELECT COUNT(*) FROM insights WHERE run = ?",
                        (rid,)).fetchone()[0]


def get_run(conn, project, run):
    """One run, or KeyError."""
    rid = check_id("run id", str(run).lstrip("#") if isinstance(run, str)
                   else run)
    row = conn.execute("SELECT * FROM insight_runs WHERE id = ? AND"
                       " project = ?", (rid, project)).fetchone()
    if row is None:
        raise KeyError("no insights run #%d in project %r" % (rid, project))
    return _run(row, _count(conn, rid))


def list_runs(conn, project, limit=20):
    """The runs, newest first."""
    require_project(conn, project)
    rows = conn.execute(
        "SELECT r.*, (SELECT COUNT(*) FROM insights i WHERE i.run = r.id)"
        " AS n FROM insight_runs r WHERE r.project = ? ORDER BY r.id DESC"
        " LIMIT ?", (project, int(limit))).fetchall()
    return [_run(r, r["n"]) for r in rows]


def running_run(conn, project):
    """The project's running run, or None."""
    row = conn.execute("SELECT * FROM insight_runs WHERE project = ? AND"
                       " state = 'running' ORDER BY id DESC LIMIT 1",
                       (project,)).fetchone()
    return _run(row, _count(conn, row["id"])) if row else None


def _log_run(conn, project, action, run, by, extra=None):
    data = {"action": action, "run": run["id"], "kind": run["kind"],
            "state": run["state"], "by": by}
    data.update(extra or {})
    db._log(conn, project, "insight_run", None, data)


def _sources(value):
    if value is None:
        return {}
    if not isinstance(value, dict) or not all(
            isinstance(k, str) and re.match(r"^[a-z_]{1,40}$", k) and
            isinstance(v, int) and not
            isinstance(v, bool) and v >= 0 for k, v in value.items()):
        raise ValueError("sources must be {name: count}, e.g. {\"sprints\":"
                         " 24, \"qa_reports\": 7, \"kb_entries\": 36,"
                         " \"findings\": 5}")
    return value


@db.atomic
def start_run(conn, project, kind="manual", sprint=None, by=YOU,
              model=None, sources=None, commit=None):
    """A new ``running`` run; refused (:class:`pmtool.db.Conflict`) while
    another one runs. ``sprint``: the sprint whose close started it (kind
    ``close``), or the sprint it was started in. Returns the run."""
    _by(by, "start")
    require_project(conn, project)
    if kind not in RUN_KINDS:
        raise ValueError("run kind must be one of %s" % ", ".join(RUN_KINDS))
    if sprint is not None:
        s = db.get_sprint(conn, project, db._clean_sprint_name(sprint))
        if s is None:
            raise KeyError("no sprint %s in project %r"
                           % (sprint_text.named(sprint), project))
        sprint = s["name"]
    elif kind == "close":
        raise ValueError("a run started by a sprint close names the sprint")
    other = running_run(conn, project)
    if other is not None:
        raise db.Conflict("the analyst is already running (run #%d, "
                          "started %s)" % (other["id"], other["started"]))
    fields = _record_fields({"model": model, "commit": commit,
                             "sources": sources})
    cur = conn.execute(
        "INSERT INTO insight_runs (project, kind, sprint, state, sources,"
        " model, commit_sha, started_by, started) VALUES"
        " (?, ?, ?, 'running', ?, ?, ?, ?, ?)",
        (project, kind, sprint, fields.get("sources", "{}"),
         fields.get("model"), fields.get("commit_sha"), by, db.now()))
    run = get_run(conn, project, cur.lastrowid)
    _log_run(conn, project, "start", run, by,
             {"sprint": sprint} if sprint else None)
    return run


def _record_fields(fields):
    """Cleaned run columns from ``{model, session, commit, cost_usd,
    turns, sources}`` (None values left out)."""
    out = {}
    for k in ("model", "session"):
        v = fields.get(k)
        if v is not None:
            out[k] = text_mask.check_identifier(k, clean_name(k, v, 200))
    if fields.get("commit") is not None:
        c = str(fields["commit"]).strip().lower()
        if not re.match(r"^[0-9a-f]{7,40}$", c):
            raise ValueError("commit must be 7 to 40 hex characters")
        out["commit_sha"] = c
    if fields.get("cost_usd") is not None:
        v = fields["cost_usd"]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
            raise ValueError("cost_usd must be a number, 0 or more")
        out["cost_usd"] = float(v)
    if fields.get("turns") is not None:
        v = fields["turns"]
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise ValueError("turns must be a whole number, 0 or more")
        out["turns"] = v
    if fields.get("sources") is not None:
        out["sources"] = dump_json("sources", _sources(fields["sources"]))
    unknown = set(fields) - {"model", "session", "commit", "cost_usd",
                             "turns", "sources"}
    if unknown:
        raise ValueError("unknown run field(s): %s" % ", ".join(
            sorted(unknown)))
    return out


@db.atomic
def update_run(conn, project, run, by=YOU, **fields):
    """Record what the launcher knows about a run, in any state: ``model,
    session, commit, cost_usd, turns, sources``. No change: no event.
    Returns the run."""
    _by(by, "record")
    r = get_run(conn, project, run)
    cols = _record_fields(fields)
    cur = {"model": r["model"], "session": r["session"],
           "commit_sha": r["commit"], "cost_usd": r["cost_usd"],
           "turns": r["turns"], "sources": dump_json("sources",
                                                     r["sources"])}
    changed = [k for k in cols if cols[k] != cur[k]]
    if not changed:
        return r
    conn.execute("UPDATE insight_runs SET %s WHERE id = ?" % ", ".join(
        "%s = ?" % k for k in changed), [cols[k] for k in changed] + [r["id"]])
    r = get_run(conn, project, r["id"])
    _log_run(conn, project, "update", r, by, {"fields": sorted(
        "commit" if k == "commit_sha" else k for k in changed)})
    return r


def _require_running(run):
    if run["state"] != "running":
        raise ValueError("insights run #%d is %s, not running" % (
            run["id"], run["state"]))


@db.atomic
def set_activity(conn, project, run, text, by=ANALYST):
    """What the analyst is reading now, for the page's band ("QA reports,
    4 of 7"); masked. Returns the run."""
    _by(by, "activity")
    r = get_run(conn, project, run)
    _own_run(by, r)
    _require_running(r)
    text = text_mask.prepare(conn, text_mask.AGENT, clean_name(
        "activity", text, ACTIVITY_MAX))
    if text == r["activity"]:
        return r
    conn.execute("UPDATE insight_runs SET activity = ? WHERE id = ?",
                 (text, r["id"]))
    r = get_run(conn, project, r["id"])
    _log_run(conn, project, "activity", r, by, {"activity": text})
    return r


@db.atomic
def finish_run(conn, project, run, by=ANALYST):
    """``running`` -> ``done``: its insights become the project's current
    ones. Returns the run."""
    _by(by, "finish")
    r = get_run(conn, project, run)
    _own_run(by, r)
    _require_running(r)
    cur = conn.execute("UPDATE insight_runs SET state = 'done', ended = ?"
                       " WHERE id = ? AND state = 'running'",
                       (db.now(), r["id"]))
    if cur.rowcount != 1:
        raise db.Conflict("insights run #%d changed meanwhile" % r["id"])
    r = get_run(conn, project, r["id"])
    _log_run(conn, project, "done", r, by, {"insights": r["insights"],
                                            "dropped": r["dropped"]})
    return r


@db.atomic
def fail_run(conn, project, run, reason, by=YOU):
    """``running`` -> ``failed`` with ``reason`` in plain words ("it reached
    its limit of 40 turns"; masked). Nothing it wrote is kept: its
    insights are deleted (their number is in the event). Returns the
    run."""
    _by(by, "fail")
    r = get_run(conn, project, run)
    _own_run(by, r)
    _require_running(r)
    reason = text_mask.prepare(conn, text_mask.AGENT, clean_name(
        "reason", reason, REASON_MAX))
    n = conn.execute("DELETE FROM insights WHERE run = ?",
                     (r["id"],)).rowcount
    cur = conn.execute("UPDATE insight_runs SET state = 'failed', reason ="
                       " ?, ended = ? WHERE id = ? AND state = 'running'",
                       (reason, db.now(), r["id"]))
    if cur.rowcount != 1:
        raise db.Conflict("insights run #%d changed meanwhile" % r["id"])
    r = get_run(conn, project, r["id"])
    _log_run(conn, project, "failed", r, by, {"reason": reason,
                                              "discarded": n})
    return r


# ---------------------------------------------------------------- insights

def citations(text):
    """``[(cited text, receipt id)]`` of ``{{text|id}}`` spans, in order
    (the check and the page use the same rule)."""
    return [(m.group(1), m.group(2).strip()) for m in CITE_RE.finditer(
        text or "")]


def _str(field, v, n, need=False):
    if v is None and not need:
        return ""
    return clean_body(field, v, n, allow_empty=not need)


def _nums(field, v, n=None):
    if not isinstance(v, list) or not all(
            isinstance(x, (int, float)) and not isinstance(x, bool)
            for x in v):
        raise ValueError("%s must be a list of numbers" % field)
    if n is not None and len(v) != n:
        raise ValueError("%s must have %d values, one per x label, got %d"
                         % (field, n, len(v)))
    return v


def _labels(field, v):
    if not isinstance(v, list) or not v or not all(
            isinstance(x, str) and x.strip() for x in v):
        raise ValueError("%s must be a list of labels" % field)
    return [clean_name(field, x, 80) for x in v]


def _series(field, v, n):
    if not isinstance(v, list) or not v:
        raise ValueError("%s must be a list of {label, tone, values}" % field)
    out = []
    for s in v:
        if not isinstance(s, dict) or set(s) - {"label", "tone", "values"}:
            raise ValueError("each of %s is {label, tone, values}" % field)
        tone = s.get("tone", "strong")
        if tone not in TONES:
            raise ValueError("tone must be strong or quiet")
        out.append({"label": clean_name("label", s.get("label"), 80),
                    "tone": tone, "values": _nums("values", s.get("values"),
                                                  n)})
    return out


def clean_trend(trend, receipt_ids):
    """A trend (design note 6) checked for shape: ``None`` or ``{type:
    rows|stack|split|bars, caption, receipt, ...}``."""
    if trend is None:
        return None
    if not isinstance(trend, dict):
        raise ValueError("trend must be an object or null")
    t = trend.get("type")
    if t not in TREND_TYPES:
        raise ValueError("trend type must be one of %s" % ", ".join(
            TREND_TYPES))
    out = {"type": t, "caption": clean_name("caption", trend.get("caption"),
                                            200),
           "receipt": trend.get("receipt")}
    if out["receipt"] not in receipt_ids:
        raise ValueError("the trend's receipt %r is not one of the "
                         "insight's receipts" % (out["receipt"],))
    allowed = {"type", "caption", "receipt"}
    if t in ("rows", "stack", "bars"):
        out["x"] = _labels("x", trend.get("x"))
        n = len(out["x"])
    if t == "rows":
        out["rows"] = _series("rows", trend.get("rows"), n)
        allowed |= {"x", "rows"}
    elif t == "stack":
        out["series"] = _series("series", trend.get("series"), n)
        allowed |= {"x", "series"}
    elif t == "bars":
        out["values"] = _nums("values", trend.get("values"), n)
        if trend.get("unit") is not None:
            out["unit"] = clean_name("unit", trend["unit"], 20)
        if trend.get("n") is not None:
            out["n"] = _nums("n", trend["n"], n)
        allowed |= {"x", "values", "unit", "n"}
    elif t == "split":
        bars = trend.get("bars")
        if not isinstance(bars, list) or not bars:
            raise ValueError("a split trend has bars: [{label, parts: "
                             "[[name, count], ...]}]")
        out["bars"] = []
        for b in bars:
            parts = b.get("parts") if isinstance(b, dict) else None
            if not isinstance(parts, list) or not parts or not all(
                    isinstance(p, list) and len(p) == 2 and isinstance(
                        p[0], str) for p in parts):
                raise ValueError("each split bar is {label, parts: [[name,"
                                 " count], ...]}")
            _nums("parts", [p[1] for p in parts])
            out["bars"].append({"label": clean_name("label", b.get("label"),
                                                    80),
                                "parts": [[clean_name("part", p[0], 40), p[1]]
                                          for p in parts]})
        allowed |= {"bars"}
    extra = set(trend) - allowed
    if extra:
        raise ValueError("unknown trend field(s) for a %s trend: %s"
                         % (t, ", ".join(sorted(extra))))
    return out


def clean_receipts(receipts):
    """Receipts checked for shape (their truth is :func:`verify`'s): a
    list of ``{id, type, title, where?, quote?, <refs>?, ...}``. ``kind``
    is set from the type."""
    if not isinstance(receipts, list) or not receipts:
        raise ValueError("an insight needs its receipts: a list of {id, "
                         "type, title, where, quote}")
    if len(receipts) > RECEIPTS_MAX:
        raise ValueError("at most %d receipts per insight" % RECEIPTS_MAX)
    out, seen = [], set()
    for r in receipts:
        if not isinstance(r, dict):
            raise ValueError("each receipt is an object")
        rid = r.get("id")
        if not isinstance(rid, str) or not RECEIPT_ID_RE.match(rid):
            raise ValueError("receipt id %r: 1 to 16 letters, digits, - or"
                             " _" % (rid,))
        if rid in seen:
            raise ValueError("receipt id %r is used twice" % rid)
        seen.add(rid)
        if r.get("type") not in RECEIPT_TYPES:
            raise ValueError("receipt %s: type must be one of %s" % (
                rid, ", ".join(RECEIPT_TYPES)))
        c = dict(r)
        c["kind"] = RECEIPT_TYPES[r["type"]]
        c["title"] = clean_name("receipt title", r.get("title"), 200)
        c["where"] = clean_name("where", r["where"], 300) if r.get(
            "where") else ""
        c["quote"] = _str("quote", r.get("quote"), QUOTE_MAX)
        for k, typ in RECEIPT_REFS.items():
            if k in c and c[k] is not None and (
                    not isinstance(c[k], typ) or isinstance(c[k], bool)):
                raise ValueError("receipt %s: %s must be %s" % (
                    rid, k, "a number" if typ is int else "text"))
        out.append(c)
    return out


def clean_actions(actions):
    """Actions checked for shape: ``[{kind, label?, title, detail?,
    priority?, labels?, field?, value?}]`` (``index`` set from order)."""
    if actions is None:
        return []
    if not isinstance(actions, list) or len(actions) > ACTIONS_MAX:
        raise ValueError("actions must be a list of at most %d" % ACTIONS_MAX)
    out = []
    for i, a in enumerate(actions):
        if not isinstance(a, dict) or a.get("kind") not in ACTION_KINDS:
            raise ValueError("each action is {kind: %s, title, ...}" % "|".join(
                ACTION_KINDS))
        extra = set(a) - {"kind", "label", "title", "detail", "priority",
                          "labels", "field", "value", "index"}
        if extra:
            raise ValueError("unknown action field(s): %s" % ", ".join(
                sorted(extra)))
        c = {"index": i, "kind": a["kind"],
             "label": clean_name("label", a.get("label") or
                                 ACTION_KINDS[a["kind"]], 60),
             "title": clean_name("action title", a.get("title"), 200),
             "detail": _str("detail", a.get("detail"), PROSE_MAX)}
        if a.get("priority") is not None:
            if a["priority"] not in PRIORITIES:
                raise ValueError("priority must be P0, P1 or P2")
            c["priority"] = a["priority"]
        if a.get("labels") is not None:
            c["labels"] = db.clean_labels(list(a["labels"]))
        if a.get("field") is not None:
            c["field"] = text_mask.check_identifier("field", clean_name(
                "field", a["field"], 100))
        if "value" in a:
            c["value"] = a["value"]
        out.append(c)
    return out


FIELDS = ("key", "rank", "headline", "facts", "why", "change", "trend",
          "actions", "receipts", "changed")
# ``changed``: what changed in the evidence since the user dismissed this
# key or marked it wrong (required to raise such a key again:
# :func:`raised_again`). Not a column: it is kept in the insight's
# ``insight_run`` ``add`` event (no migration) and read back as the
# insight's ``changed``.
CHANGED_MAX = 1000


def clean_insight(data):
    """An insight as the analyst sends it to ``pm insights add --data``,
    checked for shape only (types, sizes, receipt ids that exist):
    the dict :func:`add_insight` stores. ValueError otherwise."""
    if not isinstance(data, dict):
        raise ValueError("an insight is a JSON object: {%s}" % ", ".join(
            FIELDS))
    unknown = set(data) - set(FIELDS)
    if unknown:
        raise ValueError("unknown insight field(s): %s (use %s)" % (
            ", ".join(sorted(unknown)), ", ".join(FIELDS)))
    key = data.get("key")
    if not isinstance(key, str) or len(key) > KEY_MAX or \
            not KEY_RE.match(key):
        raise ValueError("key %r: lowercase words joined by -, at most %d "
                         "characters (the conclusion's stable name, e.g. "
                         "masking-by-form-never-converges)" % (key, KEY_MAX))
    text_mask.check_identifier("key", key)
    rank = data.get("rank")
    if rank is not None and (isinstance(rank, bool) or not isinstance(
            rank, int) or not 1 <= rank <= MAX_INSIGHTS):
        raise ValueError("rank must be 1 to %d" % MAX_INSIGHTS)
    receipts = clean_receipts(data.get("receipts"))
    ids = {r["id"] for r in receipts}
    out = {"key": key, "rank": rank,
           "headline": clean_name("headline", data.get("headline"),
                                  HEADLINE_MAX),
           "facts": _str("facts", data.get("facts"), PROSE_MAX, need=True),
           "why": _str("why", data.get("why"), PROSE_MAX),
           "change": _str("change", data.get("change"), PROSE_MAX),
           "receipts": receipts,
           "actions": clean_actions(data.get("actions")),
           "trend": clean_trend(data.get("trend"), ids),
           "changed": _str("changed", data.get("changed"), CHANGED_MAX)}
    for field in ("facts", "why", "change", "changed"):
        for text, rid in citations(out[field]):
            if rid not in ids:
                raise ValueError("%s cites receipt %r, which the insight "
                                 "doesn't have" % (field, rid))
    for field in ("receipts", "actions", "trend"):
        dump_json(field, out[field], JSON_MAX)
    return out


def verify(conn, project, run, insight, repo=None):
    """The check of design note 5.2: the reasons ``insight`` (as
    :func:`clean_insight` returns it) may not be stored, ``[]`` when it
    may. Two rules: the dismissed-key rule (:func:`raised_again`,
    insights-reactions) and :func:`pmtool.insights_check.check` (every
    figure and quote backed by a receipt; rules: docs/insights-check.md).
    Without that module only the first refuses. ``repo``: a path in the
    git repository the check reads files from (``pm --repo``; default:
    the current directory)."""
    import importlib
    problems = raised_again(conn, project, insight)
    try:
        # import_module, not ``from pmtool import``: it reads sys.modules
        # first, so a test can put a stand-in there even after the real
        # module was imported in the same process.
        insights_check = importlib.import_module("pmtool.insights_check")
    except ImportError:
        return problems
    return problems + list(insights_check.check(conn, project, run, insight,
                                                repo=repo))


def raised_again(conn, project, insight):
    """The dismissed-key rule (design note 5.3, 5.4): a key whose newest
    insight the user dismissed or marked wrong (:func:`dismissed_keys`)
    may be raised again only with ``changed``, what changed in its
    evidence since. ``[reason]`` when ``insight`` (as :func:`clean_insight`
    returns it) breaks it, else ``[]``."""
    if (insight.get("changed") or "").strip():
        return []
    prev = _dismissed(conn, project, insight.get("key"))
    if prev is None:
        return []
    return ["the user %s the conclusion %s on %s%s: raise it again only "
            "with \"changed\", what changed in its evidence since then"
            % ("dismissed" if prev["state"] == "dismissed" else
               "marked wrong", prev["key"], (prev["at"] or "?")[:10],
               ' ("%s")' % preview(prev["text"], 200) if prev["text"]
               else "")]


def _dismissed(conn, project, key):
    for d in dismissed_keys(conn, project):
        if d["key"] == key:
            return d
    return None


def _dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


@db.atomic
def add_insight(conn, project, run, insight, by=ANALYST):
    """Store ``insight`` (already through :func:`clean_insight` and
    :func:`verify`: what the check passed) in the running ``run``. Text,
    receipts, trend and actions are masked (the analyst's). ``rank``
    None: the next free one. At most :data:`MAX_INSIGHTS`; a key or rank
    the run has already: refused. Returns the stored insight."""
    _by(by, "add")
    r = get_run(conn, project, run)
    _own_run(by, r)
    _require_running(r)
    f = clean_insight(insight)
    again = raised_again(conn, project, f)
    if again:
        raise ValueError(again[0])
    after = _dismissed(conn, project, f["key"]) if f["changed"] else None
    taken = {row[0]: row[1] for row in conn.execute(
        "SELECT rank, key FROM insights WHERE run = ?", (r["id"],))}
    if len(taken) >= MAX_INSIGHTS:
        raise ValueError("run #%d already has %d insights, the most a run "
                         "writes" % (r["id"], MAX_INSIGHTS))
    if f["key"] in taken.values():
        raise ValueError("run #%d already has an insight with key %r"
                         % (r["id"], f["key"]))
    rank = f["rank"] or min(set(range(1, MAX_INSIGHTS + 1)) - set(taken))
    if rank in taken:
        raise ValueError("run #%d already has an insight at rank %d (%s)"
                         % (r["id"], rank, taken[rank]))
    f = text_mask.prepare(conn, text_mask.AGENT, f)
    cur = conn.execute(
        "INSERT INTO insights (run, project, key, rank, headline, facts,"
        " why, change, trend, actions, receipts, created) VALUES"
        " (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (r["id"], project, f["key"], rank, f["headline"], f["facts"],
         f["why"], f["change"],
         None if f["trend"] is None else _dump(f["trend"]),
         _dump(f["actions"]), _dump(f["receipts"]), db.now()))
    extra = {"insight": cur.lastrowid, "key": f["key"], "rank": rank,
             "headline": preview(f["headline"])}
    if f["changed"]:
        extra["changed"] = f["changed"]
        if after is not None:
            extra["after"] = {k: after[k] for k in ("insight", "run",
                                                    "state", "at")}
    _log_run(conn, project, "add", r, by, extra)
    return get_insight(conn, project, cur.lastrowid)


@db.atomic
def refuse_insight(conn, project, run, key, problems, by=ANALYST):
    """The check refused the insight ``key`` of ``run`` with ``problems``
    (a list of plain reasons). The first refusal of a key is returned to
    the analyst to fix; the second drops it (the run's ``dropped`` + 1).
    Returns ``{"refusals": N, "dropped": bool}``."""
    _by(by, "add")
    r = get_run(conn, project, run)
    _own_run(by, r)
    _require_running(r)
    key = str(key or "")[:KEY_MAX]
    problems = [preview(p, 300) for p in (problems or [])][:20]
    n = conn.execute(
        "SELECT COUNT(*) FROM events WHERE project = ? AND kind ="
        " 'insight_run' AND json_extract(data, '$.action') = 'refused' AND"
        " json_extract(data, '$.run') = ? AND json_extract(data, '$.key') ="
        " ?", (project, r["id"], key)).fetchone()[0] + 1
    _log_run(conn, project, "refused", r, by, {"key": key, "refusal": n,
                                               "problems": problems})
    dropped = n >= 2
    if dropped:
        conn.execute("UPDATE insight_runs SET dropped = dropped + 1 WHERE"
                     " id = ?", (r["id"],))
        _log_run(conn, project, "dropped", get_run(conn, project, r["id"]),
                 by, {"key": key})
    return {"refusals": n, "dropped": dropped}


# ---------------------------------------------------------------- reading

def _provenance(receipts):
    counts = {}
    for r in receipts:
        counts[r.get("type")] = counts.get(r.get("type"), 0) + 1
    return [{"type": t, "kind": RECEIPT_TYPES[t], "n": counts[t]}
            for t in RECEIPT_TYPES if t in counts]


def _reaction(row):
    return {"id": row["id"], "kind": row["kind"], "text": row["text"],
            "action": row["action"], "ref": row["ref"],
            "by": row["author"], "at": row["at"]}


def fold(reactions):
    """``(state, folded, acted)`` from an insight's reactions, oldest
    first: ``dismissed`` and ``wrong`` fold it (``folded`` is that
    reaction), ``undo`` unfolds it, ``acted`` adds to ``acted``."""
    state, folded, acted = "open", None, []
    for x in reactions:
        if x["kind"] in ("dismissed", "wrong"):
            state, folded = x["kind"], x
        elif x["kind"] == "undo":
            state, folded = "open", None
        elif x["kind"] == "acted":
            acted.append(x)
    return state, folded, acted


def _followup(conn, project, kind, ref, action=None):
    """What became of an action taken: the task's status now, whether the
    knowledge base entry or roadmap goal is still there, a project
    setting's value now against the one suggested."""
    if not ref:
        return None
    kind = kind or ""
    if kind == "file_task":
        t = db.get_task(conn, project, ref)
        return {"kind": "task", "slug": ref,
                "status": t["status"] if t else None}
    if kind == "convention":
        row = conn.execute("SELECT 1 FROM kb_entries WHERE project = ? AND"
                           " slug = ?", (project, ref)).fetchone()
        return {"kind": "kb", "slug": ref, "exists": row is not None}
    if kind == "goal":
        row = conn.execute("SELECT state FROM roadmap_items WHERE project ="
                           " ? AND id = ?", (project, ref)).fetchone()
        return {"kind": "goal", "id": int(ref),
                "state": row["state"] if row else None}
    out = {"kind": "setting", "name": ref}
    if ref in db.PROJECT_FIELDS:
        row = db.get_project(conn, project) or {}
        now = row.get(ref)
        if ref in db.BOOL_PROJECT_FIELDS and now is not None:
            now = bool(now)
        out["value"] = now
        if action and "value" in action:
            out["suggested"] = action["value"]
            out["set"] = now == action["value"]
    return out


def _insight(conn, row, reactions, history, changed=None, talk=None):
    d = dict(row)
    receipts = load_json(d["receipts"], [])
    actions = load_json(d["actions"], [])
    rs = [_reaction(x) for x in reactions]
    state, folded, acted = fold(rs)
    by_index = {a.get("index"): a for a in actions}
    return {
        "id": d["id"], "run": d["run"], "key": d["key"], "rank": d["rank"],
        "headline": d["headline"], "facts": d["facts"], "why": d["why"],
        "change": d["change"], "trend": load_json(d["trend"], None),
        "actions": actions, "receipts": receipts,
        "provenance": _provenance(receipts), "created": d["created"],
        "state": state, "folded": folded,
        "acted": [dict(a, followup=_followup(
            conn, d["project"], "file_task" if a["action"] is None else
            (by_index.get(a["action"]) or {}).get("kind"),
            a["ref"], by_index.get(a["action"]))) for a in acted],
        "reactions": rs, "history": history, "changed": changed,
        # The questions asked about it and the analyst's checked answers
        # (pmtool.insights_ask, insights-dialogue; docs/insights-store.md,
        # section 14): thread, ask {max, used, left, running}, earlier.
        "thread": (talk or {}).get("thread", []),
        "ask": (talk or {}).get("ask"),
        "earlier": (talk or {}).get("earlier", [])}


def _talk(conn, project, rows):
    import sqlite3
    from pmtool import insights_ask
    try:
        return insights_ask.read_shape(conn, project, rows)
    except sqlite3.OperationalError:
        # A database older than v19 (no insight_questions): no thread.
        return {r["id"]: None for r in rows}


def _changed_of(conn, project, ids):
    """``{insight id: {text, after}}`` for the insights sent with
    ``changed`` (raised again after a dismissal or a "wrong"), from their
    ``add`` events. ``after``: ``{insight, run, state, at}``, the earlier
    insight it was raised again after, or null."""
    out = {}
    if not ids:
        return out
    for (data,) in conn.execute(
            "SELECT data FROM events WHERE project = ? AND kind ="
            " 'insight_run' AND json_extract(data, '$.action') = 'add' AND"
            " json_extract(data, '$.changed') IS NOT NULL AND"
            " json_extract(data, '$.insight') IN (%s) ORDER BY id"
            % ",".join("?" * len(ids)), [project] + list(ids)):
        d = load_json(data, {})
        out[d.get("insight")] = {"text": d.get("changed"),
                                 "after": d.get("after")}
    return out


def _reactions_of(conn, ids):
    out = {i: [] for i in ids}
    if ids:
        for x in conn.execute(
                "SELECT * FROM insight_reactions WHERE insight IN (%s)"
                " ORDER BY id" % ",".join("?" * len(ids)), list(ids)):
            out[x["insight"]].append(x)
    return out


def _occurrences(conn, project, keys, before=None):
    """``{key: [{run, insight, at, rank, headline, state}]}``: the keys'
    insights in done runs (older than run ``before``), newest first."""
    out = {k: [] for k in keys}
    if not keys:
        return out
    q = ("SELECT i.id, i.run, i.key, i.rank, i.headline, r.ended FROM"
         " insights i JOIN insight_runs r ON r.id = i.run WHERE i.project ="
         " ? AND r.state = 'done' AND i.key IN (%s)" % ",".join(
             "?" * len(keys)))
    args = [project] + list(keys)
    if before is not None:
        q += " AND i.run < ?"
        args.append(before)
    rows = conn.execute(q + " ORDER BY i.run DESC", args).fetchall()
    rx = _reactions_of(conn, [r["id"] for r in rows])
    for r in rows:
        state = fold([_reaction(x) for x in rx[r["id"]]])[0]
        if len(out[r["key"]]) < HISTORY_MAX:
            out[r["key"]].append({"run": r["run"], "insight": r["id"],
                                  "at": r["ended"], "rank": r["rank"],
                                  "headline": r["headline"],
                                  "state": state})
    return out


def _insights_of(conn, project, run):
    rows = conn.execute("SELECT * FROM insights WHERE run = ? ORDER BY"
                        " rank", (run,)).fetchall()
    rx = _reactions_of(conn, [r["id"] for r in rows])
    hist = _occurrences(conn, project, [r["key"] for r in rows], before=run)
    ch = _changed_of(conn, project, [r["id"] for r in rows])
    talk = _talk(conn, project, rows)
    return [_insight(conn, r, rx[r["id"]], hist[r["key"]], ch.get(r["id"]),
                     talk[r["id"]]) for r in rows]


def get_insight(conn, project, iid):
    """One insight, folded (as in :func:`show`), or KeyError."""
    iid = check_id("insight id", iid)
    row = conn.execute("SELECT * FROM insights WHERE id = ? AND project = ?",
                       (iid, project)).fetchone()
    if row is None:
        raise KeyError("no insight #%d in project %r" % (iid, project))
    hist = _occurrences(conn, project, [row["key"]], before=row["run"])
    return _insight(conn, row, _reactions_of(conn, [iid])[iid],
                    hist[row["key"]], _changed_of(conn, project, [iid]).get(
                        iid), _talk(conn, project, [row])[iid])


def _counts(items):
    return {"insights": len(items),
            "open": sum(1 for i in items if i["state"] == "open"),
            "dismissed": sum(1 for i in items if i["state"] == "dismissed"),
            "wrong": sum(1 for i in items if i["state"] == "wrong"),
            "acted": sum(1 for i in items if i["acted"])}


def show(conn, project, run=None):
    """The page's payload: ``{project, run, latest, insights, counts}``.
    ``run``: the run shown (``run`` given: that one; else the newest
    ``done`` run, None when there is none); ``latest``: the newest run in
    any state (the page's band when it is running or failed)."""
    require_project(conn, project)
    with db.read_tx(conn):
        if run is not None:
            shown = get_run(conn, project, run)
        else:
            row = conn.execute("SELECT id FROM insight_runs WHERE project ="
                               " ? AND state = 'done' ORDER BY id DESC"
                               " LIMIT 1", (project,)).fetchone()
            shown = get_run(conn, project, row[0]) if row else None
        newest = list_runs(conn, project, limit=1)
        items = _insights_of(conn, project, shown["id"]) if shown else []
    return {"project": project, "run": shown,
            "latest": newest[0] if newest else None,
            "insights": items, "counts": _counts(items)}


def current(conn, project):
    """:func:`show` of the newest done run."""
    return show(conn, project)


def history(conn, project, key):
    """Every insight with ``key`` in a done run, newest first, folded:
    ``{project, key, insights: [{run, insight, at, rank, headline,
    state}]}``."""
    require_project(conn, project)
    if not isinstance(key, str) or not KEY_RE.match(key):
        raise ValueError("invalid insight key %r" % (key,))
    with db.read_tx(conn):
        occ = _occurrences(conn, project, [key])[key]
    return {"project": project, "key": key, "insights": occ}


def dismissed_keys(conn, project):
    """The keys whose newest insight (in a done run) the user dismissed or
    marked wrong, for the next run's prompt: ``[{key, state, text, at,
    insight, run}]``, newest first."""
    require_project(conn, project)
    rows = conn.execute(
        "SELECT i.id, i.key, i.run FROM insights i JOIN insight_runs r ON"
        " r.id = i.run WHERE i.project = ? AND r.state = 'done' AND i.run ="
        " (SELECT MAX(j.run) FROM insights j JOIN insight_runs s ON s.id ="
        " j.run WHERE j.project = i.project AND j.key = i.key AND s.state ="
        " 'done') ORDER BY i.run DESC, i.rank", (project,)).fetchall()
    rx = _reactions_of(conn, [r["id"] for r in rows])
    out = []
    for r in rows:
        state, folded, _ = fold([_reaction(x) for x in rx[r["id"]]])
        if folded:
            out.append({"key": r["key"], "state": state,
                        "text": folded["text"], "at": folded["at"],
                        "insight": r["id"], "run": r["run"]})
    return out


# ---------------------------------------------------------------- reactions

def _clean_ref(conn, project, kind, ref):
    if kind == "file_task":
        slug = db._clean_slug(ref or "")
        if db.get_task(conn, project, slug) is None:
            raise KeyError("no task %r in project %r" % (slug, project))
        return slug
    if kind == "convention":
        slug = db.slugify(ref or "")
        if not slug or conn.execute(
                "SELECT 1 FROM kb_entries WHERE project = ? AND slug = ?",
                (project, slug)).fetchone() is None:
            raise KeyError("no knowledge base entry %r in project %r"
                           % (ref, project))
        return slug
    if kind == "goal":
        n = check_id("roadmap item id", str(ref or "").lstrip("#"))
        if conn.execute("SELECT 1 FROM roadmap_items WHERE project = ? AND"
                        " id = ?", (project, n)).fetchone() is None:
            raise KeyError("no roadmap item #%d in project %r" % (n, project))
        return str(n)
    if ref in (None, ""):
        return None
    return text_mask.check_identifier("ref", clean_name("ref", ref, 100))


@db.atomic
def add_reaction(conn, project, insight, kind, text="", action=None,
                 ref=None, by=YOU, writer=None):
    """The user's reaction to insight ``insight`` (an id), of a done run:

    * ``dismissed`` (``text``: why, optional) or ``wrong`` (``text``:
      what is wrong, required): folds an open insight; ``ref`` optional
      (``wrong``: the knowledge base entry the correction went to);
    * ``undo``: unfolds a dismissed or wrong one;
    * ``acted``: action number ``action`` (its ``index``) was taken on an
      open insight; ``ref`` is what it made (``file_task``: the task's
      slug, ``convention``: the entry's slug, ``goal``: the roadmap item
      id, ``setting``: the setting's name, optional). ``action`` None: a
      task filed from it that is none of its actions (``ref``: the task's
      slug). The same action and ref twice: refused.

    ``text`` is stored as typed for the user (``writer``), masked for an
    agent. Returns the insight, folded."""
    if kind not in REACTIONS:
        raise ValueError("reaction must be one of %s" % ", ".join(REACTIONS))
    _by(by, "act" if kind == "acted" else "react")
    ins = get_insight(conn, project, insight)
    run = get_run(conn, project, ins["run"])
    if run["state"] != "done":
        raise ValueError("insight #%d is from run #%d, which is %s: only "
                         "the insights of a finished run can be reacted to"
                         % (ins["id"], run["id"], run["state"]))
    text = _str("text", text, TEXT_MAX)
    if kind == "wrong" and not text:
        raise ValueError("say what is wrong with it")
    if kind in ("dismissed", "wrong", "acted") and ins["state"] != "open":
        raise ValueError("insight #%d is %s: undo that first" % (
            ins["id"], "dismissed" if ins["state"] == "dismissed"
            else "marked wrong"))
    if kind == "undo":
        if ins["state"] == "open":
            raise ValueError("insight #%d is neither dismissed nor marked "
                             "wrong: nothing to undo" % ins["id"])
        text, action, ref = "", None, None
    if kind == "acted":
        if action is None:
            # A task filed from the insight that isn't one of its actions
            # (pm task add --insight-run on an insight offering none).
            made = "file_task"
        elif isinstance(action, bool) or not isinstance(action, int) or \
                not 0 <= action < len(ins["actions"]):
            raise ValueError("insight #%d has %d action(s): action must be"
                             " 0 to %d (its 0-based index)" % (
                                 ins["id"], len(ins["actions"]),
                                 len(ins["actions"]) - 1))
        else:
            made = ins["actions"][action]["kind"]
        ref = _clean_ref(conn, project, made, ref)
        if any(a["action"] == action and a["ref"] == ref
               for a in ins["acted"]):
            raise ValueError("that action is already recorded for insight "
                             "#%d" % ins["id"])
    else:
        action = None
        if kind != "undo":
            ref = None if ref in (None, "") else db.slugify(ref) or None
    text = text_mask.prepare(conn, (writer or text_mask.USER) if by == YOU
                             else text_mask.AGENT, text)
    cur = conn.execute(
        "INSERT INTO insight_reactions (insight, project, kind, text,"
        " action, ref, author, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (ins["id"], project, kind, text, action, ref, by, db.now()))
    db._log(conn, project, "insight_reaction", None, {
        "reaction": cur.lastrowid, "insight": ins["id"], "run": ins["run"],
        "key": ins["key"], "headline": preview(ins["headline"]),
        "kind": kind, "action": action, "ref": ref, "by": by,
        "made": made if kind == "acted" else None,
        "preview": preview(text) if text else ""})
    return get_insight(conn, project, ins["id"])
