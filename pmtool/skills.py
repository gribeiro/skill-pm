"""Project-scoped saved jobs, shared by the terminal and Skill board."""

import hashlib
import json
import re
from pathlib import Path

from pmtool import db, models, run_usage, skill_sources, source_standup, text_mask

PRESET_DIR = Path(__file__).resolve().parent / "templates" / "skills"
BUILTIN_KEYS = ("sort-triage", "sprint-status", "tidy-knowledge", source_standup.KEY)
COMMANDS = frozenset((
    "task list", "task show", "triage list", "triage show", "triage accept",
    "triage duplicate", "triage add", "sprint show", "sprint update",
    "kb list", "kb show", "kb edit", "kb add", "skill export", "skill ask",
    "skill done",
))
OPEN_STATES = ("starting", "running", "waiting", "stopping")
OPEN_SQL = "(" + ",".join(map(repr, OPEN_STATES)) + ")"
OPEN_JOB = "This saved job already has an open run."
DELETED_JOB = "This saved job was deleted."
STALE = "This saved job changed. Reload it and try again."
NO_MODEL = "Choose an available model."
NO_PRICE = "Set a model price or clear the spend limit."
FIELDS = ("title", "description", "instructions", "commands", "read_folders",
          "write_folders", "model", "max_minutes", "budget_cents")
TEXT_LIMITS = {"title": (1, 80), "description": (0, 240),
               "instructions": (1, 8192)}
EDITABLE_FIELDS = (*FIELDS, "source_ids")
ARRAY_FIELDS = ("commands", "read_folders", "write_folders")
COLUMNS = tuple(f + "_json" if f in ARRAY_FIELDS else f for f in FIELDS)
DEFAULTS = {"description": "", "commands": [], "read_folders": [],
            "write_folders": [], "model": None, "max_minutes": 10,
            "budget_cents": None}
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
COMPONENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}")
FILE_BYTES = 32 * 1024


class Invalid(ValueError):
    def __init__(self, field, message):
        super().__init__(message)
        self.field = field


class Conflict(ValueError):
    pass


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"),
                      sort_keys=True)


def _identifier(field, value):
    try:
        return text_mask.check_identifier(field, value)
    except ValueError as e:
        raise Invalid(field, str(e)) from None


def _keys(obj, allowed, field="definition"):
    if not isinstance(obj, dict):
        raise Invalid(field, "Use a JSON object.")
    unknown = obj.keys() - set(allowed)
    if unknown:
        key = min(unknown)
        if re.fullmatch(r"[a-z_][a-z_0-9]{0,31}", key):
            key = _identifier(field, key)
        else:
            key = field
        raise Invalid(key, "Unknown saved job field.")


def _text(field, value, minimum, maximum):
    if not isinstance(value, str):
        raise Invalid(field, "Use text.")
    allowed = ""
    if field == "instructions":
        value = value.replace("\r\n", "\n")
        allowed = "\n\t"
    if field in ("title", "description") and value.splitlines() != [value]:
        if value:
            raise Invalid(field, "Use a single line.")
    if any(ord(char) < 32 and char not in allowed for char in value):
        raise Invalid(field, "Remove control characters.")
    value = value.strip()
    try:
        size = len(value.encode("utf-8"))
    except UnicodeEncodeError:
        raise Invalid(field, "Use valid UTF-8 text.") from None
    if not minimum <= size <= maximum:
        raise Invalid(field, "Use %d–%d UTF-8 bytes." % (minimum, maximum))
    return value


def decimal(field, value):
    """Parse a non-negative integer from a CLI argument or query parameter."""
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+", value):
        raise Invalid(field, "Use a non-negative integer.")
    try:
        return int(value)
    except ValueError:
        raise Invalid(field, "Use a non-negative integer.") from None


def _int(field, value, minimum, maximum=None):
    if type(value) is not int or value < minimum or (
            maximum is not None and value > maximum):
        if maximum is None:
            raise Invalid(field, "Use an integer of at least %d." % minimum)
        raise Invalid(field, "Use an integer from %d to %d." % (minimum, maximum))
    return value


def _slug(value, builtin=False):
    value = _text("slug", value, 1, 48)
    if not SLUG.fullmatch(value):
        raise Invalid("slug", "Use lowercase letters, digits and single hyphens.")
    if not builtin and value.startswith("builtin-"):
        raise Invalid("slug", "The builtin- prefix is reserved.")
    return _identifier("slug", value)


def _list(field, value, limit):
    if not isinstance(value, list) or len(value) > limit or any(
            not isinstance(item, str) for item in value):
        raise Invalid(field, "Use a list of up to %d text values." % limit)
    return value


def _folders(field, value):
    paths = []
    for path in _list(field, value, 8):
        path = _text(field, path, 1, 240)
        if not all(COMPONENT.fullmatch(part) for part in path.split("/")):
            raise Invalid(field, "Use project-relative folder paths.")
        paths.append(_identifier(field, path))
    return sorted(set(paths))


def _definition(body, *, partial=False):
    _keys(body, EDITABLE_FIELDS, "changes" if partial else "definition")
    out = {} if partial else dict(DEFAULTS, source_ids=[])
    if "source_ids" in body:
        out["source_ids"] = skill_sources.source_ids(body["source_ids"])
    for field, limits in TEXT_LIMITS.items():
        if field in body or (not partial and field not in out):
            out[field] = _text(field, body.get(field), *limits)
    if "commands" in body:
        commands = _list("commands", body["commands"], 16)
        if len(set(commands)) != len(commands) or not set(commands) <= COMMANDS:
            raise Invalid("commands", "Use distinct allowed pm commands.")
        out["commands"] = sorted(commands)
    for field in ARRAY_FIELDS[1:]:
        if field in body:
            out[field] = _folders(field, body[field])
    if "model" in body:
        model = body["model"]
        out["model"] = None if model is None else _identifier(
            "model", _text("model", model, 1, 64))
    if "max_minutes" in body:
        out["max_minutes"] = _int("max_minutes", body["max_minutes"], 1, 60)
    if "budget_cents" in body:
        budget = body["budget_cents"]
        out["budget_cents"] = None if budget is None else _int(
            "budget_cents", budget, 1, 10000)
    return out


def eligible_models(conn):
    out = []
    for model in models.list_models(conn, enabled=True):
        provider = model["provider"]
        runner = model["runner"] or {"anthropic": "claude", "openai": "codex"}.get(provider)
        options = model["options"]
        if model["base_url"] or options.get("command") is not None:
            continue
        model_id = model["model_id"]
        if provider == "anthropic" and runner in ("agent", "claude"):
            runner = "claude"
            model_id = model_id or model["name"]
            priced = True
        elif provider == "openai" and runner == "codex" and model_id:
            try:
                run_usage.check_price(options.get("price"))
            except ValueError:
                priced = False
            else:
                priced = True
        else:
            continue
        out.append(dict(name=model["name"], model_id=model_id, runner=runner,
                        priced=priced))
    return sorted(out, key=lambda m: m["name"])


def _check_definition(fields, choices, *, check_model=True):
    if "skill export" in fields["commands"] and not fields["write_folders"]:
        raise Invalid("write_folders", "Choose a write folder for skill export.")
    model = choices.get(fields["model"])
    if check_model and fields["model"] is not None and model is None:
        raise Invalid("model", NO_MODEL)
    if fields["budget_cents"] is not None and (
            model is None or not model["priced"]):
        raise Invalid("budget_cents", NO_PRICE)


def _choice_map(conn):
    return {m["name"]: m for m in eligible_models(conn)}


def _preset(key):
    path = PRESET_DIR / (key + ".json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    version = _int("version", data.pop("version"), 1)
    fields = _definition(data)
    _check_definition(fields, {})
    return version, fields


def _recipe_hash(fields):
    recipe = {f: fields[f] for f in FIELDS if f != "model"}
    return hashlib.sha256(encode(recipe).encode("utf-8")).hexdigest()


def _fields(row):
    return {f: json.loads(row[c]) if f in ARRAY_FIELDS else row[c]
            for f, c in zip(FIELDS, COLUMNS)}


def _public(conn, project, row, key=None, preset=None):
    if row is None:
        version, fields = preset
        return dict(fields, id=None, project=project, slug="builtin-" + key,
                    revision=0, builtin=dict(key=key, version=version,
                                            customized=False, available_version=version),
                    created=None, updated=None, deleted=None)
    fields = _fields(row)
    key = row["builtin_key"]
    version = row["builtin_version"]
    revision = row["revision"]
    builtin = None
    grants = skill_sources.grants(conn, project, row["id"])
    if key is not None:
        customized = bool(grants) or _recipe_hash(fields) != row["builtin_hash"]
        available = preset[0] if preset else None
        if available and available > version and not customized and not row["deleted"]:
            version, recipe = preset
            fields = dict(recipe, model=fields["model"])
            revision += 1
        builtin = dict(key=key, version=version, customized=customized,
                       available_version=available)
    fields["source_ids"] = [source["id"] for source in grants]
    if grants:
        fields["sources"] = grants
    return dict(fields, **{f: row[f] for f in
                         ("id", "project", "slug", "created", "updated", "deleted")},
                revision=revision, builtin=builtin)


def _require_project(conn, project):
    if db.get_project(conn, project) is None:
        raise KeyError("Unknown project.")
    _identifier("project", project)


def _lookup(conn, project, slug):
    _require_project(conn, project)
    row = conn.execute("SELECT * FROM skill_jobs WHERE project = ? AND slug = ?",
                       (project, slug)).fetchone()
    key = row["builtin_key"] if row is not None else slug.removeprefix("builtin-")
    preset = _preset(key) if key in BUILTIN_KEYS else None
    if row is None and (preset is None or slug != "builtin-" + key):
        raise KeyError("Unknown saved job.")
    return row, _public(conn, project, row, key, preset), preset


def show(conn, project, slug):
    from pmtool import skill_schedules
    job = _lookup(conn, project, slug)[1]
    job.update(skill_schedules.job_fields(conn, job))
    return {"job": job}


def has_open_run(conn, project, job_id=None):
    sql = "SELECT 1 FROM skill_runs WHERE project = ? AND state IN " + OPEN_SQL
    params = (project,)
    if job_id is not None:
        sql += " AND job_id = ?"
        params += (job_id,)
    return conn.execute(sql + " LIMIT 1", params).fetchone() is not None


def _disabled_reason(conn, job, model, open_run):
    if job["deleted"]:
        return DELETED_JOB
    if open_run:
        return OPEN_JOB
    source_reason = skill_sources.run_disabled_reason(job, choice=model)
    if source_reason:
        return source_reason
    if model is None:
        return NO_MODEL
    if job["budget_cents"] is not None and not model["priced"]:
        return NO_PRICE
    key = (job["builtin"] or {}).get("key")
    if key == "sprint-status" and not db.active_sprint(conn, job["project"]):
        return "Choose an active sprint."
    if key in ("tidy-knowledge", source_standup.KEY):
        from pmtool import kb
        if not kb.enabled(conn, job["project"]):
            return "Enable Knowledge for this project to run this job."
    return None


def list_jobs(conn, project, deleted=False):
    from pmtool import skill_schedules, skill_source_privacy
    _require_project(conn, project)
    visible = skill_source_privacy.visible_run(conn)
    rows = conn.execute(
        "SELECT j.*, r.id AS run_id, r.state AS run_state, r.updated AS run_updated,"
        " EXISTS (SELECT 1 FROM skill_runs WHERE job_id = j.id AND state IN "
        + OPEN_SQL + " AND " + visible + ") AS open_run"
        " FROM skill_jobs j LEFT JOIN skill_runs r ON r.id = ("
        " SELECT id FROM skill_runs WHERE project = j.project AND job_id = j.id AND " + visible +
        " ORDER BY id DESC LIMIT 1) WHERE j.project = ?"
        " ORDER BY j.title COLLATE NOCASE, j.slug", (project,)).fetchall()
    builtins = {r["builtin_key"]: r for r in rows if r["builtin_key"] is not None}
    entries = []
    for key in BUILTIN_KEYS:
        row = builtins.get(key)
        preset = _preset(key)
        if row is not None or preset is not None:
            entries.append((row, _public(conn, project, row, key, preset)))
    entries.extend((r, _public(conn, project, r)) for r in rows
                   if r["builtin_key"] is None)
    choices = _choice_map(conn)
    jobs = []
    for row, job in entries:
        if job["deleted"] and not deleted:
            continue
        job["latest_run"] = (dict(id=row["run_id"], state=row["run_state"],
                                  updated=row["run_updated"])
                             if row is not None and row["run_id"] is not None
                             else None)
        job["run_disabled_reason"] = _disabled_reason(
            conn, job, choices.get(job["model"]), row is not None and row["open_run"])
        job.update(skill_schedules.job_fields(conn, job))
        jobs.append(job)
    return dict(project=project, jobs=jobs, models=list(choices.values()))


def _values(fields):
    return tuple(encode(fields[f]) if f in ARRAY_FIELDS else fields[f] for f in FIELDS)


def _insert(conn, project, slug, fields, key=None, version=None):
    now = db.now()
    columns = ("project", "slug", *COLUMNS, "revision", "builtin_key",
               "builtin_version", "builtin_hash", "created", "updated")
    values = (project, slug, *_values(fields), 1, key, version,
              _recipe_hash(fields) if key is not None else None, now, now)
    return conn.execute(
        "INSERT INTO skill_jobs (%s) VALUES (%s)"
        % (", ".join(columns), ", ".join("?" for _ in values)), values).lastrowid


def _update(conn, job_id, values, revision):
    changes = dict(values, revision=revision, updated=db.now())
    conn.execute("UPDATE skill_jobs SET %s WHERE id = ?" %
                 ", ".join(column + " = ?" for column in changes),
                 (*changes.values(), job_id))


def _event(job):
    return {"slug": job["slug"], "revision": job["revision"]}


def _new_job(conn, project, slug, fields):
    if conn.execute("SELECT 1 FROM skill_jobs WHERE project = ? AND slug = ?",
                    (project, slug)).fetchone():
        raise Invalid("slug", "This saved job slug is already in use.")
    count = conn.execute(
        "SELECT count(*) FROM skill_jobs WHERE project = ? AND deleted IS NULL"
        " AND builtin_key IS NULL", (project,)).fetchone()[0]
    if count >= 100:
        raise Invalid("slug", "A project can have up to 100 active custom saved jobs.")
    job_id = _insert(conn, project, slug, fields)
    if fields.get("source_ids"):
        skill_sources.write_grants(conn, project, job_id, fields["source_ids"])
    out = show(conn, project, slug)
    return out, _event(out["job"])


def _write_definition(conn, project, action, fields, writer, change):
    def apply(prepared):
        normalized = {field: _text(field, value, *TEXT_LIMITS[field])
                      for field, value in prepared.items()}
        return change(dict(fields, **normalized))

    text_fields = {field: fields[field] for field in TEXT_LIMITS if field in fields}
    return db.log_event(conn, project, "skill_job_" + action, None, change=apply,
                        writer=writer, text_fields=text_fields)


def add(conn, project, body, *, writer):
    _keys(body, ("slug", *EDITABLE_FIELDS))
    slug = _slug(body.get("slug"))
    fields = _definition({k: v for k, v in body.items() if k != "slug"})

    def change(prepared):
        _require_project(conn, project)
        skill_sources.check_grants(conn, prepared, ())
        _check_definition(prepared, _choice_map(conn))
        return _new_job(conn, project, slug, prepared)

    return _write_definition(conn, project, "add", fields, writer, change)


def materialize(conn, project, slug, revision, *, allow_deleted=False):
    """Check the displayed revision and persist the effective preset.

    Call from within the immediate transaction that edits, deletes or starts
    the job. A failed mutation rolls back any first insert or upgrade.
    """
    _int("revision", revision, 0)
    row, job, preset = _lookup(conn, project, slug)
    return _materialize(conn, project, row, job, preset, revision, allow_deleted)


def _materialize(conn, project, row, job, preset, revision, allow_deleted):
    if revision != job["revision"]:
        raise Conflict(STALE)
    job_id = job["id"]
    if job_id is not None and has_open_run(conn, project, job_id):
        raise Conflict(OPEN_JOB)
    if job["deleted"] and not allow_deleted:
        raise Conflict(DELETED_JOB)
    builtin = job["builtin"]
    if row is None:
        job_id = _insert(conn, project, job["slug"], job, builtin["key"],
                         builtin["version"])
    elif revision != row["revision"]:
        values = dict(zip(COLUMNS, _values(job)),
                      builtin_version=builtin["version"], builtin_hash=_recipe_hash(job))
        _update(conn, job_id, values, revision)
    else:
        return job
    row = conn.execute("SELECT * FROM skill_jobs WHERE id = ?", (job_id,)).fetchone()
    return _public(conn, project, row, preset=preset)


def edit(conn, project, slug, body, *, writer):
    _keys(body, ("revision", "changes"))
    changes = _definition(body.get("changes"), partial=True)
    revision = _int("revision", body.get("revision"), 0)

    def change(prepared):
        row, effective, preset = _lookup(conn, project, slug)
        job = _materialize(conn, project, row, effective, preset, revision, False)
        fields = {f: job[f] for f in EDITABLE_FIELDS}
        updated = dict(fields, **prepared)
        skill_sources.check_grants(conn, updated, fields["source_ids"],
                                   explicit="source_ids" in changes)
        _check_definition(updated, _choice_map(conn), check_model="model" in changes)
        if updated != fields:
            _update(conn, job["id"], dict(zip(COLUMNS, _values(updated))),
                    job["revision"] + 1)
            if updated["source_ids"] != fields["source_ids"]:
                skill_sources.write_grants(conn, project, job["id"], updated["source_ids"])
        out = show(conn, project, slug)
        changed = row is None or out["job"]["revision"] != row["revision"]
        return out, _event(out["job"]) if changed else None

    return _write_definition(conn, project, "edit", changes, writer, change)


def copy(conn, project, source, body, *, writer):
    _keys(body, ("slug", "title", "builtin_version"))
    slug = _slug(body.get("slug"))
    builtin = body.get("builtin_version", False)
    if type(builtin) is not bool:
        raise Invalid("builtin_version", "Use true or false.")
    submitted = {"title": _text("title", body["title"], 1, 80)} if "title" in body else {}

    def change(prepared):
        _, job, preset = _lookup(conn, project, source)
        if builtin:
            if preset is None:
                raise Invalid("builtin_version", "This saved job has no packaged version.")
            fields = dict(preset[1], model=job["model"])
        else:
            fields = {f: job[f] for f in FIELDS}
        fields["source_ids"] = []
        if "title" in prepared:
            fields.update(prepared)
        else:
            stem = fields["title"].encode("utf-8")[:73].decode("utf-8", "ignore")
            fields["title"] = stem.rstrip() + " (copy)"
        return _new_job(conn, project, slug, fields)

    return _write_definition(conn, project, "copy", submitted, writer, change)


def delete(conn, project, slug, revision):
    from pmtool import skill_schedules
    with db.write_tx(conn):
        job = materialize(conn, project, slug, revision, allow_deleted=True)
        if job["deleted"]:
            return show(conn, project, slug)
        skill_schedules.disable_deleted_job(conn, job)
        _update(conn, job["id"], {"deleted": db.now()}, job["revision"] + 1)
        if job["source_ids"]:
            skill_sources.write_grants(conn, project, job["id"], [])
        out = show(conn, project, slug)
        db.log_event(conn, project, "skill_job_delete", None,
                     _event(out["job"]))
        return out
