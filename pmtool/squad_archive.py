"""Archiving a squad: it leaves the lists, its history stays.

``pm squad archive NAME [--yes]`` / ``pm squad restore NAME`` and the
board's archive and restore routes
(``pmtool/routes/squad_archive.py``). Contract: README_AGENTS.md,
"Archiving a squad".

Storage: no migration. A squad is archived when its latest
``squad_archive`` / ``squad_restore`` event is an archive
(:data:`pmtool.squads._SELECT`); the row, its tasks, runs, logs,
transcripts and message thread are untouched, so nothing is deleted and a
restore is one more event.

While archived, a squad is left out of ``pm squad list``, ``pm squad ps``,
``pm status --squads`` and the board's squads route (each says how many it left
out; ``--archived`` / ``?archived=1`` shows them, marked), owns no paths
(``pm squad which``, the review's scope check), takes no new task, and is
never launched, resumed or woken; its thread takes no new message.
``pm squad show``, ``pm squad thread``, ``pm squad logs`` and the task,
run and transcript commands read it as before.

Who: you and the PM (``squad_messages.caller``); a squad lead may not
archive or restore any squad, a worker or other agent never.

The guard (:func:`open_items`) lists what is still open: a running lead,
tasks in progress or in review, commits on ``squad/NAME`` that the base
lacks, the lead's messages the caller hasn't read, and the lead's question
round waiting on the user. Any of them refuses the archive unless
confirmed (``--yes``, ``{"confirm": true}``): the lead is then stopped
first (as ``pm squad stop``), and the rest is recorded on the event. The
project's QA squad is never archived while QA is on, confirmed or not.
Standard library only.
"""

import argparse
import fnmatch
import types

from pmtool import db, squads

ARCHIVE_KIND = squads.ARCHIVE_KIND
RESTORE_KIND = squads.RESTORE_KIND
RIGHTS = ("you", "pm")
OPEN_STATUSES = ("in_progress", "review")


class Refused(ValueError):
    """The archive or restore was refused (exit 2; 403 for rights, 409
    otherwise on the board). ``reason``: ``rights``, ``qa``,
    ``archived``, ``not_archived``, ``open``, ``scope``; ``data``: the
    details (``open`` items, ``conflicts``)."""

    def __init__(self, message, reason, **data):
        super().__init__(message)
        self.reason = reason
        self.data = data


# ---------------------------------------------------------------- counts

def count_info(hidden, shown):
    """The ``archived`` key of a list's JSON: ``{count, shown}`` (how many
    squads are archived; whether the list includes them)."""
    return {"count": hidden, "shown": bool(shown)}


def with_count(text, hidden, shown):
    """``text`` plus the line that says archived squads were left out."""
    if not hidden or shown:
        return text
    line = "(%d archived squad%s not shown: --archived lists %s)" % (
        hidden, "" if hidden == 1 else "s", "it" if hidden == 1 else "them")
    return text + "\n" + line if text != "no squads" else \
        "no squads " + line


# ---------------------------------------------------------------- who

def check_rights(conn, project, action, caller=None):
    """The caller's role (``you`` or ``pm``), or :class:`Refused`.
    ``caller``: a :func:`pmtool.squad_messages.caller` dict (default: this
    process)."""
    from pmtool import squad_messages as sm
    c = caller or sm.caller(conn, project)
    if c["as"] in RIGHTS:
        return c["as"]
    command = "pm squad %s" % action
    if c["as"] == sm.LEAD:
        why = ("a squad lead doesn't %s squads, its own or another; ask the "
               "PM in your thread (pm squad say %s ...)"
               % (action, c.get("squad") or "NAME"))
    else:
        why = "only you or the PM may %s a squad" % action
    raise Refused("`%s` is for you or the PM, and this is %s: %s"
                  % (command, c["who"], why), "rights")


# ---------------------------------------------------------------- guard

def _branch_item(conn, project, name, repo):
    """The unmerged-work item for ``squad/NAME``, or None."""
    from pmtool import gitops
    branch = "squad/" + name
    if repo is False:  # the project's folder has no repository: no branch
        return None
    if not repo:
        return {"kind": "branch_unchecked", "branch": branch,
                "text": "%s couldn't be checked against the base: pm "
                        "knows no checkout of the project" % branch}
    try:
        root = gitops.main_worktree(repo)
        if not gitops.branch_exists(root, branch):
            return None
        proj = db.get_project(conn, project) or {}
        base = proj.get("base") or gitops.default_branch(root)
        ahead = gitops.branch_commits(root, base, branch)
    except Exception as e:  # noqa: BLE001 - said as an open item
        return {"kind": "branch_unchecked", "branch": branch,
                "text": "%s couldn't be checked against the base (%s)"
                        % (branch, e)}
    if not ahead:
        return None
    return {"kind": "unmerged", "branch": branch, "base": base,
            "commits": ahead,
            "text": "%s has %d commit%s not in %s (pm squad integrate %s)"
                    % (branch, ahead, "" if ahead == 1 else "s", base, name)}


def open_items(conn, project, sq, reader="you", repo=None):
    """What is still open in squad ``sq`` (a :func:`squads.get_squad`
    dict), as ``[{kind, text, ...}]`` in a fixed order; [] when nothing
    is. Kinds: ``lead_running`` (``pid``), ``lead_unknown`` (``ps``
    failed: ``pid``), ``tasks`` (``tasks: [{slug, status}]``),
    ``unmerged`` (``branch``, ``base``, ``commits``), ``branch_unchecked``
    (``branch``), ``unread`` (``messages``, ``first``, ``last``: the
    lead's messages ``reader`` hasn't read), ``question`` (``round``,
    ``message``). ``repo``: a checkout of the project, for the branch;
    False when the project's own folder is a plain folder (no repository,
    so no squad branch to check: ``squads_archive_cli``)."""
    from pmtool import squad_messages as sm
    name = sq["name"]
    out = []
    alive, known = squads.lead_check(sq)
    if sq.get("lead_pid") and not known:
        out.append({"kind": "lead_unknown", "pid": sq["lead_pid"],
                    "text": "pm couldn't check whether its lead (pid %s) is "
                            "running: ps failed or timed out"
                            % sq["lead_pid"]})
    elif alive:
        out.append({"kind": "lead_running", "pid": sq["lead_pid"],
                    "text": "its lead is running (pid %s)" % sq["lead_pid"]})
    busy = [{"slug": t["slug"], "status": t["status"]}
            for t in db.list_tasks(conn, project)
            if t.get("squad") == name and t["status"] in OPEN_STATUSES]
    if busy:
        out.append({"kind": "tasks", "tasks": busy,
                    "text": "%d task%s in progress or in review: %s" % (
                        len(busy), "" if len(busy) == 1 else "s",
                        ", ".join("%s (%s)" % (t["slug"], t["status"]
                                               .replace("_", " "))
                                  for t in busy))})
    item = _branch_item(conn, project, name, repo)
    if item:
        out.append(item)
    unread = [m for m in sm.unread(conn, project, name, reader)
              if m["author"] == sm.LEAD]
    if unread:
        out.append({"kind": "unread", "messages": len(unread),
                    "first": unread[0]["id"], "last": unread[-1]["id"],
                    "text": "%d message%s from its lead %s read (pm squad "
                            "thread %s)" % (
                                len(unread), "" if len(unread) == 1 else "s",
                                "you haven't" if reader == "you"
                                else "the PM hasn't", name)})
    q = sm.view(conn, project, name)["question"]
    if q:
        out.append({"kind": "question", "round": q["round"],
                    "message": q["message"],
                    "text": "its lead's questions (round %s) wait on the "
                            "user's answer (pm squad answer %s)"
                            % (q["round"], name)})
    return out


def open_text(name, items):
    """The refusal, in one line (``pm: error:`` prints one): what is
    open, and how to go on."""
    return ("squad %s was not archived: %d thing%s still open: %s. Archive "
            "it anyway with `pm squad archive %s --yes` (a running lead is "
            "stopped first; the rest is recorded on the archive event)"
            % (name, len(items), " is" if len(items) == 1 else "s are",
               "; ".join(i["text"] for i in items), name))


def _qa_refusal(conn, project, name):
    from pmtool import qa
    cfg = qa.settings(conn, project)
    if cfg["enabled"] and cfg["squad"] == name:
        return ("squad %s is the project's QA squad and QA is on: turn QA "
                "off first (pm project set --no-qa), then archive it" % name)
    return None


def preview(conn, project, name, reader="you", repo=None):
    """What an archive would meet now, without doing it: ``{squad,
    archived, refused: {reason, message} or None, open: [...]}``.
    ``refused`` is what no confirm overrides (already archived, the QA
    squad); ``open`` what a confirm does."""
    sq = _require(conn, project, name)
    out = {"squad": sq["name"], "archived": sq["archived"],
           "archived_at": sq["archived_at"], "refused": None, "open": []}
    if sq["archived"]:
        out["refused"] = {"reason": "archived",
                          "message": "squad %s is already archived"
                                     % sq["name"]}
        return out
    qa_why = _qa_refusal(conn, project, sq["name"])
    if qa_why:
        out["refused"] = {"reason": "qa", "message": qa_why}
    out["open"] = open_items(conn, project, sq, reader, repo)
    return out


def _require(conn, project, name):
    sq = squads.get_squad(conn, project, name)
    if sq is None:
        raise KeyError("no squad %r in project %r" % (name, project))
    return sq


# ---------------------------------------------------------------- archive

def _stop_lead(conn, project, name):
    """Stop the squad's lead as ``pm squad stop`` does; its output."""
    from pmtool import squad_runtime
    ctx = types.SimpleNamespace(conn=conn, project=project,
                                require_project=lambda: None)
    data, _text = squad_runtime.cmd_stop(ctx, argparse.Namespace(name=name))
    return data


def _claim(conn, project, name):
    """The squad's launch claim (pmtool.launch_claim), held while it is
    archived: a launch, resume or wake at the same time is refused, and
    one that waited for it finds the squad archived."""
    from pmtool import launch_claim
    return launch_claim.held(conn, project, "squad", name)


def archive(conn, project, name, yes=False, caller=None, repo=None):
    """Archive squad ``name``. Returns ``{squad, archived_at, by, open,
    stopped}`` (``open``: the items recorded, confirmed with ``yes``;
    ``stopped``: ``pm squad stop``'s output when the lead was running,
    else None). :class:`Refused` (nothing changed) for the rights, an
    archived squad, the QA squad while QA is on, or open items without
    ``yes``; a lead that can't be stopped raises as ``pm squad stop``
    does, and nothing is archived."""
    by = check_rights(conn, project, "archive", caller)
    sq = _require(conn, project, name)
    name = sq["name"]
    with _claim(conn, project, name):
        p = preview(conn, project, name, by, repo)
        if p["refused"]:
            raise Refused(p["refused"]["message"], p["refused"]["reason"])
        items = p["open"]
        if items and not yes:
            raise Refused(open_text(name, items), "open", open=items)
        if any(i["kind"] == "lead_unknown" for i in items):
            raise Refused("squad %s was not archived: pm couldn't check "
                          "whether its lead (pid %s) is running (ps failed "
                          "or timed out); try again" % (name, sq["lead_pid"]),
                          "open", open=items)
        stopped = None
        if any(i["kind"] == "lead_running" for i in items):
            stopped = _stop_lead(conn, project, name)
        with db.write_tx(conn):
            now = squads.get_squad(conn, project, name)
            if now is None:
                raise KeyError("no squad %r in project %r" % (name, project))
            if now["archived"]:
                raise Refused("squad %s is already archived" % name,
                              "archived")
            data = {"squad": name, "squad_id": now["id"],
                    "created": now["created"], "by": by,
                    "confirmed": bool(yes and items),
                    "open": [dict(i) for i in items],
                    "scope": list(now["scope"])}
            if stopped is not None:
                data["stopped"] = {"pid": stopped.get("pid"),
                                   "signals": stopped.get("signals")}
            db._log(conn, project, ARCHIVE_KIND, None, data)
    sq = squads.get_squad(conn, project, name)
    return {"squad": sq, "archived_at": sq["archived_at"], "by": by,
            "open": items, "stopped": stopped}


# ---------------------------------------------------------------- restore

def _probes(glob):
    """Paths that stand for ``glob`` when comparing scopes: the glob
    itself and its part before the first glob character."""
    out = [glob.rstrip("/")]
    cut = min([glob.index(c) for c in "*?[" if c in glob] or [len(glob)])
    head = glob[:cut].rstrip("/")
    if head and head not in out:
        out.append(head)
    return [p for p in out if p]


def _overlaps(a, b):
    """True when globs ``a`` and ``b`` can name the same path (each tried
    as a path against the other)."""
    if a == b:
        return True
    return any(squads._match_len(a, p) >= 0 for p in _probes(b)) or \
        any(squads._match_len(b, p) >= 0 for p in _probes(a)) or \
        fnmatch.fnmatchcase(a, b) or fnmatch.fnmatchcase(b, a)


def scope_check(conn, project, sq):
    """``(conflicts, overlaps)`` for restoring squad ``sq``: each
    ``{squad, glob, theirs, path?}``. A conflict is a glob another
    (not archived) squad now has too, or a path the two would tie on
    (``pm squad which`` would fail); an overlap is a glob that shares
    paths with another squad's, where the longest match still decides."""
    others = squads.list_squads(conn, project, archived=False)
    others = [o for o in others if o["id"] != sq["id"]]
    conflicts, overlaps = [], []
    probes = set()
    for g in sq["scope"]:
        probes.update(_probes(g))
    for o in others:
        for g in o["scope"]:
            probes.update(_probes(g))
    me = dict(sq, archived=False)
    for o in others:
        for theirs in o["scope"]:
            for g in sq["scope"]:
                if g == theirs:
                    conflicts.append({"squad": o["name"], "glob": g,
                                      "theirs": theirs})
                elif _overlaps(g, theirs):
                    overlaps.append({"squad": o["name"], "glob": g,
                                     "theirs": theirs})
    seen = {(c["squad"], c["glob"]) for c in conflicts}
    for path in sorted(probes):
        try:
            squads.owner_of(others + [me], path)
        except ValueError:
            for o in others:
                ns = [squads._match_len(g, path) for g in o["scope"]]
                mine = [squads._match_len(g, path) for g in sq["scope"]]
                if max(ns or [-1]) >= 0 and max(ns) == max(mine or [-1]):
                    g = sq["scope"][mine.index(max(mine))]
                    if (o["name"], g) not in seen:
                        seen.add((o["name"], g))
                        conflicts.append({
                            "squad": o["name"], "glob": g, "path": path,
                            "theirs": o["scope"][ns.index(max(ns))]})
    overlaps = [x for x in overlaps if (x["squad"], x["glob"]) not in seen]
    return conflicts, overlaps


def _conflict_text(name, conflicts):
    bits = []
    for c in conflicts:
        if c["glob"] == c["theirs"]:
            bits.append("%s is also owned by squad %s"
                        % (c["glob"], c["squad"]))
        else:
            bits.append("%s and %s of squad %s tie on %s"
                        % (c["glob"], c["theirs"], c["squad"], c["path"]))
    return ("squad %s was not restored: another squad took its paths while "
            "it was archived: %s. Change one of the scopes first (pm squad "
            "update NAME --scope GLOB ...; an archived squad's too), then "
            "restore it" % (name, "; ".join(bits)))


def restore(conn, project, name, caller=None):
    """Restore archived squad ``name``: it is listed again, owns its scope
    again and may be launched. Returns ``{squad, by, overlaps}``
    (``overlaps``: :func:`scope_check`'s, a warning). :class:`Refused`
    (nothing changed) for the rights, a squad that isn't archived, or a
    scope conflict. Nothing is launched."""
    by = check_rights(conn, project, "restore", caller)
    sq = _require(conn, project, name)
    name = sq["name"]
    with db.write_tx(conn):
        sq = squads.get_squad(conn, project, name)
        if sq is None:
            raise KeyError("no squad %r in project %r" % (name, project))
        if not sq["archived"]:
            raise Refused("squad %s is not archived" % name, "not_archived")
        conflicts, overlaps = scope_check(conn, project, sq)
        if conflicts:
            raise Refused(_conflict_text(name, conflicts), "scope",
                          conflicts=conflicts)
        db._log(conn, project, RESTORE_KIND, None, {
            "squad": name, "squad_id": sq["id"], "created": sq["created"],
            "by": by, "overlaps": overlaps})
    return {"squad": squads.get_squad(conn, project, name), "by": by,
            "overlaps": overlaps}


def overlap_text(overlaps):
    return ["warning: %s shares paths with %s of squad %s (the longest "
            "match owns each path)" % (o["glob"], o["theirs"], o["squad"])
            for o in overlaps]
