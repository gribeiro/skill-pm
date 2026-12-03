"""Worker-model registry operations shared by ``pm model`` and the API.

Builds on :mod:`pmtool.models` (the table) and :mod:`pmtool.secrets_store`
(the keys). The functions here never return, log or raise a key:

* :func:`view` - a model as shown to users (``has_key``, ``key_hint``,
  ``users``; no key).
* :func:`add`, :func:`update` - with presets, option checks (an option
  whose name looks like a secret is refused: use :func:`set_key`).
* :func:`remove` - refused while in use; deletes the stored key too.
* :func:`set_key`, :func:`clear_key` - store / delete the key, keep
  ``has_key`` / ``key_hint`` in step.
* :func:`resolve_key` - **the** way to get a model's key (env var named by
  ``api_key_env`` when set and non-empty, else the stored key, else None);
  ``pm worker launch`` uses it to pass the key to a child process.
* :func:`test_model` - check that a model is usable (see its docstring).

Standard library only.
"""

import json
import os
import re
import shlex
import shutil
import urllib.parse

# http.client, socket and urllib.request (about 40 ms to import) are
# imported by the model test that uses them, not here: pm status reaches
# this module (tests/test_startup_imports.py).

from pmtool import models, secrets_store

PRESETS = {
    "openai": {"provider": "openai", "base_url": "https://api.openai.com/v1",
               "api_key_env": "OPENAI_API_KEY"},
    "ollama": {"provider": "openai-compatible",
               "base_url": "http://localhost:11434/v1"},
    "lmstudio": {"provider": "openai-compatible",
                 "base_url": "http://localhost:1234/v1"},
    # A model run by the Codex CLI (its own login, no key needed): no
    # sandbox (pmtool/codex_sandbox.py), and a Codex PM's own model by its
    # model id. The model id may be left out: Codex then uses its default.
    "codex": {"provider": "openai", "runner": "codex"},
}
DEFAULT_BASE = {"anthropic": "https://api.anthropic.com/v1",
                "openai": "https://api.openai.com/v1"}
ANTHROPIC_VERSION = "2023-06-01"
TEST_TIMEOUT = 5.0
MAX_RESPONSE = 1024 * 1024
MAX_LISTED = 500
_SECRET_OPTION = re.compile(r"key|token|secret|passw|auth|credential", re.I)


# ---------------------------------------------------------------- helpers

def db_file(conn):
    """The path of ``conn``'s main database file."""
    for row in conn.execute("PRAGMA database_list").fetchall():
        if row[1] == "main":
            return row[2] or None
    return None


def store(conn):
    """The secret store for ``conn``'s DB (``secrets_store.get_backend``)."""
    return secrets_store.get_backend(db_file(conn))


def view(conn, m):
    """``m`` (a models row) with ``users`` added; never a key."""
    out = dict(m)
    out["users"] = models.model_users(conn, m["name"])
    return out


def get(conn, name):
    m = models.get_model(conn, name)
    if m is None:
        raise KeyError("no model %r (see pm model list)" % (name,))
    return m


def list_all(conn, enabled=None):
    return [view(conn, m) for m in models.list_models(conn, enabled)]


def _check_options(options):
    if not isinstance(options, dict):
        raise ValueError("model options must be a JSON object")
    for k in options:
        if not isinstance(k, str) or not k:
            raise ValueError("option names must be non-empty strings")
        if _SECRET_OPTION.search(k):
            raise ValueError("option %r looks like a secret; options are "
                             "stored in plain text, so use `pm model "
                             "set-key` for API keys" % (k,))
    return options


HOST_NAMES = {"claude-code": "Claude Code", "codex": "Codex",
              "antigravity": "Antigravity"}


def check_host_alias(alias):
    """``options.host_alias`` cleaned: ``{host kind: that host's name for
    the model}`` (docs/routing.md), empty names dropped. ValueError for an
    unknown host or a name that isn't one (1-64 letters, digits, ``.``,
    ``_``, ``:``, ``-``); :class:`text_mask.SecretLike` for a name that
    looks like a secret. The messages name the host ("the name in
    Codex"), so the board puts them under that field."""
    from pmtool import routing, text_mask
    if not isinstance(alias, dict):
        raise ValueError("host_alias must be an object of host to name, "
                         "such as {\"codex\": \"gpt-5-codex\"}")
    out = {}
    for host, name in alias.items():
        if host not in routing.HOSTS:
            raise ValueError("host_alias: unknown host %r (one of %s)"
                             % (host, ", ".join(routing.HOSTS)))
        if name is None or (isinstance(name, str) and not name.strip()):
            continue
        what = "name in %s" % HOST_NAMES[host]
        if not isinstance(name, str) or \
                not routing._ALIAS_RE.match(name.strip()):
            raise ValueError("the %s must be 1 to 64 letters, digits, '.',"
                             " '_', ':' or '-'" % what)
        out[host] = text_mask.check_identifier(what, name.strip())
    return out


def _check_base_url(url):
    if not url:
        return url
    p = urllib.parse.urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("base URL must be an http:// or https:// URL "
                         "with a host")
    if p.username or p.password:
        raise ValueError("base URL must not contain credentials; use "
                         "`pm model set-key`")
    return url


def _fields(fields):
    fields = {k: v for k, v in fields.items() if v is not None}
    if "options" in fields:
        _check_options(fields["options"])
        if "host_alias" in fields["options"]:
            opts = dict(fields["options"])
            alias = check_host_alias(opts.pop("host_alias"))
            if alias:
                opts["host_alias"] = alias
            fields["options"] = opts
        if "sandbox" in fields["options"]:
            from pmtool import codex_sandbox
            codex_sandbox.check_option(fields["options"]["sandbox"])
        if "price" in fields["options"]:
            from pmtool import run_usage
            opts = dict(fields["options"])
            opts["price"] = run_usage.check_price(opts["price"])
            fields["options"] = opts
    if "base_url" in fields:
        if not isinstance(fields["base_url"], str):
            raise ValueError("model base_url must be a string")
        fields["base_url"] = _check_base_url(fields["base_url"].strip())
    return fields


def worker_model_error(conn, value):
    """None if ``value`` is an enabled registered model, else the error
    message (lists the enabled models)."""
    m = models.get_model(conn, value)
    if m is not None and m["enabled"]:
        return None
    names = [x["name"] for x in models.list_models(conn, enabled=True)]
    why = "is disabled" if m is not None else "is not a registered model"
    return ("worker model %r %s; enabled models: %s (see pm model list, "
            "pm model add)" % (value, why, ", ".join(names) or "none"))


# ---------------------------------------------------------------- CRUD

def add(conn, name, provider=None, model_id="", preset=None, **fields):
    """Register a model. ``preset`` (``PRESETS``) fills provider, base URL
    and api_key_env; explicit values win. Preset ``codex`` also sets
    ``options.sandbox: "none"`` and, with a model id, the host alias
    ``codex=<model id>``, and needs no model id."""
    base = {}
    if preset is not None:
        if preset not in PRESETS:
            raise ValueError("unknown preset %r (choose from %s)"
                             % (preset, ", ".join(sorted(PRESETS))))
        base = dict(PRESETS[preset])
    if preset == "codex":
        fields["options"] = _codex_options(model_id, fields.get("options"))
    fields = _fields(fields)
    if provider is not None:
        base["provider"] = provider
    base.update(fields)
    provider = base.pop("provider", None)
    if not provider:
        raise ValueError("--provider (or --preset) is required")
    if preset == "codex":
        model_id = (model_id or "").strip()
    elif not model_id or not str(model_id).strip():
        raise ValueError("a model id is required (--model-id)")
    return view(conn, models.add_model(conn, name, provider, model_id,
                                       **base))


def _codex_options(model_id, options):
    """Preset ``codex``'s options under the caller's (theirs win; a
    ``host_alias`` they give is merged over the preset's)."""
    out = {"sandbox": "none"}
    if model_id and str(model_id).strip():
        out["host_alias"] = {"codex": str(model_id).strip()}
    given = {} if options is None else (
        dict(options) if isinstance(options, dict) else options)
    if not isinstance(given, dict):
        return given  # _fields refuses it
    alias = given.pop("host_alias", None)
    out.update(given)
    if isinstance(alias, dict):
        out["host_alias"] = dict(out.get("host_alias") or {}, **alias)
    elif alias is not None:
        out["host_alias"] = alias  # check_host_alias refuses it
    return out


def update(conn, name, **fields):
    """Change fields (``models.FIELDS``); disabling a model in use is
    refused like removing it."""
    get(conn, name)
    fields = _fields(fields)
    return view(conn, models.update_model(conn, name, **fields))


def set_enabled(conn, name, enabled):
    return update(conn, name, enabled=bool(enabled))


def remove(conn, name):
    """Delete a model and its stored key. Refused (ValueError) while a
    project or squad uses it."""
    get(conn, name)
    users = models.model_users(conn, name)
    if users["projects"] or users["squads"]:
        models.delete_model(conn, name)  # raises the in-use error
    removed_key = store(conn).delete_key(name)
    gone = models.delete_model(conn, name)
    out = view(conn, gone)
    out.update(has_key=False, key_hint="", key_deleted=removed_key)
    return out


def set_key(conn, name, key):
    """Store ``key`` for model ``name``; returns the model view."""
    get(conn, name)
    key = secrets_store.check_key(key)
    s = store(conn)
    s.set_key(name, key)
    m = models.set_key_state(conn, name, True, secrets_store.key_hint(key))
    out = view(conn, m)
    out["backend"] = s.backend_name
    return out


def clear_key(conn, name):
    """Delete model ``name``'s stored key (if any)."""
    get(conn, name)
    s = store(conn)
    removed = s.delete_key(name)
    m = models.set_key_state(conn, name, False, "")
    out = view(conn, m)
    out.update(backend=s.backend_name, key_deleted=removed)
    return out


def resolve_key(conn, name):
    """Model ``name``'s API key, or None: the environment variable named by
    its ``api_key_env`` when that is set and non-empty, else the key in the
    secret store. KeyError for an unknown model. Pass it to a child process
    through its environment, never its argv."""
    key, _ = _resolve(conn, get(conn, name))
    return key


def _resolve(conn, m):
    env = m.get("api_key_env") or ""
    if env and os.environ.get(env, "").strip():
        return os.environ[env].strip(), "env:%s" % env
    if m.get("has_key"):
        key = store(conn).get_key(m["name"])
        if key:
            return key, "stored"
    return None, None


# ---------------------------------------------------------------- test

_REDIRECTS = []


def _same_origin_redirects():
    """The redirect handler class that refuses another host (made on first
    use, with urllib.request)."""
    if not _REDIRECTS:
        import urllib.error
        import urllib.request

        class _SameOriginRedirects(urllib.request.HTTPRedirectHandler):
            max_redirections = 3

            def redirect_request(self, req, fp, code, msg, headers, newurl):
                old = urllib.parse.urlsplit(req.full_url)
                new = urllib.parse.urlsplit(urllib.parse.urljoin(
                    req.full_url, newurl))
                if (old.scheme, old.hostname, old.port) != \
                        (new.scheme, new.hostname, new.port):
                    raise urllib.error.HTTPError(
                        req.full_url, code, "redirect to another host refused",
                        headers, fp)
                return super().redirect_request(req, fp, code, msg, headers,
                                                newurl)

        _REDIRECTS.append(_SameOriginRedirects)
    return _REDIRECTS[0]


def _is_loopback(host):
    if host in ("localhost",):
        return True
    try:
        import ipaddress
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _opener(url):
    import urllib.request
    handlers = [_same_origin_redirects()()]
    if _is_loopback(urllib.parse.urlsplit(url).hostname or ""):
        handlers.append(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers)


def _short(text, key, limit=200):
    text = " ".join(str(text).split())
    text = secrets_store.redact(text, key) if key else text
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _error_detail(body, key):
    """A short message from a provider's error body (JSON ``error.message``
    or ``error``/``message``; else nothing), with the key redacted."""
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except ValueError:
        return None
    msg = None
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            msg = err.get("message") or err.get("type")
        elif isinstance(err, str):
            msg = err
        msg = msg or data.get("message")
    return _short(msg, key, 160) if isinstance(msg, str) and msg else None


def test_model(conn, name, timeout=None):
    """Check model ``name``: returns ``{model, provider, ok, status, error,
    key_source, model_listed, url, note}`` (never the key).

    * ``agent`` runner (the seeded Claude models): nothing to call; ok.
    * ``command``: ok if the runner executable (the first element of
      ``options.command``, an argv list or a string) is on PATH.
    * HTTP providers: ``GET {base_url}/models`` (Bearer for openai /
      openai-compatible; ``x-api-key`` + ``anthropic-version`` for
      anthropic), ``timeout`` seconds, http/https only, redirects only to
      the same origin; ``model_listed`` = whether ``model_id`` is among the
      returned ids, ``model_ids`` = those ids (sorted, at most
      ``MAX_LISTED``). A local (loopback) server may need no key.
    """
    if timeout is None:
        timeout = TEST_TIMEOUT
    m = get(conn, name)
    out = {"model": name, "provider": m["provider"], "ok": False,
           "status": None, "error": None, "key_source": None,
           "model_listed": None, "url": None, "note": None}
    if not m["enabled"]:
        out["note"] = "model is disabled"
    if m["runner"] == "agent":
        out.update(ok=True, note="runs through the host's sub-agent tool; "
                                 "no API call to test")
        return out
    if m["provider"] == "command":
        opt = (m.get("options") or {}).get("command")
        if isinstance(opt, list):  # an argv template (pm worker launch)
            exe = opt[0] if opt and isinstance(opt[0], str) else ""
        else:
            cmd = opt if isinstance(opt, str) and opt.strip() else ""
            try:
                exe = shlex.split(cmd)[0] if cmd else ""
            except ValueError:
                exe = ""
        if not exe:
            out["error"] = ("no runner command set (--option "
                            "'command=[\"my-agent\", \"{brief_file}\"]')")
        elif shutil.which(exe) is None:
            out["error"] = "runner executable %r not found on PATH" % exe
        else:
            out.update(ok=True, note="runner %s" % shutil.which(exe))
        return out
    key, source = _resolve(conn, m)
    out["key_source"] = source
    try:
        return _http_test(m, key, timeout, out)
    finally:
        key = None


def _http_test(m, key, timeout, out):
    import http.client
    import socket
    import urllib.error
    import urllib.request
    base = (m["base_url"] or DEFAULT_BASE.get(m["provider"], "")).rstrip("/")
    if not base:
        out["error"] = "no base URL set (--base-url)"
        return out
    try:
        _check_base_url(base)
    except ValueError as e:
        out["error"] = str(e)
        return out
    url = base + "/models"
    out["url"] = url
    host = urllib.parse.urlsplit(url).hostname or ""
    if key is None and not _is_loopback(host):
        env = m.get("api_key_env")
        out["error"] = ("no API key: run `pm model set-key %s`%s"
                        % (m["name"], " or set %s" % env if env else ""))
        return out
    headers = {"Accept": "application/json", "User-Agent": "claude-pm"}
    if m["provider"] == "anthropic":
        headers["anthropic-version"] = ANTHROPIC_VERSION
        if key:
            headers["x-api-key"] = key
    elif key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with _opener(url).open(req, timeout=timeout) as resp:
            out["status"] = resp.status
            body = resp.read(MAX_RESPONSE + 1)
    except urllib.error.HTTPError as e:
        out["status"] = e.code
        try:
            body = e.read(16 * 1024)
        except Exception:
            body = b""
        finally:
            e.close()
        detail = _error_detail(body, key)
        out["error"] = "HTTP %d%s" % (e.code, ": " + detail if detail else
                                      (" " + _short(e.reason, key, 80)
                                       if e.reason else ""))
        return out
    except urllib.error.URLError as e:
        reason = e.reason
        if isinstance(reason, (socket.timeout, TimeoutError)):
            out["error"] = "timed out after %g s" % timeout
        else:
            out["error"] = "can't connect: %s" % _short(
                getattr(reason, "strerror", None) or reason, key, 120)
        return out
    except (socket.timeout, TimeoutError):
        out["error"] = "timed out after %g s" % timeout
        return out
    except (OSError, ValueError, http.client.HTTPException) as e:
        out["error"] = "request failed: %s" % type(e).__name__
        return out
    if len(body) > MAX_RESPONSE:
        out["error"] = "response larger than %d bytes" % MAX_RESPONSE
        return out
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        out["error"] = "HTTP %d but the response is not JSON" % out["status"]
        return out
    items = data.get("data") if isinstance(data, dict) else None
    if items is None and isinstance(data, dict):
        items = data.get("models")  # some local servers
    ids = [i.get("id") or i.get("name") for i in items or []
           if isinstance(i, dict)]
    out["ok"] = True
    out["model_listed"] = m["model_id"] in ids
    out["models_seen"] = len(ids)
    # The ids themselves (sorted, at most MAX_LISTED) for the board's
    # "Fetch models" list; older clients ignore the key.
    out["model_ids"] = sorted({i for i in ids if isinstance(i, str) and
                               0 < len(i) <= 200})[:MAX_LISTED]
    return out
