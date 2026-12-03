"""Where a secret could be stored, column by column, and what stops it.

Every column of every table in the task store is in :data:`COLUMNS`, as
one of:

* :data:`TEXT`: free text, masked when it is written (agent text always;
  the user's own text is stored as typed with a warning, see
  :mod:`pmtool.text_mask`), or always masked (event data, prefs). JSON
  columns (:data:`JSON`) are masked value by value.
* :data:`IDENT`: an identifier (slug, label, name, branch, glob, model
  id...). A secret in it is refused when it is written
  (:func:`pmtool.text_mask.check_identifier`, "... looks like a secret;
  choose another ..."): silently changing an identifier would break what
  refers to it. The note says where it is checked, or which checked
  identifier it is made from.
* :data:`OPAQUE`: ids, enums, timestamps, numbers, flags: nothing a
  secret fits in (or, for ``key_hint``, the 4 characters the secret
  store shows by design).

:data:`EXTERNAL` lists data read from outside the DB (git, template
files) that is shown on the board or in ``pm`` output: masked when it is
read, since git history can't be rewritten and files are written
outside pm.

``tests/test_secret_columns.py`` fails for a column that is not here, so
a migration that adds one has to say how it is covered. ``pm doctor
secrets`` scans every TEXT and IDENT column (:func:`scanned`). Standard
library only.
"""

TEXT = "text"
IDENT = "identifier"
OPAQUE = "opaque"

_ID = (OPAQUE, "row id")
_TS = (OPAQUE, "timestamp")
_PROJECT = (IDENT, "project name (db.upsert_project)")
_TASK = (IDENT, "project--slug (db._clean_slug)")

_PROV = {
    "writer": (OPAQUE, "enum (user, agent)"),
    "author": (OPAQUE, "enum (kb.AUTHORS)"),
    "host": (OPAQUE, "enum (kb.HOSTS; import: claims from a file, "
                     "kb_import.apply)"),
    "task": (IDENT, "a task slug (kb.clean_provenance: db._clean_slug; "
                    "an imported row may name a task the project lacks)"),
    "run": (OPAQUE, "number"),
    "model": (IDENT, "kb.clean_provenance (check_identifier)"),
    "commit_sha": (OPAQUE, "7-40 hex characters (kb.clean_provenance)"),
}

COLUMNS = {
    "skill_sources": {
        "id": _ID, "kind": (OPAQUE, "source kind enum"),
        "name": (IDENT, "source name validated by skill_sources"),
        "config_json": (TEXT, "JSON (scope identifiers always checked by skill_sources)"),
        "state": (OPAQUE, "connection state enum"),
        "content": (OPAQUE, "source content enum"), "paused": (OPAQUE, "boolean"),
        "proposed_digest": (OPAQUE, "source bundle digest"),
        "proposal_project": _PROJECT, "proposer_task": (IDENT, "task slug"),
        "proposer": (OPAQUE, "caller role or hash of the proposing session"),
        "approved_digest": (OPAQUE, "source bundle digest"),
        "checks_json": (OPAQUE, "conformance booleans and counts"),
        "last_try_json": (OPAQUE, "fixed reason and counts"),
        "created": _TS, "removed": _TS},
    "skill_source_approvals": {
        "id": _ID, "source_id": _ID, "project": _PROJECT, "proposer_task": (IDENT, "task slug"),
        "digest": (OPAQUE, "source bundle digest"), "approver": (OPAQUE, "user or PM"),
        "python_version": (OPAQUE, "source interpreter implementation and version"),
        "acks_json": (OPAQUE, "review flag numbers, lines and fixed labels"),
        "checks_json": (OPAQUE, "conformance booleans and counts"), "created": _TS},
    "skill_job_sources": {"project": _PROJECT, "job_id": _ID, "source_id": _ID},
    "skill_source_outputs": {
        "event_id": _ID, "run_id": _ID, "object_id": _ID,
        "kind": (OPAQUE, "output kind enum"),
        "sources_json": (TEXT, "JSON (always unwritten until the source output writer lands)"),
        "row_hash": (OPAQUE, "SHA-256 row hash")},
    "skill_source_undos": {
        "run_id": _ID, "created": _TS,
        "knowledge": (OPAQUE, "count"), "triage": (OPAQUE, "count")},
    "skill_jobs": {
        "id": _ID, "project": _PROJECT,
        "slug": (IDENT, "saved job slug (skills validation)"),
        "title": (TEXT, "db.log_event (definition text prepared for its writer)"),
        "description": (TEXT, "db.log_event (definition text prepared for its writer)"),
        "instructions": (TEXT, "db.log_event (definition text prepared for its writer)"),
        "commands_json": (TEXT, "JSON array (always from a fixed capability list)"),
        "read_folders_json": (TEXT, "JSON array (paths always identifier-checked)"),
        "write_folders_json": (TEXT, "JSON array (paths always identifier-checked)"),
        "model": (IDENT, "registry name (skills validation)"),
        "max_minutes": (OPAQUE, "integer limit"),
        "budget_cents": (OPAQUE, "integer limit"),
        "revision": (OPAQUE, "revision counter"),
        "builtin_key": (IDENT, "shipped preset identifier"),
        "builtin_version": (OPAQUE, "version counter"),
        "builtin_hash": (OPAQUE, "SHA-256 of the shipped recipe"),
        "created": _TS, "updated": _TS, "deleted": _TS},
    "skill_runs": {
        "id": _ID, "project": _PROJECT, "job_id": _ID,
        "job_revision": (OPAQUE, "revision counter"),
        "state": (OPAQUE, "run state enum"),
        "reason": (OPAQUE, "run reason enum"),
        "started": _TS, "updated": _TS, "ended": _TS,
        "segment": (OPAQUE, "segment counter"),
        # No production path writes run rows before the run engine lands.
        **{c: (TEXT, "JSON (always unwritten until the run engine)") for c in
           ("snapshot_json", "runtime_json", "question_json", "answer_json",
            "result_json", "usage_json")}},
    "skill_scheduler": {
        **dict.fromkeys((
         "id", "revision", "paused", "timer_state", "backend",
         "tick_token_hash", "last_tick", "activated_at", "scan_after",
         "timer_error", "daily_cap_cents", "budget_day",),
                        (OPAQUE, "schedule metadata"))},
    "skill_schedules": {
        "rule_json": (TEXT, "JSON rule (always from fixed values and a checked zone name)"),
        **dict.fromkeys((
         "job_id", "revision", "approved_job_revision", "generation",
         "state", "skip_next", "failures", "failed_at", "anchor",
         "through_utc", "next_due", "through_event", "updated",),
                        (OPAQUE, "schedule metadata"))},
    "skill_schedule_attempts": {
        "trigger_json": (TEXT, "JSON trigger snapshot (always unwritten until the schedule run engine)"),
        **dict.fromkeys((
         "id", "job_id", "schedule_revision", "schedule_generation",
         "source", "due_utc", "event_id", "observed", "outcome", "reason",
         "run_id", "budget_day", "reserved_cents", "charged_cents",),
                        (OPAQUE, "schedule metadata"))},
    "skill_schedule_deleted_spend": {
        **dict.fromkeys((
         "day", "charged_cents",),
                        (OPAQUE, "schedule metadata"))},
    "comments": {
        "id": _ID, "task_id": _TASK,
        "author": (OPAQUE, "enum (comments.AUTHORS)"),
        "body": (TEXT, "comments.add_comment, edit_comment (writer)"),
        "created": _TS, "edited": _TS},
    "events": {
        "id": _ID, "ts": _TS, "project": _PROJECT, "task_id": _TASK,
        "kind": (OPAQUE, "event kind (code)"),
        "data": (TEXT, "db._log (always masked)"),
        "host_session": (IDENT, "<host>:<8 chars of a session id> "
                                "(event_host.writer: hosts.detect, "
                                "text_mask.check_session_id)")},
    "favourites": {
        "project": _PROJECT, "kind": (OPAQUE, "enum"),
        "ref": (IDENT, "a task slug or view id (views._resolve)"),
        "task_id": _TASK, "view_id": _ID, "position": (OPAQUE, "number"),
        "created": _TS},
    "host_sessions": {
        "project": _PROJECT,
        "host": (OPAQUE, "enum (hosts.KINDS, from plugin_trust.HOST_KINDS)"),
        "session_id": (IDENT, "a session id (hosts.detect, hosts.claim: "
                              "text_mask.check_session_id)"),
        "pid": (OPAQUE, "number"), "first_seen": _TS, "last_seen": _TS,
        "demoted_at": _TS},
    "images": {
        "id": (OPAQUE, "32 hex characters (images.write_file: "
                       "secrets.token_hex)"),
        "project": _PROJECT, "task_id": _TASK,
        "type": (OPAQUE, "enum (images.TYPES)"),
        "bytes": (OPAQUE, "number"), "width": (OPAQUE, "number"),
        "height": (OPAQUE, "number"),
        "sha256": (OPAQUE, "64 hex characters (hashlib)"),
        "author": (OPAQUE, "enum (images.AUTHORS)"),
        "state": (OPAQUE, "enum (draft, attached)"),
        "draft_key": (IDENT, "task:SLUG, squad:NAME or request:ID of an "
                             "item that waits on the user (images."
                             "check_key: made from checked identifiers)"),
        "owner": (OPAQUE, "enum (images.OWNERS)"),
        "event_id": _ID, "squad_message_id": _ID, "request_message_id": _ID,
        "position": (OPAQUE, "number"),
        "created": _TS, "attached": _TS, "removed": _TS},
    "inbox_seen": {
        "project": _PROJECT, "last_seen": _TS,
        "last_event_id": _ID},
    "inbox_state": {
        "project": _PROJECT,
        "item_key": (IDENT, "made from kind and slug (inbox.check_item_key)"),
        "task_id": _TASK, "read_at": _TS, "snoozed_until": _TS,
        "updated": _TS},
    "kb_attempts": dict(_PROV, **{
        "id": _ID, "entry_id": _ID, "seq": (OPAQUE, "number"),
        "change": (TEXT, "kb.add_attempt (writer; pm kb import writes "
                       "as an agent: kb_import.apply)"),
        "rationale": (TEXT, "kb.add_attempt (writer; pm kb import writes "
                       "as an agent: kb_import.apply)"),
        "predicted": (TEXT, "kb.add_attempt (writer; pm kb import writes "
                       "as an agent: kb_import.apply)"),
        "files": (IDENT, "kb.clean_files (check_identifier)"),
        "created": _TS}),
    "kb_entries": {
        "id": _ID, "project": _PROJECT,
        "slug": (IDENT, "db._clean_slug"),
        "kind": (OPAQUE, "enum (kb.KINDS)"),
        "title": (TEXT, "kb.add_entry, edit_entry (writer)"),
        "summary": (TEXT, "kb.add_entry, edit_entry (writer)"),
        "body": (TEXT, "kb.add_entry, edit_entry (writer)"),
        "tags": (IDENT, "kb.clean_tags (db.clean_label)"),
        "removed": _TS, "created": _TS, "updated": _TS},
    "kb_history": dict(_PROV, **{
        "id": _ID, "entry_id": _ID, "action": (OPAQUE, "enum (kb.ACTIONS)"),
        "before": (TEXT, "kb.add_entry, edit_entry, link_task, unlink_task, "
                         "remove_entry, restore_entry (writer; values as "
                         "stored in kb_entries)"),
        "after": (TEXT, "kb.add_entry, edit_entry, link_task, unlink_task, "
                        "remove_entry, restore_entry (writer; values as "
                        "stored in kb_entries)"),
        "created": _TS}),
    "kb_links": {
        "entry_id": _ID, "task": (IDENT, "a task slug (db._clean_slug)"),
        "created": _TS},
    "kb_outcomes": dict(_PROV, **{
        "id": _ID, "attempt_id": _ID,
        "status": (OPAQUE, "enum (kb.STATUSES)"),
        "observed": (TEXT, "kb.add_attempt, record_outcome (writer; pm kb "
                           "import writes as an agent: kb_import.apply)"),
        "corrects": _ID, "created": _TS}),
    "milestones": {
        "id": _ID, "project": _PROJECT,
        "name": (TEXT, "milestones.add_milestone, update_milestone (writer)"),
        "goal": (TEXT, "milestones.add_milestone, update_milestone (writer)"),
        "target": (OPAQUE, "date"), "status": (OPAQUE, "enum"),
        "position": (OPAQUE, "number (add_milestone, move_milestone)"),
        "created": _TS, "updated": _TS, "closed": _TS},
    "models": {
        "name": (IDENT, "models.check_name"),
        "provider": (OPAQUE, "enum"),
        "model_id": (IDENT, "models._clean"),
        "base_url": (IDENT, "models._clean (and no user:password)"),
        "api_key_env": (IDENT, "models._clean"),
        "runner": (IDENT, "models._clean"),
        "options": (IDENT, "models._clean (names and values)"),
        "enabled": (OPAQUE, "flag"), "has_key": (OPAQUE, "flag"),
        "key_hint": (OPAQUE, "last 4 characters of the stored key, by "
                             "design"),
        "created": _TS, "updated": _TS},
    "pm_roles": {
        "project": _PROJECT,
        "host": (OPAQUE, "enum (hosts.KINDS)"),
        "session_id": (IDENT, "a session id (hosts.claim: "
                              "text_mask.check_session_id)"),
        "pid": (OPAQUE, "number"), "since": _TS,
        "how": (OPAQUE, "enum (hosts._HOW)")},
    "prefs": {
        "scope": (OPAQUE, "enum"), "project": _PROJECT,
        "key": (IDENT, "prefs.check_key"),
        "value": (TEXT, "prefs.set_pref (always masked)"),
        "updated": _TS},
    "projects": {
        "name": (IDENT, "db.upsert_project"),
        "goal": (TEXT, "db.upsert_project (writer)"),
        "base": (IDENT, "db.upsert_project (a branch name)"),
        "test_cmd": (TEXT, "db.upsert_project (writer)"),
        "conventions": (TEXT, "db.upsert_project (writer)"),
        "prefers_pr": (OPAQUE, "flag"), "updated": _TS,
        "auto_merge": (OPAQUE, "flag"), "max_workers": (OPAQUE, "number"),
        "worker_model": (IDENT, "a registered model name"),
        "auto_push": (OPAQUE, "flag"),
        "archive_after_days": (OPAQUE, "number"),
        "hidden": (OPAQUE, "flag")},
    "request_messages": {
        "id": _ID, "request_id": _ID, "author": (OPAQUE, "enum"),
        "body": (TEXT, "requests_store.add_message (writer, JSON by value)"),
        "created": _TS},
    "requests": {
        "id": _ID, "project": _PROJECT,
        "body": (TEXT, "requests_store.add_request (writer)"),
        "status": (OPAQUE, "enum"),
        "reply": (TEXT, "requests_store.update_request (writer)"),
        "task_slugs": (IDENT, "slugs (db._clean_slug)"),
        "session_id": (IDENT, "a session id (requests_store._clean: "
                              "text_mask.check_session_id)"),
        "pid": (OPAQUE, "number"), "cost_usd": (OPAQUE, "number"),
        "created": _TS, "updated": _TS},
    "sprint_updates": {
        "id": _ID, "project": _PROJECT,
        "sprint": (IDENT, "a sprint name (db._clean_sprint_name)"),
        "health": (OPAQUE, "enum"),
        "body": (TEXT, "sprint_updates.add_sprint_update (writer)"),
        "author": (OPAQUE, "enum"), "created": _TS},
    "sprints": {
        "id": _ID, "project": _PROJECT,
        "name": (IDENT, "db._clean_sprint_name"),
        "goal": (TEXT, "db.add_sprint (writer)"),
        "status": (OPAQUE, "enum"), "position": (OPAQUE, "number"),
        "started": _TS, "closed": _TS,
        "retro": (IDENT, "slugs and counts (db._retro)"),
        "created": _TS, "updated": _TS, "milestone_id": _ID},
    "insight_runs": {
        "id": _ID, "project": _PROJECT,
        "kind": (OPAQUE, "enum (insights_store.RUN_KINDS)"),
        "sprint": (IDENT, "a sprint that exists (insights_store.start_run: "
                          "db._clean_sprint_name)"),
        "state": (OPAQUE, "enum (insights_store.RUN_STATES)"),
        "reason": (TEXT, "insights_store.fail_run (always)"),
        "activity": (TEXT, "insights_store.set_activity (always)"),
        "sources": (OPAQUE, "{name: count} (insights_store._sources)"),
        "model": (IDENT, "insights_store._record_fields "
                         "(check_identifier)"),
        "session": (IDENT, "insights_store._record_fields "
                           "(check_identifier)"),
        "commit_sha": (OPAQUE, "7-40 hex characters "
                               "(insights_store._record_fields)"),
        "cost_usd": (OPAQUE, "number"), "turns": (OPAQUE, "number"),
        "dropped": (OPAQUE, "number"),
        "started_by": (OPAQUE, "enum (you, pm)"),
        "started": _TS, "ended": _TS},
    "insights": {
        "id": _ID, "run": _ID, "project": _PROJECT,
        "key": (IDENT, "insights_store.clean_insight (check_identifier)"),
        "rank": (OPAQUE, "number"),
        "headline": (TEXT, "insights_store.add_insight (always)"),
        "facts": (TEXT, "insights_store.add_insight (always)"),
        "why": (TEXT, "insights_store.add_insight (always)"),
        "change": (TEXT, "insights_store.add_insight (always)"),
        "trend": (TEXT, "insights_store.add_insight (always; JSON by "
                        "value)"),
        "actions": (TEXT, "insights_store.add_insight (always; JSON by "
                          "value)"),
        "receipts": (TEXT, "insights_store.add_insight (always; JSON by "
                           "value)"),
        "created": _TS},
    "insight_reactions": {
        "id": _ID, "insight": _ID, "project": _PROJECT,
        "kind": (OPAQUE, "enum (insights_store.REACTIONS)"),
        "text": (TEXT, "insights_store.add_reaction (writer)"),
        "action": (OPAQUE, "number"),
        "ref": (IDENT, "a task or kb slug, a roadmap item id or a setting "
                       "name (insights_store._clean_ref)"),
        "author": (OPAQUE, "enum (you, pm)"), "at": _TS},
    "insight_questions": {
        "id": _ID, "insight": _ID, "project": _PROJECT, "run": _ID,
        "key": (IDENT, "the insight's key (insights_store.clean_insight)"),
        "text": (TEXT, "insights_ask.add_question (writer)"),
        "author": (OPAQUE, "enum (you)"),
        "state": (OPAQUE, "enum (insights_ask.STATES)"),
        "answer": (TEXT, "insights_ask.store_answer (always)"),
        "receipts": (TEXT, "insights_ask.store_answer (always; JSON by "
                           "value)"),
        "failure": (OPAQUE, "enum (stopped, refused)"),
        "reason": (TEXT, "insights_ask.fail_question (always)"),
        "problems": (TEXT, "insights_ask.fail_question (always; JSON by "
                           "value)"),
        "refusals": (OPAQUE, "number"), "spent": (OPAQUE, "number"),
        "session": (IDENT, "insights_ask.set_session (check_session_id)"),
        "resumed": (OPAQUE, "number"),
        "commit_sha": (OPAQUE, "7-40 hex characters (insights_run."
                               "head_commit)"),
        "cost_usd": (OPAQUE, "number"), "turns": (OPAQUE, "number"),
        "asked": _TS, "ended": _TS},
    "roadmap_items": {
        "id": _ID, "project": _PROJECT, "position": (OPAQUE, "number"),
        "title": (TEXT, "roadmap.add_item, update_item (writer)"),
        "goal": (TEXT, "roadmap.add_item, update_item (writer)"),
        "rationale": (TEXT, "roadmap.add_item, update_item (writer)"),
        "proposed_by": (OPAQUE, "enum (you, owner)"),
        "edited_by": (OPAQUE, "enum (you, owner)"),
        "state": (OPAQUE, "enum (roadmap.STATES)"),
        "sprint": (IDENT, "a sprint that exists (roadmap.mark_planned: "
                          "db._clean_sprint_name)"),
        "approved_at": _TS, "planned_at": _TS,
        "created": _TS, "updated": _TS},
    "roadmap_messages": {
        "id": _ID, "project": _PROJECT,
        "author": (OPAQUE, "enum (you, owner)"),
        "kind": (OPAQUE, "enum (text, questions, answers)"),
        "body": (TEXT, "roadmap.say, ask, answer (writer; JSON by value)"),
        "created": _TS},
    "roadmaps": {
        "project": _PROJECT,
        "vision": (TEXT, "roadmap.set_vision (writer)"),
        "vision_updated": _TS, "created": _TS, "updated": _TS},
    "route_rules": {
        "id": _ID, "project": _PROJECT, "position": (OPAQUE, "number"),
        "labels": (IDENT, "db.clean_label (routing._clean_values)"),
        "priorities": (IDENT, "enum values (routing._clean_values)"),
        "sizes": (IDENT, "enum values (routing.clean_size)"),
        "squads": (IDENT, "squad names that exist "
                          "(routing._clean_values: check_identifier)"),
        "model": (IDENT, "a registered model name (models.check_name)"),
        "created": _TS, "updated": _TS},
    "squad_messages": {
        "id": _ID, "project": _PROJECT, "squad_id": _ID,
        "author": (OPAQUE, "enum (you, pm, lead)"),
        "kind": (OPAQUE, "enum (text, question, answer)"),
        "body": (TEXT, "squad_messages.say, ask, answer (writer; JSON by "
                       "value)"),
        "created": _TS},
    "squad_reads": {
        "squad_id": _ID, "reader": (OPAQUE, "enum (you, pm, lead)"),
        "last_read": (OPAQUE, "number"), "updated": _TS},
    "squads": {
        "id": _ID, "project": _PROJECT,
        "name": (IDENT, "squads._clean_name"),
        "goal": (TEXT, "squads.add_squad, update_squad (writer)"),
        "scope": (IDENT, "squads._check_scope"),
        "status": (OPAQUE, "enum"),
        "lead_session": (IDENT, "a session id (squads._check_session: "
                                "text_mask.check_session_id)"),
        "lead_pid": (OPAQUE, "number"), "max_workers": (OPAQUE, "number"),
        "worker_model": (IDENT, "a registered model name"),
        "created": _TS, "updated": _TS},
    "task_deps": {"task_id": _TASK, "dep_id": _TASK},
    "task_relations": {"task_id": _TASK, "other_id": _TASK,
                       "kind": (OPAQUE, "enum"), "created": _TS},
    "tasks": {
        "id": _TASK, "project": _PROJECT,
        "slug": (IDENT, "db._clean_slug"),
        "title": (TEXT, "db.add_task, update_task (writer)"),
        "detail": (TEXT, "db.add_task, update_task (writer)"),
        "status": (OPAQUE, "enum"), "priority": (OPAQUE, "enum"),
        "owner": (OPAQUE, "enum"),
        "branch": (IDENT, "db.update_task"),
        "notes": (TEXT, "db.update_task (writer)"),
        "created": _TS, "updated": _TS,
        "sprint": (IDENT, "a sprint name"), "squad": (IDENT, "a squad name"),
        "labels": (IDENT, "db.clean_label"),
        "parent": (IDENT, "a task slug"), "rank": (OPAQUE, "number"),
        "model": (IDENT, "a registered model name (routing."
                         "check_task_model: models.check_name)"),
        "size": (OPAQUE, "enum (routing.SIZES)")},
    "triage": {
        "id": _ID, "project": _PROJECT,
        "title": (TEXT, "triage.add_item (writer)"),
        "detail": (TEXT, "triage.add_item (writer)"),
        "source": (OPAQUE, "enum"), "from_task": _TASK,
        "labels": (IDENT, "db.clean_label"),
        "suggested_priority": (OPAQUE, "enum"),
        "status": (OPAQUE, "enum"), "task_id": _TASK,
        "reason": (TEXT, "triage.decline (writer)"),
        "snoozed_until": (OPAQUE, "a timestamp or 'sprint:' + a checked "
                                  "sprint name (triage.parse_until)"),
        "created": _TS, "updated": _TS},
    "views": {
        "id": _ID, "project": _PROJECT,
        "name": (IDENT, "views.check_view_name"),
        "definition": (IDENT, "views.clean_definition (every string)"),
        "position": (OPAQUE, "number"), "created": _TS, "updated": _TS},
}

# SQLite's own tables.
INTERNAL = ("sqlite_sequence", "sqlite_stat1")

# Columns holding JSON: scanned value by value.
JSON = {("skill_sources", "config_json"), ("skill_source_outputs", "sources_json"),
        ("events", "data"), ("request_messages", "body"),
        ("prefs", "value"), ("models", "options"), ("views", "definition"),
        ("tasks", "labels"), ("triage", "labels"),
        ("requests", "task_slugs"), ("squads", "scope"),
        ("sprints", "retro"), ("kb_entries", "tags"),
        ("kb_attempts", "files"), ("kb_history", "before"),
        ("kb_history", "after"), ("route_rules", "labels"),
        ("route_rules", "priorities"), ("route_rules", "sizes"),
        ("route_rules", "squads"), ("roadmap_messages", "body"),
        ("squad_messages", "body"), ("insights", "trend"),
        ("insights", "actions"), ("insights", "receipts"),
        ("skill_jobs", "commands_json"), ("skill_jobs", "read_folders_json"),
        ("skill_jobs", "write_folders_json"), ("skill_runs", "snapshot_json"),
        ("skill_runs", "runtime_json"), ("skill_runs", "question_json"),
        ("skill_runs", "answer_json"), ("skill_runs", "result_json"),
        ("skill_runs", "usage_json"), ("skill_schedules", "rule_json"),
        ("skill_schedule_attempts", "trigger_json")}

# Read from git, shown on the board and in pm output: masked on read.
EXTERNAL = {
    "commit subjects (git links: detail sheet, /api/x/gitlinks)":
        "pmtool.gitlinks._commits",
    "merge commit subjects (git links)": "pmtool.gitlinks._fill",
    "branch commit list (pm review)": "pmtool.gitops.review",
    "git branch names (pm orient)": "pmtool.gitops.orient",
    "task template files (.pm/templates, <pm home>/templates)":
        "pmtool.task_templates.parse",
}


def scanned(kind):
    """``[(table, columns)]`` of the columns of class ``kind``."""
    return [(t, tuple(c for c, (k, _) in cols.items() if k == kind))
            for t, cols in sorted(COLUMNS.items())
            if any(k == kind for k, _ in cols.values())]
