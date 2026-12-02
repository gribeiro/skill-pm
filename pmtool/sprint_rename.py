"""Renaming a sprint: ``pm sprint rename OLD NEW`` (sprint_rename_cli) and
``POST /api/sprints/<project>/<sprint>/rename`` (the board).

A sprint's name is its identity: ``tasks.sprint`` and every other place
below hold the name, not the row id (``docs/storage.md``). A rename works
on any status (planned, active or closed) and changes, in one write
transaction (:func:`pmtool.db.write_tx`):

* columns that hold the name: ``sprints.name``, ``tasks.sprint`` (archived
  tasks too), ``sprint_updates.sprint`` (its foreign key also follows on
  its own: ``ON UPDATE CASCADE``), ``roadmap_items.sprint``,
  ``insight_runs.sprint``;
* stored keys built from it: a triage item snoozed until it starts
  (``snoozed_until`` = ``sprint:NAME``) and the inbox's read mark of its
  merged tasks (``sprint:<name>:merged``, :func:`pmtool.inbox_feed.
  rollup_key`);
* JSON that names it (:class:`Rewriter`): saved views' ``sprint``, the
  retros of every sprint of the project (``sprint``, ``carried_to``), a
  goal request's plan (``request_messages``: ``{kind: plan, sprint}``),
  Insights receipts and trends, and **events' data** (see below);
* the text pm generated around the name, when it is still exactly that
  text: a QA task's title (``QA of NAME``, ``Full QA regression after
  NAME``) and the goal of the sprint QA made for it (``QA of NAME, then
  the next increment``). Other free text (task titles and details,
  comments, the roadmap's thread, kb pages, update bodies) is left alone.

Events are rewritten, as ``pm project rename`` rewrites them: a value
equal to OLD under a key that names a sprint (``sprint``, any key with
``sprint`` in it, ``carried_to``, ``next_was``, ``moved_from``, inside
them too: ``changes.sprint`` is ``{old, new}``) and ``until`` =
``sprint:OLD``. History is read by name (the burn-up, the retro's carry
lines, a plan's "planned as", "Undo" of a plan, QA's link), so keeping old
events under the old name would cut the sprint's history in two. The
rename itself is a ``sprint_rename`` event ``{sprint, from, to, by, rows,
events}`` (``from``/``to`` keep the names as they were; ``sprint`` follows
later renames), which the Activity feed shows. Events of an earlier sprint
of the same name that was deleted (before its last ``sprint_delete``
event) are left alone, and so are request plans written before it.

QA's link from a closed sprint to its QA task is the task's slug,
``qa-<slug of the name>``, and its report path; neither is renamed (the
task keeps its branch and runs): :func:`earlier_names` lets
:mod:`pmtool.qa` find them under the names the sprint had.

NEW goes through the same door as ``pm sprint add``
(:func:`pmtool.db._clean_sprint_name`, no control or bidi characters, no
duplicate or clashing name). OLD may be given as stored, as its one-line
form when only one sprint has it (:func:`pmtool.sprint_text.one_line`: a
name stored with ESC or a bidi control before 2026-12-01 can't be typed),
or as ``#N``, its number in ``pm sprint list``. No backup file: it is a
database-only change in one transaction, the dry run lists it first, and
renaming back undoes it. No migration. Standard library only."""

import json

from pmtool import db, sprint_text

EVENT = "sprint_rename"

# Keys in JSON whose value (or anything inside it) is a sprint's name; and
# any key with "sprint" in it.
NAME_KEYS = frozenset(("carried_to", "next_was", "moved_from"))
# Keys whose value is a prefix plus a sprint's name.
PREFIX_KEYS = {"until": "sprint:", "snoozed_until": "sprint:"}
# Keys whose value is a dict keyed by sprint names (an Insights stat
# receipt's ``values``).
MAP_KEYS = frozenset(("values",))
# The columns that hold a sprint's name: a new one must be renamed here
# too (tests/test_sprint_rename.py walks the schema for columns named
# *sprint*).
COLUMNS = ("tasks.sprint", "sprint_updates.sprint", "roadmap_items.sprint",
           "insight_runs.sprint")
# Text pm generated around a sprint's name (pmtool.qa).
GENERATED_TITLES = ("QA of %s", "Full QA regression after %s")
GENERATED_GOAL = "QA of %s, then the next increment"

# What each count is called, in the order the text lists them.
PLACES = (
    ("tasks", "tasks"),
    ("sprint_updates", "sprint updates"),
    ("roadmap_items", "roadmap goals"),
    ("views", "saved views"),
    ("request_plans", "request plans"),
    ("triage", "triage snoozes"),
    ("inbox", "inbox read marks"),
    ("insight_runs", "Insights runs"),
    ("insights", "insights and their questions"),
    ("retros", "sprint retros"),
    ("qa_titles", "QA task titles"),
    ("goals", "sprint goals QA wrote"),
    ("events", "events"),
)


def _is_name_key(key):
    return isinstance(key, str) and ("sprint" in key.lower()
                                     or key in NAME_KEYS)


class Rewriter:
    """Rewrites a sprint's name inside JSON values (see the module
    docstring for which keys); counts the values it changed in ``n``."""

    def __init__(self, old, new):
        self.old, self.new = old, new
        self.n = 0

    def value(self, v, key=None, inside=False):
        inside = inside or _is_name_key(key)
        if isinstance(v, dict):
            out = {}
            for k, x in v.items():
                if key in MAP_KEYS and k == self.old:
                    k = self.new
                    self.n += 1
                out[k] = self.value(x, k, inside)
            return out
        if isinstance(v, list):
            return [self.value(x, key if inside else None, inside) for x in v]
        if not isinstance(v, str):
            return v
        if inside and v == self.old:
            self.n += 1
            return self.new
        prefix = PREFIX_KEYS.get(key)
        if prefix and v == prefix + self.old:
            self.n += 1
            return prefix + self.new
        return v

    def text(self, raw):
        """The JSON text ``raw`` rewritten, or None when nothing changed
        (or it isn't JSON)."""
        try:
            data = json.loads(raw) if raw else None
        except ValueError:
            return None
        before = self.n
        out = self.value(data)
        if self.n == before:
            return None
        return json.dumps(out, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False)


# ---------------------------------------------------------------- OLD

def numbered(conn, project):
    """``[(number, sprint)]`` in ``pm sprint list``'s order, from 1."""
    return list(enumerate(db.list_sprints(conn, project), 1))


def resolve(conn, project, given):
    """The sprint row ``given`` means: its stored name, the name with its
    whitespace collapsed (as other sprint commands look one up), ``#N``
    (its number in ``pm sprint list``), or its one-line form when one
    sprint only has it. KeyError when none does; ValueError when the
    one-line form fits more than one."""
    given = "" if given is None else str(given)
    s = db.get_sprint(conn, project, given)
    if s is None:
        s = db.get_sprint(conn, project, " ".join(given.split()))
    if s is not None:
        return s
    rows = numbered(conn, project)
    g = given.strip()
    if g.startswith("#") and g[1:].isdigit():
        n = int(g[1:])
        for i, row in rows:
            if i == n:
                return row
        raise KeyError("no sprint number %d in project %r (pm sprint list "
                       "numbers them from 1 to %d)" % (n, project, len(rows)))
    flat = sprint_text.one_line(given)
    hits = [(i, row) for i, row in rows
            if flat and sprint_text.one_line(row["name"]) == flat]
    if len(hits) == 1:
        return hits[0][1]
    if hits:
        raise ValueError(
            "%d sprints read %s on one line; give the one you mean by its "
            "number: %s" % (len(hits), sprint_text.named(flat),
                            ", ".join("'#%d'" % i for i, _ in hits)))
    raise KeyError("no sprint %s in project %r"
                   % (sprint_text.named(given), project))


def hidden(name):
    """True when a stored name can't be typed as it is: it holds a control
    or bidi character, a line break or doubled whitespace."""
    return sprint_text.one_line(name) != name


# ---------------------------------------------------------------- NEW

def check_new(conn, project, s, new):
    """NEW through ``pm sprint add``'s door: the cleaned name, or
    ValueError (empty, reserved, no letter or digit, a secret, control or
    bidi characters, the same name, a duplicate or a clashing slug)."""
    name = db._clean_sprint_name(new)
    if sprint_text.has_unsafe(name):
        raise ValueError(sprint_text.NAME_REFUSAL)
    if name == s["name"]:
        raise ValueError("the sprint is already called %s"
                         % sprint_text.named(name))
    other = db.get_sprint(conn, project, name)
    if other is not None:
        raise ValueError("sprint %s already exists in project %r"
                         % (sprint_text.named(name), project))
    for o in db.list_sprints(conn, project):
        if o["id"] != s["id"] and db.slugify(o["name"]) == db.slugify(name):
            raise ValueError("sprint %s clashes with existing sprint %s"
                             % (sprint_text.named(name),
                                sprint_text.named(o["name"])))
    return name


# ---------------------------------------------------------------- the work

def _needles(old):
    """The name as it appears inside stored JSON (escaped or not)."""
    return (json.dumps(old), json.dumps(old, ensure_ascii=False))


def _deleted_cut(conn, project, old):
    """``(event id, ts)`` of the last ``sprint_delete`` of a sprint named
    ``old``: what came before it was another sprint's. ``(0, "")``
    when there is none."""
    row = conn.execute(
        "SELECT id, ts FROM events WHERE project = ? AND kind ="
        " 'sprint_delete' AND CASE WHEN json_valid(data) THEN"
        " json_extract(data, '$.sprint') END = ? ORDER BY id DESC LIMIT 1",
        (project, old)).fetchone()
    return (row[0], row[1]) if row else (0, "")


def _changed_json(conn, table, col, where, args, old, new, key="id"):
    """``[(key, new text)]`` for the rows of ``table`` matching ``where``
    whose JSON ``col`` names ``old``."""
    a, b = _needles(old)
    rows = conn.execute(
        'SELECT "%s", "%s" FROM "%s" WHERE %s AND (instr("%s", ?) > 0 OR'
        ' instr("%s", ?) > 0)' % (key, col, table, where, col, col),
        tuple(args) + (a, b)).fetchall()
    rw = Rewriter(old, new)
    out = []
    for k, raw in rows:
        text = rw.text(raw)
        if text is not None:
            out.append((k, text))
    return out


def _events(conn, project, old, new, cut):
    a, b = _needles(old)
    rows = conn.execute(
        "SELECT id, data FROM events WHERE project = ? AND id > ? AND"
        " (instr(data, ?) > 0 OR instr(data, ?) > 0) ORDER BY id",
        (project, cut, a, b)).fetchall()
    rw = Rewriter(old, new)
    out = []
    for eid, raw in rows:
        try:
            data = json.loads(raw) if raw else {}
        except ValueError:
            continue
        before = rw.n
        val = rw.value(data)
        if rw.n != before:
            out.append((eid, json.dumps(val, sort_keys=True)))  # as db._log
    return out


def _work(conn, project, s, new):
    """Everything to change, as ``{place: [...]}`` of rows; nothing is
    written."""
    from pmtool import inbox_feed
    old = s["name"]
    cut_id, cut_ts = _deleted_cut(conn, project, old)
    w = {}
    q = conn.execute
    w["tasks"] = [r[0] for r in q(
        "SELECT id FROM tasks WHERE project = ? AND sprint = ?",
        (project, old))]
    w["sprint_updates"] = [r[0] for r in q(
        "SELECT id FROM sprint_updates WHERE project = ? AND sprint = ?",
        (project, old))]
    w["roadmap_items"] = [r[0] for r in q(
        "SELECT id FROM roadmap_items WHERE project = ? AND sprint = ?",
        (project, old))]
    w["insight_runs"] = [r[0] for r in q(
        "SELECT id FROM insight_runs WHERE project = ? AND sprint = ?",
        (project, old))]
    w["triage"] = [r[0] for r in q(
        "SELECT id FROM triage WHERE project = ? AND snoozed_until = ?",
        (project, "sprint:" + old))]
    okey, nkey = inbox_feed.rollup_key(old), inbox_feed.rollup_key(new)
    w["inbox"] = [(okey, nkey)] if okey != nkey and q(
        "SELECT 1 FROM inbox_state WHERE project = ? AND item_key = ?",
        (project, okey)).fetchone() else []
    w["views"] = _changed_json(conn, "views", "definition", "project = ?",
                               (project,), old, new)
    w["request_plans"] = _changed_json(
        conn, "request_messages", "body",
        "created > ? AND request_id IN (SELECT id FROM requests WHERE"
        " project = ?)", (cut_ts, project), old, new)
    w["retros"] = _changed_json(conn, "sprints", "retro", "project = ?",
                                (project,), old, new)
    ins = []
    for col in ("receipts", "trend"):
        ins += [("insights", col, k, t) for k, t in _changed_json(
            conn, "insights", col, "project = ?", (project,), old, new)]
    ins += [("insight_questions", "receipts", k, t) for k, t in _changed_json(
        conn, "insight_questions", "receipts", "project = ?", (project,),
        old, new)]
    ins += [("insight_runs", "sources", k, t) for k, t in _changed_json(
        conn, "insight_runs", "sources", "project = ?", (project,), old,
        new)]
    w["insights"] = ins
    titles = [f % old for f in GENERATED_TITLES]
    w["qa_titles"] = [(r[0], GENERATED_TITLES[titles.index(r[1])] % new)
                      for r in q("SELECT id, title FROM tasks WHERE"
                                 " project = ? AND title IN (?, ?)",
                                 (project,) + tuple(titles))]
    w["goals"] = [r[0] for r in q(
        "SELECT id FROM sprints WHERE project = ? AND goal = ?",
        (project, GENERATED_GOAL % old))]
    w["events"] = _events(conn, project, old, new, cut_id)
    return w


def _counts(w):
    return {k: len(w[k]) for k, _ in PLACES if w.get(k)}


def plan(conn, project, given, new):
    """What renaming ``given`` to ``new`` would change, changing nothing:
    ``{project, from, to, status, number, counts, dry_run: True}``."""
    with db.read_tx(conn):
        s = resolve(conn, project, given)
        name = check_new(conn, project, s, new)
        w = _work(conn, project, s, name)
    return _result(conn, project, s, name, w, dry_run=True)


def _result(conn, project, s, name, w, dry_run):
    number = next((i for i, row in numbered(conn, project)
                   if row["id"] == s["id"]), None)
    return {"project": project, "from": s["name"], "to": name,
            "status": s["status"], "number": number,
            "counts": _counts(w), "dry_run": bool(dry_run)}


def rename(conn, project, given, new, by="pm"):
    """Rename sprint ``given`` (see :func:`resolve`) to ``new``, in one
    transaction with its ``sprint_rename`` event; returns :func:`plan`'s
    dict with ``dry_run`` False. ``by``: ``you`` (the board, the user at
    a terminal) or ``pm``."""
    with db.write_tx(conn):
        s = resolve(conn, project, given)
        name = check_new(conn, project, s, new)
        w = _work(conn, project, s, name)
        old, x = s["name"], conn.execute
        ts = db.now()
        x("UPDATE sprints SET name = ?, updated = ? WHERE id = ?",
          (name, ts, s["id"]))
        x("UPDATE tasks SET sprint = ? WHERE project = ? AND sprint = ?",
          (name, project, old))
        # Follows the foreign key's ON UPDATE CASCADE already; this is for
        # a connection with foreign keys off.
        x("UPDATE sprint_updates SET sprint = ? WHERE project = ? AND"
          " sprint = ?", (name, project, old))
        x("UPDATE roadmap_items SET sprint = ? WHERE project = ? AND"
          " sprint = ?", (name, project, old))
        x("UPDATE insight_runs SET sprint = ? WHERE project = ? AND"
          " sprint = ?", (name, project, old))
        x("UPDATE triage SET snoozed_until = ? WHERE project = ? AND"
          " snoozed_until = ?", ("sprint:" + name, project, "sprint:" + old))
        for okey, nkey in w["inbox"]:
            x("UPDATE OR REPLACE inbox_state SET item_key = ? WHERE"
              " project = ? AND item_key = ?", (nkey, project, okey))
        x("UPDATE sprints SET goal = ? WHERE project = ? AND goal = ?",
          (GENERATED_GOAL % name, project, GENERATED_GOAL % old))
        for table, col, rows in (("views", "definition", w["views"]),
                                 ("request_messages", "body",
                                  w["request_plans"]),
                                 ("sprints", "retro", w["retros"])):
            conn.executemany('UPDATE "%s" SET "%s" = ? WHERE id = ?'
                             % (table, col), [(t, k) for k, t in rows])
        for table, col, k, t in w["insights"]:
            x('UPDATE "%s" SET "%s" = ? WHERE id = ?' % (table, col), (t, k))
        conn.executemany("UPDATE tasks SET title = ? WHERE id = ?",
                         [(t, k) for k, t in w["qa_titles"]])
        conn.executemany("UPDATE events SET data = ? WHERE id = ?",
                         [(d, i) for i, d in w["events"]])
        _verify(conn, project, s["id"], old, name)
        out = _result(conn, project, dict(s, name=old), name, w,
                      dry_run=False)
        db._log(conn, project, EVENT, None, {
            "sprint": name, "from": old, "to": name,
            "by": "you" if by == "you" else "pm",
            "rows": {k: v for k, v in out["counts"].items()
                     if k != "events"},
            "events": out["counts"].get("events", 0)})
    return out


def _verify(conn, project, sid, old, new):
    """Inside the write: the row has the new name and no column still
    names the old one; ValueError rolls everything back."""
    row = conn.execute("SELECT name FROM sprints WHERE id = ?",
                       (sid,)).fetchone()
    if row is None or row[0] != new:
        raise ValueError("rename rolled back: the sprint row did not change")
    left = [c for c in COLUMNS
            if conn.execute('SELECT 1 FROM "%s" WHERE project = ? AND'
                            ' "%s" = ? LIMIT 1' % tuple(c.split(".")),
                            (project, old)).fetchone()]
    if left:
        raise ValueError("rename rolled back: %s still name the old sprint"
                         % ", ".join(left))
    bad = conn.execute("PRAGMA foreign_key_check").fetchall()
    if bad:
        raise ValueError("rename rolled back: foreign key check found %d "
                         "problem(s)" % len(bad))


# ---------------------------------------------------------------- history

def earlier_names(conn, project, name):
    """The names sprint ``name`` had before, newest first (its
    ``sprint_rename`` events: their ``sprint`` follows renames, ``from``
    keeps the name it had)."""
    out = []
    for (raw,) in conn.execute(
            "SELECT data FROM events WHERE project = ? AND kind = ? AND"
            " CASE WHEN json_valid(data) THEN json_extract(data, '$.sprint')"
            " END = ? ORDER BY id DESC", (project, EVENT, name)):
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        old = d.get("from") if isinstance(d, dict) else None
        if isinstance(old, str) and old != name and old not in out:
            out.append(old)
    return out


def counts_text(counts):
    """``tasks 3, sprint updates 1, events 12`` (``nothing else`` when
    only the sprint's own row changes)."""
    parts = ["%s %d" % (label, counts[k]) for k, label in PLACES
             if counts.get(k)]
    return ", ".join(parts) if parts else "nothing else names it"
