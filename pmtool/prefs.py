"""Board preferences (table ``prefs``, migration v7).

A pref is ``(scope, project, key) -> value``: ``scope`` is ``global``
(``project`` stored as ``""``) or ``project`` (a project name). ``key`` is
1..64 characters of ``[a-z0-9._-]`` (namespace by feature, e.g.
``board.density``); ``value`` is any JSON value but ``null``, at most
16 KiB encoded. A project pref overrides the global one of the same key
(:func:`get_prefs` merges them). Setting ``None`` deletes.

Events: ``pref_set`` ``{scope, key, value}`` (``value`` replaced by
``bytes`` when over 200 bytes) and ``pref_unset`` ``{scope, key}``,
logged on the project (global prefs under project ``""``).

HTTP: ``GET /api/prefs?project=`` and ``PUT /api/prefs`` (pmtool.server).
CLI: ``pm prefs get|set|unset``. Standard library only.

Reserved: keys starting with ``plugins.`` (:data:`RESERVED_PREFIX`) record
which plugins may run (``plugins.enabled``, ``plugins.disabled``). Only
``pm plugin ...`` and the plugin kernel write them (through
:func:`set_pref` directly); ``pm prefs set|unset`` and ``PUT /api/prefs``
refuse them (:func:`check_writable`), so neither a web page nor an agent
with ``pm prefs`` can grant a plugin trust. The same prefix holds
trust-gated plugin settings, ``plugins.<name>.<key>`` (a manifest setting
with ``"trusted": true``, such as the hooks-bridge's ``files``: it decides
what code runs), written only by that plugin's own trust-checked command
(``pmtool.plugin_trust``). Other plugin settings, ``plugin.<name>.<key>``
(singular), stay writable; the old ``plugin.`` key of a trust-gated
setting is refused too, so the refusal names the command to use.
"""

import re

from pmtool import db, own_idents  # text_mask: by the writes that mask
from pmtool.storage import (GLOBAL_PROJECT, MAX_JSON, check_choice,
                            dump_json, load_json, require_project)

SCOPES = ("global", "project")
# The kinds this module logs; GET /api/events?project= also returns the
# global ones (logged under project ""), see pmtool.routes.core.events.
EVENT_KINDS = ("pref_set", "pref_unset")
KEY_RE = re.compile(r"^[a-z0-9._-]{1,64}$")
MAX_VALUE_BYTES = MAX_JSON
_EVENT_VALUE_BYTES = 200


def check_key(key):
    """``key`` if it matches ``[a-z0-9._-]{1,64}``, else ValueError."""
    if not isinstance(key, str) or not KEY_RE.match(key):
        raise ValueError("invalid pref key %r: use 1-64 characters of a-z, "
                         "0-9, '.', '_' and '-'" % (key,))
    return own_idents.check_identifier("pref key", key)


RESERVED_PREFIX = "plugins."


def reserved(key):
    """True for keys only the plugin commands may write."""
    return isinstance(key, str) and key.startswith(RESERVED_PREFIX)


def check_writable(key, repo_root=None):
    """``key`` if ``pm prefs`` / ``PUT /api/prefs`` may write it, else
    PermissionError: a reserved ``plugins.`` key, or the old
    ``plugin.<name>.<key>`` of an installed plugin's trust-gated setting
    (``repo_root``: also look at that repo's project plugins). The message
    says which command to run instead. Keys under ``squads.`` (the
    squad types the user accepted and the tools granted to squads,
    ``pmtool.squad_grants``) are refused too, and ``qa.budget`` (the QA
    cap, which only the user changes: ``pmtool.qa.cap_refusal``), and
    ``workers.model_slots`` (``pm project slots``, PM-only:
    ``pmtool.model_slots``)."""
    if isinstance(key, str) and key.startswith("squads."):
        from pmtool import squad_grants
        raise PermissionError(squad_grants.refusal(key))
    if key == "qa.budget":
        from pmtool import qa
        raise PermissionError(qa.CAP_PREFS_REFUSAL % key)
    if key == "workers.model_slots":  # PM-only, checked (model_slots)
        raise PermissionError(
            "%s is changed with `pm project slots MODEL N|-` (or Settings > "
            "Project > Slots per model), which checks the model and the "
            "count" % key)
    if isinstance(key, str) and key.count(".") == 2 and (
            reserved(key) or key.startswith("plugin.")):
        from pmtool import plugin_trust
        why = plugin_trust.setting_refusal(key, repo_root)
        if why:
            raise PermissionError(why)
    if reserved(key):
        raise PermissionError(
            "%s is reserved: which plugins may run is changed with `pm "
            "plugin enable|disable NAME`, run by you" % key)
    return key


# Internal keys: pm's own bookkeeping, not preferences. ``launch.`` holds
# the launch claims (pmtool.launch_claim) for the seconds a launch takes;
# ``requests.pm_wait.`` the PM's live waits (pmtool.pm_presence), which a
# web page must not be able to fake; ``slots.`` the PM's hold of the
# worker slots and what pm request wait last woke it for
# (pmtool.idle_slots).
# They are left out of ``GET /api/prefs`` (so the board and its Settings
# page never see them) and of ``pm prefs list|get`` unless ``--all``;
# ``PUT /api/prefs`` refuses them.
INTERNAL_PREFIXES = ("launch.", "requests.pm_wait.", "slots.")


def internal(key):
    """True for pm's internal keys (:data:`INTERNAL_PREFIXES`)."""
    return isinstance(key, str) and key.startswith(INTERNAL_PREFIXES)


# Keys pm itself reads that are one choice for every project: set only at
# the global scope (``--global``; a project value would never be read) and
# only to a value of the given type. ``update.auto``: the automatic update
# (pmtool/auto_update.py), on unless ``false``.
GLOBAL_KEYS = {"update.auto": bool}


def check_global_key(key, scope, value=None):
    """ValueError when ``key`` is a :data:`GLOBAL_KEYS` key and ``scope``
    is not ``global`` or ``value`` (when given) has the wrong type."""
    want = GLOBAL_KEYS.get(key)
    if want is None:
        return
    if scope != "global":
        raise ValueError("%s is one setting for every project: add --global "
                         "(e.g. pm prefs set %s false --global)" % (key, key))
    if value is not None and not isinstance(value, want):
        raise ValueError("%s takes %s" % (key, "true or false"
                                          if want is bool else want.__name__))


def _scope(conn, scope, project):
    """The stored project column for ``scope``/``project``, or an error."""
    check_choice("pref scope", scope, SCOPES)
    if scope == "global":
        if project:
            raise ValueError("a global pref takes no project")
        return GLOBAL_PROJECT
    if not project:
        raise ValueError("a project pref needs a project")
    return require_project(conn, project)


def list_prefs(conn, scope, project=None):
    """The prefs stored at one scope as ``{key: value}`` (no merging)."""
    proj = _scope(conn, scope, project)
    rows = conn.execute("SELECT key, value FROM prefs WHERE scope = ? AND"
                        " project = ? ORDER BY key", (scope, proj)).fetchall()
    return {r["key"]: load_json(r["value"], None) for r in rows}


def get_prefs(conn, project=None):
    """The merged prefs: global ones, overridden by ``project``'s (if
    given; KeyError for an unknown project). ``{key: value}``."""
    out = list_prefs(conn, "global")
    if project:
        out.update(list_prefs(conn, "project", project))
    return out


def prefs_view(conn, project=None, include_internal=True):
    """``{project, global, overrides, prefs}``: both layers and the merge
    (``overrides`` is ``{}`` without a project). The ``GET /api/prefs``
    payload, there without the internal keys (``include_internal``
    False, :func:`internal`)."""
    glob = list_prefs(conn, "global")
    over = list_prefs(conn, "project", project) if project else {}
    if not include_internal:
        glob = {k: v for k, v in glob.items() if not internal(k)}
        over = {k: v for k, v in over.items() if not internal(k)}
    merged = dict(glob)
    merged.update(over)
    return {"project": project or None, "global": glob, "overrides": over,
            "prefs": merged}


def get_pref(conn, key, project=None, default=None):
    """One merged pref (project first, then global), or ``default``."""
    check_key(key)
    return get_prefs(conn, project).get(key, default)


@db.atomic  # the unchanged check and the write: one event per change
def set_pref(conn, scope, key, value, project=None):
    """Store ``value`` (JSON-serialisable, at most 16 KiB) for ``key`` at
    ``scope``; ``None`` deletes it (see :func:`unset_pref`). Returns the
    stored value. Unchanged values are a no-op (no event)."""
    check_key(key)
    proj = _scope(conn, scope, project)
    check_global_key(key, scope, value)
    if value is None:
        unset_pref(conn, scope, key, project)
        return None
    # Settings are never secrets (keys go in the secret store): masked
    # whoever writes them (pmtool/secret_columns.py).
    from pmtool import text_mask
    value = text_mask.mask_value(value, text_mask.model_keys(conn))
    text = dump_json("pref value", value, MAX_VALUE_BYTES)
    row = conn.execute("SELECT value FROM prefs WHERE scope = ? AND"
                       " project = ? AND key = ?",
                       (scope, proj, key)).fetchone()
    if row is not None and row[0] == text:
        return load_json(text, None)
    data = {"scope": scope, "key": key}
    if len(text.encode("utf-8")) <= _EVENT_VALUE_BYTES:
        data["value"] = value
    else:
        data["bytes"] = len(text.encode("utf-8"))
    with conn:
        conn.execute(
            "INSERT INTO prefs (scope, project, key, value, updated)"
            " VALUES (?, ?, ?, ?, ?) ON CONFLICT (scope, project, key)"
            " DO UPDATE SET value = excluded.value,"
            " updated = excluded.updated",
            (scope, proj, key, text, db.now()))
        db._log(conn, proj, "pref_set", None, data)
    return load_json(text, None)


def unset_pref(conn, scope, key, project=None):
    """Delete ``key`` at ``scope``; returns True if it existed (False: no
    event)."""
    check_key(key)
    proj = _scope(conn, scope, project)
    check_global_key(key, scope)
    with conn:
        n = conn.execute("DELETE FROM prefs WHERE scope = ? AND project = ?"
                         " AND key = ?", (scope, proj, key)).rowcount
        if n:
            db._log(conn, proj, "pref_unset", None,
                    {"scope": scope, "key": key})
    return bool(n)
