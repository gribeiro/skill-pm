"""``/api/models``: the board's API for the worker-model registry.

Routed from :meth:`pmtool.server.BoardHandler._dispatch` (after the Host
check) for any path under ``/api/models``::

    GET    /api/models                 {models: [...], key_backend}
    GET    /api/models/<name>          one model (with ``users``)
    POST   /api/models                 {name, provider?, model_id, preset?,
                                        base_url?, api_key_env?, runner?,
                                        options?, enabled?} -> 201
    POST   /api/models/<name>          edit {provider?, model_id?,
                                        base_url?, api_key_env?, runner?,
                                        options?, enabled?}
    DELETE /api/models/<name>          remove (and its stored key); 409
                                        while in use
    POST   /api/models/<name>/test     ``model_registry.test_model``
                                        (body ``{}``)
    PUT    /api/models/<name>/key      {"key": "..."}: store the key
    DELETE /api/models/<name>/key      delete the stored key

Writes have the server's guards (JSON content type, Origin, 64 KiB body);
the key routes are also refused unless the client address is loopback.
Responses carry ``has_key`` and ``key_hint`` (last 4 characters), never a
key. Errors: 400 bad values, 404 unknown model, 409 name taken / in use.
"""

import ipaddress
import re
import urllib.parse

from pmtool import model_registry, secrets_store

CREATE_FIELDS = ("name", "provider", "model_id", "preset", "base_url",
                 "api_key_env", "runner", "options", "enabled")
EDIT_FIELDS = ("provider", "model_id", "base_url", "api_key_env", "runner",
               "options", "enabled")


def owns(path):
    p = urllib.parse.urlsplit(path).path
    return p == "/api/models" or p.startswith("/api/models/")


def _parts(handler):
    path, _ = handler._split()
    return handler._api_parts(path)[1:]


def _allow(rest):
    if not rest:
        return "GET, HEAD, POST"
    if len(rest) == 1:
        return "GET, HEAD, POST, DELETE"
    if rest[1] == "test":
        return "POST"
    return "PUT, DELETE"


def _loopback_client(handler):
    host = handler.client_address[0] if handler.client_address else ""
    try:
        ip = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    return (mapped or ip).is_loopback


def _check_fields(body, allowed):
    unknown = sorted(set(body) - set(allowed))
    if unknown:
        from pmtool.server import HTTPError
        # Never echo a value, and only short identifier-like names: a key
        # pasted in the wrong place must not come back.
        shown = [k for k in unknown if re.match(r"^[a-z_]{1,32}$", k)]
        more = len(unknown) - len(shown)
        raise HTTPError(400, "unknown field(s): %s%s (allowed: %s)"
                        % (", ".join(shown), (" and %d more" % more
                                              if more else ""),
                           ", ".join(allowed) or "none"))


def handle(handler):
    """Serve one ``/api/models`` request on ``handler`` (a BoardHandler)."""
    from pmtool.server import HTTPError
    method = handler.command
    rest = _parts(handler)
    valid = (len(rest) <= 1 or
             (len(rest) == 2 and rest[1] in ("test", "key")))
    if not valid:
        raise HTTPError(404, "not found: %s" % handler._split()[0])
    allowed = _allow(rest).split(", ")
    if method not in allowed:
        raise HTTPError(405, "method %s not allowed" % method,
                        {"Allow": _allow(rest)})
    if method not in ("GET", "HEAD"):
        handler._check_origin()
    key_route = len(rest) == 2 and rest[1] == "key"
    if key_route and not _loopback_client(handler):
        handler.close_connection = True
        raise HTTPError(403, "API keys can only be set from this machine")
    conn = handler.server.connect()
    try:
        status, data = _route(handler, conn, method, rest)
    except secrets_store.SecretError as e:
        raise HTTPError(503, "secret store: %s" % e) from None
    finally:
        conn.close()
    handler._send_json(status, data)


def _conflict(e):
    from pmtool.server import HTTPError
    msg = str(e)
    if "already exists" in msg or "in use" in msg:
        return HTTPError(409, msg)
    return e


def _route(handler, conn, method, rest):
    from pmtool.server import HTTPError
    if not rest:
        if method == "POST":
            body = handler._read_json()
            _check_fields(body, CREATE_FIELDS)
            if not isinstance(body.get("name"), str):
                raise HTTPError(400, "field 'name' is required",
                                field="name")
            fields = {k: body[k] for k in body if k != "name"}
            try:
                m = model_registry.add(conn, body["name"], **fields)
            except (ValueError, TypeError) as e:
                raise _conflict(ValueError(str(e))) from None
            return 201, m
        backend = model_registry.store(conn).backend_name
        return 200, {"models": model_registry.list_all(conn),
                     "key_backend": backend}
    name = rest[0]
    if len(rest) == 1:
        if method in ("GET", "HEAD"):
            return 200, model_registry.view(conn,
                                            model_registry.get(conn, name))
        if method == "DELETE":
            try:
                return 200, model_registry.remove(conn, name)
            except ValueError as e:
                raise _conflict(e) from None
        body = handler._read_json()
        _check_fields(body, EDIT_FIELDS)
        try:
            return 200, model_registry.update(conn, name, **body)
        except ValueError as e:
            raise _conflict(e) from None
    if rest[1] == "test":
        _check_fields(handler._read_json(), ())
        return 200, model_registry.test_model(conn, name)
    if method == "DELETE":
        return 200, model_registry.clear_key(conn, name)
    body = handler._read_json()
    _check_fields(body, ("key",))
    if "key" not in body:
        raise HTTPError(400, "field 'key' is required", field="key")
    return 200, model_registry.set_key(conn, name, body["key"])
