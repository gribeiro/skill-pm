"""Registry of worker models (table ``models``, migration v7).

A row: ``{name, provider, model_id, base_url, api_key_env, runner,
options, enabled, has_key, key_hint, created, updated}``.

* ``name`` (primary key) is what ``worker_model`` on a project or squad
  holds; 1..64 characters of ``[A-Za-z0-9._:-]``.
* ``provider``: ``anthropic``, ``openai``, ``openai-compatible`` or
  ``command``. ``model_id``: the provider's model id. ``base_url``: an
  ``http(s)://`` URL or ``""``. ``runner``: how the PM runs it (``agent``
  = the Agent tool's ``model`` parameter; others are defined by the
  model-registry feature). ``options``: a JSON object (<= 16 KiB).
* ``api_key_env``: optional name of an environment variable holding the
  key (``[A-Z_][A-Z0-9_]*`` or ``""``).
* ``has_key`` / ``key_hint``: whether a key is stored in the secret store
  and its last 4 characters. **The key itself is never stored in the DB**:
  no column can hold it; set these two with :func:`set_key_state` from the
  secret store.

The migration seeds ``opus``, ``sonnet`` and ``haiku`` (provider
``anthropic``, runner ``agent``) plus any ``worker_model`` already in use.
A model in use by a project's or squad's ``worker_model`` can't be
deleted or disabled (ValueError).

Events (project ``""``): ``model_add``, ``model_update`` ``{model,
changes}``, ``model_key`` ``{model, has_key}``, ``model_delete``.
Standard library only.
"""

import re

from pmtool import db  # text_mask: where it is used
from pmtool.storage import (GLOBAL_PROJECT, MAX_JSON, check_choice,
                            dump_json, load_json)

PROVIDERS = ("anthropic", "openai", "openai-compatible", "command")
FIELDS = ("provider", "model_id", "base_url", "api_key_env", "runner",
          "options", "enabled")
SEEDED = ("opus", "sonnet", "haiku")
_NAME_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_ENV_RE = re.compile(r"^[A-Z_][A-Z0-9_]{0,127}$")
_RUNNER_RE = re.compile(r"^[a-z0-9._-]{0,32}$")
_URL_RE = re.compile(r"^https?://[^\s]{1,500}$")
_MAX_MODEL_ID = 200
_WHAT = {"model_id": "model id", "base_url": "model base URL",
         "api_key_env": "model key variable", "runner": "model runner"}


def check_name(name):
    """``name`` if valid (1..64 of ``[A-Za-z0-9._:-]``), else ValueError."""
    from pmtool import text_mask
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise ValueError("invalid model name %r: 1-64 characters of "
                         "A-Z, a-z, 0-9, '.', '_', ':' and '-'" % (name,))
    return text_mask.check_identifier("model name", name)


def _clean(fields):
    from pmtool import text_mask
    out = {}
    for k, v in fields.items():
        if k == "provider":
            out[k] = check_choice("provider", v, PROVIDERS)
        elif k == "enabled":
            out[k] = 1 if v else 0
        elif k == "options":
            if not isinstance(v, dict):
                raise ValueError("model options must be a JSON object")
            text_mask.check_identifier("model option", v)
            out[k] = dump_json("model options", v, MAX_JSON)
        else:
            if v is None:
                v = ""
            if not isinstance(v, str):
                raise ValueError("model %s must be a string" % k)
            v = v.strip()
            ok = {"model_id": len(v) <= _MAX_MODEL_ID and
                  not any(c.isspace() for c in v),
                  "base_url": not v or bool(_URL_RE.match(v)),
                  "api_key_env": not v or bool(_ENV_RE.match(v)),
                  "runner": bool(_RUNNER_RE.match(v))}[k]
            if not ok:
                raise ValueError("invalid model %s %r" % (k, v))
            out[k] = text_mask.check_identifier(_WHAT[k], v)
    return out


def _dict(row):
    d = dict(row)
    d["options"] = load_json(d["options"], {})
    d["enabled"] = bool(d["enabled"])
    d["has_key"] = bool(d["has_key"])
    return d


def get_model(conn, name):
    """One model by name, or None."""
    row = conn.execute("SELECT * FROM models WHERE name = ?",
                       (name,)).fetchone()
    return _dict(row) if row is not None else None


def _require(conn, name):
    m = get_model(conn, name)
    if m is None:
        raise KeyError("no model %r" % (name,))
    return m


def list_models(conn, enabled=None):
    """All models by name; ``enabled=True/False`` filters."""
    rows = conn.execute("SELECT * FROM models ORDER BY name").fetchall()
    out = [_dict(r) for r in rows]
    if enabled is not None:
        out = [m for m in out if m["enabled"] == bool(enabled)]
    return out


def model_users(conn, name):
    """Who uses model ``name`` as ``worker_model``: ``{"projects": [...],
    "squads": ["project/squad", ...]}``."""
    projects = [r[0] for r in conn.execute(
        "SELECT name FROM projects WHERE worker_model = ? ORDER BY name",
        (name,)).fetchall()]
    squads = ["%s/%s" % (r[0], r[1]) for r in conn.execute(
        "SELECT project, name FROM squads WHERE worker_model = ?"
        " ORDER BY project, name", (name,)).fetchall()]
    return {"projects": projects, "squads": squads}


def add_model(conn, name, provider, model_id="", **fields):
    """Register a model; returns it. ``fields``: base_url, api_key_env,
    runner, options (dict), enabled. ValueError for a taken name or bad
    values."""
    check_name(name)
    unknown = set(fields) - set(FIELDS)
    if unknown:
        raise ValueError("unknown model field(s): %s"
                         % ", ".join(sorted(unknown)))
    fields = dict(fields, provider=provider, model_id=model_id)
    cols = _clean(fields)
    if get_model(conn, name) is not None:
        raise ValueError("model %r already exists" % (name,))
    ts = db.now()
    names = ["name", "created", "updated"] + list(cols)
    with conn:
        conn.execute("INSERT INTO models (%s) VALUES (%s)"
                     % (", ".join(names), ", ".join("?" * len(names))),
                     [name, ts, ts] + [cols[k] for k in cols])
        added = get_model(conn, name)
        db._log(conn, GLOBAL_PROJECT, "model_add", None,
                {"model": name, "fields": {k: added[k] for k in fields}})
    return added


def update_model(conn, name, **fields):
    """Change a model's fields (see ``FIELDS``); returns it. No change: no
    event. KeyError for an unknown model; ValueError when disabling a
    model in use as ``worker_model``."""
    unknown = set(fields) - set(FIELDS)
    if unknown:
        raise ValueError("unknown model field(s): %s"
                         % ", ".join(sorted(unknown)))
    current = _require(conn, name)
    cols = _clean(fields)
    changes = {}
    for k in cols:
        new = load_json(cols[k], {}) if k == "options" else (
            bool(cols[k]) if k == "enabled" else cols[k])
        if current[k] != new:
            changes[k] = {"old": current[k], "new": new}
    if not changes:
        return current
    if "enabled" in changes and not changes["enabled"]["new"]:
        _refuse_in_use(conn, name, "disable")
    with conn:
        conn.execute("UPDATE models SET %s WHERE name = ?"
                     % ", ".join(["updated = ?"] + ["%s = ?" % k
                                                   for k in changes]),
                     [db.now()] + [cols[k] for k in changes] + [name])
        db._log(conn, GLOBAL_PROJECT, "model_update", None,
                {"model": name, "changes": changes})
    return get_model(conn, name)


def set_key_state(conn, name, has_key, key_hint=""):
    """Record whether the secret store holds a key for ``name`` and its
    last 4 characters (``key_hint``, at most 4; must be ``""`` when
    ``has_key`` is false). Never pass the key itself."""
    current = _require(conn, name)
    has_key = bool(has_key)
    if not isinstance(key_hint, str) or len(key_hint) > 4:
        raise ValueError("key_hint must be at most the last 4 characters")
    if not has_key and key_hint:
        raise ValueError("key_hint must be empty when there is no key")
    if current["has_key"] == has_key and current["key_hint"] == key_hint:
        return current
    with conn:
        conn.execute("UPDATE models SET has_key = ?, key_hint = ?,"
                     " updated = ? WHERE name = ?",
                     (int(has_key), key_hint, db.now(), name))
        db._log(conn, GLOBAL_PROJECT, "model_key", None,
                {"model": name, "has_key": has_key})
    return get_model(conn, name)


def _refuse_in_use(conn, name, action):
    users = model_users(conn, name)
    if users["projects"] or users["squads"]:
        raise ValueError("can't %s model %r: it is in use as worker_model by "
                         "%s (switch them to another model first)"
                         % (action, name, ", ".join(
                             ["project %s" % p for p in users["projects"]]
                             + ["squad %s" % s for s in users["squads"]])))


def delete_model(conn, name):
    """Delete a model; returns it. ValueError if a project or squad uses
    it as ``worker_model`` (switch them first); KeyError if unknown."""
    current = _require(conn, name)
    _refuse_in_use(conn, name, "delete")
    with conn:
        conn.execute("DELETE FROM models WHERE name = ?", (name,))
        db._log(conn, GLOBAL_PROJECT, "model_delete", None, {"model": name})
    return current
