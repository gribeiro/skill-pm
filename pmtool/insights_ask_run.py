"""The analyst session that answers a question about an insight
(:mod:`pmtool.insights_ask`; docs/insights-store.md, section 14).

Started like the analyst run (:mod:`pmtool.insights_run`: a headless
``claude -p`` under the wrapper, exit records, a launch claim, a state
file, a transcript), with ``PM_AGENT=1 PM_INSIGHTS=<the insight's run>
PM_INSIGHTS_QUESTION=<question id>``: pm_gate gives it the analyst's
rights (the project's reads, Read, Glob, Grep) and ``pm insights answer``
for that question only. It can't file, change or approve anything, and
can't add to any run (the insight's run is done).

Which session answers (:func:`plan`), cheapest first for what it already
knows:

1. the session of the last question about this insight, resumed (small:
   it holds this insight and its thread);
2. the run's own session, resumed, only while it is warm (it ended under
   :data:`WARM_S` ago, so its long transcript is still in the prompt
   cache; a cold resume re-reads the whole run, about half a run's cost);
3. a new session given the insight, its receipts, the thread so far, the
   earlier questions about the same conclusion, the corrections page and
   the question, in one fence nothing inside can close.

A resume that dies before its first event (the session is gone) is
started again once as a new session. Every other end is settled by the
next reader (:func:`reconcile`: ``GET /api/insights/<project>/current``,
``pm insights show``, the next question): the question fails with a
reason from :data:`REASONS`, shown as "The analyst stopped before it
answered: {reason}." Standard library only.
"""

import contextlib
import json
import os
import sys
import threading
import time
import uuid

from pmtool import assistant, db, gitlinks, launch_claim, prefs, state_file
from pmtool import insights_ask as qa
from pmtool import insights_run as ir
from pmtool import insights_store as st
from pmtool import squad_runtime as sr
from pmtool import worker_runtime as wr

PROMPT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "templates", "insights_ask_prompt.md")

TURNS_KEY = "insights.ask_max_turns"
BUDGET_KEY = "insights.ask_budget_usd"
DEFAULT_MAX_TURNS = 12
DEFAULT_BUDGET_USD = 0.5
WARM_S = 300        # the prompt cache's default lifetime
GRACE_S = 60        # a question with no process recorded this long after
STATE_KEEP = 100    # questions remembered in the state file

REASONS = {
    "missing": "it runs through Claude Code's claude command for now, "
               "and claude wasn't found on the board server's PATH "
               "(install Claude Code or set PM_CLAUDE_BIN)",
    "start": "it could not be started: {detail}",
    "refused": "it was not started: {detail}",
    "never_ran": "it was started but its process never ran (the pm that "
                 "started it stopped first)",
    "startup": "it stopped as it started, before reading anything: {detail}",
    "crash": "it stopped with an error: {detail}",
    "turns": "it reached its limit of {max_turns} turns",
    "budget": "it reached its budget of ${budget}",
    "no_report": "it ended without sending an answer (pm insights answer)",
    "lost": "its process ended without answering (it may have been "
            "stopped, or the computer restarted)",
}
# Failures before the analyst read anything don't count against the cap.
UNSPENT = ("missing", "start", "refused", "never_ran", "startup")
MODES = {
    0: "This is a new session: everything you need about the insight is in "
       "the reference data below, and you may read more of the project.",
    1: "This session is the one in which you wrote this insight: you have "
       "read the project already. The question is about one of the insights"
       " you wrote; answer it now with pm insights answer, not pm insights "
       "add (your run is finished and takes no more insights).",
    2: "This session is the one in which you answered an earlier question "
       "about this insight. The user asked another one.",
}

_LOCK = threading.RLock()
_HELD = threading.local()


def settings(conn, project):
    """``{enabled, model, max_turns, budget_usd}``: the assistant's switch
    and model, and a question's caps (``insights.ask_max_turns``, default
    12; ``insights.ask_budget_usd``, default 0.5)."""
    a = assistant.settings(conn, project)
    p = prefs.get_prefs(conn, project)
    return {"enabled": a["enabled"], "model": a["model"],
            "max_turns": ir._number(p.get(TURNS_KEY), DEFAULT_MAX_TURNS,
                                    True),
            "budget_usd": float(ir._number(p.get(BUDGET_KEY),
                                           DEFAULT_BUDGET_USD))}


# ---------------------------------------------------------------- state

def _state_path(project):
    return os.path.join(ir._dir(), ir._base(project) + "-ask.json")


def read_state(project):
    """``{"questions": {"<id>": {session, pid, log, err, exit_file, ...}}}``."""
    s = state_file.read_json(_state_path(project))
    if not isinstance(s.get("questions"), dict):
        s["questions"] = {}
    return s


def _write_state(project, data):
    qs = data.get("questions") or {}
    if len(qs) > STATE_KEEP:
        for k in sorted(qs, key=int)[:-STATE_KEEP]:
            qs.pop(k, None)
    state_file.write_json(_state_path(project), data)


def launch_info(project, qid):
    return read_state(project)["questions"].get(str(qid))


@contextlib.contextmanager
def _state_lock(project):
    held = getattr(_HELD, "keys", None)
    if held is None:
        held = _HELD.keys = set()
    if project in held:
        yield
        return
    try:
        import fcntl
    except ImportError:  # pragma: no cover - not on macOS or Linux
        yield
        return
    os.makedirs(ir._dir(), exist_ok=True)
    with open(os.path.join(ir._dir(), ir._base(project) + "-ask.lock"),
              "a") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        held.add(project)
        try:
            yield
        finally:
            held.discard(project)
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def _put(project, qid, **fields):
    with _state_lock(project):
        s = read_state(project)
        rec = s["questions"].setdefault(str(qid), {})
        rec.update(fields)
        _write_state(project, s)
        return rec


# ---------------------------------------------------------------- session

def _started(rec):
    """Whether a launch record's session really began (its log has the
    session's first event): only such a session can be resumed."""
    if not rec or not rec.get("log") or not os.path.isdir(
            rec.get("cwd") or ""):
        return False
    return any(ev.get("type") == "system" and ev.get("subtype") == "init"
               for ev in sr._events(assistant._lines(rec["log"])))


def _warm(at, now):
    return bool(at) and now - ir._ts(at) < WARM_S


def plan(conn, project, ins, run, now=None):
    """``(session id or None, resumed)``: the session that answers the next
    question about ``ins`` (module docstring). ``resumed`` 0: a new
    session; 1: the run's; 2: an earlier question's."""
    now = time.time() if now is None else now
    busy = {q["session"] for q in qa.running(conn, project) if q["session"]}
    big = run.get("session")
    last_use = {}
    for q in conn.execute("SELECT session, ended FROM insight_questions"
                          " WHERE project = ? AND run = ? AND session IS NOT"
                          " NULL", (project, run["id"])):
        last_use[q[0]] = max(last_use.get(q[0]) or "", q[1] or "")
    for q in reversed(qa.thread(conn, ins["id"])):
        sid = q["session"]
        if q["state"] == "running" or not sid:
            continue
        if sid in busy or not _started(launch_info(project, q["id"])):
            continue
        if sid == big and not _warm(last_use.get(sid), now):
            break
        return sid, 2
    if big and big not in busy and _started(ir.launch_info(
            project, run["id"])) and _warm(max(run.get("ended") or "",
                                               last_use.get(big) or ""), now):
        return big, 1
    return None, 0


# ---------------------------------------------------------------- prompt

def _cut(text, n):
    return text if len(text) <= n else text[:n] + " [cut]"


def _json(v):
    return json.dumps(v, ensure_ascii=False, sort_keys=True)


def reference_data(conn, project, q, ins):
    """Everything pm hands the session as data (inside the one fence)."""
    from pmtool import insights_reactions
    out = ["# Insight #%d of run #%d (key %s), as the user sees it"
           % (ins["id"], ins["run"], ins["key"]), "",
           "headline: " + ins["headline"], "facts: " + ins["facts"]]
    if ins["why"]:
        out.append("why: " + ins["why"])
    if ins["change"]:
        out.append("change: " + ins["change"])
    if ins["trend"]:
        out.append("trend: " + _json(ins["trend"]))
    out += ["", "## Its receipts (cite them by id; pm resolves each one "
                "again when it checks your answer)"]
    out += [_json(r) for r in ins["receipts"]]
    out += ["", "## The questions so far about this insight, oldest first"]
    before = [x for x in qa.thread(conn, ins["id"]) if x["id"] < q["id"]]
    for x in before:
        out.append("[question #%d, the user, %s]" % (x["id"], x["asked"]))
        out.append("    " + x["text"].replace("\n", "\n    "))
        if x["answer"]:
            out.append("[your answer, %s]" % x["answer"]["at"])
            out.append("    " + x["answer"]["text"].replace("\n", "\n    "))
            for r in x["answer"]["receipts"]:
                out.append("    receipt: " + _json(r))
        elif x["failure"]:
            out.append("[no answer shown: %s]" % (
                x["failure"]["reason"] if x["failure"]["kind"] == "stopped"
                else "the check refused it twice"))
    if not before:
        out.append("(none: this is the first)")
    earlier = qa.earlier(conn, project, ins["key"], ins["run"])
    if earlier:
        out += ["", "## Questions about the same conclusion under earlier "
                    "runs' insights (newest first; their figures were "
                    "checked against those runs' evidence)"]
        for e in earlier:
            out.append("[run #%d, %s] %s" % (e["run"], e["asked"], e["text"]))
            if e["answer"]:
                out.append("    answer: " + _cut(e["answer"], 600))
    out += ["", "## What the user told the analyst (pm insights memory)", ""]
    out.append(insights_reactions.memory_text(conn, project).rstrip("\n"))
    out += ["", "## The question to answer now (question #%d, asked %s)"
            % (q["id"], q["asked"]), q["text"]]
    return "\n".join(out)


def render_prompt(conn, project, q, ins, cfg, resumed):
    """The session's prompt (a new session's, or the message a resumed one
    is given: the same text, with a different first paragraph)."""
    with open(PROMPT_FILE, encoding="utf-8") as f:
        template = f.read()
    data = reference_data(conn, project, q, ins)
    fence = ir._fence(data)
    text = (template.replace("{{PROJECT}}", project)
            .replace("{{QUESTION}}", str(q["id"]))
            .replace("{{INSIGHT}}", str(ins["id"]))
            .replace("{{RUN}}", str(ins["run"]))
            .replace("{{COMMIT}}", q["commit"] or "(none)")
            .replace("{{MAX_TURNS}}", str(cfg["max_turns"]))
            .replace("{{BUDGET}}", ir.budget_text(cfg["budget_usd"]))
            .replace("{{MAX_QUESTIONS}}", str(qa.MAX_QUESTIONS))
            .replace("{{FENCE_LEN}}", str(len(fence)))
            .replace("{{MODE}}", MODES[resumed]))
    head, _, tail = text.partition("{{DATA}}")
    return head.replace("{{FENCE}}", fence) + data + \
        tail.replace("{{FENCE}}", fence)


def build_argv(prompt, sid, cfg, project, resume):
    argv = assistant.build_argv(prompt, sid, {
        "model": cfg["model"], "max_turns": cfg["max_turns"],
        "budget_usd": cfg["budget_usd"]}, "insights-%s" % project,
        resume=resume)
    i = argv.index("--allowedTools")
    argv = argv[:i + 1] + ir.allowed_tools(project)
    for a in argv:
        if any(f in a for f in sr.FORBIDDEN_FLAGS):
            raise ValueError("refusing to pass %r to claude" % a)
    return argv


def _env(db_path, run_id, qid):
    env = ir._env(db_path, run_id)
    env[qa.QUESTION_ENV] = str(qid)
    return env


# ---------------------------------------------------------------- start

def _fail(conn, project, qid, key, **fmt):
    reason = REASONS[key].format(**fmt)
    try:
        q = qa.fail_question(conn, project, qid, reason,
                             spent=key not in UNSPENT)
    except (ValueError, db.Conflict):
        return None
    _put(project, qid, settled=True, failure=key)
    return q


def ask(conn, project, insight, text, by=st.YOU, writer=None, hint=None,
        db_path=None):
    """Ask the analyst ``text`` about insight ``insight`` (an id) and start
    the session that answers. Returns the question (``running``, or
    ``failed`` when it could not start). Raises :class:`insights_store.
    Refused` (not the user), ValueError (the assistant is off, an empty
    question, the cap, a folded insight), :class:`db.Conflict` (one is
    running about this insight), KeyError (unknown insight)."""
    from pmtool.storage import require_project
    if by != st.YOU:
        raise st.Refused("only the user asks the analyst about an insight")
    with _LOCK:
        require_project(conn, project)
        cfg = settings(conn, project)
        if not cfg["enabled"]:
            raise ValueError(ir.OFF)
        reconcile(conn, project)
        ins = st.get_insight(conn, project, insight)
        qa.clean_question(text)
        qa.can_ask(conn, project, ins)
        repo = gitlinks.repo_for(conn, project, hint)
        commit = ir.head_commit(repo)
        with launch_claim.held(conn, project, "insights-ask", str(ins["id"]),
                               _still_free(ins["id"])):
            q = qa.add_question(conn, project, ins["id"], text, by=by,
                                writer=writer, commit=commit)
            return _spawn(conn, project, q, cfg, repo, db_path)


def _still_free(iid):
    def check(conn):
        if any(q["state"] == "running" for q in qa.thread(conn, iid)):
            return qa.BUSY
        return None
    return check


def _paths(project, qid, sid):
    base = os.path.join(ir._dir(), "%s-q%s-%s" % (ir._base(project), qid,
                                                 sid))
    return base + ".jsonl", base + ".err", base + ".exit.json"


def _spawn(conn, project, q, cfg, repo, db_path, fresh=False):
    ins = st.get_insight(conn, project, q["insight"])
    run = st.get_run(conn, project, q["run"])
    sid, resumed = (None, 0) if fresh else plan(conn, project, ins, run)
    resume = sid is not None
    sid = sid or str(uuid.uuid4())
    log, err, exit_file = _paths(project, q["id"], uuid.uuid4().hex[:8])
    os.makedirs(ir._dir(), exist_ok=True)
    cwd = repo or ir._dir()
    _put(project, q["id"], session=sid, resumed=resumed, log=log, err=err,
         exit_file=exit_file, pid=None, t=time.time(), cwd=cwd,
         max_turns=cfg["max_turns"], budget_usd=cfg["budget_usd"],
         model=cfg["model"], retried=bool(fresh), recorded=False,
         settled=False, failure=None)
    try:
        qa.set_session(conn, project, q["id"], sid, resumed)
        prompt = render_prompt(conn, project, q, ins, cfg, resumed)
        argv = build_argv(prompt, sid, cfg, project, resume)
    except Exception as e:  # noqa: BLE001 - said under the question
        return _fail(conn, project, q["id"], "start", detail=str(e)) or q
    from pmtool import agent_guard
    try:
        exe = agent_guard.which(argv[0], agent_guard.CLAUDE_ENV)
    except agent_guard.Refused as e:
        return _fail(conn, project, q["id"], "refused", detail=str(e)) or q
    if exe is None:
        return _fail(conn, project, q["id"], "missing") or q
    wrap = [sys.executable, "-I", wr.WRAP, exit_file, "-", "--",
            exe] + argv[1:]
    try:
        pid = sr._spawn(wrap, cwd, log, err, _env(db_path, run["id"],
                                                  q["id"]))
    except Exception as e:  # noqa: BLE001 - said under the question
        return _fail(conn, project, q["id"], "start", detail=str(e)) or q
    _put(project, q["id"], pid=pid)
    return qa.get_question(conn, project, q["id"])


# ---------------------------------------------------------------- settle

def reconcile(conn, project, now=None, db_path=None):
    """Settle the project's questions from the reader's side (idempotent,
    across processes, under the state file's lock): a running question
    whose session ended without an answer fails with its reason; a resume
    whose session was gone starts once more as a new session; a question
    with no process after :data:`GRACE_S` fails; an ended session's cost
    and turns are recorded. Never raises for what it can't read."""
    try:
        with _LOCK, _state_lock(project):
            _settle(conn, project, now, db_path)
    except (KeyError, ValueError, db.Conflict, OSError):
        pass


def _settle(conn, project, now, db_path):
    for q in qa.running(conn, project):
        rec = launch_info(project, q["id"])
        if rec is None or not rec.get("pid"):
            began = (rec or {}).get("t") or ir._ts(q["asked"])
            if (time.time() if now is None else now) - began >= GRACE_S:
                _fail(conn, project, q["id"], "never_ran")
        elif not ir._alive(rec):
            _ended(conn, project, q, rec, db_path)
    s = read_state(project)
    for k, rec in sorted(s["questions"].items(), key=lambda kv: int(kv[0])):
        if rec.get("recorded") or not rec.get("pid") or ir._alive(rec):
            continue
        try:
            q = qa.get_question(conn, project, int(k))
        except KeyError:
            _put(project, k, recorded=True)
            continue
        if q["state"] == "running":
            continue
        tot = sr.session_totals(rec["log"]) if rec.get("log") else {}
        qa.record(conn, project, q["id"], cost_usd=tot.get("cost_usd"),
                  turns=tot.get("turns") or None)
        _put(project, k, recorded=True, settled=True)


def _ended(conn, project, q, rec, db_path):
    ex = assistant._exit_info(rec)
    code = ex.get("returncode")
    events = list(sr._events(assistant._lines(rec.get("log"))))
    summary = None
    for ev in events:
        if ev.get("type") == "result":
            summary = sr._result_summary(ev)
    stop = sr.stop_reason(summary)
    init = any(ev.get("type") == "system" and ev.get("subtype") == "init"
               for ev in events)
    detail = ir._detail(ex, rec)
    if stop == "max_turns":
        return _fail(conn, project, q["id"], "turns",
                     max_turns=rec.get("max_turns") or DEFAULT_MAX_TURNS)
    if stop == "budget":
        return _fail(conn, project, q["id"], "budget", budget=ir.budget_text(
            rec.get("budget_usd") or DEFAULT_BUDGET_USD))
    if summary is None:
        if not ex:
            return _fail(conn, project, q["id"], "lost")
        if not init:
            if rec.get("resumed") and not rec.get("retried"):
                # The session it resumed is gone: once more, a new one.
                _put(project, q["id"], recorded=True, settled=True,
                     failure="resume")
                cfg = settings(conn, project)
                repo = rec.get("cwd") if rec.get("cwd") != ir._dir() else None
                from pmtool import settle_starts
                settle_starts.note("insights_ask_again")
                return _spawn(conn, project, q, cfg, repo, db_path,
                              fresh=True)
            return _fail(conn, project, q["id"], "startup", detail=detail)
        return _fail(conn, project, q["id"], "crash", detail=detail)
    if stop is not None:
        return _fail(conn, project, q["id"], "crash", detail=detail if (
            code or ex.get("signal")) else "%s (%s)" % (
                summary.get("subtype"), summary.get("terminal_reason")))
    return _fail(conn, project, q["id"], "no_report")


def wait(conn, project, qid, seconds):
    """Read the question (settling it) until it is no longer running or
    ``seconds`` pass; returns it."""
    deadline = time.monotonic() + seconds
    while True:
        reconcile(conn, project)
        q = qa.get_question(conn, project, qid)
        if q["state"] != "running" or time.monotonic() >= deadline:
            return q
        time.sleep(0.2)
