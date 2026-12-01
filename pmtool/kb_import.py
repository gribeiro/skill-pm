"""``pm kb import FILE``: add knowledge base entries, attempts and outcomes
from a JSON file (the format is in ``docs/kb/guide.md``, "Importing";
the store is :mod:`pmtool.kb`).

The import is **additive and idempotent**. An entry is keyed by its slug;
an attempt by its ``key`` within its entry (given in the file, or the
first 12 hex digits of the SHA-1 of its ``change`` text). Importing the
same file twice adds nothing; importing a changed file adds only the new
entries, the new attempts (appended after the existing ones), the
outcomes of attempts that have none yet, and links to tasks that exist.
It never edits or overwrites anything already stored: a title, summary,
body or outcome that differs from the file is reported, not changed
(``pm kb edit``, ``pm kb outcome --correct`` change them on purpose).

**Provenance.** The file's text was not typed by whoever runs the import,
so every row it adds is written as an agent's (``writer`` agent: free
text masked for secrets, as for any agent write) with host ``import``.
The author, task, run, model, commit and date on an attempt or an outcome
are what the file *claims*, recorded as such and shown as "imported":

- an attempt's ``author`` (default ``agent``), ``task``, ``model``,
  ``commit`` and ``date`` go into its provenance columns and ``created``;
  a task the project doesn't have is kept as the claim, a ``run`` is kept
  only when the project has that run of that task (else reported and left
  out);
- an outcome's author is its ``author`` (or ``checked_by``, the older
  name: who the file says recorded or checked it: ``pm``, ``lead``,
  ``qa``...) or ``agent`` when the file doesn't say. What the file says
  about who saw it follows from those columns as for any outcome
  (``kb.stated_basis``) and is shown as the file's statement: "the file
  says it was observed by qa" or "the file says it was claimed"; its
  provenance says "imported". The outcome itself is a claim here
  (``kb.outcome_basis``): anyone can write a file, so pm counts it as
  observed only once someone observes it here (a later outcome, ``pm kb
  confirm``).
  An attempt carries one ``outcome`` or, to keep a claim and the
  observations after it, ``outcomes`` (oldest first: the first is the
  outcome, each later one corrects the one before). An outcome's
  ``basis`` (``claimed`` or ``observed``, as ``pm kb export --format
  import`` writes it) is checked, not stored: when it reads otherwise
  here (``observed`` always does), the import says so (and a file can't
  speak for the user: the user's observations come in as an agent's);
- an entry's ``add`` history row is likewise ``agent``, host ``import``.

Who actually ran the import (the writer, author and host of the ``pm``
process) and the file's name are in each event's ``import`` data, with
the attempt's key; the key is how a later import finds the attempts an
earlier one added. Slugs, tags, task slugs, files, keys and the model
name are identifiers, refused if they look like a secret. Standard
library only.
"""

import hashlib
import json
import os

from pmtool import db, kb, storage, text_mask

FORMAT = "pm-kb-import"
VERSION = 1
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_KEY = 80
CHECKERS = tuple(a for a in kb.CHECKED_BY if a != "you")

_TOP = {"format", "version", "project", "source", "entries"}
_ENTRY = {"slug", "kind", "title", "summary", "body", "tags", "links",
          "attempts"}
_CLAIM = {"author", "task", "run", "model", "commit", "date"}
_ATTEMPT = {"key", "change", "rationale", "predicted", "files",
            "outcome", "outcomes"} | _CLAIM
_OUTCOME = {"status", "observed", "checked_by", "author", "basis", "task",
            "run", "model", "commit", "date", "expected_observer"}


class ImportError_(ValueError):
    """The file is not a valid import file; ``str()`` names the place."""


def _fail(where, msg):
    raise ImportError_("%s: %s" % (where, msg) if where else msg)


# ---------------------------------------------------------------- reading

def load(path):
    """The parsed JSON document at ``path`` (``-``: standard input is not
    supported: an import names its file, which is recorded)."""
    try:
        size = os.path.getsize(path)
    except OSError as e:
        raise ImportError_("cannot read %s: %s" % (path, e.strerror or e))
    if size > MAX_FILE_BYTES:
        raise ImportError_("%s is %d bytes; an import file is at most %d"
                           % (path, size, MAX_FILE_BYTES))
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as e:
        raise ImportError_("cannot read %s: %s"
                           % (path, getattr(e, "strerror", None) or e))
    try:
        return json.loads(text)
    except ValueError as e:
        raise ImportError_("%s is not valid JSON: %s" % (path, e))


def _keys(where, obj, allowed, required=()):
    if not isinstance(obj, dict):
        _fail(where, "must be an object")
    extra = sorted(set(obj) - allowed)
    if extra:
        _fail(where, "unknown key%s %s (format version %d takes: %s)"
              % ("s" if len(extra) > 1 else "", ", ".join(extra), VERSION,
                 ", ".join(sorted(allowed))))
    for k in required:
        if obj.get(k) in (None, ""):
            _fail(where, "%s is required" % k)


def _str(where, obj, key, default=""):
    v = obj.get(key, default)
    if v is None:
        return default
    if not isinstance(v, str):
        _fail(where, "%s must be text" % key)
    return v


def _list(where, obj, key):
    v = obj.get(key, [])
    if v is None:
        return []
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        _fail(where, "%s must be a list of text" % key)
    return v


def _wrap(where, fn, *args):
    """Run a checker from pmtool.kb, naming the place on failure."""
    try:
        return fn(*args)
    except (ValueError, KeyError) as e:
        _fail(where, str(e).strip('"'))


def _key(where, value):
    if len(value) > MAX_KEY:
        _fail(where, "key is longer than %d characters" % MAX_KEY)
    k = _wrap(where, db._clean_slug, value)
    if k != value:
        _fail(where, "key %r must be a slug (lower case, digits and -), "
              "e.g. %r" % (value, k))
    return k


def default_key(change):
    """The key of an attempt whose file gives none: from its change text
    (so editing that text in the file makes it a new attempt)."""
    return hashlib.sha1(change.strip().encode("utf-8")).hexdigest()[:12]


def _claim(where, obj, author_key):
    """The provenance an object claims: ``{author, task, run, model,
    commit, date}`` checked as identifiers (not yet against the DB)."""
    c = {}
    author = obj.get(author_key)
    if author not in (None, ""):
        # Who checked an outcome (the older key): a reviewer role
        # (kb.CHECKED_BY without the user, whom a file can't speak for).
        allowed = CHECKERS if author_key == "checked_by" else \
            kb.AGENT_AUTHORS
        if author not in allowed:
            _fail(where, "%s must be one of: %s (\"you\" is the user at a "
                  "terminal, which a file can't be)"
                  % (author_key, ", ".join(allowed)))
        c["author"] = author
    task = _str(where, obj, "task")
    if task:
        c["task"] = _wrap(where, db._clean_slug, task)
    run = obj.get("run")
    if run not in (None, ""):
        if isinstance(run, bool) or not isinstance(run, (int, str)):
            _fail(where, "run must be a run number")
        if not task:
            _fail(where, "a run needs its task")
        c["run"] = _wrap(where, kb._seq, run)
    model = _str(where, obj, "model")
    if model:
        if not kb._MODEL_RE.match(model):
            _fail(where, "model must be a model name or id")
        _wrap(where, text_mask.check_identifier, "model", model)
        c["model"] = model
    commit = _str(where, obj, "commit").strip().lower()
    if commit:
        if not kb._COMMIT_RE.match(commit):
            _fail(where, "commit must be a commit hash (7 to 40 hex "
                  "characters)")
        c["commit"] = commit
    date = _str(where, obj, "date")
    if date:
        if not kb._DATE_RE.match(date):
            _fail(where, "date must be YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ")
        c["date"] = date
    return c


def _text(where, field, value, max_len, allow_empty=True):
    try:
        return storage.clean_body(field, value, max_len=max_len,
                                  allow_empty=allow_empty)
    except ValueError as e:
        _fail(where, str(e))


def _parse_outcome(wo, o):
    _keys(wo, o, _OUTCOME, ("status",))
    _wrap(wo, kb.check_status, o["status"])
    if o.get("author") not in (None, "") and \
            o.get("checked_by") not in (None, "") and \
            o["author"] != o["checked_by"]:
        _fail(wo, "author and checked_by name the same thing (who recorded "
              "it): give one")
    basis = o.get("basis")
    if basis not in (None, "") and basis not in kb.BASES:
        _fail(wo, "basis must be one of: %s" % ", ".join(kb.BASES))
    key = "author" if o.get("author") not in (None, "") else "checked_by"
    return {"status": o["status"],
            "observed": _text(wo, "observed", _str(wo, o, "observed"),
                              kb.MAX_TEXT),
            "claim": _claim(wo, o, key), "basis": basis or None,
            "expected_observer": _str(wo, o, "expected_observer") or None}


def parse(doc):
    """The import document checked for shape and identifiers (nothing is
    compared with the database yet): ``{project, source, entries}``, each
    entry ``{slug, kind, title, summary, body, tags, links, attempts}``
    and each attempt ``{key, change, rationale, predicted, files, claim,
    outcome}`` (``outcome``: ``{status, observed, claim}`` or None).
    :class:`ImportError_` naming the place (``entries[2].attempts[0]``)
    when something is wrong."""
    _keys("", doc, _TOP, ("format", "version", "entries"))
    if doc["format"] != FORMAT:
        _fail("format", "must be %r" % FORMAT)
    if doc["version"] != VERSION:
        _fail("version", "this pm reads version %d; got %r (a newer pm "
              "may read it)" % (VERSION, doc["version"]))
    project = _str("project", doc, "project") or None
    source = _str("source", doc, "source")
    if not isinstance(doc["entries"], list):
        _fail("entries", "must be a list")
    entries, slugs = [], set()
    for i, e in enumerate(doc["entries"]):
        w = "entries[%d]" % i
        _keys(w, e, _ENTRY, ("slug", "title"))
        slug = _wrap(w, db._clean_slug, _str(w, e, "slug"))
        if slug != e["slug"]:
            _fail(w, "slug %r must be a slug, e.g. %r" % (e["slug"], slug))
        w = "entries[%d] (%s)" % (i, slug)
        if slug in slugs:
            _fail(w, "slug appears twice in the file")
        slugs.add(slug)
        kind = _str(w, e, "kind", "problem")
        _wrap(w, kb.check_kind, kind)
        title = _wrap(w, storage.clean_name, "title", _str(w, e, "title"),
                      kb.MAX_TITLE)
        summary = _text(w, "summary", _str(w, e, "summary"), kb.MAX_SUMMARY)
        body = _text(w, "body", _str(w, e, "body"), kb.max_body(kind))
        tags = _wrap(w, kb.clean_tags, _list(w, e, "tags"))
        links = []
        for t in _list(w, e, "links"):
            t = _wrap(w, db._clean_slug, t)
            if t not in links:
                links.append(t)
        attempts_in = e.get("attempts") or []
        if not isinstance(attempts_in, list):
            _fail(w, "attempts must be a list")
        if attempts_in and kind == "page":
            _fail(w, "a page has no attempts (make it kind problem)")
        attempts, keys = [], set()
        for j, a in enumerate(attempts_in):
            wa = "%s.attempts[%d]" % (w, j)
            _keys(wa, a, _ATTEMPT, ("change",))
            change = _text(wa, "change", _str(wa, a, "change"), kb.MAX_TEXT,
                           allow_empty=False)
            key = _key(wa, _str(wa, a, "key")) if a.get("key") else \
                default_key(change)
            if key in keys:
                _fail(wa, "key %r appears twice in this entry" % key)
            keys.add(key)
            files = _wrap(wa, kb.clean_files, _list(wa, a, "files"))
            att = {"key": key, "change": change,
                   "rationale": _text(wa, "rationale",
                                      _str(wa, a, "rationale"), kb.MAX_TEXT),
                   "predicted": _text(wa, "predicted",
                                      _str(wa, a, "predicted"), kb.MAX_TEXT),
                   "files": files, "claim": _claim(wa, a, "author"),
                   "outcome": None}
            if a.get("outcome") is not None and "outcomes" in a:
                _fail(wa, "give outcome or outcomes, not both")
            chain = a.get("outcomes")
            where = wa + ".outcomes"
            if chain is None:
                chain = [] if a.get("outcome") is None else [a["outcome"]]
                where = wa + ".outcome"
            elif not isinstance(chain, list):
                _fail(where, "must be a list (oldest first)")
            att["outcomes"] = [
                _parse_outcome(where if a.get("outcomes") is None
                               else "%s[%d]" % (where, k), o)
                for k, o in enumerate(chain)]
            att["outcome"] = att["outcomes"][-1] if att["outcomes"] else None
            attempts.append(att)
        entries.append({"slug": slug, "kind": kind, "title": title,
                        "summary": summary, "body": body, "tags": tags,
                        "links": links, "attempts": attempts})
    return {"project": project, "source": source, "entries": entries}


# ---------------------------------------------------------------- planning

def _imported_keys(conn, project, slug):
    """``{key: seq}`` of the attempts earlier imports added to the current
    entry ``slug`` (from the ``kb_attempt`` events since its ``kb_add``)."""
    row = conn.execute(
        "SELECT MAX(id) FROM events WHERE project = ? AND kind = 'kb_add'"
        " AND json_extract(data, '$.entry') = ?", (project, slug)).fetchone()
    since = row[0] or 0
    out = {}
    for seq, key in conn.execute(
            "SELECT json_extract(data, '$.attempt'), json_extract(data,"
            " '$.import.key') FROM events WHERE project = ? AND kind ="
            " 'kb_attempt' AND id > ? AND json_extract(data, '$.entry') = ?"
            " AND json_extract(data, '$.import.key') IS NOT NULL ORDER BY id",
            (project, since, slug)):
        out.setdefault(key, seq)
    return out


def _task_exists(conn, project, slug, cache):
    if slug not in cache:
        cache[slug] = db.get_task(conn, project, slug) is not None
    return cache[slug]


def _run_exists(conn, project, task, run):
    from pmtool import runs
    return run in [r["run"] for r in runs.list_runs(conn, project, task)]


def _settle_claim(conn, project, claim, cache, notes, where, missing):
    """The claim as it will be stored: a run the project doesn't have is
    left out (with a note); a task it doesn't have is kept as claimed (and
    added to ``missing``, reported once per entry)."""
    c = dict(claim)
    task = c.get("task")
    if task and not _task_exists(conn, project, task, cache):
        missing.add(task)
        if c.get("run") is not None:
            notes.append("%s: run %d of %s can't be checked; left out"
                         % (where, c["run"], task))
            c.pop("run")
    elif task and c.get("run") is not None and \
            not _run_exists(conn, project, task, c["run"]):
        notes.append("%s: task %s has no run #%d; left out"
                     % (where, task, c["run"]))
        c.pop("run")
    return c


def _holds_setup_block(body):
    from pmtool import kb_setup
    return kb_setup.holds_block(body)


def plan(conn, project, parsed):
    """What importing ``parsed`` (:func:`parse`) into ``project`` would
    add, without writing: ``{entries: [{slug, kind, title, action, links,
    attempts, outcomes, notes}], notes, counts}``. ``action``: ``add`` (a
    new entry), ``update`` (an existing entry gets new attempts, outcomes
    or links), ``unchanged``, or ``skip`` (removed here: never
    recreated). ``attempts``: the new ones, each ``{key, change, claim,
    outcome}``; ``outcomes``: outcomes for attempts already stored,
    each ``{key, seq, status, observed, claim}``."""
    cache, out = {}, []
    counts = {"entries": 0, "problems": 0, "pages": 0, "attempts": 0,
              "outcomes": 0, "links": 0, "existing": 0, "skipped": 0}
    for e in parsed["entries"]:
        notes, missing, unlinked = [], set(), []
        row = conn.execute("SELECT * FROM kb_entries WHERE project = ? AND"
                           " slug = ?", (project, e["slug"])).fetchone()
        p = {"slug": e["slug"], "kind": e["kind"], "title": e["title"],
             "action": "add", "summary": e["summary"], "body": e["body"],
             "tags": e["tags"], "links": [], "attempts": [], "outcomes": [],
             "notes": notes}
        out.append(p)
        if _holds_setup_block(e["body"]):
            p["action"] = "skip"
            notes.append("pm's own setup page from another project (its "
                         "facts block is that project's); not imported: "
                         "`pm kb setup` writes this project's")
            counts["skipped"] += 1
            continue
        if row is not None and row["removed"]:
            p["action"] = "skip"
            notes.append("removed here on %s; not recreated (`pm kb "
                         "restore %s` first to import into it)"
                         % (row["removed"], e["slug"]))
            counts["skipped"] += 1
            continue
        have_links = set()
        stored = {}
        if row is not None:
            counts["existing"] += 1
            have_links = {r[0] for r in conn.execute(
                "SELECT task FROM kb_links WHERE entry_id = ?", (row["id"],))}
            for f in ("kind", "title", "summary", "body"):
                mine = e[f] if f in ("kind",) else \
                    text_mask.prepare(conn, text_mask.AGENT, e[f])
                if row[f] != mine and (e[f] or f == "kind"):
                    notes.append("%s differs from the file; kept as stored "
                                 "(`pm kb edit %s` changes it)"
                                 % (f, e["slug"]))
            if sorted(json.loads(row["tags"])) != e["tags"] and e["tags"]:
                notes.append("tags differ from the file; kept as stored")
            by_key = _imported_keys(conn, project, e["slug"])
            for a in conn.execute(
                    "SELECT a.id, a.seq, a.change, (SELECT o.status FROM"
                    " kb_outcomes o WHERE o.attempt_id = a.id ORDER BY o.id"
                    " DESC LIMIT 1) AS status FROM kb_attempts a WHERE"
                    " a.entry_id = ? ORDER BY a.seq", (row["id"],)):
                stored[a["seq"]] = dict(a)
            by_text = {}
            for seq, a in stored.items():
                by_text.setdefault(a["change"], seq)
            stored_chains = {a["seq"]: a for a in kb.light_attempts(
                conn, [row["id"]]).get(row["id"], [])}
        for t in e["links"]:
            if t in have_links:
                continue
            if _task_exists(conn, project, t, cache):
                p["links"].append(t)
            else:
                unlinked.append(t)
        for a in e["attempts"]:
            where = "attempt %s" % a["key"]
            seq = None
            if row is not None:
                masked = text_mask.prepare(conn, text_mask.AGENT, a["change"])
                seq = by_key.get(a["key"])
                if seq is None:
                    seq = by_text.get(masked)
                if seq is not None and seq not in stored:
                    seq = None
            if seq is None:
                claim = _settle_claim(conn, project, a["claim"], cache,
                                      notes, where, missing)
                chain = [dict(o, claim=_settle_claim(
                    conn, project, o["claim"], cache, notes,
                    where + " outcome", missing)) for o in a["outcomes"]]
                p["attempts"].append({
                    "key": a["key"], "change": a["change"],
                    "rationale": a["rationale"], "predicted": a["predicted"],
                    "files": a["files"], "claim": claim, "outcomes": chain,
                    "outcome": chain[-1] if chain else None})
                _basis_notes(notes, where, _sim_attempt(claim), [], chain)
                continue
            if not a["outcomes"]:
                continue
            have = stored_chains.get(seq) or {"outcomes": []}
            have_st = [o["status"] for o in have["outcomes"]]
            file_st = [o["status"] for o in a["outcomes"]]
            n = min(len(have_st), len(file_st))
            if have_st[:n] != file_st[:n]:
                notes.append("%s (attempt %d): outcome %s here, %s in the "
                             "file; kept as stored (`pm kb outcome %s %d "
                             "STATUS --correct` corrects it)"
                             % (where, seq, " then ".join(have_st),
                                " then ".join(file_st), e["slug"], seq))
                continue
            new = [dict(o, key=a["key"], seq=seq, correct=bool(
                have_st) or i > 0, claim=_settle_claim(
                    conn, project, o["claim"], cache, notes,
                    where + " outcome", missing))
                for i, o in enumerate(a["outcomes"][len(have_st):])]
            p["outcomes"].extend(new)
            _basis_notes(notes, "%s (attempt %d)" % (where, seq), have,
                         have["outcomes"], new)
        if unlinked:
            notes.append("not linked (no such task in project %s): %s"
                         % (project, ", ".join(unlinked)))
        if missing:
            notes.append("tasks named as provenance but not in project %s "
                         "(kept as the file's claims): %s"
                         % (project, ", ".join(sorted(missing))))
        if row is not None:
            p["action"] = "update" if (p["attempts"] or p["outcomes"]
                                       or p["links"]) else "unchanged"
        else:
            counts["entries"] += 1
            counts["problems" if e["kind"] == "problem" else "pages"] += 1
        counts["attempts"] += len(p["attempts"])
        counts["outcomes"] += len(p["outcomes"]) + sum(
            len(a["outcomes"]) for a in p["attempts"])
        counts["links"] += len(p["links"])
    return {"entries": out, "counts": counts,
            "notes": [n for p in out for n in
                      ("%s: %s" % (p["slug"], x) for x in p["notes"])]}


def _sim_prov(claim, author):
    return {"writer": text_mask.AGENT, "author": author,
            "host": kb.IMPORT_HOST, "task": claim.get("task"),
            "run": claim.get("run"), "model": claim.get("model"),
            "commit": claim.get("commit")}


def _sim_attempt(claim):
    """The attempt as it will be stored (for :func:`kb.outcome_basis`)."""
    return {"provenance": _sim_prov(claim, claim.get("author") or "agent"),
            "created": claim.get("date") or "(now)"}


def _basis_notes(notes, where, attempt, stored, new):
    """A note for each new outcome whose file ``basis`` differs from what
    the stored columns will make it (``kb.outcome_basis``)."""
    chain = list(stored)
    for o in new:
        c = o["claim"]
        chain.append({"status": o["status"],
                      "provenance": _sim_prov(c, c.get("author") or "agent"),
                      "created": c.get("date") or "(now)"})
        got = kb.outcome_basis(dict(attempt, outcomes=chain),
                               len(chain) - 1)[0]
        if o.get("basis") and o["basis"] != got:
            notes.append("%s: the file says the outcome %s was %s; it reads "
                         "%s here (an imported outcome is what its file "
                         "says, and anyone can write a file: it is shown as "
                         "the file's statement and counts as observed only "
                         "once QA, you or a later task observes it here, "
                         "with pm kb confirm)"
                         % (where, o["status"], o["basis"], got))


# ---------------------------------------------------------------- writing

def _prov(conn, project, claim, author):
    return kb.clean_provenance(conn, project, {
        "writer": text_mask.AGENT, "author": author, "host": kb.IMPORT_HOST,
        "task": claim.get("task"), "run": claim.get("run"),
        "model": claim.get("model"), "commit_sha": claim.get("commit")})


def apply(conn, project, planned, source, importer, writer=None):
    """Write what :func:`plan` found. Every row is an agent's (free text
    masked) with host ``import`` and the file's claims as provenance
    (module docstring); ``importer`` is who ran the import (``{writer,
    author, host}``) and ``source`` the file's name, both put in each
    event's ``import`` data with the attempt's key. ``writer`` is accepted
    for the masking registry and must be the agent's: imported text is
    always masked. Returns ``planned`` with each new attempt's ``seq``.

    It never creates ``project``: the caller does, with
    ``cli.Context.ensure_project`` (``kb_cli.cmd_import``), which keeps the
    plain-folder rule (docs/plain-folders.md); a project with no row is
    refused before anything is written."""
    if writer not in (None, text_mask.AGENT):
        raise ValueError("imported text is written as an agent's (masked)")
    w = text_mask.AGENT
    if db.get_project(conn, project) is None:
        raise ValueError("unknown project %r: create it before importing "
                         "into it (cli.Context.ensure_project)" % project)
    base = {"file": source, "by": importer}
    for p in planned["entries"]:
        if p["action"] in ("skip", "unchanged"):
            continue
        if p["action"] == "add":
            kb.add_entry(conn, project, p["slug"], p["title"], kind=p["kind"],
                         summary=p["summary"], body=p["body"], tags=p["tags"],
                         tasks=p["links"], writer=w,
                         prov=_prov(conn, project, {}, "agent"),
                         event={"import": base})
        else:
            for t in p["links"]:
                kb.link_task(conn, project, p["slug"], t, writer=w,
                             prov=_prov(conn, project, {}, "agent"))
        for a in p["attempts"]:
            c = a["claim"]
            got = kb.add_attempt(
                conn, project, p["slug"], a["change"],
                rationale=a["rationale"], predicted=a["predicted"],
                files=a["files"], writer=w,
                prov=_prov(conn, project, c, c.get("author") or "agent"),
                created=c.get("date"),
                event={"import": dict(base, key=a["key"])})
            a["seq"] = got["seq"]
            for i, o in enumerate(a["outcomes"]):
                _outcome(conn, project, p["slug"], a["seq"], a["key"], o,
                         base, correct=i > 0)
        for o in p["outcomes"]:
            _outcome(conn, project, p["slug"], o["seq"], o["key"], o, base,
                     correct=o.get("correct", False))
    return planned


def _outcome(conn, project, slug, seq, key, o, base, correct=False):
    c = o["claim"]
    kb.record_outcome(conn, project, slug, seq, o["status"],
                      observed=o["observed"], correct=correct,
                      expected_observer=o.get("expected_observer"),
                      writer=text_mask.AGENT,
                      prov=_prov(conn, project, c,
                                 c.get("author") or "agent"),
                      created=c.get("date"),
                      event={"import": dict(base, key=key)})


# ---------------------------------------------------------------- text

def _first(text, n=72):
    line = text.strip().splitlines()[0] if text.strip() else ""
    return line if len(line) <= n else line[:n - 3] + "..."


def _claim_text(c, checked=False):
    bits = []
    if checked:
        bits.append("the file says recorded by %s"
                    % (c.get("author") or "agent"))
    elif c.get("author"):
        bits.append(c["author"])
    if c.get("task"):
        bits.append("task " + c["task"] + (" run %d" % c["run"]
                                           if c.get("run") else ""))
    if c.get("commit"):
        bits.append("commit " + c["commit"][:7])
    if c.get("date"):
        bits.append(c["date"])
    return ", ".join(bits)


# Said once under the entries of any import that adds outcomes.
OUTCOMES_NOTE = (
    "  Imported outcomes are claims here: who the file says recorded or saw "
    "each one is shown as the file's statement, and it counts as observed "
    "only once QA, you or a later task observes it here (pm kb confirm).")


def report(planned, project, path, dry_run):
    """The text ``pm kb import`` prints: one block per entry with what is
    (or would be) added, the notes, then a summary line."""
    verb = "would add" if dry_run else "added"
    lines = ["%s %s into project %s%s:" % (
        "Dry run of" if dry_run else "Imported", path, project,
        " (nothing written)" if dry_run else "")]
    for p in planned["entries"]:
        if p["action"] == "add":
            head = "  %s %s %s: %s" % (verb, p["kind"], p["slug"], p["title"])
            if p["links"]:
                head += " (links: %s)" % ", ".join(p["links"])
        elif p["action"] == "update":
            head = "  %s exists: %s" % (p["slug"], ", ".join(filter(None, (
                p["links"] and "link %s" % ", ".join(p["links"]),
                p["attempts"] and "%d new attempt%s" % (
                    len(p["attempts"]), "" if len(p["attempts"]) == 1
                    else "s"),
                p["outcomes"] and "%d new outcome%s" % (
                    len(p["outcomes"]), "" if len(p["outcomes"]) == 1
                    else "s")))))
        elif p["action"] == "skip":
            head = "  skip %s (removed here)" % p["slug"]
        else:
            head = "  %s exists: nothing new" % p["slug"]
        lines.append(head)
        for i, a in enumerate(p["attempts"]):
            n = a.get("seq")
            tag = ("attempt %d" % n) if n else "attempt +%d" % (i + 1)
            line = "    %s [%s] %s (%s)" % (tag, a["key"], _first(a["change"]),
                                            _claim_text(a["claim"]) or
                                            "no claim")
            lines.append(line)
            for o in a["outcomes"]:
                lines.append("      outcome %s (imported; %s)" % (
                    o["status"], _claim_text(o["claim"], checked=True)))
        for o in p["outcomes"]:
            lines.append("    outcome for attempt %d [%s]: %s (imported; %s)"
                         % (o["seq"], o["key"], o["status"],
                            _claim_text(o["claim"], checked=True)))
    if planned["counts"]["outcomes"]:
        lines.append(OUTCOMES_NOTE)
    if planned["notes"]:
        lines.append("Notes:")
        lines.extend("  - " + n for n in planned["notes"])
    c = planned["counts"]
    lines.append(
        "Summary: %s %d entr%s (%d problem%s, %d page%s), %d attempt%s, %d "
        "outcome%s, %d link%s; %d entr%s already here, %d skipped."
        % (verb, c["entries"], "y" if c["entries"] == 1 else "ies",
           c["problems"], "" if c["problems"] == 1 else "s", c["pages"],
           "" if c["pages"] == 1 else "s", c["attempts"],
           "" if c["attempts"] == 1 else "s", c["outcomes"],
           "" if c["outcomes"] == 1 else "s", c["links"],
           "" if c["links"] == 1 else "s", c["existing"],
           "y" if c["existing"] == 1 else "ies", c["skipped"]))
    return "\n".join(lines)


def to_json(planned):
    """The JSON shape (README_AGENTS.md, Knowledge base)."""
    entries = []
    for p in planned["entries"]:
        entries.append({
            "slug": p["slug"], "kind": p["kind"], "title": p["title"],
            "action": p["action"], "links": p["links"],
            "attempts": [{"key": a["key"], "seq": a.get("seq"),
                          "change": a["change"], "claim": a["claim"],
                          "outcome": None if not a["outcome"] else {
                              "status": a["outcome"]["status"],
                              "claim": a["outcome"]["claim"]},
                          "outcomes": [{"status": o["status"],
                                        "claim": o["claim"]}
                                       for o in a["outcomes"]]}
                         for a in p["attempts"]],
            "outcomes": [{"key": o["key"], "seq": o["seq"],
                          "status": o["status"], "claim": o["claim"]}
                         for o in p["outcomes"]],
            "notes": p["notes"]})
    return {"entries": entries, "counts": planned["counts"],
            "notes": planned["notes"]}


# ---------------------------------------------------------------- export

def _claim_out(prov, created):
    """A row's provenance as an import file states it (``you``, whom a
    file can't speak for, as ``agent``)."""
    out = {"author": prov["author"] if prov["author"] != "you" else "agent"}
    for k, v in (("task", prov.get("task")), ("run", prov.get("run")),
                 ("model", prov.get("model")),
                 ("commit", prov.get("commit")), ("date", created)):
        if v not in (None, ""):
            out[k] = v
    return out


def export(conn, project, slugs=None, left_out=None):
    """The live entries (or ``slugs``) as an import file (``pm kb export
    --format import``): every attempt with all its outcomes, oldest first,
    each with its author, task, run, model, commit, date and ``basis``
    (claimed or observed, as read here: an outcome imported here is a
    claim). Importing it elsewhere keeps who recorded what as the file's
    statement and makes every outcome a claim there (:func:`plan` notes
    each observation that comes in as a claim): a round trip never turns
    a claim into an observation.

    pm's own setup page (:func:`kb_setup.is_setup_page`) is left out, even
    when named: its facts are this project's and this machine's, and
    another project gets its own from ``pm kb setup``. Its slug is
    appended to ``left_out`` when that is a list."""
    from pmtool import kb_setup
    if not slugs:
        slugs = [e["slug"] for e in kb.list_entries(conn, project)]
    entries = []
    for slug in slugs:
        e = kb.get_entry(conn, project, slug)
        if kb_setup.is_setup_page(conn, project, e):
            if isinstance(left_out, list):
                left_out.append(e["slug"])
            continue
        out = {"slug": e["slug"], "kind": e["kind"], "title": e["title"],
               "summary": e["summary"], "body": e["body"], "tags": e["tags"],
               "links": e["tasks"]}
        atts = []
        for a in e["attempts"]:
            x = {"change": a["change"], "rationale": a["rationale"],
                 "predicted": a["predicted"], "files": a["files"]}
            x.update(_claim_out(a["provenance"], a["created"]))
            if a["outcomes"]:
                x["outcomes"] = [dict(
                    {"status": o["status"], "observed": o["observed"],
                     "basis": o["basis"]},
                    **({"expected_observer": o[kb.EXPECT_KEY]}
                       if o.get(kb.EXPECT_KEY) else {}),
                    **_claim_out(o["provenance"], o["created"]))
                    for o in a["outcomes"]]
            atts.append(x)
        if atts:
            out["attempts"] = atts
        entries.append(out)
    return {"format": FORMAT, "version": VERSION, "project": project,
            "source": "pm kb export --format import of project %s, %s"
                      % (project, db.now()), "entries": entries}
