"""Connected host sessions and the PM role (design: ``docs/hosts.md``).

Several AI hosts (Claude Code, Codex, Antigravity) can run ``/pm`` on the
same project at once. No service runs in the background, so every ``pm``
command a host session runs leaves a heartbeat (:func:`touch`, at most
once a minute per session), and the PM role is a row per project
(``pm_roles``) that a session claims (:func:`claim`) atomically.

Who is who (:func:`detect`):

- ``user``: no agent marker (the user at a terminal, or a script). Never
  recorded, never refused.
- ``host``: a host session, by its marker (``plugin_trust.HOST_KINDS``) and
  its id: ``CLAUDE_CODE_SESSION_ID``, ``CODEX_THREAD_ID`` or
  ``ANTIGRAVITY_CONVERSATION_ID`` (:data:`SESSION_ENVS`), checked with
  ``text_mask.check_session_id``. A host session with no usable id is
  anonymous: it is not recorded and can't hold the role.
- ``subagent``: a host session that names its parent in
  ``PM_PARENT_SESSION=<host>:<id>`` (:data:`PARENT_ENV`; a Codex or
  Antigravity PM's sub-agents, which have ids of their own), once
  :func:`resolve` found that parent recorded in the project. It refreshes
  the parent's heartbeat, is listed under it, never claims, and may run
  what a ``pm worker`` run may (``docs/hosts.md``, "Sub-agents"). A
  host's own sub-agent that shares its parent's session id would be one
  too if the host marked it (:data:`SUBAGENT_MARKERS`, empty today:
  Claude Code's Agent-tool sub-agents can't be told apart, so they count
  as the PM).
- ``lead``, ``worker``, ``assistant``, ``owner``: processes pm started
  (``PM_AGENT``): a squad lead, a ``pm worker`` run (``PM_WORKER_TASK``),
  the request assistant (``PM_REQUEST``), the roadmap's product owner run
  (``PM_ROADMAP``, :data:`ROADMAP_ENV`; ``docs/roadmap.md``), the Insights
  analyst run (``analyst``: ``PM_INSIGHTS``, :data:`INSIGHTS_ENV`;
  ``docs/insights-store.md``), the assistant that writes a saved job draft
  (``drafter``: ``PM_SKILL_DRAFT``, :data:`DRAFT_ENV`;
  ``docs/skill-board.md``). They act for the PM that started them, are
  not recorded and never claim.
- ``skill``: a Skill board saved job run (any of :data:`SKILL_MARKERS`),
  checked before every other role. ``cli.main`` hands it to the saved
  job command gate (:mod:`pmtool.skill_commands`) before anything else.

The rules for the role (:func:`decide`): with a preferred host kind set
(the project pref :data:`PREF_PREFERRED`, default ``any``), a session of
that kind gets the role, demoting a fallback that holds it; another kind
gets it only while no session of the preferred kind is connected. Among
equals, the first claim wins; a holder loses the role only when someone
claims it after its heartbeat went stale (:data:`PREF_STALE`, default 60
minutes), its process ended, or the claim is forced. Standard library
only.
"""

import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone

from pmtool import db, plugin_trust  # text_mask: where a session id is read

KINDS = ("claude-code", "codex", "antigravity")
PREFERRED = ("any",) + KINDS
LABELS = {"claude-code": "Claude Code", "codex": "Codex",
          "antigravity": "Antigravity", "any": "any host"}
# The variable that holds a host session's id, per host kind.
SESSION_ENVS = {"claude-code": "CLAUDE_CODE_SESSION_ID",
                "codex": "CODEX_THREAD_ID",
                "antigravity": "ANTIGRAVITY_CONVERSATION_ID"}
# The host's own process id, where the host exports one: a liveness and
# continuity hint for the holder (never its identity).
PID_ENVS = {"claude-code": "CLAUDE_PID"}
# A host's sub-agent that inherits its parent's session id, told apart by
# a variable the host sets in its sub-agents' tool environment and not in
# the main session's: host kind -> ((variable, re.compile(pattern of its
# value)), ...). Empty: no host has such a marker that pm could verify
# (docs/hosts.md, "Sub-agents that share their parent's id"). Claude Code
# 2.1.332 gives the main session's shells and an Agent-tool sub-agent's
# shells the same variables with the same values (AI_AGENT is
# claude-code_<version>_agent in both; CLAUDE_CODE_CHILD_SESSION is 1 in
# both), so its sub-agents count as the PM. Add a row only for a marker
# printed from both a sub-agent's shell and its main session's shell.
SUBAGENT_MARKERS = {}
SQUAD_ENV = "PM_SQUAD"          # set by `pm squad launch` for its lead
PARENT_ENV = "PM_PARENT_SESSION"  # <host>:<id> of the session that started
#                                  this one (set by the skill: docs/hosts.md)
SUB_SEP = "/"   # a sub-agent's row: "<parent id>/<its id>" (ids have no /)
ENABLE_ENV = "PM_HOSTS"         # 1: on; always on for the real DB
ROADMAP_ENV = "PM_ROADMAP"      # <project>: the roadmap's product owner run
INSIGHTS_ENV = "PM_INSIGHTS"    # <run id>: the Insights analyst run
DRAFT_ENV = "PM_SKILL_DRAFT"    # <project>:<id>: a saved job draft's assistant
# A Skill board saved job run's markers (docs/skill-board.md, section 4):
# any one of them makes the process the ``skill`` role, before every other
# agent role, and it is never recorded as a host session.
SKILL_MARKERS = ("PM_SKILL_RUN", "PM_SKILL_SEGMENT", "PM_SKILL_TOKEN")

PREF_PREFERRED = "hosts.preferred_pm"
PREF_CONNECTED = "hosts.connected_minutes"
PREF_STALE = "hosts.pm_stale_minutes"
CONNECTED_MINUTES = 10
PM_STALE_MINUTES = 60
MINUTES_RANGE = (1, 1440)
HEARTBEAT_EVERY_S = 60          # a session's row is written at most this often
HEARTBEAT_BUSY_MS = 200         # a heartbeat never waits longer for the lock
EXPIRE_HOURS = 24               # rows not seen for this long are deleted

_clock = time.time              # tests patch this


# ---------------------------------------------------------------- time

def _iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def _secs(ts):
    try:
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def now():
    return _iso(_clock())


def ago(ts):
    """``"3 min ago"`` for timestamp ``ts``."""
    s = _secs(ts)
    if s is None:
        return "?"
    d = max(0, int(_clock() - s))
    if d < 60:
        return "%d s ago" % d
    if d < 3600:
        return "%d min ago" % (d // 60)
    if d < 172800:
        return "%d h ago" % (d // 3600)
    return "%d days ago" % (d // 86400)


# ---------------------------------------------------------------- who

def active(environ=None):
    """Are hosts recorded and the role enforced for this process? Always
    on for pm's real database (the default home, or ``PM_DB``/``PM_HOME``
    pointing into it): no variable turns them off there, since any agent
    can set one (``PM_HOSTS=0`` is ignored, see :func:`ignored_off`). Off
    for a test or temp database (``PM_DB`` elsewhere), so the suite and
    agents' own test runs record nothing; ``PM_HOSTS=1`` turns it on
    there."""
    env = os.environ if environ is None else environ
    flag = (env.get(ENABLE_ENV) or "").strip()
    if flag == "1":
        return True
    try:
        return plugin_trust.real_state() is not None
    except Exception:
        return False


def ignored_off(environ=None):
    """True when ``PM_HOSTS=0`` is set but ignored: pm is using its real
    database, where hosts can't be turned off (:func:`active`)."""
    env = os.environ if environ is None else environ
    if (env.get(ENABLE_ENV) or "").strip() != "0":
        return False
    try:
        return plugin_trust.real_state() is not None
    except Exception:
        return False


def role_of(environ=None):
    """``detect(environ)["role"]``, without checking the session ids.

    The role comes from the markers alone; checking an id
    (``text_mask.check_session_id``) compiles most of the masker's
    patterns, which a caller that needs only the role, or that does
    nothing while hosts are off (:func:`active`), need not pay on every
    command."""
    env = os.environ if environ is None else environ
    if is_skill(env):
        return "skill"
    if env.get(plugin_trust.AGENT_ENV):
        return detect(env)["role"]  # from variables only: no id checked
    return "user" if plugin_trust.host_kind(env) is None else "host"


def is_skill(environ=None):
    """Whether any saved job run marker is set (:data:`SKILL_MARKERS`),
    complete or not: the ``skill`` role is sticky."""
    env = os.environ if environ is None else environ
    return any(name in env for name in SKILL_MARKERS)


def names_parent(environ=None):
    """True when :func:`detect` would give a host session a ``parent``
    (a host's sub-agent marker, or ``PM_PARENT_SESSION`` set): only then
    can :func:`resolve` change its role."""
    env = os.environ if environ is None else environ
    kind = plugin_trust.host_kind(env)
    if kind is None:
        return False
    return bool(subagent_marker(env, kind) or
                (env.get(PARENT_ENV) or "").strip())


def detect(environ=None):
    """Who runs this process: ``{"role", "host", "session", "pid",
    "squad"}``; ``role`` is ``user``, ``host``, ``lead``, ``worker``,
    ``assistant``, ``owner``, ``analyst``, ``drafter`` or ``skill``
    (module docstring).
    :func:`role_of` is the role alone, cheaper."""
    env = os.environ if environ is None else environ
    kind = plugin_trust.host_kind(env)
    out = {"role": "user", "host": kind, "session": None, "pid": None,
           "squad": None}
    if is_skill(env):
        out.update(role="skill", host=None)
        return out
    if env.get(plugin_trust.AGENT_ENV):
        if env.get("PM_WORKER_TASK"):
            out["role"] = "worker"
        elif env.get("PM_REQUEST"):
            out["role"] = "assistant"
        elif env.get(ROADMAP_ENV):
            out["role"] = "owner"
        elif env.get(INSIGHTS_ENV):
            out["role"] = "analyst"
        elif env.get(DRAFT_ENV):
            out["role"] = "drafter"
        else:
            out["role"] = "lead"
            out["squad"] = (env.get(SQUAD_ENV) or "").strip() or None
        return out
    if kind is None:
        return out
    out["role"] = "host"
    from pmtool import text_mask
    try:
        out["session"] = text_mask.check_session_id(
            "session id", env.get(SESSION_ENVS[kind]))
    except ValueError:
        out["session"] = None  # not shaped like an id: anonymous
    pid = (env.get(PID_ENVS.get(kind, "")) or "").strip()
    if pid.isdigit() and 0 < int(pid) < 2 ** 31:
        out["pid"] = int(pid)
    via = subagent_marker(env, kind)
    if via:
        # Its parent is the session whose id it inherited (resolve() makes
        # it a sub-agent; PM_PARENT_SESSION can't make it anything else).
        out["parent"] = {"host": kind, "session": out["session"],
                         "via": via}
        return out
    raw = (env.get(PARENT_ENV) or "").strip()
    if raw:
        out["parent"] = parse_parent(raw, kind)
    return out


def subagent_marker(environ, kind):
    """The variable of :data:`SUBAGENT_MARKERS` that marks this process as
    a sub-agent of a ``kind`` session sharing its id, or None."""
    for name, pattern in SUBAGENT_MARKERS.get(kind, ()):
        if pattern.match((environ.get(name) or "").strip()):
            return name
    return None


def why_sub(parent):
    """The variable that made a process a sub-agent of ``parent``: a host's
    marker (:data:`SUBAGENT_MARKERS`) or :data:`PARENT_ENV`."""
    return (parent or {}).get("via") or PARENT_ENV


def parse_parent(raw, kind):
    """``PM_PARENT_SESSION``'s ``<host>:<id>`` for a session of host
    ``kind``: ``{host, session}``, or ``{error}`` when it isn't one (a
    bad shape, another host kind, an id that isn't one)."""
    from pmtool import text_mask
    host, sep, sid = raw.partition(":")
    if not sep or host not in KINDS:
        return {"error": "%s must be <host>:<session id> with host one of "
                         "%s" % (PARENT_ENV, ", ".join(KINDS))}
    if host != kind:
        return {"error": "%s names a %s session, and this is a %s session"
                         % (PARENT_ENV, LABELS[host], LABELS[kind])}
    try:
        sid = text_mask.check_session_id("%s's id" % PARENT_ENV, sid)
    except ValueError as e:
        return {"error": str(e)}
    if not sid:
        return {"error": "%s has no session id after %s:" % (PARENT_ENV,
                                                            host)}
    return {"host": host, "session": sid}


def resolve(conn, project, actor):
    """``actor`` as it acts in ``project``: a host session whose
    ``PM_PARENT_SESSION`` names a session of the same host kind recorded
    in ``project`` (not itself) becomes ``role: "subagent"`` with that
    ``parent``; any other parent claim is dropped and its reason kept in
    ``parent_error``. Everyone else is returned as is."""
    p = actor.get("parent")
    if actor.get("role") != "host" or not p:
        return actor
    if p.get("via"):
        # A host's sub-agent sharing its parent's id: no record to check.
        return dict(actor, role="subagent")
    out = dict(actor, parent=None)
    if "error" in p:
        out["parent_error"] = p["error"]
        return out
    if p["session"] == actor.get("session"):
        out["parent_error"] = "%s names this session itself" % PARENT_ENV
        return out
    try:
        row = conn.execute(
            "SELECT 1 FROM host_sessions WHERE project = ? AND host = ? AND"
            " session_id = ?", (project, p["host"], p["session"])).fetchone()
    except sqlite3.Error:
        row = None
    if row is None:
        out["parent_error"] = ("%s names %s, which ran no pm command in %s "
                               "lately" % (PARENT_ENV, label(p["host"],
                                                             p["session"]),
                                           project))
        return out
    return dict(actor, role="subagent", parent=p)


def detect_in(conn, project):
    """:func:`detect` then :func:`resolve` in ``project`` (when given)."""
    actor = detect()
    return resolve(conn, project, actor) if project else actor


def label(host, session=None):
    """``Claude Code session 1a2b3c4d``."""
    name = LABELS.get(host, host or "?")
    return "%s session %s" % (name, short(session)) if session else name


def short(session):
    return (session or "")[:8]


def _alive(pid):
    """False only when ``pid`` surely names no process."""
    if not pid:
        return True
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except (OSError, ValueError, OverflowError):
        return True
    return True


# ---------------------------------------------------------------- settings

def _minutes(value, default):
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    lo, hi = MINUTES_RANGE
    return value if lo <= value <= hi else default


def settings(conn, project):
    """``{preferred, connected_minutes, pm_stale_minutes}`` of a project
    (prefs; an unknown or missing value is the default)."""
    rows = {r["key"]: r["value"] for r in conn.execute(
        "SELECT key, value FROM prefs WHERE key IN (?, ?, ?) AND"
        " ((scope = 'project' AND project = ?) OR scope = 'global')"
        " ORDER BY scope = 'project'",
        (PREF_PREFERRED, PREF_CONNECTED, PREF_STALE, project))}
    vals = {}
    for k, v in rows.items():
        try:
            vals[k] = json.loads(v)
        except (TypeError, ValueError):
            pass
    pref = vals.get(PREF_PREFERRED)
    return {"preferred": pref if pref in PREFERRED else "any",
            "connected_minutes": _minutes(vals.get(PREF_CONNECTED),
                                          CONNECTED_MINUTES),
            "pm_stale_minutes": _minutes(vals.get(PREF_STALE),
                                         PM_STALE_MINUTES)}


def set_settings(conn, project, preferred=None, connected_minutes=None,
                 pm_stale_minutes=None):
    """Change a project's settings (the user's: ``pm pm set``, the board's
    Settings > Project). Returns :func:`settings`. ValueError for a bad
    value, KeyError for an unknown project."""
    from pmtool import prefs
    if db.get_project(conn, project) is None:
        raise KeyError("unknown project %r" % project)
    if preferred is not None and preferred not in PREFERRED:
        raise ValueError("preferred PM must be one of: %s"
                         % ", ".join(PREFERRED))
    lo, hi = MINUTES_RANGE
    for name, v in (("connected minutes", connected_minutes),
                    ("stale minutes", pm_stale_minutes)):
        if v is not None and (isinstance(v, bool) or not isinstance(v, int)
                              or not lo <= v <= hi):
            raise ValueError("%s must be a whole number from %d to %d"
                             % (name, lo, hi))
    if preferred is not None:
        prefs.set_pref(conn, "project", PREF_PREFERRED, preferred, project)
    if connected_minutes is not None:
        prefs.set_pref(conn, "project", PREF_CONNECTED, connected_minutes,
                       project)
    if pm_stale_minutes is not None:
        prefs.set_pref(conn, "project", PREF_STALE, pm_stale_minutes,
                       project)
    return settings(conn, project)


# ---------------------------------------------------------------- reads

def get_role(conn, project):
    """The PM of ``project``: ``{host, session, pid, since, how,
    last_seen}`` (``last_seen`` from its heartbeat, else ``since``), or
    None. ``pid`` is the host process of the session's latest heartbeat
    (:func:`touch` records it with every command), not the one that
    claimed: a resumed session (``claude --resume``) keeps its id in a new
    process, and the claim's pid then names a process that ended, which
    made a live PM read as ``ended`` (task
    no-pm-session-alert-while-pm-runs). The claim's pid stands in only
    when the heartbeat recorded none."""
    r = conn.execute(
        "SELECT r.host, r.session_id, COALESCE(s.pid, r.pid) AS pid,"
        " r.since, r.how, s.last_seen"
        " FROM pm_roles r LEFT JOIN host_sessions s ON s.project = r.project"
        " AND s.host = r.host AND s.session_id = r.session_id"
        " WHERE r.project = ?", (project,)).fetchone()
    if r is None:
        return None
    return {"host": r["host"], "session": r["session_id"], "pid": r["pid"],
            "since": r["since"], "how": r["how"],
            "last_seen": max(r["last_seen"] or "", r["since"])}


def list_sessions(conn, project, include_stale=False):
    """Host sessions of ``project``, most recently seen first: ``{host,
    session, first_seen, last_seen, connected, is_pm}``. Only connected
    ones (seen within the project's connected window) unless
    ``include_stale``."""
    cfg = settings(conn, project)
    cut = _iso(_clock() - cfg["connected_minutes"] * 60)
    role = get_role(conn, project)
    out, subs = [], {}
    for r in conn.execute(
            "SELECT host, session_id, first_seen, last_seen FROM"
            " host_sessions WHERE project = ? ORDER BY last_seen DESC,"
            " host, session_id", (project,)):
        connected = r["last_seen"] >= cut
        if not connected and not include_stale:
            continue
        if SUB_SEP in r["session_id"]:  # a sub-agent: under its parent
            parent, _, own = r["session_id"].partition(SUB_SEP)
            subs.setdefault((r["host"], parent), []).append(
                {"session": own, "first_seen": r["first_seen"],
                 "last_seen": r["last_seen"], "connected": connected})
            continue
        out.append({"host": r["host"], "session": r["session_id"],
                    "first_seen": r["first_seen"],
                    "last_seen": r["last_seen"], "connected": connected,
                    "is_pm": bool(role and role["host"] == r["host"]
                                  and role["session"] == r["session_id"])})
    for s in out:
        s["subagents"] = subs.get((s["host"], s["session"]), [])
    return out


def _connected_kind(conn, project, kind, minutes, but=None):
    cut = _iso(_clock() - minutes * 60)
    for r in conn.execute(
            "SELECT session_id FROM host_sessions WHERE project = ? AND"
            " host = ? AND last_seen >= ?", (project, kind, cut)):
        if r["session_id"] != but:
            return True
    return False


def status(conn, project, actor=None):
    """What ``pm pm status`` and ``pm orient``/``pm status`` show:
    ``{project, pm, preferred, connected_minutes, pm_stale_minutes,
    stale, you, connected}``. ``you`` is this process's place
    (:func:`whoami`)."""
    cfg = settings(conn, project)
    role = get_role(conn, project)
    out = dict(cfg, project=project, pm=role, stale=False,
               connected=list_sessions(conn, project))
    if role:
        age = _clock() - (_secs(role["last_seen"]) or 0)
        out["stale"] = age > cfg["pm_stale_minutes"] * 60
        role["label"] = label(role["host"], role["session"])
        role["last_seen_ago"] = ago(role["last_seen"])
    out["you"] = whoami(role, actor if actor is not None else
                        resolve(conn, project, detect()))
    if not sees_full_ids(out["you"]):
        shorten(out)
    return out


def sees_full_ids(you):
    """Does the caller (:func:`whoami`) get other sessions' full ids and
    the PM's pid? Only the user (no agent marker) and the PM session do.
    A session *is* its id (docs/hosts.md, "What a session is"), so pm
    doesn't hand the PM's id or pid to every agent that asks; this makes
    impersonation less cheap, it doesn't prevent it."""
    return you.get("role") == "user" or bool(you.get("is_pm"))


def shorten(st):
    """:func:`status` (or ``{"sessions": [...]}``) as a caller that is not
    the PM sees it, in place: every other session's id cut to its first 8
    characters (:func:`short`), no pid, and ``ids: "short"``."""
    if st.get("pm"):
        st["pm"] = dict(st["pm"], session=short(st["pm"]["session"]),
                        pid=None)
    for key in ("connected", "sessions"):
        rows = st.get(key)
        if rows is None:
            continue
        st[key] = [dict(r, session=short(r["session"]),
                        subagents=[dict(c, session=short(c["session"]))
                                   for c in r.get("subagents") or []])
                   for r in rows]
    st["ids"] = "short"
    return st


def whoami(role, actor):
    """``{role, is_pm, host, session}``: this process's place."""
    is_pm = bool(role and actor["role"] == "host" and actor["session"]
                 and role["host"] == actor["host"]
                 and role["session"] == actor["session"])
    return {"role": actor["role"], "is_pm": is_pm, "host": actor["host"],
            "session": actor["session"], "squad": actor.get("squad"),
            "parent": actor.get("parent"),
            "parent_error": actor.get("parent_error")}


def fmt_line(st):
    """One line for ``pm orient`` and ``pm status``."""
    pref = LABELS.get(st["preferred"], st["preferred"])
    if not st["pm"]:
        return ("PM: nobody yet (the first host session to run a PM-only "
                "command or `pm pm claim` takes it; preferred: %s)" % pref)
    r = st["pm"]
    you = " (this session)" if st["you"]["is_pm"] else ""
    return ("PM: %s%s since %s, last seen %s%s; preferred: %s"
            % (r["label"], you, r["since"], r["last_seen_ago"],
               " (stale: the next claim replaces it)" if st["stale"] else "",
               pref))


# ---------------------------------------------------------------- heartbeat

def touch(conn, project, actor):
    """Record that host session ``actor`` ran a command in ``project``:
    at most once per :data:`HEARTBEAT_EVERY_S` (the row is read first and
    written only when older), waiting at most :data:`HEARTBEAT_BUSY_MS`
    for the write lock; rows unseen for :data:`EXPIRE_HOURS` are deleted
    then. Returns the demotion notice the session has not been told yet
    (``{"demoted_at", "pm"}``, cleared by this call), or None. Never
    raises: a heartbeat must not fail a command."""
    if actor.get("role") == "subagent":
        try:
            return _touch_sub(conn, project, actor)
        except Exception:
            try:
                if conn.in_transaction:
                    conn.rollback()
            except Exception:
                pass
            return None
    if actor.get("role") != "host" or not actor.get("session"):
        return None
    try:
        return _touch(conn, project, actor)
    except Exception:
        try:
            if conn.in_transaction:
                conn.rollback()
        except Exception:
            pass
        return None


def _touch(conn, project, actor):
    key = (project, actor["host"], actor["session"])
    row = conn.execute(
        "SELECT last_seen, demoted_at, pid FROM host_sessions WHERE"
        " project = ? AND host = ? AND session_id = ?", key).fetchone()
    t = _clock()
    ts = _iso(t)
    notice = None
    if row is not None and row["demoted_at"]:
        notice = {"demoted_at": row["demoted_at"],
                  "pm": get_role(conn, project), "host": actor["host"],
                  "preferred": settings(conn, project)["preferred"]}
    elif row is not None and row["pid"] == actor.get("pid") and \
            (_secs(row["last_seen"]) or 0) > t - HEARTBEAT_EVERY_S:
        return None  # seen recently: no write
    if row is None and conn.execute("SELECT 1 FROM projects WHERE name = ?",
                                    (project,)).fetchone() is None:
        return None  # not a project yet: nothing to record it under
    busy = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    conn.execute("PRAGMA busy_timeout = %d" % HEARTBEAT_BUSY_MS)
    try:
        with conn:
            conn.execute(
                "INSERT INTO host_sessions (project, host, session_id, pid,"
                " first_seen, last_seen) VALUES (?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (project, host, session_id) DO UPDATE SET"
                " last_seen = excluded.last_seen, pid = excluded.pid,"
                " demoted_at = NULL",
                key + (actor.get("pid"), ts, ts))
            conn.execute(
                "DELETE FROM host_sessions WHERE project = ? AND"
                " last_seen < ? AND NOT EXISTS (SELECT 1 FROM pm_roles r"
                " WHERE r.project = host_sessions.project AND r.host ="
                " host_sessions.host AND r.session_id ="
                " host_sessions.session_id)",
                (project, _iso(t - EXPIRE_HOURS * 3600)))
    except sqlite3.Error:
        return None  # busy or read-only: skip this heartbeat
    finally:
        conn.execute("PRAGMA busy_timeout = %d" % busy)
    return notice


def _touch_sub(conn, project, actor):
    """A sub-agent's heartbeat: its parent's ``last_seen`` (nothing else
    of the parent's row: its pid and its demotion notice stay its own) and
    the sub-agent's own row, ``<parent id>/<its id>``, each written at
    most once per :data:`HEARTBEAT_EVERY_S`. No notice: a demotion is the
    parent's to hear."""
    p = actor["parent"]
    t = _clock()
    ts, cut = _iso(t), _iso(t - HEARTBEAT_EVERY_S)
    keys = [(project, p["host"], p["session"])]
    if actor.get("session") and actor["session"] != p["session"]:
        keys.append((project, actor["host"],
                     p["session"] + SUB_SEP + actor["session"]))
    due = []
    for k in keys:
        r = conn.execute("SELECT last_seen FROM host_sessions WHERE"
                         " project = ? AND host = ? AND session_id = ?",
                         k).fetchone()
        if r is None or r["last_seen"] < cut:
            due.append(k)
    if not due:
        return None
    busy = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    conn.execute("PRAGMA busy_timeout = %d" % HEARTBEAT_BUSY_MS)
    try:
        with conn:
            for k in due:
                if k == keys[0]:
                    conn.execute(
                        "UPDATE host_sessions SET last_seen = ? WHERE"
                        " project = ? AND host = ? AND session_id = ? AND"
                        " last_seen < ?", (ts,) + k + (ts,))
                else:
                    conn.execute(
                        "INSERT INTO host_sessions (project, host,"
                        " session_id, pid, first_seen, last_seen) VALUES"
                        " (?, ?, ?, NULL, ?, ?) ON CONFLICT (project, host,"
                        " session_id) DO UPDATE SET last_seen ="
                        " excluded.last_seen", k + (ts, ts))
    except sqlite3.Error:
        return None
    finally:
        conn.execute("PRAGMA busy_timeout = %d" % busy)
    return None


def fmt_notice(project, notice):
    pm = notice.get("pm")
    if pm is None:
        # Released (by the user, or forced on their word): nobody took it.
        return ("this session is no longer the PM of %s: its role was "
                "released at %s and nobody holds it now. Stop PM work and "
                "ask the user before you claim it again (`pm pm claim`; a "
                "PM-only command would claim it too); `pm pm status` shows "
                "the PM." % (project, notice["demoted_at"]))
    who = label(pm["host"], pm["session"])
    host = notice.get("host")
    if host and host == notice.get("preferred") and \
            (pm is None or pm["host"] != host):
        # The preferred host was replaced while it was quiet: it takes the
        # role back by claiming (docs/hosts.md, "Claims").
        return ("this session is no longer the PM of %s: %s took the role "
                "at %s%s while this session was quiet. %s is the preferred "
                "PM host: run `pm pm claim` to take the role back." % (
                    project, who, notice["demoted_at"],
                    " (%s)" % _HOW.get(pm["how"], pm["how"]) if pm else "",
                    LABELS[host]))
    return ("this session is no longer the PM of %s: %s took the role at %s"
            "%s. Act as a worker or observer: PM-only commands (pm merge, "
            "pm sprint start/close, pm squad launch, pm request reply/close, "
            "pm run start, ...) are refused for this session; `pm pm status`"
            " shows who is the PM." % (
                project, who, notice["demoted_at"],
                " (%s)" % _HOW.get(pm["how"], pm["how"]) if pm else ""))


# ---------------------------------------------------------------- the role

_HOW = {"first": "the first host to claim it", "preferred": "the preferred PM",
        "stale": "the PM before it had gone quiet",
        "ended": "the PM before it had exited",
        "successor": "a new session of the same host process",
        "forced": "a forced claim"}


def decide(role, me, preferred, preferred_connected, stale_s, t=None,
           force=False):
    """Can host session ``me`` (``{host, session, pid}``) take the role
    now? ``role``: the current holder or None. Returns ``(how, None)`` on
    a yes (:data:`_HOW`'s keys; ``held`` when it holds it already) or
    ``(None, reason)``. Pure: the caller reads the facts under the write
    lock."""
    t = _clock() if t is None else t
    pref_set = preferred != "any"
    mine = me["host"] == preferred
    blocked = pref_set and not mine and preferred_connected
    if role is None:
        if blocked:
            return None, ("the preferred PM host (%s) is connected: it takes"
                          " the role when it claims" % LABELS[preferred])
        return ("preferred" if pref_set and mine else "first"), None
    if role["host"] == me["host"] and role["session"] == me["session"]:
        return "held", None
    if pref_set and mine and role["host"] != preferred:
        return "preferred", None
    if me.get("pid") and role.get("pid") == me["pid"] and \
            role["host"] == me["host"]:
        return "successor", None
    quiet = t - (_secs(role["last_seen"]) or 0) > stale_s
    ended = not _alive(role.get("pid"))
    if (quiet or ended) and not blocked:
        return ("ended" if ended else "stale"), None
    if force:
        return "forced", None
    held = "%s holds it since %s (last seen %s)" % (
        label(role["host"], role["session"]), role["since"],
        ago(role["last_seen"]))
    if blocked and (quiet or ended):
        held += "; the preferred PM host (%s) is connected" % \
            LABELS[preferred]
    return None, held


def claim(conn, project, actor, implicit=False, force=False):
    """Make host session ``actor`` the PM of ``project`` if :func:`decide`
    allows it, atomically: the facts are read and the role written in one
    ``db.write_tx``, the write is conditional on the holder read, and the
    events (``pm_claim``, and ``pm_demote`` for a holder it replaced) are
    logged only on a win (a refusal logs ``role_refused``,
    :mod:`pmtool.claim_refusals`). Returns ``{won, how, pm, replaced,
    reason}``. ValueError for a session with no id, KeyError for an unknown project.
    """
    from pmtool import text_mask
    if actor.get("role") != "host":
        raise ValueError("only a host session (Claude Code, Codex, "
                         "Antigravity) can be the PM")
    if not actor.get("session"):
        raise ValueError(
            "this %s session has no session id (%s is not set), so pm can't"
            " tell it apart from another one: it can't be the PM"
            % (LABELS[actor["host"]], SESSION_ENVS[actor["host"]]))
    sid = text_mask.check_session_id("session id", actor["session"])
    host, pid = actor["host"], actor.get("pid")
    with db.write_tx(conn):
        if conn.execute("SELECT 1 FROM projects WHERE name = ?",
                        (project,)).fetchone() is None:
            raise KeyError("unknown project %r" % project)
        t = _clock()
        ts = _iso(t)
        conn.execute(
            "INSERT INTO host_sessions (project, host, session_id, pid,"
            " first_seen, last_seen) VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (project, host, session_id) DO UPDATE SET"
            " last_seen = excluded.last_seen, pid = excluded.pid",
            (project, host, sid, pid, ts, ts))
        cfg = settings(conn, project)
        role = get_role(conn, project)
        pref = cfg["preferred"]
        pref_conn = pref != "any" and host != pref and _connected_kind(
            conn, project, pref, cfg["connected_minutes"])
        how, reason = decide(role, {"host": host, "session": sid,
                                    "pid": pid}, pref, pref_conn,
                             cfg["pm_stale_minutes"] * 60, t, force)
        if how is None:
            from pmtool import claim_refusals
            claim_refusals.log(conn, project, host, sid, role, reason,
                               implicit)
            return {"won": False, "how": None, "pm": role, "replaced": None,
                    "reason": reason}
        if how == "held":
            return {"won": True, "how": "held", "pm": role, "replaced": None,
                    "reason": None}
        if role is None:
            n = conn.execute(
                "INSERT INTO pm_roles (project, host, session_id, pid, since,"
                " how) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (project)"
                " DO NOTHING", (project, host, sid, pid, ts, how)).rowcount
        else:
            n = conn.execute(
                "UPDATE pm_roles SET host = ?, session_id = ?, pid = ?,"
                " since = ?, how = ? WHERE project = ? AND host = ? AND"
                " session_id = ?", (host, sid, pid, ts, how, project,
                                    role["host"], role["session"])).rowcount
        if n != 1:  # can't happen under the lock; never two winners anyway
            return {"won": False, "how": None, "pm": get_role(conn, project),
                    "replaced": None, "reason": "another session claimed it"
                                                " a moment ago"}
        conn.execute("UPDATE host_sessions SET demoted_at = NULL WHERE"
                     " project = ? AND host = ? AND session_id = ?",
                     (project, host, sid))
        replaced = None
        if role is not None:
            replaced = {"host": role["host"], "session": role["session"]}
            conn.execute(
                "UPDATE host_sessions SET demoted_at = ? WHERE project = ?"
                " AND host = ? AND session_id = ?",
                (ts, project, role["host"], role["session"]))
            db._log(conn, project, "pm_demote", None, {
                "host": role["host"], "session": role["session"],
                "by_host": host, "by_session": sid, "why": how})
        db._log(conn, project, "pm_claim", None, {
            "host": host, "session": sid, "how": how,
            "implicit": bool(implicit), "replaced": replaced})
        return {"won": True, "how": how, "pm": get_role(conn, project),
                "replaced": replaced, "reason": None}


def release(conn, project, actor, force=False):
    """Give up the role. The holder releases its own; the user (no agent
    marker) releases whoever holds it; another host session only with
    ``force`` (on the user's word). A sub-agent (``PM_PARENT_SESSION``)
    and pm's own agents (leads, ``pm worker`` runs, the request
    assistant) never release, ``force`` or not: no user is there to allow
    it (as with ``--force-pm``). Returns ``{released, pm}`` (``pm``: who
    held it). Logs ``pm_release`` when it released something."""
    who = actor.get("role")
    with db.write_tx(conn):
        role = get_role(conn, project)
        if role is None:
            return {"released": False, "pm": None}
        holder = label(role["host"], role["session"])
        mine = who == "host" and actor.get("session") and \
            role["host"] == actor["host"] and \
            role["session"] == actor["session"]
        by = "self" if mine else "you" if who == "user" else \
            "forced" if force and who == "host" else None
        if by is None and who == "subagent":
            raise ValueError(
                "this session is a sub-agent (%s) and can't release the PM "
                "role of %s (%s holds it), --force included: only that "
                "session or the user can" % (why_sub(actor.get("parent")),
                                             project, holder))
        if by is None and who != "host":
            raise ValueError(
                "this is %s, started by pm for the PM: it can't release the "
                "PM role of %s (%s holds it), --force included: only that "
                "session or the user can" % (
                    {"lead": "a squad lead", "worker": "a pm worker run",
                     "assistant": "the request assistant",
                     "owner": "the product owner run",
                     "analyst": "the Insights analyst run"}.get(who, who),
                    project, holder))
        if by is None:
            raise ValueError(
                "this session is not the PM of %s (%s holds it): only that "
                "session or the user can release it; pass --force only if "
                "the user told you to" % (project, holder))
        n = conn.execute(
            "DELETE FROM pm_roles WHERE project = ? AND host = ? AND"
            " session_id = ?", (project, role["host"], role["session"])
        ).rowcount
        if n != 1:
            return {"released": False, "pm": None}
        if by != "self":
            conn.execute(
                "UPDATE host_sessions SET demoted_at = ? WHERE project = ?"
                " AND host = ? AND session_id = ?",
                (now(), project, role["host"], role["session"]))
        data = {"host": role["host"], "session": role["session"], "by": by}
        if by == "forced":
            data.update(by_host=actor.get("host"),
                        by_session=actor.get("session"))
        db._log(conn, project, "pm_release", None, data)
        return {"released": True, "pm": role}


def log_forced(conn, project, actor, command, role):
    """A PM-only command a non-PM session ran with ``--force-pm``."""
    db.log_event(conn, project, "pm_force", None, {
        "host": actor.get("host"), "session": actor.get("session"),
        "command": command,
        "pm_host": role["host"] if role else None,
        "pm_session": role["session"] if role else None})


def warn(text):
    sys.stderr.write("pm: %s\n" % text)
