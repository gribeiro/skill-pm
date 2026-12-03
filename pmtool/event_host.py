"""Which host session wrote an event (``events.host_session``, schema
migration 20; task codex-transcripts-and-host-on-events, docs/hosts.md,
"Events name their host session").

:func:`writer` is what :func:`pmtool.db._log` stores with every event:
``<host>:<id>`` for a host session (``claude-code``, ``codex`` or
``antigravity``, :data:`pmtool.hosts.KINDS`), ``<host>:<parent>/<id>`` for
a sub-agent whose ``PM_PARENT_SESSION`` names a session of the same host
recorded in the project (the shape of its ``host_sessions`` row), and
``<host>`` alone for a host session with no usable id. Each id is cut to
its first 8 characters (:func:`pmtool.hosts.short`): events are read by
every agent (``pm log --json``), and pm hands a session's full id only to
the user and to that session (``hosts.sees_full_ids``); 8 characters tell
the sessions of one project apart. NULL for the user, for scripts and for
the processes pm started (leads, ``pm worker`` runs, the assistant, the
product owner, the analyst: their events already say who they are).

Recorded whether or not host recording is on (:func:`pmtool.hosts.active`):
it is history, not a permission, and a test's temp database should show
it too. Like the role itself, it comes from the environment, so it says
which host ran the command as far as pm can tell, not a proof. Never
raises: an event must not fail because its writer couldn't be named.
Standard library only.
"""

import os

from pmtool import plugin_trust

_cache = {}
_ENV_KEYS = None
_board = False


def board_process():
    """Called by the board server (``server.BoardServer``): this process
    writes for the board's user, whatever host started it."""
    global _board
    _board = True


def _env_key(env):
    global _ENV_KEYS
    if _ENV_KEYS is None:
        from pmtool import hosts
        _ENV_KEYS = tuple(sorted(set(
            plugin_trust.AGENT_ENVS) | set(hosts.SESSION_ENVS.values()) |
            {plugin_trust.AGENT_ENV, hosts.PARENT_ENV, "PM_WORKER_TASK",
             "PM_REQUEST", hosts.ROADMAP_ENV, hosts.INSIGHTS_ENV,
             hosts.DRAFT_ENV} |
            set(hosts.SKILL_MARKERS)))
    return tuple(env.get(k) for k in _ENV_KEYS)


def writer(conn=None, project=None, environ=None):
    """``events.host_session`` for an event this process logs now (module
    docstring), or None."""
    try:
        return _writer(conn, project, environ)
    except Exception:  # noqa: BLE001 - never fail an event
        return None


def _writer(conn, project, environ):
    from pmtool import hosts
    if _board:
        return None
    env = os.environ if environ is None else environ
    key = _env_key(env)
    actor = _cache.get(key)
    if actor is None:
        actor = _cache[key] = hosts.detect(env)
    if actor["role"] != "host" or not actor.get("host"):
        return None
    if not actor.get("session"):
        return actor["host"]
    own = hosts.short(actor["session"])
    p = actor.get("parent")
    if p and "error" not in p and conn is not None and project:
        r = hosts.resolve(conn, project, actor)
        if r.get("role") == "subagent":
            return "%s:%s%s%s" % (actor["host"], hosts.short(p["session"]),
                                  hosts.SUB_SEP, own)
    return "%s:%s" % (actor["host"], own)


def parse(value):
    """``{host, session, parent}`` of a stored ``host_session`` (ids as
    stored: 8 characters), or None."""
    if not isinstance(value, str) or not value:
        return None
    host, _, ids = value.partition(":")
    parent, sep, own = ids.partition("/")
    if not sep:
        parent, own = None, ids
    return {"host": host, "session": own or None, "parent": parent}
