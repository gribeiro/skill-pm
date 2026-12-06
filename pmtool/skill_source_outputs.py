"""Validate and apply the only additions a source-bearing run can make."""

import hashlib
import json

from pmtool import db, kb, skills, text_mask, triage
from pmtool import source_records as wire

INVALID = "The model returned an invalid set of additions."
UNDO_CONFLICT = "A run addition has changed or been used. Nothing was undone."
NOTHING_TO_UNDO = "This run has no additions to undo."
UNDO_KIND = "skill_source_undo"
FIELDS = {"knowledge": {"title": (1, 160), "summary": (1, 600), "body": (0, 4096)},
          "triage": {"title": (1, 160), "detail": (1, 1024)}}
LIMITS = {"knowledge": 1, "triage": 10}
MAX_OUTPUT = 16 * 1024


def parse(raw, refs, commands, secret_values):
    if len(raw) > MAX_OUTPUT:
        raise wire.SourceError("bad_shape")
    out = wire.shape(wire.decode(raw), FIELDS)
    for kind, fields in FIELDS.items():
        entries = out[kind]
        if not isinstance(entries, list) or len(entries) > LIMITS[kind]:
            raise wire.SourceError("bad_shape")
        command = "kb add" if kind == "knowledge" else "triage add"
        if entries and command not in commands:
            raise wire.SourceError("bad_shape")
        for entry in entries:
            wire.shape(entry, (*fields, "refs"))
            for field, bounds in fields.items():
                value = entry[field]
                allowed = "" if field == "title" else "\n\t"
                if (not wire.utf8(value, *bounds) or wire.controls(value, allowed)
                        or (field == "title" and not wire.identifier(value, 160))
                        or any(secret in value for secret in secret_values)):
                    raise wire.SourceError("bad_shape")
            cited = entry["refs"]
            if (not isinstance(cited, list) or not 1 <= len(cited) <= 5
                    or not all(isinstance(ref, str) and ref in refs for ref in cited)
                    or len(set(cited)) != len(cited)):
                raise wire.SourceError("bad_shape")
    return out


def _row_hash(conn, kind, object_id):
    table = "kb_entries" if kind == "knowledge" else "triage"
    row = conn.execute("SELECT * FROM " + table + " WHERE id = ?", (object_id,)).fetchone()
    if row is None or (kind == "triage" and row["status"] != "new"):
        return None
    data = dict(row)
    data.pop("project")
    if kind == "knowledge":
        # Edits can be reverted. Include the persistent record of any use.
        for related in ("kb_history", "kb_links", "kb_attempts"):
            data[related] = conn.execute("SELECT COUNT(*) FROM " + related
                                         + " WHERE entry_id = ?", (object_id,)).fetchone()[0]
    else:
        data["events"] = conn.execute(
            "SELECT COUNT(*) FROM events WHERE project = ? AND kind GLOB 'triage_*'"
            " AND CASE WHEN json_valid(data) THEN json_extract(data, '$.item') END = ?",
            (row["project"], object_id)).fetchone()[0]
    return hashlib.sha256(wire.encode(data)).hexdigest()


def _receipt(conn, row, kind, object_id, sources):
    event_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute(
        "INSERT INTO skill_source_outputs"
        " (event_id,run_id,kind,object_id,sources_json,row_hash) VALUES (?,?,?,?,?,?)",
        (event_id, row["id"], kind, object_id, skills.encode(sources),
         _row_hash(conn, kind, object_id)))


def apply(conn, row, additions, refs):
    """Called inside the transaction that checks the run and settles it."""
    project = row["project"]
    slug = "source-run-%d" % row["id"]
    writer = text_mask.AGENT
    with db.attributed(row["id"], row["segment"]):
        for item in additions["knowledge"]:
            if not kb.enabled(conn, project):
                raise ValueError(INVALID)
            page = kb.add_entry(conn, project, slug, item["title"], kind="page",
                                summary=item["summary"], body=item["body"], writer=writer)
            entry_id = kb._entry_row(conn, project, page["slug"])["id"]
            _receipt(conn, row, "knowledge", entry_id, [refs[ref] for ref in item["refs"]])
        for item in additions["triage"]:
            result = triage.add_item(conn, project, item["title"], item["detail"],
                                     source="worker", writer=writer)
            _receipt(conn, row, "triage", result["id"], [refs[ref] for ref in item["refs"]])
    knowledge, items = len(additions["knowledge"]), len(additions["triage"])
    if knowledge or items:
        return "Added %d Knowledge entries and %d Triage items." % (knowledge, items)
    return "No supported additions."


def receipts(conn, run_id):
    rows = conn.execute(
        "SELECT * FROM skill_source_outputs WHERE run_id = ? ORDER BY event_id", (run_id,))
    return [dict(row) for row in rows]


def project_sources(conn, kind, project, object_id=None):
    sql = (
        "SELECT so.object_id,so.run_id,so.sources_json FROM skill_source_outputs so"
        " JOIN skill_runs sr ON sr.id = so.run_id WHERE so.kind = ?"
        " AND sr.project = ? AND NOT EXISTS"
        " (SELECT 1 FROM skill_source_undos su WHERE su.run_id = so.run_id)")
    args = (kind, project)
    if object_id is not None:
        sql += " AND so.object_id = ?"
        args += (object_id,)
    return {row["object_id"]: {"run": row["run_id"], "sources": json.loads(row["sources_json"])}
            for row in conn.execute(sql, args)}


def sources_used(conn, kind, object_id, project):
    return project_sources(conn, kind, project, object_id).get(object_id)


def undone(conn, run_id):
    row = conn.execute(
        "SELECT knowledge,triage FROM skill_source_undos WHERE run_id = ?", (run_id,)).fetchone()
    return dict(row) if row else None


def undo(conn, project, run_id):
    from pmtool import skill_results

    with db.write_tx(conn):
        run = skill_results.get_row(conn, project, run_id)
        previous = undone(conn, run_id)
        if previous is not None:
            return previous
        outputs = receipts(conn, run_id)
        if not outputs:
            raise skills.Conflict(NOTHING_TO_UNDO)
        for output in outputs:
            if _row_hash(conn, output["kind"], output["object_id"]) != output["row_hash"]:
                raise skills.Conflict(UNDO_CONFLICT)
        counts = dict.fromkeys(FIELDS, 0)
        for output in outputs:
            kind = output["kind"]
            table = "kb_entries" if kind == "knowledge" else "triage"
            conn.execute("DELETE FROM " + table + " WHERE id = ?", (output["object_id"],))
            # The event carries sanitized words from the removed addition.
            # Keep its receipt and ID for audit, but erase that text.
            conn.execute(
                "UPDATE events SET data = ? WHERE id = ?",
                (skills.encode({"skill_run": run_id, "undone": True}), output["event_id"]))
            counts[kind] += 1
        conn.execute(
            "INSERT INTO skill_source_undos (run_id,knowledge,triage,created) VALUES (?,?,?,?)",
            (run_id, counts["knowledge"], counts["triage"], db.now()))
        with db.attributed(run_id, run["segment"]):
            db._log(conn, project, UNDO_KIND, None, counts)
        return counts
