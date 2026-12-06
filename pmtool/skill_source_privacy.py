"""SQL predicates for board requests served outside the local computer."""

RUN = "(CASE WHEN json_valid({alias}.snapshot_json) THEN " \
      "json_type({alias}.snapshot_json, '$.sources[0]') END) IS NULL"


def visible_run(conn, alias="skill_runs"):
    return RUN.format(alias=alias) if getattr(conn, "hide_skill_sources", False) else "1"


def visible_object(conn, kind, alias):
    if not getattr(conn, "hide_skill_sources", False):
        return "1"
    return ("NOT EXISTS (SELECT 1 FROM skill_source_outputs so"
            " JOIN skill_runs sr ON sr.id = so.run_id"
            " LEFT JOIN skill_source_undos su ON su.run_id = so.run_id"
            " WHERE so.kind = '%s' AND so.object_id = %s.id"
            " AND sr.project = %s.project AND su.run_id IS NULL%s)"
            % (kind, alias, alias,
               " AND %s.slug = 'source-run-' || so.run_id" % alias
               if kind == "knowledge" else ""))


def visible_event(conn):
    if not getattr(conn, "hide_skill_sources", False):
        return "1"
    return """events.kind != 'skill_source_change'
        AND NOT EXISTS (SELECT 1 FROM skill_source_outputs so WHERE so.event_id = events.id)
        AND NOT EXISTS (SELECT 1 FROM skill_runs sr
            WHERE sr.project = events.project AND CASE WHEN json_valid(sr.snapshot_json)
                THEN json_type(sr.snapshot_json, '$.sources[0]') END IS NOT NULL
            AND sr.id = CASE WHEN json_valid(events.data) THEN
                json_extract(events.data, '$.skill_run') END)
        AND NOT EXISTS (SELECT 1 FROM skill_source_outputs so
            JOIN skill_runs sr ON sr.id = so.run_id
            WHERE sr.project = events.project AND CASE WHEN json_valid(events.data) THEN
                (so.kind = 'knowledge' AND events.kind GLOB 'kb_*'
                    AND json_extract(events.data, '$.entry') = 'source-run-' || so.run_id)
                OR (so.kind = 'triage' AND events.kind GLOB 'triage_*'
                    AND json_extract(events.data, '$.item') = so.object_id
                    AND events.id >= so.event_id
                    AND NOT EXISTS (SELECT 1 FROM events undo
                        WHERE undo.project = sr.project AND undo.kind = 'skill_source_undo'
                        AND undo.id < events.id AND CASE WHEN json_valid(undo.data)
                            THEN json_extract(undo.data, '$.skill_run') END = so.run_id))
                END)
        """
