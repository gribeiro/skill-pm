"""The user's answers to a plugin suggestion (``pm insights plugins answer
ID create|later|never|undo``, ``POST /api/plugin-suggestions/<project>/
answer``): Create it, Not now, Never suggest this again, and Undo. The
design is ``docs/spikes/plugin-suggestions.md``, sections 6, 8 and 10.

* Every answer is the user's. An agent (a host marker of
  :data:`pmtool.plugin_trust.HOST_AGENT_ENVS`, ``PM_AGENT``, the PM's
  role) is refused with :data:`REFUSED`: a PM that answered Not now would
  hide a suggestion from the user for 5 sprints, and one that answered
  Create would file plugin work nobody asked for. The board writes as
  you.
* An answer is a ``plugin_suggestion`` event (no migration), ``{action,
  id, detector, kind, plugin, counts: {occurrences, sprints},
  sprints_started, by: "you", task?, entry?}``; no free text from the
  project is in it. :func:`pmtool.plugin_suggest.fold` folds them and
  :func:`pmtool.plugin_suggest.came_back` says when a Not now comes back
  (5 more sprints, or the occurrences grew by half and by 3 at least).
  Never never comes back. Undo takes the newest answer back, leaving the
  state before it.
* Create on a command, check or panel files one task for the PM
  (labels ``from-user`` and ``plugin``, P2, no sprint, slug
  ``plugin-<name>``), whose ``task_add`` event names the suggestion, with
  the fixed brief of section 8: the plugin arrives disabled, and nothing
  here adds or enables a plugin. The project's words in it (the
  suggestion's sentence) are inside a reference-data fence
  (:func:`pmtool.ref_fence.wrap`), as ``pm insights plugins`` shows them
  to an agent. A second Create returns the task already filed (also
  after an Undo: a task whose ``task_add`` names the suggestion is
  reused) and files nothing. Create on a ``page`` writes the convention
  page the user confirmed (``--dry-run`` shows it and writes nothing).
Standard library only; no model."""

import hashlib
import json

from pmtool import db, plugin_suggest as ps, ref_fence

ACTIONS = ("create", "later", "never", "undo")
YOU = "you"
LABELS = ("from-user", "plugin")
PRIORITY = "P2"
CONVENTION_TAGS = ("convention", "plugin-suggestion")
REFUSED = ("pm insights plugins answer is for you: only the user answers a "
           "plugin suggestion, on the Insights page or in a terminal")
WORDS = dict(ps.WORDS, undo="Undo")
# The last sentence of each detector's template (pmtool.plugin_suggest)
# and the job it names, for the task's title and "Done when".
TAILS = (
    ("A command could file or do it.", "file or do the recurring task"),
    ("A check could ask for its result before a merge.",
     "require evidence of the brief's command before a merge"),
    ("A check could catch it before a merge.", "catch it before a merge"),
    ("A check could catch them before a merge.",
     "catch them before a merge"),
    ("A command or a board panel could answer it.", "answer it"),
)
PROVIDES = {"command": "commands",
            "check": "hooks (and commands, if it records its evidence "
                     "with one)",
            "panel": "routes, static and pages"}
BUILD = {
    "command": "Command: pm {name}, which does the job for one task or the "
               "whole project and prints one line per item it touched; "
               "--json prints the same as data.",
    "check": "Check: a before-merge veto (api.before_merge) that refuses a "
             "branch until the evidence this repetition is about is there "
             "(a task comment or a file the plugin's command records), says "
             "what is missing in one line, and allows on error "
             "(on_error \"allow\").",
    "panel": "Panel: a board page (board.page, provides.pages) that shows "
             "what the requests asked for, reading its own route under "
             "/api/x/{name}/, with a task-sheet section "
             "(board.detailSection) when it concerns one task.",
}


class Refused(ValueError):
    """An agent tried to answer (exit 2 in the CLI, 403 on the board)."""


# ---------------------------------------------------------------- who

def agent_problem(conn, project, environ=None):
    """Why the caller is not the user, or None. Refused: any host marker
    or ``PM_AGENT`` (:mod:`pmtool.plugin_trust`'s rules 1 and 2), and
    whoever the Insights store does not take for you (the PM's role, a
    sub-agent, a lead, a worker, the assistant, an analyst run)."""
    import os
    from pmtool import insights_store, plugin_trust
    env = os.environ if environ is None else environ
    for name in plugin_trust.HOST_AGENT_ENVS + (plugin_trust.AGENT_ENV,):
        if env.get(name):
            return "%s is set" % name
    c = insights_store.caller(conn, project, env)
    if c["as"] != insights_store.YOU:
        return "this is %s" % c["who"]
    return None


def check_caller(conn, project, environ=None):
    """``"you"``, or :class:`Refused` with :data:`REFUSED`."""
    if agent_problem(conn, project, environ):
        raise Refused(REFUSED)
    return YOU


# ---------------------------------------------------------------- reading

def _sprints_started(conn, project):
    return len(ps.Clock(db.list_sprints(conn, project)).started)


def _events(conn, project):
    return [dict(r) for r in conn.execute(
        "SELECT id, ts, data FROM events WHERE project = ? AND kind = ?"
        " ORDER BY id", (project, ps.EVENT))]


def _linked(conn, project, sid, kind="task_add"):
    """What an earlier Create made for ``sid`` and still exists, else
    None: the task whose ``task_add`` names the suggestion (``kind``
    ``task_add``), or the knowledge base page whose ``kb_add`` does
    (``kb_add``: its slug)."""
    rows = conn.execute(
        "SELECT task_id, data FROM events WHERE project = ? AND kind = ?"
        " AND data LIKE ? ORDER BY id DESC",
        (project, kind, "%\"suggestion\"%")).fetchall()
    for tid, data in rows:
        try:
            d = json.loads(data)
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("suggestion") != sid:
            continue
        if kind == "kb_add":
            row = conn.execute(
                "SELECT slug FROM kb_entries WHERE project = ? AND slug = ?"
                " AND removed IS NULL", (project, d.get("entry") or "")
            ).fetchone()
            if row is not None:
                return row[0]
            continue
        t = db.get_task(conn, project, d.get("slug") or "")
        if t is not None and t["id"] == tid:
            return t
    return None


def _until(s):
    """When a Not now on ``s`` comes back: ``(sprints, occurrences)``."""
    occ = s["saving"]["occurrences"]
    return ps.COMEBACK_SPRINTS, occ + max(ps.COMEBACK_GROWTH, -(-occ // 2))


# ---------------------------------------------------------------- the task

def _job(s):
    if s["detector"] == "named_script":
        path = ref_fence.ident(s["subject"], user=False)
        return "require evidence from %s before a merge" % path
    if s["detector"] == "repeated_triage":
        if s["subject"].partition(":")[2] == "flaky test":
            return "rerun suspected flaky tests and file the results in triage"
        return "file recurring triage items"
    sentence = s["sentence"]
    for end, job in TAILS:
        if (sentence or "").endswith(end):
            return job
    return "take over this repeated work"


def _safe(text):
    """Project text for a task detail: no template blank (``[[...]]``,
    which ``pm task lint`` would report) can form in it."""
    return str(text).replace("[[", "[ [").replace("]]", "] ]")


def _name(s, taken):
    if s.get("plugin"):
        return s["plugin"]
    if s["detector"] == "brief_step":
        return ps.plugin_name("step-%s" % s["subject"][:6], taken)
    return ps.plugin_name(s["detector"].replace("_", "-"), taken)


def _free_slug(conn, project, base):
    slug, n = base, 2
    while db.get_task(conn, project, slug) is not None:
        slug = "%s-%d" % (base, n)
        n += 1
    return slug


def _list(items, fmt=str):
    items = [fmt(x) for x in items or ()]
    return ", ".join(items) if items else "none"


def task_draft(conn, project, s, now, taken=()):
    """The task Create files for suggestion ``s`` (section 8):
    ``{slug, title, detail, priority, labels, plugin}``."""
    name = _name(s, taken)
    job = _job(s)
    title = ("Build the %s plugin to %s" if s["detector"] in
             ("named_script", "repeated_triage", "brief_step")
             else "Build the %s plugin: %s") % (name, job)
    ev = s["evidence"]
    sid = ref_fence.ident(s["id"], user=False)
    why = ref_fence.wrap(
        "The suggestion, as plugin suggestions counted it",
        _safe("%s Counted: %s." % (s["sentence"], s["saving"]["text"])),
        "a sentence pm built from counts that may quote words the "
        "project's people and agents wrote")
    tri = ["#%s" % number for key in ("triage", "requests")
           for number in ev.get(key) or ()]
    detail = "\n".join([
        "Suggested by plugin suggestions on the Insights page (id %s), from "
        "the" % sid,
        "project's own history; the user chose Create on %s." % ps._day(now),
        "",
        "## Why",
        why,
        "",
        "## Evidence",
        "- Tasks: %s" % _list(ev["tasks"],
                              lambda x: ref_fence.ident(x, user=False)),
        "- Knowledge base: %s" % _list(ev["kb"],
                                       lambda x: ref_fence.ident(
                                           x, user=False)),
        "- Triage / requests: %s" % _list(tri),
        "",
        "## What to build",
        "A project plugin named %s, kind %s, in .pm/plugins/%s/ of this"
        % (name, s["kind"], name),
        "repository: pm-plugin.json (manifest 1, api 1, \"pm\" range from pm "
        "--version,",
        "provides only what it uses: %s)" % PROVIDES[s["kind"]],
        "and plugin.py with setup(api). Read docs/plugins/authoring.md first; "
        "start",
        "from examples/plugins/hello/. %s" % BUILD[s["kind"]].format(
            name=name),
        "",
        "## Rules",
        "- It arrives disabled. Never run pm plugin add or pm plugin enable "
        "(they",
        "  refuse agents); never write plugins.* prefs. The user reads and "
        "enables it.",
        "- Test it with a temp PM_DB and PM_HOME and PM_PLUGIN_TRUST=1, as",
        "  tests/test_plugin_*.py do; never against the real database.",
        "- A check never runs longer than its timeout; slow work is a "
        "command.",
        "",
        "## Done when",
        "- pm plugin list in this repository shows %s as available, origin"
        % name,
        "  project, and pm plugin doctor (after enabling it in the temp "
        "project)",
        "  reports no problem.",
        "- tests/test_plugin_%s.py mounts it in a temp project and shows it"
        % name.replace("-", "_"),
        "  doing its job (%s) on a planted case, and doing nothing on a" % job,
        "  case it must leave alone.",
        "- The full check passes.",
    ])
    return {"slug": _free_slug(conn, project, "plugin-%s" % name),
            "title": title,
            "detail": detail, "priority": PRIORITY, "labels": list(LABELS),
            "plugin": name}


# ---------------------------------------------------------------- the page

def _step_text(conn, project, s):
    """The step a ``brief_step`` suggestion is about, as the newest of its
    tasks wrote it (the sentence only shows its first 160 characters)."""
    for slug in s["evidence"]["tasks"]:
        t = db.get_task(conn, project, slug)
        for n, raw in ps.steps(ps.sentences((t or {}).get("detail"))):
            if hashlib.sha1(n.encode("utf-8")).hexdigest()[:12] == \
                    s["subject"]:
                return raw
    return None


def _free_entry(conn, project, base):
    slug, n = base, 2
    while conn.execute("SELECT 1 FROM kb_entries WHERE project = ? AND"
                       " slug = ?", (project, slug)).fetchone():
        slug = "%s-%d" % (base[:44], n)
        n += 1
    return slug


def page_draft(conn, project, s):
    """The convention page Create offers for a ``page`` suggestion:
    ``{slug, title, summary, body, tags}``. The step is quoted on one
    line (:func:`pmtool.ref_fence.one_line`: no fence, bidi or control
    character)."""
    if s["detector"] == "problem_returns":
        return _problem_page(conn, project, s)
    raw = _step_text(conn, project, s) or s["sentence"]
    step = ref_fence.one_line(raw, 1000)
    words = db.slugify(" ".join(step.split()[:6])) or s["subject"]
    count = s["saving"]["text"]
    return {"slug": _free_entry(conn, project, ("conv-%s" % words)[:48]
                                .strip("-")),
            "title": ref_fence.one_line(raw, 120),
            "summary": ref_fence.one_line(
                "A step %s; made a convention from a plugin suggestion "
                "(id %s) when you chose Create." % (count, s["id"]), 480),
            "body": _safe("“%s”\n\nThis step was %s (tasks: %s). It is a "
                          "convention now, so it is in every brief." % (
                              step, count, ", ".join(
                                  s["evidence"]["tasks"][:10]))),
            "tags": list(CONVENTION_TAGS)}


def _problem_page(conn, project, s):
    from pmtool import kb

    entry = kb.get_entry(conn, project, s["evidence"]["kb"][0])
    title = "Prevention guidance for %s" % ps._quote(entry["title"], 90)
    changes = ps._uniq(
        ref_fence.one_line(a["change"], 480)
        for a in reversed(entry["attempts"])
        if (a["outcome"] or {}).get("status") == "worked"
        and (not a["provenance"].get("task")
             or a["provenance"]["task"] in s["evidence"]["tasks"]))
    body = [
        "From knowledge base problem %s (%s)." % (
            entry["slug"], s["saving"]["text"]),
        "",
        "Changes recorded as worked",
        "",
        *("- %s" % change for change in changes[:5]),
    ]
    return {"slug": _free_entry(conn, project, ("conv-" + entry["slug"])[:48]
                                .rstrip("-")),
            "title": title,
            "summary": ref_fence.one_line(entry["summary"] or entry["title"], 480),
            "body": _safe("\n".join(body)), "tags": list(CONVENTION_TAGS)}


# ---------------------------------------------------------------- answering

def _record(conn, project, s, action, started, task=None, entry=None,
            answer=None, plugin=None):
    """Log one ``plugin_suggestion`` event for ``s`` (for an undo, with
    the fields of the answer it takes back)."""
    a = answer or {}
    counts = a.get("counts") if answer else {
        "occurrences": s["saving"]["occurrences"],
        "sprints": s["saving"]["sprints"]}
    data = {"action": action, "id": s["id"],
            "detector": a.get("detector") or s["detector"],
            "kind": a.get("kind") or s["kind"],
            "plugin": a.get("plugin") if answer else (
                plugin or s.get("plugin")),
            "counts": counts or {}, "sprints_started": started, "by": YOU}
    task = task or (a.get("task") if answer else None)
    entry = entry or (a.get("entry") if answer else None)
    if task:
        data["task"] = task
    if entry:
        data["entry"] = entry
    return db.log_event(conn, project, ps.EVENT, None, data)


def _after(conn, project, s):
    """``s`` with its answer as the events now fold it."""
    out = dict(s)
    out["answer"] = ps.fold(_events(conn, project)).get(s["id"])
    return out


def _made_task(t, existing):
    return {"kind": "task", "slug": t["slug"], "status": t["status"],
            "existing": existing}


def answer(conn, project, sid, action, by, dry_run=False, repo=None,
           now=None, taken=None, writer=None, host=None):
    """Answer suggestion ``sid`` of ``project`` with ``action`` (create,
    later, never or undo) as ``by`` (only ``"you"``: anyone else is
    :class:`Refused`). ``dry_run``: what Create would make, nothing
    written. ``writer``/``host``: the convention page's provenance (the
    board passes the user and ``board``).

    Returns ``{suggestion (its answer folded), made, status}``: ``made``
    is ``{kind: task, slug, status, existing}``, ``{kind: kb, slug,
    existing}`` or None; ``status`` 201 when Create made something new,
    else 200. With ``dry_run``, ``draft`` (the task or the page) instead.
    ValueError: an unknown answer, or an id not suggested now;
    :class:`pmtool.db.Conflict`: already answered, or nothing to undo."""
    if by != YOU:
        raise Refused(REFUSED)
    if action not in ACTIONS:
        raise ValueError("answer must be one of %s, got %s" % (
            ", ".join(ACTIONS), ref_fence.named(action)))
    if not isinstance(sid, str) or not sid.strip():
        raise ValueError("give the suggestion's id (pm insights plugins "
                         "lists them)")
    now = now or ps._clock()
    if dry_run:
        return _answer(conn, project, sid, action, True, repo, now, taken,
                       writer, host)
    with db.write_tx(conn):
        return _answer(conn, project, sid, action, False, repo, now, taken,
                       writer, host)


def _answer(conn, project, sid, action, dry_run, repo, now, taken, writer,
            host):
    data = ps.suggest(conn, project, now=now, all=True, repo=repo,
                      taken=taken)
    open_ = {s["id"]: s for s in data["suggestions"]}
    done = {s["id"]: s for s in data["answered"]}
    started = _sprints_started(conn, project)
    shown = ref_fence.named(sid)
    if action == "undo":
        s = done.get(sid) or (open_.get(sid) if open_.get(sid, {}).get(
            "answer") else None)
        if s is None:
            raise db.Conflict("nothing to undo: the plugin suggestion %s has "
                              "no answer" % shown)
        if not dry_run:
            _record(conn, project, s, "undo", started, answer=s["answer"])
        out = _after(conn, project, s) if not dry_run else dict(s)
        return {"suggestion": out, "made": None, "status": 200,
                "undone": s["answer"], "dry_run": dry_run}
    prev = done.get(sid)
    if prev is not None:
        a = prev["answer"]
        if action == "create" and a["answer"] == "create":
            return _again(conn, project, prev)
        raise db.Conflict(
            "the plugin suggestion %s is already answered (%s on %s): undo "
            "that first with pm insights plugins answer %s undo" % (
                shown, WORDS[a["answer"]], ps._day(a["at"]), sid))
    s = open_.get(sid)
    if s is None:
        if not data["history"]["enough"]:
            raise ValueError("%s is not suggested now: %s" % (
                shown, data["note"]))
        raise ValueError("%s is not suggested now (pm insights plugins lists "
                         "the open suggestions)" % shown)
    if action in ("later", "never"):
        if not dry_run:
            _record(conn, project, s, action, started)
        return {"suggestion": _after(conn, project, s) if not dry_run
                else s, "made": None, "status": 200, "dry_run": dry_run}
    if reused := _reuse(conn, project, s, started, dry_run):
        return reused
    if s["kind"] == "page":
        return _create_page(conn, project, s, started, dry_run, writer, host)
    return _create_task(conn, project, s, started, dry_run, now, repo, taken)


def _again(conn, project, prev):
    """A second Create: what the first one made, nothing written."""
    a = prev["answer"]
    made = None
    if a.get("task"):
        t = db.get_task(conn, project, a["task"])
        made = _made_task(t, True) if t else {
            "kind": "task", "slug": a["task"], "status": None,
            "existing": True}
    elif a.get("entry"):
        made = {"kind": "kb", "slug": a["entry"], "existing": True}
    return {"suggestion": prev, "made": made, "status": 200,
            "dry_run": False}


def _reuse(conn, project, s, started, dry_run):
    """Reuse the earlier Create after Undo, even if the offered kind changed."""
    page = s["kind"] == "page"
    can_change = s["detector"] == "problem_returns" and s["subject"].startswith("kb:")
    sid = s["id"]
    entry = _linked(conn, project, sid, "kb_add") if page or can_change else None
    if entry:
        s = dict(s, kind="page", plugin=None)
        made = {"kind": "kb", "slug": entry, "existing": True}
        fields = {"entry": entry}
    elif (not page or can_change) and (t := _linked(conn, project, sid)):
        plugin = t["slug"][7:] if t["slug"].startswith("plugin-") else None
        s = dict(s, kind="check" if page else s["kind"], plugin=plugin)
        made = _made_task(t, True)
        fields = {"task": t["slug"], "plugin": plugin}
    else:
        return None
    if not dry_run:
        _record(conn, project, s, "create", started, **fields)
    return {"suggestion": s if dry_run else _after(conn, project, s),
            "made": made, "status": 200, "dry_run": dry_run}


def _create_task(conn, project, s, started, dry_run, now, repo, taken):
    if taken is None:
        taken = ps.installed_names(repo)
    d = task_draft(conn, project, s, now, taken)
    if dry_run:
        return {"suggestion": s, "made": None, "draft": dict(
            d, kind="task"), "status": 200, "dry_run": True}
    from pmtool import text_mask
    t = db.add_task(conn, project, d["slug"], d["title"], detail=d["detail"],
                    priority=d["priority"], owner="pm", labels=d["labels"],
                    writer=text_mask.AGENT,
                    log_extra={"suggestion": s["id"]})
    _record(conn, project, s, "create", started, task=t["slug"],
            plugin=d["plugin"])
    return {"suggestion": _after(conn, project, s),
            "made": _made_task(t, False), "status": 201, "dry_run": False}


def _create_page(conn, project, s, started, dry_run, writer, host):
    from pmtool import kb, text_mask
    off = kb.off_reason(conn, project)
    if off:
        raise ValueError("the knowledge base is off (%s): turn it on to add "
                         "this step as a convention" % off)
    d = page_draft(conn, project, s)
    if dry_run:
        return {"suggestion": s, "made": None,
                "draft": dict(d, kind="kb"), "status": 200, "dry_run": True}
    w = writer or text_mask.AGENT
    prov = kb.provenance(conn, project, writer=w,
                         author="you" if w == text_mask.USER else None)
    if host:
        prov = kb.clean_provenance(conn, project, dict(prov, host=host))
    e = kb.add_entry(conn, project, d["slug"], d["title"], kind="page",
                     summary=d["summary"], body=d["body"], tags=d["tags"],
                     writer=w, prov=prov, event={"suggestion": s["id"]})
    _record(conn, project, s, "create", started, entry=e["slug"])
    return {"suggestion": _after(conn, project, s),
            "made": {"kind": "kb", "slug": e["slug"], "existing": False},
            "status": 201, "dry_run": False}


# ---------------------------------------------------------------- text

def fmt_text(out, action):
    """The CLI's text for :func:`answer`'s result (the caller is the
    user, so the project's words are shown as they are)."""
    s, made = out["suggestion"], out.get("made")
    sid = s["id"]
    if out.get("dry_run") and out.get("draft"):
        d = out["draft"]
        if d["kind"] == "task":
            return "\n".join([
                "Create would file this task (nothing written):",
                "%s  %s  [%s]  labels: %s" % (d["slug"], d["priority"],
                                              d["title"],
                                              ", ".join(d["labels"])), "",
                d["detail"]])
        return "\n".join([
            "Create would add this convention page (nothing written):",
            "%s  %s" % (d["slug"], d["title"]), "summary: " + d["summary"],
            "tags: " + ", ".join(d["tags"]), "", d["body"]])
    if out.get("dry_run"):
        return "Nothing written (--dry-run): %s on %s." % (WORDS[action],
                                                          sid)
    if action == "undo":
        was = out["undone"]
        line = "Took back %s on %s." % (WORDS[was["answer"]], sid)
        if was.get("task"):
            line += (" The task %s stays: drop it with pm task drop %s if "
                     "you don't want it." % (was["task"], was["task"]))
        if was.get("entry"):
            line += (" The page %s stays: remove it with pm kb remove %s if "
                     "you don't want it." % (was["entry"], was["entry"]))
        a = s.get("answer")
        if a:
            line += " Its answer is %s again (from %s)." % (
                WORDS[a["answer"]], ps._day(a["at"]))
        else:
            line += " It is suggested again while it still passes the rules."
        return line
    if action == "later":
        sprints, occ = _until(s)
        return ("Not now: %s is hidden until %d more sprints have started "
                "or it is counted %d times (now %d). Undo: pm insights "
                "plugins answer %s undo" % (sid, sprints, occ,
                                            s["saving"]["occurrences"], sid))
    if action == "never":
        return ("%s won't be suggested again, however often it happens. "
                "Undo: pm insights plugins answer %s undo" % (sid, sid))
    if made and made["kind"] == "kb":
        if made["existing"]:
            return "Already added as the convention page %s." % made["slug"]
        return ("Added the convention page %s: it is in every brief now."
                % made["slug"])
    if made["existing"]:
        return "Already filed as %s, %s" % (made["slug"],
                                            made["status"] or "gone")
    name = (s.get("answer") or {}).get("plugin") or s.get("plugin") or ""
    return ("Filed %s (%s) for the PM to plan: build the plugin %s. It "
            "arrives disabled: once it is merged, read .pm/plugins/%s/ and "
            "run pm plugin enable %s in a terminal here." % (
                made["slug"], made["status"], name, name, name))
