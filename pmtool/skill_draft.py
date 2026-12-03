"""Drafts of saved jobs written from the user's words (Skill board,
``docs/skill-board.md``, "Draft a saved job from words").

The user describes in plain words what a saved job should do; a
background assistant (:mod:`pmtool.skill_draft_run`, started like the
request assistant of :mod:`pmtool.assistant`, whose run helpers both
modules reuse) asks what it still needs and writes a DRAFT: every field
of the saved job form. A draft is data. Only the user's own Save
(:func:`save`: the board on this computer, or ``pm skill draft save`` at
their terminal, both refused to every agent) turns it into a saved job,
through :func:`pmtool.skills.add`, the store function and validation of
``pm skill add`` and the form, re-run on the stored draft at Save.

Storage: no migration. A draft is one JSON file,
``<state>/skill-drafts/<project>/<id>.json`` (mode 0600, written
atomically; :mod:`pmtool.state_file`), beside its run logs and exit
records, as the request assistant keeps its run bookkeeping. The
requests tables were not reused: every request shows in Ask the PM, the
Inbox, the Activity feed and the PM's waiting queue, and a draft is none
of those. A draft::

    {id, project, created, updated, status, description, writer,
     messages: [{n, author, kind, created, ...}], runs: [...],
     session, token_digest, saved}

``description`` is the user's words as typed (``writer`` ``user``:
:func:`pmtool.text_mask.prepare` keeps it). ``messages`` hold the rounds:
``questions`` ``{round, questions}`` and ``draft`` ``{job, understood,
assumptions}`` from the assistant (agent text: masked by
``text_mask.prepare`` with the agent writer before it is stored),
``answers`` ``{round, answers}`` from the user (as typed), ``failed``
``{reason, text, detail}`` (pm's, the run's log masked), ``cancelled``
and ``saved`` ``{slug}``.

``status``: ``running`` (a run is going), ``waiting`` (questions are
open), ``drafted`` (a draft is ready), ``failed`` (the run ended without
questions or a draft: ``failure`` says why in one sentence), ``cancelled``
(the user stopped it), ``saved``. Every status but ``running`` survives
anything; a ``running`` draft is settled on the next read once its run
ended (:func:`reconcile`), and the run's wrapper stops it at its time
limit, so nothing waits forever. Drafts nobody touched for
:data:`KEEP_DAYS` days are removed when the project's drafts are read.

Who writes what: only the assistant run started for a draft records its
questions and draft (:func:`check_caller`: the ``drafter`` role of
:mod:`pmtool.hosts`, ``PM_SKILL_DRAFT`` naming that draft and the run's
fresh token, whose digest the draft keeps until the run is cancelled or
replaced). Standard library only.
"""

import contextlib
import hashlib
import hmac
import os
import re
import threading

from pmtool import assistant, db, hosts, skills, state_file, text_mask
from pmtool import squad_runtime as sr

DRAFT_ENV = hosts.DRAFT_ENV          # <project>:<id> of the draft
TOKEN_ENV = "PM_SKILL_DRAFT_TOKEN"   # the run's token (pm keeps its digest)
MAX_ROUNDS = assistant.MAX_ROUNDS    # 2 rounds of questions
MAX_QUESTIONS = assistant.MAX_QUESTIONS  # 3 per round
DESCRIPTION_MAX = 4000               # characters
RUN_MINUTES = 10                     # each run's time limit (the wrapper's)
KEEP_DAYS = 7                        # untouched drafts are removed after
MAX_RUNNING = 3                      # drafts being written at once
LIST_LIMIT = 50
TEXT_KEEP = assistant.TEXT_KEEP
STATES = ("running", "waiting", "drafted", "failed", "cancelled", "saved")
OUTCOMES = ("questions", "draft")

EMPTY = "Describe what the saved job should do."
TOO_LONG = "Use at most %d characters to describe the job." % DESCRIPTION_MAX
UNKNOWN = "Unknown draft."
BUSY = ("%d drafts are already being written in this project. Wait for one "
        "to finish, or cancel one." % MAX_RUNNING)
OFF = ("The assistant is turned off for this project (assistant.enabled in "
       "Settings), so it can't write a draft.")
STALE = "These questions changed. Reload the draft and answer again."
NOT_DRAFTED = "This draft isn't ready to save."
NOT_RUNNING = "This draft isn't being written, so there is nothing to cancel."
NO_RETRY = "Only a failed or cancelled draft can be tried again."
NOT_DRAFTER = ("Only the assistant writing this draft can record its "
               "questions or its draft.")
FAILURES = {
    "missing": assistant.FAILURES["missing"],
    "start": "Couldn't start the assistant.",
    "crash": "The assistant stopped with an error before writing the draft.",
    "turns": "The assistant hit its turn limit before writing the draft.",
    "budget": "The assistant hit its budget cap before writing the draft.",
    "time": "The assistant ran past its %d-minute limit before writing the "
            "draft." % RUN_MINUTES,
    "malformed": "The assistant finished without writing questions or a "
                 "draft.",
    "lost": "The assistant's process ended before writing the draft (it may "
            "have been stopped, or the computer restarted).",
}
FAIL_SHORT = {"missing": "assistant not found", "start": "couldn't start",
              "crash": "the assistant crashed", "turns": "turn limit reached",
              "budget": "budget cap reached", "time": "time limit reached",
              "malformed": "no questions or draft",
              "lost": "the assistant stopped"}
LABELS = {"waiting": "Waiting on your answer", "drafted": "Draft ready",
          "cancelled": "Cancelled", "saved": "Saved"}

_LOCK = threading.RLock()
_HELD = threading.local()


class Stale(ValueError):
    """An answer to questions that are no longer open (409 on the board)."""


class Refused(ValueError):
    """A caller that may not record questions or a draft."""


# ---------------------------------------------------------------- files

def _base(project):
    if re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$", project):
        return project
    return hashlib.sha1(project.encode("utf-8")).hexdigest()


def folder(project):
    return os.path.join(sr.state_dir(), "skill-drafts", _base(project))


def _path(project, did):
    return os.path.join(folder(project), "%d.json" % did)


def check_id(value):
    """A draft id from a CLI argument, a route or JSON; ValueError."""
    text = str(value).lstrip("#")
    if isinstance(value, bool) or not re.fullmatch(r"[1-9][0-9]{0,8}", text):
        raise ValueError("invalid draft id %r" % (value,))
    return int(text)


def read(project, did):
    """The draft's record; KeyError (:data:`UNKNOWN`) when there is none."""
    st = state_file.read_json(_path(project, did))
    if not st or st.get("project") != project:
        raise KeyError(UNKNOWN)
    return st


def write(project, st):
    st["updated"] = db.now()
    state_file.write_json(_path(project, st["id"]), st)


@contextlib.contextmanager
def lock(project, did=None):
    """An ``flock`` on the draft (``did``) or on the project's ids, for a
    read-change-write another process (the board, a ``pm skill draft``
    command, the assistant's own ``pm``) may run at once. Re-entrant
    within a thread."""
    held = getattr(_HELD, "keys", None)
    if held is None:
        held = _HELD.keys = set()
    key = (project, did)
    if key in held:
        yield
        return
    try:
        import fcntl
    except ImportError:  # pragma: no cover - not on macOS or Linux
        yield
        return
    os.makedirs(folder(project), exist_ok=True)
    name = "ids.lock" if did is None else "%d.lock" % did
    with open(os.path.join(folder(project), name), "a") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        held.add(key)
        try:
            yield
        finally:
            held.discard(key)
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def new_id(project):
    """The next draft id of ``project`` (a counter that only grows, so a
    window that still shows a discarded draft never reaches a new one)."""
    with lock(project):
        path = os.path.join(folder(project), "next.json")
        n = state_file.read_json(path).get("next") or 1
        state_file.write_json(path, {"next": n + 1})
        return n


def ids(project):
    try:
        names = os.listdir(folder(project))
    except OSError:
        return []
    return sorted((int(n[:-5]) for n in names
                   if re.fullmatch(r"[1-9][0-9]*\.json", n)), reverse=True)


def last_run(st):
    runs = st.get("runs") or []
    return runs[-1] if runs else None


def add_message(st, author, kind, **data):
    msgs = st.setdefault("messages", [])
    m = dict(data, n=(msgs[-1]["n"] + 1) if msgs else 1, author=author,
             kind=kind, created=db.now())
    msgs.append(m)
    return m


def _latest(st, kind):
    for m in reversed(st.get("messages") or []):
        if m["kind"] == kind:
            return m
    return None


def rounds_used(st):
    return sum(1 for m in st.get("messages") or [] if m["kind"] == "questions")


def digest(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- input

def clean_description(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError(EMPTY)
    text = text.replace("\r\n", "\n").strip()
    if len(text) > DESCRIPTION_MAX:
        raise ValueError(TOO_LONG)
    if any(ord(c) < 32 and c not in "\n\t" for c in text):
        raise ValueError("Remove control characters from the description.")
    return text


def _taken(conn, project, slug):
    return conn.execute("SELECT 1 FROM skill_jobs WHERE project = ? AND"
                        " slug = ?", (project, slug)).fetchone() is not None


def free_slug(conn, project, wanted, title=""):
    """A slug no saved job of ``project`` uses (deleted ones included:
    slugs stay taken), from ``wanted`` or else the title: ``slug``,
    ``slug-2``, ``slug-3``..."""
    base = db.slugify(wanted or "") or db.slugify(title or "") or "saved-job"
    while base.startswith("builtin-"):
        base = base[len("builtin-"):].strip("-") or "saved-job"
    base = base[:44].strip("-") or "saved-job"
    if _taken(conn, project, base):
        # "digest-2" taken: try "digest-3", not "digest-2-2".
        base = re.sub(r"-[0-9]+$", "", base) or base
    slug, n = base, 1
    while _taken(conn, project, slug):
        n += 1
        slug = "%s-%d" % (base, n)
    return slug


def _job_error(e):
    return ValueError("job.%s: %s" % (e.field, e))


def clean_job(conn, project, job):
    """The assistant's job fields checked with the saved job form's rules
    (:func:`pmtool.skills._definition` and ``_check_definition``: allowed
    commands, folders, model, limits, a spend limit only on a priced
    model), ``skill done`` added, and a free slug. ValueError naming the
    field."""
    if not isinstance(job, dict):
        raise ValueError("job must be a JSON object with the saved job's "
                         "fields")
    job = dict(job)
    slug = job.pop("slug", None)
    if slug is not None and not isinstance(slug, str):
        raise ValueError("job.slug: Use text.")
    try:
        fields = skills._definition(job)
        if "skill done" not in fields["commands"]:
            if len(fields["commands"]) >= 16:
                raise skills.Invalid("commands", "Leave room for skill done "
                                     "(at most 16 commands).")
            fields["commands"] = sorted(fields["commands"] + ["skill done"])
        skills._check_definition(fields, skills._choice_map(conn))
    except skills.Invalid as e:
        raise _job_error(e) from None
    fields["slug"] = free_slug(conn, project, slug, fields["title"])
    return fields


def clean_draft(conn, project, data):
    if not isinstance(data, dict):
        raise ValueError('expected a JSON object {"understood", "job", '
                         '"assumptions"}')
    unknown = set(data) - {"understood", "job", "assumptions"}
    if unknown:
        raise ValueError("unknown field %r" % sorted(unknown)[0])
    return {"job": clean_job(conn, project, data.get("job")),
            "understood": assistant._text("understood", data.get(
                "understood"), 1000, required=False),
            "assumptions": assistant._texts("assumptions", data.get(
                "assumptions"), 500, 10)}


# ---------------------------------------------------------------- caller

def check_caller(st, environ=None):
    """Refused unless this process is the assistant run of draft ``st``:
    the ``drafter`` role, ``PM_SKILL_DRAFT`` naming the draft, and the
    current run's token. A token is dropped when the run is cancelled or
    replaced, so a late write from an old run is refused too."""
    env = os.environ if environ is None else environ
    if hosts.role_of(env) != "drafter":
        raise Refused(NOT_DRAFTER)
    if env.get(DRAFT_ENV) != "%s:%d" % (st["project"], st["id"]):
        raise Refused(NOT_DRAFTER)
    token, want = env.get(TOKEN_ENV) or "", st.get("token_digest")
    if not want or not hmac.compare_digest(digest(token), want):
        raise Refused(NOT_DRAFTER)
    if st.get("status") != "running":
        raise ValueError("this draft is %s: nothing more can be recorded on "
                         "it now" % st.get("status"))


def record_questions(conn, project, did, data, environ=None):
    """The assistant's questions (the request assistant's shape and
    limits: :func:`pmtool.assistant.clean_questions`)."""
    with _LOCK, lock(project, did):
        st = read(project, did)
        check_caller(st, environ)
        q = assistant.clean_questions(data)
        n = rounds_used(st)
        if n >= MAX_ROUNDS:
            raise ValueError("you already asked %d rounds of questions; draft "
                             "on your best reading and list your assumptions "
                             "with pm skill draft propose" % n)
        q = text_mask.prepare(conn, None, q)
        m = add_message(st, "assistant", "questions", round=n + 1,
                        questions=q["questions"])
        st["status"] = "waiting"
        write(project, st)
        return {"draft": did, "round": n + 1, "message": m["n"]}


def record_draft(conn, project, did, data, environ=None):
    """The assistant's draft, checked like the form (:func:`clean_draft`)
    and masked as agent text."""
    with _LOCK, lock(project, did):
        st = read(project, did)
        check_caller(st, environ)
        d = clean_draft(conn, project, data)
        d = text_mask.prepare(conn, None, d)
        m = add_message(st, "assistant", "draft", **d)
        st["status"] = "drafted"
        write(project, st)
        return {"draft": did, "message": m["n"], "slug": d["job"]["slug"]}


# ---------------------------------------------------------------- settle

def fail(conn, st, reason, text="", detail=""):
    """Record a failure on ``st`` (written by the caller)."""
    from pmtool import transcript_mask
    keys = transcript_mask.model_keys(conn)
    add_message(st, "pm", "failed", reason=reason,
                text=transcript_mask.mask(text or "", keys)[:TEXT_KEEP],
                detail=transcript_mask.mask(detail or "", keys,
                                            inside=None)[-TEXT_KEEP:])
    st["status"] = "failed"
    st["token_digest"] = None


def reconcile(conn, project, did):
    """Notice that the draft's run ended and record how; idempotent, also
    across processes (settled under the draft's lock). Never starts
    anything: a run that wrote nothing fails, and the user can try again."""
    st = read(project, did)
    run = last_run(st)
    if not run or run.get("done") or assistant._running(run):
        return
    with _LOCK, lock(project, did):
        _reconcile(conn, project, did)


def _reconcile(conn, project, did):
    st = read(project, did)
    run = last_run(st)
    if not run or run.get("done") or assistant._running(run):
        return
    ex = assistant._exit_info(run)
    code = ex.get("returncode")
    summary, _ = assistant._segment(run)
    run.update(done=True, ended=ex.get("ended") or db.now(), exit=code,
               signal=ex.get("signal"), stop=sr.stop_reason(summary))
    cost, _ = assistant.total_cost(st)
    st["cost_usd"] = cost
    wrote = [m for m in st.get("messages") or []
             if m["n"] > run.get("mark", 0) and m["kind"] in OUTCOMES]
    if wrote or st.get("status") != "running":
        write(project, st)
        return
    stop = run["stop"]
    if ex.get("deadline"):
        reason = "time"
    elif stop == "max_turns":
        reason = "turns"
    elif stop == "budget":
        reason = "budget"
    elif summary is None:
        reason = "crash" if code not in (None, 0) or ex.get("signal") \
            or assistant._err_tail(run["err"]).strip() else "lost"
    elif stop is not None:
        reason = "crash"
    else:
        reason = "malformed"
    lines = [assistant.exit_line(ex)]
    if reason == "time":
        lines.append("time limit: %d minutes" % RUN_MINUTES)
    elif reason == "turns":
        lines.append("turn cap: %d turns" % run.get("max_turns", 0))
    elif reason == "budget":
        lines.append("budget cap: $%s" % run.get("budget_usd"))
    tail = assistant._err_tail(run["err"]).strip("\n")
    if tail:
        lines.append(tail)
    fail(conn, st, reason, assistant._last_text(run["log"], run.get("offset")),
         "\n".join(lines))
    write(project, st)


def stop_run(run, seconds=0.5):
    """Let a draft's run end within ``seconds``, else stop it (its
    wrapper's process group: SIGINT, then SIGTERM, then SIGKILL), when
    ``ps`` confirms it is the wrapper."""
    if run and not run.get("done"):
        assistant._settle(run, seconds=seconds)


def cancel(conn, project, did):
    """Stop the run of a draft being written or waiting on answers; its
    status becomes ``cancelled`` (the description and answers are kept,
    so it can be tried again)."""
    with _LOCK:
        reconcile(conn, project, did)
        with lock(project, did):
            st = read(project, did)
            if st["status"] not in ("running", "waiting"):
                raise ValueError(NOT_RUNNING)
            st["status"] = "cancelled"
            st["token_digest"] = None
            add_message(st, "you", "cancelled")
            write(project, st)
        stop_run(last_run(st))
        reconcile(conn, project, did)
        return view(conn, project, did, reconcile_first=False)


def discard(conn, project, did):
    """Remove a draft (stopping its run first) and its files."""
    with _LOCK:
        with lock(project, did):
            st = read(project, did)
            st["status"] = "cancelled"
            st["token_digest"] = None
            write(project, st)
        stop_run(last_run(st))
        with lock(project, did):
            _remove(project, st)
        return {"project": project, "discarded": did}


def _remove(project, st):
    paths = [_path(project, st["id"])]
    for run in st.get("runs") or []:
        paths += [run.get("log"), run.get("err"), run.get("exit_file")]
    for p in paths:
        if p and os.path.dirname(os.path.abspath(p)) == folder(project):
            try:
                os.unlink(p)
            except OSError:
                pass


def expire(conn, project):
    """Remove drafts untouched for :data:`KEEP_DAYS` days whose run is not
    going (a running one is settled first)."""
    import time
    cutoff = time.time() - KEEP_DAYS * 86400
    for did in ids(project):
        try:
            st = read(project, did)
        except KeyError:
            continue
        if _epoch(st.get("updated")) >= cutoff:
            continue
        reconcile(conn, project, did)
        with _LOCK, lock(project, did):
            st = read(project, did)
            if st["status"] != "running" and \
                    _epoch(st.get("updated")) < cutoff:
                _remove(project, st)


def _epoch(ts):
    from datetime import datetime, timezone
    try:
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return 0.0


def running_count(project):
    n = 0
    for did in ids(project):
        try:
            if read(project, did).get("status") == "running":
                n += 1
        except KeyError:
            pass
    return n


# ---------------------------------------------------------------- save

def save(conn, project, did, job=None, writer=None):
    """Turn a ready draft into a saved job through :func:`pmtool.skills.add`
    (the form's store function and checks, run again on the stored
    draft, never trusted). ``job``: the user's own full definition (edited
    in the form) instead of the draft's; then ``writer`` is theirs. The
    draft's slug is replaced by a free one if a job took it since.
    Returns ``{job, draft}``; :class:`pmtool.skills.Invalid` as the form
    gets it. The caller is the user: the CLI command is user-only in
    :mod:`pmtool.pm_gate`, the route loopback-only."""
    with _LOCK:
        reconcile(conn, project, did)
        with lock(project, did):
            st = read(project, did)
            if st["status"] != "drafted":
                raise ValueError(NOT_DRAFTED)
            if job is None:
                d = _latest(st, "draft")["job"]
                body = {f: d[f] for f in ("slug",) + skills.FIELDS if f in d}
                if _taken(conn, project, body["slug"]):
                    body["slug"] = free_slug(conn, project, body["slug"],
                                             body["title"])
                # The draft's text is the assistant's: stored masked, and
                # masked again here as an agent's.
                writer = None
            else:
                if not isinstance(job, dict):
                    raise skills.Invalid("definition", "Use a JSON object.")
                body = job
            out = skills.add(conn, project, body, writer=writer)
            add_message(st, "you", "saved", slug=out["job"]["slug"])
            st["status"] = "saved"
            st["saved"] = {"slug": out["job"]["slug"]}
            st["token_digest"] = None
            write(project, st)
        return {"job": out["job"],
                "draft": view(conn, project, did, reconcile_first=False)}


# ---------------------------------------------------------------- views

def activity(run, resumed=False):
    """A plain line about what the running assistant is doing."""
    last, init = None, False
    for ev in sr._events(assistant._lines(run["log"], run.get("offset"))):
        if ev.get("type") == "system" and ev.get("subtype") == "init":
            init = True
        elif ev.get("type") == "assistant":
            for c in (ev.get("message") or {}).get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_use":
                    last = (c.get("name"), c.get("input") or {})
    if last is None:
        if not init:
            return "Starting the assistant…"
        return ("The assistant is reading your answers…" if resumed
                else "The assistant is reading your description…")
    name, inp = last
    cmd = inp.get("command", "") if isinstance(inp, dict) else ""
    if name == "Bash":
        if "skill draft ask" in cmd:
            return "Writing questions for you…"
        if "skill draft propose" in cmd:
            return "Writing the draft…"
        return "The assistant is reading your description…"
    if name in ("Read", "Glob", "Grep"):
        return "The assistant is looking at the project's folders…"
    return "The assistant is working…"


def limits(conn, project):
    cfg = assistant.settings(conn, project)
    return {"rounds": MAX_ROUNDS, "questions": MAX_QUESTIONS,
            "description_max": DESCRIPTION_MAX, "run_minutes": RUN_MINUTES,
            "max_turns": cfg["max_turns"], "budget_usd": cfg["budget_usd"],
            "keep_days": KEEP_DAYS, "running_max": MAX_RUNNING,
            "enabled": cfg["enabled"]}


def view(conn, project, did, reconcile_first=True):
    """Everything the window and ``pm skill draft show`` need about one
    draft (docs/skill-board.md, "Draft a saved job from words")."""
    if reconcile_first:
        reconcile(conn, project, did)
    st = read(project, did)
    status = st["status"]
    run = last_run(st)
    q = _latest(st, "questions") if status == "waiting" else None
    d = _latest(st, "draft")
    f = _latest(st, "failed") if status == "failed" else None
    act = activity(run, run.get("kind") == "answers") \
        if status == "running" and run else None
    if status == "running":
        label = act or "Starting the assistant…"
    elif status == "failed":
        label = "Failed: " + FAIL_SHORT.get(f["reason"], "error")
    else:
        label = LABELS[status]
    cost, turns = assistant.total_cost(st)
    used = rounds_used(st)
    return {
        "id": st["id"], "project": project, "status": status, "label": label,
        "description": st["description"], "created": st["created"],
        "updated": st["updated"], "activity": act,
        "questions": {"round": q["round"], "questions": q["questions"]}
        if q else None,
        "answers": [{"round": m["round"], "answers": m["answers"]}
                    for m in st.get("messages") or []
                    if m["kind"] == "answers"],
        "rounds_used": used, "rounds_left": max(0, MAX_ROUNDS - used),
        "job": d["job"] if d and status in ("drafted", "saved") else None,
        "understood": d["understood"] if d else "",
        "assumptions": d["assumptions"] if d else [],
        "failure": {"reason": f["reason"],
                    "message": FAILURES.get(f["reason"], "It failed."),
                    "detail": f.get("detail", "")} if f else None,
        "saved": st.get("saved"),
        "can_answer": status == "waiting",
        "can_save": status == "drafted",
        "can_cancel": status in ("running", "waiting"),
        "can_retry": status in ("failed", "cancelled"),
        "cost_usd": cost if cost is not None else st.get("cost_usd"),
        "turns": turns,
        "run": None if not run else {
            "kind": run.get("kind"), "started": run.get("started"),
            "ended": run.get("ended"), "max_turns": run.get("max_turns"),
            "budget_usd": run.get("budget_usd"), "model": run.get("model"),
            "minutes": RUN_MINUTES, "runs": len(st.get("runs") or [])},
    }


def row(v):
    """The short form of :func:`view` for lists."""
    return {k: v[k] for k in ("id", "status", "label", "description",
                              "created", "updated", "can_answer", "can_save",
                              "can_cancel", "can_retry", "saved")} | {
        "title": (v["job"] or {}).get("title")}


def list_views(conn, project):
    """The project's drafts, newest first (at most :data:`LIST_LIMIT`),
    after removing expired ones."""
    from pmtool.storage import require_project
    require_project(conn, project)
    expire(conn, project)
    out = []
    for did in ids(project)[:LIST_LIMIT]:
        try:
            out.append(view(conn, project, did))
        except KeyError:
            continue
    return out


def require(conn, project, did):
    """KeyError unless ``project`` exists and has draft ``did``."""
    from pmtool.storage import require_project
    require_project(conn, project)
    return read(project, did)
