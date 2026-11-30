"""Squads that wait on the user in a terminal: a squad whose type waits
for the user's acceptance (a type file that isn't built in, not accepted
or changed since), or whose type asks for a tool the user hasn't granted
the squad (docs/squad-types.md, "Who decides"; docs/needs-you.md, kind
``setup``).

Only the user can fix either, with ``pm squad type accept TYPE`` or ``pm
squad grant SQUAD TOOL`` in a terminal (:mod:`pmtool.squad_grants_cli`).
pm shows them where the user looks for what needs them and gives the
command to run; it never offers a way to accept or grant anywhere else:

- :func:`needs_items`: read-only Needs you items (kind :data:`KIND`, no
  choices, ``command`` to copy), after the questions. Answering one is
  refused (``pmtool.needs_ask.answer``). It is not a question anyone
  asked: nothing waits for an answer, and ``needs_pm`` doesn't count it.
- :func:`add_status`: ``pm status``'s ``squad_setup`` key and line (left
  out when nothing waits).

Each goes away by itself once the user accepted the type or granted the
tool: it is worked out from the squads' types on every read, never
stored. Archived squads are left out.

Cost: one statement when no squad of the project names a type and QA is
off (every squad is then ``build``, pm's own, which needs nothing), and
nothing else is imported; otherwise three (the squads' types and the
user's acceptances and grants, the squads' names), plus a read of the type
files (cached by their sizes and times, ``squad_type_use.load``). Without a checkout (the board) a repository's
own type files are not looked at, as on the squads page.

Cheap commands never import this module (tests/test_startup_imports.py).
Standard library only."""

KIND = "setup"
KEY = "setup:"
WHO = "you"
LABEL = "Only you, in a terminal"
HEADER = "In a terminal"


def _sentence(squad, t, why, missing=()):
    from pmtool import squad_grants
    if why == "grant":
        adds = ", ".join(x for m in missing
                         for x in squad_grants.TOOLS.get(m, ()))
        return ("Squad %s can't start: its type %s asks for %s access (%s), "
                "which you haven't granted to this squad. Only you can "
                "grant it, in a terminal." % (squad, t["name"],
                                              ", ".join(missing), adds))
    if why == "changed":
        return ("Squad %s can't start: its type %s is a file of yours that "
                "changed since you accepted it. Read it and accept this "
                "version, in a terminal." % (squad, t["name"]))
    return ("Squad %s can't start: its type %s is a file of yours, not pm's, "
            "and needs your acceptance of that exact file. Read it and "
            "accept it, in a terminal." % (squad, t["name"]))


def waiting(conn, project, repo=None):
    """``[{squad, type, why, missing, sentence, command}]`` by squad name:
    ``why`` is ``accept`` (not accepted yet), ``changed`` (accepted, then
    the file changed) or ``grant`` (a needed tool not granted; ``missing``
    lists them). ``command`` is the one the user runs (``pm squad type
    accept TYPE``, or ``pm squad grant SQUAD TOOL`` for the first missing
    tool)."""
    if conn.execute(
            "SELECT 1 FROM prefs WHERE scope = 'project' AND project = ? AND"
            " (key LIKE 'squad.%.type' OR (key = 'qa.enabled' AND"
            " value = 'true')) LIMIT 1", (project,)).fetchone() is None:
        return []
    from pmtool import squad_grants, squads, squad_type_use as stu
    stored = stu.read(conn, project)
    if not stored["types"] and not stored["qa_squad"]:
        return []
    names = [s["name"] for s in squads.list_squads(conn, project,
                                                   archived=False)]
    loaded, out = None, []
    for n in names:
        name, _ = stu.chosen(n, stored["types"], stored["qa_squad"])
        if not isinstance(name, str):
            continue
        if loaded is None:
            loaded = stu.load(repo)
        res = stu.resolve(name, loaded, stored["accepted"])
        found = stu._found(name, loaded)
        shown = res["type"] or found
        if shown is None:
            continue
        acc = squad_grants.acceptance(shown, stored["accepted"]) or {}
        if not res["usable"] and acc.get("state") in ("not accepted",
                                                       "changed"):
            why = "changed" if acc["state"] == "changed" else "accept"
            out.append({"squad": n, "type": shown["name"], "why": why,
                        "missing": [],
                        "sentence": _sentence(n, shown, why),
                        "command": "pm squad type accept %s"
                                   % shown["name"]})
            continue
        if not res["usable"]:
            continue
        g = squad_grants.access(shown.get("needs") or [],
                                stored["grants"].get(n))
        if g["missing"]:
            out.append({"squad": n, "type": shown["name"], "why": "grant",
                        "missing": g["missing"],
                        "sentence": _sentence(n, shown, "grant",
                                              g["missing"]),
                        "command": "pm squad grant %s %s"
                                   % (n, g["missing"][0])})
    return out


def needs_items(conn, project, repo=None):
    """The Needs you items for :func:`waiting`: read-only (``read_only``
    true, no ``questions``), with the command to copy."""
    return [{"key": KEY + w["squad"], "kind": KIND, "project": project,
             "since": None,
             "asker": {"who": WHO, "squad": w["squad"], "label": LABEL},
             "task": None, "squad": w["squad"], "header": HEADER,
             "question": w["sentence"], "context": "", "questions": [],
             "read_only": True, "command": w["command"], "why": w["why"],
             "type": w["type"]}
            for w in waiting(conn, project, repo)]


def refusal(item):
    """Why a setup item can't be answered: what to run instead."""
    return ("%s waits on you in a terminal, not on an answer: run `%s` "
            "yourself" % (item["key"], item["command"]))


def add_status(ctx, data, exists, lines):
    """``squad_setup`` (:func:`waiting`) and its line for ``pm status``;
    no key when nothing waits."""
    if not exists:
        return
    try:
        repo = ctx.repo_root()
    except Exception:  # noqa: BLE001 - no checkout: as the board reads it
        repo = None
    try:
        found = waiting(ctx.conn, ctx.project, repo)
    except Exception:  # noqa: BLE001 - the status still shows
        return
    if not found:
        return
    data["squad_setup"] = found
    lines.append("Waiting on you in a terminal: " + "; ".join(
        "squad %s (type %s: %s): run `%s`" % (
            w["squad"], w["type"],
            "grant %s" % ", ".join(w["missing"]) if w["why"] == "grant"
            else "accept the changed file" if w["why"] == "changed"
            else "accept it", w["command"]) for w in found))
