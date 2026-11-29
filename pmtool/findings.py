"""Insights findings: what keeps going wrong, where the work gets stuck and
what it cost, as data plus one plain sentence each (``pm insights``,
``GET /api/insights/findings``). The design, the rules and what the data
cannot say are in ``docs/insights.md``; this docstring is the short form.

A finding::

    {id, kind, question, sentence, claim, detail, severity, rank, score,
     evidence: {tasks, kb, triage, requests, squads, sprints, counts,
                trail},
     action: {kind: "file_task", label, title, detail, labels, priority}
           | {kind: "ask_pm", label, question},
     followup: None | {kind: "task", ...} | {kind: "request", ...}}

``sentence`` is ``claim + "; " + detail`` (``claim + "."`` when
``detail`` is empty), so the page never splits text. ``evidence.tasks``
is most relevant first; ``evidence.trail`` is the evidence in order, for
the small drawing beside a finding (additive: nothing depends on it).
``followup`` is :mod:`pmtool.findings_followup`. ``notes`` are
``{question, text}``.

``question`` is ``wrong``, ``stuck`` or ``cost``. ``severity`` is
``high`` (something is wrong or waiting now), ``medium`` or ``low``
(history worth knowing). Findings are ordered by question, then
severity, then ``score`` (a kind's own measure of size), and ``rank``
numbers that order from 1. At most :data:`MAX_PER_QUESTION` per question
(``more: {question: n}`` says how many the cap left out); ``cap=None``
(``pm insights --all``, ``?all=1``) returns every finding, for the analyst.

"Stands out" (cost, time, waits, rework rate) means above the upper Tukey
fence of the project's own earlier values (q3 + 1.5 x IQR, on a log scale
for times and money, which are skewed); with fewer than
:data:`MIN_HISTORY` earlier values nothing is compared and a note says so.

Read-only and batched: a fixed number of statements whatever the size of
the project (tests/test_findings.py counts them at two sizes). Standard
library only.
"""

import json
import math
import re
import statistics

from pmtool import db, findings_followup, runs
from pmtool.sprint_label import sprint_label

QUESTIONS = (
    ("wrong", "What keeps going wrong"),
    ("stuck", "Where the work gets stuck"),
    ("cost", "What it cost"),
)
WINDOWS = ("sprint", "all")     # or a whole number of sprints
DEFAULT_WINDOW = "3"
MIN_HISTORY = 5         # earlier values needed before anything is compared
AT_LEAST = 2            # and a time or cost at least twice the usual
MAX_PER_QUESTION = 5
SEVERITY = {"high": 0, "medium": 1, "low": 2}
GENERIC_LABELS = ("qa", "bug", "from-user")
FLAKY_PREFIX = "Flaky test: "
SEEN_RE = re.compile(r"Seen (\d+) times?, last at (\S+)")
STOP_WORDS = {"ended_early": "ended early", "max_turns": "hit the turn cap",
              "budget": "hit the budget cap",
              "error": "ended with an error"}
EVENT_KINDS = ("status", "run_start", "run_finish", "squad_exit",
               "squad_stop", "request_message")
STATUS_WORDS = {"review": "in review", "blocked": "blocked",
                "in_progress": "in progress"}


def _clock():
    return db.now()


# ---------------------------------------------------------------- words

def _ts(text):
    d = db._parse_now_ts(text)
    return int(d.timestamp()) if d is not None else None


def _secs(a, b):
    x, y = _ts(a), _ts(b)
    return None if x is None or y is None else max(0, y - x)


def duration(seconds):
    """Plain words for a span: "40 minutes", "3 hours", "2 days"."""
    s = int(seconds or 0)
    if round(s / 60) < 60:
        return _n(max(1, round(s / 60)), "minute")
    if round(s / 3600) < 48:
        return _n(round(s / 3600), "hour")
    return _n(round(s / 86400), "day")


def money(usd):
    return "$%.0f" % usd if usd >= 10 else "$%.2f" % usd


def _n(n, word, plural=None):
    return "%d %s" % (n, word if n == 1 else (plural or word + "s"))


def _times(n):
    return {1: "once", 2: "twice"}.get(n, "%d times" % n)


def _list(items, limit=4):
    items = list(items)
    if len(items) > limit:
        return ", ".join(items[:limit]) + " and %d more" % (len(items) - limit)
    if len(items) > 1:
        return ", ".join(items[:-1]) + " and " + items[-1]
    return items[0] if items else ""


def _tasks(slugs):
    """"The task a" / "The tasks a, b and c"."""
    return ("The task " if len(slugs) == 1 else "The tasks ") + _list(slugs)


def _quote(text, limit=110):
    text = " ".join(str(text or "").split())
    if len(text) > limit:
        text = text[:limit - 1].rstrip() + "…"
    return "“%s”" % text


def _day(ts):
    """``28 Nov`` from a timestamp."""
    d = db._parse_now_ts(ts)
    return "%d %s" % (d.day, d.strftime("%b")) if d else ts


# ---------------------------------------------------------------- history

def _fence(values, log=True):
    """The upper Tukey fence of ``values`` and their median, or None with
    fewer than MIN_HISTORY usable values. ``log``: on a log scale
    (positive values only)."""
    vals = [float(v) for v in values if v is not None
            and (v > 0 if log else v >= 0)]
    if len(vals) < MIN_HISTORY:
        return None
    xs = sorted(math.log(v) if log else v for v in vals)
    q1, _, q3 = statistics.quantiles(xs, n=4, method="inclusive")
    fence = q3 + 1.5 * (q3 - q1)
    med = statistics.median(xs)
    back = math.exp if log else float
    return {"fence": back(fence), "typical": back(med), "n": len(vals)}


def stands_out(value, history, log=True):
    """``{typical, fence, n}`` when ``value`` is above the fence of
    ``history`` (see :func:`_fence`) and, on a log scale, at least
    :data:`AT_LEAST` times the typical (median) value: a history that
    barely varies has a fence just above its median, and "8% more than
    usual" is not worth a sentence. Else None."""
    if value is None or (log and value <= 0):
        return None
    f = _fence(history, log)
    if f is None or value <= f["fence"]:
        return None
    if log and value < AT_LEAST * f["typical"]:
        return None
    return f


# ---------------------------------------------------------------- reading

def _json(text):
    try:
        v = json.loads(text) if text else {}
    except ValueError:
        return {}
    return v if isinstance(v, (dict, list)) else {}


def load(conn, project):
    """Everything the findings read, in a fixed number of statements, in
    one snapshot. KeyError for an unknown project."""
    from pmtool import kb, squads
    with db.read_tx(conn):
        if db.get_project(conn, project) is None:
            raise KeyError("unknown project %r" % (project,))
        data = {"project": project}
        data["sprints"] = db.list_sprints(conn, project)
        data["tasks"] = db.list_tasks(conn, project)
        data["squads"] = squads.list_squads(conn, project)
        per_task, other = {}, []
        for r in conn.execute(
                "SELECT id, ts, task_id, kind, data FROM events WHERE"
                " project = ? AND kind IN (%s) ORDER BY id"
                % ",".join("?" * len(EVENT_KINDS)),
                (project,) + EVENT_KINDS):
            ev = {"id": r["id"], "ts": r["ts"], "kind": r["kind"],
                  "data": _json(r["data"])}
            if not isinstance(ev["data"], dict):
                ev["data"] = {}
            if r["task_id"] and r["kind"] in ("status", "run_start",
                                              "run_finish"):
                per_task.setdefault(r["task_id"], []).append(ev)
            else:
                other.append(ev)
        data["events"], data["other_events"] = per_task, other
        data["triage"] = [dict(r) for r in conn.execute(
            "SELECT id, title, detail, status, task_id, labels, created,"
            " updated FROM triage WHERE project = ? AND title LIKE ?"
            " ORDER BY id", (project, FLAKY_PREFIX + "%"))]
        data["flaky_comments"] = [dict(r) for r in conn.execute(
            "SELECT c.task_id, c.body, c.created FROM comments c JOIN tasks t"
            " ON t.id = c.task_id WHERE t.project = ? AND c.author = 'pm'"
            " AND t.title LIKE ? AND c.body LIKE ? ORDER BY c.id",
            (project, FLAKY_PREFIX + "%", FLAKY_PREFIX + "%"))]
        data["requests"] = [dict(r) for r in conn.execute(
            "SELECT id, body, status, cost_usd, created FROM requests"
            " WHERE project = ? ORDER BY id", (project,))]
        data["messages"] = [dict(r) for r in conn.execute(
            "SELECT m.id, m.request_id, m.author, m.created, CASE WHEN"
            " json_valid(m.body) THEN json_extract(m.body, '$.kind') END"
            " AS kind FROM request_messages m JOIN requests r ON r.id ="
            " m.request_id WHERE r.project = ? ORDER BY m.id", (project,))]
        data["kb"] = None
        if kb.enabled(conn, project):
            data["kb"] = _load_kb(conn, project)
        data["followups"] = findings_followup.load(conn, project)
    return data


def _load_kb(conn, project):
    """``[{slug, title, tasks, attempts: [{seq, change, task, created,
    status, outcome_at, basis}]}]`` for the live problem entries (``basis``:
    who saw the current outcome, ``claimed`` or ``observed``, None without
    one; pmtool.kb.outcome_basis): five statements."""
    entries = {r["id"]: {"slug": r["slug"], "title": r["title"],
                         "updated": r["updated"], "tasks": [],
                         "attempts": []}
               for r in conn.execute(
                   "SELECT id, slug, title, updated FROM kb_entries WHERE"
                   " project = ? AND kind = 'problem' AND removed IS NULL"
                   " ORDER BY id", (project,))}
    for r in conn.execute(
            "SELECT l.entry_id, l.task FROM kb_links l JOIN kb_entries e ON"
            " e.id = l.entry_id WHERE e.project = ? ORDER BY l.task",
            (project,)):
        if r[0] in entries:
            entries[r[0]]["tasks"].append(r[1])
    for r in conn.execute(
            "SELECT a.entry_id, a.seq, a.change, a.task, a.created,"
            " (SELECT o.status FROM kb_outcomes o WHERE o.attempt_id = a.id"
            " ORDER BY o.id DESC LIMIT 1) AS status, (SELECT o.created FROM"
            " kb_outcomes o WHERE o.attempt_id = a.id ORDER BY o.id DESC"
            " LIMIT 1) AS outcome_at FROM kb_attempts a JOIN kb_entries e"
            " ON e.id = a.entry_id WHERE e.project = ? ORDER BY a.entry_id,"
            " a.seq", (project,)):
        if r["entry_id"] in entries:
            entries[r["entry_id"]]["attempts"].append(dict(r, basis=None))
    from pmtool import kb
    for eid, att in kb.light_attempts(conn, list(entries),
                                         expected=False).items():
        basis = {a["seq"]: a["basis"] for a in att}
        for a in entries[eid]["attempts"]:
            a["basis"] = basis.get(a["seq"])
    return list(entries.values())


# ---------------------------------------------------------------- window

def _started(sprints):
    """Sprints that have started (active or closed), oldest first, each
    with ``start``/``end`` (end None while open)."""
    out = []
    for s in sprints:
        if s["status"] == "planned":
            continue
        out.append(dict(s, start=s.get("started") or s.get("created"),
                        end=s.get("closed") if s["status"] == "closed"
                        else None))
    out.sort(key=lambda s: (s["start"] or "", s["position"], s["id"]))
    return out


def parse_window(raw):
    """``"sprint"``, ``"all"`` or a whole number of sprints (as text);
    ValueError otherwise."""
    w = str(raw if raw is not None else DEFAULT_WINDOW).strip().lower()
    if w in WINDOWS:
        return w
    if w.isdigit() and int(w) >= 1:
        return str(int(w))
    raise ValueError("window must be sprint, all or a number of sprints, "
                     "got %r" % (raw,))


def pick_window(sprints, window):
    """``{kind, sprints: [names], since, label}``: the sprints the window
    covers and the time it starts (None: all time)."""
    started = _started(sprints)
    if window == "all" or not started:
        chosen = started
    elif window == "sprint":
        active = [s for s in started if s["status"] == "active"]
        chosen = active[-1:] or started[-1:]
    else:
        chosen = started[-int(window):]
    since = None if window == "all" or not chosen else chosen[0]["start"]
    if not started:
        label = "all time"
    elif window == "all":
        label = "all sprints"
    elif len(chosen) == 1:
        label = sprint_label(chosen[0]["name"])
    else:
        label = "the last %d sprints (%s to %s)" % (
            len(chosen), sprint_label(chosen[0]["name"]),
            sprint_label(chosen[-1]["name"]))
    return {"kind": window, "sprints": [s["name"] for s in chosen],
            "since": since, "label": label,
            "phrase": "so far" if not started else "in " + label}


def _in(ts, since):
    return ts is not None and (since is None or ts >= since)


# ---------------------------------------------------------------- shape

def finding(kind, question, text, severity, score, subject, tasks=(),
            kb=(), triage=(), requests=(), squads=(), sprints=(),
            counts=None, action=None, trail=None):
    """``text``: ``(claim, detail)``, the sentence's two halves (``detail``
    may be ""); ``tasks`` most relevant first; ``trail``: the evidence in
    order (``{kind, ...}``, docs/insights.md)."""
    claim, detail = text
    return {"id": "%s:%s" % (kind, subject), "kind": kind,
            "question": question, "sentence": sentence(claim, detail),
            "claim": claim, "detail": detail,
            "severity": severity, "score": round(float(score), 3),
            "rank": None,
            "evidence": {"tasks": _uniq(tasks), "kb": _uniq(kb),
                         "triage": _uniq(triage),
                         "requests": _uniq(requests),
                         "squads": _uniq(squads),
                         "sprints": _uniq(sprints),
                         "counts": counts or {}, "trail": trail},
            "action": action, "followup": None}


def sentence(claim, detail):
    """The one sentence a finding says: ``claim; detail.``"""
    return claim + ("; " + detail if detail else ".")


def note(notes, question, text):
    notes.append({"question": question, "text": text})


def _uniq(xs):
    out = []
    for x in xs:
        if x is not None and x not in out:
            out.append(x)
    return out


def file_task(title, detail="", labels=(), priority="P1"):
    return {"kind": "file_task", "label": "File a task",
            "title": title[:200], "detail": detail, "labels": list(labels),
            "priority": priority}


def ask_pm(question):
    return {"kind": "ask_pm", "label": "Ask the PM", "question": question}


# ---------------------------------------------------------------- context

class Ctx:
    """The loaded data plus what several kinds derive from it."""

    def __init__(self, data, window, now):
        self.data, self.window, self.now = data, window, now
        self.since = window["since"]
        self.tasks = data["tasks"]
        self.by_id = {t["id"]: t for t in self.tasks}
        self.by_slug = {t["slug"]: t for t in self.tasks}
        self.runs = {}
        self.status_events = {}
        for tid, evs in data["events"].items():
            self.runs[tid] = runs._pair(
                [e for e in evs if e["kind"] in (runs.START, runs.FINISH)])
            self.status_events[tid] = [e for e in evs
                                       if e["kind"] == "status"]
        self.sprints = _started(data["sprints"])

    def done_at(self, t):
        ends = [e["ts"] for e in self.status_events.get(t["id"], [])
                if e["data"].get("to") == "done"]
        return ends[-1] if ends else None

    def close_notes(self):
        """Ids of ``pm request close``'s notes (not replies)."""
        return {e["data"].get("message") for e in self.data["other_events"]
                if e["kind"] == "request_message"
                and e["data"].get("via") == "close"}


# ---------------------------------------------------------------- wrong

def bug_areas(ctx, notes):
    """QA bugs (tasks labelled qa and bug, not a parent, not a closed
    duplicate) filed in the window, grouped by area: their other labels,
    else their parent task (when it is not a QA task), else the tasks
    they are related to. An area with 2 or more bugs is a finding."""
    bugs = [t for t in ctx.tasks if {"qa", "bug"} <= set(t["labels"])
            and not t.get("children") and not db.done_duplicate(t)
            and _in(t["created"], ctx.since)]
    areas, loose = {}, 0
    for t in bugs:
        keys = [("label", x) for x in t["labels"]
                if x not in GENERIC_LABELS]
        parent = ctx.by_slug.get(t.get("parent")) if t.get("parent") else None
        if not keys and parent and "qa" not in parent["labels"]:
            keys = [("parent", parent["slug"])]
        if not keys:
            keys = [("related", s) for s in t.get("related") or ()
                    if s in ctx.by_slug
                    and "qa" not in ctx.by_slug[s]["labels"]]
        if not keys:
            loose += 1
        for k in keys:
            areas.setdefault(k, []).append(t)
    if loose:
        note(notes, "wrong",
             "%s no label, parent task or related task to group %s by "
             "area." % (_n(loose, "QA bug has", "QA bugs have"),
                        "it" if loose == 1 else "them"))
    out, seen = [], {}
    for (how, name), ts in sorted(areas.items(),
                                  key=lambda kv: (-len(kv[1]), kv[0])):
        if len(ts) < 2:
            continue
        key = frozenset(t["slug"] for t in ts)
        if key in seen:   # same bugs under another label: one finding
            seen[key]["names"].append(name)
            continue
        seen[key] = {"how": how, "names": [name], "bugs": ts}
    for g in seen.values():
        out.append(_bug_finding(ctx, g))
    return out


def _bug_finding(ctx, g):
    bugs = sorted(g["bugs"], key=lambda t: t["created"])
    open_ = [t for t in bugs if t["status"] != "done"]
    names = " and ".join(g["names"])
    where = {"label": "labelled %s" % names,
             "parent": "under the task %s" % names,
             "related": "related to %s" % names}[g["how"]]
    head = "QA found %s %s %s" % (_n(len(bugs), "bug"), where,
                                  ctx.window["phrase"])
    if open_ and len(open_) == len(bugs):
        tail = "none is fixed yet."
    elif open_:
        tail = "%s still open: %s." % (
            "1 is" if len(open_) == 1 else "%d are" % len(open_),
            _list(t["slug"] for t in open_))
    else:
        tail = "all are fixed."
    p0 = [t for t in open_ if t["priority"] == "P0"]
    severity = "high" if p0 else ("medium" if open_ else "low")
    slugs = [t["slug"] for t in bugs]
    # Most relevant first: open ones by priority, newest first within
    # one; then the fixed ones, newest first.
    newest = sorted(bugs, key=lambda t: t["created"], reverse=True)
    ranked = (sorted((t for t in newest if t["status"] != "done"),
                     key=lambda t: t["priority"])
              + [t for t in newest if t["status"] == "done"])
    trail = {"kind": "bugs", "items": [
        {"slug": t["slug"], "open": t["status"] != "done",
         "priority": t["priority"], "created": t["created"],
         "done": None if t["status"] != "done" else ctx.done_at(t)}
        for t in bugs]}
    labels = g["names"] if g["how"] == "label" else []
    if open_:
        action = file_task(
            "Look for one cause behind the %d QA bugs %s" % (len(bugs), where),
            "QA bugs %s: %s. Look for what they have in common before "
            "fixing them one by one." % (where, ", ".join(slugs)), labels)
    else:
        action = file_task(
            "Add tests that cover what QA keeps finding %s" % where,
            "QA found %d bugs %s (%s), all fixed. Add tests so the next "
            "one is caught before QA." % (len(bugs), where, ", ".join(slugs)),
            labels)
    return finding("bug_area", "wrong", (head, tail), severity,
                   len(bugs) + len(open_), "%s:%s" % (g["how"], names),
                   tasks=[t["slug"] for t in ranked],
                   counts={"bugs": len(bugs), "open": len(open_),
                           "p0": len(p0)},
                   action=action, trail=trail)


def came_back(ctx):
    """Knowledge base problems that came back after a fix: entries whose
    latest attempt did not work, with a failed attempt, or with 3 or more
    attempts; something about them (an attempt or outcome) in the
    window."""
    out = []
    for e in ctx.data["kb"] or ():
        att = e["attempts"]
        if not att:
            continue
        stamps = [a["created"] for a in att] + [a["outcome_at"] for a in att]
        if not any(_in(s, ctx.since) for s in stamps if s):
            continue
        latest = att[-1]
        st = [a["status"] or "pending" for a in att]
        failed, mixed = st.count("failed"), st.count("mixed")
        last = latest["status"] or "pending"
        # A "worked" only its author or merger saw is not settled: it
        # doesn't rank the problem lower (pmtool.kb.outcome_basis).
        claimed = last == "worked" and latest.get("basis") == "claimed"
        if not (last in ("failed", "mixed") or failed or len(att) >= 3):
            continue
        if last != "worked" and len(att) == 1 and not failed:
            continue  # one attempt still waiting on its outcome
        n_claimed = sum(1 for a in att if a["status"] == "worked"
                        and a.get("basis") == "claimed")
        n_worked = st.count("worked")
        bits = [("%d failed" % failed) if failed else None,
                ("%d mixed" % mixed) if mixed else None,
                ("%d worked" % n_worked + (
                    "" if not n_claimed else " (claimed)"
                    if n_claimed == n_worked else " (%d claimed)" % n_claimed))
                if n_worked else None]
        bits = [b for b in bits if b]
        word = {"failed": "failed", "mixed": "only partly worked",
                "worked": "worked", "unknown": "has an unknown outcome",
                "pending": "has no outcome yet"}[last]
        if claimed:
            word = "is claimed to work, not yet observed by anyone else"
        text = ("The problem %s has needed %s (%s)"
                % (_quote(e["title"], 80), _n(len(att), "attempt"),
                   ", ".join(bits) or "none checked yet"),
                "the latest, on %s, %s: %s."
                % (_day(latest["created"]), word,
                   _quote(latest["change"], 90)))
        # The newest attempt's task first, then the entry's linked tasks.
        tasks = [a["task"] for a in reversed(att) if a["task"]] \
            + list(e["tasks"])
        trail = {"kind": "attempts", "items": [
            {"seq": a["seq"], "at": a["created"],
             "outcome": a["status"] or "pending",
             "outcome_at": a["outcome_at"], "task": a["task"],
             "basis": a.get("basis")}
            for a in att]}
        if claimed:
            severity = "medium" if not failed else "high"
            action = ask_pm(
                "%s has needed %d attempts and the latest is only claimed to "
                "work (its own tests, at merge). Has QA or a later run "
                "observed it hold? Record it with `pm kb confirm %s %d`."
                % (_quote(e["title"], 80), len(att), e["slug"],
                   latest["seq"]))
        elif last == "worked":
            severity = "low" if not failed else "medium"
            action = ask_pm(
                "%s has needed %d attempts. Is the latest fix holding, or "
                "does it need a different approach?"
                % (_quote(e["title"], 80), len(att)))
        else:
            severity = "high" if last == "failed" else "medium"
            action = file_task(
                "Find a lasting fix for: %s" % e["title"],
                "Knowledge base entry %s has had %d attempts (%s); the "
                "latest %s. Read `pm kb show %s` first and try a different "
                "approach." % (e["slug"], len(att), ", ".join(bits) or
                               "none checked", word, e["slug"]))
        out.append(finding(
            "came_back", "wrong", text, severity,
            len(att) + 2 * failed + mixed, e["slug"], tasks=tasks,
            kb=[e["slug"]], counts={"attempts": len(att), "failed": failed,
                                    "mixed": mixed, "latest": last,
                                    "claimed": n_claimed},
            action=action, trail=trail))
    return out


def flaky_tests(ctx):
    """Tests reported flaky (``Flaky test: <id>`` triage items and tasks,
    with their "Seen N times" lines) seen more than once in all, last seen
    in the window."""
    tests = {}

    def rec(title):
        test = title[len(FLAKY_PREFIX):].strip()
        return tests.setdefault(test, {"seen": 0, "last": None, "items": [],
                                       "open_items": [], "tasks": [],
                                       "open_tasks": [], "done": [],
                                       "sightings": [], "dates": set()})

    def seen_in(text, default, ts):
        m = None
        for m in SEEN_RE.finditer(text or ""):
            pass
        if m is None:
            return default, ts
        return int(m.group(1)), m.group(2)

    item_tasks = set()
    for it in ctx.data["triage"]:
        labels = _json(it["labels"])
        if not isinstance(labels, list) or "flaky" not in labels:
            continue
        r = rec(it["title"])
        n, last = seen_in(it["detail"], 1, it["created"])
        r["seen"] += n
        r["items"].append(it["id"])
        r["sightings"].append(it["created"])
        r["dates"].update(x for x in (it["created"], last) if x)
        r["last"] = max(filter(None, (r["last"], last)))
        if it["status"] in ("new", "snoozed"):
            r["open_items"].append(it["id"])
        if it["task_id"]:
            item_tasks.add(it["task_id"])
    comments = {}
    for c in ctx.data["flaky_comments"]:
        comments[c["task_id"]] = c
    for t in ctx.tasks:
        if not t["title"].startswith(FLAKY_PREFIX):
            continue
        r = rec(t["title"])
        c = comments.get(t["id"])
        if c is not None:
            n, last = seen_in(c["body"], 2, c["created"])
            # A task found first counts as the second sighting: the first
            # is the item it came from, counted above when there was one.
            r["seen"] += n - 1 if t["id"] in item_tasks else n
            r["last"] = max(filter(None, (r["last"], last)))
            r["dates"].add(last)
            if t["id"] not in item_tasks:
                r["dates"].add(t["created"])
        elif t["id"] not in item_tasks:
            r["seen"] += 1
            r["last"] = max(filter(None, (r["last"], t["created"])))
            r["dates"].add(t["created"])
        r["tasks"].append(t["slug"])
        if t["status"] == "done":
            r["done"].append((ctx.done_at(t) or t["updated"], t["slug"]))
        else:
            r["open_tasks"].append(t["slug"])
    out = []
    for test, r in sorted(tests.items()):
        if r["seen"] < 2 or not _in(r["last"], ctx.since):
            continue
        fixed = max(r["done"]) if r["done"] else None
        back = (fixed is not None and not r["open_tasks"]
                and any(s > fixed[0] for s in r["sightings"]))
        if back:
            text = ("The test %s flaked again after %s fixed it on %s"
                    % (test, fixed[1], _day(fixed[0])),
                    "it has flaked %s in all, last on %s."
                    % (_times(r["seen"]), _day(r["last"])))
            action = file_task("Flaky test %s is back after %s"
                               % (test, fixed[1]),
                               "Seen %s in all, last on %s, after %s was "
                               "done." % (_times(r["seen"]), r["last"],
                                          fixed[1]), ["flaky", "test"])
            severity = "high"
        elif r["open_tasks"]:
            text = ("The test %s has flaked %s, last on %s"
                    % (test, _times(r["seen"]), _day(r["last"])),
                    "its task %s is still open." % r["open_tasks"][0])
            action = ask_pm("The test %s has flaked %s and its task %s is "
                            "still open. Can it go into this sprint?"
                            % (test, _times(r["seen"]), r["open_tasks"][0]))
            severity = "medium"
        elif r["open_items"]:
            text = ("The test %s has flaked %s, last on %s"
                    % (test, _times(r["seen"]), _day(r["last"])),
                    "it is in triage, not a task yet.")
            action = file_task("Fix flaky test %s" % test,
                               "Failed, then passed on a retry, %s; last on "
                               "%s. Triage item #%d." % (
                                   _times(r["seen"]), r["last"],
                                   r["open_items"][-1]), ["flaky", "test"])
            severity = "medium"
        else:
            continue  # declined or fixed and not seen since: nothing to do
        dates = sorted(r["dates"])
        trail = {"kind": "sightings", "items": dates, "seen": r["seen"],
                 "fixed": {"at": fixed[0], "task": fixed[1]} if fixed
                 else None,
                 "from": ctx.since or (dates[0] if dates else None),
                 "to": ctx.now}
        # Open tasks first, then the done ones, the latest fix first.
        tasks = r["open_tasks"] + [slug for _, slug in
                                   sorted(r["done"], reverse=True)]
        out.append(finding(
            "flaky_test", "wrong", text, severity, r["seen"], test,
            tasks=tasks, triage=sorted(r["items"], reverse=True),
            counts={"seen": r["seen"], "last_seen": r["last"]},
            action=action, trail=trail))
    return out


def sent_back(ctx):
    """Tasks that needed 3 or more worker runs (sent back more than
    once), one of them started in the window, with the PM's last reason
    (the verdict of a failed or abandoned run)."""
    out = []
    for t in ctx.tasks:
        rs = ctx.runs.get(t["id"]) or []
        if len(rs) < 3 or db.done_duplicate(t):
            continue
        if not any(_in(r["started"], ctx.since) for r in rs[1:]):
            continue
        bad = [r for r in rs if r["outcome"] in ("failed", "abandoned")]
        why = [r["verdict"] for r in bad if (r["verdict"] or "").strip()]
        if not why:
            why = [r["verdict"] for r in rs[:-1]
                   if (r["verdict"] or "").strip()]
        failed = sum(1 for r in bad if r["outcome"] == "failed")
        abandoned = len(bad) - failed
        parts = [("%d failed" % failed) if failed else None,
                 ("%d abandoned" % abandoned) if abandoned else None]
        parts = [p for p in parts if p]
        claim = "The task %s needed %d worker runs%s" % (
            t["slug"], len(rs), " (%s)" % ", ".join(parts) if parts else "")
        if why:
            detail = "the last reason it was sent back: %s." % _quote(
                why[-1])
        else:
            detail = "no reason for sending it back was written down."
        open_ = t["status"] != "done"
        if open_:
            action = ask_pm("The task %s has needed %d worker runs. What keeps "
                            "it from passing review?" % (t["slug"], len(rs)))
        else:
            action = ask_pm("The task %s needed %d worker runs before it passed. "
                            "Should its brief or template change so the "
                            "next one passes sooner?" % (t["slug"], len(rs)))
        trail = {"kind": "runs", "items": [
            {"run": r["run"], "started": r["started"],
             "finished": r["finished"],
             "outcome": r["outcome"] or ("running" if r["finished"] is None
                                         else "unknown")} for r in rs]}
        out.append(finding(
            "sent_back", "wrong", (claim, detail),
            "medium" if open_ else "low",
            len(rs), t["slug"], tasks=[t["slug"]], sprints=[t.get("sprint")],
            counts={"runs": len(rs), "failed": failed,
                    "abandoned": abandoned},
            action=action, trail=trail))
    return out


def rework_rate(ctx, notes):
    """A sprint of the window whose share of tasks needing more than one
    worker run stands out against the earlier sprints (each with at least
    MIN_HISTORY tasks that ran)."""
    rates = []
    for s in ctx.sprints:
        ran = [t for t in ctx.tasks if t.get("sprint") == s["name"]
               and ctx.runs.get(t["id"]) and not db.done_duplicate(t)]
        if len(ran) < MIN_HISTORY:
            rates.append((s, None, ran))
            continue
        again = [t for t in ran if len(ctx.runs[t["id"]]) > 1]
        rates.append((s, len(again) / len(ran), ran))
    out = []
    for i, (s, rate, ran) in enumerate(rates):
        if s["name"] not in ctx.window["sprints"] or rate is None:
            continue
        hist = [r for _, r, _ in rates[:i] if r is not None]
        f = stands_out(rate, hist, log=False)
        again = [t["slug"] for t in sorted(
            ran, key=lambda t: -len(ctx.runs[t["id"]]))
            if len(ctx.runs[t["id"]]) > 1]
        # At least two tasks more than a usual sprint's share would be:
        # one task more is what any sprint can have.
        if f is None or len(again) - f["typical"] * len(ran) < 2:
            continue
        typ = round(f["typical"] * 10)
        usual = ("about %d in 10" % typ) if typ else "almost none"
        text = ("In %s, %d of %d tasks needed more than one worker run, "
                "against %s in a usual sprint"
                % (sprint_label(s["name"]), len(again), len(ran), usual),
                "they were %s." % _list(again))
        trail = {"kind": "tasks", "items": [
            {"slug": t["slug"], "runs": len(ctx.runs[t["id"]]),
             "reworked": len(ctx.runs[t["id"]]) > 1}
            for t in sorted(ran, key=lambda t: (t["created"], t["slug"]))]}
        out.append(finding(
            "rework_rate", "wrong", text, "medium",
            rate / max(f["typical"], 0.05), s["name"], tasks=again,
            sprints=[s["name"]], trail=trail,
            counts={"reworked": len(again), "ran": len(ran),
                    "usual_rate": round(f["typical"], 3),
                    "history": f["n"]},
            action=ask_pm("%d of %d tasks in %s needed more than one worker "
                          "run, more than usual. What sent them back, and "
                          "what would catch it earlier?"
                          % (len(again), len(ran), sprint_label(s["name"])))))
    return out


# ---------------------------------------------------------------- stuck

def _stretches(ctx):
    """``(history, current)``: finished stretches per status ``{status:
    [seconds]}`` over every task, and each open task's current stretch
    ``[(task, status, since)]``."""
    hist, cur = {}, []
    for t in ctx.tasks:
        evs = ctx.status_events.get(t["id"], [])
        at, status = t["created"], (evs[0]["data"].get("from")
                                    if evs else t["status"]) or "backlog"
        for e in evs:
            secs = _secs(at, e["ts"])
            if secs is not None and status in STATUS_WORDS:
                hist.setdefault(status, []).append(secs)
            at, status = e["ts"], e["data"].get("to") or status
        if t["status"] in STATUS_WORDS and evs:
            cur.append((t, t["status"], at))
    return hist, cur


def _waits_on(ctx, t, status):
    if t["owner"] == "you":
        return "you", "you"
    if status == "in_progress" and t.get("squad"):
        return "squad:" + t["squad"], "the %s squad" % t["squad"]
    return "pm", "the PM"


def stuck_tasks(ctx, notes):
    """Open tasks whose time in their current status (in progress, in
    review, blocked) stands out against every finished stretch in that
    status, grouped by who they wait on: you (owner you), a squad (in
    progress in a squad) or the PM."""
    hist, cur = _stretches(ctx)
    groups = {}
    short = []
    for t, status, since in cur:
        secs = _secs(since, ctx.now)
        if _fence(hist.get(status, ())) is None:
            short.append(status)
            continue
        f = stands_out(secs, hist.get(status, ()))
        if f is None:
            continue
        who, words = _waits_on(ctx, t, status)
        g = groups.setdefault((who, status), {"words": words, "items": [],
                                              "typical": f["typical"],
                                              "n": f["n"]})
        g["items"].append((secs, t))
    if short:
        note(notes, "stuck",
             "Too little history to say how long a task usually stays %s: "
             "fewer than %d finished stretches."
             % (" or ".join(sorted({STATUS_WORDS[s] for s in short})),
                MIN_HISTORY))
    out = []
    for (who, status), g in groups.items():
        items = sorted(g["items"], key=lambda x: (-x[0], x[1]["slug"]))
        word, slugs = STATUS_WORDS[status], [t["slug"] for _, t in items]
        usual = ("a task usually spends about %s %s."
                 % (duration(g["typical"]), word))
        if len(items) == 1:
            claim = "The task %s has been %s for %s, waiting on %s" % (
                slugs[0], word, duration(items[0][0]), g["words"])
        else:
            claim = ("%d tasks have been %s far longer than usual, "
                     "waiting on %s: %s (%s), %s" % (
                         len(items), word, g["words"], slugs[0],
                         duration(items[0][0]), _list(slugs[1:], 3)))
        if who == "you":
            action = ask_pm("What do you need from me to move %s along?"
                            % _list(slugs))
        elif who.startswith("squad:"):
            action = ask_pm("%s %s been %s for %s in %s. Is its lead still "
                            "working on %s?" % (
                                _tasks(slugs), "has" if len(slugs) == 1
                                else "have", word, duration(items[0][0]),
                                g["words"],
                                "it" if len(slugs) == 1 else "them"))
        else:
            action = ask_pm("%s %s been %s for %s. What is holding %s?" % (
                _tasks(slugs), "has" if len(slugs) == 1 else "have", word,
                duration(items[0][0]), "it" if len(slugs) == 1 else "them"))
        out.append(finding(
            "stuck_task", "stuck", (claim, usual),
            "high" if who == "you" else "medium",
            items[0][0] / max(g["typical"], 1), "%s:%s" % (who, status),
            tasks=slugs, squads=[who[6:]] if who.startswith("squad:")
            else (), counts={"tasks": len(items), "longest": items[0][0],
                             "usual": round(g["typical"]),
                             "history": g["n"], "status": status},
            action=action, trail={"kind": "wait", "now": items[0][0],
                                  "usual": round(g["typical"]), "on": who}))
    return out


def stuck_requests(ctx, notes):
    """Requests waiting on the PM (the rule of
    :mod:`pmtool.request_waiting`) for longer than the PM's earlier
    replies took."""
    from pmtool import request_waiting as rw
    msgs = {}
    for m in ctx.data["messages"]:
        msgs.setdefault(m["request_id"], []).append(m)
    closes = ctx.close_notes()
    waits, waiting = [], []
    for r in ctx.data["requests"]:
        ms = msgs.get(r["id"], [])
        w = rw.reply_wait(r, ms, closes)
        if w is not None:
            waits.append(_secs(w["since"], w["at"]))
        if rw.is_waiting(r, ms):
            waiting.append((r, _secs(rw.since(r, ms), ctx.now)))
    if not waiting:
        return []
    if _fence(waits) is None:
        note(notes, "stuck",
             "Too little history to say whether a request has waited too "
             "long: the PM has replied to fewer than %d." % MIN_HISTORY)
        return []
    slow = []
    for r, secs in waiting:
        f = stands_out(secs, waits)
        if f is not None:
            slow.append((secs, r, f))
    if not slow:
        return []
    slow.sort(key=lambda x: (-x[0], x[1]["id"]))
    typ = slow[0][2]["typical"]
    ids = ["#%d" % r["id"] for _, r, _ in slow]
    usual = "the PM usually replies within %s." % duration(typ)
    if len(slow) == 1:
        r = slow[0][1]
        claim = "Request #%d (%s) has waited %s for the PM" % (
            r["id"], _quote(r["body"], 60), duration(slow[0][0]))
    else:
        claim = ("%d requests have waited far longer than usual for the "
                 "PM: %s (%s), %s" % (len(slow), ids[0],
                                      duration(slow[0][0]),
                                      _list(ids[1:], 3)))
    return [finding(
        "stuck_request", "stuck", (claim, usual), "high",
        slow[0][0] / max(typ, 1),
        "requests", requests=[r["id"] for _, r, _ in slow],
        counts={"requests": len(slow), "longest": slow[0][0],
                "usual": round(typ), "history": slow[0][2]["n"]},
        trail={"kind": "wait", "now": slow[0][0], "usual": round(typ),
               "on": "pm"},
        action=ask_pm("%s %s waited %s for a reply. Can you answer %s first?"
                      % ("Request " + ids[0] if len(ids) == 1
                         else "Requests " + _list(ids),
                         "has" if len(ids) == 1 else "have",
                         duration(slow[0][0]),
                         "it" if len(ids) == 1 else "them")))]


def lead_stops(ctx):
    """Squad leads that stopped before their work was done (a
    ``squad_exit``/``squad_stop`` whose ``stop_reason`` is ended early,
    a cap or an error) in the window: twice or more, or once with tasks
    still in progress and no lead running now."""
    per = {}
    for e in ctx.data["other_events"]:
        d = e["data"]
        if e["kind"] not in ("squad_exit", "squad_stop") or not _in(
                e["ts"], ctx.since):
            continue
        why = d.get("stop_reason")
        if why in STOP_WORDS and d.get("squad"):
            per.setdefault(d["squad"], []).append((e["ts"], why))
    out = []
    squads = {s["name"]: s for s in ctx.data["squads"]}
    for name, stops in sorted(per.items()):
        sq = squads.get(name)
        left = [t["slug"] for t in ctx.tasks if t.get("squad") == name
                and t["status"] == "in_progress"]
        now_stuck = bool(sq and sq["status"] != "running" and left)
        if len(stops) < 2 and not now_stuck:
            continue
        kinds = {}
        for _, why in stops:
            kinds[why] = kinds.get(why, 0) + 1
        how = _list("%s %s" % (STOP_WORDS[k], _times(n))
                    for k, n in sorted(kinds.items(), key=lambda kv: -kv[1]))
        if len(kinds) == 1:
            claim = "The %s squad's lead %s %s %s" % (
                name, STOP_WORDS[stops[0][1]], _times(len(stops)),
                ctx.window["phrase"])
        else:
            claim = ("The %s squad's lead stopped before its work was "
                     "done %s %s (%s)" % (name, _times(len(stops)),
                                          ctx.window["phrase"], how))
        detail = ""
        if now_stuck:
            detail = ("%s in progress with no lead running now: %s."
                      % (_n(len(left), "task is", "tasks are"), _list(left)))
            action = ask_pm("The %s squad's lead stopped while %s %s still in "
                            "progress. Can you resume it and check for "
                            "uncommitted work?" % (
                                name, _list(left),
                                "was" if len(left) == 1 else "were"))
        else:
            action = file_task(
                "Find out why the %s squad's lead keeps stopping early" % name,
                "The lead stopped before its work was done %s %s (%s). "
                "See `pm squad logs %s`." % (_times(len(stops)),
                                             ctx.window["phrase"], how, name))
        out.append(finding(
            "lead_stopped", "stuck", (claim, detail),
            "high" if now_stuck else "medium", len(stops) + 2 * now_stuck,
            name, tasks=left, squads=[name],
            counts=dict(kinds, stops=len(stops), in_progress=len(left)),
            action=action, trail={"kind": "stops", "items": [
                {"at": at, "reason": why} for at, why in stops]}))
    return out


# ---------------------------------------------------------------- cost

def _per_sprint(ctx):
    """Per started sprint (oldest first): worker-run seconds and money,
    in total and per squad, from the runs started and the costs recorded
    while it ran (an open sprint runs until now)."""
    from pmtool import insights
    rows = []
    for s in ctx.sprints:
        rows.append({"sprint": s, "seconds": 0, "usd": 0.0, "squads": {},
                     "tasks": {}, "money_from": {}})

    def slot(ts):
        hit = None
        for r in rows:
            s = r["sprint"]
            if ts >= (s["start"] or "") and (s["end"] is None
                                             or ts <= s["end"]):
                hit = r
        return hit

    for t in ctx.tasks:
        for r in ctx.runs.get(t["id"]) or ():
            if r["seconds"] is None or not r["started"]:
                continue
            row = slot(r["started"])
            if row is None:
                continue
            row["seconds"] += r["seconds"]
            row["tasks"][t["slug"]] = row["tasks"].get(t["slug"], 0) \
                + r["seconds"]
            if t.get("squad"):
                q = row["squads"].setdefault(t["squad"],
                                             {"seconds": 0, "usd": 0.0})
                q["seconds"] += r["seconds"]
    cost = [e for e in ctx.data["other_events"]
            if e["kind"] in insights.COST_KINDS]
    last = {}
    for e in cost:
        d = e["data"]
        c, name = d.get("cost_usd"), d.get("squad")
        if not name or not isinstance(c, (int, float)) or isinstance(c, bool):
            continue
        prev = last.get((name, d.get("session")), 0.0)
        grew = c - prev if c >= prev else c
        last[(name, d.get("session"))] = c
        row = slot(e["ts"])
        if row is None:
            continue
        row["usd"] += grew
        q = row["squads"].setdefault(name, {"seconds": 0, "usd": 0.0})
        q["usd"] += grew
        row["money_from"]["the %s squad's lead" % name] = \
            row["money_from"].get("the %s squad's lead" % name, 0) + grew
    for req in ctx.data["requests"]:
        c = req.get("cost_usd")
        row = slot(req["created"]) if c else None
        if row is not None:
            row["usd"] += c
            row["money_from"]["the request assistant"] = \
                row["money_from"].get("the request assistant", 0) + c
    return rows


def cost(ctx, notes):
    """Sprints of the window whose worker time or money stands out
    against the earlier sprints, then squads whose own time or money in
    a sprint stands out against their earlier sprints (when the sprint
    as a whole did not already say it)."""
    rows = _per_sprint(ctx)
    out, short = [], {"seconds": [], "usd": []}
    for i, row in enumerate(rows):
        s = row["sprint"]
        if s["name"] not in ctx.window["sprints"]:
            continue
        so_far = " so far" if s["end"] is None else ""
        label = sprint_label(s["name"])
        said = set()
        for metric in ("seconds", "usd"):
            hist = [r[metric] for r in rows[:i]]
            if _fence(hist) is None:
                short[metric].append(s["name"])
                continue
            f = stands_out(row[metric], hist)
            if f is None:
                continue
            said.add(metric)
            if metric == "seconds":
                top = sorted(row["tasks"].items(), key=lambda kv: -kv[1])[:3]
                text = ("%s has used %s of worker time%s, against about %s "
                        "in a usual sprint"
                        % (label, duration(row["seconds"]), so_far,
                           duration(f["typical"])),
                        "%s took %s of it."
                        % (_list(k for k, _ in top),
                           duration(sum(v for _, v in top))))
                tasks = [k for k, _ in top]
                what = "%s of worker time" % duration(row["seconds"])
            else:
                src = sorted(row["money_from"].items(),
                             key=lambda kv: -kv[1])
                text = ("%s has cost %s%s, against about %s in a usual "
                        "sprint" % (label, money(row["usd"]), so_far,
                                    money(f["typical"])),
                        "%s took %s of it." % (src[0][0], money(src[0][1])))
                tasks = []
                what = "%s" % money(row["usd"])
            out.append(finding(
                "sprint_" + ("time" if metric == "seconds" else "money"),
                "cost", text, "medium", row[metric] / f["typical"],
                s["name"], tasks=tasks, sprints=[s["name"]],
                trail=_amount(row[metric], f, metric),
                counts={"value": round(row[metric], 2),
                        "usual": round(f["typical"], 2), "history": f["n"]},
                action=ask_pm("%s used %s, against about %s in a usual "
                              "sprint. What made it cost more, and was it "
                              "worth it?" % (
                                  label, what,
                                  duration(f["typical"]) if metric ==
                                  "seconds" else money(f["typical"])))))
        for name, q in sorted(row["squads"].items()):
            for metric in ("seconds", "usd"):
                if metric in said:
                    continue
                hist = [r["squads"][name][metric] for r in rows[:i]
                        if name in r["squads"]]
                f = stands_out(q[metric], hist)
                if f is None:
                    continue
                val = (duration(q[metric]) + " of worker time"
                       if metric == "seconds" else money(q[metric]))
                usual = (duration(f["typical"]) if metric == "seconds"
                         else money(f["typical"]))
                claim = ("The %s squad has used %s in %s%s, against about "
                         "%s in its usual sprint" % (
                             name, val, label, so_far, usual))
                tasks = [t["slug"] for t in ctx.tasks
                         if t.get("squad") == name
                         and t["slug"] in row["tasks"]]
                out.append(finding(
                    "squad_" + ("time" if metric == "seconds" else "money"),
                    "cost", (claim, ""), "medium", q[metric] / f["typical"],
                    "%s:%s" % (name, s["name"]),
                    tasks=sorted(tasks, key=lambda k: -row["tasks"][k])[:5],
                    squads=[name], sprints=[s["name"]],
                    trail=_amount(q[metric], f, metric),
                    counts={"value": round(q[metric], 2),
                            "usual": round(f["typical"], 2),
                            "history": f["n"]},
                    action=ask_pm("The %s squad used %s in %s, against about "
                                  "%s in its usual sprint. What made it cost "
                                  "more?" % (name, val, label, usual))))
    for text in _short_notes(short):
        note(notes, "cost", text)
    return out


def _amount(value, f, metric):
    return {"kind": "amount", "now": round(value, 2),
            "usual": round(f["typical"], 2),
            "unit": "seconds" if metric == "seconds" else "usd"}


def _span(names):
    """``Sprint 2`` or ``Sprint 1 to Sprint 5`` (sprints in order)."""
    if len(names) == 1:
        return sprint_label(names[0])
    return "%s to %s" % (sprint_label(names[0]), sprint_label(names[-1]))


def _short_notes(short):
    """The notes for the window's sprints whose time or money could not be
    compared: each needs MIN_HISTORY earlier sprints that recorded some
    (worker-run time; money: squad leads or the request assistant). They
    are always the window's first sprints, since that count only grows."""
    what = {"seconds": ("worker time", "any worker time"),
            "usd": ("money", "a cost")}
    if short["seconds"] and short["seconds"] == short["usd"]:
        groups = [("worker time and money", "any worker time or cost",
                   short["seconds"])]
    else:
        groups = [what[m] + (short[m],) for m in ("seconds", "usd")
                  if short[m]]
    out = []
    for subject, rec, names in groups:
        out.append("Too little history to compare %s in %s: fewer than %d "
                   "sprints before %s recorded %s." % (
                       subject, _span(names), MIN_HISTORY,
                       "it" if len(names) == 1 else "each of them", rec))
    return out


# ---------------------------------------------------------------- entry

def findings(conn, project, window=DEFAULT_WINDOW, now=None,
             cap=MAX_PER_QUESTION):
    """The findings for ``project`` over ``window`` (see the module doc
    and docs/insights.md)::

        {project, generated, window: {kind, sprints, since, label},
         questions: [{id, title, findings: [...]}] (only those with
         something to say), findings: [...] (all, ranked),
         more: {question: n} (how many the cap left out, only questions
         where it left some out), notes: [{question, text}]}

    ``cap``: at most this many findings per question; None: all of them
    (``pm insights --all``). The cap is applied after every read, so it
    changes no statement. KeyError: unknown project; ValueError: bad
    window."""
    window = parse_window(window)
    now = now or _clock()
    data = load(conn, project)
    win = pick_window(data["sprints"], window)
    ctx = Ctx(data, win, now)
    notes = []
    found = (bug_areas(ctx, notes) + came_back(ctx) + flaky_tests(ctx)
             + sent_back(ctx) + rework_rate(ctx, notes)
             + stuck_tasks(ctx, notes) + stuck_requests(ctx, notes)
             + lead_stops(ctx) + cost(ctx, notes))
    if data["kb"] is None:
        note(notes, "wrong", "The knowledge base is off, so problems that "
             "came back after a fix are not looked for.")
    order = {q: i for i, (q, _) in enumerate(QUESTIONS)}
    found.sort(key=lambda f: (order[f["question"]], SEVERITY[f["severity"]],
                              -f["score"], f["id"]))
    questions, flat, more = [], [], {}
    for q, title in QUESTIONS:
        mine = [f for f in found if f["question"] == q]
        if cap is not None and len(mine) > cap:
            more[q] = len(mine) - cap
            mine = mine[:cap]
        if mine:
            questions.append({"id": q, "title": title, "findings": mine})
            flat += mine
    done = findings_followup.build(ctx, data["followups"])
    for i, f in enumerate(flat, 1):
        f["rank"] = i
        f["followup"] = done.get(f["id"])
    return {"project": project, "generated": now, "window": win,
            "questions": questions, "findings": flat, "more": more,
            "notes": notes}


# ---------------------------------------------------------------- text

def fmt_text(data):
    """``pm insights`` text: one block per question with something to say,
    each finding's sentence, its evidence and the suggested action."""
    lines = ["Insights for %s, %s" % (data["project"],
                                      data["window"]["label"])]
    if not data["findings"]:
        lines.append("Nothing stands out in %s." % data["window"]["label"])
    for q in data["questions"]:
        lines += ["", q["title"]]
        for f in q["findings"]:
            lines.append("%d. %s" % (f["rank"], f["sentence"]))
            ev = f["evidence"]
            bits = []
            for key, word in (("tasks", "tasks"), ("kb", "knowledge base"),
                              ("triage", "triage"), ("requests", "requests"),
                              ("squads", "squads")):
                if ev[key]:
                    vals = ["#%s" % v if key in ("triage", "requests")
                            else str(v) for v in ev[key]]
                    bits.append("%s: %s" % (word, ", ".join(vals)))
            if bits:
                lines.append("   " + "; ".join(bits))
            done = findings_followup.fmt_line(f["followup"])
            if done:
                lines.append("   " + done)
            a = f["action"]
            if a:
                lines.append("   -> %s: %s" % (
                    a["label"], a["title"] if a["kind"] == "file_task"
                    else a["question"]))
        left = data.get("more", {}).get(q["id"])
        if left:
            lines.append("%d more not shown: pm insights --all lists them."
                         % left)
    if data["notes"]:
        lines.append("")
        lines += ["note: " + n["text"] for n in data["notes"]]
    return "\n".join(lines)
