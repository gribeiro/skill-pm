"""The pm commands a Skill board saved job run may use, checked by pm in
the run's own pm process (docs/skill-board.md, section 4).

``cli.main`` sends every invocation that carries a saved job marker
(``PM_SKILL_RUN``, ``PM_SKILL_SEGMENT``, ``PM_SKILL_TOKEN``) here, before
the parser, plugins and global options, whatever started pm (``bin/pm``,
``python3 -m pmtool``, ``python3 -m pmtool.cli``, ``pmtool/cli.py``).
Nothing here falls back to the general CLI: an invocation either matches
one of :data:`SHAPES` exactly and the run's saved allow-list, or it is
refused with one JSON body and exit 2.

Each invocation, in one write transaction on the run's row:

1. the markers' shape (``pm_gate.check_skill``), then the run: it is
   ``running``, at the marker's segment, its command token matches the
   stored digest (constant time), no stop/limit has revoked it and no
   question or result is staged; otherwise "This saved job run is no
   longer accepting commands." and nothing is charged;
2. the attempt is charged (100 attempts, 256 KiB of arguments per run,
   both segments) and kept even when the command is then refused;
3. the exact shape, then the capability against the run's snapshot, then
   the change limit (20 per run; 10 for the triage and knowledge presets);
4. the domain write, in a savepoint, with every event it logs tagged
   ``skill_run``/``skill_segment`` (:func:`pmtool.db.attributed`).

This identifies an ordinary pm call and prevents mistakes; it is not a
security boundary: the agent runs with the user's own access and can open
the database directly or call pm without its markers. Standard library
only.
"""

import json
import os
import re
import sqlite3
import sys

from pmtool import db, pm_gate, skills, text_mask
from pmtool import skill_runtime as rt_

INACTIVE = pm_gate.SKILL_INACTIVE
DENIED = "This saved job does not allow %s."
LIMIT_ATTEMPTS = "This saved job run has used all of its pm commands."
LIMIT_CHANGES = "This saved job run has made all the changes it may make."
MAX_ATTEMPTS = 100
MAX_MUTATIONS = 20
PRESET_MUTATIONS = {"sort-triage": 10, "tidy-knowledge": 10}
MAX_ARGUMENT_BYTES = 256 << 10
TEXT_CAP = 16 << 10
ROWS = 25
CLIP = 1024
MARK = " [truncated]"
RESPONSE_BYTES = 64 << 10
MUTATING = frozenset(("triage accept", "triage duplicate", "triage add",
                      "sprint update", "kb edit", "kb add", "skill export"))
HEALTHS = ("on-track", "at-risk", "off-track")
ID = re.compile(r"[1-9][0-9]{0,17}")
NAME = re.compile(r"[A-Za-z0-9_.-]{1,32}")
KB_OFF = "Knowledge is off for this project."
SPRINT_GONE = "This run's sprint is no longer the active sprint."


class _Inactive(Exception):
    pass


class Refusal(ValueError):
    pass


def mutation_limit(builtin_key):
    return PRESET_MUTATIONS.get(builtin_key, MAX_MUTATIONS)


# ---------------------------------------------------------------- shapes

def _opt(argv, i, flag):
    """The value after ``flag`` at position ``i`` exactly."""
    if len(argv) > i + 1 and argv[i] == flag:
        return argv[i + 1]
    return None


def parse(argv):
    """``(capability, params)`` when ``argv`` (after ``pm``) is one of the
    accepted shapes exactly, else None."""
    a = list(argv)
    n = len(a)
    head = tuple(a[:2])
    if head == ("task", "list") and n in (2, 3):
        return "task list", {"sprint": a[2] if n == 3 else None}
    if head == ("task", "show") and n == 3:
        return "task show", {"slug": a[2]}
    if head == ("triage", "list") and n == 2:
        return "triage list", {}
    if head in (("triage", "show"), ("triage", "accept")) and n == 3:
        return " ".join(head), {"id": a[2]}
    if head == ("triage", "duplicate") and n == 4:
        return "triage duplicate", {"id": a[2], "task": a[3]}
    if head == ("triage", "add") and n == 5 and a[3] == "--detail":
        return "triage add", {"title": a[2], "detail": a[4]}
    if head == ("sprint", "show") and n == 2:
        return "sprint show", {}
    if head == ("sprint", "update") and n == 5 and a[3] == "--body":
        return "sprint update", {"health": a[2], "body": a[4]}
    if head == ("kb", "list") and n == 2:
        return "kb list", {}
    if head == ("kb", "show") and n == 3:
        return "kb show", {"slug": a[2]}
    if head == ("kb", "edit") and n == 5 and a[3] == "--summary":
        return "kb edit", {"slug": a[2], "summary": a[4]}
    if head == ("kb", "add") and n == 6 and a[4] == "--summary":
        return "kb add", {"slug": a[2], "title": a[3], "summary": a[5]}
    if head == ("skill", "export") and n == 5:
        return "skill export", {"root": a[2], "name": a[3], "text": a[4]}
    if head == ("skill", "ask") and n == 4 and a[2] == "--text":
        return "skill ask", {"text": a[3]}
    if head == ("skill", "done") and n in (4, 6) and a[2] == "--summary" and \
            (n == 4 or a[4] == "--detail"):
        return "skill done", {"summary": a[3],
                              "detail": a[5] if n == 6 else ""}
    return None


def command_name(argv):
    """What a refusal calls the command: its first two words when they
    look like words, else "this command"."""
    words = []
    for a in list(argv)[:2]:
        if not NAME.fullmatch(a or ""):
            break
        words.append(a)
    return " ".join(words) or "this command"


# ---------------------------------------------------------------- values

def _text(field, value, lo, hi, line=False):
    if not isinstance(value, str):
        raise Refusal("Use text for %s." % field)
    try:
        size = len(value.encode("utf-8"))
    except UnicodeEncodeError:
        raise Refusal("Use valid UTF-8 text for %s." % field) from None
    hi = min(hi, TEXT_CAP)
    if not lo <= size <= hi:
        raise Refusal("Use %d to %d UTF-8 bytes for %s." % (lo, hi, field))
    if "\x00" in value or (line and ("\n" in value or "\r" in value)):
        raise Refusal("Use a single line for %s." % field)
    return value


def _id(value, field="ID"):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise Refusal("Use a positive whole number for %s." % field)
    return int(value)


def _slug(value):
    if not isinstance(value, str) or not skills.SLUG.fullmatch(value) or \
            len(value) > 48:
        raise Refusal("Use a slug of lowercase letters, digits and hyphens.")
    return value


def clip(value):
    """A record's text field cut to :data:`CLIP` UTF-8 bytes with a marker."""
    if not isinstance(value, str):
        return value
    raw = value.encode("utf-8")
    if len(raw) <= CLIP:
        return value
    keep = raw[:CLIP - len(MARK.encode())].decode("utf-8", "ignore")
    return keep + MARK


def _bound(out):
    """Cap the response at :data:`RESPONSE_BYTES`, dropping trailing rows."""
    def size():
        return len(json.dumps(out, ensure_ascii=False).encode("utf-8"))
    rows = next((k for k, v in out.items() if isinstance(v, list)), None)
    while size() > RESPONSE_BYTES and rows and out[rows]:
        out[rows].pop()
        out["truncated"] = True
    return out


# ---------------------------------------------------------------- reads

def _sprint_scope(c):
    """The captured sprint when this job is the sprint-status preset."""
    return c["snap"].get("sprint") if c["snap"].get("builtin_key") == \
        "sprint-status" else None


def _active_sprint(c):
    name = c["snap"].get("sprint")
    active = db.active_sprint(c["conn"], c["project"])
    if not name or not active or active["name"] != name:
        raise Refusal(SPRINT_GONE)
    return name


def _task_row(t):
    return {"slug": t["slug"], "title": clip(t["title"]),
            "status": t["status"], "priority": t["priority"],
            "sprint": t["sprint"]}


def task_list(c, p):
    scope = _sprint_scope(c)
    sprint = p["sprint"]
    if scope is not None:
        if sprint not in (None, scope):
            raise Refusal("This saved job reads only its own sprint.")
        sprint = scope
    elif sprint is not None:
        _text("SPRINT", sprint, 1, 200, line=True)
        if sprint.startswith("-"):
            raise Refusal("Use a sprint name, not an option.")
    tasks = [t for t in db.list_tasks(c["conn"], c["project"])
             if sprint is None or t["sprint"] == sprint]
    tasks.sort(key=lambda t: t["slug"])
    return {"tasks": [_task_row(t) for t in tasks[:ROWS]]}


def task_show(c, p):
    slug = _slug(p["slug"])
    t = db.get_task(c["conn"], c["project"], slug)
    scope = _sprint_scope(c)
    if t is None or (scope is not None and t["sprint"] != scope):
        raise Refusal("No task %s in this run's reach." % slug)
    return {"task": dict(_task_row(t), detail=clip(t["detail"]))}


def triage_list(c, p):
    from pmtool import triage
    items = triage.list_items(c["conn"], c["project"], "new")
    items.sort(key=lambda d: d["id"])
    return {"items": [{"id": d["id"], "title": clip(d["title"]),
                       "detail": clip(d["detail"]),
                       "priority": d["suggested_priority"]}
                      for d in items[:ROWS]]}


def triage_show(c, p):
    from pmtool import triage
    d = triage.get_item(c["conn"], c["project"], _id(p["id"]))
    return {"item": {"id": d["id"], "title": clip(d["title"]),
                     "detail": clip(d["detail"]),
                     "priority": d["suggested_priority"],
                     "status": d["status"]}}


def sprint_show(c, p):
    from pmtool import sprint_updates
    name = _active_sprint(c)
    conn, project = c["conn"], c["project"]
    s = db.get_sprint(conn, project, name)
    counts = dict.fromkeys(("backlog", "in_progress", "review", "done",
                            "blocked"), 0)
    for t in db.list_tasks(conn, project):
        if t["sprint"] == name and t["status"] in counts:
            counts[t["status"]] += 1
    ups = sprint_updates.list_sprint_updates(conn, project, name)
    ups.sort(key=lambda u: u["id"], reverse=True)
    return {"sprint": {"name": name, "goal": clip(s.get("goal") or "")},
            "counts": counts,
            "updates": [{"id": u["id"], "health": u["health"],
                         "body": clip(u["body"])} for u in ups[:ROWS]]}


def _kb_on(c):
    from pmtool import kb
    if not kb.enabled(c["conn"], c["project"]):
        raise Refusal(KB_OFF)
    return kb


def kb_list(c, p):
    kb = _kb_on(c)
    rows = sorted(kb.list_entries(c["conn"], c["project"]),
                  key=lambda e: e["slug"])
    return {"entries": [{"slug": e["slug"], "title": clip(e["title"]),
                         "kind": e["kind"], "summary": clip(e["summary"]),
                         "tags": e["tags"]} for e in rows[:ROWS]]}


def _live_entry(c, kb, slug):
    e = kb.get_entry(c["conn"], c["project"], _slug(slug))
    if e.get("removed"):
        raise Refusal("No active knowledge entry %s." % slug)
    return e


def kb_show(c, p):
    kb = _kb_on(c)
    e = _live_entry(c, kb, p["slug"])
    return {"entry": {"slug": e["slug"], "title": clip(e["title"]),
                      "kind": e["kind"], "summary": clip(e["summary"]),
                      "body": clip(e["body"]), "tags": e["tags"]}}


# ---------------------------------------------------------------- writes

def triage_accept(c, p):
    from pmtool import triage
    item = triage.get_item(c["conn"], c["project"], _id(p["id"]))
    if item["status"] != "new":
        raise Refusal("Triage item %d is not new." % item["id"])
    out = triage.accept(c["conn"], c["project"], item["id"], by="worker",
                        writer=text_mask.AGENT)
    return {"id": item["id"], "task": out["task"]["slug"]}


def triage_duplicate(c, p):
    from pmtool import triage
    item = triage.get_item(c["conn"], c["project"], _id(p["id"]))
    if item["status"] != "new":
        raise Refusal("Triage item %d is not new." % item["id"])
    task = _slug(p["task"])
    if db.get_task(c["conn"], c["project"], task) is None:
        raise Refusal("No task %s in this project." % task)
    out = triage.duplicate(c["conn"], c["project"], item["id"], task,
                           by="worker", writer=text_mask.AGENT)
    return {"id": item["id"], "task": out["task"]["slug"]}


def triage_add(c, p):
    from pmtool import triage
    title = _text("TITLE", p["title"], 1, triage.MAX_TITLE, line=True)
    detail = _text("--detail", p["detail"], 0, TEXT_CAP)
    d = triage.add_item(c["conn"], c["project"], title, detail,
                        source="worker", writer=text_mask.AGENT)
    return {"id": d["id"]}


def sprint_update(c, p):
    from pmtool import sprint_updates
    if p["health"] not in HEALTHS:
        raise Refusal("Use on-track, at-risk or off-track.")
    body = _text("--body", p["body"], 1, 4096)
    name = _active_sprint(c)
    posted = c["conn"].execute(
        "SELECT 1 FROM events WHERE project = ? AND kind = 'sprint_update'"
        " AND CASE WHEN json_valid(data) THEN json_type(data,"
        " '$.skill_run') = 'integer' END AND"
        " CAST(json_extract(data, '$.skill_run') AS INTEGER) = ? LIMIT 1",
        (c["project"], c["run"])).fetchone()
    if posted:
        raise Refusal("This saved job run already posted a sprint update.")
    u = sprint_updates.add_sprint_update(
        c["conn"], c["project"], name, p["health"], body, author="worker",
        writer=text_mask.AGENT)
    return {"id": u["id"]}


def kb_edit(c, p):
    kb = _kb_on(c)
    e = _live_entry(c, kb, p["slug"])
    summary = _text("--summary", p["summary"], 0, 600)
    prov = kb.provenance(c["conn"], c["project"], writer=text_mask.AGENT)
    out = kb.edit_entry(c["conn"], c["project"], e["slug"], summary=summary,
                        writer=text_mask.AGENT, prov=prov)
    return {"slug": e["slug"], "changed": bool(out["changed"])}


def kb_add(c, p):
    kb = _kb_on(c)
    slug = _slug(p["slug"])
    title = _text("TITLE", p["title"], 1, 200, line=True)
    summary = _text("--summary", p["summary"], 0, 600)
    prov = kb.provenance(c["conn"], c["project"], writer=text_mask.AGENT)
    kb.add_entry(c["conn"], c["project"], slug, title, kind="page",
                 summary=summary, writer=text_mask.AGENT, prov=prov)
    return {"slug": slug}


def _stage(c, kind, data, fields):
    """Stage the run's one question or result: masked as an agent's text
    (through db.log_event's text path; no event: the settlement logs
    one)."""
    def change(prepared):
        c["rt"]["staged"] = {"kind": kind, "data": dict(data, **prepared)}
        return {"staged": True}, None
    return db.log_event(c["conn"], c["project"], "skill_stage",
                        change=change, writer=text_mask.AGENT,
                        text_fields=fields)


def skill_ask(c, p):
    text = _text("--text", p["text"], 1, 1000)
    if c["segment"] != 1 or c["row"]["question_json"] is not None:
        raise Refusal("This saved job run already asked its question.")
    return _stage(c, "question", {}, {"text": text})


def skill_done(c, p):
    summary = _text("--summary", p["summary"], 1, 240, line=True)
    detail = _text("--detail", p["detail"], 0, 8192)
    return _stage(c, "result", {}, {"summary": summary, "detail": detail})


def _forbidden_dirs():
    """pm's data and the runners' state folders, by real path (a folder
    below one is refused too)."""
    from pmtool import paths
    home = os.path.expanduser("~")
    out = [paths.state_dir(), os.path.join(home, ".claude"),
           os.path.join(home, ".codex")]
    return [os.path.realpath(d) for d in out]


def skill_export(c, p):
    """``skill export ROOT NAME TEXT``: a new UTF-8 file, mode 0600, under
    the exact listed write folder ROOT. pm walks from the project's folder
    with descriptor-relative opens and O_NOFOLLOW (no symlink, no other
    device), refuses pm's and the runners' own folders, never overwrites,
    and removes the file if its event cannot be logged."""
    root_rel = p["root"]
    if root_rel not in (c["snap"].get("write_folders") or ()):
        raise Refusal("Use one of this saved job's write folders.")
    name = p["name"]
    if not isinstance(name, str) or not skills.COMPONENT.fullmatch(name) or \
            len(name.encode("utf-8")) > 64:
        raise Refusal("Use a plain file name of at most 64 bytes.")
    text = text_mask.prepare(c["conn"], text_mask.AGENT,
                             _text("TEXT", p["text"], 0, 16384))
    root = c["rt"].get("root")
    if not root or not os.path.isdir(root):
        raise Refusal(rt_.NO_ROOT)
    real_root = os.path.realpath(root)
    target = os.path.join(real_root, *root_rel.split("/"))
    db_dir = os.path.realpath(os.path.dirname(str(db.db_path())))
    if target == db_dir or any(target == bad or target.startswith(bad + os.sep)
                               for bad in _forbidden_dirs()):
        raise Refusal("pm does not write into its own data or a runner's "
                      "folders.")
    fd = os.open(real_root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        dev = os.fstat(fd).st_dev
        for part in root_rel.split("/"):
            try:
                nfd = os.open(part, os.O_RDONLY | os.O_DIRECTORY |
                              os.O_NOFOLLOW, dir_fd=fd)
            except OSError:
                raise Refusal("The folder %s is not a plain folder of this "
                              "project." % root_rel) from None
            os.close(fd)
            fd = nfd
            if os.fstat(fd).st_dev != dev:
                raise Refusal("The folder %s is on another disk." % root_rel)
        try:
            out = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                          os.O_NOFOLLOW, 0o600, dir_fd=fd)
        except FileExistsError:
            raise Refusal("%s/%s already exists: pm never overwrites a file."
                          % (root_rel, name)) from None
        try:
            with os.fdopen(out, "wb") as f:
                f.write(text.encode("utf-8"))
        except OSError:
            os.unlink(name, dir_fd=fd)
            raise
        rel = root_rel + "/" + name
        try:
            db._log(c["conn"], c["project"], "skill_export", None,
                    {"path": rel})
        except Exception:
            os.unlink(name, dir_fd=fd)
            raise
    finally:
        os.close(fd)
    return {"path": rel}


HANDLERS = {
    "task list": task_list, "task show": task_show,
    "triage list": triage_list, "triage show": triage_show,
    "triage accept": triage_accept, "triage duplicate": triage_duplicate,
    "triage add": triage_add, "sprint show": sprint_show,
    "sprint update": sprint_update, "kb list": kb_list, "kb show": kb_show,
    "kb edit": kb_edit, "kb add": kb_add, "skill export": skill_export,
    "skill ask": skill_ask, "skill done": skill_done,
}


# ---------------------------------------------------------------- the gate

def _authenticate(row, segment, token):
    if row is None or row["state"] != "running" or row["segment"] != segment:
        raise _Inactive()
    rt = rt_.runtime(row)
    if not rt_.token_matches(token, rt["token_hash"]) or \
            rt["finish"] is not None or rt["staged"] is not None:
        raise _Inactive()
    return rt


def _argument_bytes(argv):
    return sum(len(a.encode("utf-8", "surrogateescape")) for a in argv)


def run(argv, environ=None):
    """``(body, exit code)`` for one invocation (module docstring)."""
    try:
        run_id, segment, token = pm_gate.check_skill(environ)
    except pm_gate.Refused:
        return {"error": INACTIVE}, 2
    try:
        conn = db.connect()
    except Exception:  # noqa: BLE001 - nothing else may run
        return {"error": INACTIVE}, 2
    try:
        with db.write_tx(conn):
            row = conn.execute("SELECT * FROM skill_runs WHERE id = ?",
                               (run_id,)).fetchone()
            rt = _authenticate(row, segment, token)
            if rt_.snapshot(row).get("sources"):
                raise _Inactive()
            return _charged(conn, row, rt, run_id, segment, argv)
    except _Inactive:
        return {"error": INACTIVE}, 2
    except sqlite3.Error:
        return {"error": "pm could not reach its database."}, 2
    finally:
        conn.close()


def _save(conn, run_id, rt):
    conn.execute("UPDATE skill_runs SET runtime_json = ?, updated = ? WHERE"
                 " id = ?", (skills.encode(rt), db.now(), run_id))


def _charged(conn, row, rt, run_id, segment, argv):
    rt["commands"] = int(rt["commands"] or 0) + 1
    rt["argument_bytes"] = int(rt["argument_bytes"] or 0) + \
        _argument_bytes(argv)
    _save(conn, run_id, rt)  # kept whatever happens next
    if rt["commands"] > MAX_ATTEMPTS or \
            rt["argument_bytes"] > MAX_ARGUMENT_BYTES:
        return {"error": LIMIT_ATTEMPTS}, 2
    snap = rt_.snapshot(row)
    parsed = parse(argv)
    if parsed is None or parsed[0] not in (snap.get("commands") or ()):
        return {"error": DENIED % (parsed[0] if parsed else
                                   command_name(argv))}, 2
    cap, params = parsed
    limit = mutation_limit(snap.get("builtin_key"))
    if cap in MUTATING and int(rt["mutations"] or 0) >= limit:
        return {"error": LIMIT_CHANGES}, 2
    c = {"conn": conn, "project": row["project"], "run": run_id,
         "segment": segment, "snap": snap, "rt": rt, "row": row}
    try:
        with db.write_tx(conn):  # a savepoint: a refusal undoes only this
            with db.attributed(run_id, segment):
                out = HANDLERS[cap](c, params)
    except (Refusal, skills.Invalid) as e:
        return {"error": str(e)}, 2
    except (ValueError, KeyError, OSError) as e:
        msg = e.args[0] if isinstance(e, KeyError) and e.args else str(e)
        return {"error": text_mask.prepare(conn, text_mask.AGENT,
                                           str(msg))[:500]}, 2
    if cap in MUTATING:
        rt["mutations"] = int(rt["mutations"] or 0) + 1
    _save(conn, run_id, rt)
    return _bound(out), 0


def main(argv):
    """``cli.main``'s hook: print the one JSON body, return 0 or 2."""
    body, code = run(list(argv))
    sys.stdout.write(json.dumps(body, ensure_ascii=False, sort_keys=True)
                     + "\n")
    sys.stdout.flush()
    return code
