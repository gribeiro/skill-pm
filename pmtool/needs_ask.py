"""Needs you as questions: someone asks, you pick, it moves on.

Every item in Needs you is a question with choices, answered in place, in
the form Ask the PM, the Roadmap and squad threads already use
(:func:`pmtool.assistant.clean_questions` / ``clean_answers``). Contract in
``docs/needs-you.md``. Four sources, one list (:func:`items`):

* ``ask``: a structured question on a task, put by the PM or a squad lead
  with ``pm task ask SLUG --data '{"questions": [...]}'`` (:func:`ask`).
  The task moves to you (owner ``you``; ``blocked`` unless it is in
  ``review``) with the question attached.
* a built-in question pm writes from the task's state when nobody asked
  one (:func:`builtin`): ``review`` ("Merge this?"), ``blocked`` (its note
  as the question), ``escalation`` (a squad's request the PM handed to
  you) and ``yours`` ("This is yours: what next?").
* ``squad``: a squad lead's open round in its thread
  (:func:`pmtool.squad_messages.needs_you`).
* ``request``: the request assistant's questions on one of your requests.

One kind is not a question: ``setup`` (:mod:`pmtool.squad_setup`), a
squad whose type waits for your acceptance or a tool you haven't granted.
Only you fix it, in a terminal: it is read-only (``read_only``, no
choices, the ``command`` to run), can't be answered (:func:`answer`
refuses it) and goes away once you accepted or granted.

No new table: an answer is events on the task (:data:`ASK`,
:data:`ANSWER`, :data:`UNDO`, :data:`READ`) plus a line in its notes, and
the state change the answer implies (:func:`answer`). The answer goes back
to whoever asked, who is told: the PM through ``needs_pm`` (kind
``answers``: ``pm status``, ``pm next``, ``pm request wait`` ...) until it
reads them with ``pm task answers`` or acts on the task; a squad's lead
through its thread (a message from you, so ``pm next`` and the lead's
resume prompt carry it), until its read mark passes it. Until then the
answer can be taken back (:func:`undo`). Standard library only.
"""

import re

from pmtool import db  # text_mask: where it is used

# text_mask.USER, the writers' default here: a literal, so `pm next` and
# `pm status` (which read Needs you) don't load the masker
# (tests/test_startup_imports.py checks it is the same value).
_USER = "user"

ASK, ANSWER, UNDO, READ = ("task_ask", "task_answer", "task_answer_undo",
                           "task_answer_read")
EVENT_KINDS = (ASK, ANSWER, UNDO, READ)
PM, LEAD = "pm", "lead"
OTHER = "Other"
TASK_KINDS = ("ask", "review", "blocked", "escalation", "yours")
CONTEXT_MAX = 600
QUESTION_MAX = 300
RECENT_MINUTES = 15   # a read answer still shows as read for this long
# An answer that said to merge stands for its branch head this long: the
# same head back in review owned by you isn't asked "Merge this?" again.
MERGE_ANSWER_MINUTES = 24 * 60
ASK_HELP = ('pm task ask needs a question with 2 to 4 choices: --data '
            '\'{"questions": [{"header": "Layout", "question": "Which '
            'layout?", "options": [{"label": "Cards", "description": '
            '"one line on what it does"}, {"label": "List"}]}]}\' (up to 3 '
            'questions; the board adds a free-text "Other")')
# Images on an answer (docs/spikes/needs-you-images.md, section 5.1).
KEEP_NO_IMAGES = ("“Keep it” sends nothing, so it takes no images: "
                  "remove them or pick another answer.")


class NeedsConfirm(ValueError):
    """The choice has consequences that need an explicit confirmation
    (``confirm: true`` on the API, ``--confirm`` in the CLI)."""

    def __init__(self, text):
        super().__init__(text)
        self.text = text


class Stale(ValueError):
    """What the user answered isn't the question that waits now."""


class Refused(ValueError):
    """This caller may not do this."""


# ---------------------------------------------------------------- who

def asker_label(by, squad=None, short=False):
    """``The PM`` / ``The lead of squad web`` (``short``: ``the PM`` /
    ``the lead``, inside a sentence)."""
    if by == LEAD:
        return "the lead" if short else "The lead of squad %s" % squad
    return "the PM" if short else "The PM"


def _launched(conn, project, squad):
    from pmtool import squads
    sq = squads.get_squad(conn, project, squad) if squad else None
    return bool(sq and sq.get("lead_session"))


def _from_squad(task):
    """The squad named by an escalation's detail (``From squad web: ...``,
    skills/pm/SKILL.md, squad-lead mode), or None."""
    if task.get("squad"):
        return None
    m = re.match(r"\s*From squad ([a-z0-9][a-z0-9-]*)\b",
                 task.get("detail") or "")
    return m.group(1) if m else None


def _builtin_asker(conn, project, task):
    """Who reads the answer to a built-in question: the lead of the task's
    squad once that lead has been launched, else the PM."""
    sq = task.get("squad")
    if sq and _launched(conn, project, sq):
        return LEAD, sq
    return PM, None


# ---------------------------------------------------------------- events

def _task_events(conn, project, tids=None):
    """``{task_id: [event]}`` of the ask/answer kinds and the task's own
    status/update events after its first ask or answer, oldest first: one
    statement."""
    kinds = EVENT_KINDS + ("status", "update")
    sql = ("SELECT id, ts, task_id, kind, data FROM events WHERE project = ?"
           " AND kind IN (%s) AND task_id IN (SELECT DISTINCT task_id FROM"
           " events WHERE project = ? AND kind IN (%s))"
           % (",".join("?" * len(kinds)), ",".join("?" * len(EVENT_KINDS))))
    args = [project] + list(kinds) + [project] + list(EVENT_KINDS)
    if tids is not None:
        if not tids:
            return {}
        sql += " AND task_id IN (%s)" % ",".join("?" * len(tids))
        args += list(tids)
    out = {}
    for r in conn.execute(sql + " ORDER BY id", args):
        e = dict(r)
        e["data"] = db._event_data(e["data"])
        out.setdefault(e["task_id"], []).append(e)
    return out


def _moves(e):
    """True when a status/update event changed the task's status or
    owner."""
    d = e["data"] or {}
    return "to" in d or bool({"owner", "status"} & set(d.get("changes")
                                                        or {}))


def replay(events):
    """``{ask, answer}`` from one task's events: the open ask (an
    :data:`ASK` event; closed once someone else moved the task) and the
    last answer still standing, with ``answer["read"]`` (its reader said
    so: a :data:`READ` event) and ``answer["acted"]`` (someone moved the
    task since, so it can't be taken back)."""
    ask, ans, asks = None, None, {}
    for e in events:
        k, d = e["kind"], e["data"] or {}
        if k == ASK:
            ask = asks[e["id"]] = e
        elif k == ANSWER:
            ans = dict(e, read=False, acted=False)
            if ask is not None and d.get("ask") == ask["id"]:
                ask = None
        elif k == UNDO and ans is not None and d.get("answer") == ans["id"]:
            ask = asks.get(ans["data"].get("ask")) or ask
            ans = None
        elif k == READ and ans is not None and d.get("answer") == ans["id"]:
            ans["read"] = True
        elif k in ("status", "update") and d.get("via") not in EVENT_KINDS \
                and _moves(e):
            if ans is not None and e["id"] > ans["id"]:
                ans["acted"] = True
            if ask is not None and e["id"] > ask["id"]:
                ask = None
    return {"ask": ask, "answer": ans}


def state_of(conn, project, task):
    return replay(_task_events(conn, project, [task["id"]]).get(task["id"],
                                                                []))


# ---------------------------------------------------------------- questions

def _opt(label, description, said, effect=None, text=None, confirm=None,
         open_=False, keep=False):
    o = {"label": label, "description": description, "said": said,
         "effect": effect or {}, "text": text}
    if confirm:
        o["confirm"] = confirm
    if open_:
        o["open"] = True
    if keep:
        o["keep"] = True
    return o


def _clip(text, n):
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def builtin(task, by=PM, squad=None, base="main"):
    """The question pm writes from ``task``'s state when nobody asked one:
    ``{kind, header, question, context, options, other, other_said}``."""
    who, short = asker_label(by, squad), asker_label(by, squad, True)
    back = {"status": "backlog", "owner": PM}
    st, branch = task["status"], task.get("branch") or ""
    if st == "review" and branch:
        return {"kind": "review", "header": "Review",
                "question": "Merge this?", "context": _clip(
                    task.get("notes"), CONTEXT_MAX),
                "options": [
                    _opt("Merge it", "%s merges %s into %s and closes the "
                         "task." % (who, branch, base),
                         "%s merges it." % who, {"owner": PM}),
                    _opt("Send it back", "Back to a worker with what to "
                         "change. Say what in the box.",
                         "%s sends it back with your words." % who, back,
                         text="required"),
                    _opt("Look at it first", "Opens the task and its "
                         "changes. Nothing is sent.", "", open_=True),
                    _opt("Drop the work", "Throws away the unmerged commits "
                         "on %s and closes the task. You confirm first."
                         % branch, "%s drops the branch and closes the "
                         "task." % who, {"owner": PM},
                         confirm="Drop the unmerged work on %s? %s deletes "
                         "the branch, and it can't be brought back."
                         % (branch, who))],
                "other": True,
                "other_said": "%s reads your answer and goes on." % who}
    if st == "review":
        return {"kind": "review", "header": "Review",
                "question": "Is this done?", "context": _clip(
                    task.get("notes"), CONTEXT_MAX),
                "options": [
                    _opt("Yes, close it", "Moves it to Done; %s hears about "
                         "it." % short, "It moves to Done.",
                         {"status": "done"}),
                    _opt("Not yet", "Back to %s with what's missing. Say "
                         "what in the box." % short,
                         "%s goes on with your words." % who, back,
                         text="required"),
                    _opt("Look at it first", "Opens the task. Nothing is "
                         "sent.", "", open_=True)],
                "other": True,
                "other_said": "%s reads your answer and goes on." % who}
    hand = "Hand it back to %s" % short
    from_squad = _from_squad(task)
    if from_squad or st == "blocked":
        note = _clip(task.get("notes"), QUESTION_MAX)
        if from_squad:
            kind, header = "escalation", "Decision"
            question = "Squad %s needs a decision: %s" % (
                from_squad, _clip(task["title"], 200))
            context = _clip(note or task.get("detail"), CONTEXT_MAX)
        else:
            kind, header = "blocked", "Blocked"
            question = note or ("It's blocked and the note doesn't say "
                                "why. What next?")
            context = ""
        return {"kind": kind, "header": header, "question": question,
                "context": context,
                "options": [
                    _opt("Answer it", "Write your answer in the box; %s goes "
                         "on with it." % short,
                         "%s goes on with your answer." % who, back,
                         text="required"),
                    _opt(hand, "%s decides without you and goes on." % who,
                         "%s decides and goes on." % who, back)],
                "other": False, "squad_from": from_squad}
    return {"kind": "yours", "header": "Yours",
            "question": "This is yours: what next?", "context": _clip(
                task.get("notes"), CONTEXT_MAX),
            "options": [
                _opt("Done", "Moves it to Done; %s hears about it." % short,
                     "It moves to Done.", {"status": "done"}),
                _opt(hand, "%s picks it up. Say why in the box." % who,
                     "%s picks it up." % who, back, text="optional"),
                _opt("Keep it", "It stays with you and leaves this list "
                     "until something changes.", "It stays with you.",
                     keep=True)],
            "other": False}


def _asked(e, task):
    """The question of an :data:`ASK` event, in :func:`builtin`'s shape
    (``questions`` for more than one)."""
    d = e["data"]
    by, squad = d.get("by", PM), d.get("squad")
    who = asker_label(by, squad)
    qs = d.get("questions") or []
    said = "%s reads your answer and goes on." % who
    out = {"kind": "ask", "header": qs[0]["header"] if qs else "Question",
           "question": qs[0]["question"] if qs else "",
           "context": "", "questions": [], "other": True,
           "other_said": said}
    for q in qs:
        out["questions"].append({
            "header": q["header"], "question": q["question"],
            "multi_select": q.get("multi_select", False), "other": True,
            "options": [_opt(o["label"], o.get("description", ""), said)
                        for o in q["options"]]})
    return out


def _effect_for_ask(task, asked):
    """What answering a structured ask does: the task goes back to the
    status and owner it had when asked (the :data:`ASK` event's ``prev``),
    so the asker acts on the answer where it left the work: a finished
    branch in progress or in review merges with no move. Two exceptions:
    a task that was blocked comes back unblocked (``backlog``), owner
    ``pm``; and one that was yours goes to ``pm`` (the answer is for the
    asker to act on, not a new question to you). The question is open
    only while nobody else moved the task (:func:`replay`), so the user's
    own move on the board always wins over this."""
    prev = (asked or {}).get("data", {}).get("prev") or {}
    status = prev.get("status") or task["status"]
    owner = prev.get("owner") or PM
    if status in ("blocked", "done"):
        status, owner = "backlog", PM
    if owner == "you":
        owner = PM
    return {"status": status, "owner": owner}


# ---------------------------------------------------------------- the list

def _task_item(conn, project, t, st, base):
    a = st["ask"]
    if a is not None:
        q = _asked(a, t)
        by, squad = a["data"].get("by", PM), a["data"].get("squad")
        since = a["ts"]
    else:
        by, squad = _builtin_asker(conn, project, t)
        q = builtin(t, by, squad, base)
        q["questions"] = [{"header": q["header"], "question": q["question"],
                           "multi_select": False, "other": q["other"],
                           "options": q["options"]}]
        since = t["updated"]
    return {"key": "task:" + t["slug"], "kind": q["kind"],
            "project": project, "since": since,
            "asker": {"who": by, "squad": squad,
                      "label": asker_label(by, squad)},
            "task": {k: t.get(k) for k in (
                "id", "slug", "title", "priority", "status", "owner",
                "updated", "squad", "branch", "sprint")},
            "ask_id": a["id"] if a is not None else None,
            "header": q["header"], "question": q["question"],
            "context": q.get("context", ""),
            "questions": q["questions"],
            "other_said": q.get("other_said", "")}


def _receipt(project, t, ans, now):
    d = ans["data"]
    return {"key": "task:" + t["slug"], "project": project,
            "task": {"slug": t["slug"], "title": t["title"], "id": t["id"]},
            "answer_id": ans["id"], "time": ans["ts"],
            "choice": d.get("choice"), "text": d.get("text", ""),
            "words": d.get("words") or d.get("choice"),
            "said": d.get("said", ""), "reader": d.get("reader"),
            "reader_label": asker_label(d.get("reader") or PM,
                                        d.get("squad")),
            "read": ans["read"] or ans["acted"], "can_undo": not ans["acted"]
            and not ans["read"], "keep": bool(d.get("keep")),
            "images": len(d.get("images") or ())}


def _lead_read(conn, project, d, marks):
    """Whether the squad's lead has read the thread message that carried
    the answer (its read mark is at or past it)."""
    from pmtool import squad_messages as sm
    name = d.get("squad")
    if not d.get("message") or not name:
        return False
    if name not in marks:
        try:
            marks[name] = sm.reads(conn, sm.get(conn, project, name)["id"])[
                sm.LEAD]
        except KeyError:
            marks[name] = 0
    return marks[name] >= d["message"]


def _minutes(ts, now):
    from pmtool import request_waiting
    return request_waiting.minutes_since(ts, now)


def _held(conn, project, d, ans, marks):
    """The line for an answer its squad's lead hasn't read because you
    stopped the lead (:data:`pmtool.squad_reach.HELD_NOTE`), else None.
    One statement per squad, only for such unread answers."""
    if ans["read"] or d.get("reader") != LEAD or not d.get("squad"):
        return None
    from pmtool import squad_reach
    k = ("held", d["squad"])
    if k not in marks:
        marks[k] = squad_reach.stopped_on_purpose(conn, project, d["squad"])
    return squad_reach.HELD_NOTE if marks[k] else None


def task_items(conn, project, hint=None):
    """``(items, answered, kept)`` for ``project``'s tasks: the questions
    waiting on you, the answers you sent that their reader hasn't read
    (or read in the last :data:`RECENT_MINUTES`), and the ids of tasks you
    answered or kept ("Keep it") that nobody moved since: they wait on
    whoever asked, not on you (a task in ``review`` still counts in
    :func:`pmtool.db.needs_you`, so the list leaves them out here). A task
    in review that isn't yours is not in :func:`pmtool.db.needs_you` at
    all, and one whose latest answer already said to merge its branch as
    it is now is not asked "Merge this?" again (:func:`merge_answered`);
    that one is in ``kept`` too, which the board's strip leaves out
    (needs.js)."""
    tasks = db.list_tasks(conn, project)
    evs = _task_events(conn, project)
    base = (db.get_project(conn, project) or {}).get("base") or "main"
    now = db.now()
    items, answered, kept, marks = [], [], [], {}
    for t in tasks:
        st = replay(evs.get(t["id"], []))
        ans = st["answer"]
        if ans is not None:
            d = ans["data"]
            if not ans["acted"]:
                # Answered (or kept): out of the list until the task moves.
                kept.append(t["id"])
            if not d.get("keep") and d.get("reader"):
                if d.get("reader") == LEAD:
                    ans["read"] = ans["read"] or _lead_read(
                        conn, project, d, marks)
                if not ans["read"] or _minutes(ans["ts"], now) <= \
                        RECENT_MINUTES:
                    answered.append(_receipt(project, t, ans, now))
                    answered[-1]["held"] = _held(conn, project, d, ans,
                                                 marks)
        if not db.needs_you(t) or t["id"] in kept:  # the one rule
            continue
        if st["ask"] is None and t["status"] == "review" and \
                merge_answered(conn, project, t, ans, now, hint):
            kept.append(t["id"])
            continue
        items.append(_task_item(conn, project, t, st, base))
    return items, answered, kept


def squad_items(conn, project):
    from pmtool import squad_messages as sm
    out = []
    for q in sm.needs_you(conn, project):
        qs = q.get("questions") or []
        who = "The lead of squad %s" % q["squad"]
        said = "%s reads it in the squad's thread." % who
        out.append({
            "key": "squad:" + q["squad"], "kind": "squad",
            "project": project, "since": q["created"],
            "asker": {"who": LEAD, "squad": q["squad"], "label": who},
            "task": None, "squad": q["squad"], "message": q["message"],
            "header": qs[0]["header"] if qs else "Question",
            "question": qs[0]["question"] if qs else "", "context": "",
            "questions": [{"header": x["header"], "question": x["question"],
                           "multi_select": x.get("multi_select", False),
                           "other": True,
                           "options": [_opt(o["label"],
                                            o.get("description", ""), said)
                                       for o in x["options"]]}
                          for x in qs],
            "other_said": said})
    return out


def request_items(conn, project, hint=None, db_path=None):
    from pmtool import assistant, requests_store as rs
    out = []
    for r in rs.list_requests(conn, project, "working"):
        v = assistant.view(conn, project, r["id"], hint, db_path)
        if v["phase"] != "waiting" or not v.get("questions"):
            continue
        qs = v["questions"]["questions"]
        said = "The assistant goes on with your answers."
        out.append({
            "key": "request:%d" % r["id"], "kind": "request",
            "project": project, "since": r["updated"],
            "asker": {"who": "assistant", "squad": None,
                      "label": "The assistant, on your request #%d"
                      % r["id"]},
            "task": None, "request": r["id"],
            "header": qs[0]["header"], "question": qs[0]["question"],
            "context": _clip(r["body"], CONTEXT_MAX),
            "questions": [{"header": x["header"], "question": x["question"],
                           "multi_select": x["multi_select"], "other": True,
                           "options": [_opt(o["label"],
                                            o.get("description", ""), said)
                                       for o in x["options"]]}
                          for x in qs],
            "other_said": said})
    return out


def items(conn, project, hint=None, db_path=None, *, include_sources=True):
    """Everything waiting on you in ``project``, as questions: ``{project,
    items, answered, kept, count}`` (``count`` = len(items)); each item
    has ``images``, its question's (:mod:`pmtool.question_images`)."""
    tasks, answered, kept = task_items(conn, project, hint)
    rest = squad_items(conn, project)
    try:
        rest += request_items(conn, project, hint, db_path)
    except Exception:  # noqa: BLE001 - the tasks' questions still show
        pass
    try:
        from pmtool import squad_setup
        rest += squad_setup.needs_items(conn, project)
    except Exception:  # noqa: BLE001 - the questions still show
        pass
    try:  # a Skill board saved job run's question (key skill:RUN)
        from pmtool import skill_runtime
        rest += skill_runtime.needs_items(conn, project)
    except Exception:  # noqa: BLE001 - the other questions still show
        pass
    if include_sources:
        from pmtool import source_write_flow
        rest += source_write_flow.needs_items(conn, project)
    try:  # a schedule paused after 3 failures (key skill-schedule:JOB)
        from pmtool import skill_schedule_budget
        rest += skill_schedule_budget.needs_items(conn, project)
    except Exception:  # noqa: BLE001 - the other questions still show
        pass
    out = tasks + rest
    # Each item's question images (``images``, the board's shape).
    from pmtool import question_images
    question_images.decorate(conn, out)
    return {"project": project, "items": out, "answered": answered,
            "kept": kept, "count": len(out)}


def strip_view(out, rows):
    """The board strip's read of :func:`items`' result (``GET
    /api/needs?rows=``, docs/needs-you.md section 5): the full question
    only for the tasks whose id is in ``rows`` (the rows the strip shows)
    and for the items not about one task (a squad's round, a request, a
    setup: few); ``waiting`` maps every waiting task's id to its
    ``updated``, so the board can count and see what changed without the
    questions (125 KB on a 300-task board with 99 waiting). ``count``,
    ``answered`` and ``kept`` are the full read's; ``brief`` is true."""
    rows = set(rows)
    tasks = [i for i in out["items"] if i.get("task")]
    return dict(out, brief=True,
                waiting={i["task"]["id"]: i["task"]["updated"]
                         for i in tasks},
                items=[i for i in out["items"]
                       if not i.get("task") or i["task"]["id"] in rows])


def find(conn, project, key, hint=None, db_path=None):
    for it in items(conn, project, hint, db_path)["items"]:
        if it["key"] == key:
            return it
    raise KeyError("nothing waits on you as %r in %s (answered already, or "
                   "it changed)" % (key, project))


# ---------------------------------------------------------------- asking

@db.atomic
def ask(conn, project, slug, data, by=PM, squad=None):
    """Put a question to the user on task ``slug`` (``{"questions":
    [...]}``, :func:`pmtool.assistant.clean_questions`). The task moves to
    you: owner ``you``, status ``blocked`` (``review`` stays). A question
    already open on it is replaced. Returns ``{task, ask}``."""
    from pmtool import assistant
    t = db.get_task(conn, project, slug)
    if t is None:
        raise KeyError("no task %r in project %r" % (slug, project))
    if t["status"] == "done":
        raise ValueError("task %s is done: file a new task, or reopen it "
                         "(pm task move %s backlog) before asking"
                         % (slug, slug))
    if by == LEAD and t.get("squad") != squad:
        raise Refused("task %s isn't in squad %s: a lead asks only about "
                      "its own squad's tasks (pm squad ask %s for anything "
                      "else)" % (slug, squad, squad or "NAME"))
    if not isinstance(data, (dict, list)) or (
            isinstance(data, dict) and not data.get("questions")):
        raise ValueError(ASK_HELP)
    try:
        q = assistant.clean_questions(data)
    except ValueError as e:
        raise ValueError("%s. %s" % (e, ASK_HELP)) from None
    # Where the task goes back to once answered (:func:`_effect_for_ask`):
    # where it was before this question, or before the open one this
    # replaces (that one already moved it to you).
    open_ask = state_of(conn, project, t)["ask"]
    prev = (open_ask["data"].get("prev") if open_ask is not None else None) \
        or {"status": t["status"], "owner": t["owner"]}
    fields = {"owner": "you"}
    if t["status"] != "review":
        fields["status"] = "blocked"
    t = db.update_task(conn, project, slug, log_extra={"via": ASK},
                       **fields)
    eid = db._log(conn, project, "task_ask", t["id"], {
        "by": by, "squad": squad, "questions": q["questions"],
        "prev": prev})
    return {"task": t, "ask": eid}


# ---------------------------------------------------------------- answering

def _check_answers(item, answers):
    """``[{header, question, selected, other}]`` for ``item``'s questions
    (a single object or a bare label list is accepted for one question)."""
    from pmtool import assistant
    qs = item["questions"]
    if isinstance(answers, dict) and "answers" in answers:
        answers = answers["answers"]
    if isinstance(answers, dict):
        answers = [answers]
    if not isinstance(answers, list) or len(answers) != len(qs):
        raise ValueError("answer each of the %d question(s)" % len(qs))
    if item["kind"] not in ("review", "blocked", "escalation", "yours"):
        return assistant.clean_answers(qs, answers)
    q, a = qs[0], answers[0]
    if not isinstance(a, dict):
        raise ValueError("an answer is {selected: [label], other: text}")
    sel = a.get("selected") or []
    if not isinstance(sel, list) or len(sel) > 1:
        raise ValueError("“%s” takes one answer." % q["header"])
    other = assistant._text("your words", a.get("other"), 1000, False)
    labels = {o["label"]: o for o in q["options"]}
    if sel and sel[0] not in labels:
        raise ValueError("%r is not one of the choices: %s" % (
            sel[0], ", ".join(labels)))
    if not sel:
        if not other:
            raise ValueError("Pick an answer for “%s”." % q["question"])
        if not q["other"]:
            raise ValueError("Pick one of the choices (%s); write your "
                             "words with it." % ", ".join(
                                 o["label"] for o in q["options"]
                                 if not o.get("open")))
    o = labels.get(sel[0]) if sel else None
    if o is not None and o.get("open"):
        raise ValueError("“%s” only opens the task: pick another answer "
                         "when you're ready." % o["label"])
    if o is not None and o.get("text") == "required" and not other:
        raise ValueError("“%s” needs your words: write them in the box."
                         % o["label"])
    return [{"header": q["header"], "question": q["question"],
             "selected": [o["label"]] if o else [], "other": other}]


def _choice(item, clean):
    """``(option or None, label, text)`` of a one-question answer."""
    a = clean[0]
    opts = {o["label"]: o for o in item["questions"][0]["options"]}
    if a["selected"]:
        return opts.get(a["selected"][0]), a["selected"][0], a["other"]
    return None, OTHER, a["other"]


def _words(clean):
    """The answers as one line: ``Merge it`` / ``Cards; List; "my words"``."""
    bits = []
    for a in clean:
        b = ", ".join(a["selected"])
        if a["other"]:
            b = (b + ": " if b else "") + a["other"]
        bits.append(b)
    return "; ".join(bits)


def _lead_message(t, item, clean):
    return ("About task %s (%s): %s You answered: %s"
            % (t["slug"], t["title"], item["question"], _words(clean)))


_MERGE_WORD = re.compile(r"\bmerge\b", re.I)
_NOT_WORD = re.compile(r"\b(not|no|never|don'?t|do not|won'?t|without|"
                       r"hold|wait)\b", re.I)


def says_merge(label):
    """True when a choice's label says to merge (``Merge it``, ``Accept
    and merge``, ``Merge the fix, keep the text``) and doesn't say not to
    (``Don't merge yet``, ``Not yet``)."""
    label = label or ""
    return bool(_MERGE_WORD.search(label)) and not _NOT_WORD.search(label)


def _answer_says_merge(item, clean, opt):
    """Whether the user's answer is an instruction to merge: "Merge it" on
    "Merge this?", or a picked choice of a question asked with ``pm task
    ask`` whose label says to merge. Your own words ("Other") never
    count: the asker reads them."""
    if item["kind"] == "review":
        return opt is not None and opt["label"] == "Merge it"
    if item["kind"] != "ask":
        return False
    picked = [s for a in clean for s in a["selected"]]
    return any(says_merge(s) for s in picked) and \
        not any(_NOT_WORD.search(s) for s in picked)


def branch_head(conn, project, branch, hint=None):
    """The commit ``branch`` points at in ``project``'s repository, or
    None (no repository found, no such branch, git failed)."""
    try:
        from pmtool import gitlinks, gitops
        root = gitlinks.repo_for(conn, project, hint)
        if not root:
            return None
        p = gitops._git(root, ["rev-parse", "--verify", "--quiet",
                               "refs/heads/%s^{commit}" % branch],
                        check=False, timeout=10)
        sha = (p.stdout or "").strip()
        return sha if p.returncode == 0 and sha else None
    except Exception:  # noqa: BLE001 - unknown: asked again
        return None


def merge_answered(conn, project, t, ans, now, hint=None):
    """True when ``ans`` (the task's latest answer, :func:`replay`) already
    told whoever asked to merge this very branch state, so "Merge this?"
    isn't asked again: it said to merge, it was given less than
    :data:`MERGE_ANSWER_MINUTES` ago, the branch head was known then and
    is the same now. New commits (or a head that can't be read) and the
    question is asked again."""
    if ans is None:
        return False
    d = ans["data"] or {}
    if not d.get("merge") or not d.get("head"):
        return False
    branch = t.get("branch") or "pm/" + t["slug"]
    if d.get("branch") != branch:
        return False
    if _minutes(ans["ts"], now) > MERGE_ANSWER_MINUTES:
        return False
    return branch_head(conn, project, branch, hint) == d["head"]


@db.atomic
def _answer_task(conn, project, item, clean, writer, confirm, hint=None,
                 files=(), image_ids=None):
    """``image_ids``: the item's draft images picked on the board, which
    become the answer's. ``files``: images the user attached at a terminal
    (``pm task answer --image``,
    :func:`pmtool.image_delivery.store_user_files`). Both are attached to
    the answer's event (and the lead's message) in this transaction."""
    t = db.get_task(conn, project, item["task"]["slug"])
    if t is None or t["updated"] != item["task"]["updated"]:
        raise Stale("task %s changed while you answered: look at it "
                         "again" % item["task"]["slug"])
    by, squad = item["asker"]["who"], item["asker"]["squad"]
    if item["kind"] == "ask":
        eff, said = _effect_for_ask(t, state_of(conn, project, t)["ask"]), \
            item["other_said"]
        choice, text, opt = _words(clean), "", None
        keep = False
    else:
        opt, choice, text = _choice(item, clean)
        if opt is None:
            eff, said, keep = {"owner": PM}, item["other_said"], False
        else:
            eff, said, keep = dict(opt["effect"]), opt["said"], \
                bool(opt.get("keep"))
            if opt.get("confirm") and not confirm:
                raise NeedsConfirm(opt["confirm"])
    if keep and image_ids:
        from pmtool import images
        raise images.Refused(KEEP_NO_IMAGES)
    if files and keep:
        from pmtool import image_delivery
        raise ValueError(image_delivery.KEEP)
    if t["status"] == "blocked" and eff.get("owner") == PM and \
            "status" not in eff:
        eff["status"] = "backlog"  # never left blocked by the PM: unblocked
    prev = {"status": t["status"], "owner": t["owner"],
            "notes": t.get("notes") or ""}
    if item["kind"] in ("blocked", "escalation") and opt is not None and \
            opt.get("text") == "required":
        words = text  # "Answer it": your words are the answer
        line = "Your answer: %s" % words
    else:
        words = choice + (": %s" % text if text else "")
        line = "Your answer to “%s”: %s" % (item["question"][:120], words)
    fields = dict(eff)
    if not keep:
        fields["notes"] = (prev["notes"] + "\n" if prev["notes"] else "") + \
            line
    t2 = db.update_task(conn, project, t["slug"], writer=writer,
                        log_extra={"via": ANSWER}, **fields) \
        if fields else t
    reader = None if keep else (LEAD if by == LEAD else PM)
    # An answer that says to merge is tied to the branch head it was
    # given for (:func:`merge_answered`): a later branch state is asked
    # about again.
    merge = _answer_says_merge(item, clean, opt)
    branch = t.get("branch") or "pm/" + t["slug"]
    head = branch_head(conn, project, branch, hint) if merge else None
    msg = None
    if reader == LEAD:
        from pmtool import squad_messages as sm
        msg = sm.say(conn, project, squad, _lead_message(t, item, clean),
                     by=sm.YOU, writer=writer)["id"]
    data = {
        "ask": item.get("ask_id"), "kind": item["kind"], "by": by,
        "squad": squad, "reader": reader, "question": item["question"],
        "answers": clean, "choice": choice, "text": text, "words": words,
        "said": said,
        "keep": keep, "effect": eff, "prev": prev, "message": msg,
        "merge": merge, "branch": branch if merge else None, "head": head}
    if image_ids or files:
        data["images"] = list(image_ids or ()) + [f["id"] for f in files]
    eid = db._log(conn, project, "task_answer", t["id"], data)
    out = {"task": t2, "answer": eid, "said": said, "reader": reader,
           "squad": squad, "message": msg, "choice": words, "images": []}
    if image_ids or files:
        from pmtool import image_delivery, images
        if image_ids:
            # The drafts of this item become the answer's, in this
            # transaction (a refused id rolls the whole answer back).
            images.attach_drafts(conn, project, item["key"], image_ids,
                                 "task_answer", task_id=t["id"],
                                 event_id=eid, squad_message_id=msg)
        for pos, f in enumerate(files, len(image_ids or ())):
            images.add_attached(conn, project, f, "you", "task_answer",
                                position=pos, task_id=t["id"],
                                event_id=eid, squad_message_id=msg)
        out["images"] = [image_delivery.shape(r)
                         for r in images.of_event(conn, eid)]
    return out


def answer(conn, project, key, answers, writer=_USER,
           confirm=False, hint=None, db_path=None, seen=None, files=(),
           images=None):
    """Answer the item ``key`` (``task:SLUG``, ``squad:NAME`` or
    ``request:ID``) with ``answers`` (``[{selected: [label], other}]``, one
    per question) and its images: ``images`` (the ids of the item's
    drafts, in order, from the board) and ``files`` (images stored for a
    terminal answer, :func:`pmtool.image_delivery.store_user_files`; the
    caller discards them when this raises). A squad round's images tie to
    its answer message, a request's to its ``answers`` message
    (:mod:`pmtool.answer_images`); a read-only setup item takes none (it
    can't be answered). Returns ``{key, kind, said, reader, images (the
    answer's images, agent shape), ...}``. Raises KeyError (nothing waits
    as ``key``), ValueError (a bad
    answer; :class:`pmtool.images.Refused` for an image that isn't one of
    the item's drafts) or :class:`NeedsConfirm`."""
    from pmtool import text_mask
    if isinstance(key, str) and key.startswith(SKILL_PREFIX):
        return _answer_skill(conn, project, key, answers, writer, confirm,
                             hint, seen, files, images)
    item = find(conn, project, key, hint, db_path)
    if item.get("read_only"):
        from pmtool import squad_setup
        raise ValueError(squad_setup.refusal(item))
    if seen and item["kind"] in TASK_KINDS and (
            seen.get("ask_id") != item.get("ask_id") or
            seen.get("updated", item["task"]["updated"]) !=
            item["task"]["updated"]):
        raise Stale("the question on %s changed since you saw it: look at "
                    "it again" % item["task"]["slug"])
    clean = _check_answers(item, answers)
    if item["kind"] == "squad":
        # The images tie to the answer message (pmtool/answer_images.py).
        from pmtool import image_delivery, squad_messages as sm
        from pmtool import images as store
        m = sm.answer(conn, project, item["squad"], clean_for(clean),
                      by=sm.YOU, writer=writer, images=images, files=files)
        shots = [image_delivery.shape(r)
                 for r in store.of_squad_message(conn, m["id"])] \
            if images or files else []
        return {"key": key, "kind": "squad", "said": item["other_said"],
                "reader": LEAD, "squad": item["squad"], "message": m["id"],
                "choice": _words(clean), "images": shots}
    if item["kind"] == "request":
        from pmtool import assistant
        got = assistant.answer(conn, project, item["request"],
                               clean_for(clean), hint, db_path,
                               images=images, files=files)
        return {"key": key, "kind": "request", "said": item["other_said"],
                "reader": "assistant", "choice": _words(clean),
                "message": got["message"], "images": got["images"]}
    out = _answer_task(conn, project, item, clean, writer, confirm, hint,
                       files=files, image_ids=images)
    out.update(key=key, kind=item["kind"])
    return out


SKILL_PREFIX = "skill:"
SKILL_STALE = "This question has changed."


def _answer_skill(conn, project, key, answers, writer, confirm, hint, seen,
                  files, images):
    """A saved job run's question (docs/skill-board.md, section 6): one
    written answer, no choice, image or confirmation. The run's validator
    applies the UTF-8 byte limit (``skill_runtime.ANSWER_BYTES``) and starts the
    run's second segment. A stale or repeated answer is :class:`Stale`."""
    from pmtool import skill_runtime, skills
    run = key[len(SKILL_PREFIX):]
    if not run.isdigit() or run.startswith("0"):
        raise KeyError("nothing waits on you as %r in %s" % (key, project))
    if images or files:
        raise ValueError("A saved job's question takes no images.")
    if confirm:
        raise ValueError("A saved job's question needs no confirmation.")
    if isinstance(answers, dict) and "answers" in answers:
        answers = answers["answers"]
    if isinstance(answers, dict):
        answers = [answers]
    if not (isinstance(answers, list) and len(answers) == 1 and
            isinstance(answers[0], dict) and
            not answers[0].get("selected")):
        raise ValueError("Write your answer in the box.")
    ask = (seen or {}).get("ask_id")
    if type(ask) is not int:
        raise Stale(SKILL_STALE)
    try:
        out = skill_runtime.answer(conn, project, int(run), {
            "ask_id": ask, "text": answers[0].get("other")}, writer, hint)
    except skill_runtime.Stale:
        raise Stale(SKILL_STALE) from None
    except KeyError:
        raise Stale(SKILL_STALE) from None
    except skills.Invalid as e:
        raise ValueError(str(e)) from None
    return {"key": key, "kind": "skill", "said": skill_runtime.ANSWER_SAID,
            "reader": "skill", "choice": None, "images": 0,
            "run": out["id"]}


def clean_for(clean):
    return [{"selected": a["selected"], "other": a["other"]} for a in clean]


# ---------------------------------------------------------------- undo

@db.atomic
def undo(conn, project, slug, writer=_USER):
    """Take back the last answer on task ``slug`` while its reader hasn't
    read it and nobody changed the task since: the task's status, owner
    and notes go back, and a question that was asked is open again."""
    from pmtool import text_mask
    t = db.get_task(conn, project, slug)
    if t is None:
        raise KeyError("no task %r in project %r" % (slug, project))
    st = state_of(conn, project, t)
    ans = st["answer"]
    if ans is None:
        raise ValueError("task %s has no answer to take back" % slug)
    d = ans["data"]
    if ans["acted"]:
        raise ValueError("task %s changed after you answered: it can't be "
                         "taken back now" % slug)
    if d.get("reader") == LEAD and _lead_read(conn, project, d, {}):
        ans["read"] = True
    if ans["read"]:
        raise ValueError("%s has read your answer on %s already: it can't "
                         "be taken back; write to them instead"
                         % (asker_label(d.get("reader") or PM, d.get("squad"),
                                        True), slug))
    prev = d.get("prev") or {}
    fields = {k: prev[k] for k in ("status", "owner", "notes") if k in prev}
    db.update_task(conn, project, slug, writer=writer,
                   log_extra={"via": UNDO}, **fields)
    if d.get("reader") == LEAD:
        from pmtool import squad_messages as sm
        sm.say(conn, project, d["squad"], "Ignore my answer about task %s: "
               "I took it back, and the question is open again." % slug,
               by=sm.YOU, writer=writer)
    back = []
    if d.get("images"):
        # The answer's images are drafts of the open question again.
        from pmtool import images
        back = images.to_drafts(conn, project, ans["id"], "task:" + slug)
    eid = db._log(conn, project, "task_answer_undo", t["id"], dict({
        "answer": ans["id"], "choice": d.get("choice")},
        **({"images": len(back)} if back else {})))
    return {"task": db.get_task(conn, project, slug), "undo": eid,
            "answer": ans["id"], "reader": d.get("reader"),
            "squad": d.get("squad"), "images": back}


# ---------------------------------------------------------------- the PM's side

def unread_for_pm(conn, project):
    """The answers waiting on the PM: ``[{task, title, answer, choice,
    text, question, since, said, images, question_images}]``, oldest
    first (``images``: the answer's, ``question_images``: the question's,
    each :func:`pmtool.image_delivery.shape`). One statement when no
    answer was ever given."""
    if conn.execute("SELECT 1 FROM events WHERE project = ? AND kind = ?"
                    " LIMIT 1", (project, ANSWER)).fetchone() is None:
        return []
    evs = _task_events(conn, project)
    tasks = {t["id"]: t for t in db.list_tasks(conn, project)}
    out, asks = [], []
    for tid, es in evs.items():
        ans = replay(es)["answer"]
        t = tasks.get(tid)
        if ans is None or t is None or ans["read"] or ans["acted"]:
            continue  # read, or the task moved since: it was acted on
        d = ans["data"]
        if d.get("reader") != PM:
            continue
        out.append({"task": t["slug"], "title": t["title"],
                    "answer": ans["id"], "since": ans["ts"],
                    "question": d.get("question", ""),
                    "choice": d.get("choice", ""), "text": d.get("text", ""),
                    "words": d.get("words") or d.get("choice", ""),
                    "answers": d.get("answers", []),
                    "said": d.get("said", ""), "status": t["status"],
                    "owner": t["owner"]})
        asks.append(d.get("ask"))
    if out:
        from pmtool import image_delivery as idl
        given = idl.of_events(conn, project, [a["answer"] for a in out],
                              "task_answer")
        asked = idl.of_events(conn, project, asks, "task_ask")
        for a, ask in zip(out, asks):
            a["images"] = given.get(a["answer"], [])
            a["question_images"] = asked.get(ask, []) \
                if isinstance(ask, int) else []
    return sorted(out, key=lambda a: a["answer"])


@db.atomic
def mark_read(conn, project, answers):
    """The PM read ``answers`` (:func:`unread_for_pm` rows): one
    :data:`READ` event each."""
    for a in answers:
        tid = db.task_id(project, a["task"])
        db._log(conn, project, "task_answer_read", tid, {"answer": a["answer"],
                                           "by": PM})
    return len(answers)


def answer_words(a):
    """What the user answered, as one string (an :func:`unread_for_pm`
    row)."""
    return a.get("words") or (a["choice"] + (": %s" % a["text"]
                                              if a.get("text") else ""))


def line(a, user=None):
    """One answer as the PM reads it. The question (a worker's or a
    lead's words) and the answer (the user's) are quoted for an agent
    reader (:func:`pmtool.ref_fence.quote`); the user reads them as
    written."""
    from pmtool import ref_fence
    if user is None:
        user = ref_fence.for_user()
    from pmtool import image_delivery
    words = answer_words(a)
    return "task %s: the user answered %s: %s%s" % (
        a["task"], ref_fence.quote(a["question"], user=user, plain="“%s”"),
        ref_fence.quote(words, cap=300, user=user),
        image_delivery.count(len(a.get("images") or ())))
