"""What the user does about an insight (insights-reactions; the contract is
``docs/insights-store.md``, section 10.2 and section 12; the design is
``docs/design/insights-2.md``, sections 5.4 and 7).

Four reactions, each on what already exists:

* **Act** (:func:`act`): an action the analyst offered is taken, with the
  board's or pm's own mechanism: ``file_task`` files a task
  (:func:`pmtool.db.add_task`, its ``task_add`` event carrying
  ``insight_run``, ``insight_key`` and ``insight_id``), ``convention``
  adds a knowledge base page tagged ``convention`` (:func:`pmtool.kb.
  add_entry`; briefs include it), ``goal`` proposes a roadmap goal as the
  user (:func:`pmtool.roadmap.add_item`), ``setting`` only records which
  setting it names (pm doesn't change settings from here: the page links
  to it). Each is recorded as an ``acted`` reaction in the same
  transaction; the read shape's ``acted[].followup`` says what became of
  it. ``pm task add --insight-run RUN --insight KEY`` files a task the
  same way (:func:`task_link`, :func:`record_task`), also from an
  insight that offers no task (recorded with no action index).
* **Dismiss** (:func:`react`, ``dismissed``): with a reason. The key and
  reason reach the next run (:func:`memory`), and a later run that raises
  the key again without ``changed`` is refused
  (:func:`pmtool.insights_store.raised_again`, in the store's add path).
* **Mark wrong** (``wrong``): the reason is appended to the knowledge base
  page :data:`CORRECTIONS` (created on first use, by the user), which
  every analyst run is given (:func:`memory_text`).
* **Undo** a dismissal or a "wrong": the insight shows again and its
  correction section is removed. What was done from it (a filed task)
  stays.

Who: the user does all four; the PM may only act (it files the tasks it
agrees with at a sprint close: "The PM filed SLUG from this"); the
analyst and every other agent are refused
(:data:`pmtool.insights_store.ALLOWED`, ``react`` and ``act``). Text:
the user's as typed (the CLI warns), an agent's masked; event data
always masked. Standard library only.
"""

import re

from pmtool import db, insights_store as st, kb, roadmap, text_mask
from pmtool.storage import clean_body, preview

CORRECTIONS = "analyst-corrections"
CORRECTIONS_TITLE = "Analyst corrections"
CORRECTIONS_TAGS = ("insights",)
CORRECTIONS_SUMMARY = (
    "Claims the user marked wrong on the Insights page, each with the "
    "user's reason in their own words. The Insights analyst reads this page "
    "on every run and must not repeat a claim corrected here.")
CORRECTIONS_HEAD = (
    "# Analyst corrections\n\n"
    "What the user marked wrong on the Insights page, in the user's own "
    "words. The Insights analyst is given this page on every run: do not "
    "repeat a claim corrected here, and do not raise its key again unless "
    "its evidence changed (then say what changed). One section per "
    "correction, oldest first. pm writes this page when the user marks an "
    "insight wrong, and removes the section when the user undoes it.\n")
CONVENTION_TAGS = ("convention", "insights")
REACTIONS = ("dismissed", "wrong", "undo")
REASON_NEEDED = {"dismissed": "say why you dismiss it (the analyst is told, "
                              "and won't raise it again unless its evidence "
                              "changes)",
                 "wrong": "say what is wrong with it (saved as a correction "
                          "the analyst reads on every run)"}
SETTINGS_HREF = "/settings"
_KEY_LINE = re.compile(r"^Key `[^`\n]*`, insight #(\d+) of run #(\d+)\.",
                       re.M)


class Refused(st.Refused):
    """This caller may not do this (exit 2, 403)."""


# ---------------------------------------------------------------- lookups

def resolve(conn, project, ref):
    """An insight id from ``ref``: ``12``, ``#12``, or a key (the newest
    finished run's insight with that key). KeyError when there is none."""
    s = str(ref).strip()
    if s.lstrip("#").isdigit():
        return st.get_insight(conn, project, int(s.lstrip("#")))["id"]
    if not st.KEY_RE.match(s):
        raise ValueError("give an insight as its number (#12) or its key, "
                         "got %r" % s[:80])
    row = conn.execute(
        "SELECT i.id FROM insights i JOIN insight_runs r ON r.id = i.run"
        " WHERE i.project = ? AND i.key = ? AND r.state = 'done' ORDER BY"
        " i.run DESC LIMIT 1", (project, s)).fetchone()
    if row is None:
        raise KeyError("no finished run has an insight with key %r" % s)
    return row[0]


def by_run_key(conn, project, run, key):
    """The insight with ``key`` in run ``run`` (KeyError otherwise)."""
    r = st.get_run(conn, project, run)
    row = conn.execute("SELECT id FROM insights WHERE run = ? AND key = ?",
                       (r["id"], str(key or "").strip())).fetchone()
    if row is None:
        raise KeyError("run #%d has no insight with key %r" % (r["id"], key))
    return st.get_insight(conn, project, row[0])


def _origin(ins):
    return "From the insight “%s” on the Insights page (key %s, " \
           "run #%d, insight #%d)." % (st_plain(ins["headline"]), ins["key"],
                                       ins["run"], ins["id"])


def st_plain(text):
    """Prose without its ``{{text|receipt}}`` marks."""
    return st.CITE_RE.sub(lambda m: m.group(1), text or "")


def _free_slug(conn, project, base, exists):
    base = db.slugify(base) or "insight"
    slug, n = base, 2
    while exists(slug):
        tail = "-%d" % n
        slug = base[:48 - len(tail)].rstrip("-") + tail
        n += 1
    return slug


def _task_exists(conn, project):
    return lambda s: db.get_task(conn, project, s) is not None


def _kb_exists(conn, project):
    return lambda s: conn.execute(
        "SELECT 1 FROM kb_entries WHERE project = ? AND slug = ?",
        (project, s)).fetchone() is not None


def _action(ins, action):
    """The action whose ``index`` is ``action`` (0-based, as the store and
    the board's routes name it; the CLI's N is ``index + 1``, see
    :func:`index_of`). None: the first one not taken yet, else the
    first."""
    acts = ins["actions"]
    if not acts:
        raise ValueError("insight #%d offers no action to take" % ins["id"])
    if action is None:
        taken = {a["action"] for a in ins["acted"]}
        return next((a for a in acts if a["index"] not in taken), acts[0])
    if isinstance(action, bool) or not isinstance(action, int) or \
            not 0 <= action < len(acts):
        raise ValueError("insight #%d has %d action(s): action must be 0 to "
                         "%d (its 0-based index)" % (ins["id"], len(acts),
                                                   len(acts) - 1))
    return acts[action]


def index_of(conn, project, insight, n):
    """The action index for the number ``n`` a person types (1 for the
    first action; None stays None), or ValueError naming the range."""
    if n is None:
        return None
    ins = st.get_insight(conn, project, insight)
    acts = ins["actions"]
    if not acts:
        raise ValueError("insight #%d offers no action to take" % ins["id"])
    if not 1 <= n <= len(acts):
        raise ValueError("insight #%d has %d action(s): N must be %s" % (
            ins["id"], len(acts), "1" if len(acts) == 1 else
            "1 to %d" % len(acts)))
    return n - 1


def draft(conn, project, insight, action=None):
    """What the action's dialog opens with: ``{insight, action, kind,
    label, fields}``. ``fields`` by kind: ``file_task`` {slug, title,
    detail, priority, labels, sprint}, ``convention`` {slug, title,
    summary, body, tags}, ``goal`` {title, goal, rationale}, ``setting``
    {field, value, href}. The detail is the insight's "What to change",
    then the action's own detail, then where it came from."""
    ins = st.get_insight(conn, project, insight)
    a = _action(ins, action)
    change = st_plain(ins["change"]).strip()
    detail = a.get("detail", "").strip()
    origin = _origin(ins)
    body = "\n\n".join(x for x in (
        "What to change. " + change if change else "", detail, origin) if x)
    if a["kind"] == "file_task":
        sp = db.active_sprint(conn, project)
        fields = {"slug": _free_slug(conn, project, a["title"],
                                     _task_exists(conn, project)),
                  "title": a["title"], "detail": body,
                  "priority": a.get("priority") or "P1",
                  "labels": list(a.get("labels") or []),
                  "sprint": sp["name"] if sp else None}
    elif a["kind"] == "convention":
        fields = {"slug": _free_slug(conn, project, "conv-" + a["title"],
                                     _kb_exists(conn, project)),
                  "title": a["title"],
                  "summary": preview(detail or change or a["title"], 600),
                  "body": body, "tags": list(CONVENTION_TAGS)}
    elif a["kind"] == "goal":
        fields = {"title": a["title"][:roadmap.TITLE_MAX],
                  "goal": "\n\n".join(x for x in (detail, change) if x)[
                      :roadmap.GOAL_MAX],
                  "rationale": origin[:roadmap.RATIONALE_MAX]}
    else:
        fields = {"field": a.get("field"), "value": a.get("value"),
                  "href": SETTINGS_HREF}
    return {"insight": ins["id"], "action": a["index"], "kind": a["kind"],
            "label": a["label"], "fields": fields}


# ---------------------------------------------------------------- acting

def _writer(by, writer):
    return (writer or text_mask.USER) if by == st.YOU else text_mask.AGENT


def _kb_prov(conn, project, by, writer, host=None):
    w = _writer(by, writer)
    # "you" only for text the user typed (kb's rule); a script run as the
    # user, with no terminal, writes as an agent.
    p = kb.provenance(conn, project, writer=w, author="you" if w ==
                      text_mask.USER else "pm" if by == st.PM else None)
    if host:
        p = kb.clean_provenance(conn, project, dict(p, host=host))
    return w, p


def _link_extra(ins):
    """The ``task_add`` event's link back to the insight (beside the
    task's own ``source``; findings use the key ``insight``)."""
    return {"insight_run": ins["run"], "insight_key": ins["key"],
            "insight_id": ins["id"]}


def _strs(name, value):
    if value is not None and not isinstance(value, str):
        raise ValueError("%s must be text" % name)
    return value


@db.atomic
def act(conn, project, insight, action=None, by=st.YOU, writer=None,
        ref=None, host=None, source=None, **fields):
    """Take action ``action`` of ``insight`` (its ``index``; None: the
    first not taken yet) and record it as ``acted``, in one transaction.
    ``ref``: link something that already exists instead (a task slug, a
    knowledge base slug, a roadmap item id, a setting name). ``fields``
    override :func:`draft`'s. ``host``: ``board`` for the board's writes;
    ``source``: the task's source (``local-board`` from the board).
    Returns ``{insight (folded), made: {kind, ...}}``."""
    st._by(by, "act")
    ins = st.get_insight(conn, project, insight)
    a = _action(ins, action)
    if ins["state"] != "open":
        raise ValueError("insight #%d is %s: undo that first" % (
            ins["id"], "dismissed" if ins["state"] == "dismissed"
            else "marked wrong"))
    if ref not in (None, ""):
        if fields:
            raise ValueError("give ref (link what exists) or the fields of "
                             "a new one, not both")
        out = st.add_reaction(conn, project, ins["id"], "acted",
                              action=a["index"], ref=ref, by=by,
                              writer=writer)
        return {"insight": out, "made": _made(out, a["index"])}
    d = draft(conn, project, ins["id"], a["index"])["fields"]
    unknown = set(fields) - set(d) - {"href"}
    if unknown:
        raise ValueError("unknown field(s) for %s: %s (use %s)" % (
            a["kind"], ", ".join(sorted(unknown)), ", ".join(sorted(d))))
    f = dict(d, **{k: v for k, v in fields.items() if v is not None})
    w = _writer(by, writer)
    if a["kind"] == "file_task":
        for k in ("slug", "title", "detail", "priority", "sprint"):
            _strs(k, f.get(k))
        t = db.add_task(conn, project, f["slug"], f["title"],
                        detail=f["detail"] or "",
                        priority=f["priority"] or "P1", owner="pm",
                        sprint=f.get("sprint") or None,
                        labels=db.clean_labels(list(f.get("labels") or [])),
                        source=source, writer=w, log_extra=_link_extra(ins))
        made_ref = t["slug"]
    elif a["kind"] == "convention":
        off = kb.off_reason(conn, project)
        if off:
            raise ValueError("the knowledge base is off (%s): turn it on to "
                             "add a convention" % off)
        w, p = _kb_prov(conn, project, by, writer, host)
        e = kb.add_entry(conn, project, f["slug"], f["title"], kind="page",
                         summary=f.get("summary") or "",
                         body=f.get("body") or "",
                         tags=list(f.get("tags") or CONVENTION_TAGS),
                         writer=w, prov=p,
                         event={"insight": ins["id"],
                                "insight_key": ins["key"],
                                "insight_run": ins["run"]})
        made_ref = e["slug"]
    elif a["kind"] == "goal":
        if by != st.YOU:
            raise Refused("only the user proposes a roadmap goal from an "
                          "insight (the PM doesn't propose goals; it plans "
                          "the ones the user approved): on the board's "
                          "Insights page, or with pm insights act in a "
                          "terminal")
        item = roadmap.add_item(conn, project, f["title"],
                                goal=f.get("goal") or "",
                                rationale=f.get("rationale") or "",
                                by=roadmap.YOU, writer=w)
        made_ref = str(item["id"])
    else:
        made_ref = f.get("field")
        if not made_ref:
            raise ValueError("this action names no setting")
    out = st.add_reaction(conn, project, ins["id"], "acted",
                          action=a["index"], ref=made_ref, by=by,
                          writer=writer)
    return {"insight": out, "made": _made(out, a["index"])}


def _made(ins, index):
    for a in reversed(ins["acted"]):
        if a["action"] == index:
            f = dict(a["followup"] or {})
            if f.get("kind") == "setting":
                f["href"] = SETTINGS_HREF
            return f
    return None


def task_link(conn, project, run, key, c):
    """For ``pm task add --insight-run RUN --insight KEY``: checks that
    the caller ``c`` (:func:`pmtool.insights_store.caller`) may record it
    and that the insight can take it, before anything is written.
    Returns ``{insight, action, by, extra}`` (``extra``: the task_add
    event's link)."""
    by = st.check(c, project, "act")
    if key in (None, ""):
        raise ValueError("--insight-run RUN goes with --insight KEY (the "
                         "insight's key in that run)")
    ins = by_run_key(conn, project, run, key)
    if st.get_run(conn, project, ins["run"])["state"] != "done":
        raise ValueError("run #%d isn't finished: only the insights of a "
                         "finished run can be acted on" % ins["run"])
    if ins["state"] != "open":
        raise ValueError("insight #%d (%s) is %s: undo that first" % (
            ins["id"], ins["key"], "dismissed" if ins["state"] ==
            "dismissed" else "marked wrong"))
    tasks = [a for a in ins["actions"] if a["kind"] == "file_task"]
    taken = {a["action"] for a in ins["acted"]}
    a = next((x for x in tasks if x["index"] not in taken),
             tasks[0] if tasks else None)
    # An insight that offers no task (only "Add as a convention", say)
    # still takes one: recorded with no action index, as the caller's own
    # ("The PM filed SLUG from this").
    return {"insight": ins["id"], "action": a["index"] if a else None,
            "by": by, "extra": _link_extra(ins)}


def record_task(conn, project, link, slug, writer=None):
    """The ``acted`` reaction for a task :func:`task_link` allowed (call
    it in the task's write transaction)."""
    return st.add_reaction(conn, project, link["insight"], "acted",
                           action=link["action"], ref=slug, by=link["by"],
                           writer=writer)


# ---------------------------------------------------------------- reacting

@db.atomic
def react(conn, project, insight, kind, text="", by=st.YOU, writer=None,
          host=None):
    """Dismiss (``dismissed``, a reason required), mark wrong (``wrong``,
    what is wrong required; appended to :data:`CORRECTIONS`) or ``undo``
    either (its correction section removed). Returns ``{insight (folded),
    corrections: {slug, added|removed} or None, kept: [what was done from
    it, which undo leaves]}``."""
    if kind not in REACTIONS:
        raise ValueError("reaction must be one of %s" % ", ".join(REACTIONS))
    st._by(by, "react")
    ins = st.get_insight(conn, project, insight)
    text = clean_body("reason", text or "", st.TEXT_MAX, allow_empty=True)
    text = text.strip()
    if kind in REASON_NEEDED and not text:
        raise ValueError(REASON_NEEDED[kind])
    corrections = None
    if kind == "wrong":
        if ins["state"] != "open":
            raise ValueError("insight #%d is %s: undo that first" % (
                ins["id"], "dismissed" if ins["state"] == "dismissed"
                else "marked wrong"))
        _append_correction(conn, project, ins, text, by, writer, host)
        corrections = {"slug": CORRECTIONS, "added": True}
        out = st.add_reaction(conn, project, ins["id"], "wrong", text=text,
                              ref=CORRECTIONS, by=by, writer=writer)
    elif kind == "undo":
        folded = ins["folded"]
        out = st.add_reaction(conn, project, ins["id"], "undo", by=by,
                              writer=writer)
        if folded and folded["kind"] == "wrong" and \
                folded.get("ref") == CORRECTIONS:
            corrections = {"slug": CORRECTIONS, "removed": _remove_correction(
                conn, project, ins, by, writer, host)}
    else:
        out = st.add_reaction(conn, project, ins["id"], "dismissed",
                              text=text, by=by, writer=writer)
    return {"insight": out, "corrections": corrections,
            "kept": out["acted"] if kind == "undo" else []}


# ---------------------------------------------------------------- corrections

def section(ins, text, at):
    """One correction, as the page holds it (and the analyst reads it)."""
    quoted = "\n".join("> " + line if line.strip() else ">"
                       for line in text.splitlines())
    return ("## %s: “%s”\n\n"
            "Key `%s`, insight #%d of run #%d. Marked wrong by the user on "
            "%s at %s UTC. What is wrong with it, in the user's words:\n\n"
            "%s\n" % (at[:10], st_plain(ins["headline"]), ins["key"],
                      ins["id"], ins["run"], at[:10], at[11:16], quoted))


def _entry(conn, project):
    row = conn.execute("SELECT slug, body, removed FROM kb_entries WHERE"
                       " project = ? AND slug = ?",
                       (project, CORRECTIONS)).fetchone()
    return dict(row) if row else None


def _append_correction(conn, project, ins, text, by, writer, host):
    w, p = _kb_prov(conn, project, by, writer, host)
    sec = section(ins, text, db.now())
    e = _entry(conn, project)
    if e is None:
        body = CORRECTIONS_HEAD + "\n" + sec
        _fits(body)
        kb.add_entry(conn, project, CORRECTIONS, CORRECTIONS_TITLE,
                     kind="page", summary=CORRECTIONS_SUMMARY, body=body,
                     tags=CORRECTIONS_TAGS, writer=w, prov=p,
                     event={"insight": ins["id"], "insight_key": ins["key"]})
        return
    if e["removed"]:
        # Marking wrong is the user's alone, so bringing the page back is
        # theirs too: the correction has to reach the analyst.
        # (by is the user, checked above; a script the user runs has no
        # terminal, so its writer is an agent's, and restoring has no text.)
        kb.restore_entry(conn, project, CORRECTIONS, writer=text_mask.USER,
                         prov={"host": host} if host else None)
    body = (e["body"] or CORRECTIONS_HEAD).rstrip("\n") + "\n\n" + sec
    _fits(body)
    kb.edit_entry(conn, project, CORRECTIONS, body=body, writer=w, prov=p)


def _fits(body):
    if len(body) > kb.MAX_PAGE_BODY:
        raise ValueError("the knowledge base page %s is full (%d characters "
                         "at most): shorten it (pm kb edit %s) and mark this "
                         "wrong again" % (CORRECTIONS, kb.MAX_PAGE_BODY,
                                          CORRECTIONS))


def _split(body):
    """``(head, [section])``: the page cut at its ``## `` headings."""
    parts = re.split(r"(?m)^(?=## )", body or "")
    return parts[0], parts[1:]


def _remove_correction(conn, project, ins, by, writer, host):
    """Remove the insight's section; False when it isn't there any more
    (the user edited the page)."""
    e = _entry(conn, project)
    if e is None or e["removed"]:
        return False
    head, secs = _split(e["body"])
    keep = []
    for s in secs:
        m = _KEY_LINE.search(s)
        if m and int(m.group(1)) == ins["id"] and \
                int(m.group(2)) == ins["run"]:
            continue
        keep.append(s)
    if len(keep) == len(secs):
        return False
    body = head.rstrip("\n") + "\n" + "".join(
        "\n" + s.strip("\n") + "\n" for s in keep)
    w, p = _kb_prov(conn, project, by, writer, host)
    kb.edit_entry(conn, project, CORRECTIONS, body=body, writer=w, prov=p)
    return True


# ---------------------------------------------------------------- the next run

def memory(conn, project):
    """What every analyst run is given about the user's reactions:
    ``{corrections: {slug, body, updated} or None, dismissed:
    [{key, state, text, at, insight, run}]}`` (the page as it is now,
    removed: None; :func:`pmtool.insights_store.dismissed_keys`)."""
    row = conn.execute("SELECT slug, body, updated, removed FROM kb_entries"
                       " WHERE project = ? AND slug = ?",
                       (project, CORRECTIONS)).fetchone()
    page = None
    if row is not None and not row["removed"]:
        page = {"slug": row["slug"], "body": row["body"],
                "updated": row["updated"]}
    return {"corrections": page,
            "dismissed": st.dismissed_keys(conn, project)}


def memory_text(conn, project):
    """:func:`memory` as the text the analyst's prompt carries (inside its
    reference-data fence; insights-analyst-run puts it there)."""
    m = memory(conn, project)
    out = ["Corrections (knowledge base page %s):" % CORRECTIONS, ""]
    out.append(m["corrections"]["body"].strip() if m["corrections"] and
               m["corrections"]["body"].strip() else "None yet.")
    out += ["", "Conclusions the user dismissed or marked wrong, newest "
                "first. Do not raise one of these keys again unless its "
                "evidence changed; to raise it, send \"changed\": what "
                "changed in its evidence since that date.", ""]
    if not m["dismissed"]:
        out.append("None.")
    for d in m["dismissed"]:
        out.append("- %s: %s on %s%s" % (
            d["key"], "dismissed" if d["state"] == "dismissed"
            else "marked wrong", (d["at"] or "?")[:10],
            ' ("%s")' % " ".join(d["text"].split()) if d["text"] else ""))
    return "\n".join(out) + "\n"
