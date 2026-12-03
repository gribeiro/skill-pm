"""``/api/models``: the worker-model registry (``pmtool.model_registry``).

Field checks, the loopback test and error mapping live in
``pmtool.model_api``. Responses carry ``has_key`` and ``key_hint`` (last 4
characters), never a key. Errors: 400 bad values, 404 unknown model, 409
name taken / in use, 503 when the secret store fails.
"""

import functools

from pmtool import model_api, model_registry, secrets_store
from pmtool.routes import HTTPError, route


def _secrets(fn):
    """A secret-store failure is a 503, never a traceback or a key."""
    @functools.wraps(fn)
    def wrap(req):
        try:
            return fn(req)
        except secrets_store.SecretError as e:
            raise HTTPError(503, "secret store: %s" % e) from None
    return wrap


def _loopback_only(req):
    # pmtool.lan_rules.LOOPBACK_ONLY; it looks model_api._loopback_client
    # up on the module each time, so tests can patch it.
    from pmtool import lan_rules
    lan_rules.loopback_only(req, "API keys can only be set from this machine")


def _program_model(req, before, body):
    """lan_rules.LOOPBACK_ONLY_WHEN: a model that runs the codex program
    or a command is added and changed from this computer only."""
    from pmtool import lan_rules
    after = dict(before or {})
    preset = body.get("preset")
    if before is None and preset in model_registry.PRESETS:
        after.update(model_registry.PRESETS[preset])
    after.update({k: body[k] for k in ("provider", "runner", "options")
                  if k in body})
    lan_rules.program_model(req, before, after)


@route("GET", "models", doc="""{models: [...], key_backend,
       this_computer}: ``this_computer`` false for a device on the network,
       which can't add, change or test a model that runs a program""")
@_secrets
def list_models(req):
    from pmtool import lan_rules
    return {"models": model_registry.list_all(req.conn),
            "key_backend": model_registry.store(req.conn).backend_name,
            "this_computer": lan_rules.this_computer(req)}


@route("POST", "models", doc="""{name, provider?, model_id, preset?,
       base_url?, api_key_env?, runner?, options?, enabled?} -> 201""")
@_secrets
def add_model(req):
    body = req.body
    model_api._check_fields(body, model_api.CREATE_FIELDS)
    if not isinstance(body.get("name"), str):
        raise HTTPError(400, "field 'name' is required", field="name")
    _program_model(req, None, body)
    fields = {k: body[k] for k in body if k != "name"}
    try:
        m = model_registry.add(req.conn, body["name"], **fields)
    except (ValueError, TypeError) as e:
        raise model_api._conflict(ValueError(str(e))) from None
    return 201, m, None


@route("GET", "models/<name>", doc="one model (with ``users``)")
@_secrets
def get_model(req):
    conn = req.conn
    return model_registry.view(conn, model_registry.get(conn,
                                                        req.params["name"]))


@route("POST", "models/<name>", doc="""edit {provider?, model_id?,
       base_url?, api_key_env?, runner?, options?, enabled?}""")
@_secrets
def edit_model(req):
    model_api._check_fields(req.body, model_api.EDIT_FIELDS)
    _program_model(req, model_registry.get(req.conn, req.params["name"]),
                   req.body)
    try:
        return model_registry.update(req.conn, req.params["name"], **req.body)
    except ValueError as e:
        raise model_api._conflict(e) from None


@route("DELETE", "models/<name>", doc="""remove (and its stored key); 409
       while in use""")
@_secrets
def remove_model(req):
    try:
        return model_registry.remove(req.conn, req.params["name"])
    except ValueError as e:
        raise model_api._conflict(e) from None


@route("POST", "models/<name>/test", doc="""``model_registry.test_model``
       (body ``{}``); a model on the codex runner gets pm model test's
       program, login and catalog check instead""")
@_secrets
def test_model(req):
    model_api._check_fields(req.body, ())
    from pmtool import model_cli
    m = model_registry.get(req.conn, req.params["name"])
    if m.get("runner") == "codex" and model_cli.runs_on_codex(m):
        # As pm model test: an OpenAI model with no runner keeps the HTTP
        # check (pmtool/routes/model_discover.py). This one starts the
        # codex program: this computer only (lan_rules.LOOPBACK_ONLY_WHEN).
        from pmtool import lan_rules
        from pmtool.routes import model_discover
        lan_rules.loopback_only(req, lan_rules.PROGRAM_TEXT)
        return model_discover.test_codex(req.conn, m)
    return model_registry.test_model(req.conn, req.params["name"])


@route("PUT", "models/<name>/key", guard=_loopback_only, doc="""{"key":
       "..."}: store the key (loopback clients only)""")
@_secrets
def set_key(req):
    body = req.body
    model_api._check_fields(body, ("key",))
    if "key" not in body:
        raise HTTPError(400, "field 'key' is required", field="key")
    return model_registry.set_key(req.conn, req.params["name"], body["key"])


@route("DELETE", "models/<name>/key", guard=_loopback_only,
       doc="delete the stored key (loopback clients only)")
@_secrets
def clear_key(req):
    return model_registry.clear_key(req.conn, req.params["name"])
