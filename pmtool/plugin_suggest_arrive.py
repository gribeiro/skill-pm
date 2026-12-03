"""A plugin built from a plugin suggestion arrives disabled: ``pm merge``
of the task that Create filed records that it arrived, and nothing more.
The design is ``docs/spikes/plugin-suggestions.md``, sections 7 and 9.

* :func:`after_merge` runs after ``pm merge`` (and each task of a merge
  train) has merged a task whose ``task_add`` event names a suggestion
  (``{"suggestion": ID}``, written by
  :mod:`pmtool.plugin_suggest_answers`). It reads
  ``.pm/plugins/<plugin>/`` from the merge commit with ``git ls-tree``
  and ``git cat-file`` (bytes only: the manifest is parsed as JSON, no
  file of the plugin is checked out, imported or run, and no git filter
  or hook runs on ``cat-file``). Found: one ``plugin_suggestion`` event
  ``{action: "arrived", id, plugin, version, digest, task}`` on no task,
  the digest as :func:`pmtool.plugins.state.digest` would compute it on
  the merged folder (None when the tree holds a symlink or a submodule,
  or more than the 2 MiB a digest pins). Not found: a ``warning:`` line
  and no event. It never refuses or fails the merge.
* Nothing is registered: no ``plugins.enabled`` record and no
  ``plugins.disabled`` entry are written. A project plugin that nobody
  enabled is ``available`` in ``pm plugin list`` and never mounts; only
  the user enables it (``pm plugin enable NAME`` at a terminal, which
  refuses every agent: :mod:`pmtool.plugin_trust`).
* The user is told once: the Activity feed's sentence for the event
  ("The plugin NAME arrived; it is not enabled",
  ``pmtool/static/plugin-suggest-feed.js``), the suggestion's state in
  ``pm insights plugins`` and on the Insights page (the folded answer's
  ``arrived``, with :func:`enabled_info`), and Settings' block of
  plugins built from a suggestion (:func:`arrived_list`,
  ``GET /api/plugin-suggestions/<project>/arrived``). A second merge of
  the same task with the same folder records nothing new.
* A merge into a squad branch (``pm merge --into squad/NAME``) records
  nothing: the plugin is not on the base branch yet.

Standard library only; no model."""

import json
import re
import subprocess

from pmtool import db

EVENT = "plugin_suggestion"
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")   # manifest.NAME_RE
VERSION_RE = re.compile(r"^\d+(?:\.\d+)*$")        # manifest.VERSION_RE
MANIFEST = "pm-plugin.json"                        # manifest.FILENAME
MAX_MANIFEST_BYTES = 64 * 1024                     # manifest's limit
MAX_DIGEST_BYTES = 2 * 1024 * 1024                 # state's limit
GIT_TIMEOUT = 30


# ---------------------------------------------------------------- reading

def suggestion_of(conn, project, task):
    """The suggestion id the task's ``task_add`` event names, else None."""
    if not task or not task.get("id"):
        return None
    row = conn.execute(
        "SELECT data FROM events WHERE project = ? AND task_id = ? AND"
        " kind = 'task_add' ORDER BY id DESC LIMIT 1",
        (project, task["id"])).fetchone()
    try:
        d = json.loads(row[0]) if row and row[0] else {}
    except ValueError:
        return None
    sid = d.get("suggestion") if isinstance(d, dict) else None
    return sid if isinstance(sid, str) and sid.strip() else None


def _answers(conn, project):
    out = []
    for r in conn.execute("SELECT id, ts, data FROM events WHERE project = ?"
                          " AND kind = ? ORDER BY id", (project, EVENT)):
        try:
            d = json.loads(r[2])
        except (TypeError, ValueError):
            continue
        if isinstance(d, dict):
            out.append((r[0], r[1], d))
    return out


def plugin_of(conn, project, sid, slug):
    """The plugin name Create recorded for ``sid`` and the task ``slug``
    (its ``create`` event's ``plugin``), else the slug without
    ``plugin-``; None when that is not a plugin name."""
    name = None
    for _, _, d in _answers(conn, project):
        if d.get("action") == "create" and d.get("id") == sid and \
                d.get("task") == slug and d.get("plugin"):
            name = d["plugin"]
    if name is None and slug.startswith("plugin-"):
        name = slug[len("plugin-"):]
    return name if isinstance(name, str) and NAME_RE.match(name) else None


def _git(repo, args, data=None):
    p = subprocess.run(["git", "-C", str(repo)] + list(args), input=data,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=GIT_TIMEOUT)
    if p.returncode != 0:
        raise RuntimeError("git %s failed: %s" % (
            args[0], p.stderr.decode("utf-8", "replace").strip()))
    return p.stdout


def _blobs(repo, shas):
    """``{sha: bytes}`` for blob ``shas`` through one ``git cat-file
    --batch`` (no textconv, no filter)."""
    if not shas:
        return {}
    out = _git(repo, ["cat-file", "--batch"],
               "".join(s + "\n" for s in shas).encode())
    blobs, i = {}, 0
    for sha in shas:
        nl = out.index(b"\n", i)
        head = out[i:nl].split()
        if len(head) != 3 or head[1] != b"blob":
            raise RuntimeError("git cat-file: %s is not a blob" % sha)
        size = int(head[2])
        blobs[sha] = out[nl + 1:nl + 1 + size]
        i = nl + 1 + size + 1
    return blobs


def _skipped(rel):
    """What :func:`pmtool.plugins.state.digest` leaves out: a file whose
    name starts with a dot, and anything under a folder that does or is
    named ``__pycache__``."""
    parts = rel.split("/")
    return parts[-1].startswith(".") or any(
        p == "__pycache__" or p.startswith(".") for p in parts[:-1])


def read_tree(repo, rev, name):
    """``.pm/plugins/<name>/`` at commit ``rev`` of ``repo``, from git's
    objects only: ``{manifest: bytes or None, digest, files, why}``.
    ``digest`` is what :func:`pmtool.plugins.state.digest` gives for the
    folder checked out (None, with ``why``, for a symlink, a submodule or
    over 2 MiB). RuntimeError when git fails."""
    import hashlib
    prefix = ".pm/plugins/%s/" % name
    raw = _git(repo, ["ls-tree", "-r", "-l", "-z", "--full-tree", rev, "--",
                      prefix])
    entries, why = [], None
    for item in raw.split(b"\0"):
        if not item:
            continue
        meta, _, path = item.partition(b"\t")
        mode, kind, sha, size = meta.decode().split()
        rel = path.decode("utf-8", "surrogateescape")[len(prefix):]
        if kind != "blob" or mode == "120000":
            why = why or ("it holds a symlink or a submodule (%s)" % rel)
            continue
        entries.append((rel, sha, int(size)))
    files = sorted((e for e in entries if not _skipped(e[0])),
                   key=lambda e: e[0])
    top = [e for e in entries if e[0] == MANIFEST]
    total = sum(e[2] for e in files)
    if total > MAX_DIGEST_BYTES:
        why = why or "it holds more than %d bytes" % MAX_DIGEST_BYTES
    wanted = [e[1] for e in top if e[2] <= MAX_MANIFEST_BYTES]
    if why is None:
        wanted += [e[1] for e in files]
    blobs = _blobs(repo, sorted(set(wanted)))
    digest = None
    if why is None:
        h = hashlib.sha256()
        for rel, sha, _ in files:
            data = blobs[sha]
            h.update(rel.encode("utf-8", "surrogateescape") + b"\0")
            h.update(str(len(data)).encode() + b"\0")
            h.update(data)
        digest = "sha256:" + h.hexdigest()
    manifest = None
    if top:
        manifest = blobs.get(top[0][1], b"")
    return {"manifest": manifest if top else None, "digest": digest,
            "files": len(entries), "why": why}


def _version(manifest):
    """The manifest's version (only a dotted number), and what is wrong
    with the manifest, read as JSON and nothing else."""
    if len(manifest) > MAX_MANIFEST_BYTES:
        return None, "its %s is larger than %d bytes" % (MANIFEST,
                                                         MAX_MANIFEST_BYTES)
    try:
        raw = json.loads(manifest.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, "its %s is not valid JSON" % MANIFEST
    if not isinstance(raw, dict):
        return None, "its %s is not a JSON object" % MANIFEST
    v = raw.get("version")
    return (v if isinstance(v, str) and VERSION_RE.match(v) else None), None


# ---------------------------------------------------------------- merging

def _already(conn, project, sid, digest):
    for _, _, d in _answers(conn, project):
        if d.get("action") == "arrived" and d.get("id") == sid and \
                d.get("digest") == digest:
            return True
    return False


def enable_command(name):
    return "pm plugin enable %s" % name


def after_merge(conn, project, task, merge_sha, repo, into=None):
    """After ``pm merge`` merged ``task`` as ``merge_sha`` in ``repo``:
    None when the task was not built from a suggestion, else ``{task, id,
    plugin, action, text, warn}`` with ``action`` ``arrived`` (one event
    logged, its ``event`` id), ``known`` (the same folder arrived
    before), ``missing`` (no manifest in the merge: a warning), ``squad``
    (merged into ``into``, a squad branch: nothing recorded) or
    ``error``. Writes no ``plugins.*`` pref and runs nothing from the
    plugin's folder. Never raises."""
    from pmtool import ref_fence
    try:
        sid = suggestion_of(conn, project, task)
    except Exception:  # noqa: BLE001 - never stops a merge
        return None
    if sid is None:
        return None
    slug = task["slug"]
    shown = ref_fence.ident(sid, user=False)
    out = {"task": slug, "id": sid, "plugin": None, "warn": False}
    try:
        name = plugin_of(conn, project, sid, slug)
        out["plugin"] = name
        if name is None:
            return dict(out, action="missing", warn=True, text=(
                "task %s was built from plugin suggestion %s but names no "
                "plugin; nothing is recorded as arrived" % (slug, shown)))
        if into:
            return dict(out, action="squad", text=(
                "plugin %s (plugin suggestion %s) is on %s, not on the base "
                "branch: nothing is recorded as arrived" % (
                    name, shown, ref_fence.ident(into, user=False))))
        tree = read_tree(repo, merge_sha, name)
        if tree["manifest"] is None:
            return dict(out, action="missing", warn=True, text=(
                "task %s was built from plugin suggestion %s but no "
                ".pm/plugins/%s/%s is in the merge" % (slug, shown, name,
                                                       MANIFEST)))
        version, problem = _version(tree["manifest"])
        out.update(version=version, digest=tree["digest"])
        notes = [p for p in (problem, tree["why"] and (
            "no digest: %s" % tree["why"])) if p]
        tail = ("; it is not enabled: the user reads .pm/plugins/%s/ and "
                "runs %s in a terminal in the repository" % (
                    name, enable_command(name)))
        if notes:
            tail += " (%s)" % "; ".join(notes)
        if _already(conn, project, sid, tree["digest"]):
            return dict(out, action="known", text=(
                "plugin %s (plugin suggestion %s) arrived before with the "
                "same files%s" % (name, shown, tail)))
        data = {"action": "arrived", "id": sid, "plugin": name,
                "version": version, "digest": tree["digest"], "task": slug}
        out["event"] = db.log_event(conn, project, EVENT, None, data)
        return dict(out, action="arrived", text=(
            "plugin %s%s arrived from plugin suggestion %s%s" % (
                name, " %s" % version if version else "", shown, tail)))
    except Exception as e:  # noqa: BLE001 - reported, never fatal
        return dict(out, action="error", warn=True, text=(
            "couldn't record whether the plugin of task %s (plugin "
            "suggestion %s) arrived: %s" % (slug, shown, " ".join(
                str(e).split())[:300])))


def note(ctx, task, data, lines):
    """``pm merge``'s hook: :func:`after_merge` for ``task`` from the
    merge's ``data``, kept in ``data["plugin_arrived"]`` (only for a task
    built from a suggestion) and said in one line of ``lines``. Never
    raises."""
    try:
        sha = data.get("merge_sha") or data.get("sha")
        if not sha:
            return None
        res = after_merge(ctx.conn, ctx.project, task, sha,
                          data.get("repo") or ctx.repo_root(),
                          into=data.get("into"))
    except Exception:  # noqa: BLE001 - never stops a merge
        return None
    if res is not None:
        data["plugin_arrived"] = res
        lines.append(("warning: " if res["warn"] else "") + res["text"])
    return res


# ---------------------------------------------------------------- state

def enabled_info(conn, name):
    """Whether the user enabled the project plugin ``name``: None, or
    ``{at, digest}`` from its ``plugins.enabled`` record (origin
    ``project``; read only, from the open connection)."""
    from pmtool.plugins import state
    if not name:
        return None
    st = state.read_conn(conn)
    rec = st.enabled.get(name)
    if not rec or rec.get("origin") != "project" or st.is_disabled(name):
        return None
    return {"at": rec.get("enabled_at"), "digest": rec.get("digest")}


def arrived_list(conn, project):
    """The plugins built from this project's suggestions that arrived,
    newest first: ``[{id, plugin, task, version, digest, arrived_at,
    kind, detector, enabled}]``, ``enabled`` from :func:`enabled_info`
    (None until the user enables it). Only suggestions whose answer is
    still Create (an Undo drops it)."""
    from pmtool import plugin_suggest as ps
    events = [{"id": i, "ts": t, "data": json.dumps(d)}
              for i, t, d in _answers(conn, project)]
    out = []
    for sid, a in ps.fold(events).items():
        arr = a.get("arrived")
        if a.get("answer") != "create" or not arr or not a.get("plugin"):
            continue
        out.append({"id": sid, "plugin": a["plugin"], "task": arr.get("task")
                    or a.get("task"), "version": arr.get("version"),
                    "digest": arr.get("digest"), "arrived_at": arr.get("at"),
                    "kind": a.get("kind"), "detector": a.get("detector"),
                    "enabled": enabled_info(conn, a["plugin"])})
    out.sort(key=lambda r: (r["arrived_at"] or "", r["id"]), reverse=True)
    return out
