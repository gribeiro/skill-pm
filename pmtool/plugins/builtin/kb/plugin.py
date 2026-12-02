"""``/api/x/kb``: the knowledge base on the board (built-in plugin ``kb``;
storage :mod:`pmtool.kb`, commands ``pm kb``, design
``docs/kb/design.md``; the board page is ``static/kb.js``).

The ``pm kb`` command itself is core (``pmtool/kb_cli.py``) so that a
plain ``pm`` command never builds a plugin kernel (``boot.CLI_PROVIDES``);
it asks :func:`pmtool.kb.enabled`, which reads this plugin's enable state,
and says the knowledge base is off when this plugin is disabled. These
routes are the board's: they exist only while the plugin is mounted, and
the per-project ones are 404 for a project that has it turned off.

Writes are the user's (the board is the user's path, CONTRIBUTING.md): the
server's guards check the Origin, the page token and a loopback client
before a handler runs, and every write here calls the store with
``writer=USER``, author ``you`` and host ``board``. Attempts and outcomes
are append-only here too: there is no route that changes one.
"""

from pmtool import db, kb, runs, text_mask

ENTRY_FIELDS = ("slug", "title", "kind", "summary", "body", "tags", "tasks")
EDIT_FIELDS = ("title", "summary", "body", "kind", "tags")
ATTEMPT_FIELDS = ("change", "rationale", "predicted", "files", "outcome",
                  "observed", "observer", "task", "run", "commit")
OUTCOME_FIELDS = ("status", "observed", "correct")
LINK_FIELDS = ("task",)


def _project(req):
    project = req.params.get("project") or ""
    if db.get_project(req.conn, project) is None:
        raise KeyError("unknown project %r" % project)
    if not kb.enabled(req.conn, project):
        raise KeyError("the knowledge base is off for project %r" % project)
    return project


def _int(value, default):
    try:
        return max(1, min(100, int(value)))
    except (TypeError, ValueError):
        return default


def _body(req, allowed):
    body = req.body if isinstance(req.body, dict) else {}
    unknown = sorted(set(body) - set(allowed))
    if unknown:
        raise ValueError("unknown field(s): %s (allowed: %s)"
                         % (", ".join(unknown), ", ".join(allowed) or "none"))
    return body


def _prov(req, project, body=None):
    """The user's provenance on the board, with the task, run and commit
    the form gave (validated by the store)."""
    body = body or {}
    return kb.clean_provenance(req.conn, project, {
        "writer": text_mask.USER, "author": "you", "host": "board",
        "task": body.get("task"), "run": body.get("run"),
        "commit_sha": body.get("commit")})


def _text(body, key):
    v = body.get(key)
    if v is not None and not isinstance(v, str):
        raise ValueError("%s must be text" % key)
    return v


def _list(body, key):
    v = body.get(key)
    if v is None:
        return []
    if isinstance(v, str):
        return [x.strip() for x in v.split(",") if x.strip()]
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise ValueError("%s must be a list of text" % key)
    return v


# ---------------------------------------------------------------- reading

# GET /api/x/kb: {projects: {name: true|false}}, whether the knowledge base
# is on for each project (the board shows its page and links only where it
# is)
def status(req):
    return {"projects": {p["name"]: kb.enabled(req.conn, p["name"])
                         for p in db.list_projects(req.conn)}}


# GET /api/x/kb/<project>[?q=WORDS&kind=problem|page&tag=T&task=SLUG
# &removed=1&limit=N]: the entries as `pm kb list --json` gives them
# ({project, entries}), or with q= as `pm kb search --json`
# ({project, query, results})
def entries(req):
    project = _project(req)
    q = req.query
    kind = q.get("kind") or None
    if q.get("q"):
        rows = kb.search(req.conn, project, q["q"], kind=kind,
                         limit=_int(q.get("limit"), 20))
        return {"project": project, "query": q["q"], "results": rows}
    rows = kb.list_entries(req.conn, project, kind=kind,
                           tag=q.get("tag") or None,
                           task=q.get("task") or None,
                           removed=q.get("removed") in ("1", "true"))
    return {"project": project, "entries": rows}


def _transcripts(conn, project, e):
    """``{task: [run, ...]}``: the runs named in the entry's provenance
    that have a transcript recorded (the page links those to the viewer)."""
    wanted = {}
    provs = [a["provenance"] for a in e["attempts"]]
    provs += [o["provenance"] for a in e["attempts"] for o in a["outcomes"]]
    for p in provs:
        if p.get("task") and p.get("run") is not None:
            wanted.setdefault(p["task"], set()).add(p["run"])
    out = {}
    for task, nums in sorted(wanted.items()):
        try:
            rs = runs.list_runs(conn, project, task)
        except (KeyError, ValueError):
            continue  # the task is gone
        have = sorted(r["run"] for r in rs if r["run"] in nums
                      and (r.get("transcript") or r.get("archive")))
        if have:
            out[task] = have
    return out


# GET /api/x/kb/<project>/<slug>[?history=1&markdown=1]: one entry as
# `pm kb show --json` gives it, plus `transcripts` ({task: [run, ...]}: the
# provenance runs with a transcript) and `markdown` with markdown=1
def entry(req):
    project = _project(req)
    history = req.query.get("history") in ("1", "true")
    e = kb.get_entry(req.conn, project, req.params.get("slug") or "",
                     with_history=history)
    e["transcripts"] = _transcripts(req.conn, project, e)
    if req.query.get("markdown") in ("1", "true"):
        e["markdown"] = kb.entry_markdown(e, history=history)
    return e


# ---------------------------------------------------------------- writing

# POST /api/x/kb/<project> {slug, title, kind?, summary?, body?, tags?,
# tasks?}: add an entry (as `pm kb add`); 201 and the entry
def add(req):
    project = _project(req)
    b = _body(req, ENTRY_FIELDS)
    e = kb.add_entry(req.conn, project, b.get("slug") or "",
                     _text(b, "title") or "", kind=b.get("kind") or "problem",
                     summary=_text(b, "summary") or "",
                     body=_text(b, "body") or "", tags=_list(b, "tags"),
                     tasks=_list(b, "tasks"), writer=text_mask.USER,
                     prov=_prov(req, project))
    return 201, e


# PUT /api/x/kb/<project>/<slug> {title?, summary?, body?, kind?, tags?}:
# change an entry (as `pm kb edit`; `tags` is the whole new list); the
# entry plus `changed`
def edit(req):
    project = _project(req)
    b = _body(req, EDIT_FIELDS)
    slug = req.params.get("slug") or ""
    add_tags, remove_tags = (), ()
    if "tags" in b:
        new = kb.clean_tags(_list(b, "tags"))
        cur = kb.get_entry(req.conn, project, slug)["tags"]
        add_tags = [t for t in new if t not in cur]
        remove_tags = [t for t in cur if t not in new]
    return kb.edit_entry(req.conn, project, slug, title=_text(b, "title"),
                         summary=_text(b, "summary"), body=_text(b, "body"),
                         kind=b.get("kind") or None, add_tags=add_tags,
                         remove_tags=remove_tags, writer=text_mask.USER,
                         prov=_prov(req, project))


# POST /api/x/kb/<project>/<slug>/attempts {change, rationale?, predicted?,
# files?, outcome?, observed?, observer?, task?, run?, commit?}: append an
# attempt (observer: who will observe its outcome, a claim; as
# `pm kb attempt`); 201 and the attempt
def attempt(req):
    project = _project(req)
    b = _body(req, ATTEMPT_FIELDS)
    a = kb.add_attempt(req.conn, project, req.params.get("slug") or "",
                       _text(b, "change") or "",
                       rationale=_text(b, "rationale") or "",
                       predicted=_text(b, "predicted") or "",
                       files=_list(b, "files"),
                       outcome=b.get("outcome") or None,
                       observed=_text(b, "observed") or "",
                       expected_observer=_text(b, "observer") or None,
                       writer=text_mask.USER, prov=_prov(req, project, b))
    return 201, a


# POST /api/x/kb/<project>/<slug>/attempts/<seq>/outcome {status,
# observed?, correct?}: record what an attempt did, once; correct: true adds
# a correction (as `pm kb outcome`); the attempt plus `already_recorded`.
# A correction with what you saw (the page's Confirm, Refute and Correct
# outcome) goes through `pm kb confirm`'s check (kb.confirm): the same
# observation again (a double click, a retried request) adds nothing and
# answers 200 with already_recorded true.
def outcome(req):
    project = _project(req)
    b = _body(req, OUTCOME_FIELDS)
    slug, seq = req.params.get("slug") or "", req.params.get("seq") or ""
    status = b.get("status") or ""
    observed = _text(b, "observed") or ""
    if b.get("correct") is True and observed.strip():
        kb.check_status(status)
        a = kb.confirm(req.conn, project, slug, seq, observed, status=status,
                       writer=text_mask.USER, prov=_prov(req, project))
        return dict(a, already_recorded=bool(a.get("already_recorded")))
    a = kb.record_outcome(req.conn, project, slug, seq, status,
                          observed=observed,
                          correct=b.get("correct") is True,
                          writer=text_mask.USER, prov=_prov(req, project))
    return dict(a, already_recorded=False)


# POST /api/x/kb/<project>/<slug>/remove, .../restore {}: hide an entry
# (soft delete) or bring it back; the entry
def remove(req):
    project = _project(req)
    _body(req, ())
    return kb.remove_entry(req.conn, project, req.params.get("slug") or "",
                           writer=text_mask.USER, prov=_prov(req, project))


def restore(req):
    project = _project(req)
    _body(req, ())
    return kb.restore_entry(req.conn, project, req.params.get("slug") or "",
                            writer=text_mask.USER, prov=_prov(req, project))


# POST /api/x/kb/<project>/<slug>/link, .../unlink {task}: link the entry to
# a task or remove the link; {entry, task, linked}
def link(req):
    project = _project(req)
    b = _body(req, LINK_FIELDS)
    return kb.link_task(req.conn, project, req.params.get("slug") or "",
                        b.get("task") or "", writer=text_mask.USER,
                        prov=_prov(req, project))


def unlink(req):
    project = _project(req)
    b = _body(req, LINK_FIELDS)
    return kb.unlink_task(req.conn, project, req.params.get("slug") or "",
                          b.get("task") or "", writer=text_mask.USER,
                          prov=_prov(req, project))


def setup(api):
    api.route("GET", "", status)
    api.route("GET", "{project}", entries)
    api.route("GET", "{project}/{slug}", entry)
    api.route("POST", "{project}", add)
    api.route("PUT", "{project}/{slug}", edit)
    api.route("POST", "{project}/{slug}/attempts", attempt)
    api.route("POST", "{project}/{slug}/attempts/{seq}/outcome", outcome)
    api.route("POST", "{project}/{slug}/remove", remove)
    api.route("POST", "{project}/{slug}/restore", restore)
    api.route("POST", "{project}/{slug}/link", link)
    api.route("POST", "{project}/{slug}/unlink", unlink)
