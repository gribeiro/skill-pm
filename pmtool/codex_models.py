"""Codex says which models to register: ``pm model discover codex``
(docs/spikes/mixed-model-routing.md, section 2.1; build task 9). The
user's words: "make codex register their models, he knows better than
us". Standard library only.

* **The list** (:func:`catalog`): ``codex debug models``, the catalog
  Codex itself chooses from, refreshed for the user's login; it runs no
  model and costs nothing. When it fails, ``codex debug models --bundled``
  (the catalog shipped with the binary, offline). Both run the way the
  login check does (:func:`pmtool.codex_preflight._run`: the binary
  :func:`pmtool.agent_guard.which` approved, a timeout of
  :data:`TIMEOUT` seconds, stdin closed, an empty working folder, its own
  session killed afterwards); ``codex exec`` is never started. ``debug``
  is an undocumented subcommand, so the output is read defensively
  (:func:`parse`): anything but a ``models`` list holding objects with a
  string ``slug`` is :data:`NO_LIST`, never a traceback; unknown fields
  are ignored.
* **Against the registry** (:func:`compare`): each catalog model is
  ``new``, ``registered`` (a model on the ``codex`` runner has the slug as
  its model id), ``taken`` (its name is another model's) or ``invalid``
  (the registry's name rule refuses it); registered ``codex`` models whose
  model id the catalog lacks are ``missing``.
* **Registering** (:func:`register`): each ``new`` one, with the ``codex``
  preset's fields and ``options.discovered``. It never removes, renames,
  disables or overwrites a model, including one it registered earlier.
* **Verified** (:func:`mark_verified`): ``pmtool/worker_runtime.refresh``
  calls it when a run exits 0; until then the model shows
  :data:`UNVERIFIED`.
"""

import json
import re

TIMEOUT = 30            # seconds each `codex debug models` may take
MAX_OUTPUT = 32 * 1024 * 1024
REFRESHED = "codex debug models"
BUNDLED = "codex debug models --bundled"
NO_LIST = "Codex did not give a model list"
UNVERIFIED = "unverified: from Codex's catalog, no run yet"
VERIFIED = "verified: a run succeeded"
NOT_IN = "not in Codex's catalog"
IN = "in Codex's catalog"
HINT = "Register the new ones: pm model discover codex --register"
_NAME_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f​-‏‪-‮"
                      r"⁦-⁩﻿]")
DISPLAY_CAP = 60


# ---------------------------------------------------------------- the list

def _clean(text, cap=DISPLAY_CAP):
    """Codex's display name as one plain line of at most ``cap``
    characters (it is Codex's text, not ours), or None."""
    if not isinstance(text, str):
        return None
    text = " ".join(_CONTROL.sub(" ", text).split())
    if len(text) > cap:
        text = text[:cap - 1] + "…"
    return text or None


def parse(text):
    """The catalog in ``text`` (``codex debug models``' output) as a list
    of ``{slug, display_name, priority, visibility}`` in Codex's
    ``priority`` order (none last, then as listed), or None when it is no
    list. Unknown fields and entries without a string slug are skipped."""
    if not isinstance(text, str) or not text.strip() or \
            len(text) > MAX_OUTPUT:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    rows = data.get("models") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return None
    out, seen = [], set()
    for item in rows:
        if not isinstance(item, dict):
            continue
        slug = item.get("slug")
        if not isinstance(slug, str) or not slug.strip() or \
                slug.strip() in seen:
            continue
        slug = slug.strip()
        seen.add(slug)
        prio = item.get("priority")
        if isinstance(prio, bool) or not isinstance(prio, (int, float)):
            prio = None
        vis = item.get("visibility")
        out.append({"slug": slug,
                    "display_name": _clean(item.get("display_name")),
                    "priority": prio,
                    "visibility": vis if isinstance(vis, str) else None})
    if not out:
        return None
    order = {id(m): i for i, m in enumerate(out)}
    out.sort(key=lambda m: (m["priority"] is None,
                            m["priority"] if m["priority"] is not None else 0,
                            order[id(m)]))
    return out


def shown(m, everything=False):
    """Is catalog model ``m`` listed? Codex's ``list`` ones (and one with
    no visibility); ``hide`` ones, Codex's internal models, only with
    ``--all``."""
    return everything or m["visibility"] in ("list", None)


def program():
    """The codex program pm may start (an approved path), or None when it
    is not on PATH; :class:`pmtool.agent_guard.Refused` when the guard
    says no."""
    from pmtool import agent_guard, worker_runtime
    return agent_guard.which(worker_runtime.codex_bin(), "PM_CODEX_BIN")


def version(exe):
    """``0.172.0`` from ``codex --version``'s first line, or None."""
    from pmtool import codex_preflight
    rc, first = codex_preflight._run([exe, "--version"], None,
                                     codex_preflight.VERSION_TIMEOUT, True)
    if rc != 0 or not first:
        return None
    return _clean(first.split()[-1], 40)


def _ask(exe, extra):
    """``(models or None, why)`` from ``codex debug models`` + ``extra``."""
    from pmtool import codex_preflight
    rc, out = codex_preflight._run([exe, "debug", "models"] + extra, None,
                                   TIMEOUT, True, whole=True)
    if rc is None:
        return None, out
    if rc != 0:
        return None, "exited %d" % rc
    models = parse(out)
    return models, (None if models is not None else
                    "gave no model list")


def catalog(exe):
    """``{models, source, from, why}`` from the codex at ``exe``:
    ``source`` is ``refreshed`` or ``bundled``, ``models`` None (and
    ``source`` None) when neither gave a list; ``why`` says what failed."""
    models, why = _ask(exe, [])
    if models is not None:
        return {"models": models, "source": "refreshed", "from": REFRESHED,
                "why": None}
    models, why2 = _ask(exe, ["--bundled"])
    if models is not None:
        return {"models": models, "source": "bundled", "from": BUNDLED,
                "why": "`%s` %s" % (REFRESHED, why)}
    return {"models": None, "source": None, "from": None,
            "why": "`%s` %s; `%s` %s" % (REFRESHED, why, BUNDLED, why2)}


# ---------------------------------------------------------------- registry

def on_codex(m):
    """Does model row ``m`` run on the ``codex`` runner (set, or empty
    for an OpenAI provider, as ``worker_runtime.runner_kind`` reads it)?"""
    runner = m.get("runner") or {"openai": "codex", "openai-compatible":
                                 "codex"}.get(m.get("provider"))
    return runner == "codex"


def discovered(m):
    """``options.discovered`` of model row ``m`` when it is an object."""
    d = (m.get("options") or {}).get("discovered")
    return d if isinstance(d, dict) else None


def verified_text(m):
    """:data:`UNVERIFIED` or :data:`VERIFIED` for a discovered model, else
    None."""
    d = discovered(m)
    if d is None:
        return None
    return VERIFIED if d.get("verified") is True else UNVERIFIED


def _why_invalid(slug):
    if not _NAME_RE.match(slug):
        return ("not a model name (1-64 letters, digits, '.', '_', ':' "
                "or '-')")
    return None


def compare(rows, models, everything=False):
    """Catalog ``models`` against registry ``rows``: ``(listed,
    missing)``. ``listed``: the shown catalog models, each with ``state``
    and ``name`` (the registered model's name, the name taken, or the slug
    a ``new`` one gets) and, for some, ``why`` and ``verified``;
    ``missing``: ``{name, model_id}`` of ``codex`` models whose model id
    is in none of the catalog's models (hidden ones included)."""
    by_name = {m["name"]: m for m in rows}
    by_id = {}
    for m in rows:
        if on_codex(m) and m.get("model_id"):
            by_id.setdefault(m["model_id"], []).append(m)
    listed = []
    for c in models:
        if not shown(c, everything):
            continue
        row = dict(c)
        mine = by_id.get(c["slug"])
        if mine:
            first = mine[0]
            row.update(state="registered", name=first["name"],
                       names=[m["name"] for m in mine],
                       verified=verified_text(first))
        elif c["slug"] in by_name:
            row.update(state="taken", name=c["slug"],
                       why="exists, not changed")
        elif _why_invalid(c["slug"]):
            row.update(state="invalid", name=None,
                       why=_why_invalid(c["slug"]))
        else:
            row.update(state="new", name=c["slug"])
        listed.append(row)
    slugs = {c["slug"] for c in models}
    missing = [{"name": m["name"], "model_id": m["model_id"]}
               for m in rows if on_codex(m) and m.get("model_id") and
               m["model_id"] not in slugs]
    return listed, missing


def register(conn, listed, source_from, codex_version):
    """Add each ``new`` model of ``listed`` (from :func:`compare`); a name
    taken meanwhile, or one the registry refuses, turns its row ``taken``
    or ``invalid``, and each one added ``registered``. Returns the names
    added, in ``listed``'s order."""
    from pmtool import db, model_registry
    added = []
    for row in listed:
        if row["state"] != "new":
            continue
        options = {"discovered": {
            "from": source_from, "codex": codex_version, "at": db.now(),
            "display_name": row.get("display_name"), "verified": False}}
        try:
            model_registry.add(conn, row["slug"], model_id=row["slug"],
                               preset="codex", options=options)
        except ValueError as e:
            if "already exists" in str(e):
                row.update(state="taken", why="exists, not changed")
            else:
                row.update(state="invalid", name=None,
                           why=" ".join(str(e).split())[:200])
            continue
        row.update(state="registered", name=row["slug"],
                   names=[row["slug"]], verified=UNVERIFIED)
        added.append(row["slug"])
    return added


def mark_verified(conn, name):
    """A run on model ``name`` exited 0: set ``discovered.verified`` and
    ``verified_at`` (one ``update_model``) when it was discovered and not
    yet verified. Returns True when it changed."""
    from pmtool import db, models
    if not name:
        return False
    m = models.get_model(conn, name)
    d = discovered(m) if m is not None else None
    if d is None or d.get("verified") is True:
        return False
    opts = dict(m["options"])
    opts["discovered"] = dict(d, verified=True, verified_at=db.now())
    models.update_model(conn, name, options=opts)
    return True


def in_catalog(model_id):
    """For ``pm model test``: ``(True | False | None, why)``: is
    ``model_id`` in Codex's catalog (None: no list, or no codex)."""
    try:
        exe = program()
    except Exception as e:  # the guard's refusal: no list, said why
        return None, str(e)
    if exe is None:
        return None, "the codex program is not on PATH"
    cat = catalog(exe)
    if cat["models"] is None:
        return None, cat["why"]
    return model_id in {c["slug"] for c in cat["models"]}, cat["source"]


def first_name(listed):
    """The name task 3 of a host trial goes to: the first ``new`` or
    ``registered`` row of :func:`compare`'s list (Codex's priority
    order), or None."""
    for row in listed:
        if row["state"] in ("new", "registered"):
            return row["name"]
    return None


def first_from_codex():
    """For ``scripts/host_trial.sh --dry-run``, which writes nothing: the
    slug :func:`first_name` picks from the codex catalog against an empty
    registry, or None when there is no codex or no list."""
    try:
        exe = program()
    except Exception:  # the guard's refusal: no list
        return None
    if exe is None:
        return None
    cat = catalog(exe)
    if cat["models"] is None:
        return None
    return first_name(compare([], cat["models"])[0])
