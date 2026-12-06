"""The knowledge base: shared, per-project knowledge for agents (and the
user), stored in the v12 tables. Design and the paper behind it:
``docs/kb/design.md``; commands: :mod:`pmtool.kb_cli` (``pm kb``).

An **entry** is one recurring problem (``kind="problem"``: its summary is
the diagnosis) or one wiki page (``kind="page"``: how the project works,
a convention). A problem collects an ordered, **append-only** list of
**attempts** (the change, why, what it was expected to do, the files it
touched) and, for each attempt, its **outcome** (worked / failed / mixed /
unknown, and what was observed). Nothing here updates an attempt's text or
an outcome once written: a corrected outcome is a new record that names
the one it corrects. Failed attempts are kept like the others.

Every write records **provenance** (:func:`provenance`): who wrote it
(the user or an agent, from :func:`pmtool.text_mask.cli_writer`), which
author role and host, and the task, run, model and commit it came from.
pm fills it from the environment and the arguments, validated (the task
and run must exist); see the design doc for what an agent can spoof.

Edits, links, removals and restores of an entry are rows of
``kb_history`` with the fields before and after, so the entry's past can
be rebuilt (``get_entry(..., history=True)``). Removing is the user's
action: a soft delete (``removed`` set), undone by :func:`restore_entry`;
:func:`purge_entry` deletes a removed entry for good.

Free text (title, summary, body, change, rationale, predicted, observed)
is masked for agents and stored as typed for the user
(:mod:`pmtool.text_mask`); slugs, tags, files, task links and the
provenance fields are identifiers, refused if they look like a secret.

The knowledge base is the built-in plugin ``kb``
(``pmtool/plugins/builtin/kb/``): :func:`enabled` says whether it is on
for a project. The data stays when it is off. Standard library only.
"""

import json
import os
import re
import sys

from pmtool import db, storage  # text_mask: where it is used

PLUGIN = "kb"
KINDS = ("problem", "page")
STATUSES = ("worked", "failed", "mixed", "unknown")
ACTIONS = ("add", "edit", "remove", "restore", "link", "unlink")
# Who wrote it: "you" is the user at a terminal (or the board); the rest
# are agent roles. "agent" is an agent that didn't say which.
AGENT_AUTHORS = ("pm", "worker", "lead", "assistant", "qa", "agent")
# pm itself, from its stored settings: the page pm keeps about how it is set
# up on a project (pmtool/kb_setup.py). Not an agent and not the user, and
# not an author anyone can name (`--author`, an import file): CLI_AUTHORS.
FACTS_AUTHOR = "pm-facts"
AUTHORS = ("you",) + AGENT_AUTHORS + (FACTS_AUTHOR,)
CLI_AUTHORS = ("you",) + AGENT_AUTHORS
# The host the writing process ran in (from the environment; "board" for
# the user's edits on the board, plugins/builtin/kb; "import" for rows
# `pm kb import` copied from a file, whose author, task, commit and date
# are what the file claims: pmtool/kb_import.py).
HOSTS = ("terminal", "claude-code", "codex", "antigravity", "pm-agent",
         "script", "board", "import")
IMPORT_HOST = "import"
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}:\d{2}Z)?$")
MAX_TITLE = 200
MAX_SUMMARY = 4000
MAX_TEXT = storage.MAX_BODY        # body, change, rationale, ...
# A page's body may be longer: a spike's whole write-up is stored as its
# page (pmtool/kb_spike.py). 48,000 characters still fits one board request
# (server.MAX_BODY, 64 KB) when the user edits it there.
MAX_PAGE_BODY = 48000
# Briefs carry a longer page in its brief form (:func:`brief_body`): the
# summary and the page's whole sections that fit in this many characters,
# decision and reasoning first, and a line naming what was left out.
BRIEF_PAGE_CHARS = 6000
# Sections a brief keeps first from a long page (their heading starts so).
BRIEF_FIRST = ("decision", "recommendation", "why", "reasoning",
               "conclusion", "answer", "summary", "result")
# Event data keeps a changed field's text only up to this long (the
# entry's history has the whole text).
EVENT_TEXT_MAX = MAX_TEXT
MAX_TAGS = 16
MAX_FILES = 50
MAX_FILE_LEN = 300
_COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")
_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,99}$")
PROV_FIELDS = ("writer", "author", "host", "task", "run", "model",
               "commit_sha")


class NotYours(ValueError):
    """An agent tried a user-only action (remove, restore, purge)."""


# ---------------------------------------------------------------- on/off

def _builtin_dir():
    """``pmtool.plugins.kernel.BUILTIN_DIR``, without importing the plugin
    kernel when nothing has yet (``pm status`` asks; the kernel's imports
    cost about 3 ms): what moves it (a test) has imported the kernel."""
    kernel = sys.modules.get("pmtool.plugins.kernel")
    if kernel is not None:
        return kernel.BUILTIN_DIR
    from pmtool import plugins
    return os.path.join(os.path.dirname(os.path.abspath(plugins.__file__)),
                        "builtin")


def off_reason(conn, project, no_plugins=False):
    """Why the knowledge base is off for ``project``, or None when it is
    on: plugins off for this run (``--no-plugins``, ``PM_NO_PLUGINS``),
    the built-in plugin missing, or ``kb`` disabled (globally or for the
    project: ``pm plugin disable kb [--this-project]``)."""
    from pmtool.plugins import boot, state
    if no_plugins or boot.disabled():
        return "plugins are off for this run"
    if not os.path.isfile(os.path.join(_builtin_dir(), PLUGIN,
                                       "pm-plugin.json")):
        return "the built-in plugin kb is not installed"
    st = state.read_conn(conn, project)
    if PLUGIN in st.disabled:
        return "the built-in plugin kb is disabled"
    if PLUGIN in st.project_disabled:
        return "the built-in plugin kb is disabled for project %s" % project
    return None


def enabled(conn, project, no_plugins=False):
    """Is the knowledge base on for ``project``? (Brief injection and the
    board check this; off means no ``pm kb`` and nothing injected.)"""
    return off_reason(conn, project, no_plugins) is None


# ------------------------------------------------------------ provenance

def detect_host(writer, environ=None):
    """The host from the environment: ``codex`` (``CODEX_THREAD_ID``),
    ``antigravity`` (``ANTIGRAVITY_AGENT``), ``claude-code``
    (``CLAUDECODE``), ``pm-agent`` (only ``PM_AGENT``: a process pm
    started), else ``terminal`` for the user and ``script`` for anything
    else (no terminal, no agent variable)."""
    from pmtool import text_mask
    from pmtool import plugin_trust  # the one marker -> host mapping
    env = os.environ if environ is None else environ
    kind = plugin_trust.host_kind(env)
    if kind:
        return kind
    if env.get("PM_AGENT"):
        return "pm-agent"
    return "terminal" if writer == text_mask.USER else "script"


def provenance(conn, project, writer=None, author=None, task=None, run=None,
               model=None, commit=None, environ=None):
    """The provenance of a write, validated: ``{writer, author, host,
    task, run, model, commit_sha}``. ``task``/``run``/``model`` default to
    the worker variables pm sets for a worker run (``PM_WORKER_TASK``,
    ``PM_WORKER_RUN``, ``PM_WORKER_MODEL``). The task must exist in the
    project and the run must be one of its runs; ``author`` "you" only for
    the user, an agent role otherwise (default: ``worker`` in a worker
    run, else ``agent``)."""
    from pmtool import text_mask
    env = os.environ if environ is None else environ
    writer = text_mask.check_writer(writer)
    if task is None and env.get("PM_WORKER_TASK"):
        task = env.get("PM_WORKER_TASK")
        if run is None and env.get("PM_WORKER_RUN"):
            run = env.get("PM_WORKER_RUN")
    if model is None and env.get("PM_WORKER_MODEL"):
        model = env.get("PM_WORKER_MODEL")
    if author is None:
        if writer == text_mask.USER:
            author = "you"
        else:
            author = "worker" if env.get("PM_WORKER_TASK") else "agent"
    prov = {"writer": writer, "author": author,
            "host": detect_host(writer, env), "task": task, "run": run,
            "model": model, "commit_sha": commit}
    return clean_provenance(conn, project, prov)


def clean_provenance(conn, project, prov):
    """``prov`` checked (see :func:`provenance`); ValueError/KeyError."""
    from pmtool import text_mask
    p = dict(prov or {})
    writer = text_mask.check_writer(p.get("writer"))
    author = p.get("author") or ("you" if writer == text_mask.USER
                                 else "agent")
    storage.check_choice("author", author, AUTHORS)
    if writer == text_mask.AGENT and author == "you":
        raise ValueError("author \"you\" is for the user at a terminal; an "
                         "agent writes as one of: %s"
                         % ", ".join(AGENT_AUTHORS))
    host = p.get("host") or ("terminal" if writer == text_mask.USER
                             else "script")
    storage.check_choice("host", host, HOSTS)
    task = p.get("task")
    if task in ("", None):
        task = None
    else:
        task = db._clean_slug(task)
        # An imported row keeps the task its file names even when this
        # project has no such task (it is a claim, shown as imported).
        if db.get_task(conn, project, task) is None and \
                host != IMPORT_HOST:
            raise KeyError("no task %r in project %r" % (task, project))
    run = p.get("run")
    if run in ("", None):
        run = None
    else:
        try:
            run = int(str(run).lstrip("#"))
        except ValueError:
            raise ValueError("run must be a run number, got %r" % (run,))
        if task is None:
            raise ValueError("a run needs its task (--task)")
        from pmtool import runs
        if run not in [r["run"] for r in runs.list_runs(conn, project,
                                                         task)]:
            raise KeyError("task %r has no run #%d" % (task, run))
    model = p.get("model")
    if model in ("", None):
        model = None
    else:
        if not isinstance(model, str) or not _MODEL_RE.match(model):
            raise ValueError("model must be a model name or id (letters, "
                             "digits and . _ : / @ + -)")
        text_mask.check_identifier("model", model)
    commit = p.get("commit_sha")
    if commit in ("", None):
        commit = None
    else:
        commit = str(commit).strip().lower()
        if not _COMMIT_RE.match(commit):
            raise ValueError("commit must be a commit hash (7 to 40 hex "
                             "characters)")
    return {"writer": writer, "author": author, "host": host, "task": task,
            "run": run, "model": model, "commit_sha": commit}


def _prov(conn, project, writer, prov):
    if prov is None:
        prov = {"writer": writer}
    else:
        prov = dict(prov, writer=writer if writer is not None
                    else prov.get("writer"))
    return clean_provenance(conn, project, prov)


def _prov_out(row):
    """The provenance part of a row, as shown (``commit`` for
    ``commit_sha``)."""
    return {"writer": row["writer"], "author": row["author"],
            "host": row["host"], "task": row["task"], "run": row["run"],
            "model": row["model"], "commit": row["commit_sha"]}


def _prov_values(p):
    return tuple(p[k] for k in PROV_FIELDS)


_PROV_COLS = ", ".join(PROV_FIELDS)
_PROV_QS = ", ".join("?" * len(PROV_FIELDS))


# ---------------------------------------------------------------- checks

def check_kind(kind):
    return storage.check_choice("kind", kind, KINDS)


def check_status(status):
    return storage.check_choice("status", status, STATUSES)


def clean_tags(tags):
    """Tags as a sorted, de-duplicated list (label rules: lower case, 1-32
    characters of a-z, 0-9, space, ``-``, ``_``; refused if secret-like).
    A comma-separated string or a list."""
    if tags is None:
        return []
    if isinstance(tags, str):
        tags = [t for t in tags.split(",") if t.strip()]
    out = set()
    for t in tags:
        try:
            out.add(db.clean_label(t))
        except ValueError as e:  # SecretLike too: same class, same words
            raise type(e)(str(e).replace("label", "tag"))
    if len(out) > MAX_TAGS:
        raise ValueError("an entry can have at most %d tags" % MAX_TAGS)
    return sorted(out)


def clean_files(files):
    """Paths an attempt touched: a list of one-line strings (identifiers:
    refused if secret-like)."""
    from pmtool import text_mask
    out = []
    for f in files or ():
        f = storage.clean_name("file", f, MAX_FILE_LEN)
        text_mask.check_identifier("file path", f)
        if f not in out:
            out.append(f)
    if len(out) > MAX_FILES:
        raise ValueError("an attempt can list at most %d files" % MAX_FILES)
    return out


def _text(conn, writer, field, value, max_len=MAX_TEXT, allow_empty=True):
    from pmtool import text_mask
    v = storage.clean_body(field, value if value is not None else "",
                           max_len=max_len, allow_empty=allow_empty)
    return text_mask.prepare(conn, writer, v)


def max_body(kind):
    """The longest body an entry of ``kind`` may have."""
    return MAX_PAGE_BODY if kind == "page" else MAX_TEXT


def _title(conn, writer, value):
    from pmtool import text_mask
    return text_mask.prepare(conn, writer,
                             storage.clean_name("title", value, MAX_TITLE))


# ---------------------------------------------------------------- reading

def _entry_row(conn, project, slug):
    from pmtool import skill_source_privacy
    row = conn.execute("SELECT * FROM kb_entries WHERE project = ? AND"
                       " slug = ? AND " + skill_source_privacy.visible_object(
                           conn, "knowledge", "kb_entries"), (project, slug)).fetchone()
    if row is None:
        raise KeyError("no knowledge base entry %r in project %r (see `pm "
                       "kb list`)" % (slug, project))
    return row


def _links(conn, entry_id):
    return [r[0] for r in conn.execute(
        "SELECT task FROM kb_links WHERE entry_id = ? ORDER BY task",
        (entry_id,))]


def _base(row):
    return {"slug": row["slug"], "kind": row["kind"], "title": row["title"],
            "summary": row["summary"], "tags": json.loads(row["tags"]),
            "removed": row["removed"], "created": row["created"],
            "updated": row["updated"]}


def _outcome(row):
    return {"id": row["id"], "status": row["status"],
            "observed": row["observed"], "corrects": row["corrects"],
            "provenance": _prov_out(row), "created": row["created"]}


# ------------------------------------------------------------------ basis
#
# Who saw an outcome (docs/kb/design.md section 7, "Claimed and
# observed"). The status says what happened; the basis says who saw it:
# ``claimed`` (written by the author of the change or by whoever merged
# it, from the change's own checks) or ``observed`` (seen by someone else
# afterwards: QA, the user, a later task or run). It is derived from the
# columns every outcome already has (author, writer, host, task, run,
# created, its place in the attempt's chain), the same way for outcomes
# written before this rule existed: nothing is stored or rewritten.

BASES = ("claimed", "observed")
# Authors whose outcome is an observation by itself: QA's tests and the
# user (at a terminal or on the board).
OBSERVERS = ("qa", "you")
# A claimed outcome with one of these statuses waits for someone to
# observe it (``pm kb list --claimed``); a claimed failure doesn't: nobody
# is taking a fix on trust.
AWAITING = ("worked", "mixed", "unknown")


def _one_command(a, o):
    """Was outcome ``o`` written with attempt ``a`` in one command (``pm kb
    attempt --outcome``, the board's Add attempt with an outcome, an import
    of both with the same full timestamp)?"""
    p, q = o.get("provenance") or {}, a.get("provenance") or {}
    return (o.get("created") == a.get("created") and
            len(o.get("created") or "") > 10 and
            all(p.get(k) == q.get(k) for k in ("writer", "author", "host")))


def _run_words(task, run):
    return "task %s%s" % (task, " run %d" % run if run else "")


def imported(o):
    """Was row ``o`` (an attempt or an outcome) added by ``pm kb import``
    (host ``import``)? Its author, task and date are its file's claims."""
    return (o.get("provenance") or {}).get("host") == IMPORT_HOST


def outcome_basis(a, i):
    """``(basis, observer)`` of outcome ``i`` of attempt ``a`` (an attempt
    as :func:`get_entry` gives it: ``provenance``, ``created`` and
    ``outcomes`` oldest first). An imported outcome (host ``import``) is
    a claim: its author is what its file says, and anyone can write a
    file, so pm can't know that QA, the user or another task saw it; what
    the file says is :func:`stated_basis`, shown as the file's statement
    (:func:`check_label`). It is observed only when someone observes it
    here (a later, native outcome). Every other outcome follows
    :func:`stated_basis`."""
    if imported(a["outcomes"][i]):
        return "claimed", None
    return stated_basis(a, i)


def stated_basis(a, i):
    """``(basis, observer)`` that the columns of outcome ``i`` of attempt
    ``a`` say, as :func:`outcome_basis` reads a native outcome; for an
    imported one, what its file says. The rule, in order:

    0. written with its attempt in one command (the first outcome, with
       the attempt's timestamp, author, writer and host): claimed;
    1. by QA or the user (author ``qa`` or ``you``): observed by them;
    2. naming a task other than the attempt's, when the attempt names one
       (``--observed-by TASK``, or a run of another task recording it):
       observed by that task (and run);
    3. a correction (not the first outcome) by an author who is neither
       the attempt's nor any earlier outcome's, naming no task or one
       that isn't the change's own (the review and merge of a change are
       in its task, so the PM's ``--correct`` at review with ``--task``
       stays a claim; when the attempt names no task, an outcome naming
       any task counts as from its own): observed by that author;
    4. anything else: claimed (a worker on its own change, the PM or a
       lead at review or merge, the same author correcting itself).

    ``observer`` is None for a claim, else ``qa``, ``you``, an author role
    or ``task SLUG [run N]``."""
    o = a["outcomes"][i]
    p, q = o.get("provenance") or {}, a.get("provenance") or {}
    if i == 0 and _one_command(a, o):
        return "claimed", None
    if p.get("author") in OBSERVERS:
        return "observed", p["author"]
    if p.get("task") and q.get("task") and p["task"] != q["task"]:
        return "observed", _run_words(p["task"], p.get("run"))
    # An outcome from the change's own task: its review and merge. When
    # the attempt names no task, any task the outcome names counts so.
    same_task = bool(p.get("task")) and q.get("task") in (None, p["task"])
    if i and not same_task:
        before = {q.get("author")} | {(x.get("provenance") or {})
                                      .get("author")
                                      for x in a["outcomes"][:i]}
        if p.get("author") not in before:
            return "observed", p.get("author")
    return "claimed", None


def awaiting(a):
    """Does attempt ``a``'s current outcome wait to be observed (claimed,
    and not a failure)?"""
    o = a.get("outcome")
    return bool(o) and o.get("basis") == "claimed" and \
        o["status"] in AWAITING


def basis_label(o):
    """An outcome's basis in words: ``claimed`` or ``observed by qa``
    (``you``, a role, ``task X run N``)."""
    if o.get("basis") == "observed":
        return "observed by %s" % (o.get("observer") or "someone else")
    return "claimed"


# The key of what an imported outcome's file says about who saw it
# (``observed by qa``, ``claimed``: :func:`stated_basis` in words), on
# imported outcomes only.
STATED_KEY = "file_says"


def _attempts(conn, entry_id):
    attempts = []
    by_id = {}
    for r in conn.execute("SELECT * FROM kb_attempts WHERE entry_id = ?"
                          " ORDER BY seq", (entry_id,)):
        a = {"seq": r["seq"], "change": r["change"],
             "rationale": r["rationale"], "predicted": r["predicted"],
             "files": json.loads(r["files"]), "provenance": _prov_out(r),
             "created": r["created"], "outcome": None, "outcomes": []}
        attempts.append(a)
        by_id[r["id"]] = a
    if by_id:
        for o in conn.execute(
                "SELECT o.* FROM kb_outcomes o JOIN kb_attempts a ON"
                " a.id = o.attempt_id WHERE a.entry_id = ? ORDER BY o.id",
                (entry_id,)):
            a = by_id[o["attempt_id"]]
            a["outcomes"].append(_outcome(o))
            a["outcome"] = a["outcomes"][-1]
    named = _expected(conn, [entry_id], [o["id"] for a in attempts
                                         for o in a["outcomes"]])
    for a in attempts:
        for o in a["outcomes"]:
            o[EXPECT_KEY] = named.get(o["id"])
        _label(a)
    return attempts


def _label(a):
    """The wording every reader shows for attempt ``a`` (pm kb show, the
    briefs, export and the board's Knowledge page read these fields; none
    words it again): ``a["status_label"]`` (:func:`status_word`),
    ``a["basis_label"]`` (:func:`basis_words`), and per
    outcome ``label`` (:func:`outcome_label`) and ``check``
    (:func:`check_label`)."""
    for i, o in enumerate(a["outcomes"]):
        o["basis"], o["observer"] = outcome_basis(a, i)
        if imported(o):
            b, who = stated_basis(a, i)
            o[STATED_KEY] = basis_label({"basis": b, "observer": who})
        o["label"] = outcome_label(a, i)
        o["check"] = check_label(o)
    cur = a.get("outcome")
    a["basis"] = cur["basis"] if cur else None
    a["awaiting"] = awaiting(a)
    a["basis_label"] = basis_words(a)
    a["status_label"] = status_word(a)
    return a


def _counts(attempts):
    """``{worked, failed, mixed, unknown, pending, claimed}`` by current
    outcome (``claimed``: how many of them wait to be observed,
    :func:`awaiting`), and ``claims``: ``{status: n}`` of those."""
    c = {s: 0 for s in STATUSES}
    c["pending"] = 0
    c["claimed"] = 0
    claims = {}
    for a in attempts:
        o = a.get("outcome")
        c[o["status"] if o else "pending"] += 1
        if awaiting(a):
            c["claimed"] += 1
            claims[o["status"]] = claims.get(o["status"], 0) + 1
    return c, claims


def counts_text(counts, claims, n):
    """``3 attempts: 1 worked (claimed), 1 failed, 1 pending`` (``2 worked
    (1 claimed)`` when only some are), or ``""`` for none: a claimed
    status never reads as a plain one."""
    if not n:
        return ""
    parts = []
    for k in STATUSES + ("pending",):
        if not counts.get(k):
            continue
        s = "%d %s" % (counts[k], k)
        m = (claims or {}).get(k, 0)
        if m:
            s += " (claimed)" if m == counts[k] else " (%d claimed)" % m
        parts.append(s)
    return "%d attempt%s: %s" % (n, "" if n == 1 else "s", ", ".join(parts))


def _creator(conn, entry_id):
    r = conn.execute("SELECT * FROM kb_history WHERE entry_id = ? AND"
                     " action = 'add' ORDER BY id LIMIT 1",
                     (entry_id,)).fetchone()
    return _prov_out(r) if r is not None else None


def history(conn, project, slug):
    """The entry's ``kb_history`` rows, oldest first: ``[{id, action,
    before, after, provenance, created}]``."""
    e = _entry_row(conn, project, slug)
    return [{"id": r["id"], "action": r["action"],
             "before": json.loads(r["before"]),
             "after": json.loads(r["after"]), "provenance": _prov_out(r),
             "created": r["created"]}
            for r in conn.execute("SELECT * FROM kb_history WHERE entry_id"
                                  " = ? ORDER BY id", (e["id"],))]


def get_entry(conn, project, slug, with_history=False):
    """One entry with everything: the list fields (:func:`list_entries`)
    plus ``body``, ``attempts`` (each ``{seq, change, rationale,
    predicted, files, provenance, created, outcome, outcomes}``: ``outcome``
    is the current one or None, ``outcomes`` all of them, oldest first)
    and, with ``with_history``, ``history``. KeyError if missing (a
    removed entry is returned, with ``removed`` set)."""
    slug = db._clean_slug(slug)
    row = _entry_row(conn, project, slug)
    e = _base(row)
    e["body"] = row["body"]
    e["tasks"] = _links(conn, row["id"])
    e["attempts"] = _attempts(conn, row["id"])
    e["counts"], e["claims"] = _counts(e["attempts"])
    e["created_by"] = _creator(conn, row["id"])
    if slug.startswith("source-run-"):
        from pmtool import skill_source_outputs
        used = skill_source_outputs.sources_used(conn, "knowledge", row["id"], project)
        if used:
            e["sources_used"] = used
    if with_history:
        e["history"] = history(conn, project, slug)
    return e


def _summaries(conn, project, rows):
    """List fields for entry rows: tasks, attempt counts, latest."""
    if not rows:
        return []
    ids = [r["id"] for r in rows]
    qs = ",".join("?" * len(ids))
    links = {}
    for r in conn.execute("SELECT entry_id, task FROM kb_links WHERE"
                          " entry_id IN (%s) ORDER BY task" % qs, ids):
        links.setdefault(r[0], []).append(r[1])
    by_entry = light_attempts(conn, ids)
    out = []
    for r in rows:
        e = _base(r)
        att = by_entry.get(r["id"], [])
        e["tasks"] = links.get(r["id"], [])
        e["attempts"] = len(att)
        e["counts"], e["claims"] = _counts(att)
        last = att[-1] if att else None
        e["latest"] = None if last is None else {
            "seq": last["seq"],
            "status": last["outcome"]["status"] if last["outcome"] else None,
            "basis": last["basis"]}
        out.append(e)
    return out


def light_attempts(conn, entry_ids, expected=True):
    """``{entry_id: [attempt]}`` for the given entries, each attempt
    without its text (``{id, seq, provenance, created, outcomes, outcome,
    basis, awaiting, status_label}``, outcomes ``{id, status, corrects,
    provenance, created, basis, observer, label, check}``): what lists,
    counts and the findings need to say who saw each outcome, in two
    statements (two more for each outcome's ``expected_observer``; leave
    them out with ``expected=False``)."""
    ids = list(entry_ids)
    if not ids:
        return {}
    qs = ",".join("?" * len(ids))
    out, by_id = {}, {}
    for r in conn.execute("SELECT id, entry_id, seq, created, %s FROM"
                          " kb_attempts WHERE entry_id IN (%s) ORDER BY"
                          " entry_id, seq" % (_PROV_COLS, qs), ids):
        a = {"id": r["id"], "seq": r["seq"], "provenance": _prov_out(r),
             "created": r["created"], "outcome": None, "outcomes": []}
        out.setdefault(r["entry_id"], []).append(a)
        by_id[r["id"]] = a
    for o in conn.execute(
            "SELECT o.id, o.attempt_id, o.status, o.corrects, o.created, %s"
            " FROM kb_outcomes o JOIN kb_attempts a ON a.id = o.attempt_id"
            " WHERE a.entry_id IN (%s) ORDER BY o.id"
            % (", ".join("o." + c for c in PROV_FIELDS), qs), ids):
        a = by_id[o["attempt_id"]]
        a["outcomes"].append({"id": o["id"], "status": o["status"],
                              "corrects": o["corrects"],
                              "provenance": _prov_out(o),
                              "created": o["created"]})
        a["outcome"] = a["outcomes"][-1]
    named = _expected(conn, ids, [o["id"] for att in out.values()
                                  for a in att for o in a["outcomes"]]) \
        if expected else {}
    for att in out.values():
        for a in att:
            for o in a["outcomes"]:
                o[EXPECT_KEY] = named.get(o["id"])
            _label(a)
    return out


def count_claimed(conn, project):
    """How many claims wait to be observed (:func:`claimed_outcomes`,
    counted in three statements: for ``pm status``)."""
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM kb_entries WHERE project = ? AND removed IS NULL",
        (project,))]
    return sum(1 for att in light_attempts(conn, ids, expected=False)
               .values() for a in att if a["awaiting"])


def claimer_words(row):
    """Who made a claim, for :func:`claimed_outcomes`' rows: ``claimed by
    worker``, or for an imported one ``imported claim, the file says by
    qa`` (its author is the file's statement)."""
    if row.get("host") == IMPORT_HOST:
        return "imported claim, the file says by %s" % row["author"]
    return "claimed by %s" % row["author"]


def claimed_outcomes(conn, project, tasks=None):
    """Claimed outcomes not yet observed (:func:`awaiting`), oldest claim
    first: ``[{entry, title, attempt, status, author, host, task, run,
    commit, created, attempt_task, attempt_created, expected_observer,
    merge_sha}]`` (``expected_observer``: who the claim says will observe
    it, or None: no observer named; the
    current outcome's provenance; ``attempt_task`` the attempt's;
    ``merge_sha`` the task's merge, or None). With ``tasks`` only those of
    an attempt or outcome of those tasks."""
    rows = conn.execute("SELECT id, slug, title FROM kb_entries WHERE"
                        " project = ? AND removed IS NULL", (project,)
                        ).fetchall()
    names = {r["id"]: (r["slug"], r["title"]) for r in rows}
    want = None if tasks is None else {db._clean_slug(t) for t in tasks}
    out, merges = [], {}
    for eid, att in light_attempts(conn, names).items():
        for a in att:
            if not a["awaiting"]:
                continue
            o, q = a["outcome"], a["provenance"]
            p = o["provenance"]
            if want is not None and not ({p["task"], q["task"]} & want):
                continue
            task = q["task"] or p["task"]
            if task and task not in merges:
                from pmtool import qa
                t = db.get_task(conn, project, task)
                merges[task] = qa.merge_sha(conn, project, t) if t else None
            out.append({"entry": names[eid][0], "title": names[eid][1],
                        "attempt": a["seq"], "status": o["status"],
                        "author": p["author"], "host": p["host"],
                        "task": p["task"], "run": p["run"],
                        "commit": p["commit"], "created": o["created"],
                        "attempt_task": q["task"],
                        "attempt_created": a["created"],
                        EXPECT_KEY: o.get(EXPECT_KEY),
                        "merge_sha": merges.get(task) if task else None})
    out.sort(key=lambda x: (x["created"] or "", x["entry"], x["attempt"]))
    return out


def list_entries(conn, project, kind=None, tag=None, task=None,
                 removed=False):
    """Entries, most recently updated first: ``[{slug, kind, title,
    summary, tags, tasks, attempts, counts, latest, removed, created,
    updated}]`` (``counts``: worked/failed/mixed/unknown/pending attempts
    by current outcome; ``latest``: ``{seq, status}`` of the last attempt
    or None). ``removed``: the removed entries instead of the live ones."""
    sql = ("SELECT * FROM kb_entries WHERE project = ? AND removed IS %s"
           % ("NOT NULL" if removed else "NULL"))
    from pmtool import skill_source_privacy
    sql += " AND " + skill_source_privacy.visible_object(conn, "knowledge", "kb_entries")
    args = [project]
    if kind is not None:
        sql += " AND kind = ?"
        args.append(check_kind(kind))
    if task is not None:
        sql += " AND id IN (SELECT entry_id FROM kb_links WHERE task = ?)"
        args.append(db._clean_slug(task))
    rows = conn.execute(sql + " ORDER BY updated DESC, id DESC",
                        args).fetchall()
    if tag is not None:
        t = clean_tags([tag])[0]
        rows = [r for r in rows if t in json.loads(r["tags"])]
    return _summaries(conn, project, rows)


# ---------------------------------------------------------------- search

_TERM_RE = re.compile(r"[^\W_]+(?:[-_.][^\W_]+)*", re.UNICODE)
# Where a term matched, and what that is worth.
WEIGHTS = (("title", 8), ("slug", 6), ("tags", 6), ("summary", 4),
           ("body", 2), ("attempts", 1))


def _like(term):
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%") \
        .replace("_", "\\_") + "%"


def _terms(query):
    if not isinstance(query, str):
        raise ValueError("query must be text")
    terms = []
    for t in _TERM_RE.findall(query.lower()):
        if t not in terms:
            terms.append(t)
    if not terms:
        raise ValueError("search for at least one word")
    return terms[:12]


def _snippet(text, term, width=140):
    i = text.lower().find(term)
    if i < 0:
        return ""
    start = max(0, i - width // 3)
    s = " ".join(text[start:start + width].split())
    return ("..." if start else "") + s + \
        ("..." if start + width < len(text) else "")


def search(conn, project, query, kind=None, limit=20):
    """Plain-text search over titles, slugs, tags, summaries, page bodies
    and attempts (change, rationale, prediction, observed outcomes) of the
    live entries. Every word must match somewhere (case-insensitive
    ``LIKE``); results are ranked by where the words matched (title 8,
    slug and tags 6, summary 4, body 2, attempts 1, summed over words),
    then by most recently updated. ``[{slug, kind, title, summary, tags,
    tasks, attempts, counts, latest, removed, created, updated, score,
    matched, snippet}]``."""
    terms = _terms(query)
    if not isinstance(limit, int) or limit < 1:
        raise ValueError("limit must be a positive number")
    att = ("EXISTS (SELECT 1 FROM kb_attempts a LEFT JOIN kb_outcomes o ON"
           " o.attempt_id = a.id WHERE a.entry_id = e.id AND (a.change LIKE"
           " ?1 ESCAPE '\\' OR a.rationale LIKE ?1 ESCAPE '\\' OR a.predicted"
           " LIKE ?1 ESCAPE '\\' OR o.observed LIKE ?1 ESCAPE '\\'))")
    entry = ("e.title LIKE ?1 ESCAPE '\\' OR e.slug LIKE ?1 ESCAPE '\\' OR"
             " e.tags LIKE ?1 ESCAPE '\\' OR e.summary LIKE ?1 ESCAPE '\\' OR"
             " e.body LIKE ?1 ESCAPE '\\'")
    rows = None
    for t in terms:
        sql = ("SELECT e.* FROM kb_entries e WHERE e.project = ?2 AND"
               " e.removed IS NULL AND ((%s) OR %s)" % (entry, att))
        from pmtool import skill_source_privacy
        sql += " AND " + skill_source_privacy.visible_object(conn, "knowledge", "e")
        args = [_like(t), project]
        if kind is not None:
            sql += " AND e.kind = ?3"
            args.append(check_kind(kind))
        found = {r["id"]: r for r in conn.execute(sql, args)}
        rows = found if rows is None else {
            k: v for k, v in rows.items() if k in found}
        if not rows:
            return []
    ranked = []
    for r in rows.values():
        fields = {"title": r["title"], "slug": r["slug"],
                  "tags": " ".join(json.loads(r["tags"])),
                  "summary": r["summary"], "body": r["body"],
                  "attempts": _attempt_text(conn, r["id"])}
        low = {k: v.lower() for k, v in fields.items()}
        score, matched, snippet = 0, set(), ""
        for t in terms:
            best = 0
            for name, w in WEIGHTS:
                if t in low[name]:
                    best = max(best, w)
                    matched.add(name)
            score += best
        for name in ("summary", "body", "attempts"):
            for t in terms:
                snippet = snippet or _snippet(fields[name], t)
        if len(terms) > 1 and " ".join(query.lower().split()) in low["title"]:
            score += 4
        ranked.append((score, r, [n for n, _ in WEIGHTS if n in matched],
                       snippet))
    # Highest score first, then the most recently updated.
    ranked.sort(key=lambda x: (x[1]["updated"], x[1]["id"]), reverse=True)
    ranked.sort(key=lambda x: x[0], reverse=True)
    ranked = ranked[:limit]
    out = _summaries(conn, project, [x[1] for x in ranked])
    for e, (score, _, matched, snippet) in zip(out, ranked):
        e.update(score=score, matched=matched, snippet=snippet)
    return out


def _attempt_text(conn, entry_id):
    parts = []
    for a in conn.execute(
            "SELECT a.change, a.rationale, a.predicted, (SELECT"
            " group_concat(o.observed, ' ') FROM kb_outcomes o WHERE"
            " o.attempt_id = a.id) FROM kb_attempts a WHERE"
            " a.entry_id = ? ORDER BY a.seq", (entry_id,)):
        parts.extend(x for x in a if x)
    return "\n".join(parts)


# ---------------------------------------------------------------- writing

def _dump(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _record(conn, entry_id, action, before, after, p, ts):
    """A ``kb_history`` row (inside the caller's transaction)."""
    conn.execute(
        "INSERT INTO kb_history (entry_id, action, before, after, %s,"
        " created) VALUES (?, ?, ?, ?, %s, ?)" % (_PROV_COLS, _PROV_QS),
        (entry_id, action, _dump(before), _dump(after)) + _prov_values(p)
        + (ts,))


def _ev(p, data):
    """Event data: ``data`` plus who wrote it (never the full text of
    attempts: events stay short; the tables hold the record)."""
    d = dict(data, author=p["author"], writer=p["writer"])
    if p["task"]:
        d["task"] = p["task"]
    if p["run"] is not None:
        d["run"] = p["run"]
    return d


def _user_only(writer, what):
    from pmtool import text_mask
    if text_mask.check_writer(writer) != text_mask.USER:
        raise NotYours("%s is the user's action: agents add and edit "
                       "knowledge but don't remove it (ask the user, or "
                       "add an attempt or edit that says it is out of "
                       "date)" % what)


def _check_task(conn, project, task):
    slug = db._clean_slug(task)
    if db.get_task(conn, project, slug) is None:
        raise KeyError("no task %r in project %r" % (slug, project))
    return slug


def add_entry(conn, project, slug, title, kind="problem", summary="",
              body="", tags=(), tasks=(), writer=None, prov=None,
              event=None):
    """Add an entry: a recurring problem (``summary``: the diagnosis) or a
    page (``body``: the page). ``tasks``: task slugs to link. ``writer``
    (:mod:`pmtool.text_mask`) and ``prov`` (:func:`provenance`, or None
    for just the writer) are recorded; ``event``: extra event data (the
    import's file, :mod:`pmtool.kb_import`). Returns :func:`get_entry`.
    ValueError if the slug is taken (also by a removed entry)."""
    slug = db._clean_slug(slug)
    kind = check_kind(kind)
    p = _prov(conn, project, writer, prov)
    w = p["writer"]
    fields = {"kind": kind, "title": _title(conn, w, title),
              "summary": _text(conn, w, "summary", summary, MAX_SUMMARY),
              "body": _text(conn, w, "body", body, max_body(kind)),
              "tags": clean_tags(tags)}
    links = sorted({_check_task(conn, project, t) for t in tasks or ()})
    if db.get_project(conn, project) is None:
        raise KeyError("unknown project %r" % (project,))
    old = conn.execute("SELECT removed FROM kb_entries WHERE project = ?"
                       " AND slug = ?", (project, slug)).fetchone()
    if old is not None:
        raise ValueError("entry %r already exists%s; add an attempt to it "
                         "(`pm kb attempt %s`) or pick another slug"
                         % (slug, " (removed: `pm kb restore %s`)" % slug
                            if old[0] else "", slug))
    ts = db.now()
    with conn:
        cur = conn.execute(
            "INSERT INTO kb_entries (project, slug, kind, title, summary,"
            " body, tags, created, updated) VALUES (?, ?, ?, ?, ?, ?, ?, ?,"
            " ?)", (project, slug, kind, fields["title"], fields["summary"],
                    fields["body"], _dump(fields["tags"]), ts, ts))
        eid = cur.lastrowid
        for t in links:
            conn.execute("INSERT INTO kb_links (entry_id, task, created)"
                         " VALUES (?, ?, ?)", (eid, t, ts))
        _record(conn, eid, "add", {}, dict(fields, tasks=links), p, ts)
        db._log(conn, project, "kb_add", None, _ev(p, dict(
            event or {}, entry=slug, kind=kind, title=fields["title"])))
    return get_entry(conn, project, slug)


def edit_entry(conn, project, slug, title=None, summary=None, body=None,
               kind=None, add_tags=(), remove_tags=(), writer=None,
               prov=None, event=None):
    """Change an entry's title, summary, body, kind or tags (attempts are
    never edited). The change is a ``kb_history`` row with the changed
    fields before and after, and a ``kb_edit`` event (``event``: extra
    event data, as for :func:`add_entry`). Nothing changed writes
    nothing. Returns :func:`get_entry` plus ``changed`` (names)."""
    slug = db._clean_slug(slug)
    row = _entry_row(conn, project, slug)
    p = _prov(conn, project, writer, prov)
    w = p["writer"]
    cur = {"kind": row["kind"], "title": row["title"],
           "summary": row["summary"], "body": row["body"],
           "tags": json.loads(row["tags"])}
    new = {}
    if title is not None:
        new["title"] = _title(conn, w, title)
    if summary is not None:
        new["summary"] = _text(conn, w, "summary", summary, MAX_SUMMARY)
    if kind is not None:
        new["kind"] = check_kind(kind)
    kind_after = new.get("kind", cur["kind"])
    if body is not None:
        new["body"] = _text(conn, w, "body", body, max_body(kind_after))
    elif len(cur["body"]) > max_body(kind_after):
        raise ValueError("body is too long for a %s (%d characters; max %d):"
                         " shorten it first" % (kind_after, len(cur["body"]),
                                                max_body(kind_after)))
    if add_tags or remove_tags:
        drop = set(clean_tags(remove_tags))
        new["tags"] = clean_tags([t for t in cur["tags"] if t not in drop]
                                 + clean_tags(add_tags))
    changed = sorted(k for k, v in new.items() if v != cur[k])
    if changed:
        before = {k: cur[k] for k in changed}
        after = {k: new[k] for k in changed}
        ts = db.now()
        with conn:
            sets = ", ".join("%s = ?" % k for k in changed)
            vals = [_dump(after[k]) if k == "tags" else after[k]
                    for k in changed]
            conn.execute("UPDATE kb_entries SET %s, updated = ? WHERE id = ?"
                         % sets, vals + [ts, row["id"]])
            _record(conn, row["id"], "edit", before, after, p, ts)
            db._log(conn, project, "kb_edit", None, _ev(p, dict(
                event or {}, **{
                "entry": slug, "fields": changed,
                "before": _short(before), "after": _short(after)})))
    e = get_entry(conn, project, slug)
    e["changed"] = changed
    return e


def _short(fields):
    """Event data for changed fields: a text longer than
    :data:`EVENT_TEXT_MAX` is replaced by its length (events stay small;
    ``kb_history`` keeps the whole text)."""
    return {k: ("(%d characters; `pm kb show --history` has the text)"
                % len(v) if isinstance(v, str) and len(v) > EVENT_TEXT_MAX
                else v) for k, v in fields.items()}


def _touch(conn, entry_id, ts):
    conn.execute("UPDATE kb_entries SET updated = ? WHERE id = ?",
                 (ts, entry_id))


def _live(conn, project, slug):
    row = _entry_row(conn, project, slug)
    if row["removed"]:
        raise ValueError("entry %r was removed (%s); restore it first "
                         "(`pm kb restore %s`)" % (slug, row["removed"],
                                                    slug))
    return row


def _created(p, created):
    """The timestamp of a new row: pm's clock, or for an imported row
    (host ``import``) the date its file claims (``YYYY-MM-DD`` or
    ``YYYY-MM-DDTHH:MM:SSZ``)."""
    if created is None:
        return db.now()
    if p["host"] != IMPORT_HOST:
        raise ValueError("only an imported row (host import) takes a date "
                         "from its file")
    if not isinstance(created, str) or not _DATE_RE.match(created):
        raise ValueError("date must be YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ, "
                         "got %r" % (created,))
    return created


def add_attempt(conn, project, slug, change, rationale="", predicted="",
                files=(), outcome=None, observed="", writer=None, prov=None,
                created=None, event=None, expected_observer=None):
    """Append an attempt to entry ``slug`` (number ``seq``: 1, 2, ... per
    entry). ``predicted``: what it should do, written before it is
    checked. With ``outcome`` (a status) its outcome is recorded too, as
    :func:`record_outcome` would. ``created`` (imported rows only: the
    date the file claims) and ``event`` (extra event data, e.g. the
    import's key) are for :mod:`pmtool.kb_import`; ``expected_observer``
    as for :func:`record_outcome`. Returns the attempt
    (``{seq, change, rationale, predicted, files, provenance, created,
    outcome, outcomes}``)."""
    slug = db._clean_slug(slug)
    row = _live(conn, project, slug)
    p = _prov(conn, project, writer, prov)
    w = p["writer"]
    change = _text(conn, w, "change", change, allow_empty=False)
    rationale = _text(conn, w, "rationale", rationale)
    predicted = _text(conn, w, "predicted", predicted)
    files = clean_files(files)
    if outcome is not None:
        check_status(outcome)
        observed = _text(conn, w, "observed", observed)
    elif expected_observer:
        raise ValueError("--observer goes with --outcome: it names who will "
                         "observe that outcome")
    expect = clean_observer(conn, w, expected_observer)
    ts = _created(p, created)
    now = db.now()
    with conn:
        # One statement: the next number is read under the write lock, so
        # two agents appending at once get 1 and 2, never the same.
        cur = conn.execute(
            "INSERT INTO kb_attempts (entry_id, seq, change, rationale,"
            " predicted, files, %s, created) SELECT ?, COALESCE(MAX(seq), 0)"
            " + 1, ?, ?, ?, ?, %s, ? FROM kb_attempts WHERE entry_id = ?"
            % (_PROV_COLS, _PROV_QS),
            (row["id"], change, rationale, predicted, _dump(files))
            + _prov_values(p) + (ts, row["id"]))
        seq = conn.execute("SELECT seq FROM kb_attempts WHERE id = ?",
                           (cur.lastrowid,)).fetchone()[0]
        oid = None
        if outcome is not None:
            oid = _insert_outcome(conn, cur.lastrowid, outcome, observed,
                                  None, p, ts)
        _touch(conn, row["id"], now)
        data = dict(event or {}, entry=slug, attempt=seq)
        if outcome is not None:
            data["status"] = outcome
            me = {"provenance": _prov_out(p), "created": ts}
            data["basis"] = outcome_basis(dict(me, outcomes=[dict(
                me, status=outcome)]), 0)[0]
            data["outcome_id"] = oid
            if expect:
                data[EXPECT_KEY] = expect
        db._log(conn, project, "kb_attempt", None, _ev(p, data))
    return [a for a in _attempts(conn, row["id"]) if a["seq"] == seq][0]


def _insert_outcome(conn, attempt_id, status, observed, corrects, p, ts):
    return conn.execute(
        "INSERT INTO kb_outcomes (attempt_id, status, observed, corrects,"
        " %s, created) VALUES (?, ?, ?, ?, %s, ?)" % (_PROV_COLS, _PROV_QS),
        (attempt_id, status, observed, corrects) + _prov_values(p) + (ts,)
    ).lastrowid


# Who a claim says will observe it ("QA: qa-sprint-20", "real use: the
# first real pm home migrate --rollback"): free text on the outcome's
# event (``expected_observer``, with ``outcome_id``), which the store reads
# back with the outcome. No column, nothing enforced: a claim that names
# nobody stands out in ``pm kb list --claimed`` and QA's sprint brief.
EXPECT_KEY = "expected_observer"
MAX_OBSERVER = 200


def clean_observer(conn, writer, text):
    """``--observer`` text: one line of at most :data:`MAX_OBSERVER`
    characters, masked for an agent; None when empty."""
    from pmtool import text_mask
    if text is None or not str(text).strip():
        return None
    v = storage.clean_name("observer", str(text).strip(), MAX_OBSERVER)
    return text_mask.prepare(conn, writer, v)


def _expected(conn, entry_ids, outcome_ids):
    """``{outcome id: expected observer}`` from the outcomes' events (of
    the entries' projects: one indexed read per project and kind)."""
    ids = {i for i in outcome_ids if i is not None}
    if not ids:
        return {}
    eids = list(entry_ids)
    projects = [r[0] for r in conn.execute(
        "SELECT DISTINCT project FROM kb_entries WHERE id IN (%s)"
        % ",".join("?" * len(eids)), eids)]
    out = {}
    for project in projects:
        for oid, text in conn.execute(
                "SELECT json_extract(data, '$.outcome_id'), json_extract("
                "data, '$.%s') FROM events WHERE project = ? AND kind IN"
                " ('kb_attempt', 'kb_outcome') AND json_extract(data,"
                " '$.%s') IS NOT NULL" % (EXPECT_KEY, EXPECT_KEY),
                (project,)):
            if oid in ids:
                out[oid] = text
    return out


def _seq(value):
    try:
        n = int(str(value).strip().lstrip("#"))
    except ValueError:
        raise ValueError("attempt must be its number (1, 2, ...), got %r"
                         % (value,))
    if n < 1:
        raise ValueError("attempt must be its number (1, 2, ...)")
    return n


def record_outcome(conn, project, slug, attempt, status, observed="",
                   correct=False, writer=None, prov=None, created=None,
                   event=None, require_observed=False,
                   expected_observer=None):
    """Record what attempt number ``attempt`` of entry ``slug`` did:
    ``status`` (worked, failed, mixed, unknown) and ``observed`` (the
    evidence). Once only: a second call is a ValueError unless
    ``correct``, which adds a new outcome that names the current one
    (``corrects``) and becomes current; the old one stays. ``created``
    and ``event`` as for :func:`add_attempt`; ``require_observed``
    refuses (before writing) an outcome that would be a claim
    (:func:`confirm`). ``expected_observer``: who a claim says will
    observe it (:data:`EXPECT_KEY`). The event carries the outcome's
    ``basis``. Returns the attempt."""
    slug = db._clean_slug(slug)
    row = _live(conn, project, slug)
    n = _seq(attempt)
    a = conn.execute("SELECT id FROM kb_attempts WHERE entry_id = ? AND"
                     " seq = ?", (row["id"], n)).fetchone()
    if a is None:
        raise KeyError("entry %r has no attempt %d" % (slug, n))
    check_status(status)
    p = _prov(conn, project, writer, prov)
    observed = _text(conn, p["writer"], "observed", observed)
    expect = clean_observer(conn, p["writer"], expected_observer)
    last = conn.execute("SELECT id, status, created FROM kb_outcomes WHERE"
                        " attempt_id = ? ORDER BY id DESC LIMIT 1",
                        (a["id"],)).fetchone()
    if last is not None and not correct:
        raise ValueError(
            "attempt %d of %r already has an outcome (%s, %s); outcomes are "
            "kept as written: pass --correct to add a correction"
            % (n, slug, last["status"], last["created"]))
    if last is None and correct:
        raise ValueError("attempt %d of %r has no outcome to correct yet"
                         % (n, slug))
    ts = _created(p, created)
    basis, observer, why = would_be_basis(conn, row["id"], n, status, p, ts)
    if require_observed and basis != "observed":
        raise ValueError(_CONFIRM_REFUSED % {"slug": slug, "n": n,
                                             "why": why})
    with conn:
        oid = _insert_outcome(conn, a["id"], status, observed,
                              last["id"] if last is not None else None, p,
                              ts)
        _touch(conn, row["id"], db.now())
        data = dict(event or {}, entry=slug, attempt=n, status=status,
                    basis=basis, outcome_id=oid)
        if expect:
            data[EXPECT_KEY] = expect
        if observer:
            data["observer"] = observer
        if last is not None:
            data["corrects"] = last["status"]
        db._log(conn, project, "kb_outcome", None, _ev(p, data))
    return [x for x in _attempts(conn, row["id"]) if x["seq"] == n][0]


_CONFIRM_REFUSED = (
    "this would be another claim on attempt %(n)d of %(slug)s, not an "
    "observation: %(why)s. Confirming "
    "records what someone other than the change's author saw: name the "
    "task or run that saw it with --observed-by TASK[#RUN] (QA's task, a "
    "later run that used it), or let QA (--author qa), a squad lead who "
    "didn't merge it (--author lead) or the user (the board's Confirm and "
    "Refute) record it")


def would_be_basis(conn, entry_id, seq, status, prov, created):
    """``(basis, observer, why)`` that an outcome with provenance ``prov``
    and timestamp ``created`` would get as the next outcome of attempt
    ``seq`` (:func:`outcome_basis`), computed before anything is written;
    ``why``: for a claim, the reason in words."""
    att = [a for a in _attempts(conn, entry_id) if a["seq"] == seq][0]
    p = _prov_out(prov)
    att["outcomes"].append({"status": status, "created": created,
                            "provenance": p})
    basis, observer = outcome_basis(att, len(att["outcomes"]) - 1)
    q = att["provenance"]
    if basis == "observed":
        why = None
    elif p.get("task") and q.get("task") in (None, p["task"]):
        why = "it comes from the change's own task (%s), where it was made " \
              "and merged" % p["task"]
    else:
        why = "%s already made or recorded this attempt" % p["author"]
    return basis, observer, why


def observed_by(conn, project, value):
    """``--observed-by TASK[#RUN]``: ``(task, run)`` of the task (and run)
    that observed an outcome; KeyError/ValueError when there is no such
    task or run."""
    v = str(value or "").strip()
    task, _, run = v.partition("#")
    if not task:
        raise ValueError("--observed-by names a task, or a task and its run "
                         "as TASK#RUN")
    task = _check_task(conn, project, task)
    if run:
        n = _seq(run)
        from pmtool import runs
        if n not in [r["run"] for r in runs.list_runs(conn, project, task)]:
            raise KeyError("task %r has no run #%d" % (task, n))
        return task, n
    return task, None


def confirm(conn, project, slug, attempt, observed, status=None,
            writer=None, prov=None):
    """Record an observation of attempt ``attempt``'s current outcome: the
    same status confirms it, another (``status``) refutes it. A new
    outcome that corrects the current one (which stays); refused, before
    anything is written, when the attempt has no outcome yet, when
    ``observed`` is empty, or when the new outcome would be another claim
    (:func:`outcome_basis`). Returns the attempt. The same observation
    twice (the current outcome already has this status and observed text
    from the same author: a retried script, a rerun) adds nothing: the
    attempt comes back unchanged with ``already_recorded`` True."""
    slug = db._clean_slug(slug)
    row = _live(conn, project, slug)
    n = _seq(attempt)
    cur = [a for a in _attempts(conn, row["id"]) if a["seq"] == n]
    if not cur:
        raise KeyError("entry %r has no attempt %d" % (slug, n))
    if not cur[0]["outcome"]:
        raise ValueError("attempt %d of %r has no outcome to confirm yet; "
                         "record what you saw with `pm kb outcome %s %d "
                         "STATUS --observed ...`" % (n, slug, slug, n))
    if not isinstance(observed, str) or not observed.strip():
        raise ValueError("--observed is needed: what you saw, and where "
                         "(the test command and its result, the report)")
    status = status or cur[0]["outcome"]["status"]
    check_status(status)
    if _same_observation(conn, project, cur[0]["outcome"], status, observed,
                         writer, prov):
        return dict(cur[0], already_recorded=True)
    return record_outcome(conn, project, slug, n, status,
                          observed=observed, correct=True, writer=writer,
                          prov=prov, require_observed=True)


def _same_observation(conn, project, outcome, status, observed, writer,
                      prov):
    """True when ``outcome`` (an attempt's current one) already holds this
    confirmation: the same status, the same observed text (as it would be
    stored) and the same author, and it is an observation (a claim is
    never confirmed by repeating it: that stays refused). Provenance is
    checked here as it is when writing, so an author who may not confirm
    is still refused."""
    p = _prov(conn, project, writer, prov)
    if outcome.get("basis") != "observed" or outcome["status"] != status or \
            outcome["provenance"].get("author") != p["author"]:
        return False
    return outcome["observed"] == _text(conn, p["writer"], "observed",
                                        observed)


def link_task(conn, project, slug, task, writer=None, prov=None):
    """Link entry ``slug`` to a task of the project. Returns
    ``{entry, task, linked}`` (False if it already was)."""
    return _set_link(conn, project, slug, task, True, writer, prov)


def unlink_task(conn, project, slug, task, writer=None, prov=None):
    """Remove the link to ``task`` (the task need not exist any more).
    Returns ``{entry, task, linked}`` (``linked`` False: there was none)."""
    return _set_link(conn, project, slug, task, False, writer, prov)


def _set_link(conn, project, slug, task, on, writer, prov):
    slug = db._clean_slug(slug)
    row = _entry_row(conn, project, slug)
    task = _check_task(conn, project, task) if on else db._clean_slug(task)
    p = _prov(conn, project, writer, prov)
    has = conn.execute("SELECT 1 FROM kb_links WHERE entry_id = ? AND task"
                       " = ?", (row["id"], task)).fetchone() is not None
    if has == on:
        return {"entry": slug, "task": task, "linked": False}
    ts = db.now()
    with conn:
        if on:
            conn.execute("INSERT INTO kb_links (entry_id, task, created)"
                         " VALUES (?, ?, ?)", (row["id"], task, ts))
        else:
            conn.execute("DELETE FROM kb_links WHERE entry_id = ? AND task"
                         " = ?", (row["id"], task))
        _record(conn, row["id"], "link" if on else "unlink",
                {} if on else {"task": task}, {"task": task} if on else {},
                p, ts)
        _touch(conn, row["id"], ts)
        db._log(conn, project, "kb_link" if on else "kb_unlink", None,
                _ev(p, {"entry": slug, "task": task}))
    return {"entry": slug, "task": task, "linked": True}


def remove_entry(conn, project, slug, writer=None, prov=None):
    """Remove an entry (the user only, :class:`NotYours` otherwise): it
    leaves lists, search and briefs but keeps everything, and
    :func:`restore_entry` brings it back. Returns the entry."""
    _user_only(writer, "removing an entry")
    return _set_removed(conn, project, slug, True, writer, prov)


def restore_entry(conn, project, slug, writer=None, prov=None):
    """Undo :func:`remove_entry` (the user only)."""
    _user_only(writer, "restoring an entry")
    return _set_removed(conn, project, slug, False, writer, prov)


def _set_removed(conn, project, slug, on, writer, prov):
    slug = db._clean_slug(slug)
    row = _entry_row(conn, project, slug)
    if bool(row["removed"]) == on:
        raise ValueError("entry %r is %s" % (slug, "already removed" if on
                                              else "not removed"))
    p = _prov(conn, project, writer, prov)
    ts = db.now()
    with conn:
        conn.execute("UPDATE kb_entries SET removed = ?, updated = ? WHERE"
                     " id = ?", (ts if on else None, ts, row["id"]))
        _record(conn, row["id"], "remove" if on else "restore",
                {"removed": row["removed"]}, {"removed": ts if on else None},
                p, ts)
        db._log(conn, project, "kb_remove" if on else "kb_restore", None,
                _ev(p, {"entry": slug, "title": row["title"]}))
    return get_entry(conn, project, slug)


def purge_entry(conn, project, slug, writer=None, prov=None):
    """Delete a removed entry for good, with its attempts, outcomes, links
    and history (the user only; for a mistake or a secret typed into it).
    Only a ``kb_purge`` event with its slug and counts stays."""
    _user_only(writer, "purging an entry")
    slug = db._clean_slug(slug)
    row = _entry_row(conn, project, slug)
    if not row["removed"]:
        raise ValueError("remove entry %r first (`pm kb remove %s`); purge "
                         "deletes a removed entry for good" % (slug, slug))
    p = _prov(conn, project, writer, prov)
    n = conn.execute("SELECT COUNT(*) FROM kb_attempts WHERE entry_id = ?",
                     (row["id"],)).fetchone()[0]
    with conn:
        conn.execute("DELETE FROM kb_entries WHERE id = ?", (row["id"],))
        db._log(conn, project, "kb_purge", None, _ev(p, {
            "entry": slug, "attempts": n}))
    return {"entry": slug, "purged": True, "attempts": n}


# ---------------------------------------------------------------- markdown

def _who(prov):
    if not prov:
        return "unknown"
    s = prov["author"]
    if s == FACTS_AUTHOR:
        s = "pm itself, from stored facts"
    # An imported row: the author, task and commit are the file's claims.
    bits = ["imported" if prov["host"] == IMPORT_HOST else prov["host"]]
    if prov.get("task"):
        bits.append("task " + prov["task"] + (" run %d" % prov["run"]
                                               if prov.get("run") else ""))
    if prov.get("model"):
        bits.append("model " + prov["model"])
    if prov.get("commit"):
        bits.append("commit " + prov["commit"][:12])
    return "%s (%s)" % (s, ", ".join(bits))


def _quote(text):
    """Free text as Markdown lines (kept as written)."""
    return text.strip()


# The review roles (`--author pm|lead|qa`, pmtool/kb_review.py) and the
# user: who an import file may name as having checked an outcome
# (kb_import.CHECKERS). Whether an outcome was observed or only claimed
# is :func:`outcome_basis`, not this list.
CHECKED_BY = ("pm", "lead", "qa", "you")


def check_label(outcome):
    """Who saw an outcome, in words (:func:`basis_label`): ``claimed`` or
    ``observed by qa``; for an imported one, what its file says (``the
    file says it was observed by qa``, :data:`STATED_KEY`), which is the
    file's statement, not pm's knowledge: the outcome itself is a claim
    (:func:`outcome_basis`; the provenance already says "imported")."""
    if imported(outcome):
        return "the file says it was %s" % (outcome.get(STATED_KEY) or
                                            "claimed")
    return basis_label(outcome)


def basis_words(a):
    """Who saw attempt ``a``'s current outcome, in words: ``claimed, not
    yet observed`` (a claim that waits, :func:`awaiting`), ``claimed``,
    ``observed by qa``; an imported outcome (always a claim) says so and
    what its file says, as the file's statement: ``imported, the file
    says observed by qa`` (when the file says it was claimed, ``imported
    claim, not yet observed`` or ``imported claim``). None without an
    outcome."""
    o = a.get("outcome")
    if not o:
        return None
    if o.get("basis") == "observed":
        return basis_label(o)
    if said_observed(o):
        return "imported, the file says " + o[STATED_KEY]
    words = "imported claim" if imported(o) else "claimed"
    return words + (", not yet observed" if awaiting(a) else "")


def said_observed(o):
    """Does imported outcome ``o``'s file say someone other than its
    author saw it (``observed by qa``)? pm can't know that it did, so the
    outcome is a claim that names who the file says saw it (no "no
    observer named")."""
    return imported(o) and (o.get(STATED_KEY) or "claimed") != "claimed"


def status_word(a):
    """An attempt's status as written, with who saw it: ``no outcome
    yet``; ``worked (claimed, not yet observed)`` (a claim that waits,
    :func:`awaiting`); ``failed (claimed)``; ``worked (observed by qa)``;
    after a later outcome ``failed (confirmed, observed by qa)`` (it
    repeats the one before) or ``worked (corrected, claimed, not yet
    observed)`` (it changed it); imported, ``worked (imported, the file
    says observed by qa)`` or ``worked (imported claim, not yet
    observed)`` (:func:`basis_words`). A claimed status never reads
    plain, and what an import file says never reads as pm's own words."""
    o = a.get("outcome")
    if not o:
        return "no outcome yet"
    flags = []
    if len(a["outcomes"]) > 1:
        same = a["outcomes"][-2]["status"] == o["status"]
        flags.append("confirmed" if same else "corrected")
    flags.append(basis_words(a))
    return "%s (%s)" % (o["status"], ", ".join(flags))


def outcome_label(a, i):
    """What outcome ``i`` of attempt ``a`` is: ``Outcome`` (the first),
    ``Confirmed outcome`` (same status as the one before) or ``Corrected
    outcome``."""
    if not i:
        return "Outcome"
    same = a["outcomes"][i - 1]["status"] == a["outcomes"][i]["status"]
    return "Confirmed outcome" if same else "Corrected outcome"


_status_word = status_word


_SECTION_RE = re.compile(r"^##\s+(.*?)\s*#*\s*$")


def _sections(body):
    """``body`` split at its ``## `` headings (outside code fences):
    ``[(heading or None for the part before the first, text)]``."""
    parts, cur, head, fence = [], [], None, False
    for line in body.split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
        m = None if fence else _SECTION_RE.match(line)
        if m:
            if cur or head is not None:
                parts.append((head, "\n".join(cur)))
            head, cur = m.group(1), [line]
        else:
            cur.append(line)
    parts.append((head, "\n".join(cur)))
    return [(h, t) for h, t in parts if t.strip()]


def brief_body(body, limit=BRIEF_PAGE_CHARS):
    """A long page's brief form: ``(text, left_out)``. ``text`` is the
    part before the first ``##`` heading and the whole sections that fit
    in ``limit`` characters, those headed like a decision or its reasons
    (:data:`BRIEF_FIRST`) chosen first, the others in order, all in the
    page's order; ``left_out`` the headings of the sections left out.
    A body within ``limit`` is returned whole."""
    body = body.strip()
    if len(body) <= limit:
        return body, []
    parts = _sections(body)
    keep, used = set(), 0
    first = [i for i, (h, _) in enumerate(parts)
             if h is None or h.lower().lstrip("0123456789. ")
             .startswith(BRIEF_FIRST)]
    rest = [i for i in range(len(parts)) if i not in first]
    for i in first + rest:
        n = len(parts[i][1]) + 2
        if used + n <= limit:
            keep.add(i)
            used += n
    text = "\n\n".join(parts[i][1].strip() for i in sorted(keep))
    left = [h or "(the opening)" for i, (h, _) in enumerate(parts)
            if i not in keep]
    return text, left


CLAIMED_NOTE = ("Claimed: recorded by the author of the change or by whoever "
                "merged it, from the change's own checks; nobody else has "
                "seen it hold yet, so a claimed \"worked\" is not yet the "
                "fix. Observed: seen afterwards by someone else (QA, the "
                "user, a later task or run).")


def entry_markdown(entry, history=False, brief=False):
    """An entry (:func:`get_entry`) as a Markdown document: title, facts,
    summary or body, then every attempt in order with its rationale,
    prediction, outcome(s) and provenance; failed attempts included.
    ``history``: the change history at the end (needs the entry fetched
    with ``with_history``). ``brief``: a page longer than
    :data:`BRIEF_PAGE_CHARS` in its brief form (:func:`brief_body`), with
    a line naming what was left out and how to read it (briefs use it)."""
    e = entry
    out = ["# %s" % e["title"], ""]
    facts = ["`%s`" % e["slug"], e["kind"]]
    if e["tags"]:
        facts.append("tags: " + ", ".join(e["tags"]))
    if e["tasks"]:
        facts.append("tasks: " + ", ".join(e["tasks"]))
    if e.get("removed"):
        facts.append("removed " + e["removed"])
    out += [" · ".join(facts), ""]
    out += ["Added %s by %s; updated %s." % (e["created"],
                                              _who(e.get("created_by")),
                                              e["updated"]), ""]
    if e["summary"]:
        out += ["## %s" % ("Diagnosis" if e["kind"] == "problem"
                           else "Summary"), "", _quote(e["summary"]), ""]
    if e.get("body"):
        body, left = _quote(e["body"]), []
        if brief and e["kind"] == "page":
            body, left = brief_body(body)
        out += ["## %s" % ("Page" if e["kind"] == "page" else "Notes"), ""]
        if body:
            out += [body, ""]
        if left:
            whole = len(_quote(e["body"]))
            out += ["(Left out of this brief: %d of the page's %d characters,"
                    " the section%s %s. Read the whole page with `pm kb show"
                    " %s`.)" % (whole - len(body), whole,
                                "" if len(left) == 1 else "s",
                                ", ".join('"%s"' % h for h in left),
                                e["slug"]), ""]
    if e["attempts"]:
        out += ["## Attempts", "",
                counts_text(e["counts"], e.get("claims"),
                            len(e["attempts"])) + ".", ""]
        # The brief's own instructions say this once for every entry.
        if not brief and any(o.get("basis") == "claimed"
                             for a in e["attempts"] for o in a["outcomes"]):
            out += [CLAIMED_NOTE, ""]
    for a in e["attempts"]:
        first = a["change"].strip().splitlines()[0]
        if len(first) > 80:
            first = first[:77] + "..."
        out += ["### %d. %s: %s" % (a["seq"], _status_word(a), first), ""]
        out += ["- **Change:** " + _quote(a["change"])]
        if a["rationale"]:
            out.append("- **Why:** " + _quote(a["rationale"]))
        if a["predicted"]:
            out.append("- **Predicted:** " + _quote(a["predicted"]))
        if a["files"]:
            out.append("- **Files:** " + ", ".join("`%s`" % f
                                                   for f in a["files"]))
        out.append("- **By:** %s, %s" % (_who(a["provenance"]),
                                          a["created"]))
        for i, o in enumerate(a["outcomes"]):
            words = check_label(o)
            if o.get("basis") != "observed":
                if o.get(EXPECT_KEY):
                    words += "; to be observed by: " + o[EXPECT_KEY]
                elif i == len(a["outcomes"]) - 1 and a.get("awaiting") \
                        and not said_observed(o):
                    words += "; no observer named"
            line = "- **%s:** %s (%s)" % (outcome_label(a, i), o["status"],
                                          words)
            if o["observed"]:
                line += ". " + _quote(o["observed"])
            line += " (%s, %s)" % (_who(o["provenance"]), o["created"])
            out.append(line)
        out.append("")
    if history and e.get("history"):
        out += ["## History", ""]
        for h in e["history"]:
            what = h["action"]
            if what == "edit":
                what = "edited " + ", ".join(sorted(h["after"]))
            elif what in ("link", "unlink"):
                what = "%sed task %s" % (what, (h["after"] or h["before"])
                                         .get("task"))
            elif what == "add":
                what = "added"
            else:
                what += "d" if what.endswith("e") else "ed"
            out.append("- %s: %s by %s" % (h["created"], what,
                                            _who(h["provenance"])))
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def export_markdown(conn, project, slugs=None, history=False):
    """The Markdown of the given entries (all live entries, most recently
    updated first, when ``slugs`` is empty), separated by rules."""
    if not slugs:
        slugs = [e["slug"] for e in list_entries(conn, project)]
    docs = [entry_markdown(get_entry(conn, project, s, with_history=history),
                           history=history) for s in slugs]
    return "\n---\n\n".join(docs)
