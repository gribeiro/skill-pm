"""The triage queue (table ``triage``, migration v9).

Workers keep finding problems outside their task's scope ("the Sprint
picker shows on the Squads page", "this test is flaky"). Instead of each
becoming a backlog task at once, they wait here, and the PM or the user
decides:

* **accept**: a backlog task is made from it with :func:`db.add_task`
  (title, detail, priority, sprint, labels and parent can be changed;
  the sprint defaults to none, since the PM plans it; the labels are the
  item's plus ``triaged``). The item keeps the task in ``task_id`` and the
  task's notes say "From triage #N".
* **decline**: with a reason (required).
* **duplicate**: of an existing task (``task_id``); while that task is
  open, the item's detail is added to it as a comment so it isn't lost.
* **snooze**: until a UTC time or until the next planned sprint starts
  (stored as ``sprint:<name>``). A snoozed item whose time has come reads
  as ``new`` again; that is worked out on read, nothing runs in the
  background.

An item has ``source`` (who reported it: ``worker``, ``pm``, ``you``,
``qa`` or ``assistant``), ``from_task`` (the task it was found during, or
None), ``labels``, ``suggested_priority``, ``reason`` and timestamps.
``reopen`` puts a declined, duplicate or snoozed item (or an accepted one
whose task was dropped) back to ``new``. Dropping a task clears the
items' links to it (:func:`forget`); the project's items go with the
project.

Events (one per write; ``task_id`` is None unless named): ``triage_add``,
``triage_decline``, ``triage_snooze``, ``triage_reopen`` and, on the task,
``triage_accept`` and ``triage_duplicate``. Their data has ``item`` (the
id), ``title`` and ``by`` (who decided: ``pm`` from the CLI, ``you`` from
the board). Standard library only.
"""

import json
import re
from datetime import datetime, timedelta, timezone

from pmtool import comments, db  # text_mask: where triage text is written
from pmtool.sprint_label import sprint_label
from pmtool.storage import (MAX_BODY, check_choice, check_id, clean_body,
                            preview)

SOURCES = ("worker", "pm", "you", "qa", "assistant")
STATUSES = ("new", "accepted", "declined", "duplicate", "snoozed")
# Who takes a decision (the comment author on a duplicate).
DECIDERS = ("pm", "you", "worker")
OPEN = ("new", "snoozed")            # can still be decided
ACCEPT_LABEL = "triaged"
MAX_TITLE = 200
MAX_REASON = 2000
SPRINT_PREFIX = "sprint:"
_TS = "%Y-%m-%dT%H:%M:%SZ"


# ---------------------------------------------------------------- helpers

def _require_project(conn, project):
    if db.get_project(conn, project) is None:
        raise KeyError("unknown project %r" % (project,))


def _slug_of(project, tid):
    prefix = db.task_id(project, "")
    return tid[len(prefix):] if tid and tid.startswith(prefix) else tid


def clean_title(value):
    """One line of 1..200 characters (whitespace collapsed)."""
    if not isinstance(value, str):
        raise ValueError("title must be a string, got %r" % (value,))
    v = " ".join(value.split())
    if not v:
        raise ValueError("title must not be empty")
    if len(v) > MAX_TITLE:
        raise ValueError("title is too long (%d characters; max %d)"
                         % (len(v), MAX_TITLE))
    return v


def _check_priority(p):
    if p is None or p == "":
        return None
    return check_choice("priority", p, db.PRIORITIES)


def _task(conn, project, slug, what="task"):
    s = db.slugify(slug or "")
    t = db.get_task(conn, project, s) if s else None
    if t is None:
        raise KeyError("no %s %r in project %r" % (what, slug, project))
    return t


def _parse_ts(s):
    return datetime.strptime(s, _TS).replace(tzinfo=timezone.utc)


def _fmt_ts(dt):
    return dt.astimezone(timezone.utc).strftime(_TS)


def next_sprint(conn, project):
    """The first planned sprint in run order, or None
    (:func:`pmtool.db.next_planned_sprint`)."""
    return db.next_planned_sprint(conn, project)


def _due(conn, project, until, now):
    """Whether a snooze ``until`` has come: a time in the past, or a
    sprint that started (or no longer exists)."""
    if not until:
        return True
    if until.startswith(SPRINT_PREFIX):
        s = db.get_sprint(conn, project, until[len(SPRINT_PREFIX):])
        return s is None or s["status"] != "planned"
    try:
        return _parse_ts(until) <= now
    except ValueError:
        return True


def _dict(conn, row, now=None):
    d = dict(row)
    project = d["project"]
    d["labels"] = db._load_labels(d.get("labels"))
    d["stored_status"] = d["status"]
    d["woke"] = False
    if d["status"] == "snoozed" and _due(
            conn, project, d["snoozed_until"],
            now or datetime.now(timezone.utc)):
        d["status"] = "new"
        d["woke"] = True
    # list_items joins the two tasks' title and status in (``_j_*``).
    joined = {k: d.pop(k) for k in list(d) if k.startswith("_j_")}
    for col, key in (("from_task", "from_task"), ("task_id", "task")):
        tid = d.pop(col)
        d[key] = _slug_of(project, tid) if tid else None
        if "_j_%s_title" % col in joined:
            r = ({"title": joined["_j_%s_title" % col],
                  "status": joined["_j_%s_status" % col]}
                 if tid and joined["_j_%s_status" % col] is not None
                 else None)
        else:
            r = conn.execute("SELECT title, status FROM tasks WHERE id = ?",
                             (tid,)).fetchone() if tid else None
        d[key + "_title"] = r["title"] if r else None
        d[key + "_status"] = r["status"] if r else None
    return d


def _require_item(conn, project, item_id):
    item_id = check_id("triage item id", item_id)
    from pmtool import skill_source_privacy
    row = conn.execute("SELECT * FROM triage WHERE id = ? AND project = ? AND "
                       + skill_source_privacy.visible_object(conn, "triage", "triage"),
                       (item_id, project)).fetchone()
    if row is None:
        _require_project(conn, project)
        raise KeyError("no triage item %r in project %r" % (item_id, project))
    return _dict(conn, row)


def _require_open(item, action):
    if item["status"] not in OPEN:
        raise ValueError(
            "triage item #%d is %s; `pm triage reopen %d` first to %s it"
            % (item["id"], item["status"], item["id"], action))


def _set(conn, item_id, **cols):
    cols["updated"] = db.now()
    conn.execute("UPDATE triage SET %s WHERE id = ?"
                 % ", ".join("%s = ?" % k for k in cols),
                 list(cols.values()) + [item_id])


def _data(item, by, **extra):
    d = {"item": item["id"], "title": item["title"], "by": by}
    d.update({k: v for k, v in extra.items() if v is not None})
    return d


# ---------------------------------------------------------------- reading

def get_item(conn, project, item_id):
    """One item of ``project`` (KeyError if none), as a dict: ``id,
    project, title, detail, source, from_task`` (slug or None),
    ``from_task_title``, ``from_task_status``, ``labels``,
    ``suggested_priority``, ``status`` (a snoozed item that is due reads
    ``new``, with ``woke: true``), ``stored_status``, ``task`` (slug or
    None), ``task_title``, ``task_status``, ``reason``, ``snoozed_until``,
    ``created``, ``updated``."""
    from pmtool import skill_source_outputs
    item = _require_item(conn, project, item_id)
    used = skill_source_outputs.sources_used(conn, "triage", item["id"], project)
    if used:
        item["sources_used"] = used
    return item


def list_items(conn, project, status="new"):
    """Items of ``project``: ``status`` one of STATUSES (effective status),
    or None/"all" for every item. New items oldest first (a queue); the
    others most recently updated first."""
    _require_project(conn, project)
    if status in (None, "all"):
        status = None
    else:
        check_choice("status", status, STATUSES)
    now = datetime.now(timezone.utc)
    from pmtool import skill_source_privacy
    # The linked tasks' title and status joined in, not one query each.
    rows = conn.execute(
        "SELECT tr.*, f.title AS _j_from_task_title, f.status AS"
        " _j_from_task_status, t.title AS _j_task_id_title, t.status AS"
        " _j_task_id_status FROM triage tr LEFT JOIN tasks f ON f.id ="
        " tr.from_task LEFT JOIN tasks t ON t.id = tr.task_id WHERE"
        " tr.project = ? AND " + skill_source_privacy.visible_object(conn, "triage", "tr")
        + " ORDER BY tr.id", (project,)).fetchall()
    out = [_dict(conn, r, now) for r in rows]
    if out and not getattr(conn, "hide_skill_sources", False):
        from pmtool import skill_source_outputs
        sources = skill_source_outputs.project_sources(conn, "triage", project)
        for item in out:
            if item["id"] in sources:
                item["sources_used"] = sources[item["id"]]
    if status is not None:
        out = [d for d in out if d["status"] == status]
    rest = sorted((d for d in out if d["status"] != "new"),
                  key=lambda d: (d["updated"], d["id"]), reverse=True)
    return [d for d in out if d["status"] == "new"] + rest


def counts(conn, project):
    """``{status: n}`` over every status (effective)."""
    out = {s: 0 for s in STATUSES}
    for d in list_items(conn, project, None):
        out[d["status"]] += 1
    return out


def new_count(conn, project):
    """How many items wait to be triaged (``pm status``'s ``triage.new``)."""
    if db.get_project(conn, project) is None:
        return 0
    return counts(conn, project)["new"]


# ---------------------------------------------------------------- writing

def add_item(conn, project, title, detail, source="pm", from_task=None,
             labels=(), priority=None, writer=None):
    """File a finding; returns the item. ``from_task``: the slug of the
    task it was found during (must exist). ValueError for bad input.
    ``writer``: who wrote the title and detail (:mod:`pmtool.text_mask`;
    None: an agent, masked)."""
    from pmtool import text_mask
    _require_project(conn, project)
    title = text_mask.prepare(conn, writer, clean_title(title))
    detail = text_mask.prepare(conn, writer,
                               clean_body("detail", detail, MAX_BODY))
    check_choice("source", source, SOURCES)
    labels = db.clean_labels(labels)
    priority = _check_priority(priority)
    frm = _task(conn, project, from_task, "task") if from_task else None
    ts = db.now()
    with conn:
        cur = conn.execute(
            "INSERT INTO triage (project, title, detail, source, from_task,"
            " labels, suggested_priority, created, updated)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (project, title, detail, source, frm["id"] if frm else None,
             json.dumps(labels), priority, ts, ts))
        iid = cur.lastrowid
        db._log(conn, project, "triage_add", None, {
            "item": iid, "title": title, "source": source,
            "from": frm["slug"] if frm else None, "priority": priority,
            "labels": labels, "preview": preview(detail)})
    return get_item(conn, project, iid)


def _free_slug(conn, project, base):
    base = db.slugify(base) or "triage"
    slug, n = base, 2
    while db.get_task(conn, project, slug) is not None:
        suffix = "-%d" % n
        slug = base[:48 - len(suffix)].strip("-") + suffix
        n += 1
    return slug


@db.atomic
def accept(conn, project, item_id, slug=None, title=None, detail=None,
           priority=None, sprint=None, labels=None, parent=None, by="pm",
           writer=None):
    """Make a backlog task from the item; returns ``{item, task}``.

    ``title``/``detail`` default to the item's; ``priority`` to its
    suggested priority, else P2; ``sprint`` to none (unscheduled);
    ``labels`` (None: the item's) always get ``triaged``; ``parent`` makes
    it a sub-task. ``slug`` defaults to one made from the title (with a
    number added if taken); a given slug that is taken is a ValueError.
    ``writer``: who wrote ``title``/``detail`` (:mod:`pmtool.text_mask`;
    None: an agent, masked)."""
    check_choice("by", by, DECIDERS)
    item = _require_item(conn, project, item_id)
    _require_open(item, "accept")
    title = clean_title(item["title"] if title is None else title)
    detail = item["detail"] if detail is None else clean_body(
        "detail", detail, MAX_BODY, allow_empty=True)
    priority = _check_priority(priority) or item["suggested_priority"] or "P2"
    labels = db.clean_labels(list(item["labels"] if labels is None
                                  else db.clean_labels(labels))
                             + [ACCEPT_LABEL])
    if slug:
        slug = db.slugify(slug)
        if not slug:
            raise ValueError("invalid slug")
        if db.get_task(conn, project, slug) is not None:
            raise ValueError("task %r already exists in project %r; pick "
                             "another slug" % (slug, project))
    else:
        slug = _free_slug(conn, project, title)
    from pmtool import relations  # relations imports db
    if parent:
        relations.check_parent(conn, project, None, parent)
    db._check_task_sprint(conn, project, sprint)  # fail before adding
    t = db.add_task(conn, project, slug, title, detail=detail,
                    priority=priority, sprint=sprint or None, labels=labels,
                    source="local-board" if by == "you" else None,
                    via="triage_accept", writer=writer)
    if parent:
        t = relations.set_parent(conn, project, t["slug"], parent)
    note = "From triage #%d" % item["id"]
    if item["from_task"]:
        note += " (found during %s)" % item["from_task"]
    with conn:
        conn.execute("UPDATE tasks SET notes = ?, updated = ? WHERE id = ?",
                     (note, db.now(), t["id"]))
        _set(conn, item["id"], status="accepted", task_id=t["id"],
             snoozed_until=None)
        db._log(conn, project, "triage_accept", t["id"],
                _data(item, by, task=t["slug"]))
    return {"item": get_item(conn, project, item["id"]),
            "task": db.get_task(conn, project, t["slug"])}


@db.atomic
def decline(conn, project, item_id, reason, by="pm", writer=None):
    """Decline the item; ``reason`` is required. Returns the item.
    ``writer``: who wrote the reason (:mod:`pmtool.text_mask`)."""
    from pmtool import text_mask
    check_choice("by", by, DECIDERS)
    reason = text_mask.prepare(conn, writer, clean_body(
        "reason", reason if reason is not None else "", MAX_REASON))
    item = _require_item(conn, project, item_id)
    _require_open(item, "decline")
    with conn:
        _set(conn, item["id"], status="declined", reason=reason,
             snoozed_until=None)
        db._log(conn, project, "triage_decline", None,
                _data(item, by, reason=preview(reason)))
    return get_item(conn, project, item["id"])


@db.atomic
def duplicate(conn, project, item_id, task_slug, by="pm", writer=None):
    """Mark the item a duplicate of task ``task_slug``. While that task is
    open (not done), the item's detail is added to it as a comment by
    ``by``. Returns ``{item, task, comment}`` (comment None if not added)."""
    check_choice("by", by, DECIDERS)
    item = _require_item(conn, project, item_id)
    _require_open(item, "mark as a duplicate")
    t = _task(conn, project, task_slug)
    comment = None
    if t["status"] != "done":
        body = "From triage #%d: %s" % (item["id"], item["title"])
        if item["from_task"]:
            body += " (found during %s)" % item["from_task"]
        if item["detail"]:
            body += "\n\n" + item["detail"]
        comment = comments.add_comment(conn, project, t["slug"],
                                       body[:MAX_BODY], author=by,
                                       via="triage_duplicate",
                                       writer=writer)
    with conn:
        _set(conn, item["id"], status="duplicate", task_id=t["id"],
             snoozed_until=None)
        db._log(conn, project, "triage_duplicate", t["id"],
                _data(item, by, task=t["slug"],
                      comment=comment["id"] if comment else None))
    return {"item": get_item(conn, project, item["id"]),
            "task": db.get_task(conn, project, t["slug"]),
            "comment": comment}


_REL_RE = re.compile(r"^(\d+)\s*(m|min|h|d|w)$")


def parse_until(conn, project, text, now=None):
    """The stored ``snoozed_until`` for ``text``: ``next-sprint`` (the
    first planned sprint: ``sprint:<name>``), a UTC time
    (``2026-12-01T09:00:00Z``), a local date (``2026-12-01``: 09:00 that
    day), ``tomorrow`` (09:00 local) or a duration (``90m``, ``4h``,
    ``2d``, ``1w``). It must be in the future. ValueError otherwise."""
    now = now or datetime.now(timezone.utc)
    s = str(text or "").strip().lower()
    if not s:
        raise ValueError("--until must not be empty")
    if s in ("next-sprint", "next sprint", "sprint"):
        sp = next_sprint(conn, project)
        if sp is None:
            raise ValueError("no planned sprint to snooze until; pass a "
                             "time instead")
        return SPRINT_PREFIX + sp["name"]
    local = now.astimezone()
    m = _REL_RE.match(s)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        mins = {"m": 1, "min": 1, "h": 60, "d": 1440, "w": 10080}[unit] * n
        dt = now + timedelta(minutes=mins)
    elif s == "tomorrow":
        dt = (local + timedelta(days=1)).replace(hour=9, minute=0, second=0,
                                                 microsecond=0)
    elif re.match(r"^\d{4}-\d\d-\d\d$", s):
        try:
            d = datetime.strptime(s, "%Y-%m-%d")
        except ValueError:
            raise ValueError("invalid date %r" % (text,)) from None
        dt = d.replace(hour=9).astimezone()  # local 09:00
    else:
        try:
            dt = _parse_ts(str(text).strip().upper())
        except ValueError:
            raise ValueError(
                "--until takes a UTC time (2026-12-01T09:00:00Z), a date "
                "(2026-12-01), tomorrow, a duration (4h, 2d) or next-sprint;"
                " got %r" % (text,)) from None
    if dt <= now:
        raise ValueError("snooze time %s is not in the future" % _fmt_ts(dt))
    return _fmt_ts(dt)


@db.atomic
def snooze(conn, project, item_id, until, by="pm"):
    """Snooze the item until ``until`` (see :func:`parse_until`; a stored
    value from it is accepted as is). Returns the item."""
    check_choice("by", by, DECIDERS)
    item = _require_item(conn, project, item_id)
    _require_open(item, "snooze")
    value = parse_until(conn, project, until)
    with conn:
        _set(conn, item["id"], status="snoozed", snoozed_until=value)
        db._log(conn, project, "triage_snooze", None,
                _data(item, by, until=value))
    return get_item(conn, project, item["id"])


@db.atomic
def reopen(conn, project, item_id, by="pm"):
    """Put the item back to ``new``. An accepted item whose task still
    exists can't be reopened (work on the task, or drop it first)."""
    check_choice("by", by, DECIDERS)
    item = _require_item(conn, project, item_id)
    if item["stored_status"] == "new":
        return item
    if item["status"] == "accepted" and item["task"]:
        raise ValueError("triage item #%d became task %s; work on that task"
                         " (or drop it) instead of reopening the item"
                         % (item["id"], item["task"]))
    with conn:
        _set(conn, item["id"], status="new", task_id=None, reason="",
             snoozed_until=None)
        db._log(conn, project, "triage_reopen", None,
                _data(item, by, was=item["stored_status"]))
    return get_item(conn, project, item["id"])


# ---------------------------------------------------------------- delete

def forget(conn, task):
    """Inside ``db.delete_task``'s transaction: clear the triage items'
    links to ``task`` (the foreign keys do it too, when on). Returns
    ``{"triage_items": n}`` for the ``task_delete`` event, or ``{}``."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table'"
                        " AND name = 'triage'").fetchone():
        return {}
    tid = task["id"]
    n = conn.execute("UPDATE triage SET from_task = NULL WHERE from_task = ?",
                     (tid,)).rowcount
    n += conn.execute("UPDATE triage SET task_id = NULL WHERE task_id = ?",
                      (tid,)).rowcount
    return {"triage_items": n} if n else {}


# ---------------------------------------------------------------- text

def fmt_item(d):
    """One line for ``pm triage list``. An agent reads the title, the
    reason and the names someone wrote quoted (pmtool/ref_fence.py)."""
    from pmtool import ref_fence
    bits = [ref_fence.name(d["source"])]
    if d["from_task"]:
        bits.append("from " + d["from_task"])
    if d["labels"]:
        bits.append("labels: " + ",".join(d["labels"]))
    if d["status"] == "accepted":
        bits.append("task " + (d["task"] or "(dropped)"))
    elif d["status"] == "duplicate":
        bits.append("duplicate of " + (d["task"] or "(dropped task)"))
    elif d["status"] == "declined":
        bits.append("declined: " + ref_fence.quote(d["reason"], 200))
    elif d["status"] == "snoozed":
        bits.append("until " + until_text(d["snoozed_until"]))
    elif d["woke"]:
        bits.append("back from snooze")
    return "#%d [%s] %s  %s  (%s)" % (d["id"], d["suggested_priority"] or "--",
                                      d["status"],
                                      ref_fence.quote(d["title"], 200),
                                      "; ".join(bits))


def until_text(until):
    if until and until.startswith(SPRINT_PREFIX):
        from pmtool import ref_fence
        return "%s starts" % sprint_label(
            ref_fence.name(until[len(SPRINT_PREFIX):]), lower=True)
    return until or "?"


def fmt_full(d):
    """Lines for ``pm triage show``. An agent reads the reason and the
    detail inside one reference-data fence."""
    from pmtool import ref_fence
    lines = [fmt_item(d), "  reported by: %s, %s" % (
        ref_fence.name(d["source"]), d["created"])]
    if d["from_task"]:
        lines.append("  found during: %s (%s)" % (
            d["from_task"], ref_fence.quote(d["from_task_title"], 200)))
    if d["suggested_priority"]:
        lines.append("  suggested priority: %s" % d["suggested_priority"])
    long = ["  reason: %s" % d["reason"]] if d["reason"] else []
    long.append("  detail: %s" % d["detail"])
    lines.append(ref_fence.block(
        "  The item's %s" % ("reason and detail" if d["reason"]
                             else "detail"), "\n".join(long),
        "what the reporter and the PM wrote"))
    return "\n".join(lines)
