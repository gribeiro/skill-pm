"""SQLite store for the pm tool. Standard library only.

All public functions return plain dicts / lists of dicts.
Every write function logs an event in the same transaction and commits.
"""

import contextlib
import functools
import itertools
import json
import os
import re
import sqlite3
import threading
import time

from pmtool import skill_schedule_schema, sprint_text
from datetime import datetime, timezone

# The secret masker (pmtool.text_mask) is imported by the writes that use
# it, not here: a command that only reads never loads it; pathlib by the
# functions that open the database (tests/test_startup_imports.py).

STATUSES = ("backlog", "in_progress", "review", "blocked", "done")
PRIORITIES = ("P0", "P1", "P2")
OWNERS = ("pm", "worker", "you")

PROJECT_FIELDS = ("goal", "base", "test_cmd", "conventions", "prefers_pr",
                  "auto_merge", "max_workers", "worker_model", "auto_push",
                  "archive_after_days", "hidden")
BOOL_PROJECT_FIELDS = ("prefers_pr", "auto_merge", "auto_push", "hidden")
TASK_FIELDS = ("title", "detail", "status", "priority", "owner", "branch",
               "notes", "depends_on", "sprint", "squad", "labels", "model",
               "size")
# Task labels: see clean_labels().
MAX_LABELS = 8
MAX_LABEL_LEN = 32
_LABEL_RE = re.compile(r"^[a-z0-9][a-z0-9 _-]*$")
SPRINT_STATUSES = ("planned", "active", "closed")
# Sprint names that would clash with CLI selectors (``--sprint all``).
RESERVED_SPRINT_NAMES = ("all", "*")
_SPRINT_NOTE_RE = re.compile(r"^\s*Sprint\s+(\d+)\s*:\s*(.*)$")


# ---------------------------------------------------------------- needs you
# The one "does this task need the user?" rule: ``pm status`` (and ``--all``)
# in pmtool.cli, ``pm status --squads`` and ``/api/squads`` (pmtool.squads)
# use it, and the board's needsYou()/isEscalation() in
# pmtool/static/state.js mirror it (tests/test_needs_rule.py checks both).

# Rank of a needs-you task: blocked first, then review, then the rest.
NEEDS_YOU_RANK = {"blocked": 0, "review": 1, "in_progress": 2, "backlog": 3}


def is_escalation(task):
    """True for a blocked task with owner ``pm``: it waits on the PM (a squad
    lead's supervisor), not on the user."""
    return task["status"] == "blocked" and task["owner"] == "pm"


def needs_you(task):
    """True if a task needs the user: not done, and owned by ``you`` (in
    review too: "Merge this?" is asked only then), or blocked with an owner
    other than ``pm`` (a blocked ``pm`` task is an escalation, see
    :func:`is_escalation`). A task in review owned by the PM, a worker or a
    lead is theirs to merge: it does not need you (needs-you-count-follows-
    owner-rule; the Needs you list, ``pm status`` and the board's badge
    and count all follow this one rule)."""
    status = task["status"]
    if status == "done":
        return False
    if task["owner"] == "you":
        return True
    return status == "blocked" and not is_escalation(task)


def _backfill_sprints(conn):
    """v3 backfill: tasks whose notes start ``Sprint N: <label>``.

    Creates sprint ``Sprint N`` (goal = the label, position N) per project
    and assigns those tasks to it. Sprints whose tasks are all done are
    closed; the lowest-numbered remaining one becomes active.
    """
    ts = now()
    found = {}  # (project, n) -> goal
    rows = conn.execute(
        "SELECT id, project, notes, status FROM tasks"
        " ORDER BY project, created, rowid").fetchall()
    members = {}
    for r in rows:
        first = (r["notes"] or "").splitlines()[0] if r["notes"] else ""
        m = _SPRINT_NOTE_RE.match(first)
        if not m:
            continue
        key = (r["project"], int(m.group(1)))
        found.setdefault(key, m.group(2).strip())
        members.setdefault(key, []).append((r["id"], r["status"]))
    for (project, n), goal in sorted(found.items()):
        name = "Sprint %d" % n
        tasks = members[(project, n)]
        closed = all(st == "done" for _, st in tasks)
        conn.execute(
            "INSERT INTO sprints (project, name, goal, status, position,"
            " closed, created, updated) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (project, name, goal, "closed" if closed else "planned", n,
             ts if closed else None, ts, ts))
        conn.executemany("UPDATE tasks SET sprint = ? WHERE id = ?",
                         [(name, tid) for tid, _ in tasks])
        _log(conn, project, "sprint_add", None,
             {"sprint": name, "goal": goal, "backfill": True,
              "tasks": len(tasks), "status":
              "closed" if closed else "planned"})
    for (project,) in conn.execute(
            "SELECT DISTINCT project FROM sprints").fetchall():
        row = conn.execute(
            "SELECT name FROM sprints WHERE project = ? AND status = 'planned'"
            " ORDER BY position, id LIMIT 1", (project,)).fetchone()
        if row is not None:
            conn.execute("UPDATE sprints SET status = 'active', started = ?"
                         " WHERE project = ? AND name = ?",
                         (ts, project, row["name"]))
            _log(conn, project, "sprint_start", None,
                 {"sprint": row["name"], "backfill": True})


# Ordered list of migrations; index i brings the schema to version i + 1.
# Append new entries to evolve the schema; never edit applied ones.
MIGRATIONS = [
    """
    CREATE TABLE projects (
        name TEXT PRIMARY KEY,
        goal TEXT,
        base TEXT,
        test_cmd TEXT,
        conventions TEXT,
        prefers_pr INTEGER NOT NULL DEFAULT 0,
        updated TEXT NOT NULL
    );
    CREATE TABLE tasks (
        id TEXT PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        slug TEXT NOT NULL,
        title TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'backlog'
            CHECK (status IN ('backlog','in_progress','review','blocked','done')),
        priority TEXT NOT NULL DEFAULT 'P1'
            CHECK (priority IN ('P0','P1','P2')),
        owner TEXT NOT NULL DEFAULT 'pm'
            CHECK (owner IN ('pm','worker','you')),
        branch TEXT NOT NULL DEFAULT '',
        notes TEXT NOT NULL DEFAULT '',
        created TEXT NOT NULL,
        updated TEXT NOT NULL,
        UNIQUE (project, slug)
    );
    CREATE TABLE task_deps (
        task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
        dep_id TEXT NOT NULL,
        PRIMARY KEY (task_id, dep_id)
    );
    CREATE TABLE events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT NOT NULL,
        project TEXT NOT NULL,
        task_id TEXT,
        kind TEXT NOT NULL,
        data TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX idx_tasks_project ON tasks(project);
    CREATE INDEX idx_task_deps_dep ON task_deps(dep_id);
    CREATE INDEX idx_events_project ON events(project, id);
    CREATE INDEX idx_events_task ON events(task_id, id);
    """,
    # v2: autonomy settings. auto_merge: the PM merges reviewed branches
    # itself; max_workers / worker_model: how many workers it runs at once
    # and which model they use.
    """
    ALTER TABLE projects ADD COLUMN auto_merge INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE projects ADD COLUMN max_workers INTEGER NOT NULL DEFAULT 6;
    ALTER TABLE projects ADD COLUMN worker_model TEXT NOT NULL DEFAULT 'opus';
    """,
    # v3: sprints. tasks.sprint holds the sprint name (NULL = unscheduled).
    # At most one active sprint per project (enforced in code).
    ("""
    CREATE TABLE sprints (
        id INTEGER PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        name TEXT NOT NULL,
        goal TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'planned'
            CHECK (status IN ('planned','active','closed')),
        position INTEGER NOT NULL,
        started TEXT,
        closed TEXT,
        retro TEXT NOT NULL DEFAULT '{}',
        created TEXT NOT NULL,
        updated TEXT NOT NULL,
        UNIQUE (project, name)
    );
    CREATE INDEX idx_sprints_project ON sprints(project, position);
    ALTER TABLE tasks ADD COLUMN sprint TEXT;
    """, _backfill_sprints),
    # v4: squads. A project split into squads, each with its own lead PM
    # agent and workers. scope is a JSON list of repo-relative path globs
    # the squad owns. tasks.squad names the owning squad (NULL = supervisor-level).
    # See pmtool/squads.py.
    """
    CREATE TABLE IF NOT EXISTS squads (
        id INTEGER PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        name TEXT NOT NULL,
        goal TEXT NOT NULL DEFAULT '',
        scope TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'idle'
            CHECK (status IN ('idle','running','stopped')),
        lead_session TEXT,
        lead_pid INTEGER,
        max_workers INTEGER NOT NULL DEFAULT 3,
        worker_model TEXT NOT NULL DEFAULT 'opus',
        created TEXT NOT NULL,
        updated TEXT NOT NULL,
        UNIQUE (project, name)
    );
    ALTER TABLE tasks ADD COLUMN squad TEXT;
    CREATE INDEX IF NOT EXISTS idx_tasks_squad ON tasks(project, squad);
    """,
    # v5: auto_push. After a successful ``pm merge`` push the base branch
    # to its upstream. A failed push pauses it (see ``push_paused``).
    """
    ALTER TABLE projects ADD COLUMN auto_push INTEGER NOT NULL DEFAULT 0;
    """,
    # v6: task labels. tasks.labels is a JSON list of label names, sorted
    # and de-duplicated (see clean_labels); existing tasks get [].
    """
    ALTER TABLE tasks ADD COLUMN labels TEXT NOT NULL DEFAULT '[]';
    """,
    # v7: storage for the board features (see docs/storage.md). Additive
    # only. Task-linked rows (comments, task favourites, inbox items about a
    # task) cascade when the task is deleted. models is seeded with the
    # Claude aliases plus any worker_model already in use; it never holds an
    # API key (has_key / key_hint describe a key kept elsewhere).
    """
    ALTER TABLE projects ADD COLUMN archive_after_days INTEGER NOT NULL
        DEFAULT 14;
    CREATE TABLE comments (
        id INTEGER PRIMARY KEY,
        task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
        author TEXT NOT NULL CHECK (author IN ('you','pm','worker')),
        body TEXT NOT NULL,
        created TEXT NOT NULL,
        edited TEXT
    );
    CREATE INDEX idx_comments_task ON comments(task_id, id);
    CREATE TABLE sprint_updates (
        id INTEGER PRIMARY KEY,
        project TEXT NOT NULL,
        sprint TEXT NOT NULL,
        health TEXT NOT NULL
            CHECK (health IN ('on-track','at-risk','off-track')),
        body TEXT NOT NULL DEFAULT '',
        author TEXT NOT NULL CHECK (author IN ('you','pm','worker')),
        created TEXT NOT NULL,
        FOREIGN KEY (project, sprint) REFERENCES sprints(project, name)
            ON DELETE CASCADE ON UPDATE CASCADE
    );
    CREATE INDEX idx_sprint_updates ON sprint_updates(project, sprint, id);
    CREATE TABLE views (
        id INTEGER PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        name TEXT NOT NULL,
        definition TEXT NOT NULL DEFAULT '{}',
        position INTEGER NOT NULL,
        created TEXT NOT NULL,
        updated TEXT NOT NULL,
        UNIQUE (project, name)
    );
    CREATE TABLE favourites (
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK (kind IN ('task','view')),
        ref TEXT NOT NULL,
        task_id TEXT REFERENCES tasks(id) ON DELETE CASCADE,
        view_id INTEGER REFERENCES views(id) ON DELETE CASCADE,
        position INTEGER NOT NULL,
        created TEXT NOT NULL,
        PRIMARY KEY (project, kind, ref),
        CHECK ((kind = 'task' AND task_id IS NOT NULL AND view_id IS NULL)
            OR (kind = 'view' AND view_id IS NOT NULL AND task_id IS NULL))
    );
    CREATE INDEX idx_favourites_task ON favourites(task_id);
    CREATE INDEX idx_favourites_view ON favourites(view_id);
    CREATE TABLE inbox_state (
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        item_key TEXT NOT NULL,
        task_id TEXT REFERENCES tasks(id) ON DELETE CASCADE,
        read_at TEXT,
        snoozed_until TEXT,
        updated TEXT NOT NULL,
        PRIMARY KEY (project, item_key)
    );
    CREATE INDEX idx_inbox_state_task ON inbox_state(task_id);
    CREATE TABLE inbox_seen (
        project TEXT PRIMARY KEY REFERENCES projects(name) ON DELETE CASCADE,
        last_seen TEXT NOT NULL,
        last_event_id INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE prefs (
        scope TEXT NOT NULL CHECK (scope IN ('global','project')),
        project TEXT NOT NULL DEFAULT '',
        key TEXT NOT NULL,
        value TEXT NOT NULL,
        updated TEXT NOT NULL,
        PRIMARY KEY (scope, project, key),
        CHECK ((scope = 'global' AND project = '')
            OR (scope = 'project' AND project <> ''))
    );
    CREATE TABLE models (
        name TEXT PRIMARY KEY,
        provider TEXT NOT NULL CHECK (provider IN
            ('anthropic','openai','openai-compatible','command')),
        model_id TEXT NOT NULL DEFAULT '',
        base_url TEXT NOT NULL DEFAULT '',
        api_key_env TEXT NOT NULL DEFAULT '',
        runner TEXT NOT NULL DEFAULT '',
        options TEXT NOT NULL DEFAULT '{}',
        enabled INTEGER NOT NULL DEFAULT 1,
        has_key INTEGER NOT NULL DEFAULT 0,
        key_hint TEXT NOT NULL DEFAULT '' CHECK (length(key_hint) <= 4),
        created TEXT NOT NULL,
        updated TEXT NOT NULL
    );
    INSERT INTO models (name, provider, model_id, runner, created, updated)
        VALUES ('opus', 'anthropic', 'opus', 'agent',
                strftime('%Y-%m-%dT%H:%M:%SZ', 'now'),
                strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
               ('sonnet', 'anthropic', 'sonnet', 'agent',
                strftime('%Y-%m-%dT%H:%M:%SZ', 'now'),
                strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
               ('haiku', 'anthropic', 'haiku', 'agent',
                strftime('%Y-%m-%dT%H:%M:%SZ', 'now'),
                strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
    INSERT OR IGNORE INTO models (name, provider, model_id, runner, created,
                                  updated)
        SELECT worker_model, 'anthropic', worker_model, 'agent',
               strftime('%Y-%m-%dT%H:%M:%SZ', 'now'),
               strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
        FROM (SELECT worker_model FROM projects
              UNION SELECT worker_model FROM squads)
        WHERE trim(worker_model) <> '';
    CREATE TABLE requests (
        id INTEGER PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        body TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'new' CHECK (status IN
            ('new','working','answered','planned','declined')),
        reply TEXT NOT NULL DEFAULT '',
        task_slugs TEXT NOT NULL DEFAULT '[]',
        session_id TEXT,
        pid INTEGER,
        cost_usd REAL,
        created TEXT NOT NULL,
        updated TEXT NOT NULL
    );
    CREATE INDEX idx_requests_project ON requests(project, id);
    CREATE TABLE request_messages (
        id INTEGER PRIMARY KEY,
        request_id INTEGER NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
        author TEXT NOT NULL CHECK (author IN ('you','assistant','pm')),
        body TEXT NOT NULL,
        created TEXT NOT NULL
    );
    CREATE INDEX idx_request_messages ON request_messages(request_id, id);
    """,
    # v8: sub-tasks and relations (pmtool/relations.py). Additive only.
    # tasks.parent is the parent task's id (NULL = top level). A
    # 'duplicate' row means task_id is a duplicate of other_id; a 'related'
    # row is symmetric, stored once with task_id < other_id.
    """
    ALTER TABLE tasks ADD COLUMN parent TEXT
        REFERENCES tasks(id) ON DELETE SET NULL;
    CREATE INDEX idx_tasks_parent ON tasks(parent);
    CREATE TABLE task_relations (
        task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
        other_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK (kind IN ('duplicate','related')),
        created TEXT NOT NULL,
        PRIMARY KEY (task_id, other_id, kind),
        CHECK (task_id <> other_id)
    );
    CREATE INDEX idx_task_relations_other ON task_relations(other_id);
    """,
    # v9: the triage queue (pmtool/triage.py). Additive only. Problems found
    # outside a task's scope wait here until they are accepted (task_id:
    # the task made from it), declined (reason), marked a duplicate
    # (task_id: the original) or snoozed (snoozed_until: a UTC time, or
    # "sprint:<name>" until that sprint starts). from_task is the task it
    # was found during. Both task columns are cleared when the task goes.
    """
    CREATE TABLE triage (
        id INTEGER PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        title TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT 'pm'
            CHECK (source IN ('worker','pm','you','qa','assistant')),
        from_task TEXT REFERENCES tasks(id) ON DELETE SET NULL,
        labels TEXT NOT NULL DEFAULT '[]',
        suggested_priority TEXT
            CHECK (suggested_priority IN ('P0','P1','P2')),
        status TEXT NOT NULL DEFAULT 'new'
            CHECK (status IN ('new','accepted','declined','duplicate',
                              'snoozed')),
        task_id TEXT REFERENCES tasks(id) ON DELETE SET NULL,
        reason TEXT NOT NULL DEFAULT '',
        snoozed_until TEXT,
        created TEXT NOT NULL,
        updated TEXT NOT NULL
    );
    CREATE INDEX idx_triage_project ON triage(project, status, id);
    CREATE INDEX idx_triage_from ON triage(from_task);
    CREATE INDEX idx_triage_task ON triage(task_id);
    """,
    # v10: manual order (pmtool/ranking.py). Additive only. tasks.rank is a
    # REAL, one sequence per project across statuses; the backfill numbers
    # each project's tasks in today's order (priority, then created) so
    # nothing moves on upgrade.
    ("""
    ALTER TABLE tasks ADD COLUMN rank REAL NOT NULL DEFAULT 0;
    CREATE INDEX idx_tasks_rank ON tasks(project, rank);
    """, lambda conn: _backfill_ranks(conn)),
    # v11: milestones (pmtool/milestones.py). Additive only. A milestone
    # names a goal delivered over several sprints; a sprint belongs to at
    # most one (sprints.milestone_id, set to NULL when the milestone goes).
    # Names are unique per project; target is a YYYY-MM-DD date or NULL.
    """
    CREATE TABLE milestones (
        id INTEGER PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        name TEXT NOT NULL,
        goal TEXT NOT NULL DEFAULT '',
        target TEXT,
        status TEXT NOT NULL DEFAULT 'open'
            CHECK (status IN ('open','closed')),
        position INTEGER NOT NULL,
        created TEXT NOT NULL,
        updated TEXT NOT NULL,
        closed TEXT,
        UNIQUE (project, name)
    );
    CREATE INDEX idx_milestones_project ON milestones(project, position);
    ALTER TABLE sprints ADD COLUMN milestone_id INTEGER
        REFERENCES milestones(id) ON DELETE SET NULL;
    CREATE INDEX idx_sprints_milestone ON sprints(milestone_id);
    """,
    # v12: the knowledge base (pmtool/kb.py, docs/kb/design.md). Additive
    # only, and IF NOT EXISTS so a half-applied copy can't fail it. One
    # entry per recurring problem or wiki page; its attempts and outcomes
    # are append-only (kb.py has no function that updates them; a
    # corrected outcome is a new row whose ``corrects`` names the old one);
    # kb_history records every change to an entry with before/after.
    # Provenance columns (writer, author, host, task, run, model,
    # commit_sha) are filled by pm from the environment and arguments.
    """
    CREATE TABLE IF NOT EXISTS kb_entries (
        id INTEGER PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        slug TEXT NOT NULL,
        kind TEXT NOT NULL DEFAULT 'problem'
            CHECK (kind IN ('problem','page')),
        title TEXT NOT NULL,
        summary TEXT NOT NULL DEFAULT '',
        body TEXT NOT NULL DEFAULT '',
        tags TEXT NOT NULL DEFAULT '[]',
        removed TEXT,
        created TEXT NOT NULL,
        updated TEXT NOT NULL,
        UNIQUE (project, slug)
    );
    CREATE INDEX IF NOT EXISTS idx_kb_entries_project
        ON kb_entries(project, removed, updated);
    CREATE TABLE IF NOT EXISTS kb_attempts (
        id INTEGER PRIMARY KEY,
        entry_id INTEGER NOT NULL REFERENCES kb_entries(id)
            ON DELETE CASCADE,
        seq INTEGER NOT NULL,
        change TEXT NOT NULL,
        rationale TEXT NOT NULL DEFAULT '',
        predicted TEXT NOT NULL DEFAULT '',
        files TEXT NOT NULL DEFAULT '[]',
        writer TEXT NOT NULL CHECK (writer IN ('user','agent')),
        author TEXT NOT NULL,
        host TEXT NOT NULL,
        task TEXT,
        run INTEGER,
        model TEXT,
        commit_sha TEXT,
        created TEXT NOT NULL,
        UNIQUE (entry_id, seq)
    );
    CREATE TABLE IF NOT EXISTS kb_outcomes (
        id INTEGER PRIMARY KEY,
        attempt_id INTEGER NOT NULL REFERENCES kb_attempts(id)
            ON DELETE CASCADE,
        status TEXT NOT NULL
            CHECK (status IN ('worked','failed','mixed','unknown')),
        observed TEXT NOT NULL DEFAULT '',
        corrects INTEGER REFERENCES kb_outcomes(id) ON DELETE CASCADE,
        writer TEXT NOT NULL CHECK (writer IN ('user','agent')),
        author TEXT NOT NULL,
        host TEXT NOT NULL,
        task TEXT,
        run INTEGER,
        model TEXT,
        commit_sha TEXT,
        created TEXT NOT NULL
    );
    CREATE UNIQUE INDEX IF NOT EXISTS idx_kb_outcomes_first
        ON kb_outcomes(attempt_id) WHERE corrects IS NULL;
    CREATE UNIQUE INDEX IF NOT EXISTS idx_kb_outcomes_corrects
        ON kb_outcomes(corrects) WHERE corrects IS NOT NULL;
    CREATE INDEX IF NOT EXISTS idx_kb_outcomes_attempt
        ON kb_outcomes(attempt_id, id);
    CREATE TABLE IF NOT EXISTS kb_links (
        entry_id INTEGER NOT NULL REFERENCES kb_entries(id)
            ON DELETE CASCADE,
        task TEXT NOT NULL,
        created TEXT NOT NULL,
        PRIMARY KEY (entry_id, task)
    );
    CREATE INDEX IF NOT EXISTS idx_kb_links_task ON kb_links(task);
    CREATE TABLE IF NOT EXISTS kb_history (
        id INTEGER PRIMARY KEY,
        entry_id INTEGER NOT NULL REFERENCES kb_entries(id)
            ON DELETE CASCADE,
        action TEXT NOT NULL CHECK (action IN
            ('add','edit','remove','restore','link','unlink')),
        before TEXT NOT NULL DEFAULT '{}',
        after TEXT NOT NULL DEFAULT '{}',
        writer TEXT NOT NULL CHECK (writer IN ('user','agent')),
        author TEXT NOT NULL,
        host TEXT NOT NULL,
        task TEXT,
        run INTEGER,
        model TEXT,
        commit_sha TEXT,
        created TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_kb_history_entry
        ON kb_history(entry_id, id);
    """,
    # v13: events by kind (db-batch-task-reads; docs/db-spike.md,
    # follow-up 4). push_paused, status_history (archive, the retro; pm
    # stats reads its own since stats-without-decoding-every-event), the
    # integration-branch checks and the json_extract lookups by kind read
    # one kind of one project; idx_events_project made them walk every
    # event of the project. Additive only and idempotent.
    """
    CREATE INDEX IF NOT EXISTS idx_events_kind ON events(project, kind, id);
    """,
    # v14: connected host sessions and the PM role (host-presence-pm-role;
    # docs/hosts.md). host_sessions: one row per host session that ran pm
    # in a project (heartbeat, at most once a minute); pm_roles: who is
    # the PM of a project. The preferred PM is a project pref
    # (hosts.preferred_pm), so projects is unchanged. Additive only and
    # idempotent: existing rows are untouched, and with no role row the
    # first eligible session claims the role (docs/hosts.md).
    """
    CREATE TABLE IF NOT EXISTS host_sessions (
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        host TEXT NOT NULL,
        session_id TEXT NOT NULL,
        pid INTEGER,
        first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL,
        demoted_at TEXT,
        PRIMARY KEY (project, host, session_id)
    );
    CREATE TABLE IF NOT EXISTS pm_roles (
        project TEXT PRIMARY KEY REFERENCES projects(name) ON DELETE CASCADE,
        host TEXT NOT NULL,
        session_id TEXT NOT NULL,
        pid INTEGER,
        since TEXT NOT NULL,
        how TEXT NOT NULL
    );
    """,
    # v15: model routing (task-model-routing; docs/routing.md). Additive
    # only: tasks.model (a registered model name that overrides the rules;
    # NULL = route by the rules) and tasks.size (S, M or L; NULL = not
    # set), and route_rules, a project's ordered rules (position from 1;
    # each condition is a JSON list, "any of"; an empty list is no
    # condition). Existing tasks get NULL for both: they route exactly as
    # before (the project's or squad's worker_model).
    """
    ALTER TABLE tasks ADD COLUMN model TEXT;
    ALTER TABLE tasks ADD COLUMN size TEXT
        CHECK (size IS NULL OR size IN ('S','M','L'));
    CREATE TABLE IF NOT EXISTS route_rules (
        id INTEGER PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        position INTEGER NOT NULL,
        labels TEXT NOT NULL DEFAULT '[]',
        priorities TEXT NOT NULL DEFAULT '[]',
        sizes TEXT NOT NULL DEFAULT '[]',
        squads TEXT NOT NULL DEFAULT '[]',
        model TEXT NOT NULL,
        created TEXT NOT NULL,
        updated TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_route_rules_project
        ON route_rules(project, position);
    """,
    # v16: the roadmap ("Plan future sprints"; roadmap-store;
    # docs/roadmap.md). One roadmap per project: roadmaps holds the
    # vision, roadmap_messages the dialogue between you and the product
    # owner run, roadmap_items the proposed sprint goals in order with
    # their state. Additive only and idempotent: three new tables, no
    # existing table or row is touched.
    """
    CREATE TABLE IF NOT EXISTS roadmaps (
        project TEXT PRIMARY KEY REFERENCES projects(name) ON DELETE CASCADE,
        vision TEXT NOT NULL DEFAULT '',
        vision_updated TEXT,
        created TEXT NOT NULL,
        updated TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS roadmap_messages (
        id INTEGER PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        author TEXT NOT NULL CHECK (author IN ('you','owner')),
        kind TEXT NOT NULL CHECK (kind IN ('text','questions','answers')),
        body TEXT NOT NULL,
        created TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_roadmap_messages_project
        ON roadmap_messages(project, id);
    CREATE TABLE IF NOT EXISTS roadmap_items (
        id INTEGER PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        position INTEGER NOT NULL DEFAULT 0,
        title TEXT NOT NULL,
        goal TEXT NOT NULL DEFAULT '',
        rationale TEXT NOT NULL DEFAULT '',
        proposed_by TEXT NOT NULL CHECK (proposed_by IN ('you','owner')),
        edited_by TEXT CHECK (edited_by IS NULL OR
                              edited_by IN ('you','owner')),
        state TEXT NOT NULL DEFAULT 'proposed' CHECK (state IN
            ('proposed','approved','planned','removed')),
        sprint TEXT,
        approved_at TEXT,
        planned_at TEXT,
        created TEXT NOT NULL,
        updated TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_roadmap_items_project
        ON roadmap_items(project, state, position);
    """,
    # v17: a squad's message thread (squad-msg-store;
    # docs/squad-messages.md). squad_messages is one stream per squad
    # between you, the PM and the squad's lead; squad_reads holds how far
    # each reader has read it. Both go with their squad (ON DELETE
    # CASCADE). Additive only and idempotent: two new tables, no existing
    # table or row is touched.
    """
    CREATE TABLE IF NOT EXISTS squad_messages (
        id INTEGER PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        squad_id INTEGER NOT NULL REFERENCES squads(id) ON DELETE CASCADE,
        author TEXT NOT NULL CHECK (author IN ('you','pm','lead')),
        kind TEXT NOT NULL CHECK (kind IN ('text','question','answer')),
        body TEXT NOT NULL,
        created TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_squad_messages_squad
        ON squad_messages(squad_id, id);
    CREATE INDEX IF NOT EXISTS idx_squad_messages_project
        ON squad_messages(project, id);
    CREATE TABLE IF NOT EXISTS squad_reads (
        squad_id INTEGER NOT NULL REFERENCES squads(id) ON DELETE CASCADE,
        reader TEXT NOT NULL CHECK (reader IN ('you','pm','lead')),
        last_read INTEGER NOT NULL DEFAULT 0,
        updated TEXT NOT NULL,
        PRIMARY KEY (squad_id, reader)
    );
    """,
    # v18: the Insights store (insights-store; docs/insights-store.md).
    # insight_runs is one analyst run (running, done or failed), insights
    # the conclusions a run wrote (receipts, trend and actions as JSON),
    # insight_reactions what the user did about one (acted, dismissed,
    # wrong, undo). All go with their project (ON DELETE CASCADE).
    # Additive only and idempotent: three new tables, no existing table or
    # row is touched.
    """
    CREATE TABLE IF NOT EXISTS insight_runs (
        id INTEGER PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK (kind IN ('close','manual')),
        sprint TEXT,
        state TEXT NOT NULL DEFAULT 'running' CHECK (state IN
            ('running','done','failed')),
        reason TEXT,
        activity TEXT NOT NULL DEFAULT '',
        sources TEXT NOT NULL DEFAULT '{}',
        model TEXT,
        session TEXT,
        commit_sha TEXT,
        cost_usd REAL,
        turns INTEGER,
        dropped INTEGER NOT NULL DEFAULT 0,
        started_by TEXT NOT NULL CHECK (started_by IN ('you','pm')),
        started TEXT NOT NULL,
        ended TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_insight_runs_project
        ON insight_runs(project, state, id);
    CREATE TABLE IF NOT EXISTS insights (
        id INTEGER PRIMARY KEY,
        run INTEGER NOT NULL REFERENCES insight_runs(id) ON DELETE CASCADE,
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        key TEXT NOT NULL,
        rank INTEGER NOT NULL,
        headline TEXT NOT NULL,
        facts TEXT NOT NULL,
        why TEXT NOT NULL DEFAULT '',
        change TEXT NOT NULL DEFAULT '',
        trend TEXT,
        actions TEXT NOT NULL DEFAULT '[]',
        receipts TEXT NOT NULL DEFAULT '[]',
        created TEXT NOT NULL,
        UNIQUE (run, key),
        UNIQUE (run, rank)
    );
    CREATE INDEX IF NOT EXISTS idx_insights_key
        ON insights(project, key, run);
    CREATE TABLE IF NOT EXISTS insight_reactions (
        id INTEGER PRIMARY KEY,
        insight INTEGER NOT NULL REFERENCES insights(id) ON DELETE CASCADE,
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK (kind IN
            ('acted','dismissed','wrong','undo')),
        text TEXT NOT NULL DEFAULT '',
        action INTEGER,
        ref TEXT,
        author TEXT NOT NULL CHECK (author IN ('you','pm')),
        at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_insight_reactions_insight
        ON insight_reactions(insight, id);
    """,
    # v19: questions about an insight (insights-dialogue;
    # docs/insights-store.md, section 14). One row per question the user
    # asked and the analyst's checked answer to it (receipts as JSON), or
    # why it has none. Goes with its insight (ON DELETE CASCADE) and its
    # project. Additive only and idempotent: one new table, no existing
    # table or row is touched.
    """
    CREATE TABLE IF NOT EXISTS insight_questions (
        id INTEGER PRIMARY KEY,
        insight INTEGER NOT NULL REFERENCES insights(id) ON DELETE CASCADE,
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        key TEXT NOT NULL,
        run INTEGER NOT NULL,
        text TEXT NOT NULL,
        author TEXT NOT NULL CHECK (author IN ('you')),
        state TEXT NOT NULL DEFAULT 'running' CHECK (state IN
            ('running','answered','failed')),
        answer TEXT NOT NULL DEFAULT '',
        receipts TEXT NOT NULL DEFAULT '[]',
        failure TEXT CHECK (failure IS NULL OR failure IN
            ('stopped','refused')),
        reason TEXT,
        problems TEXT NOT NULL DEFAULT '[]',
        refusals INTEGER NOT NULL DEFAULT 0,
        spent INTEGER NOT NULL DEFAULT 1,
        session TEXT,
        resumed INTEGER NOT NULL DEFAULT 0,
        commit_sha TEXT,
        cost_usd REAL,
        turns INTEGER,
        asked TEXT NOT NULL,
        ended TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_insight_questions_insight
        ON insight_questions(insight, id);
    CREATE INDEX IF NOT EXISTS idx_insight_questions_key
        ON insight_questions(project, key, id);
    CREATE INDEX IF NOT EXISTS idx_insight_questions_state
        ON insight_questions(project, state);
    """,
    # v20: which host session wrote each event (codex-transcripts-and-host-
    # on-events; docs/hosts.md, "Events name their host session"):
    # events.host_session, "<host>:<id>" with ids cut to 8 characters
    # (pmtool/event_host.py). Additive only: existing events keep NULL
    # (writer unknown), as do events of the user, scripts, the board and
    # the processes pm starts.
    """
    ALTER TABLE events ADD COLUMN host_session TEXT;
    """,
    # v21: images on Needs-you questions and answers (shots-store-api;
    # docs/spikes/needs-you-images.md, section 2.2; pmtool/images.py). One
    # row per image file <pm home>/images/<id>.<ext>: a draft of one
    # Needs-you item, or attached to a task's ask or answer event, a squad
    # message or a request message. Goes with its project, task, squad
    # message or request message (ON DELETE CASCADE); event_id has no
    # foreign key (events are history). No free text. Additive only and
    # idempotent: one new table, no existing table or row is touched.
    """
    CREATE TABLE IF NOT EXISTS images (
        id TEXT PRIMARY KEY CHECK (length(id) = 32),
        project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
        type TEXT NOT NULL CHECK (type IN ('png','jpeg','webp','gif')),
        bytes INTEGER NOT NULL,
        width INTEGER NOT NULL,
        height INTEGER NOT NULL,
        sha256 TEXT NOT NULL,
        author TEXT NOT NULL CHECK (author IN ('you','pm','lead','assistant')),
        state TEXT NOT NULL CHECK (state IN ('draft','attached')),
        draft_key TEXT,
        owner TEXT CHECK (owner IS NULL OR owner IN ('task_ask','task_answer',
            'squad_question','squad_answer','request_question',
            'request_answer')),
        task_id TEXT REFERENCES tasks(id) ON DELETE CASCADE,
        event_id INTEGER,
        squad_message_id INTEGER REFERENCES squad_messages(id)
            ON DELETE CASCADE,
        request_message_id INTEGER REFERENCES request_messages(id)
            ON DELETE CASCADE,
        position INTEGER NOT NULL DEFAULT 0,
        created TEXT NOT NULL,
        attached TEXT,
        removed TEXT,
        CHECK ((state = 'draft' AND draft_key IS NOT NULL AND owner IS NULL)
            OR (state = 'attached' AND owner IS NOT NULL))
    );
    CREATE INDEX IF NOT EXISTS idx_images_event ON images(event_id);
    CREATE INDEX IF NOT EXISTS idx_images_squad_message
        ON images(squad_message_id);
    CREATE INDEX IF NOT EXISTS idx_images_request_message
        ON images(request_message_id);
    CREATE INDEX IF NOT EXISTS idx_images_draft ON images(project, draft_key);
    CREATE INDEX IF NOT EXISTS idx_images_task ON images(task_id);
    """,
    # v22: a project hidden from the board (settings-hide-projects;
    # docs/storage.md, "Hidden projects"). projects.hidden 1 leaves the
    # project out of the board's project picker and of what All projects
    # adds up or lists; display only: its tasks, sprints, runs, knowledge
    # base and every pm command are untouched. Set by the user only (pm
    # project set --hidden at a terminal, or Settings). Additive only.
    """
    ALTER TABLE projects ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0;
    """,
    # v23: Skill board saved jobs and their permanent run history.
    """
    CREATE TABLE skill_jobs (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      project TEXT NOT NULL REFERENCES projects(name) ON DELETE CASCADE,
      slug TEXT NOT NULL,
      title TEXT NOT NULL,
      description TEXT NOT NULL,
      instructions TEXT NOT NULL,
      commands_json TEXT NOT NULL,
      read_folders_json TEXT NOT NULL,
      write_folders_json TEXT NOT NULL,
      model TEXT,
      max_minutes INTEGER NOT NULL CHECK(max_minutes BETWEEN 1 AND 60),
      budget_cents INTEGER CHECK(budget_cents BETWEEN 1 AND 10000),
      revision INTEGER NOT NULL CHECK(revision > 0),
      builtin_key TEXT,
      builtin_version INTEGER,
      builtin_hash TEXT,
      created TEXT NOT NULL,
      updated TEXT NOT NULL,
      deleted TEXT,
      UNIQUE(project, slug),
      UNIQUE(project, builtin_key),
      UNIQUE(project, id)
    );

    CREATE TABLE skill_runs (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      project TEXT NOT NULL,
      job_id INTEGER NOT NULL,
      job_revision INTEGER NOT NULL,
      snapshot_json TEXT NOT NULL,
      state TEXT NOT NULL CHECK(state IN
        ('starting','running','waiting','stopping','succeeded','failed',
         'stopped','timed_out','budget_reached')),
      reason TEXT,
      started TEXT NOT NULL,
      updated TEXT NOT NULL,
      ended TEXT,
      segment INTEGER NOT NULL DEFAULT 1 CHECK(segment BETWEEN 1 AND 2),
      runtime_json TEXT NOT NULL DEFAULT '{}',
      question_json TEXT,
      answer_json TEXT,
      result_json TEXT,
      usage_json TEXT,
      FOREIGN KEY (project, job_id)
        REFERENCES skill_jobs(project, id) ON DELETE CASCADE
    );
    CREATE UNIQUE INDEX skill_runs_one_open ON skill_runs(job_id)
      WHERE state IN ('starting','running','waiting','stopping');
    CREATE INDEX skill_runs_history ON skill_runs(project, job_id, id DESC);
    CREATE INDEX skill_runs_project_open ON skill_runs(project, state);
    CREATE INDEX skill_run_events ON events(
      project, CAST(json_extract(data, '$.skill_run') AS INTEGER), id)
      WHERE CASE WHEN json_valid(data)
               THEN json_type(data, '$.skill_run') = 'integer' END;
    """,
    # v24: reserved.
    "",
    # v25: saved-job schedules and the shared allowance.
    skill_schedule_schema.SQL,
    # v26: local source connections, per-job grants and source output receipts.
    """
    CREATE TABLE skill_sources (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      kind TEXT NOT NULL CHECK(kind IN
        ('folder','program')),
      name TEXT NOT NULL,
      content TEXT NOT NULL CHECK(content IN ('mail','notes','calendar','other')),
      config_json TEXT,
      state TEXT NOT NULL CHECK(state IN
        ('proposed','ready','changed','needs_secret','failed','removed')),
      proposed_digest TEXT,
      proposal_project TEXT,
      proposer_task TEXT,
      proposer TEXT,
      approved_digest TEXT,
      paused INTEGER NOT NULL DEFAULT 0 CHECK(paused IN (0,1)),
      checks_json TEXT,
      last_try_json TEXT,
      created TEXT NOT NULL,
      removed TEXT,
      CHECK((state = 'removed') = (removed IS NOT NULL))
    );
    CREATE UNIQUE INDEX skill_sources_live_name ON skill_sources(name)
      WHERE removed IS NULL;
    CREATE TABLE skill_source_approvals (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      source_id INTEGER NOT NULL REFERENCES skill_sources(id),
      digest TEXT NOT NULL,
      python_version TEXT NOT NULL,
      approver TEXT NOT NULL CHECK(approver IN ('user','pm')),
      project TEXT NOT NULL,
      proposer_task TEXT,
      acks_json TEXT NOT NULL,
      checks_json TEXT NOT NULL,
      created TEXT NOT NULL
    );
    CREATE INDEX skill_source_approvals_version ON skill_source_approvals(source_id,digest,id);
    CREATE TABLE skill_job_sources (
      project TEXT NOT NULL,
      job_id INTEGER NOT NULL,
      source_id INTEGER NOT NULL REFERENCES skill_sources(id),
      PRIMARY KEY (project,job_id,source_id),
      FOREIGN KEY (project,job_id)
        REFERENCES skill_jobs(project,id) ON UPDATE CASCADE ON DELETE CASCADE
    );
    CREATE INDEX skill_job_sources_source ON skill_job_sources(source_id);
    CREATE TABLE skill_source_outputs (
      event_id INTEGER PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
      run_id INTEGER NOT NULL REFERENCES skill_runs(id) ON DELETE CASCADE,
      kind TEXT NOT NULL CHECK(kind IN ('knowledge','triage')),
      object_id INTEGER NOT NULL,
      sources_json TEXT NOT NULL,
      row_hash TEXT NOT NULL,
      UNIQUE(run_id,kind,object_id)
    );
    CREATE INDEX skill_source_outputs_run ON skill_source_outputs(run_id,event_id);
    CREATE TABLE skill_source_undos (
      run_id INTEGER PRIMARY KEY REFERENCES skill_runs(id) ON DELETE CASCADE,
      knowledge INTEGER NOT NULL,
      triage INTEGER NOT NULL,
      created TEXT NOT NULL
    );
    """,
]


def _backfill_ranks(conn):
    from pmtool import ranking  # ranking imports db
    ranking.backfill(conn)


# ---------------------------------------------------------------- helpers

def db_path():
    """The database file: ``PM_DB``, else ``PM_HOME/pm.db``, else the
    SkillPM home's (:func:`pmtool.home.resolve` has the whole order;
    it raises :class:`pmtool.home.MigrationInProgress` mid-migration).
    Through :func:`pmtool.install_guard.resolve`: refused
    (``NotInstalledApp``) for a real home this code may not touch."""
    import pathlib
    from pmtool import install_guard
    return pathlib.Path(install_guard.resolve().db)


class Connection(sqlite3.Connection):
    """What :func:`connect` returns: a plain ``sqlite3.Connection``, except
    that a ``with conn:`` block run inside :func:`write_tx` is a savepoint
    of that transaction instead of a commit (outside one it commits or
    rolls back as usual). So a store function that writes in ``with
    conn:`` can be called inside a ``write_tx`` and stays part of it."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.pm_tx_depth = 0   # write_tx blocks open on this connection
        self._pm_blocks = []   # per open ``with conn:``: savepoint or None

    def __enter__(self):
        name = None
        if self.pm_tx_depth and self.in_transaction:
            name = _savepoint(self)
        self._pm_blocks.append(name)
        return super().__enter__()

    def __exit__(self, exc_type, exc, tb):
        name = self._pm_blocks.pop() if self._pm_blocks else None
        if name is None:
            return super().__exit__(exc_type, exc, tb)
        _end_savepoint(self, name, exc_type is None)
        return False


_SAVEPOINTS = itertools.count(1)


def _savepoint(conn):
    name = "pm_sp_%d" % next(_SAVEPOINTS)
    conn.execute("SAVEPOINT " + name)
    return name


def _end_savepoint(conn, name, ok):
    if not conn.in_transaction:
        return  # committed under us (a plain sqlite3 connection)
    if not ok:
        conn.execute("ROLLBACK TO " + name)
    conn.execute("RELEASE " + name)


class Conflict(ValueError):
    """A conditional write lost: the row is no longer in the state the
    caller expected (another process changed it first). Nothing was
    written and no event was logged."""


@contextlib.contextmanager
def write_tx(conn):
    """One write transaction for a read and the writes that depend on it.

    Outside a transaction it runs ``BEGIN IMMEDIATE``: the database's write
    lock is taken (waiting up to the busy timeout) before the block reads
    anything, so no other process can write between the block's reads and
    its writes. It commits when the block ends and rolls back if it raises.

    Nesting: inside a transaction that is already open (an outer
    ``write_tx``, or a transaction the caller began), the block is a
    savepoint of it. An error inside rolls back only the block's own writes
    (and re-raises); the outermost transaction commits. On a
    :class:`Connection` (every :func:`connect`), ``with conn:`` blocks
    inside are savepoints too, so the store functions that use them can be
    called in a ``write_tx``. Joining a deferred transaction that has only
    read so far does not take the lock early: if another process wrote
    since, the first write fails with "database is locked" (it never writes
    over a newer row). See docs/storage.md, "Making a claim atomic"."""
    if conn.in_transaction:
        name = _savepoint(conn)
        _tx_depth(conn, 1)
        try:
            yield conn
        except BaseException:
            _end_savepoint(conn, name, False)
            raise
        else:
            _end_savepoint(conn, name, True)
        finally:
            _tx_depth(conn, -1)
        return
    conn.execute("BEGIN IMMEDIATE")
    _tx_depth(conn, 1)
    try:
        yield conn
    except BaseException:
        if conn.in_transaction:
            conn.rollback()
        raise
    else:
        try:
            conn.commit()
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise
    finally:
        _tx_depth(conn, -1)


def _tx_depth(conn, step):
    if isinstance(conn, Connection):
        conn.pm_tx_depth += step


def atomic(fn):
    """Decorator: run ``fn(conn, ...)`` inside :func:`write_tx` on its
    first argument."""
    @functools.wraps(fn)
    def wrapper(conn, *args, **kwargs):
        with write_tx(conn):
            return fn(conn, *args, **kwargs)
    return wrapper


@contextlib.contextmanager
def read_tx(conn):
    """One snapshot for several reads: outside a transaction it runs a
    deferred ``BEGIN``, so under WAL every SELECT in the block sees the
    database as of the block's first read, whatever other processes commit
    meanwhile (a task's labels, deps and status can't come from different
    moments). It takes no lock and never blocks a writer; it ends with a
    commit (nothing to write). Inside a transaction that is already open
    (a ``write_tx``, a ``with conn:`` that wrote) it does nothing: that
    transaction is the snapshot.

    For reads only: a write inside the block would turn the snapshot into
    a write transaction that fails with "database is locked" if another
    process wrote since the first read."""
    if conn.in_transaction:
        yield conn
        return
    conn.execute("BEGIN")
    try:
        yield conn
    except BaseException:
        if conn.in_transaction:
            conn.rollback()
        raise
    if conn.in_transaction:
        conn.commit()


# Connection settings; docs/storage.md, "Connection settings", says why.
BUSY_TIMEOUT_S = 10.0      # how long a writer waits for the write lock
OPTIMIZE_EVERY_S = 3600.0  # the board server's PRAGMA optimize: hourly
OPTIMIZE_BUSY_MS = 100     # optimize gives up rather than wait longer
OPTIMIZE_ANALYSIS_LIMIT = 400  # rows ANALYZE samples per index


def connect(path=None):
    """Open the store (default :func:`db_path`) and migrate it. WAL
    journal, ``synchronous = NORMAL`` (under WAL only), foreign keys on,
    a busy timeout of :data:`BUSY_TIMEOUT_S`; a :class:`Connection`.

    Refused before anything is opened or created: the user's real
    database from code that is not the installed app
    (:mod:`pmtool.install_guard`), and a database ``pm home migrate``
    moved away. A database newer than this code is refused by
    :func:`migrate` (:class:`SchemaTooNew`)."""
    import pathlib
    from pmtool import home, install_guard
    p = pathlib.Path(path).expanduser() if path is not None else db_path()
    install_guard.check(p)  # a checkout's code on the real data: refuse
    from pmtool import trial_guard
    trial_guard.check(p)  # a host trial's project: its own database only
    home.check_db_file(p)  # moved by `pm home migrate`: refuse it
    p.parent.mkdir(parents=True, exist_ok=True)
    if path is None:
        home.warn_location(p)  # network drive or sync folder: once a day
    conn = sqlite3.connect(str(p), timeout=BUSY_TIMEOUT_S,
                           factory=Connection)
    conn.row_factory = sqlite3.Row
    try:
        # Before WAL: switching a newer database's journal mode rewrites
        # its header, and a refusal must not write.
        _check_not_newer(conn, conn.execute(
            "PRAGMA user_version").fetchone()[0])
    except BaseException:
        conn.close()
        raise
    conn.execute("PRAGMA foreign_keys = ON")
    mode = _set_wal(conn)
    if str(mode).lower() == "wal":
        # Safe with WAL: a power cut can lose the last commits, never
        # corrupt the file. Without WAL it keeps the default (FULL).
        conn.execute("PRAGMA synchronous = NORMAL")
    try:
        migrate(conn)
    except BaseException:
        conn.close()
        raise
    return conn


def _set_wal(conn):
    """``PRAGMA journal_mode = WAL``; returns the mode. On a new file that
    several processes open at once, the switch can fail at once with
    "database is locked" (SQLite doesn't call the busy handler there, it
    would deadlock), so it waits as a write would: up to the busy timeout,
    until the switch goes through or another process has made it."""
    deadline = time.monotonic() + BUSY_TIMEOUT_S
    while True:
        try:
            return conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]
        except sqlite3.OperationalError as e:
            if "locked" not in str(e) or time.monotonic() > deadline:
                raise
            time.sleep(0.005)


_optimized = {"at": None}
_optimize_lock = threading.Lock()


def optimize(conn, every=None):
    """``PRAGMA optimize`` on ``conn`` before it is closed: SQLite runs
    ANALYZE (sampling :data:`OPTIMIZE_ANALYSIS_LIMIT` rows) only on tables
    whose statistics are missing or stale, usually nothing. ``every``:
    seconds; run it only once that long has passed since this process
    first asked (or last ran it), so a short-lived process never does.
    Never raises and never waits more than :data:`OPTIMIZE_BUSY_MS` for
    the lock. Returns whether it ran."""
    if conn.in_transaction:
        return False
    if every is not None:
        with _optimize_lock:
            now_s = time.monotonic()
            last = _optimized["at"]
            if last is None or now_s - last < every:
                if last is None:
                    _optimized["at"] = now_s
                return False
            _optimized["at"] = now_s
    try:
        busy = conn.execute("PRAGMA busy_timeout").fetchone()[0]
        conn.execute("PRAGMA busy_timeout = %d" % OPTIMIZE_BUSY_MS)
        try:
            conn.execute("PRAGMA analysis_limit = %d"
                         % OPTIMIZE_ANALYSIS_LIMIT)
            # 0x10002: also tables this connection didn't use (3.46+).
            conn.execute("PRAGMA optimize = 0x10002").fetchall()
        finally:
            conn.execute("PRAGMA busy_timeout = %d" % busy)
    except sqlite3.Error:
        return False
    return True


def migrate(conn):
    """Apply pending MIGRATIONS. An entry is SQL, or ``(sql, fn)`` where
    ``fn(conn)`` runs in the same transaction after the SQL.

    Each step is one :func:`write_tx` that re-reads ``user_version`` under
    the write lock, so when several processes open a new or old database
    at once (the board server and a test, two ``pm`` commands) one applies
    each step and the others find it applied. Reading the version first
    and then running the step let two of them run the same ``ALTER
    TABLE`` ("duplicate column name", "table ... already exists").

    A database at a version this code doesn't know (newer than
    ``len(MIGRATIONS)``: a newer pm upgraded it) raises
    :class:`SchemaTooNew` instead of being used."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    _check_not_newer(conn, version)
    while version < len(MIGRATIONS):
        with write_tx(conn):
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version >= len(MIGRATIONS):
                break
            step = MIGRATIONS[version]
            sql, fn = (step, None) if isinstance(step, str) else step
            for stmt in _statements(sql):
                conn.execute(stmt)
            if fn is not None:
                fn(conn)
            version += 1
            conn.execute("PRAGMA user_version = %d" % version)
    return conn.execute("PRAGMA user_version").fetchone()[0]


class SchemaTooNew(ValueError):
    """The database's schema is newer than this code knows."""


def _check_not_newer(conn, version):
    if version <= len(MIGRATIONS):
        return
    from pmtool import install_guard
    name = "this database"
    try:
        row = conn.execute("PRAGMA database_list").fetchone()
        if row is not None and row[2]:
            name = row[2]
    except sqlite3.Error:
        pass
    raise SchemaTooNew(
        "%s is at schema version %d, newer than this pm knows (%d): a newer "
        "pm upgraded it. This pm runs from %s; update it (git pull, or pm "
        "merge in the installed checkout) or use the newer one. A board "
        "started before the upgrade needs a restart"
        % (name, version, len(MIGRATIONS), install_guard.running_checkout()))


def _statements(script):
    """The statements of a migration script, one at a time
    (``executescript`` would commit the open transaction first)."""
    buf = ""
    for line in script.splitlines(True):
        buf += line
        if sqlite3.complete_statement(buf):
            if buf.strip():
                yield buf.strip()
            buf = ""
    if buf.strip() and buf.strip() != ";":
        yield buf.strip()


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slugify(text):
    s = re.sub(r"[^a-z0-9]+", "-", str(text).lower())
    s = re.sub(r"-+", "-", s).strip("-")
    return s[:48].strip("-")


def task_id(project, slug):
    return "%s--%s" % (project, slug)


def _row(row):
    return dict(row) if row is not None else None


def _check_enum(field, value):
    allowed = {"status": STATUSES, "priority": PRIORITIES,
               "owner": OWNERS}.get(field)
    if allowed is not None and value not in allowed:
        raise ValueError("invalid %s %r; expected one of: %s"
                         % (field, value, ", ".join(allowed)))


# Set by the plugin kernel (``pmtool.plugins.hooks.install_observer``) only
# while a plugin event hook is mounted: called with (event id, kind) after
# each insert, inside the caller's transaction; the hooks run after commit.
_on_log = None


# Saved job attribution (docs/skill-board.md, section 4): the event fields
# only :func:`attributed` sets; a caller's own values for them are dropped.
# Per thread: the board serves requests on several at once.
SKILL_FIELDS = ("skill_run", "skill_segment")
_skill_scope = threading.local()


@contextlib.contextmanager
def attributed(run, segment):
    """Tag every event this thread logs inside the block with saved job run
    ``run`` and its ``segment`` (integers). Only pm's own run lifecycle and
    the saved job command gate use it, after checking the run."""
    if type(run) is not int or type(segment) is not int:
        raise TypeError("a saved job run and segment are integers")
    stack = _skill_scope.__dict__.setdefault("stack", [])
    stack.append((run, segment))
    try:
        yield
    finally:
        stack.pop()


def _attribute(data):
    stack = getattr(_skill_scope, "stack", None)
    if not isinstance(data, (dict, type(None))):
        return data
    if not stack and not (isinstance(data, dict) and any(
            k in data for k in SKILL_FIELDS)):
        return data
    data = {k: v for k, v in (data or {}).items() if k not in SKILL_FIELDS}
    if stack:
        data["skill_run"], data["skill_segment"] = stack[-1]
    return data


def _log(conn, project, kind, task_id=None, data=None):
    # Secrets are masked in every event's data, whoever wrote it
    # (pmtool/text_mask.py): events are history and reach the Activity feed.
    from pmtool import text_mask
    from pmtool import event_host
    # Attribution after masking, from the checked scope only.
    data = _attribute(text_mask.event_data(conn, data))
    row = (now(), project, task_id, kind, json.dumps(data or {},
                                                     sort_keys=True))
    try:
        cur = conn.execute(
            "INSERT INTO events (ts, project, task_id, kind, data,"
            " host_session) VALUES (?, ?, ?, ?, ?, ?)",
            row + (event_host.writer(conn, project),))
    except sqlite3.OperationalError as e:
        if "host_session" not in str(e):
            raise
        # A database before v20 (code writing at an older schema, as the
        # migration tests do): the event without its writer.
        cur = conn.execute(
            "INSERT INTO events (ts, project, task_id, kind, data)"
            " VALUES (?, ?, ?, ?, ?)", row)
    if _on_log is not None:
        _on_log(cur.lastrowid, kind)
    return cur.lastrowid


def _clean_slug(slug):
    from pmtool import text_mask
    s = slugify(slug)
    if not s:
        raise ValueError("invalid slug %r" % (slug,))
    return text_mask.check_identifier("slug", s)


def _deps_of(conn, tid, project):
    prefix = task_id(project, "")
    rows = conn.execute(
        "SELECT dep_id FROM task_deps WHERE task_id = ? ORDER BY dep_id", (tid,)
    ).fetchall()
    return [r[0][len(prefix):] if r[0].startswith(prefix) else r[0]
            for r in rows]


def id_list(ids):
    """``ids`` as one SQL parameter for ``x IN (SELECT value FROM
    json_each(?))``: a single statement for any number of ids, with no
    variable limit (SQLite's is 999 on old builds)."""
    return json.dumps(list(ids))


IN_IDS = "IN (SELECT value FROM json_each(?))"


def _deps_many(conn, tids):
    """``{task_id: [dep_id, ...]}`` (sorted) for ``tids``, in one query."""
    out = {tid: [] for tid in tids}
    if not out:
        return out
    for r in conn.execute(
            "SELECT task_id, dep_id FROM task_deps WHERE task_id " + IN_IDS
            + " ORDER BY task_id, dep_id", (id_list(out),)):
        out[r[0]].append(r[1])
    return out


def _select_tasks(conn, where, args, columns=None):
    """``SELECT * FROM tasks WHERE <where>`` as plain dicts, in
    :func:`list_tasks` order (priority as :data:`_PRIORITY_ORDER`, then
    created, then rowid). Sorted here rather than by SQLite, which copied
    every row (details included) into a temporary B-tree to sort it, and
    built without ``sqlite3.Row``: half the time for a big project.
    ``columns``: only these (they must include ``priority`` and
    ``created``), for a caller that reads a few fields of many tasks
    (``pm stats``)."""
    cur = conn.cursor()
    cur.row_factory = None
    cur.execute("SELECT rowid, %s FROM tasks"
                % (", ".join(columns) if columns else "*")
                + (" WHERE " + " AND ".join(where) if where else ""), args)
    cols = [c[0] for c in cur.description][1:]
    rows = cur.fetchall()
    pri, created = cols.index("priority") + 1, cols.index("created") + 1
    rows.sort(key=lambda r: (_PRI_INDEX.get(r[pri], 3), r[created], r[0]))
    return [dict(zip(cols, r[1:])) for r in rows]


def _task_dict(conn, row):
    return _task_dicts(conn, [row])[0]


def _task_dicts(conn, rows):
    """Task dicts for ``rows`` (``SELECT * FROM tasks``) with
    ``depends_on``, ``labels`` and the relation fields: four queries at
    most whatever the number of rows (deps, sub-tasks, relations; see
    :func:`relations.decorate_many`), where one task each used to take
    three. Call it inside :func:`read_tx` with the query that read
    ``rows``, so they all come from one snapshot."""
    out = [r if isinstance(r, dict) else dict(r) for r in rows]
    if not out:
        return out
    deps = _deps_many(conn, [d["id"] for d in out])
    labels = {}  # raw JSON -> list: many tasks share a set of labels
    for d in out:
        mine = deps[d["id"]]
        if mine:
            prefix = task_id(d["project"], "")
            mine = [x[len(prefix):] if x.startswith(prefix) else x
                    for x in mine]
        d["depends_on"] = mine
        raw = d.get("labels")
        if raw not in labels:
            labels[raw] = _load_labels(raw)
        d["labels"] = list(labels[raw])
    from pmtool import relations  # relations imports db
    return relations.decorate_many(conn, out)


def _load_labels(raw):
    """The stored JSON list of labels as a list ([] if unset or invalid)."""
    try:
        v = json.loads(raw) if raw else []
    except ValueError:
        return []
    return sorted({x for x in v if isinstance(x, str)}) \
        if isinstance(v, list) else []


def clean_label(name):
    """One label name: trimmed, lowercased, inner whitespace collapsed to
    one space; 1-32 characters of ``[a-z0-9][a-z0-9 _-]*``. ValueError
    otherwise."""
    from pmtool import own_idents  # text_mask.check_identifier
    if not isinstance(name, str):
        raise ValueError("label must be a string, got %r" % (name,))
    s = " ".join(name.split()).lower()
    if not s:
        raise ValueError("label must not be empty")
    if len(s) > MAX_LABEL_LEN:
        raise ValueError("label %r is longer than %d characters"
                         % (s, MAX_LABEL_LEN))
    if not _LABEL_RE.match(s):
        raise ValueError("invalid label %r: use a-z, 0-9, spaces, '-' "
                         "and '_', starting with a letter or digit" % s)
    return own_idents.check_identifier("label", s)


def clean_labels(labels):
    """A task's labels as a sorted, de-duplicated list of clean names.

    ``labels`` is a list of names or a comma-separated string ("" or None
    for none). More than MAX_LABELS distinct labels is a ValueError."""
    if labels is None:
        return []
    if isinstance(labels, str):
        labels = [p for p in labels.split(",") if p.strip()]
    elif not isinstance(labels, (list, tuple, set, frozenset)):
        raise ValueError("labels must be a list of strings, got %r"
                         % (labels,))
    out = sorted({clean_label(x) for x in labels})
    if len(out) > MAX_LABELS:
        raise ValueError("a task can have at most %d labels, got %d (%s)"
                         % (MAX_LABELS, len(out), ", ".join(out)))
    return out


def _norm_deps(slug, depends_on):
    if isinstance(depends_on, str):
        depends_on = [depends_on]
    deps = []
    for dep in depends_on or ():
        d = _clean_slug(dep)
        if d == slug:
            raise ValueError("task %r cannot depend on itself" % slug)
        if d not in deps:
            deps.append(d)
    return deps


def _check_squad(conn, project, squad, keep=None):
    """Normalized squad name (None for unassigned) that exists in
    ``project``, or ValueError. ``None`` and ``""`` mean unassigned. An
    archived squad takes no new task (pmtool/squad_archive.py); ``keep``
    is the task's current squad, which it may keep."""
    if squad is None or not str(squad).strip():
        return None
    name = slugify(squad)
    if not name or conn.execute(
            "SELECT 1 FROM squads WHERE project = ? AND name = ?",
            (project, name)).fetchone() is None:
        raise ValueError("unknown squad %r in project %r" % (squad, project))
    if name != keep:
        from pmtool import squads  # squads imports db
        squads.refuse_if_archived(squads.get_squad(conn, project, name))
    return name


def _set_deps(conn, project, slug, deps):
    tid = task_id(project, slug)
    conn.execute("DELETE FROM task_deps WHERE task_id = ?", (tid,))
    conn.executemany(
        "INSERT INTO task_deps (task_id, dep_id) VALUES (?, ?)",
        [(tid, task_id(project, d)) for d in deps],
    )


_PRI_INDEX = {p: i for i, p in enumerate(PRIORITIES)}
_PRIORITY_ORDER = ("CASE priority WHEN 'P0' THEN 0 WHEN 'P1' THEN 1 "
                   "WHEN 'P2' THEN 2 ELSE 3 END")


# ---------------------------------------------------------------- projects

def check_max_workers(value):
    """``value`` as a positive int, or ValueError."""
    n = None
    if isinstance(value, int) and not isinstance(value, bool):
        n = value
    elif isinstance(value, str) and value.strip().isdigit():
        n = int(value)
    if n is None or n < 1:
        raise ValueError("max_workers must be a positive integer, got %r"
                         % (value,))
    return n


def check_archive_after_days(value):
    """``value`` as an int of days (0 = never auto-archive, max 3650), or
    ValueError. Strings of digits are accepted (CLI input)."""
    n = None
    if isinstance(value, int) and not isinstance(value, bool):
        n = value
    elif isinstance(value, str) and value.strip().isdigit():
        n = int(value)
    if n is None or not 0 <= n <= 3650:
        raise ValueError("archive_after_days must be an integer from 0 to "
                         "3650, got %r" % (value,))
    return n


def check_worker_model(value, conn=None):
    """``value`` as a non-empty stripped string, or ValueError. With
    ``conn`` it must also be an enabled model in the registry (when the DB
    has one), else ValueError listing the enabled models."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("worker_model must be a non-empty string")
    value = value.strip()
    if conn is not None and conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table'"
            " AND name = 'models'").fetchone():
        from pmtool import model_registry
        err = model_registry.worker_model_error(conn, value)
        if err:
            raise ValueError(err)
    return value


def upsert_project(conn, name, source=None, writer=None, **fields):
    """Create or update a project. ``source`` (e.g. ``"local-board"``),
    when given, is recorded in the ``project`` event. ``writer``: who
    wrote the text fields (see :mod:`pmtool.text_mask`; None: an agent,
    masked)."""
    from pmtool import text_mask
    unknown = set(fields) - set(PROJECT_FIELDS)
    if unknown:
        raise ValueError("unknown project field(s): %s"
                         % ", ".join(sorted(unknown)))
    text_mask.prepare_fields(conn, writer, fields,
                             ("goal", "conventions", "test_cmd"))
    if not name or not str(name).strip():
        raise ValueError("project name must not be empty")
    text_mask.check_identifier("project name", name)
    if fields.get("base"):
        text_mask.check_identifier("base branch name", fields["base"])
    for k in BOOL_PROJECT_FIELDS:
        if k in fields:
            fields[k] = 1 if fields[k] else 0
    if "max_workers" in fields:
        fields["max_workers"] = check_max_workers(fields["max_workers"])
    if "worker_model" in fields:
        fields["worker_model"] = check_worker_model(fields["worker_model"],
                                                    conn)
    if "archive_after_days" in fields:
        fields["archive_after_days"] = check_archive_after_days(
            fields["archive_after_days"])
    ts = now()
    with conn:
        existing = get_project(conn, name)
        if existing is None:
            cols = ["name", "updated"] + list(fields)
            vals = [name, ts] + [fields[k] for k in fields]
            conn.execute(
                "INSERT INTO projects (%s) VALUES (%s)"
                % (", ".join(cols), ", ".join("?" * len(cols))),
                vals,
            )
            data = {"action": "create", "fields": fields}
        else:
            changes = {k: {"old": existing[k], "new": v}
                       for k, v in fields.items() if existing[k] != v}
            sets = ["updated = ?"] + ["%s = ?" % k for k in fields]
            conn.execute(
                "UPDATE projects SET %s WHERE name = ?" % ", ".join(sets),
                [ts] + [fields[k] for k in fields] + [name],
            )
            data = {"action": "update", "changes": changes}
        if source:
            data["source"] = source
        _log(conn, name, "project", None, data)
    return get_project(conn, name)


def get_project(conn, name):
    return _row(conn.execute(
        "SELECT * FROM projects WHERE name = ?", (name,)).fetchone())


def list_projects(conn):
    return [dict(r) for r in
            conn.execute("SELECT * FROM projects ORDER BY name").fetchall()]


def hidden_projects(conn):
    """Names of the projects hidden from the board (``projects.hidden``),
    sorted: what the board's All projects leaves out. Display only."""
    return [r[0] for r in conn.execute(
        "SELECT name FROM projects WHERE hidden = 1 ORDER BY name")]


def rename_project(conn, old, new, paths=()):
    """Rename project ``old`` to ``new`` in every table, in one transaction
    (task ids become ``<new>--<slug>``). The DB part of ``pm project
    rename``; see :func:`pmtool.project_rename.rename_rows`."""
    from pmtool import project_rename  # project_rename imports db
    return project_rename.rename_rows(conn, old, new, paths)


# ---------------------------------------------------------------- tasks

def add_task(conn, project, slug, title, detail="", priority="P1",
             owner="pm", depends_on=(), sprint=None, squad=None, labels=(),
             source=None, via=None, writer=None, model=None, size=None,
             log_extra=None):
    """Add a backlog task. ``source`` (e.g. ``"local-board"``), when given,
    is recorded in the ``task_add`` event; so is ``via``, the event kind
    logged with it that tells the same step (``"triage_accept"``), so the
    Activity feed shows one row for the two. ``log_extra``: more keys for
    that event's data (``insight``: the finding it was filed from,
    :mod:`pmtool.findings_followup`); they may not replace its own.
    ``writer``: who wrote the title and detail (:mod:`pmtool.text_mask`;
    None: an agent, masked). ``model`` (a registered, enabled model; it overrides the routing
    rules) and ``size`` (S, M or L): see :mod:`pmtool.routing`."""
    from pmtool import text_mask
    from pmtool import routing  # routing imports db
    slug = _clean_slug(slug)
    model = routing.check_task_model(conn, model)
    size = routing.clean_size(size)
    title = text_mask.prepare(conn, writer, title)
    detail = text_mask.prepare(conn, writer, detail)
    labels = clean_labels(labels)
    _check_enum("priority", priority)
    _check_enum("owner", owner)
    if not title or not str(title).strip():
        raise ValueError("task title must not be empty")
    deps = _norm_deps(slug, depends_on)
    if get_project(conn, project) is None:
        raise ValueError("unknown project %r" % (project,))
    squad = _check_squad(conn, project, squad)
    sprint = _check_task_sprint(conn, project, sprint)
    tid = task_id(project, slug)
    if conn.execute("SELECT 1 FROM tasks WHERE project = ? AND slug = ?",
                    (project, slug)).fetchone():
        raise ValueError("task %r already exists in project %r"
                         % (slug, project))
    ts = now()
    from pmtool import ranking  # v10: the bottom of its priority group
    with conn:
        try:
            # model and size (v15) only when set: NULL is their default.
            extra = [(k, v) for k, v in (("model", model), ("size", size))
                     if v is not None]
            conn.execute(
                "INSERT INTO tasks (id, project, slug, title, detail, status,"
                " priority, owner, sprint, squad, labels, created, updated%s)"
                " VALUES (?, ?, ?, ?, ?, 'backlog', ?, ?, ?, ?, ?, ?, ?%s)"
                % ("".join(", " + k for k, _ in extra), ", ?" * len(extra)),
                (tid, project, slug, title, detail or "", priority, owner,
                 sprint, squad, json.dumps(labels), ts, ts)
                + tuple(v for _, v in extra),
            )
            ranking.place_new(conn, project, tid, priority)
        except sqlite3.IntegrityError as e:
            raise ValueError("could not add task %r to project %r: %s"
                             % (slug, project, e)) from None
        _set_deps(conn, project, slug, deps)
        data = {"slug": slug, "title": title, "priority": priority,
                "owner": owner, "depends_on": deps, "sprint": sprint,
                "squad": squad, "labels": labels}
        if model:
            data["model"] = model
        if size:
            data["size"] = size
        if source:
            data["source"] = source
        if via:
            data["via"] = via
        for k, v in (log_extra or {}).items():
            if k in data:
                raise ValueError("log_extra may not set %r" % k)
            data[k] = v
        _log(conn, project, "task_add", tid, data)
    return get_task(conn, project, slug)


def get_task(conn, project, slug):
    with read_tx(conn):
        row = conn.execute("SELECT * FROM tasks WHERE project = ? AND"
                           " slug = ?", (project, slug)).fetchone()
        return _task_dict(conn, row) if row is not None else None


def has_labels(task, labels):
    """True if ``task`` has every label in ``labels`` (names are cleaned;
    an empty ``labels`` matches every task)."""
    want = clean_labels(list(labels or ()))
    have = set(task.get("labels") or ())
    return all(x in have for x in want)


def list_tasks(conn, project=None, status=None, labels=None, exclude=()):
    """Tasks by priority then age; ``labels``: only tasks that have all of
    them (see :func:`has_labels`); ``exclude``: task ids to leave out
    before anything is read about them (``archive.unarchived``).

    A constant number of queries whatever the number of tasks (the rows,
    then deps, sub-tasks and relations for all of them: see
    :func:`_task_dicts`), in one snapshot (:func:`read_tx`)."""
    where, args = [], []
    if project is not None:
        where.append("project = ?")
        args.append(project)
    if status is not None:
        _check_enum("status", status)
        where.append("status = ?")
        args.append(status)
    if exclude:
        where.append("id NOT " + IN_IDS)
        args.append(id_list(exclude))
    with read_tx(conn):
        out = _task_dicts(conn, _select_tasks(conn, where, args))
    if labels:
        out = [t for t in out if has_labels(t, labels)]
    return out


def _task_changes(current, fields):
    changes = {}
    for k, v in fields.items():
        old = current[k]
        if k == "depends_on":
            if sorted(old) != sorted(v):
                changes[k] = {"old": old, "new": sorted(v)}
        elif old != v:
            changes[k] = {"old": old, "new": v}
    return changes


def update_task(conn, project, slug, on_change=None, log_extra=None,
                writer=None, expect_status=None, **fields):
    """Change a task's fields and log its status/update event.
    ``on_change(conn, task_id, changes)``: called inside the same
    transaction when something changed (``changes``: ``{field: {old,
    new}}``), e.g. to log a second event that must commit with the edit.
    ``log_extra``: keys added to the status/update event's data (e.g.
    ``via: "board_edit"`` when a board edit logs its own event next).
    ``writer``: who wrote the title, detail and notes
    (:mod:`pmtool.text_mask`; None: an agent, masked).
    ``expect_status``: a claim. The change is made only if the task's
    status is still this one when the write lock is held (a conditional
    ``UPDATE ... WHERE status = ?`` in :func:`write_tx`); otherwise it
    raises :class:`Conflict` and writes nothing, so of several processes
    claiming one task exactly one wins and logs the event.

    The task is read again and compared inside the write transaction, so
    the event's ``from`` and ``changes`` are the row as it was replaced."""
    from pmtool import text_mask
    if expect_status is not None:
        _check_enum("status", expect_status)
    unknown = set(fields) - set(TASK_FIELDS)
    if unknown:
        raise ValueError("unknown task field(s): %s"
                         % ", ".join(sorted(unknown)))
    text_mask.prepare_fields(conn, writer, fields,
                             ("title", "detail", "notes"))
    for k in ("status", "priority", "owner"):
        if k in fields:
            _check_enum(k, fields[k])
    if "title" in fields and not str(fields["title"] or "").strip():
        raise ValueError("task title must not be empty")
    for k in ("detail", "branch", "notes"):
        if k in fields and fields[k] is None:
            fields[k] = ""
    if fields.get("branch"):
        text_mask.check_identifier("branch name", fields["branch"])
    current = get_task(conn, project, slug)
    if current is None:
        raise KeyError("no task %r in project %r" % (slug, project))
    if "depends_on" in fields:
        fields["depends_on"] = _norm_deps(slug, fields["depends_on"])
    if "labels" in fields:
        fields["labels"] = clean_labels(fields["labels"])
    if "squad" in fields:
        fields["squad"] = _check_squad(conn, project, fields["squad"],
                                       keep=current.get("squad"))
    if "sprint" in fields and fields["sprint"] != current["sprint"]:
        fields["sprint"] = _check_task_sprint(conn, project, fields["sprint"])
    if "model" in fields or "size" in fields:
        from pmtool import routing  # routing imports db
        if "size" in fields:
            fields["size"] = routing.clean_size(fields["size"])
        if "model" in fields:
            v = fields["model"].strip() if isinstance(fields["model"],
                                                      str) else fields["model"]
            # An unchanged name is kept even if it was disabled since.
            fields["model"] = (current.get("model") if v and
                               v == current.get("model") else
                               routing.check_task_model(conn, v))

    if expect_status is None and not _task_changes(current, fields):
        return current  # nothing to write: no lock taken

    with write_tx(conn):
        # Again under the write lock: what the row is now, not before.
        current = get_task(conn, project, slug)
        if current is None:
            raise KeyError("no task %r in project %r" % (slug, project))
        if expect_status is not None and current["status"] != expect_status:
            raise Conflict("task %r is %s, not %s: it changed before this "
                           "write (nothing was written)"
                           % (slug, current["status"], expect_status))
        changes = _task_changes(current, fields)
        if not changes:
            return current
        tid = current["id"]
        cols = [k for k in changes if k != "depends_on"]
        sql = ("UPDATE tasks SET %s WHERE id = ?"
               % ", ".join(["updated = ?"] + ["%s = ?" % k for k in cols]))
        args = ([now()] + [json.dumps(fields[k]) if k == "labels"
                           else fields[k] for k in cols] + [tid])
        if expect_status is not None:
            sql += " AND status = ?"
            args.append(expect_status)
        if conn.execute(sql, args).rowcount != 1 and expect_status:
            raise Conflict("task %r is no longer %s (nothing was written)"
                           % (slug, expect_status))
        if "depends_on" in changes:
            _set_deps(conn, project, slug, fields["depends_on"])
        if "status" in changes:
            data = {"from": changes["status"]["old"],
                    "to": changes["status"]["new"]}
            others = {k: v for k, v in changes.items() if k != "status"}
            if others:
                data["changes"] = others
            data.update(log_extra or {})
            _log(conn, project, "status", tid, data)
            if data["from"] == "review" and data["to"] == "in_progress":
                from pmtool import kb_run_records
                kb_run_records.after_move(conn, project, slug, data,
                                          fields.get("notes"))
        else:
            data = {"changes": changes}
            data.update(log_extra or {})
            _log(conn, project, "update", tid, data)
        if on_change is not None:
            on_change(conn, tid, changes)
    return get_task(conn, project, slug)


def delete_task(conn, project, slug):
    current = get_task(conn, project, slug)
    if current is None:
        raise KeyError("no task %r in project %r" % (slug, project))
    tid = current["id"]
    data = {"slug": slug, "title": current["title"],
            "status": current["status"]}
    with conn:
        # Rows that hang off the task (v7). The foreign keys cascade too;
        # deleting explicitly also covers a connection without
        # ``PRAGMA foreign_keys`` and lets the event say what went.
        for table, key in (("comments", "comments"),
                           ("favourites", "favourites"),
                           ("inbox_state", "inbox_items"),
                           ("images", "images")):
            if table == "images" and not conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND"
                    " name = 'images'").fetchone():
                continue  # a database from before v21
            n = conn.execute("DELETE FROM %s WHERE task_id = ?" % table,
                             (tid,)).rowcount
            if n:
                data[key] = n
        from pmtool import relations  # v8: children go top-level, links go
        data.update(relations.forget(conn, current))
        from pmtool import triage  # v9: triage items lose the link
        data.update(triage.forget(conn, current))
        conn.execute("DELETE FROM tasks WHERE id = ?", (tid,))
        _log(conn, project, "task_delete", tid, data)


def ready_tasks(conn, project, sprint=None, squad=None, labels=None,
                tasks=None):
    """Backlog tasks whose deps are done and that aren't owned by ``you``.

    A dep merged into another squad's integration branch only counts once
    that squad is integrated into the base (:func:`waiting_on_integration`).

    ``sprint``: None scopes to the project's active sprint when there is
    one (else all tasks); ``"*"`` means all tasks; a name means that sprint.
    ``squad``: None = any squad; a name = only that squad's tasks; "" = only
    unassigned (supervisor-level) tasks. ``labels``: only tasks that have
    all of them. The filters apply together.

    ``tasks``: the project's task dicts as :func:`list_tasks` just returned
    them (in the same :func:`read_tx`), to reuse instead of reading their
    deps and relations again; the ready ones are returned as those same
    objects, so don't pass dicts you changed.
    """
    sql = ("SELECT * FROM tasks t WHERE t.project = ? AND t.status = 'backlog'"
           " AND t.owner != 'you' AND NOT EXISTS ("
           "   SELECT 1 FROM task_deps d LEFT JOIN tasks dt ON dt.id = d.dep_id"
           "   WHERE d.task_id = t.id AND (dt.id IS NULL OR dt.status != 'done'))")
    args = [project]
    with read_tx(conn):
        name = sprint_scope(conn, project, sprint)
        if name is not None:
            sql += " AND t.sprint = ?"
            args.append(name)
        if squad == "":
            sql += " AND t.squad IS NULL"
        elif squad is not None:
            sql += " AND t.squad = ?"
            args.append(slugify(squad))
        sql += " ORDER BY %s, t.created, t.rowid" % _PRIORITY_ORDER
        rows = conn.execute(sql, args).fetchall()
        known = {t["id"]: t for t in tasks or ()}
        built = {d["id"]: d for d in _task_dicts(
            conn, [r for r in rows if r["id"] not in known])}
        out = [known.get(r["id"]) or built[r["id"]] for r in rows]
        if labels:
            out = [t for t in out if has_labels(t, labels)]
        # Priority first; the manual order (v10 rank) breaks ties.
        out.sort(key=lambda t: (_PRI_INDEX.get(t["priority"], 3),
                                t.get("rank", 0)))
        # A parent isn't startable: while sub-tasks are open they are the
        # work, and once they are all done it is ready to close (pm
        # status), not work.
        out = [t for t in out if not t.get("progress")]
        waits = _integration_waits(conn, project, out)
    return [t for t in out if not waits[t["id"]]]


def _event_data(raw):
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        return {}


def waiting_on_integration(conn, project, task):
    """Slugs of ``task``'s done deps whose code is only on another squad's
    integration branch: merged with ``pm merge --into squad/NAME`` and not
    yet merged into the base by a later ``pm squad integrate NAME``.

    A done dep with no squad, in the task's own squad, merged straight into
    the base, or with no merge event (moved to done by hand) is met.
    """
    return _integration_waits(conn, project, [task])[task["id"]]


def _integration_waits(conn, project, tasks):
    """:func:`waiting_on_integration` for each of ``tasks``: ``{task id:
    [dep slugs]}``, in three queries at most whatever their number (the
    deps, their latest merges, the squad integrations since)."""
    with read_tx(conn):
        deps = {}
        for t in tasks:
            d = t.get("depends_on")
            deps[t["id"]] = d if d is not None else _deps_of(
                conn, t["id"], project)
        out = {t["id"]: [] for t in tasks}
        slugs = sorted({s for d in deps.values() for s in d})
        if not slugs:
            return out
        info = {r["slug"]: r for r in conn.execute(
            "SELECT id, slug, status, squad FROM tasks WHERE project = ?"
            " AND slug " + IN_IDS, (project, id_list(slugs)))}
        done = [r["id"] for r in info.values()
                if r["status"] == "done" and r["squad"]]
        if not done:
            return out
        # The latest merge of each (a bare column takes the MAX row's).
        merges = {r["task_id"]: r for r in conn.execute(
            "SELECT task_id, MAX(id) AS id, data FROM events WHERE kind ="
            " 'merge' AND task_id " + IN_IDS + " GROUP BY task_id",
            (id_list(done),))}
        into = {tid: (m["id"], _event_data(m["data"]))
                for tid, m in merges.items()}
        into = {tid: v for tid, v in into.items() if v[1].get("into")}
        integrated = []
        if into:
            integrated = [(r["id"], _event_data(r["data"]).get("squad"))
                          for r in conn.execute(
                              "SELECT id, data FROM events WHERE project = ?"
                              " AND kind = 'squad_integrate' AND id > ?",
                              (project, min(v[0] for v in into.values())))]
    for t in tasks:
        for slug in deps[t["id"]]:
            dt = info.get(slug)
            if dt is None or dt["status"] != "done" or not dt["squad"] \
                    or dt["squad"] == t.get("squad"):
                continue
            if dt["id"] not in into:
                continue
            merge_id, mdata = into[dt["id"]]
            squad = mdata.get("squad") or dt["squad"]
            if not any(i > merge_id and s == squad for i, s in integrated):
                out[t["id"]].append(slug)
    return out


# ---------------------------------------------------------------- sprints

def _clean_sprint_name(name):
    from pmtool import text_mask
    name = " ".join(str(name or "").split())
    if not name:
        raise ValueError("sprint name must not be empty")
    if name.lower() in RESERVED_SPRINT_NAMES:
        raise ValueError("sprint name %s is reserved"
                         % sprint_text.named(name))
    if not slugify(name):
        raise ValueError("invalid sprint name %s (needs a letter or digit)"
                         % sprint_text.named(name))
    return text_mask.check_identifier("sprint name", name)


def _sprint_dict(row):
    if row is None:
        return None
    d = dict(row)
    try:
        d["retro"] = json.loads(d["retro"]) if d["retro"] else {}
    except ValueError:
        d["retro"] = {}
    return d


def _require_sprint(conn, project, name):
    s = get_sprint(conn, project, name)
    if s is None:
        raise KeyError("no sprint %s in project %r"
                       % (sprint_text.named(name), project))
    return s


def _check_task_sprint(conn, project, sprint):
    """A task's sprint value: None/"" -> None; else an open sprint's name."""
    if sprint is None or not str(sprint).strip():
        return None
    s = _require_sprint(conn, project, " ".join(str(sprint).split()))
    if s["status"] == "closed":
        raise ValueError("sprint %s is closed" % sprint_text.named(s["name"]))
    return s["name"]


class ResolvedSprint(str):
    """A sprint name already looked up (:func:`resolve_sprint`): passed as
    a ``sprint`` selector, :func:`sprint_scope` takes it as is."""


def resolve_sprint(conn, project, sprint=None):
    """``sprint`` as a selector that needs no more lookups: ``"*"`` for
    all tasks, else a :class:`ResolvedSprint` (one read, here), so a
    caller that hands one selector to several readers looks it up once."""
    name = sprint_scope(conn, project, sprint)
    return "*" if name is None else ResolvedSprint(name)


def sprint_scope(conn, project, sprint=None):
    """The sprint name a ``sprint`` selector means, or None for all tasks."""
    if sprint == "*":
        return None
    if isinstance(sprint, ResolvedSprint):
        return str(sprint)
    if sprint is None:
        s = active_sprint(conn, project)
        return s["name"] if s else None
    return _require_sprint(conn, project, sprint)["name"]


@atomic
def add_sprint(conn, project, name, goal="", position=None, writer=None):
    """Add a planned sprint. ``writer``: who wrote the goal
    (:mod:`pmtool.text_mask`; None: an agent, masked)."""
    from pmtool import sprint_text, text_mask
    name = _clean_sprint_name(name)
    # At the door only (lookups of a name already stored still work): no
    # ESC or bidi control in a new name, and the goal is one line.
    if sprint_text.has_unsafe(name):
        raise ValueError(sprint_text.NAME_REFUSAL)
    goal = text_mask.prepare(conn, writer, sprint_text.one_line(goal))
    if get_project(conn, project) is None:
        raise ValueError("unknown project %r" % (project,))
    if get_sprint(conn, project, name) is not None:
        raise ValueError("sprint %s already exists in project %r"
                         % (sprint_text.named(name), project))
    for s in list_sprints(conn, project):
        if slugify(s["name"]) == slugify(name):
            raise ValueError("sprint %s clashes with existing sprint %s"
                             % (sprint_text.named(name),
                                sprint_text.named(s["name"])))
    if position is None:
        position = conn.execute(
            "SELECT COALESCE(MAX(position), 0) + 1 FROM sprints"
            " WHERE project = ?", (project,)).fetchone()[0]
    ts = now()
    with conn:
        conn.execute(
            "INSERT INTO sprints (project, name, goal, status, position,"
            " created, updated) VALUES (?, ?, ?, 'planned', ?, ?, ?)",
            (project, name, goal or "", int(position), ts, ts))
        _log(conn, project, "sprint_add", None,
             {"sprint": name, "goal": goal or "", "position": int(position)})
        _sync_order(conn, project)
    return get_sprint(conn, project, name)


def get_sprint(conn, project, name):
    return _sprint_dict(conn.execute(
        "SELECT * FROM sprints WHERE project = ? AND name = ?",
        (project, name)).fetchone())


def list_sprints(conn, project):
    return [_sprint_dict(r) for r in conn.execute(
        "SELECT * FROM sprints WHERE project = ? ORDER BY position, id",
        (project,)).fetchall()]


def active_sprint(conn, project):
    return _sprint_dict(conn.execute(
        "SELECT * FROM sprints WHERE project = ? AND status = 'active'"
        " ORDER BY position, id LIMIT 1", (project,)).fetchone())


@atomic
def start_sprint(conn, project, name, extra=None):
    """Make ``name`` the active sprint; only one may be active at a time.
    ``extra``: more keys for the ``sprint_start`` event (``pm sprint start
    --out-of-order`` records ``out_of_order`` and ``next_was``)."""
    s = _require_sprint(conn, project, name)
    if s["status"] == "active":
        return s
    if s["status"] == "closed":
        raise ValueError("sprint %s is closed and cannot be restarted"
                         % sprint_text.named(s["name"]))
    cur = active_sprint(conn, project)
    if cur is not None:
        raise ValueError("sprint %s is already active in project %r; close "
                         "it first (pm sprint close)"
                         % (sprint_text.named(cur["name"]), project))
    ts = now()
    with conn:
        conn.execute("UPDATE sprints SET status = 'active', started = ?,"
                     " updated = ? WHERE id = ?", (ts, ts, s["id"]))
        _log(conn, project, "sprint_start", None,
             dict(extra or {}, sprint=s["name"]))
        _sync_order(conn, project)  # started out of order: it runs now
    return get_sprint(conn, project, s["name"])


def next_planned_sprint(conn, project, exclude=None):
    """The next sprint to run: the first planned sprint in run order
    (``position``, then id: :func:`list_sprints`), leaving out the sprint
    named ``exclude``; None when there is none. The one rule for "the next
    planned sprint" (sprint close's carry-over, QA's task, triage's snooze
    until the next sprint, ``pm status``). The run order is the roadmap's
    order of goals for the sprints planned from one, and can differ from
    the sprints' names (docs/roadmap.md, section 15)."""
    for s in list_sprints(conn, project):
        if s["status"] == "planned" and s["name"] != exclude:
            return s
    return None


def _sync_order(conn, project):
    """Keep the roadmap's order and the sprints' run order one order
    (:func:`pmtool.roadmap_order.sync`), inside the caller's write."""
    from pmtool import roadmap_order  # it imports db
    roadmap_order.sync(conn, project)


def _sprint_task_events(conn, tids, since):
    """Status/review events for task ids since ``since``, oldest first."""
    out = {tid: [] for tid in tids}
    if not tids:
        return out
    marks = ",".join("?" * len(tids))
    rows = conn.execute(
        "SELECT ts, task_id, kind, data FROM events WHERE task_id IN (%s)"
        " AND kind IN ('status', 'review') AND ts >= ? ORDER BY id"
        % marks, list(tids) + [since or ""]).fetchall()
    for r in rows:
        try:
            data = json.loads(r["data"]) if r["data"] else {}
        except ValueError:
            data = {}
        out[r["task_id"]].append((r["ts"], r["kind"], data))
    return out


def status_history(conn, project=None, task_ids=None):
    """``{task_id: [(ts, to), ...]}`` of all ``status`` events, oldest
    first, for a project and/or a list of task ids."""
    where, args = ["kind = 'status'", "task_id IS NOT NULL"], []
    if project is not None:
        where.append("project = ?")
        args.append(project)
    if task_ids is not None:
        if not task_ids:
            return {}
        where.append("task_id " + IN_IDS)
        args.append(id_list(task_ids))
    out = {}
    for r in conn.execute("SELECT ts, task_id, data FROM events WHERE %s"
                          " ORDER BY id" % " AND ".join(where), args):
        try:
            data = json.loads(r["data"]) if r["data"] else {}
        except ValueError:
            data = {}
        out.setdefault(r["task_id"], []).append(
            (r["ts"], data.get("to") if isinstance(data, dict) else None))
    return out


def done_duplicate(task):
    """Whether every count leaves ``task`` out as a duplicate: it was
    closed as one (``duplicate_of`` set, status ``done``), so it is neither
    delivered nor in scope. A duplicate reopened (not done) is in scope
    again and counts like any task. The one rule of milestone progress,
    ``pm stats``, Insights, the burn-up, the sprint retro and ``pm sprint
    show``; ``static/sprint.js`` doneDuplicate() is its twin
    (tests/test_reopened_duplicates.py feeds them the same tasks)."""
    return bool(task.get("duplicate_of")) and task.get("status") == "done"


def count_tasks(tasks):
    """``{"total": n, <status>: n, ..., "duplicates": n}`` for ``tasks``
    counted by :func:`done_duplicate`'s rule: a task done as a duplicate is
    in neither the total nor any status, only in ``duplicates``. What
    ``pm sprint list`` / ``show`` and the Roadmap's task counts use;
    ``static/sprint.js`` countTasks() is its twin."""
    out = {s: 0 for s in STATUSES}
    out["total"] = out["duplicates"] = 0
    for t in tasks:
        if done_duplicate(t):
            out["duplicates"] += 1
        else:
            out["total"] += 1
            out[t["status"]] = out.get(t["status"], 0) + 1
    return out


def cycle_seconds(task, status_events):
    """A done task's cycle time: first move into in_progress -> last move
    into done, in whole seconds; None if not done or either is missing.
    ``status_events`` is the task's ``[(ts, to), ...]``, oldest first
    (see :func:`status_history`). Shared by ``pm stats`` and the retro."""
    if task["status"] != "done":
        return None
    starts = [ts for ts, to in status_events if to == "in_progress"]
    ends = [ts for ts, to in status_events if to == "done"]
    if not starts or not ends:
        return None
    a, b = _parse_now_ts(starts[0]), _parse_now_ts(ends[-1])
    if a is None or b is None or b < a:
        return None
    return int((b - a).total_seconds())


# now()'s form; \d as strptime's %Y..%S read it (any decimal digit).
_TS_RE = re.compile(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):([0-5]\d)Z")


def _parse_now_ts(ts):
    """A :func:`now` timestamp as an aware datetime, None if it isn't
    one. ``strptime`` is slow (the board parses one per done task), so
    the canonical form is read by hand and anything else goes to it."""
    m = _TS_RE.fullmatch(ts) if isinstance(ts, str) else None
    if m:
        try:
            return datetime(*map(int, m.groups()), tzinfo=timezone.utc)
        except ValueError:
            return None  # e.g. February 30th: strptime refuses it too
    try:
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _retro(conn, project, sprint, tasks):
    """Retro numbers for a sprint's tasks (before carry-over)."""
    events = _sprint_task_events(conn, [t["id"] for t in tasks],
                                 sprint["started"] or sprint["created"])
    # Cycle time uses each task's whole status history, as pm stats does,
    # not just the events since the sprint started.
    history = status_history(conn, task_ids=[t["id"] for t in tasks])
    from pmtool import runs  # runs imports db
    by_task = runs.runs_by_task(conn, project, [t["id"] for t in tasks])
    done, carried, rework, blocked, cycles = [], [], [], [], []
    duplicates = []  # done as a duplicate (v8): closed, but not delivered
    for t in tasks:
        if done_duplicate(t):
            duplicates.append(t["slug"])
            continue
        # Include failed or abandoned runs, as pm stats does.
        if runs._summary(by_task.get(t["id"], []))["rework"] > 0:
            rework.append(t["slug"])
        evs = events[t["id"]]
        (done if t["status"] == "done" else carried).append(t["slug"])
        if t["status"] == "blocked":
            blocked.append(t["slug"])
        reviewed = False
        for ts, kind, data in evs:
            if kind == "review":
                reviewed = True
            elif data.get("to") == "backlog" and (
                    data.get("from") in ("review", "done") or reviewed):
                if t["slug"] not in rework:
                    rework.append(t["slug"])
                break
        c = cycle_seconds(t, history.get(t["id"], []))
        if c is not None:
            cycles.append(c)
    return {"done": done, "carried": carried, "rework": rework,
            "blocked": blocked, "duplicates": duplicates,
            "cycle_time_avg_s": (int(round(sum(cycles) / len(cycles)))
                                 if cycles else None)}


@atomic
def close_sprint(conn, project, name, carry_to=None):
    """Close a sprint, move its unfinished tasks on, and return the retro.

    Unfinished tasks go to ``carry_to``; by default the next planned sprint
    in run order (:func:`next_planned_sprint`), else they become
    unscheduled. ``carry_to=""`` forces
    unscheduled. The retro is stored on the sprint and returned::

        {done, carried, rework, blocked: [slugs], cycle_time_avg_s,
         sprint, goal, carried_to}
    """
    s = _require_sprint(conn, project, name)
    if s["status"] == "closed":
        raise ValueError("sprint %s is already closed"
                         % sprint_text.named(s["name"]))
    if carry_to is None:
        nxt = next_planned_sprint(conn, project, exclude=s["name"])
        target = nxt["name"] if nxt else None
    elif not str(carry_to).strip():
        target = None
    else:
        t = _require_sprint(conn, project, " ".join(str(carry_to).split()))
        if t["id"] == s["id"]:
            raise ValueError("cannot carry sprint %s over to itself"
                             % sprint_text.named(s["name"]))
        if t["status"] == "closed":
            raise ValueError("cannot carry over to closed sprint %s"
                             % sprint_text.named(t["name"]))
        target = t["name"]
    tasks = [t for t in list_tasks(conn, project) if t["sprint"] == s["name"]]
    retro = _retro(conn, project, s, tasks)
    retro.update({"sprint": s["name"], "goal": s["goal"],
                  "carried_to": target})
    for slug in retro["carried"]:
        update_task(conn, project, slug, sprint=target)
    ts = now()
    with conn:
        conn.execute("UPDATE sprints SET status = 'closed', closed = ?,"
                     " updated = ?, retro = ? WHERE id = ?",
                     (ts, ts, json.dumps(retro, sort_keys=True), s["id"]))
        _log(conn, project, "sprint_close", None, retro)
        _sync_order(conn, project)
    return retro


# ---------------------------------------------------------------- events

def log_event(conn, project, kind, task_id=None, data=None, *,
              change=None, writer=None, text_fields=None):
    """Log an event, or apply a text-bearing change with its event.

    A change receives the prepared text fields and returns (result, event
    data). None event data omits the event for an unchanged row. Both the
    change and its event commit in the same transaction.
    """
    if change is None:
        with conn:
            return _log(conn, project, kind, task_id, data)

    from pmtool import text_mask
    with write_tx(conn):
        fields = dict(text_fields or {})
        text_mask.prepare_fields(conn, writer, fields, fields)
        result, event_data = change(fields)
        if event_data is not None:
            _log(conn, project, kind, task_id, event_data)
        return result


def list_events(conn, project=None, task_id=None, limit=50, since=None,
                skip_kinds=(), global_kinds=(), skip_projects=()):
    """Events, newest first; or with ``since``, those with id > since,
    oldest first (for polling). ``limit`` applies in SQL either way, after
    leaving out events whose kind is in ``skip_kinds``. With ``project``,
    ``global_kinds`` also takes the events of those kinds logged under no
    project (``""``: global preference writes, which a board showing one
    project must see too). ``skip_projects`` leaves out the events of
    those projects (the board's All projects without hidden ones)."""
    if since is not None:
        if (isinstance(since, bool) or not isinstance(since, int)
                or since < 0):
            raise ValueError("since must be a non-negative int, got %r"
                             % (since,))
    where, args = [], []
    if project is not None:
        where.append(_project_where(global_kinds))
        args.append(project)
        args.extend(global_kinds or ())
    if task_id is not None:
        where.append("task_id = ?")
        args.append(task_id)
    if since is not None:
        where.append("id > ?")
        args.append(since)
    if skip_kinds:
        where.append("kind NOT IN (%s)" % ",".join("?" * len(skip_kinds)))
        args.extend(skip_kinds)
    if skip_projects:
        where.append("project NOT IN (%s)"
                     % ",".join("?" * len(skip_projects)))
        args.extend(skip_projects)
    if getattr(conn, "hide_skill_sources", False):
        from pmtool import skill_source_privacy
        where.append(skill_source_privacy.visible_event(conn))
    sql = "SELECT * FROM events"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id ASC" if since is not None else " ORDER BY id DESC"
    if limit is not None:
        sql += " LIMIT ?"
        args.append(int(limit))
    out = []
    for r in conn.execute(sql, args).fetchall():
        d = dict(r)
        try:
            d["data"] = json.loads(d["data"]) if d["data"] else {}
        except ValueError:
            d["data"] = {"raw": d["data"]}
        out.append(d)
    return out


def push_paused(conn, project):
    """The latest ``push_failed`` event of ``project`` if no ``push_resumed``
    event came after it (auto-push is paused), else None."""
    # The latest of each kind, each one probe of idx_events_kind (v13);
    # "kind IN (...) ORDER BY id DESC" walked every event of the project.
    row = conn.execute(
        "SELECT * FROM events WHERE id = (SELECT MAX(id) FROM ("
        " SELECT MAX(id) AS id FROM events WHERE project = ? AND"
        " kind = 'push_failed' UNION ALL SELECT MAX(id) FROM events WHERE"
        " project = ? AND kind = 'push_resumed'))",
        (project, project)).fetchone()
    if row is None or row["kind"] != "push_failed":
        return None
    d = dict(row)
    try:
        d["data"] = json.loads(d["data"]) if d["data"] else {}
    except ValueError:
        d["data"] = {"raw": d["data"]}
    return d


def _project_where(global_kinds=()):
    """The events filter for one project, plus ``global_kinds`` events
    logged under no project (see :func:`list_events`)."""
    if not global_kinds:
        return "project = ?"
    return ("(project = ? OR (project = '' AND kind IN (%s)))"
            % ",".join("?" * len(global_kinds)))


def latest_event_id(conn, project=None, global_kinds=()):
    """Highest event id (optionally within ``project``, plus its
    ``global_kinds`` as in :func:`list_events`), or 0 if none."""
    from pmtool import skill_source_privacy
    sql = "SELECT MAX(id) FROM events WHERE " + skill_source_privacy.visible_event(conn)
    args = ()
    if project is not None:
        sql += " AND " + _project_where(global_kinds)
        args = (project,) + tuple(global_kinds or ())
    row = conn.execute(sql, args).fetchone()
    return int(row[0] or 0) if row else 0
