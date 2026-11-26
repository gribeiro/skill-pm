"""Helpers for the ``/api/models`` routes (``pmtool/routes/models.py``):
field checks that never echo a value, the loopback-client test for the key
routes, and mapping registry errors to 409.

Routes::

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

from pmtool.routes import HTTPError

CREATE_FIELDS = ("name", "provider", "model_id", "preset", "base_url",
                 "api_key_env", "runner", "options", "enabled")
EDIT_FIELDS = ("provider", "model_id", "base_url", "api_key_env", "runner",
               "options", "enabled")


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
        # Never echo a value, and only short identifier-like names: a key
        # pasted in the wrong place must not come back.
        shown = [k for k in unknown if re.match(r"^[a-z_]{1,32}$", k)]
        more = len(unknown) - len(shown)
        raise HTTPError(400, "unknown field(s): %s%s (allowed: %s)"
                        % (", ".join(shown), (" and %d more" % more
                                              if more else ""),
                           ", ".join(allowed) or "none"))


def _conflict(e):
    msg = str(e)
    if "already exists" in msg or "in use" in msg:
        return HTTPError(409, msg)
    return e
