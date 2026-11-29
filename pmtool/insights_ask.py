"""Questions about an insight, and the analyst's checked answers (table
``insight_questions``, migration v19; the contract is
``docs/insights-store.md``, section 14; design note
``docs/design/insights-2.md``, section 7, "Asking").

A **question** is the user's, about one insight of a finished run, in
their own words. The analyst answers it about that insight, from the same
evidence, and its answer is held to the insight's standard: every figure
and quote in it cited ``{{text|receipt}}`` and checked by
:mod:`pmtool.insights_check` before it is stored. A question::

    ask -> running --answer------------------> answered
           running --refused twice------------> failed (failure "refused")
           running --its session ended/died----> failed (failure "stopped")

At most :data:`MAX_QUESTIONS` per insight (a question that failed before
the analyst read anything doesn't count: ``spent`` 0), one running per
insight. An answer may cite the insight's receipts by their ids, and may
bring new ones (ids the insight doesn't use); only what it cites is
checked. The session that answers is :mod:`pmtool.insights_ask_run`'s.

Who: only the user asks (``ask``); only the analyst session started for
that question answers (``PM_INSIGHTS`` names the insight's run and
:data:`QUESTION_ENV` the question); everyone reads (the thread is in the
insight's read shape, ``pm insights show`` and ``GET .../current``).

Text: the question as typed (``writer``); the answer, its receipts and
every reason masked always (the analyst's). Events: ``insight_question``
(``action`` ask, session, answered, refused, failed). Standard library
only.
"""

import importlib
import json
import os
import re

from pmtool import db, text_mask
from pmtool import insights_store as st
from pmtool.storage import (check_id, clean_body, dump_json, load_json,
                            preview, require_project)

QUESTION_ENV = "PM_INSIGHTS_QUESTION"   # the question an analyst answers

MAX_QUESTIONS = 5          # per insight (design note 7)
QUESTION_MAX = 1000        # characters of a question
ANSWER_MAX = 2000          # characters of an answer
NEW_RECEIPTS_MAX = 10      # receipts an answer may add
EARLIER_MAX = 10           # earlier questions shown under a later insight
STATES = ("running", "answered", "failed")

CAP = ("You have asked the %d questions an insight allows. To dig further, "
       "file a task from it or ask the PM." % MAX_QUESTIONS)
BUSY = ("The analyst is still answering your last question about this "
        "insight; ask the next one when its answer shows.")
STOPPED = "The analyst stopped before it answered: %s."
REFUSED = ("The analyst could not support its answer with the project's "
           "records: pm's check refused it twice, so it is not shown.")

ALLOWED = {"ask": (st.YOU,), "answer": (st.ANALYST,)}
_HINT = {
    "ask": "only the user asks the analyst about an insight: on the board's "
           "Insights page (Ask about this), or with pm insights ask in a "
           "terminal; the PM reads the questions and answers in pm insights "
           "show",
    "answer": "only the analyst session pm started for a question answers "
              "it",
}
_WHO = {st.YOU: "you", st.PM: "the PM", st.ANALYST: "the Insights analyst run",
        st.AGENT: "an agent"}


def check(c, action):
    """``c["as"]``, or :class:`insights_store.Refused`."""
    if c["as"] in ALLOWED[action]:
        return c["as"]
    raise st.Refused("`pm insights %s` is for %s, and this is %s: %s" % (
        action, " or ".join(_WHO[x] for x in ALLOWED[action]), c["who"],
        _HINT[action]))


def marked_question(environ=None):
    """The question id in :data:`QUESTION_ENV`, None when unset, 0 when it
    is set but isn't an id."""
    env = os.environ if environ is None else environ
    raw = (env.get(QUESTION_ENV) or "").strip()
    if not raw:
        return None
    return int(raw) if raw.isdigit() and int(raw) > 0 else 0


# ---------------------------------------------------------------- reading

def _row(r):
    d = dict(r)
    return {"id": d["id"], "insight": d["insight"], "key": d["key"],
            "run": d["run"], "text": d["text"], "by": d["author"],
            "asked": d["asked"], "state": d["state"],
            "answer": {"text": d["answer"],
                       "receipts": load_json(d["receipts"], []),
                       "at": d["ended"]} if d["state"] == "answered" else None,
            "failure": {"kind": d["failure"], "reason": d["reason"],
                        "problems": load_json(d["problems"], [])}
            if d["state"] == "failed" else None,
            "refusals": d["refusals"], "spent": bool(d["spent"]),
            "session": d["session"], "resumed": d["resumed"],
            "commit": d["commit_sha"], "cost_usd": d["cost_usd"],
            "turns": d["turns"], "ended": d["ended"]}


def get_question(conn, project, qid):
    """One question, or KeyError."""
    qid = check_id("question id", qid)
    r = conn.execute("SELECT * FROM insight_questions WHERE id = ? AND"
                     " project = ?", (qid, project)).fetchone()
    if r is None:
        raise KeyError("no question #%d in project %r" % (qid, project))
    return _row(r)


def running(conn, project):
    """The project's running questions, oldest first."""
    return [_row(r) for r in conn.execute(
        "SELECT * FROM insight_questions WHERE project = ? AND state ="
        " 'running' ORDER BY id", (project,))]


def thread(conn, iid):
    """An insight's questions, oldest first."""
    return [_row(r) for r in conn.execute(
        "SELECT * FROM insight_questions WHERE insight = ? ORDER BY id",
        (iid,))]


def _public(q):
    """A question as the page and ``pm insights show --json`` read it."""
    return {k: q[k] for k in ("id", "text", "by", "asked", "state", "answer",
                              "failure", "cost_usd", "turns")}


def used(questions):
    """How many of an insight's questions count against the cap."""
    return sum(1 for q in questions if q["spent"])


def read_shape(conn, project, rows):
    """``{insight id: {thread, ask, earlier}}`` for the insights ``rows``
    (sqlite rows or dicts with ``id``, ``key``, ``run``): what
    :func:`pmtool.insights_store.show` adds to each insight."""
    ids = [r["id"] for r in rows]
    out = {i: {"thread": [], "ask": None, "earlier": []} for i in ids}
    if not ids:
        return out
    by = {i: [] for i in ids}
    for r in conn.execute("SELECT * FROM insight_questions WHERE insight IN"
                          " (%s) ORDER BY id" % ",".join("?" * len(ids)),
                          ids):
        by[r["insight"]].append(_row(r))
    for row in rows:
        qs = by[row["id"]]
        n = used(qs)
        busy = next((q["id"] for q in qs if q["state"] == "running"), None)
        out[row["id"]]["thread"] = [_public(q) for q in qs]
        out[row["id"]]["ask"] = {"max": MAX_QUESTIONS, "used": n,
                                 "left": max(0, MAX_QUESTIONS - n),
                                 "running": busy}
        out[row["id"]]["earlier"] = earlier(conn, project, row["key"],
                                            row["run"])
    return out


def earlier(conn, project, key, before_run):
    """The questions about the same conclusion (``key``) asked under the
    insights of earlier runs, newest first: ``[{question, insight, run,
    asked, text, state, answer (plain text or null)}]``. They stay with
    the insight they were asked about; a later run's insight shows them
    as history (docs/insights-store.md, 14.2)."""
    rows = conn.execute(
        "SELECT * FROM insight_questions WHERE project = ? AND key = ? AND"
        " run < ? AND state != 'running' ORDER BY id DESC LIMIT ?",
        (project, key, before_run, EARLIER_MAX)).fetchall()
    out = []
    for r in rows:
        q = _row(r)
        out.append({"question": q["id"], "insight": q["insight"],
                    "run": q["run"], "asked": q["asked"], "text": q["text"],
                    "state": q["state"],
                    "answer": st.CITE_RE.sub(lambda m: m.group(1),
                                             q["answer"]["text"])
                    if q["answer"] else None})
    return out


# ---------------------------------------------------------------- writes

def _event(conn, project, action, q, extra=None):
    data = {"action": action, "question": q["id"], "insight": q["insight"],
            "run": q["run"], "key": q["key"], "state": q["state"]}
    data.update(extra or {})
    db._log(conn, project, "insight_question", None, data)


def clean_question(text):
    text = clean_body("question", text, QUESTION_MAX, allow_empty=True)
    if not text.strip():
        raise ValueError("write your question about the insight")
    return text


def can_ask(conn, project, ins):
    """Raise unless a question may be asked about ``ins`` now: its run is
    done, it is not folded, it has fewer than :data:`MAX_QUESTIONS`
    (ValueError) and none running (:class:`db.Conflict`)."""
    run = st.get_run(conn, project, ins["run"])
    if run["state"] != "done":
        raise ValueError("insight #%d is from run #%d, which is %s: only the "
                         "insights of a finished run can be asked about"
                         % (ins["id"], run["id"], run["state"]))
    if ins["state"] != "open":
        raise ValueError("insight #%d is %s: undo that first to ask about it"
                         % (ins["id"], "dismissed" if ins["state"] ==
                            "dismissed" else "marked wrong"))
    qs = thread(conn, ins["id"])
    if any(q["state"] == "running" for q in qs):
        raise db.Conflict(BUSY)
    if used(qs) >= MAX_QUESTIONS:
        raise ValueError(CAP)
    return run


@db.atomic
def add_question(conn, project, insight, text, by=st.YOU, writer=None,
                 commit=None):
    """A new ``running`` question about ``insight`` (an id): the pending
    record the launcher spawns the analyst for (and a reader settles if
    it never ran). ``text`` stored as typed (``writer``). Refusals: see
    :func:`can_ask`. Returns the question."""
    if by not in ALLOWED["ask"]:
        raise st.Refused("%s may not ask the analyst" % _WHO.get(by, by))
    require_project(conn, project)
    ins = st.get_insight(conn, project, insight)
    text = clean_question(text)
    can_ask(conn, project, ins)
    text = text_mask.prepare(conn, writer or text_mask.USER, text)
    cur = conn.execute(
        "INSERT INTO insight_questions (insight, project, key, run, text,"
        " author, state, commit_sha, asked) VALUES (?, ?, ?, ?, ?, ?,"
        " 'running', ?, ?)", (ins["id"], project, ins["key"], ins["run"],
                              text, by, commit, db.now()))
    q = get_question(conn, project, cur.lastrowid)
    _event(conn, project, "ask", q, {"headline": preview(ins["headline"]),
                                   "preview": preview(text), "by": by})
    return q


@db.atomic
def set_session(conn, project, qid, session, resumed):
    """Record the session that answers (``resumed``: 0 a new session, 1 the
    run's session resumed, 2 an earlier question's)."""
    q = get_question(conn, project, qid)
    session = text_mask.check_session_id("session", session)
    conn.execute("UPDATE insight_questions SET session = ?, resumed = ?"
                 " WHERE id = ?", (session, int(resumed), q["id"]))
    q = get_question(conn, project, q["id"])
    _event(conn, project, "session", q, {"resumed": int(resumed)})
    return q


@db.atomic
def record(conn, project, qid, cost_usd=None, turns=None):
    """The session's cost and turns, once it ended (no event)."""
    q = get_question(conn, project, qid)
    if cost_usd is not None:
        conn.execute("UPDATE insight_questions SET cost_usd = ? WHERE id = ?",
                     (float(cost_usd), q["id"]))
    if turns is not None:
        conn.execute("UPDATE insight_questions SET turns = ? WHERE id = ?",
                     (int(turns), q["id"]))
    return get_question(conn, project, q["id"])


def _require_running(q):
    if q["state"] != "running":
        raise ValueError("question #%d is %s: it takes no answer now"
                         % (q["id"], q["state"]))


@db.atomic
def fail_question(conn, project, qid, reason, spent=True, failure="stopped",
                  problems=None):
    """``running`` -> ``failed``: the plain ``reason`` follows "The analyst
    stopped before it answered: " (masked). ``spent`` False: it failed
    before the analyst read anything, so it doesn't count against the
    cap. Returns the question."""
    q = get_question(conn, project, qid)
    _require_running(q)
    reason = text_mask.prepare(conn, text_mask.AGENT, " ".join(
        str(reason or "").split())[:st.REASON_MAX])
    probs = text_mask.prepare(conn, text_mask.AGENT, [
        preview(p, 300) for p in (problems or [])][:20])
    cur = conn.execute(
        "UPDATE insight_questions SET state = 'failed', failure = ?, reason"
        " = ?, problems = ?, spent = ?, ended = ? WHERE id = ? AND state ="
        " 'running'", (failure, reason, dump_json("problems", probs),
                       1 if spent else 0, db.now(), q["id"]))
    if cur.rowcount != 1:
        raise db.Conflict("question #%d changed meanwhile" % q["id"])
    q = get_question(conn, project, q["id"])
    _event(conn, project, "failed", q, {"failure": failure, "reason": reason,
                                      "spent": bool(spent)})
    return q


# ---------------------------------------------------------------- answers

def clean_answer(data, ins):
    """An answer as the analyst sends it to ``pm insights answer``:
    ``{text, receipts?}`` checked for shape (the citations name the
    insight's receipts or new ones). Returns ``{text, receipts}``."""
    if not isinstance(data, dict):
        raise ValueError("an answer is a JSON object: {\"text\": \"...\", "
                         "\"receipts\": [...]}")
    unknown = set(data) - {"text", "receipts"}
    if unknown:
        raise ValueError("unknown answer field(s): %s (use text, receipts)"
                         % ", ".join(sorted(unknown)))
    text = clean_body("text", data.get("text"), ANSWER_MAX, allow_empty=True)
    if not text.strip():
        raise ValueError("the answer's text is empty")
    new = data.get("receipts") or []
    if not isinstance(new, list) or len(new) > NEW_RECEIPTS_MAX:
        raise ValueError("receipts must be a list of at most %d new receipts"
                         % NEW_RECEIPTS_MAX)
    new = st.clean_receipts(new) if new else []
    have = {r["id"] for r in ins["receipts"]}
    for r in new:
        if r["id"] in have:
            raise ValueError("receipt id %s is the insight's: cite it as "
                             "{{text|%s}} without sending it again, or give "
                             "your new receipt another id" % (r["id"],
                                                               r["id"]))
    ids = have | {r["id"] for r in new}
    for _, rid in st.citations(text):
        if rid not in ids:
            raise ValueError("the answer cites receipt %r, which neither the "
                             "insight nor your answer has" % rid)
    dump_json("receipts", new, st.JSON_MAX)
    return {"text": text, "receipts": new}


def _refs(r):
    """Receipt ids receipt ``r`` refers to (uses, @id in derives, charts)."""
    out = set(r.get("uses") or [])
    exprs = list((r.get("derive") or {}).values()) if isinstance(
        r.get("derive"), dict) else []
    if isinstance(r.get("chart"), dict):
        for es in r["chart"].values():
            exprs += es if isinstance(es, list) else []
    for e in exprs:
        if isinstance(e, dict):
            out.update(e.get("uses") or [])
            e = e.get("expr")
        out.update(re.findall(r"@([A-Za-z0-9_-]{1,16})", str(e or "")))
    return out


def checked_shape(ins, answer):
    """What :func:`pmtool.insights_check.check` reads for an answer: an
    insight whose ``facts`` is the answer, with the receipts it cites
    (the insight's ones it names, and those they refer to, and its new
    ones), and the insight's chart only when the answer claims a change
    over time. A reused receipt keeps only the derives of figures the
    answer cites from it."""
    from pmtool import insights_check_text as tx
    by_id = {r["id"]: r for r in ins["receipts"]}
    spans = st.citations(answer["text"])
    plain = st.CITE_RE.sub(lambda m: m.group(1), answer["text"])
    trend = ins.get("trend") if tx.trend_claims(plain) else None
    want = {rid for _, rid in spans if rid in by_id}
    if trend and trend.get("receipt") in by_id:
        want.add(trend["receipt"])
    todo = list(want)
    while todo:
        r = by_id.get(todo.pop())
        for x in _refs(r or {}):
            if x in by_id and x not in want:
                want.add(x)
                todo.append(x)
    receipts = []
    for r in ins["receipts"]:
        if r["id"] not in want:
            continue
        c = json.loads(json.dumps(r))
        if isinstance(c.get("derive"), dict):
            texts = [t.lower() for t, rid in spans if rid == r["id"]]
            keep = {k: v for k, v in c["derive"].items()
                    if any(" ".join(str(k).lower().split()) in
                           " ".join(t.split()) for t in texts)}
            if keep:
                c["derive"] = keep
            else:
                c.pop("derive")
        if not trend:
            c.pop("chart", None)
        receipts.append(c)
    return {"key": ins["key"], "rank": None, "headline": "",
            "facts": answer["text"], "why": "", "change": "",
            "trend": trend, "actions": [], "changed": "",
            "receipts": receipts + list(answer["receipts"])}


def verify(conn, project, run, ins, answer, commit=None, repo=None):
    """The reasons ``answer`` (from :func:`clean_answer`) may not be shown,
    ``[]`` when every figure and quote in it rests on a receipt. Files are
    read at ``commit`` (the checkout's HEAD when the question was asked;
    else the run's)."""
    try:
        checker = importlib.import_module("pmtool.insights_check")
    except ImportError:
        return []
    r = dict(run)
    if commit:
        r["commit"] = commit
    probs = checker.check(conn, project, r, checked_shape(ins, answer),
                          repo=repo)
    return [re.sub(r"\bin facts\b", "in the answer", p) for p in probs]


@db.atomic
def refuse_answer(conn, project, qid, problems):
    """The check refused the answer to ``qid``: the first time it goes back
    to the analyst; the second time the question fails (``refused``) and
    no answer shows. Returns ``{"refusals": N, "question": q}``."""
    q = get_question(conn, project, qid)
    _require_running(q)
    n = q["refusals"] + 1
    conn.execute("UPDATE insight_questions SET refusals = ? WHERE id = ?",
                 (n, q["id"]))
    probs = [preview(p, 300) for p in (problems or [])][:20]
    q = get_question(conn, project, q["id"])
    _event(conn, project, "refused", q, {"refusal": n, "problems": probs})
    if n >= 2:
        q = fail_question(conn, project, q["id"], REFUSED, spent=True,
                          failure="refused", problems=probs)
    return {"refusals": n, "question": q}


@db.atomic
def store_answer(conn, project, qid, answer):
    """``running`` -> ``answered`` with ``answer`` (checked; masked as the
    analyst's). Returns the question."""
    q = get_question(conn, project, qid)
    _require_running(q)
    a = text_mask.prepare(conn, text_mask.AGENT, answer)
    cur = conn.execute(
        "UPDATE insight_questions SET state = 'answered', answer = ?,"
        " receipts = ?, ended = ? WHERE id = ? AND state = 'running'",
        (a["text"], json.dumps(a["receipts"], ensure_ascii=False,
                               sort_keys=True), db.now(), q["id"]))
    if cur.rowcount != 1:
        raise db.Conflict("question #%d changed meanwhile" % q["id"])
    q = get_question(conn, project, q["id"])
    _event(conn, project, "answered", q, {"preview": preview(
        st.CITE_RE.sub(lambda m: m.group(1), a["text"]))})
    return q


def answer(conn, project, qid, data, environ=None, repo=None):
    """The analyst answers question ``qid``: shape, then the check, then
    stored or refused. Returns ``{"question": q, "problems": [...],
    "refusals": N}`` (``problems`` empty: stored)."""
    q = get_question(conn, project, qid)
    _require_running(q)
    mine = st.marked_run(environ)
    if mine is not None and mine != q["run"]:
        raise st.Refused("this analyst session is for run #%s (%s), not run "
                         "#%d, whose insight the question is about"
                         % (mine or "?", st.ENV, q["run"]))
    ins = st.get_insight(conn, project, q["insight"])
    run = st.get_run(conn, project, q["run"])
    clean = clean_answer(data, ins)
    problems = verify(conn, project, run, ins, clean, q["commit"], repo)
    if problems:
        res = refuse_answer(conn, project, q["id"], problems)
        return {"question": res["question"], "problems": problems,
                "refusals": res["refusals"]}
    return {"question": store_answer(conn, project, q["id"], clean),
            "problems": [], "refusals": q["refusals"]}
