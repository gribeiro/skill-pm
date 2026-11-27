"""``pm doctor secrets [--fix]``: find secrets already stored in the
task store (written before agent text was masked, or typed by the user on
the board) and, with ``--fix``, mask them in place.

::

    pm doctor secrets            # report: where, and what kind; never the value
    pm doctor secrets --fix      # back the DB up, then mask every finding
    pm doctor secrets --json

It scans the whole DB (every project): the text columns of tasks,
comments, sprint updates, triage items, requests and their messages,
sprints, squads, milestones and projects, and every event's data, with
the patterns of :mod:`pmtool.text_mask` (private keys and key material,
provider keys, JWTs, authorization headers and bearer tokens, the models'
stored keys).
JSON columns (event data, the assistant's messages) are scanned value by
value.

``--fix`` first copies the DB (SQLite backup API) to
``<db>.secrets-backup-<UTC time>`` next to it, then replaces each secret
with ``[masked]`` and logs a ``secrets_masked`` event per project
``{rows, kinds}``. The backup still holds the secrets: delete it once
you have checked the result. Exit code 1 when secrets were found and not
fixed. Standard library only.
"""

import json
import sqlite3
import time

from pmtool import cli, db, text_mask

# table -> (text columns, JSON columns); columns a DB lacks are skipped.
TABLES = (
    ("tasks", ("title", "detail", "notes", "branch"), ()),
    ("comments", ("body",), ()),
    ("sprint_updates", ("body",), ()),
    ("triage", ("title", "detail", "reason"), ()),
    ("requests", ("body", "reply"), ()),
    ("request_messages", (), ("body",)),
    ("sprints", ("goal",), ()),
    ("squads", ("goal",), ()),
    ("milestones", ("name", "goal"), ()),
    ("projects", ("goal", "conventions", "test_cmd"), ()),
    ("events", (), ("data",)),
)
EVENT = "secrets_masked"


def _columns(conn, table):
    return {r[1] for r in conn.execute("PRAGMA table_info(%s)" % table)}


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def _load(raw):
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


def _project_of(conn, table, row):
    if "project" in row.keys():
        return row["project"]
    if table == "projects":
        return row["name"]
    if table == "comments":
        r = conn.execute("SELECT project FROM tasks WHERE id = ?",
                         (row["task_id"],)).fetchone()
    else:  # request_messages
        r = conn.execute("SELECT project FROM requests WHERE id = ?",
                         (row["request_id"],)).fetchone()
    return r[0] if r else None


def scan(conn, keys=()):
    """Every stored secret: ``[{table, row, project, column, kinds}]``
    (``row`` is the rowid; the value itself is never returned)."""
    out = []
    for table, texts, jsons in TABLES:
        have = _columns(conn, table)
        texts = [c for c in texts if c in have]
        jsons = [c for c in jsons if c in have]
        if not texts and not jsons:
            continue
        rows = conn.execute("SELECT rowid AS _rowid, * FROM %s" % table)
        for row in rows:
            for col in texts + jsons:
                raw = row[col]
                if not isinstance(raw, str) or not raw:
                    continue
                if col in jsons:
                    data = _load(raw)
                    parts = list(_strings(data)) if isinstance(
                        data, (dict, list)) else [raw]
                else:
                    parts = [raw]
                found = sorted({k for p in parts
                                for k in text_mask.kinds(p, keys)})
                if found:
                    out.append({"table": table, "row": row["_rowid"],
                                "project": _project_of(conn, table, row),
                                "column": col, "kinds": found})
    return out


def _masked(raw, is_json, table, keys):
    if not is_json:
        return text_mask.mask_text(raw, keys)
    data = _load(raw)
    if not isinstance(data, (dict, list)):
        return text_mask.mask_text(raw, keys)
    masked = text_mask.mask_value(data, keys)
    if table == "events":  # as db._log writes it
        return json.dumps(masked, sort_keys=True)
    return json.dumps(masked, ensure_ascii=False)


def backup(conn, path):
    """Copy the DB behind ``conn`` to ``path`` (SQLite backup API)."""
    dest = sqlite3.connect(str(path))
    try:
        conn.backup(dest)
    finally:
        dest.close()
    return str(path)


def fix(conn, findings, keys=()):
    """Mask every finding in place, one transaction; logs one
    ``secrets_masked`` event per project. Returns the rows changed."""
    jsons = {t: set(j) for t, _, j in TABLES}
    changed = 0
    per_project = {}
    with conn:
        for f in findings:
            t, col = f["table"], f["column"]
            raw = conn.execute("SELECT %s FROM %s WHERE rowid = ?"
                               % (col, t), (f["row"],)).fetchone()[0]
            new = _masked(raw, col in jsons[t], t, keys)
            if new != raw:
                conn.execute("UPDATE %s SET %s = ? WHERE rowid = ?"
                             % (t, col), (new, f["row"]))
                changed += 1
                p = per_project.setdefault(f["project"], set())
                p.update(f["kinds"])
        for project, kinds in sorted(per_project.items(),
                                     key=lambda kv: str(kv[0])):
            if project is None:
                continue
            n = sum(1 for f in findings if f["project"] == project)
            db._log(conn, project, EVENT, None,
                    {"rows": n, "kinds": sorted(kinds),
                     "source": "pm doctor secrets"})
    return changed


def _fmt(f):
    where = "%s #%s" % (f["table"], f["row"])
    if f["project"]:
        where += " (%s)" % f["project"]
    return "  %s %s: %s" % (where, f["column"], ", ".join(f["kinds"]))


def cmd_secrets(ctx, args):
    conn = ctx.conn
    keys = text_mask.model_keys(conn)
    found = scan(conn, keys)
    kinds = {}
    for f in found:
        for k in f["kinds"]:
            kinds[k] = kinds.get(k, 0) + 1
    out = {"count": len(found), "kinds": kinds, "findings": found,
           "fixed": 0, "backup": None}
    if not found:
        return out, "no secrets found in %s" % db.db_path()
    lines = ["%d place%s in %s look%s like %s a secret (values not shown):"
             % (len(found), "" if len(found) == 1 else "s", db.db_path(),
                "s" if len(found) == 1 else "",
                "it holds" if len(found) == 1 else "they hold")]
    lines += [_fmt(f) for f in found]
    lines.append("  by kind: " + ", ".join(
        "%s %d" % (k, n) for k, n in sorted(kinds.items())))
    if args.fix:
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        out["backup"] = backup(conn, "%s.secrets-backup-%s"
                               % (db.db_path(), stamp))
        out["fixed"] = fix(conn, found, keys)
        lines.append("masked %d; backup (it still holds the secrets: "
                     "delete it once you have checked): %s"
                     % (out["fixed"], out["backup"]))
    else:
        lines.append("run `pm doctor secrets --fix` to mask them (the DB "
                     "is backed up first)")
        ctx.exit_code = 1
    return out, "\n".join(lines)


def register(subparsers):
    p = cli.add_command(subparsers, "doctor", None,
                        "checks of the task store")
    sub = p.add_subparsers(dest="doctor_cmd", metavar="SUBCOMMAND")
    sub.required = True
    s = cli.add_command(sub, "secrets", cmd_secrets,
                        "find secrets stored in tasks, comments, requests "
                        "and events (never prints them); --fix masks them")
    s.add_argument("--fix", action="store_true",
                   help="back the DB up next to it, then replace each "
                        "secret with [masked]")
