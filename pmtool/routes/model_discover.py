"""``/api/model-discover/codex``: Settings > Models' "Find Codex's
models" (``pm model discover codex [--register]`` from the board; build
task 9 of docs/spikes/mixed-model-routing.md, section 2.1), and the codex
branch of ``POST /api/models/<name>/test``.

* **Listing** (``POST model-discover/codex``, body ``{all?}``) and
  **registering** (``POST model-discover/codex/register``, body ``{names,
  all?}``) answer with the CLI's own ``--json`` shape
  (:func:`pmtool.model_discover_cli.cmd_discover`): ``{codex, version,
  source, models: [{slug, display_name, priority, visibility, state, name,
  why?}], registered, missing, why?, error?}``, plus ``summary`` (the
  CLI's first line) and each model's ``text`` (its CLI state words). Both
  are POSTs, so the page token is needed: a page on another site can't
  make the server start ``codex``.
* Registering is the user acting (a board write carries the page token);
  ``--register``'s PM-only rule in pmtool/pm_gate.py is about agent
  sessions at a terminal. It adds only the ``new`` models among ``names``
  (the ones the user confirmed), through :func:`pmtool.codex_models.
  register`: never a change to an existing model, unverified until a run
  on it exits 0. The catalog is asked again, never taken from the page.
* **Codex runs the way the CLI runs it**: :func:`pmtool.codex_models.
  program` (the agent guard: a refusal is the answer's ``error``), then
  :func:`pmtool.codex_preflight._run` (a timeout, stdin closed, an empty
  folder, its own session killed afterwards; ``codex exec`` never starts).
* **This computer only** (``pmtool.lan_rules.LOOPBACK_ONLY``): both
  start the codex program and register models that run with the user's
  full access, so a device on the network gets 403.
* **A slow Codex never holds the server**: the board server answers each
  request on its own thread, and this one opens no database connection
  until Codex has answered. When ``codex debug models`` takes 30 seconds
  it is killed (:data:`pmtool.codex_models.TIMEOUT`) and the bundled
  catalog is asked (30 seconds more at most), so the answer comes within
  about 80 seconds (``codex --version`` has 20) while every other request
  is served. One discovery at a time: a second one meanwhile gets 409
  (:data:`BUSY`).
"""

import threading

from pmtool import agent_guard, codex_models as cm
from pmtool.routes import HTTPError, route

def _this_computer(req):
    # pmtool.lan_rules.LOOPBACK_ONLY: never a device on the network.
    from pmtool import lan_rules
    lan_rules.loopback_only(req, lan_rules.DISCOVER_TEXT)


BUSY = ("Codex is already being asked for its models; wait for that "
        "answer")
_ONE = threading.Lock()


def _all(body):
    value = body.get("all", False)
    if not isinstance(value, bool):
        raise HTTPError(400, "field 'all' must be true or false",
                        field="all")
    return value


def _names(body):
    names = body.get("names")
    if not isinstance(names, list) or not names or not all(
            isinstance(n, str) and n.strip() for n in names) or \
            len(names) > 500:
        raise HTTPError(400, "field 'names' must be a list of the model "
                        "names to register", field="names")
    return {n.strip() for n in names}


def _check(body, allowed):
    extra = sorted(set(body) - set(allowed))
    if extra:
        raise HTTPError(400, "unknown field %r" % extra[0], field=extra[0])


def discover(req, everything, names=None):
    """The CLI's data for ``pm model discover codex [--all]`` and, with
    ``names``, ``--register`` limited to those names."""
    from pmtool import model_discover_cli as mdc
    from pmtool import models, worker_runtime
    data = {"codex": None, "version": None, "source": None, "models": [],
            "registered": [], "missing": []}
    try:
        exe = cm.program()
    except agent_guard.Refused as e:
        data.update(error=str(e), summary="%s: %s" % (cm.NO_LIST, e))
        return data
    if exe is None:
        data["error"] = "the codex program is not on PATH (%s)" % \
            worker_runtime.codex_bin()
        data["summary"] = "%s: %s" % (cm.NO_LIST, data["error"])
        return data
    data["codex"] = str(exe)
    ver = data["version"] = cm.version(exe)
    cat = cm.catalog(exe)
    if cat["models"] is None:
        data.update(error=cm.NO_LIST, why=cat["why"],
                    summary="Codex %s (%s): %s (%s)" % (
                        ver or "(version unknown)", exe, cm.NO_LIST,
                        cat["why"]))
        return data
    # Only now the database: nothing was held while Codex answered.
    listed, missing = cm.compare(models.list_models(req.conn), cat["models"],
                                 everything)
    added = []
    if names is not None:
        chosen = [r for r in listed if r["state"] == "new" and
                  r["slug"] in names]
        added = cm.register(req.conn, chosen, cat["from"], ver)
    out = []
    for row in listed:
        one = mdc._out(row)
        one["text"] = mdc._state_text(row)
        out.append(one)
    data.update(source=cat["source"], models=out, registered=added,
                missing=missing,
                summary=mdc._header(exe, ver, cat, len(listed)))
    if cat["source"] == "bundled":
        data["why"] = cat["why"]
    return data


def _once(fn):
    if not _ONE.acquire(blocking=False):
        raise HTTPError(409, BUSY)
    try:
        return fn()
    finally:
        _ONE.release()


@route("POST", "model-discover/codex", guard=_this_computer, doc="""{all?}: the models Codex
       lists against the registry (pm model discover codex --json, plus
       summary and each model's text); runs codex debug models, never
       codex exec; 409 while one runs""")
def list_codex(req):
    _check(req.body, ("all",))
    everything = _all(req.body)
    return _once(lambda: discover(req, everything))


@route("POST", "model-discover/codex/register", guard=_this_computer,
       doc="""{names, all?}:
       register those of names that are new in Codex's catalog (runner
       codex, sandbox none, unverified); never changes a model; the same
       answer with registered""")
def register_codex(req):
    _check(req.body, ("names", "all"))
    everything = _all(req.body)
    names = _names(req.body)
    return _once(lambda: discover(req, everything, names))


def test_codex(conn, m):
    """``POST /api/models/<name>/test`` for a model on the ``codex``
    runner, as ``pm model test`` (pmtool/model_cli.py ``_test_codex``):
    the program, its version, the login, and whether the model id is in
    Codex's catalog (``in_catalog``: true, false or null with ``catalog``
    saying why). Starts no Codex session."""
    from pmtool import codex_preflight
    try:
        r = codex_preflight.test_codex(conn, m)
    except agent_guard.Refused as e:
        return {"model": m["name"], "provider": m["provider"],
                "runner": "codex", "ok": False, "codex": None,
                "version": None, "login": None, "error": str(e),
                "note": None}
    if r["codex"] and m.get("model_id"):
        found, why = cm.in_catalog(m["model_id"])
        r["in_catalog"] = found
        r["catalog"] = why
    return r
