"""QA at sprint end: a per-project option and the QA task it generates.

The option lives in project-scoped prefs (no migration; see
``docs/storage.md``):

``qa.enabled``  ``true``/``false``: create a QA task at each sprint close
``qa.squad``    the QA squad's name (default ``qa``)
``qa.budget``   the cost cap in USD of each launch and resume of the QA
                squad's lead (default: none; ``pm project set --qa-budget``)

The squad's scope is the squad's own ``scope`` field. Turning QA on
(:func:`configure`, ``pm project set --qa``) creates the squad if it is
missing, or adopts an existing squad of that name; turning it off keeps the
squad and its history. Setting ``qa.enabled`` through ``PUT /api/prefs``
works too: the squad is then created at the next sprint close.

:func:`plan_after_close` (called by ``pm sprint close``) adds the task
``qa-<sprint-slug>`` for the QA squad in the next planned sprint (creating
one if there is none), with a generated brief. It is idempotent and skips a
sprint that delivered nothing but QA tasks. Its brief lists the suites to
run, those not run and why (:mod:`pmtool.qa_suites`). :func:`plan_full`
(``pm qa plan --full``, a project's release step) adds the full
regression task ``qa-full-<sprint-slug>``; a sprint close never does.
Standard library only.
"""

import os
import re
import shlex

from pmtool import db, prefs, ref_fence, sprint_text, squads
from pmtool.sprint_label import sprint_label

DEFAULT_SQUAD = "qa"
DEFAULT_SCOPE = ["tests/qa/**", "docs/qa/**", "scripts/qa/**"]
DEFAULT_GOAL = ("QA at every sprint end: verify each delivered task's done "
                "definition on the base branch, use the product as a user "
                "would, re-run earlier QA scripts, file bugs as "
                "supervisor-level tasks labelled qa + bug, and write a "
                "report. Never edits product code.")
CHECKLIST_PATH = "docs/qa/checklist.md"
TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "templates", "qa_checklist.md")
KEY_ENABLED = "qa.enabled"
KEY_SQUAD = "qa.squad"
KEY_BUDGET = "qa.budget"
# The QA squad's squad type (pmtool/templates/squads/qa.md).
TYPE = "qa"
LABEL = "qa"
# Caps that keep a generated brief well under the 16 KiB body limit.
_MAX_DONE_DEF = 600
_MAX_BRIEF = 12000

_SHA_IN_NOTES = re.compile(r"Merged into \S+ \(([0-9a-f]{7,40})\)")
_DONE_DEF = re.compile(r"\b(done (?:when|definition)\b|done:)", re.I)


def checklist_template():
    """The built-in generic checklist (Markdown)."""
    with open(TEMPLATE, encoding="utf-8") as f:
        return f.read()


def report_path(sprint_name):
    """Repo-relative path of a sprint's QA report."""
    return "docs/qa/%s.md" % db.slugify(sprint_name)


def task_slug(sprint_name):
    return "qa-" + db.slugify(sprint_name)


def full_slug(sprint_name):
    """The full regression task's slug for a release cut at
    ``sprint_name``'s close."""
    return "qa-full-" + db.slugify(sprint_name)


def full_report_path(sprint_name):
    return "docs/qa/%s-full.md" % db.slugify(sprint_name)


def names_of(conn, project, sprint_name):
    """``sprint_name`` and the names the sprint had before, newest first
    (``pm sprint rename``: the QA task keeps the slug and the report the
    path made from the name it had then)."""
    from pmtool import sprint_rename
    return [sprint_name] + sprint_rename.earlier_names(conn, project,
                                                       sprint_name)


def existing_slug(conn, project, sprint_name, full=False):
    """The slug of the sprint's QA task (``full``: its full regression
    task) under its name or one it had before, or None."""
    make = full_slug if full else task_slug
    for n in names_of(conn, project, sprint_name):
        if db.get_task(conn, project, make(n)) is not None:
            return make(n)
    return None


# ---------------------------------------------------------------- setting

def settings(conn, project):
    """``{enabled, squad, scope, squad_exists}`` for ``project``. ``scope``
    is the squad's scope, or the default one while the squad is missing."""
    exists = db.get_project(conn, project) is not None
    p = prefs.get_prefs(conn, project) if exists else {}
    name = db.slugify(str(p.get(KEY_SQUAD) or "")) or DEFAULT_SQUAD
    sq = squads.get_squad(conn, project, name) if exists else None
    return {"enabled": p.get(KEY_ENABLED) is True,
            "squad": name,
            "scope": list(sq["scope"]) if sq else list(DEFAULT_SCOPE),
            "squad_exists": sq is not None}


# ---------------------------------------------------------------- cap

def budget(conn, project):
    """The project's QA cap in USD (``qa.budget``), or None: no cap."""
    if db.get_project(conn, project) is None:
        return None
    v = prefs.get_pref(conn, KEY_BUDGET, project)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
        return None
    return float(v)


def set_budget(conn, project, usd, flag=True):
    """``pm project set --qa-budget USD`` (None clears it). Returns the
    cap now stored, or None. Callers check who writes first
    (:func:`cap_refusal`; the board's route is the user's write).
    ``flag`` False: the error speaks of the board's field, not the
    flag."""
    if usd is None:
        prefs.unset_pref(conn, "project", KEY_BUDGET, project)
        return None
    try:
        usd = float(usd)
    except (TypeError, ValueError, OverflowError):
        usd = float("nan")
    if not usd > 0 or usd != usd or usd == float("inf"):
        raise ValueError("--qa-budget must be a positive amount in USD, or "
                         "- to clear it" if flag else
                         "The QA budget must be an amount in USD above 0; "
                         "leave it empty for no cap")
    prefs.set_pref(conn, "project", KEY_BUDGET, usd, project)
    return budget(conn, project)


# Who changes the cap: the user only, up or down (one rule). The cap
# limits what each run of the QA lead may spend, so no agent changes it,
# the PM and the QA lead included. ``pm project set --qa-budget`` checks
# :func:`cap_refusal` (an agent marker, or no terminal: exactly as ``pm
# squad grant`` does, pmtool.plugin_trust.trust_problem); ``pm prefs
# set|unset`` and ``PUT /api/prefs`` never write ``qa.budget``, at either
# scope (:data:`CAP_PREFS_REFUSAL`, from ``prefs.check_writable``); the
# board's Settings field writes through ``PUT
# /api/projects/<name>/qa-budget``, for clients on this computer only.
CAP_HOW = ("`pm project set --qa-budget USD` (- clears it) in a terminal, "
           "or on the board (Settings > Project > QA budget)")
CAP_REFUSAL = ("The QA cap (qa.budget) is the user's to change, up or down: "
               "it limits what each run of the QA lead may spend, so no "
               "agent changes it, the PM and the QA lead included (%s). Ask "
               "the user to set it with " + CAP_HOW)
CAP_PREFS_REFUSAL = ("%s is the QA cap, the user's to change, up or down: "
                     "it is set only with " + CAP_HOW + ", by the user; no "
                     "agent changes it, the PM and the QA lead included")


def cap_refusal():
    """Why this process may not change the QA cap (an agent runs it, or
    it has no terminal), or None: the user at a terminal (or a test with
    a temp database and ``PM_PLUGIN_TRUST=1``)."""
    from pmtool import plugin_trust
    why = plugin_trust.trust_problem()
    return CAP_REFUSAL % why if why else None


def budget_payload(conn, project):
    """``GET /api/projects/<name>/qa-budget``: ``{usd}`` (null: no cap)."""
    return {"usd": budget(conn, project)}


def is_qa_squad(conn, project, squad_name):
    """True for a squad the QA cap holds: the project's QA squad
    (``qa.squad``, default ``qa``, whether QA is on or off) and any squad
    whose stored type is ``qa`` (``pm squad type NAME qa``)."""
    if squad_name == settings(conn, project)["squad"]:
        return True
    from pmtool import squad_type_use
    return squad_type_use.stored(conn, project)[0].get(squad_name) == TYPE


def lead_budget(conn, project, squad_name):
    """The project's QA cap when squad ``squad_name`` is a QA squad
    (:func:`is_qa_squad`), else None (other squads are never capped by
    it). Every launch, resume and wake of a QA squad's lead with no
    budget flag runs at it; a flag past it is :func:`launch_gate`'s."""
    cap = budget(conn, project)
    if cap is None or not is_qa_squad(conn, project, squad_name):
        return None
    return cap


# A launch, resume or wake of a QA squad's lead never goes past the cap
# unless the user, at a terminal, asks for it: the same reader check as
# ``pm project set --qa-budget`` (:func:`cap_refusal`). An agent (the PM
# and the QA lead included) may pass ``--budget`` at or below the cap;
# ``--budget`` above it, ``--no-budget`` or ``--budget 0`` is refused
# before anything is claimed, logged or started. The board's Start and
# Resume and a wake pass no flag, so they run at the cap.
GATE_HEAD = "squad %s wasn't %s: %s. "
GATE_AGENT = ("The QA cap is the user's: it limits what each run of the QA "
              "lead may spend, so no agent runs the lead past it, the PM and "
              "the QA lead included (%s). Pass --budget %s or less, or no "
              "budget flag to run at the cap; if the work needs more, ask "
              "the user to raise the cap.")
GATE_USER = ("Only you, at a terminal, may run the QA lead past its cap, "
             "for one run (%s). Run it yourself in a terminal to override "
             "the cap for that run, or raise the cap on the board (Settings "
             "> Project > QA budget) or with `pm project set --qa-budget "
             "USD` in a terminal.")
GATE_NOTE = ("you overrode the QA cap of %s for this run only, at a "
             "terminal; the cap itself is unchanged")


def _past_cap(cap, usd, no_budget):
    """What a budget flag asks for, in words, when it is past ``cap``;
    else None."""
    limit = "the project's QA cap of %s a run" % budget_text(cap)
    if no_budget:
        return "--no-budget would run the lead with no cost cap, past " + limit
    if usd is None or usd < 0:  # no flag; a negative one is refused later
        return None
    if usd == 0:
        return "--budget 0 would run the lead with no cost cap, past " + limit
    if usd > cap:
        return "--budget %s is above %s" % (budget_text(usd).lstrip("$"),
                                            limit)
    return None


def launch_gate(conn, project, squad_name, usd=None, no_budget=False,
                verb="launched"):
    """The QA cap's check for one launch or resume of squad
    ``squad_name``'s lead with budget flags ``usd`` (``--budget``) and
    ``no_budget``: None when the cap doesn't hold here (no cap stored, not
    a QA squad, or a flag at or below it); the note for the run's output
    when the user, at a terminal, goes past it; else
    :class:`pmtool.cli.PMError` with the refusal (``verb``: ``launched``
    or ``resumed``), worded for its reader (:func:`pmtool.ref_fence.for_user`): an agent's names no
    command that goes past the cap."""
    cap = lead_budget(conn, project, squad_name)
    if cap is None:
        return None
    past = _past_cap(cap, usd, no_budget)
    if past is None:
        return None
    from pmtool import plugin_trust, ref_fence
    why = plugin_trust.trust_problem()
    if why is None:
        return GATE_NOTE % budget_text(cap)
    from pmtool import cli
    head = GATE_HEAD % (squad_name, verb, past)
    if ref_fence.for_user():
        raise cli.PMError(head + GATE_USER % why)
    raise cli.PMError(head + GATE_AGENT % (why,
                                           budget_text(cap).lstrip("$")))


def budget_text(usd):
    if usd is None:
        return "none"
    return "$" + ("%.4f" % usd).rstrip("0").rstrip(".")


def fmt_budget(usd):
    return "qa budget: %s" % (
        "%s per run of the QA lead" % budget_text(usd) if usd is not None
        else "none (pm project set --qa-budget USD)")


def cap_line(usd):
    """The brief's sentence on the cap, or None when there is none."""
    if usd is None:
        return None
    return ("Cost cap: %s per run of your lead (the project's QA budget). "
            "When it is near, start no new suite: write the report with "
            "what ran and what did not, and finish, rather than be cut off "
            "mid-test." % budget_text(usd))


def ensure_squad(conn, project, name, scope=None):
    """The QA squad ``name``, created (default goal; ``scope`` or the
    default scope) if missing; an existing one is adopted, and its scope
    replaced only when ``scope`` is given. Either way it is of the
    built-in squad type ``qa`` unless it already names a type
    (pmtool/squad_type_use.py). Returns ``(squad, created)``."""
    sq = squads.get_squad(conn, project, name)
    created = sq is None
    if created:
        sq = squads.add_squad(conn, project, name, goal=DEFAULT_GOAL,
                              scope=list(scope or DEFAULT_SCOPE))
    else:
        squads.refuse_if_archived(sq)  # QA needs its squad: restore it
        if scope is not None and list(sq["scope"]) != list(scope):
            sq = squads.update_squad(conn, project, sq["name"],
                                     scope=list(scope))
    from pmtool import squad_type_use
    if sq["name"] not in squad_type_use.stored(conn, project)[0]:
        squad_type_use.set_type(conn, project, sq["name"], TYPE)
    return sq, created


def configure(conn, project, enabled=None, squad=None, scope=None):
    """Apply ``pm project set --qa/--no-qa --qa-squad --qa-scope``.

    ``enabled`` None leaves the switch as it is. ``squad`` names the QA
    squad (adopted if it exists, else created when QA is on). ``scope``
    replaces the squad's globs; it needs QA on or the squad to exist.
    Returns :func:`settings` plus ``created_squad`` (bool)."""
    if scope is not None:
        scope = squads._check_scope(list(scope))
        if not scope:
            raise ValueError("--qa-scope needs at least one glob")
    if squad is not None:
        squad = squads._clean_name(squad)
    cur = settings(conn, project)
    name = squad or cur["squad"]
    on = cur["enabled"] if enabled is None else bool(enabled)
    created = False
    if on:
        _, created = ensure_squad(conn, project, name, scope)
    elif scope is not None:
        if squads.get_squad(conn, project, name) is None:
            raise ValueError("no squad %r to set the QA scope on; turn QA "
                             "on with --qa" % name)
        ensure_squad(conn, project, name, scope)
    if squad is not None:
        prefs.set_pref(conn, "project", KEY_SQUAD, name, project)
    if enabled is not None:
        prefs.set_pref(conn, "project", KEY_ENABLED, bool(enabled), project)
    out = settings(conn, project)
    out["created_squad"] = created
    return out


def is_qa_task(task, squad_name):
    """True for a QA run task (in the QA squad, or labelled ``qa`` without
    ``bug``); bug fixes QA filed are product work, not QA tasks."""
    labels = task.get("labels") or []
    if task.get("squad") and task["squad"] == squad_name:
        return True
    return LABEL in labels and "bug" not in labels


# ---------------------------------------------------------------- brief

def merge_sha(conn, project, task):
    """The sha of the task's latest merge (``merge`` events, else its
    notes' ``Merged into X (sha)``), or None."""
    row = conn.execute(
        "SELECT data FROM events WHERE project = ? AND task_id = ? AND"
        " kind = 'merge' ORDER BY id DESC LIMIT 1",
        (project, task["id"])).fetchone()
    if row is not None:
        sha = (db._event_data(row["data"]) or {}).get("merge_sha")
        if sha:
            return sha
    m = _SHA_IN_NOTES.search(task.get("notes") or "")
    return m.group(1) if m else None


def done_definition(detail, cap=_MAX_DONE_DEF):
    """The done definition in a task's detail: from "Done when" (or "Done
    definition", "Done:") on, else the whole detail; shortened to ``cap``
    characters (None: in full, as ``pm qa delivered`` prints it)."""
    text = " ".join((detail or "").split())
    m = _DONE_DEF.search(text)
    if m:
        text = text[m.start():]
    if cap is not None and len(text) > cap:
        text = text[:cap - 3].rstrip() + "..."
    return text or "(no done definition in the task's detail)"


def delivered_tasks(conn, project, sprint, squad_name, cap=_MAX_DONE_DEF):
    """What closed ``sprint`` (a sprint dict) delivered for QA to test:
    ``[{slug, title, done_definition, merge_sha}]`` in the retro's order,
    without QA tasks (of squad ``squad_name``) and done duplicates.
    ``cap``: :func:`done_definition`'s."""
    out = []
    for t_slug in (sprint.get("retro") or {}).get("done") or []:
        t = db.get_task(conn, project, t_slug)
        # A done duplicate isn't delivered work (retros before v8 listed
        # them); a reopened one is in scope again (db.done_duplicate).
        if t is None or is_qa_task(t, squad_name) or db.done_duplicate(t):
            continue
        out.append({"slug": t["slug"], "title": t["title"],
                    "done_definition": done_definition(t["detail"], cap),
                    "merge_sha": merge_sha(conn, project, t)})
    return out


# Said instead of a command line for a sprint pm can't name in one.
NO_DELIVERED_CMD = ("pm qa delivered with no name while it is the last "
                    "sprint closed")


def delivered_cmd_text(name):
    """``pm qa delivered NAME``, ready to paste (:func:`plan_cmd_text`'s
    rule for a name that can't be in a command line)."""
    if sprint_text.one_line(name) != name:
        return NO_DELIVERED_CMD
    return "pm qa delivered %s" % shlex.quote(name)


# How QA judges a secret the masker kept (docs/masking-contract.md, "How
# the contract changes"): two sentences of every sprint's brief.
MASKING_CONTRACT = "docs/masking-contract.md"
MASKING_LABEL = "masking-contract"
MASKING_RULE = (
    "Secrets: a secret the masker kept that is inside %s's promises is a "
    "bug, at the priority its promise states. Outside them, file a "
    "proposal to change the contract instead (a supervisor-level task "
    "labelled %s, with the sample, the form generalised and its measured "
    "cost, as that file says), not a P0 bug." % (MASKING_CONTRACT,
                                                MASKING_LABEL))


def _tail(squad_name, report):
    """The lines every QA brief ends its instructions with: bugs, the
    project's rule for secrets, the report."""
    return ["Bugs: one supervisor-level task each (no --squad), labels qa "
            "+ bug, with steps to reproduce, expected, actual and a "
            "screenshot or log path; P0 if it breaks a done definition.",
            MASKING_RULE,
            "Report: %s (pass/fail table, base sha tested, bugs filed, and "
            "a \"Not run, and why\" section). Regression scripts for what "
            "you verified go in the scope of squad %s." % (report, squad_name),
            "QA never edits product code, the real DB or a live server."]


def _capped(text):
    if len(text) > _MAX_BRIEF:
        text = text[:_MAX_BRIEF - 40].rstrip() + "\n... (brief shortened)"
    return text


def build_brief(sprint, delivered, carried, squad_name, base, suites=None,
                cap=None):
    """The QA task's detail. ``delivered``: dicts with ``slug``, ``title``,
    ``done_definition``, ``merge_sha``; ``carried``: slugs; ``suites``:
    the lines on what to run and not (:func:`pmtool.qa_suites.for_brief`);
    ``cap``: the project's QA cap in USD, or None."""
    name = sprint["name"]
    lines = [
        "QA of %s%s." % (name, (": " + sprint["goal"])
                                if sprint.get("goal") else ""),
        "",
        "First, on your own branch: if %s is missing, create it from the "
        "output of `pm qa checklist` (the generic template; add this "
        "project's own steps). Then run that checklist against %s for the "
        "tasks below." % (CHECKLIST_PATH, base),
        "",
        "Delivered (%d):" % len(delivered),
    ]
    rest = ["", "Carried over (not to test yet): %s"
            % (", ".join(carried) or "none"), ""]
    if suites:
        rest += list(suites) + [
            "New tests: for each delivered task, tests of its done "
            "definition in the squad's scope. This is a targeted run: a "
            "full regression is its own task (`pm qa plan --full`).", ""]
    if cap_line(cap):
        rest += [cap_line(cap), ""]
    rest += _tail(squad_name, report_path(name))
    rest += ["",
             "Done when: every delivered task above has a pass/fail row in "
             "%s, every suite not run is listed there with why, every "
             "failure has a qa + bug task, and the report is committed on "
             "your branch." % report_path(name)]
    return _capped("\n".join(lines + _delivered_lines(
        name, delivered, len("\n".join(lines + rest)) + 1) + rest))


def _delivered_lines(sprint_name, delivered, used):
    """The brief's list of delivered tasks. Every task gets its line
    (slug, title, merge sha) whatever the size; done definitions go in, in
    order, while the brief stays within ``_MAX_BRIEF`` (``used``: the
    characters of the rest of it), and those that don't fit are marked
    as left out, with the command that prints every one in full."""
    if not delivered:
        return []
    cmd = delivered_cmd_text(sprint_name)
    full = "Every done definition in full: `%s`." % cmd
    entries = ["- %s: %s (merged %s)" % (d["slug"], d["title"],
                                         (d["merge_sha"] or "?")[:12])
               for d in delivered]
    defs = ["  done definition: %s" % d["done_definition"]
            for d in delivered]
    missing = "  done definition: left out here"
    note = ("Done definitions left out for %d of %d tasks (marked \"left "
            "out here\"): `%s` prints every one.")
    # What is always there: every task's line, a "left out" line in place
    # of each definition, the note and the command; then each definition
    # that fits replaces its "left out" line, in order.
    room = _MAX_BRIEF - 40 - used - len(full) - 1 - len(
        note % (len(delivered), len(delivered), cmd)) - 1 - sum(
        len(e) + len(missing) + 2 for e in entries)
    shown = 0
    for dl in defs:
        extra = len(dl) - len(missing)
        if extra > room:
            break
        room -= extra
        shown += 1
    out = []
    if shown < len(delivered):
        out.append(note % (len(delivered) - shown, len(delivered), cmd))
    for i, e in enumerate(entries):
        out += [e, defs[i] if i < shown else missing]
    out.append(full)
    return out


def build_full_brief(sprint, squad_name, base, suites, cap=None):
    """The full regression task's detail (:func:`plan_full`)."""
    name = sprint["name"]
    lines = ["Full QA regression for the release cut at %s's close: every "
             "suite, not only those a sprint's changes touch. Run against "
             "%s, with the project's test_cmd and %s's steps."
             % (name, base, CHECKLIST_PATH), ""]
    lines += list(suites) + [""]
    if cap_line(cap):
        lines += [cap_line(cap), ""]
    lines += _tail(squad_name, full_report_path(name))
    lines += ["",
              "Done when: every suite has a pass, fail or not-run row (with "
              "why) in %s, every failure has a qa + bug task, and the "
              "report is committed on your branch." % full_report_path(name)]
    return _capped("\n".join(lines))


def kb_section(conn, project, sprint, delivered, detail, task=None):
    """``detail`` with the knowledge base's brief for the delivered tasks
    appended (matched on their links, labels, titles and done definitions;
    at most ``kb_brief.CAPS["qa"]`` characters), or as it is when the
    knowledge base is off or empty. It is frozen into the QA task's detail,
    so its heading says it is a snapshot (today's date, ``sprint``'s name)
    and points QA (``task``: the QA task's slug) at ``pm kb brief`` for the
    current state. Before it, the claimed outcomes of the delivered tasks
    for QA to confirm or refute (``kb_brief.claims_section``)."""
    from pmtool import kb_brief
    labels = []
    for d in delivered:
        t = db.get_task(conn, project, d["slug"]) or {}
        labels += t.get("labels") or []
    kctx = kb_brief.context(
        tasks=[d["slug"] for d in delivered], labels=labels,
        text="\n".join("%s\n%s" % (d["title"], d["done_definition"])
                       for d in delivered))
    head = "%s: a snapshot from %s, when %s closed" % (
        kb_brief.HEADING, db.now()[:10],
        (sprint or {}).get("name") or "the sprint")
    note = ("This section was copied into the task when it was created and "
            "doesn't change. For the knowledge base as it is now, run `pm kb "
            "brief --task %s --for qa`." % (task or "SLUG"))
    extra = len(head) - len(kb_brief.HEADING) + len(note) + 2
    knowledge = kb_brief.for_prompt(conn, project, "qa", ctx=kctx,
                                    max_chars=kb_brief.CAPS["qa"] - extra)
    if knowledge:
        knowledge = knowledge.replace(kb_brief.HEADING,
                                      head + "\n\n" + note, 1)
    # The claimed outcomes of the delivered tasks, for QA to confirm or
    # refute (pm kb confirm): outside the brief's fence, identifiers only.
    claims = kb_brief.claims_section(conn, project,
                                     [d["slug"] for d in delivered])
    if claims and kb_brief.CLAIMS_HEADING not in detail:
        detail = detail.rstrip("\n") + "\n\n" + claims
    return kb_brief.inject(detail, knowledge)


# ---------------------------------------------------------------- close

def _next_sprint_name(conn, project, closed_name):
    """A free name for a new sprint after ``closed_name``: the trailing
    number incremented ("Sprint 3" -> "Sprint 4"), else "<name> next"."""
    taken = {db.slugify(s["name"]) for s in db.list_sprints(conn, project)}
    m = re.match(r"^(.*?)(\d+)$", closed_name)
    if m:
        stem, n = m.group(1), int(m.group(2)) + 1
        cands = ("%s%d" % (stem, n + i) for i in range(1000))
    else:
        cands = (closed_name + " next" + ("" if i == 0 else " %d" % (i + 1))
                 for i in range(1000))
    for c in cands:
        if db.slugify(c) not in taken and len(c) <= 64:
            return c
    raise ValueError("no free sprint name after %s"
                     % sprint_text.named(closed_name))


def launch_cmd(sq, slug, sprint_name):
    """The command line that starts the QA squad's lead on ``slug``.

    A resume's ``--message`` is prose for the lead (the task's slug is
    what it acts on), so a stored name holding a line break, a control
    character or a bidi control is shown there on one line without them
    (:func:`pmtool.sprint_label.sprint_label`), and the whole message is
    one single-quoted word (:func:`shlex.quote`): pasted, the line runs
    exactly ``pm squad resume`` with that message, whatever quotes,
    ``$()`` or backticks the name holds
    (sprint-names-in-error-text-and-qa-plan)."""
    if sq.get("lead_session"):
        msg = "%s closed: run %s" % (sprint_label(sprint_name), slug)
        return "pm squad resume %s --message %s" % (sq["name"],
                                                     shlex.quote(msg))
    return "pm squad launch %s" % sq["name"]


# Said instead of a command line for a sprint pm can't name in one.
NO_PLAN_CMD = ("pm qa plan with no name while it is the last sprint closed "
               "(its stored name holds a line break, a control character or "
               "a bidi control, so pm prints no command line with it)")


def plan_cmd_text(name):
    """``pm qa plan NAME``, ready to paste, for closed sprint ``name``;
    :data:`NO_PLAN_CMD` when the stored name can't be in a command line:
    ``pm qa plan`` puts what is typed on one line before it looks the
    name up, so a line break can't be typed back, and a control
    character or bidi control would show the user something other than
    what runs."""
    if sprint_text.one_line(name) != name:
        return NO_PLAN_CMD
    return "pm qa plan %s" % shlex.quote(name)


def plan_after_close(conn, project, sprint_name, base=None, repo=None):
    """The QA task for closed sprint ``sprint_name``, if QA is on.

    ``repo``: the checkout to read the suite table and the merges' changed
    paths from (None: the brief says there is no table).

    Returns None when QA is off, else ``{task, squad, sprint, launch_cmd,
    created, created_sprint, created_squad, delivered, reason}``: ``task``
    is the QA task's slug (None when the sprint delivered nothing but QA
    tasks: ``reason`` says so), ``sprint`` where it is, ``created`` False
    when it already existed (closing again, or ``pm qa plan``: the
    existing task's detail is left as it is). ``delivered_cmd``, when
    there is a QA task: ``pm qa delivered NAME``, which prints every
    delivered task with its done definition in full."""
    cfg = settings(conn, project)
    if not cfg["enabled"]:
        return None
    s = db.get_sprint(conn, project, sprint_name)
    if s is None:
        raise KeyError("no sprint %s in project %r"
                       % (sprint_text.named(sprint_name), project))
    if s["status"] != "closed":
        raise ValueError("sprint %s is not closed" % sprint_text.named(s["name"]))
    held = squads.get_squad(conn, project, cfg["squad"])
    if held is not None and held["archived"]:
        # QA was turned on through the prefs after the squad was archived:
        # the close stands, the QA task waits for a restore.
        return {"task": None, "squad": held["name"], "sprint": None,
                "launch_cmd": None, "created": False, "created_sprint": None,
                "created_squad": False, "delivered": [],
                "reason": "%s, then %s" % (
                    squads.archived_text(held["name"]),
                    plan_cmd_text(s["name"]))}
    sq, created_squad = ensure_squad(conn, project, cfg["squad"])
    slug = existing_slug(conn, project, s["name"]) or task_slug(s["name"])
    out = {"task": None, "squad": sq["name"], "sprint": None,
           "launch_cmd": None, "created": False, "created_sprint": None,
           "created_squad": created_squad, "delivered": [], "reason": None}
    existing = db.get_task(conn, project, slug)
    if existing is not None:
        out.update(task=slug, sprint=existing["sprint"],
                   squad=existing["squad"] or sq["name"],
                   launch_cmd=launch_cmd(sq, slug, s["name"]),
                   delivered_cmd=delivered_cmd_text(s["name"]),
                   reason="QA task %s already exists" % slug)
        return out
    delivered = delivered_tasks(conn, project, s, sq["name"])
    out["delivered"] = [d["slug"] for d in delivered]
    if not delivered:
        out["reason"] = ("%s delivered nothing to test (QA tasks "
                         "don't count): no QA task"
                         % sprint_label(s["name"], lower=True))
        return out
    # The next sprint to run (the roadmap's order), not the next number.
    nxt = db.next_planned_sprint(conn, project, exclude=s["name"])
    if nxt is None:
        nxt = db.add_sprint(conn, project,
                            _next_sprint_name(conn, project, s["name"]),
                            goal="QA of %s, then the next increment"
                            % s["name"])
        out["created_sprint"] = nxt["name"]
    base = base or (db.get_project(conn, project) or {}).get("base") \
        or "the base branch"
    from pmtool import qa_suites
    suites, out["suites"] = qa_suites.for_brief(
        conn, project, repo, sq["scope"], delivered, sq["max_workers"])
    detail = build_brief(s, delivered,
                         (s.get("retro") or {}).get("carried") or [],
                         sq["name"], base, suites=suites,
                         cap=budget(conn, project))
    detail = kb_section(conn, project, s, delivered, detail, task=slug)
    db.add_task(conn, project, slug, "QA of %s" % s["name"], detail=detail,
                priority="P1", sprint=nxt["name"], squad=sq["name"],
                labels=[LABEL])
    out.update(task=slug, sprint=nxt["name"], created=True,
               launch_cmd=launch_cmd(sq, slug, s["name"]),
               delivered_cmd=delivered_cmd_text(s["name"]))
    return out


def plan_full(conn, project, sprint_name, base=None, repo=None):
    """``pm qa plan --full``: the full regression task ``qa-full-<sprint>``
    for the release cut at closed sprint ``sprint_name``, in the next
    planned sprint, if QA is on (None when off). Never added by a sprint
    close: a project's release step asks for it. Idempotent; the result
    has :func:`plan_after_close`'s keys and ``full`` True."""
    cfg = settings(conn, project)
    if not cfg["enabled"]:
        return None
    s = db.get_sprint(conn, project, sprint_name)
    if s is None:
        raise KeyError("no sprint %s in project %r"
                       % (sprint_text.named(sprint_name), project))
    if s["status"] != "closed":
        raise ValueError("sprint %s is not closed" % sprint_text.named(s["name"]))
    sq, created_squad = ensure_squad(conn, project, cfg["squad"])
    slug = existing_slug(conn, project, s["name"], full=True) or \
        full_slug(s["name"])
    out = {"task": slug, "squad": sq["name"], "sprint": None,
           "launch_cmd": None, "created": False, "created_sprint": None,
           "created_squad": created_squad, "delivered": [], "reason": None,
           "full": True}
    existing = db.get_task(conn, project, slug)
    if existing is not None:
        out.update(sprint=existing["sprint"],
                   squad=existing["squad"] or sq["name"],
                   launch_cmd=launch_cmd(sq, slug, s["name"]),
                   reason="QA task %s already exists" % slug)
        return out
    nxt = db.next_planned_sprint(conn, project, exclude=s["name"])
    if nxt is None:
        nxt = db.add_sprint(conn, project,
                            _next_sprint_name(conn, project, s["name"]),
                            goal="QA of %s, then the next increment"
                            % s["name"])
        out["created_sprint"] = nxt["name"]
    base = base or (db.get_project(conn, project) or {}).get("base") \
        or "the base branch"
    from pmtool import qa_suites
    suites, out["suites"] = qa_suites.for_brief(
        conn, project, repo, sq["scope"], [], sq["max_workers"], full=True)
    detail = build_full_brief(s, sq["name"], base, suites,
                              cap=budget(conn, project))
    db.add_task(conn, project, slug, "Full QA regression after %s"
                % s["name"], detail=detail, priority="P1",
                sprint=nxt["name"], squad=sq["name"], labels=[LABEL])
    out.update(sprint=nxt["name"], created=True,
               launch_cmd=launch_cmd(sq, slug, s["name"]))
    return out


def fmt_plan(q):
    """Text lines for :func:`plan_after_close`'s result."""
    if q is None:
        return []
    lines = []
    if q["created_squad"]:
        lines.append("qa: created squad %s" % q["squad"])
    if q["task"] is None:
        lines.append("qa: " + q["reason"])
        return lines
    if q["created_sprint"]:
        lines.append("qa: no planned sprint after this one: added planned "
                     "%s" % sprint_label(ref_fence.name(q["created_sprint"]),
                                         lower=True))
    if q["created"]:
        lines.append("qa: added %s for squad %s in %s"
                     % (q["task"], q["squad"],
                        sprint_text.named(q["sprint"], quoted=False)))
    else:
        lines.append("qa: %s already exists (in %s)"
                     % (q["task"], sprint_text.named(q["sprint"], quoted=False)
                        or "no sprint"))
    lines += fmt_suites(q)
    if q.get("delivered_cmd"):
        lines.append("qa: every delivered task with its done definition: "
                     "%s" % q["delivered_cmd"])
    lines.append("qa: start it with: %s" % q["launch_cmd"])
    return lines


def fmt_suites(q):
    """A line on the suites a QA task's brief runs and leaves out."""
    su = (q or {}).get("suites")
    if not su:
        return []
    if su["table"] is None:
        return ["qa: no suite table (looked for %s): new tests only"
                % (", ".join(su["looked"]) or "nothing")]
    def names(xs):
        return ", ".join(ref_fence.name(x) for x in xs) or "none"
    return ["qa: suites to run: %s; not run: %s" % (names(su["run"]),
                                                    names(su["not_run"]))]


def fmt_settings(cfg):
    if not cfg["enabled"]:
        return "qa: off (squad %s%s)" % (
            cfg["squad"], "" if cfg["squad_exists"] else ", not created")
    return "qa: on (squad %s: %s)" % (cfg["squad"], ", ".join(cfg["scope"]))
