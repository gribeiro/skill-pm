"""What only the user decides about squad types: accepting a type that
isn't built in (one version of its file, by digest) and granting a squad
the tools its type asks for (docs/squad-types.md; docs/spikes/
squad-types.md, section 3, "Who may write a type, and what it can grant").

Where it is stored: project prefs under the reserved ``squads.`` prefix
(:data:`PREFIX`; no migration), written only here:

- ``squads.accepted.<type>``: ``{digest, origin, path}``, the one version
  of type ``<type>``'s file the user accepted for this project. A file
  whose digest differs is not accepted (``changed``).
- ``squads.grants.<squad>``: the sorted list of tools (``web``) the user
  granted squad ``<squad>``.

``pm prefs set|unset`` and the board's prefs write refuse every key under
the prefix (:func:`refusal`, called by ``pmtool.prefs.check_writable``),
so neither an agent with ``pm prefs`` nor a web page can accept or grant.
The commands that write them (``pmtool/squad_grants_cli.py``) refuse an
agent the way plugin trust does (``pmtool.plugin_trust``).

Every acceptance, withdrawal, grant and revoke is an event
(:data:`EVENT_KINDS`), and so is a launch or resume refused for a type
pm can't use or a tool not granted, shown by ``pm log``.

A grant never widens anything but the tools: :data:`TOOLS` maps each
need to the exact Claude Code tools the lead's launch adds to ``--tools``
and ``--allowedTools``. A grant for something the type doesn't need adds
nothing. Standard library only."""

from pmtool import db
from pmtool.storage import dump_json

PREFIX = "squads."
ACCEPTED = PREFIX + "accepted."
GRANTS = PREFIX + "grants."
# What each need adds to a lead's launch, exactly (spike section 3).
TOOLS = {"web": ("WebFetch", "WebSearch")}
EVENT_KINDS = ("squad_type_accepted", "squad_type_withdrawn", "squad_grant",
               "squad_revoke", "squad_launch_refused")


def reserved(key):
    """True for the keys only the user's commands write."""
    return isinstance(key, str) and key.startswith(PREFIX)


def refusal(key):
    """Why ``pm prefs`` and the board's prefs write refuse ``key``, or
    None."""
    if not reserved(key):
        return None
    return ("%s is reserved: which squad types you accepted and which "
            "tools a squad may use are changed only with `pm squad type "
            "accept TYPE` and `pm squad grant SQUAD TOOL`, run by you in a "
            "terminal" % key)


def accepted_key(name):
    return ACCEPTED + name


def grants_key(squad):
    return GRANTS + squad


def parse(rows):
    """``(accepted, grants)`` from ``(key, value)`` pref rows (values
    decoded): ``{type: {digest, origin, path}}`` and ``{squad: [tool]}``.
    A value of the wrong shape counts as nothing."""
    accepted, grants = {}, {}
    for k, v in rows:
        if k.startswith(ACCEPTED):
            if isinstance(v, dict) and isinstance(v.get("digest"), str):
                accepted[k[len(ACCEPTED):]] = v
        elif k.startswith(GRANTS):
            if isinstance(v, list):
                grants[k[len(GRANTS):]] = sorted(
                    x for x in v if isinstance(x, str) and x in TOOLS)
    return accepted, grants


def read(conn, project):
    """:func:`parse` of the project's reserved prefs (one statement)."""
    from pmtool.storage import load_json
    rows = conn.execute(
        "SELECT key, value FROM prefs WHERE scope = 'project' AND "
        "project = ? AND key LIKE 'squads.%'", (project,)).fetchall()
    return parse([(k, load_json(v, None)) for k, v in rows])


# ---------------------------------------------------------------- writes

def _write(conn, project, key, value, kind, data):
    """Store (``value`` None: delete) one reserved pref and log ``kind``
    with ``data``, in one transaction. The values are pm's own (digests,
    paths, tool names), never anyone's free text."""
    from pmtool.storage import require_project
    require_project(conn, project)
    with conn:
        if value is None:
            conn.execute("DELETE FROM prefs WHERE scope = 'project' AND "
                         "project = ? AND key = ?", (project, key))
        else:
            conn.execute(
                "INSERT INTO prefs (scope, project, key, value, updated)"
                " VALUES ('project', ?, ?, ?, ?) ON CONFLICT (scope, "
                "project, key) DO UPDATE SET value = excluded.value,"
                " updated = excluded.updated",
                (project, key, dump_json("pref value", value), db.now()))
        db._log(conn, project, kind, None, data)


def accept(conn, project, t, before=None):
    """Record the user's acceptance of type ``t``'s file as it is now
    (its digest); ``before``: the acceptance it replaces, if any."""
    rec = {"digest": t["digest"], "origin": t["origin"], "path": t["path"]}
    _write(conn, project, accepted_key(t["name"]), rec,
           "squad_type_accepted",
           dict(rec, type=t["name"],
                previous=(before or {}).get("digest")))
    return rec


def withdraw(conn, project, name, before):
    _write(conn, project, accepted_key(name), None, "squad_type_withdrawn",
           {"type": name, "digest": before.get("digest"),
            "origin": before.get("origin"), "path": before.get("path")})


def set_grants(conn, project, squad, tools, kind, tool, why=None):
    """Store squad ``squad``'s grants as ``tools`` and log ``kind``
    (``squad_grant`` or ``squad_revoke``) for ``tool``."""
    data = {"squad": squad, "tool": tool, "adds": list(TOOLS.get(tool, ())),
            "granted": sorted(tools)}
    if why:
        data["why"] = why
    _write(conn, project, grants_key(squad), sorted(tools) or None, kind,
           data)


def forget(conn, project, squad):
    """Drop a removed squad's grants, so a new squad of that name starts
    with none (a ``squad_revoke`` event when it had any)."""
    _, grants = read(conn, project)
    if grants.get(squad):
        set_grants(conn, project, squad, [], "squad_revoke",
                   ",".join(grants[squad]), why="the squad was removed")


# ---------------------------------------------------------------- reads

def acceptance(t, accepted):
    """``{state, digest, accepted_digest}`` for loaded type ``t``:
    ``built in``, ``accepted`` (this digest), ``changed`` (another digest
    was accepted) or ``not accepted``."""
    if t is None:
        return None
    if t.get("built_in"):
        return {"state": "built in", "digest": t["digest"],
                "accepted_digest": None}
    rec = (accepted or {}).get(t["name"])
    if rec is None:
        state = "not accepted"
    elif rec.get("digest") == t["digest"]:
        state = "accepted"
    else:
        state = "changed"
    return {"state": state, "digest": t["digest"],
            "accepted_digest": rec.get("digest") if rec else None}


def access(needs, granted):
    """``{needed, granted, missing, adds}``: what the type asks for, what
    the user granted the squad, what is asked for and not granted, and the
    tools the launch adds (only for needs that are granted)."""
    needed = sorted(needs or [])
    granted = sorted(granted or [])
    adds = []
    for n in needed:
        if n in granted:
            adds += [x for x in TOOLS.get(n, ()) if x not in adds]
    return {"needed": needed, "granted": granted,
            "missing": [n for n in needed if n not in granted],
            "adds": adds}


def missing_sentence(squad, type_name, missing):
    """The launch's refusal when the type asks for tools the user didn't
    grant: names each tool and the command the user runs."""
    tools = ", ".join(missing)
    cmds = " and ".join("`pm squad grant %s %s`" % (squad, m)
                        for m in missing)
    adds = ", ".join(x for m in missing for x in TOOLS.get(m, ()))
    return ("type %s of squad %s asks for %s access (%s), which you haven't "
            "granted to this squad: run %s yourself in a terminal to grant "
            "it, or give the squad another type" % (type_name, squad, tools,
                                                     adds, cmds))


def log_refused(conn, project, squad, reason, type_name=None, missing=(),
                dry_run=False):
    """A ``squad_launch_refused`` event: a launch or resume pm refused
    because of its type (not accepted, changed, broken) or a tool the
    user didn't grant."""
    db.log_event(conn, project, "squad_launch_refused", None,
                 {"squad": squad, "type": type_name,
                  "missing": list(missing), "reason": reason,
                  "dry_run": bool(dry_run)})
