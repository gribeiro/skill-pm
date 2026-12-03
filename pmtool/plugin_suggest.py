"""Plugin suggestions: work a project keeps repeating, found in its own
history by six detectors that count rows and use no model (``pm insights
plugins``, ``GET /api/plugin-suggestions/<project>``). The design, every
rule and every sentence are in ``docs/spikes/plugin-suggestions.md``
(sections 3, 5 and 12); this docstring is the short form.

The detectors:

* ``repeated_task``: tasks whose slug, numbers replaced by ``#``, has the
  same shape, in :data:`MIN_SPRINTS` or more sprints;
* ``brief_step``: one normalized sentence of 8 or more words in the
  details of :data:`MIN_BRIEFS` or more tasks over 3 or more sprints, not
  already in a live convention page;
* ``named_script``: scripts used as a step in 5 or more briefs over 3
  or more sprints, excluding scripts the test command runs;
* ``problem_returns``: a knowledge base problem with 5 or more attempts
  across at least 3 sprints or from at least 5 tasks, or a QA bug area (the
  ``bug_area`` grouping of :mod:`pmtool.findings`) with 5 or more bugs
  over 3 or more sprints;
* ``same_request``: 3 or more requests whose word sets overlap by 0.6 or
  more (Jaccard), on 3 or more days;
* ``repeated_triage``: 5 or more triage items with the same title prefix
  and source across 3 or more sprints.

Each needs one occurrence in the last :data:`FRESH_SPRINTS` started
sprints. A task counts in its own sprint once it starts. A done task
in a planned sprint counts where it last moved to done, and a task with
no sprint counts in the sprint that was running when it was added.

Left out before counting: everything from the knowledge base brief's
heading on (``kb_brief.HEADING``), the sentences pm writes itself (the QA
briefs, every task template, the roadmap hand-off line), tasks labelled
``qa`` (the text detectors and ``repeated_task``), tasks closed as
duplicates, and the tasks Create filed for a suggestion (their
``task_add`` names it: :func:`filed_ids`), which name the script or quote
the step they answer and are not one more instance of any repetition.
Not suggested: the project's ``test_cmd``, anything about an area the
project froze (:func:`frozen_areas`), and what the user already answered
(:func:`fold`, :func:`came_back`).

A project with fewer than :data:`MIN_CLOSED_SPRINTS` closed sprints or
:data:`MIN_DONE` done tasks gets no suggestion and a note saying why.
What a suggestion would save is the count of occurrences behind it, never
hours.

Read-only and batched: :func:`load` reads in one snapshot with a fixed
number of statements whatever the project's size
(tests/test_plugin_suggest.py counts them at two sizes). Standard library
only; no network, no model.
"""

import ast
import hashlib
import json
import os
import re
import shlex
from pathlib import Path

from pmtool import db
from pmtool.sprint_label import sprint_label

MIN_CLOSED_SPRINTS = 5
MIN_DONE = 30
MIN_SPRINTS = 3         # a repetition spans this many sprints
FRESH_SPRINTS = 5       # and is seen in one of the last this many started
MIN_BRIEFS = 5          # brief_step and named_script: this many tasks
MIN_WORDS = 8           # a brief step has at least this many words
MIN_ATTEMPTS = 5        # problem_returns (knowledge base)
MIN_ATTEMPT_TASKS = 5
MIN_BUGS = 5            # problem_returns (QA bug area)
MIN_TRIAGE = 5
MIN_REQUESTS = 3        # same_request
MIN_REQUEST_DAYS = 3
JACCARD = 0.6
SHINGLE = 6             # words per shingle for the convention-page check
COMEBACK_SPRINTS = 5    # Not now comes back after this many more sprints
COMEBACK_GROWTH = 3     # or when the evidence grew by half, at least this
EVENT = "plugin_suggestion"
DETECTORS = ("repeated_task", "brief_step", "named_script",
             "problem_returns", "same_request", "repeated_triage")
KINDS = ("command", "check", "panel", "page")
ANSWERS = ("create", "later", "never")
GENERIC_LABELS = ("qa", "bug", "from-user")
PROJECT_WIDE_TAGS = ("convention", "conventions", "project-wide")
FROZEN_TAG = "frozen"
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
SHOWN_TASKS = 3
TEST_SCRIPT_DEPTH = 3
TEST_SCRIPT_BYTES = 256 * 1024

NOTHING = "Nothing repeats often enough to suggest a plugin."

PATH_RE = re.compile(r"\b((?:scripts|tests)/[A-Za-z0-9_./-]*[A-Za-z0-9_]"
                     r"\.(?:py|sh))\b")
_INTERPRETER = r"(?:python(?:3(?:\.\d+)?)?|bash|sh|zsh)"
_DIRECTIVE = r"^(?:(?:first|then|also|always|please)\s+)*"
_BRIEF_SCRIPT_PATH = r"[`'\"]?(?:\./)?" + PATH_RE.pattern
_RUN_SCRIPT = re.compile(
    _DIRECTIVE + r"(?:run|rerun|execute|invoke)\s+(?:the script\s+)?"
    r"[`'\"]?(?:" + _INTERPRETER + r"\s+)?(?:\./)?" + PATH_RE.pattern,
    re.I)
# A path can supply the means of a step without a direct run instruction.
_SCRIPT_USE = re.compile(
    r"(?:" + _DIRECTIVE + r"(?:check|verify|test|retake)\b[^`()[\]]*?"
    r"\b(?:with|using)\s+"
    r"|\b(?:screenshots?|output|results?|reports?|logs?|evidence)\b"
    r"[^`()[\]]*?\b(?:from|with|using|of)\s+"
    r"|\b(?:check|pass)\b[^()[\]]*?[\[(]\s*"
    r"|(?:^|[\[(]\s*)reuse\s+)"
    + _BRIEF_SCRIPT_PATH, re.I)
_REPORTED_FAILURE = re.compile(
    r"[`'\"]?\s+(?:hangs?|crashes?|fails?|times? out)\b", re.I)
_EDIT_SCRIPT = re.compile(
    _DIRECTIVE + r"(?:add|build|change|create|edit|extend|fix|implement|"
    r"modify|patch|refactor|rename|replace|rewrite|update|write)"
    r"(?:\s*:\s*|\s+(?:the script\s+)?)" + _BRIEF_SCRIPT_PATH, re.I)
_SCRIPT_TOKEN = re.compile(r"(?:\./)?([\w./-]+\.(?:sh|py))")
_SHELL_PREFIX = re.compile(r"(?:exec|command|env|if|then|elif|else|do|!|"
                           r"[A-Za-z_]\w*=.*)")
KB_HEAD_RE = re.compile(r"^#+[ \t]*knowledge base \(pm kb brief\)",
                        re.I | re.M)
_SPLIT = re.compile(r"(?<=[.;!?])\s+")
_ENDS = re.compile(r"[.;!?]\s")
_BULLET = re.compile(r"^(?:[-*+>]|\d+[.)])\s+")
_TICKS = re.compile(r"`[^`\n]*`")
_BULLET_START = frozenset("-*+>0123456789")
_DIGITS = str.maketrans("0123456789", "#" * 10)
_HASHES = re.compile(r"#{2,}")
_COMMAND = re.compile(r"`(?:pm|python3?|\./|scripts/|tests/|make|npm|git)"
                      r"[^`\n]*`")
_WORDS = re.compile(r"[a-z]{3,}")
# Words a request uses that say nothing about what it asks for.
STOP = frozenset((
    "the a an to of and in is it on for this that be with are what we i you "
    "my me can do does not at as or so if all how why was were has have had "
    "will would could should there their they them then than when which who "
    "your our out get got just also about from into its it's please want "
    "need like some any one more much very each every other again same thing "
    "things way make made see let know now").split())
# A request asking for one of these wants something to look at.
VIEW_WORDS = frozenset(("view", "views", "report", "reports", "dashboard",
                        "chart", "charts", "summary", "overview", "panel",
                        "page", "graph", "table"))
SENTINEL = "zqzq"       # what a template's blanks become before matching


def _clock():
    return db.now()


# ---------------------------------------------------------------- reading

def load(conn, project):
    """Everything the detectors read, in one snapshot with a fixed number
    of statements. KeyError for an unknown project."""
    from pmtool import findings, kb
    with db.read_tx(conn):
        proj = db.get_project(conn, project)
        if proj is None:
            raise KeyError("unknown project %r" % (project,))
        data = {"project": project, "test_cmd": proj.get("test_cmd") or ""}
        data["sprints"] = db.list_sprints(conn, project)
        data["tasks"] = db.list_tasks(conn, project)
        data["finished"] = {}
        for row in conn.execute(
                "SELECT e.task_id, e.ts, e.data FROM events e JOIN tasks t"
                " ON t.id = e.task_id JOIN sprints s ON s.project = t.project"
                " AND s.name = t.sprint WHERE e.project = ? AND"
                " e.kind = 'status' AND t.status = 'done' AND"
                " s.status = 'planned' ORDER BY e.id", (project,)):
            if _json(row["data"], {}).get("to") == "done":
                data["finished"][row["task_id"]] = row["ts"]
        data["triage"] = [dict(r) for r in conn.execute(
            "SELECT id, title, source, status, created FROM triage"
            " WHERE project = ?", (project,))]
        data["kb"] = data["pages"] = None
        if kb.enabled(conn, project):
            data["kb"] = findings._load_kb(conn, project)
            data["pages"] = [dict(r) for r in conn.execute(
                "SELECT slug, title, summary, body, tags FROM kb_entries"
                " WHERE project = ? AND kind = 'page' AND removed IS NULL"
                " ORDER BY id", (project,))]
        data["requests"] = [dict(r) for r in conn.execute(
            "SELECT id, body, created FROM requests WHERE project = ?"
            " ORDER BY id", (project,))]
        data["answers"] = [dict(r) for r in conn.execute(
            "SELECT id, ts, data FROM events WHERE project = ? AND kind = ?"
            " ORDER BY id", (project, EVENT))]
        data["filed"] = [dict(r) for r in conn.execute(
            "SELECT task_id, data FROM events WHERE project = ? AND kind ="
            " 'task_add' AND data LIKE '%\"suggestion\"%' ORDER BY id",
            (project,))]
    return data


def filed_ids(rows):
    """The ids of the tasks Create filed for a suggestion: those whose
    ``task_add`` event names one (``{"suggestion": ID}``)."""
    out = set()
    for r in rows or ():
        d = _json(r.get("data"), {})
        if r.get("task_id") is not None and isinstance(
                d.get("suggestion"), str) and d["suggestion"]:
            out.add(r["task_id"])
    return out


def _json(text, default):
    try:
        v = json.loads(text) if text else default
    except ValueError:
        return default
    return v if isinstance(v, type(default)) else default


# ---------------------------------------------------------------- sprints

class Clock:
    """The project's started sprints (oldest first) and which sprint a
    task, or a moment, belongs to."""

    def __init__(self, sprints):
        from pmtool import findings
        self.started = findings._started(sprints)
        self.names = {s["name"] for s in self.started}
        self.order = {s["name"]: i for i, s in enumerate(self.started)}
        self.window = {s["name"] for s in self.started[-FRESH_SPRINTS:]}

    def at(self, ts):
        """The sprint running at ``ts``: the latest started one that began
        at or before it (and had not closed before it), or None."""
        hit = None
        for s in self.started:
            if ts and (s["start"] or "") <= ts and (
                    s["end"] is None or ts <= s["end"]):
                hit = s["name"]
        return hit

    def of(self, task, finished=None):
        """A task's own started sprint, its finish window if still planned,
        or its creation window if it was never assigned."""
        sprint = task.get("sprint")
        if sprint:
            return sprint if sprint in self.names else self.at(finished)
        return self.at(task.get("created"))

    def newest_first(self, names):
        return sorted({n for n in names if n},
                      key=lambda n: -self.order.get(n, -1))

    def fresh(self, names):
        return any(n in self.window for n in names)


# ---------------------------------------------------------------- text

def norm(sentence):
    """A sentence as the detectors compare it: lower case, backticked
    text as `x`, every run of digits (and #) as one #, one space, no
    bullet or end mark."""
    s = sentence.strip()
    if s[:1] in _BULLET_START:
        s = _BULLET.sub("", s)
    s = s.lower()
    if "`" in s:
        s = _TICKS.sub("`x`", s)
    s = s.translate(_DIGITS)
    if "##" in s:
        s = _HASHES.sub("#", s)
    return " ".join(s.split()).strip(" -*.;!?")


def cut_kb(detail):
    """``detail`` without the knowledge base brief pm appends to it."""
    m = KB_HEAD_RE.search(detail or "")
    return (detail or "")[:m.start()] if m else (detail or "")


def sentences(detail):
    """A task detail's sentences (its knowledge base brief cut off, its
    headings left out), in order, each on one line with single spaces."""
    out = []
    for line in cut_kb(detail).split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = _SPLIT.split(line) if _ENDS.search(line) else (line,)
        for raw in parts:
            raw = " ".join(raw.split())
            if raw:
                out.append(raw)
    return out


def steps(raws):
    """``[(normalized, raw)]`` of the sentences worth counting as steps
    (:func:`is_step`); the words are counted before normalizing, which
    only ever removes some."""
    out = []
    for raw in raws:
        if raw.count(" ") + 1 >= MIN_WORDS:
            n = norm(raw)
            if n.count(" ") + 1 >= MIN_WORDS and not n.endswith(":"):
                out.append((n, raw))
    return out


def is_step(normalized):
    """A sentence worth counting as a step: 8 or more words, not a lead-in
    ending in ``:``."""
    return (len(normalized.split()) >= MIN_WORDS
            and not normalized.endswith(":"))


_PM_TEXT = {}


def pm_text(repo=None):
    """One compiled pattern matching any normalized sentence pm writes into
    a task detail itself: the QA briefs (``qa.build_brief``,
    ``qa.build_full_brief``), every task template (``task_templates.
    load_all``, their blanks as wildcards) and the roadmap hand-off line.
    Cached per repository."""
    key = repo or ""
    if key in _PM_TEXT:
        return _PM_TEXT[key]
    from pmtool import qa, roadmap_handoff, task_templates
    S = SENTINEL
    texts = []
    try:
        sprint = {"name": S, "goal": S}
        delivered = [{"slug": S, "title": S, "done_definition": S,
                      "merge_sha": S}]
        texts.append(qa.build_brief(sprint, delivered, [S], S, S,
                                    suites=[S], cap=1.0))
        texts.append(qa.build_full_brief(sprint, S, S, [S], cap=1.0))
        texts.append(qa.MASKING_RULE)
    except Exception:  # noqa: BLE001 - a changed signature: fewer exclusions
        pass
    try:
        tpls, _ = task_templates.load_all(repo)
        texts += [t["body"] for t in tpls.values()]
    except Exception:  # noqa: BLE001 - an unreadable template dir
        pass
    texts.append(roadmap_handoff.PLAN_HINT)
    texts.append(roadmap_handoff.fmt_line(
        [{"id": 1, "title": S, "tasks": [], "pm_waiting": None}]))
    alts = set()
    for text in texts:
        text = re.sub(r"\[\[[^\[\]\n]*\]\]|%[sd]|%\([a-z_]+\)[sd]", S,
                      str(text))
        for n in map(norm, sentences(text)):
            words = [w for w in n.split() if SENTINEL not in w]
            if len(words) < 4:
                continue  # mostly blanks: it would match anything
            alts.add(re.escape(n).replace(SENTINEL, ".+?"))
    rx = re.compile("^(?:%s)$" % "|".join(sorted(alts))) if alts else None
    _PM_TEXT[key] = rx
    return rx


def _shingles(words):
    return {" ".join(words[i:i + SHINGLE])
            for i in range(max(1, len(words) - SHINGLE + 1))}


def frozen_areas(pages):
    """The areas the project froze: the other tags of each live knowledge
    base page tagged ``frozen`` (a page tagged ``convention``, ``frozen``
    and ``masking`` freezes ``masking``)."""
    out = set()
    for p in pages or ():
        tags = [str(t).lower() for t in _json(p.get("tags"), [])]
        if FROZEN_TAG in tags:
            out.update(t for t in tags if t != FROZEN_TAG
                       and t not in PROJECT_WIDE_TAGS)
    return out


def _tokens(text):
    return [t for t in re.split(r"[^a-z0-9]+", str(text).lower()) if t]


def _matches_area(token, area):
    if token == area:
        return True
    return (min(len(token), len(area)) >= 4
            and (area.startswith(token) or token.startswith(area)))


def is_frozen(cand, areas, by_slug):
    """True when a candidate is about a frozen area: a word of its subject
    is the area (or one starts with the other, 4 letters at least), or at
    least half of its tasks carry a label that is."""
    if not areas:
        return False
    words = _tokens(cand["subject"])
    for g in cand.get("_names", ()):
        words += _tokens(g)
    if any(_matches_area(w, a) for w in words for a in areas):
        return True
    tasks = [by_slug[s] for s in cand["evidence"]["tasks"] if s in by_slug]
    hit = [t for t in tasks if any(
        _matches_area(w, a) for x in t["labels"] for w in _tokens(x)
        for a in areas)]
    return bool(tasks) and 2 * len(hit) >= len(tasks)


# ---------------------------------------------------------------- shape

def plugin_name(subject, taken=()):
    """The proposed plugin's name from a subject (``scripts/board_shots.py``
    -> ``board-shots``, ``board-leftovers-#`` -> ``board-leftovers``):
    lower case, ``[a-z0-9-]``, at most 32 characters, starting with a
    letter; ``-2`` (``-3``...) when an installed plugin has it. None when
    nothing usable is left."""
    s = os.path.basename(str(subject))
    s = re.sub(r"\.(py|sh)$", "", s).lower().replace("_", "-")
    s = re.sub(r"[^a-z0-9-]+", "-", s.replace("#", ""))
    s = re.sub(r"-{2,}", "-", s).strip("-")
    s = re.sub(r"^[^a-z]+", "", s)
    base = s
    s = _name_prefix(base, 32)
    if not NAME_RE.match(s):
        return None
    n = 2
    while s in taken:
        tail = "-%d" % n
        s = _name_prefix(base, 32 - len(tail)) + tail
        n += 1
    return s


def _name_prefix(name, limit):
    if len(name) <= limit or name[limit] == "-":
        return name[:limit]
    return name[:limit].rsplit("-", 1)[0] if "-" in name[:limit] else ""


def installed_names(repo=None):
    """Names of the plugins installed here (built-in, the user's, the
    repository's ``.pm/plugins/``), read from directory names only."""
    from pmtool.plugins import state
    dirs = [os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "plugins", "builtin"), state.user_dir()]
    if repo:
        dirs.append(state.project_dir(repo))
    out = set()
    for d in dirs:
        try:
            out.update(n for n in os.listdir(d)
                       if os.path.isdir(os.path.join(d, n)))
        except OSError:
            continue
    return out


def suggestion(detector, subject, kind, sentence, unit, saving_text,
               occurrences, sprints, in_window, tasks=(), kb=(), triage=(),
               requests=(), plugin=None):
    sid = ("%s:%s" % (detector, " ".join(str(subject).split())))[:200]
    return {"id": sid, "detector": detector, "kind": kind,
            "plugin": plugin, "sentence": sentence, "subject": subject,
            "evidence": {"tasks": list(tasks), "kb": list(kb),
                         "triage": list(triage), "requests": list(requests),
                         "sprints": list(sprints),
                         "counts": {"occurrences": occurrences,
                                    "sprints": len(sprints),
                                    "in_window": in_window}},
            "saving": {"occurrences": occurrences, "sprints": len(sprints),
                       "unit": unit, "text": saving_text},
            "answer": None}


def _n(n, word, plural=None):
    return "%d %s" % (n, word if n == 1 else (plural or word + "s"))


def _and(items):
    items = list(items)
    if len(items) > 1:
        return ", ".join(items[:-1]) + " and " + items[-1]
    return items[0] if items else ""


def _quote(text, limit=160):
    text = " ".join(str(text or "").split())
    if len(text) > limit:
        text = text[:limit - 1].rstrip() + "…"
    return "“%s”" % text


def _quote_end(text, limit=160):
    """``text`` quoted at the end of a sentence, with the sentence's one
    end mark inside the closing quote (“… saving it.”): its own ``.``,
    ``?``, ``!`` or ``…`` when it has one, else a full stop in place of a
    trailing ``;``, ``,`` or ``:``."""
    text = " ".join(str(text or "").split())
    if len(text) > limit:
        return _quote(text, limit)
    if not text.endswith((".", "?", "!", "…")):
        text = text.rstrip(";,: ") + "."
    return _quote(text, limit + 1)


# ---------------------------------------------------------------- detectors

class Ctx:
    """The loaded data plus what several detectors derive from it."""

    def __init__(self, data, repo=None):
        self.data, self.repo = data, repo
        self.clock = Clock(data["sprints"])
        # A task filed for a suggestion answers a repetition: no detector
        # counts it, for its own suggestion or any other.
        filed = filed_ids(data.get("filed"))
        self.filed = {t["slug"] for t in data["tasks"] if t["id"] in filed}
        self.tasks = [t for t in data["tasks"] if not db.done_duplicate(t)
                      and t["slug"] not in self.filed]
        self.by_slug = {t["slug"]: t for t in data["tasks"]}
        self.sprint = {t["slug"]: self.clock.of(t, data["finished"].get(t["id"]))
                       for t in self.tasks}
        self.test_paths = _test_cmd_paths(data["test_cmd"], repo)
        # The tasks whose words count: not QA's (pm's QA template, and
        # QA bugs quoting other tasks' done definitions).
        self.texts = [t for t in self.tasks if "qa" not in t["labels"]]
        self._sentences = None

    def newest(self, slugs):
        """``slugs`` newest first (by when they were added)."""
        return sorted(set(slugs), key=lambda s: (
            self.by_slug[s]["created"] if s in self.by_slug else "", s),
            reverse=True)

    def sprints_of(self, slugs):
        return self.clock.newest_first(self.sprint.get(s) for s in slugs)

    def in_window(self, slugs):
        return sum(1 for s in set(slugs)
                   if self.sprint.get(s) in self.clock.window)

    def sentences(self):
        """``{slug: [raw sentence]}`` for the counted tasks, each detail
        split once."""
        if self._sentences is None:
            self._sentences = {t["slug"]: sentences(t.get("detail"))
                               for t in self.texts if t.get("detail")}
        return self._sentences

    def pm_wrote(self, normalized):
        rx = pm_text(self.repo)
        return bool(rx and rx.match(normalized))


def _enough(ctx, slugs, need=MIN_BRIEFS):
    """The sprints of ``slugs``, newest first, when they pass the common
    counts (``need`` tasks, MIN_SPRINTS sprints, one recent), else None."""
    if len(set(slugs)) < need:
        return None
    sprints = ctx.sprints_of(slugs)
    if len(sprints) < MIN_SPRINTS or not ctx.clock.fresh(sprints):
        return None
    return sprints


def repeated_task(ctx):
    """Task slugs with the same shape (numbers as ``#``) in 3 or more
    sprints, one of them recent. QA tasks are pm's (``pm qa plan``)."""
    fam = {}
    for t in ctx.texts:
        if re.search(r"\d", t["slug"]) and ctx.sprint.get(t["slug"]):
            fam.setdefault(re.sub(r"\d+", "#", t["slug"]), []).append(t)
    out = []
    for shape, ts in sorted(fam.items()):
        slugs = [t["slug"] for t in ts]
        sprints = _enough(ctx, slugs, need=MIN_SPRINTS)
        if sprints is None:
            continue
        kids = sum(len(t.get("children") or ()) for t in ts)
        what = _n(len(ts), "task") + (
            ", %s" % _n(kids, "sub-task") if kids else "")
        out.append(suggestion(
            "repeated_task", shape, "command",
            "A task shaped like `%s` was filed in %s (%s). A command could "
            "file or do it." % (shape, _n(len(sprints), "sprint"), what),
            "tasks", "%s over %s" % (_n(len(ts), "task"),
                                     _n(len(sprints), "sprint")),
            len(ts), sprints, ctx.in_window(slugs),
            tasks=ctx.newest(slugs), plugin=shape))
    return out


def _in_convention(normalized, conventions):
    sh = _shingles(normalized.split())
    for page in conventions:
        if 2 * sum(1 for x in sh if x in page) >= len(sh):
            return True
    return False


def brief_step(ctx):
    """One sentence of 8 or more words in 5 or more task details over 3
    or more sprints, one of them recent; not pm's, not already in a live
    convention page."""
    groups, raw = {}, {}
    per = ctx.sentences()
    for slug in ctx.newest(per):
        for n, r in steps(per[slug]):
            groups.setdefault(n, set()).add(slug)
            raw.setdefault(n, r)   # the newest task's wording
    conventions = [norm(" ".join((p.get("title") or "", p.get("summary")
                                  or "", p.get("body") or "")))
                   for p in ctx.data["pages"] or ()
                   if set(_json(p.get("tags"), [])) & set(PROJECT_WIDE_TAGS)]
    skip = ctx.test_paths
    cmd = " ".join(ctx.data["test_cmd"].split())
    out = []
    for n in sorted(groups):
        slugs = groups[n]
        sprints = _enough(ctx, slugs)
        if sprints is None or ctx.pm_wrote(n) \
                or _in_convention(n, conventions):
            continue
        # A step that runs the test command is what pm does at review
        # and merge already.
        if (cmd and cmd in raw[n]) or any(
                m.group(1) in skip for m in PATH_RE.finditer(raw[n])):
            continue
        kind = "check" if (PATH_RE.search(raw[n])
                           or _COMMAND.search(raw[n])) else "page"
        tail = ("A check could ask for its result before a merge."
                if kind == "check" else
                "A convention page would put it in every brief.")
        sid = hashlib.sha1(n.encode("utf-8")).hexdigest()[:12]
        out.append(suggestion(
            "brief_step", sid, kind,
            "This step was written into %s over %s: %s %s" % (
                _n(len(slugs), "brief"), _n(len(sprints), "sprint"),
                _quote_end(raw[n]), tail),
            "briefs", "written into %s over %s" % (
                _n(len(slugs), "brief"), _n(len(sprints), "sprint")),
            len(slugs), sprints, ctx.in_window(slugs),
            tasks=ctx.newest(slugs)))
    return out


def _invoked_script(words):
    """Literal repo-relative command or script argument of an interpreter."""
    words = iter(words)
    command = next(words, "")
    while _SHELL_PREFIX.fullmatch(command):
        command = next(words, "")
    if re.fullmatch(_INTERPRETER, os.path.basename(command)) or command in (
            ".", "source"):
        command = next(words, "")
    path = _SCRIPT_TOKEN.fullmatch(command)
    if path and not Path(path[1]).is_absolute() and ".." not in Path(path[1]).parts:
        return Path(path[1]).as_posix()
    return None


def _shell_scripts(text):
    for line in text.replace("\\\n", "").splitlines():
        try:
            lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
            lexer.whitespace_split = True
            words = list(lexer)
        except ValueError:     # e.g. a multi-line quoted shell string
            continue
        command = []
        for word in words + [";"]:
            if word and all(ch in "();&|" for ch in word):
                if path := _invoked_script(command):
                    yield path
                command = []
            else:
                command.append(word)


def _python_scripts(text):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return
    for node in ast.walk(tree):
        if (not isinstance(node, ast.Call) or not node.args
                or not isinstance(node.func, ast.Attribute)
                or not isinstance(node.func.value, ast.Name)
                or node.func.value.id != "subprocess"
                or node.func.attr not in ("run", "call", "check_call",
                                          "check_output", "Popen")):
            continue
        arg = node.args[0]
        if isinstance(arg, (ast.List, ast.Tuple)):
            words = [e.value if isinstance(e, ast.Constant)
                     and isinstance(e.value, str) else "" for e in arg.elts]
            if path := _invoked_script(words):
                yield path


def _test_cmd_paths(test_cmd, repo):
    """Follow literal invocations from the test command, up to three hops.

    Inspect root-relative shell commands and Python subprocess argument lists
    in small, regular repo files. No evaluation of variables or shell code.
    """
    paths = {m[1] for m in re.finditer(
        r"(?<![\w./-])(?:\./)?" + PATH_RE.pattern, test_cmd)}
    pending = set(_shell_scripts(test_cmd))
    paths.update(pending)
    if not repo or not pending:
        return paths
    root = Path(repo).resolve()
    for _ in range(TEST_SCRIPT_DEPTH):
        reached = set()
        for path in pending:
            try:
                script = (root / path).resolve()
                if not script.is_relative_to(root) or not script.is_file():
                    continue
                with script.open("rb") as f:
                    content = f.read(TEST_SCRIPT_BYTES + 1)
                if len(content) <= TEST_SCRIPT_BYTES:
                    read = _python_scripts if script.suffix == ".py" else _shell_scripts
                    reached.update(read(content.decode("utf-8")))
            except (OSError, RuntimeError, UnicodeError):
                continue
        pending = reached - paths
        paths.update(pending)
        if not pending:
            break
    return paths


def named_script(ctx):
    """Count a script once per brief that uses it as a step."""
    named = {}
    for slug, sents in ctx.sentences().items():
        changed, used = set(), set()
        for raw in sents:
            line = _BULLET.sub("", raw)
            edit = _EDIT_SCRIPT.match(line)
            run = _RUN_SCRIPT.match(line)
            if edit:
                if not ctx.pm_wrote(norm(raw)):
                    changed.add(edit[1])
            elif run:
                if not ctx.pm_wrote(norm(raw)):
                    used.add(run[1])
            else:
                for use in _SCRIPT_USE.finditer(line):
                    if (not _REPORTED_FAILURE.match(line, use.end())
                            and not ctx.pm_wrote(norm(raw))):
                        used.add(use[1])
        for path in used - changed - ctx.test_paths:
            named.setdefault(path, set()).add(slug)

    out = []
    for path in sorted(named):
        slugs = named[path]
        sprints = _enough(ctx, slugs)
        if sprints is None:
            continue
        span = "%s over %s" % (_n(len(slugs), "brief"),
                               _n(len(sprints), "sprint"))
        counted = "used as a step in %s" % span
        out.append(suggestion(
            "named_script", path, "check",
            "`%s` was %s. A check could require evidence from that script "
            "before a merge." % (path, counted),
            "briefs", counted,
            len(slugs), sprints, ctx.in_window(slugs),
            tasks=ctx.newest(slugs), plugin=path))
    return out


def _bug_areas(ctx):
    """QA bugs grouped by area as ``findings.bug_areas`` groups them (their
    other labels, else a parent that isn't QA's, else related tasks that
    aren't), whatever their age: ``[(how, names, bugs)]``."""
    bugs = [t for t in ctx.tasks if {"qa", "bug"} <= set(t["labels"])
            and not t.get("children")]
    areas = {}
    for t in bugs:
        keys = [("label", x) for x in t["labels"] if x not in GENERIC_LABELS]
        parent = ctx.by_slug.get(t.get("parent")) if t.get("parent") else None
        if not keys and parent and "qa" not in parent["labels"]:
            keys = [("parent", parent["slug"])]
        if not keys:
            keys = [("related", s) for s in t.get("related") or ()
                    if s in ctx.by_slug
                    and "qa" not in ctx.by_slug[s]["labels"]]
        for k in keys:
            areas.setdefault(k, []).append(t)
    seen = {}
    for (how, name), ts in sorted(areas.items(),
                                  key=lambda kv: (-len(kv[1]), kv[0])):
        key = frozenset(t["slug"] for t in ts)
        if key in seen:     # the same bugs under another label: one area
            seen[key][1].append(name)
            continue
        seen[key] = (how, [name], ts)
    return list(seen.values())


def problem_returns(ctx):
    """Five or more KB attempts across 3 sprints or from 5 tasks, or
    five or more QA bugs across 3 sprints. Both need a recent occurrence."""
    out = []
    for e in ctx.data["kb"] or ():
        att = [a for a in e["attempts"] if a["task"] not in ctx.filed]
        tasks = [a["task"] for a in reversed(att) if a["task"]]
        windows = [ctx.clock.at(a["created"]) for a in att]
        sprints = ctx.clock.newest_first(windows)
        recent = sum(s in ctx.clock.window for s in windows)
        spread = (len(sprints) >= MIN_SPRINTS
                  or len(set(tasks)) >= MIN_ATTEMPT_TASKS)
        if len(att) < MIN_ATTEMPTS or not spread or not recent:
            continue
        bad = sum(1 for a in att if a["status"] in ("failed", "mixed"))
        # Repeated successful remedies suggest guidance worth sharing.
        page = all(a["status"] == "worked" for a in att)
        tail = ("A convention page could carry the prevention guidance "
                "into briefs." if page else
                "A check could catch it before a merge.")
        out.append(suggestion(
            "problem_returns", "kb:" + e["slug"], "page" if page else "check",
            "The problem %s needed %s from %s%s. %s" % (
                _quote(e["title"], 100), _n(len(att), "attempt"),
                _n(len(set(tasks)), "task"),
                ", %d failed or mixed" % bad if bad else "", tail),
            "attempts", "%s from %s" % (_n(len(att), "attempt"),
                                        _n(len(set(tasks)), "task")),
            len(att), sprints, recent,
            tasks=_uniq(tasks + [x for x in e["tasks"]
                                 if x not in ctx.filed]), kb=[e["slug"]],
            plugin=e["slug"]))
    where = {"label": "labelled %s", "parent": "under the task %s",
             "related": "related to %s"}
    for how, names, bugs in _bug_areas(ctx):
        slugs = [t["slug"] for t in bugs]
        sprints = _enough(ctx, slugs, need=MIN_BUGS)
        if sprints is None:
            continue
        open_ = sum(1 for t in bugs if t["status"] != "done")
        out.append(suggestion(
            "problem_returns", "%s:%s" % (how, names[0]), "check",
            "QA filed %s %s over %s%s. A check could catch them before a "
            "merge." % (_n(len(bugs), "bug"), where[how] % " and ".join(names),
                        _n(len(sprints), "sprint"),
                        " (%d still open)" % open_ if open_ else ""),
            "bugs", "%s over %s" % (_n(len(bugs), "QA bug"),
                                    _n(len(sprints), "sprint")),
            len(bugs), sprints, ctx.in_window(slugs),
            tasks=ctx.newest(slugs), plugin=names[0]))
        out[-1]["_names"] = names
    return out


def repeated_triage(ctx):
    """Group colon-delimited title prefixes by filing source and sprint."""
    groups = {}
    for row in ctx.data["triage"]:
        prefix, colon, detail = row["title"].partition(":")
        prefix = " ".join(prefix.casefold().split())
        sprint = ctx.clock.at(row["created"])
        if colon and detail.strip() and 0 < len(prefix) <= 80 and sprint:
            groups.setdefault((row["source"], prefix), []).append((row, sprint))
    out = []
    for (source, prefix), items in groups.items():
        sprints = ctx.clock.newest_first(s for _, s in items)
        if (len(items) < MIN_TRIAGE or len(sprints) < MIN_SPRINTS
                or not ctx.clock.fresh(sprints)):
            continue
        duplicates = sum(row["status"] == "duplicate" for row, _ in items)
        counted = "%s over %s%s" % (
            _n(len(items), "triage item"), _n(len(sprints), "sprint"),
            " (%d closed as duplicates)" % duplicates if duplicates else "")
        newest = sorted((row for row, _ in items),
                        key=lambda row: (row["created"], row["id"]), reverse=True)
        out.append(suggestion(
            "repeated_triage", "%s:%s" % (source, prefix), "command",
            "Triage recorded %s with the title prefix %s from the %s source. "
            "A command could handle the repeated filing." % (
                counted, _quote(prefix), source),
            "triage items", counted, len(items), sprints,
            sum(s in ctx.clock.window for _, s in items),
            triage=[row["id"] for row in newest], plugin=prefix))
    return out


def _uniq(xs):
    out = []
    for x in xs:
        if x is not None and x not in out:
            out.append(x)
    return out


def request_words(body):
    return {w for w in _WORDS.findall((body or "").lower()) if w not in STOP}


def same_request(ctx):
    """3 or more requests whose word sets overlap by 0.6 or more (each
    compared with the first of its group, in the order they were made),
    on 3 or more days, one of them in a recent sprint."""
    groups = []
    for r in ctx.data["requests"]:
        words = request_words(r["body"])
        if not words:
            continue
        for g in groups:
            first = g[0][1]
            if len(words & first) / len(words | first) >= JACCARD:
                g.append((r, words))
                break
        else:
            groups.append([(r, words)])
    out = []
    for g in groups:
        days = {r["created"][:10] for r, _ in g}
        sprints = ctx.clock.newest_first(ctx.clock.at(r["created"])
                                         for r, _ in g)
        recent = sum(1 for r, _ in g
                     if ctx.clock.at(r["created"]) in ctx.clock.window)
        if len(g) < MIN_REQUESTS or len(days) < MIN_REQUEST_DAYS \
                or not recent:
            continue
        shared = set.intersection(*(w for _, w in g))
        kind = "panel" if shared & VIEW_WORDS else "command"
        ids = [r["id"] for r, _ in g]
        counts = {}
        for _, w in g:
            for x in w:
                counts[x] = counts.get(x, 0) + 1
        top = sorted(shared or counts, key=lambda x: (-counts[x], x))[:2]
        out.append(suggestion(
            "same_request", str(ids[0]), kind,
            "You asked for much the same thing in %s on %s: %s. A command "
            "or a board panel could answer it." % (
                _n(len(ids), "request"), _n(len(days), "day"),
                _and("#%d" % i for i in ids)),
            "requests", "asked in %s on %s" % (_n(len(ids), "request"),
                                               _n(len(days), "day")),
            len(ids), sprints, recent, requests=ids,
            plugin="-".join(sorted(top)) or "request-%d" % ids[0]))
    return out


# ---------------------------------------------------------------- answers

def fold(events):
    """``{id: answer}`` from the ``plugin_suggestion`` events, oldest
    first: the newest ``create``, ``later`` or ``never`` per id; ``undo``
    takes the newest one back, leaving the one before it (a Not now that
    came back and was then answered again) or none; ``arrived`` adds to a
    ``create``. An answer is ``{answer, at, by, counts, sprints_started,
    detector, kind, plugin, task, entry, arrived}``."""
    out, earlier = {}, {}
    for e in events:
        d = _json(e.get("data"), {})
        sid, action = d.get("id"), d.get("action")
        if not isinstance(sid, str):
            continue
        if action == "undo":
            if sid in out:
                out.pop(sid)
                if earlier.get(sid):
                    out[sid] = earlier[sid].pop()
        elif action in ANSWERS:
            counts = d.get("counts") if isinstance(d.get("counts"),
                                                   dict) else {}
            if sid in out:
                earlier.setdefault(sid, []).append(out[sid])
            out[sid] = {"answer": action, "at": e.get("ts"),
                        "by": d.get("by"), "counts": counts,
                        "sprints_started": d.get("sprints_started"),
                        "detector": d.get("detector"),
                        "kind": d.get("kind"), "plugin": d.get("plugin"),
                        "task": d.get("task"), "entry": d.get("entry"),
                        "arrived": None}
        elif action == "arrived" and out.get(sid, {}).get("answer") \
                == "create":
            out[sid]["arrived"] = {k: d.get(k) for k in (
                "version", "digest", "task")}
            out[sid]["arrived"]["at"] = e.get("ts")
    return out


def came_back(answer, occurrences, sprints_started):
    """Whether a Not now answer has come back: :data:`COMEBACK_SPRINTS`
    more sprints have started since, or the occurrences grew by half of
    the answer's count and by at least :data:`COMEBACK_GROWTH`."""
    if answer["answer"] != "later":
        return False
    then = answer.get("sprints_started")
    if isinstance(then, int) and sprints_started - then >= COMEBACK_SPRINTS:
        return True
    was = (answer.get("counts") or {}).get("occurrences")
    if not isinstance(was, int):
        return False
    grew = occurrences - was
    return grew >= COMEBACK_GROWTH and 2 * grew >= was


def _stub(sid, answer):
    """An answered suggestion that no longer passes the rules: what its
    answer recorded."""
    detector = answer.get("detector") or sid.split(":", 1)[0]
    s = suggestion(detector, sid.split(":", 1)[-1], answer.get("kind"),
                   None, None, None, (answer.get("counts") or {}).get(
                       "occurrences") or 0, [], 0,
                   plugin=answer.get("plugin"))
    s["id"] = sid
    s["evidence"]["counts"]["sprints"] = s["saving"]["sprints"] = (
        answer.get("counts") or {}).get("sprints") or 0
    return s


# ---------------------------------------------------------------- entry

def suggest(conn, project, now=None, all=False, repo=None, taken=None):
    """The plugin suggestions for ``project``::

        {project, generated, history: {closed_sprints, done_tasks,
         enough}, suggestions: [...], answered: [...], note}

    ``suggestions``: the open ones (no answer, or a Not now that came
    back), most occurrences first; ``answered``: the created ones and,
    with ``all``, the declined ones too, each with its ``answer``;
    ``note``: why nothing is suggested, else None. ``repo``: the
    repository whose own task templates also count as pm's text and whose
    ``.pm/plugins/`` names are taken; ``taken``: the plugin names already
    in use (default: :func:`installed_names`). KeyError: unknown
    project."""
    now = now or _clock()
    data = load(conn, project)
    closed = sum(1 for s in data["sprints"] if s["status"] == "closed")
    done = sum(1 for t in data["tasks"]
               if t["status"] == "done" and not db.done_duplicate(t))
    enough = closed >= MIN_CLOSED_SPRINTS and done >= MIN_DONE
    out = {"project": project, "generated": now,
           "history": {"closed_sprints": closed, "done_tasks": done,
                       "enough": enough},
           "suggestions": [], "answered": [], "note": None}
    answers = fold(data["answers"])
    if not enough:
        out["note"] = ("Too little history for plugin suggestions: %s and "
                       "%s; they start at %d and %d." % (
                           _n(closed, "closed sprint"),
                           _n(done, "done task"), MIN_CLOSED_SPRINTS,
                           MIN_DONE))
        return out
    ctx = Ctx(data, repo)
    found = (repeated_task(ctx) + brief_step(ctx) + named_script(ctx)
             + problem_returns(ctx) + same_request(ctx) + repeated_triage(ctx))
    areas = frozen_areas(data["pages"])
    found = [c for c in found if not is_frozen(c, areas, ctx.by_slug)]
    taken = set(installed_names(repo) if taken is None else taken)
    for c in found:
        for k in [k for k in c if k.startswith("_")]:
            del c[k]
        if c["kind"] == "page" or c["detector"] == "brief_step":
            c["plugin"] = None
        elif c["plugin"] is not None:
            c["plugin"] = plugin_name(c["plugin"], taken)
    started = len(ctx.clock.started)
    current = {c["id"]: c for c in found}
    for c in found:
        a = answers.get(c["id"])
        if a is None:
            out["suggestions"].append(c)
        elif came_back(a, c["saving"]["occurrences"], started):
            c["answer"] = dict(a, back=True)
            out["suggestions"].append(c)
    for sid in sorted(answers):
        a = answers[sid]
        if a["answer"] == "later" and sid in current and came_back(
                a, current[sid]["saving"]["occurrences"], started):
            continue
        if a["answer"] != "create" and not all:
            continue
        s = current.get(sid) or _stub(sid, a)
        # The name the answer recorded: once its folder arrived, a fresh
        # count sees that name taken and would propose NAME-2.
        s["plugin"] = a.get("plugin") or s.get("plugin")
        if a["answer"] == "create":
            s["kind"] = a.get("kind") or s["kind"]
            if s["kind"] == "page":
                s["plugin"] = None
        if a.get("arrived"):
            # Whether the user enabled it since (pmtool.plugin_suggest_arrive).
            from pmtool import plugin_suggest_arrive
            a["arrived"]["enabled"] = plugin_suggest_arrive.enabled_info(
                conn, a.get("plugin"))
        s["answer"] = a
        out["answered"].append(s)
    out["suggestions"].sort(key=lambda c: (-c["saving"]["occurrences"],
                                           c["id"]))
    if not out["suggestions"]:
        out["note"] = NOTHING
    return out


# ---------------------------------------------------------------- text

WORDS = {"create": "Create it", "later": "Not now",
         "never": "Never suggest this again"}


def _day(ts):
    from pmtool import findings
    return findings._day(ts) if ts else "?"


def fmt_text(data, user=None):
    """``pm insights plugins`` text. For an agent reader the suggestions,
    which quote the project's own text, are inside a reference-data fence
    (:func:`pmtool.ref_fence.block`); the user reads them as they are."""
    from pmtool import ref_fence
    if user is None:
        user = ref_fence.for_user()
    h = data["history"]
    head = "Plugin suggestions for %s (%s, %s)" % (
        ref_fence.name(data["project"], user=user),
        _n(h["closed_sprints"], "closed sprint"),
        _n(h["done_tasks"], "done task"))
    body = []
    for i, s in enumerate(data["suggestions"], 1):
        body.append("%d. %s" % (i, s["sentence"]))
        body += _detail(s)
        if s.get("answer"):
            body.append("   back after %s on %s" % (
                WORDS[s["answer"]["answer"]], _day(s["answer"]["at"])))
    if data["answered"]:
        if body:
            body.append("")
        body.append("Answered:")
        for s in data["answered"]:
            a = s["answer"]
            line = "- %s: %s on %s" % (s["id"], WORDS[a["answer"]],
                                       _day(a["at"]))
            if a.get("task"):
                line += ", filed as %s" % a["task"]
            if a.get("arrived") and a["arrived"].get("enabled"):
                line += ", arrived, enabled on %s" % _day(
                    a["arrived"]["enabled"].get("at"))
            elif a.get("arrived"):
                line += ", arrived (not enabled until you run pm plugin " \
                        "enable %s)" % (s.get("plugin") or "NAME")
            body.append(line)
    lines = [head]
    if body:
        lines.append(ref_fence.block(
            "The suggestions, counted from the project's own tasks, "
            "knowledge base and requests", "\n".join(body),
            "task slugs, sprint names and sentences the project's people "
            "and agents wrote", user=user))
    if data["note"]:
        lines.append("note: " + data["note"])
    return "\n".join(lines)


def _detail(s):
    ev = s["evidence"]
    bits = ["id %s" % s["id"], "kind %s" % s["kind"]]
    if s.get("plugin"):
        bits.append("plugin %s" % s["plugin"])
    out = ["   " + "; ".join(bits)]
    shown = []
    if ev["tasks"]:
        more = len(ev["tasks"]) - SHOWN_TASKS
        shown.append("tasks: %s%s" % (", ".join(ev["tasks"][:SHOWN_TASKS]),
                                      " and %d more" % more if more > 0
                                      else ""))
    if ev["kb"]:
        shown.append("knowledge base: %s" % ", ".join(ev["kb"]))
    if ev["triage"]:
        shown.append("triage: %s" % ", ".join("#%d" % i for i in ev["triage"]))
    if ev["requests"]:
        shown.append("requests: %s" % ", ".join("#%d" % r
                                                for r in ev["requests"]))
    if ev["sprints"]:
        shown.append("sprints: %s" % ", ".join(sprint_label(x)
                                               for x in ev["sprints"]))
    if shown:
        out.append("   " + "; ".join(shown))
    out.append("   counted: %s" % s["saving"]["text"])
    return out
