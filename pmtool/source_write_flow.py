"""Pending source proposals and terminal-only setup for their secrets."""

from pmtool.squad_setup import HEADER, KIND, LABEL, WHO

SETUP_PREFIX = "setup:source:"


def snapshot(conn, project):
    """Project existence and its live proposals in one statement.

    The propose command records its project and optional proposer_task in
    the program source's config_json, alongside the known secret names.
    """
    rows = conn.execute(
        """SELECT source.name, source.proposed_digest AS digest,
                  json_extract(source.config_json, '$.proposer_task') AS proposer_task
           FROM projects AS project
           LEFT JOIN skill_sources AS source
             ON source.kind = 'program' AND source.removed IS NULL
             AND source.proposed_digest IS NOT NULL
             AND source.proposed_digest IS NOT source.approved_digest
             AND json_extract(source.config_json, '$.project') = project.name
           WHERE project.name = ?
           ORDER BY source.name""", (project,)).fetchall()
    return bool(rows), [dict(row) for row in rows if row["name"] is not None]


def _secret_presence(conn, name, keys):
    """The readers task owns terminal writes and this presence-only API."""
    import importlib

    from pmtool import model_registry

    try:
        store = importlib.import_module("pmtool.source_secrets")
    except ModuleNotFoundError as error:
        if error.name != "pmtool.source_secrets":
            raise
        return {}
    return store.status(model_registry.db_file(conn), name, keys)


def _missing_secrets(conn, name, digest):
    from pmtool import skills, source_versions

    try:
        files, actual = source_versions.read(conn, name, "proposed")
        if digest != actual:
            return ()
        keys = source_versions.manifest(files, name)["secrets"]
    except (skills.Conflict, skills.Invalid):
        return ()
    if not keys:
        return ()
    try:
        present = _secret_presence(conn, name, keys)
    except (OSError, ValueError):
        return ()  # A backend error tells us nothing about whether a key is set.
    return sorted(key for key in keys if not present.get(key))


def needs_items(conn, project):
    out = []
    _, pending = snapshot(conn, project)
    for proposal in pending:
        name = proposal["name"]
        for key in _missing_secrets(conn, name, proposal["digest"]):
            command = "pm source secret %s %s" % (name, key)
            context = "Source %s needs its secret %s." % (name, key)
            out.append({
                "key": SETUP_PREFIX + name + ":" + key,
                "kind": KIND, "project": project, "since": None,
                "asker": {"who": WHO, "squad": None, "label": LABEL},
                "task": None, "source": name, "header": HEADER,
                "question": context + " Run " + command + " in your terminal.",
                "context": context, "questions": [], "read_only": True,
                "command": command,
            })
    return out
