"""Guards for ``pm home migrate`` (pmtool.home_migrate) found missing by QA
Sprint 15 (docs/qa/sprint-15/standalone.md):

- :func:`serve_problems`: every ``pm serve`` running on a home, also one
  started in a terminal, which writes no ``serve.json``
  (:mod:`pmtool.serve_presence`).
- :func:`leftover_tmp` / :func:`remove_leftover_tmp`: the temp file a
  killed ``write_json_atomic`` leaves (``migration.json.tmp-<pid>``) does
  not make the destination "not empty"; :func:`live_writer`: one a
  running migration is writing means that migration is running.
- :func:`rollback_changes`: what a rollback of a finished migration would
  lose, also writes that log no event. The rule (docs/storage.md, "Moving
  to the SkillPM home"): a rollback refuses over any change in the new
  database since the migration, except in :data:`LIVENESS_TABLES`, rows
  that only say a host session was alive at some time; those are dropped,
  and the rollback says so.
"""

import os
import re

# Tables whose rows are liveness only: losing them loses no user data, and
# pm writes them again the next time a host session runs it.
LIVENESS_TABLES = {
    "host_sessions": "host session heartbeats: when each Claude Code, "
                     "Codex or Antigravity session last ran pm",
}

# write_json_atomic's temp files for the migration's own JSON files.
_TMP_RE = re.compile(r"^(migration|migrated|moved)\.json\.tmp-(\d+)$")


def _pid_alive(pid):
    from pmtool import squad_runtime
    try:
        return squad_runtime.pid_exists(pid)
    except (OSError, OverflowError, ValueError):
        return False


def leftover_tmp(name):
    """True when ``name`` is a migration JSON temp file whose writer is
    gone (killed between writing it and renaming it)."""
    m = _TMP_RE.match(name)
    return bool(m) and int(m.group(2)) != os.getpid() \
        and not _pid_alive(int(m.group(2)))


def live_writer(folder):
    """The pid of another live process writing one of the migration's JSON
    files in ``folder`` (its temp file is there), or None. Such a file is
    a running ``pm home migrate``'s, not something making the folder "not
    empty"."""
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return None
    for n in names:
        m = _TMP_RE.match(n)
        if m and int(m.group(2)) != os.getpid() \
                and _pid_alive(int(m.group(2))):
            return int(m.group(2))
    return None


def lock_pid(path):
    """The pid the migration lock's holder wrote in ``path``, when it is a
    live process other than this one; else None."""
    try:
        with open(path) as f:
            pid = int(f.read(32).strip() or 0)
    except (OSError, ValueError):
        return None
    return pid if pid > 0 and pid != os.getpid() and _pid_alive(pid) \
        else None


def remove_leftover_tmp(folder):
    """Remove :func:`leftover_tmp` files in ``folder`` (the caller holds
    the migration lock); returns their names."""
    out = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return out
    for n in names:
        if leftover_tmp(n):
            try:
                os.unlink(os.path.join(folder, n))
                out.append(n)
            except OSError:
                pass
    return out


def serve_problems(home_dir, recorded_pid=None):
    """``[text]``: each board server running on ``home_dir`` that is not
    the recorded ``--ensure`` one (``recorded_pid``), and how to stop it."""
    from pmtool import serve_presence
    out = []
    for s in serve_presence.running(home_dir):
        pid = s.get("pid")
        if recorded_pid and pid == recorded_pid:
            continue
        out.append("pm serve is running (pid %s%s) on this database: stop "
                   "it (Ctrl-C in the terminal it runs in, or `kill %s`) "
                   "and run this again" % (
                       pid, ", " + s["url"] if s.get("url") else "", pid))
    return out


def rollback_changes(current, marker):
    """``(kept, dropped)`` for a rollback of a finished migration: tables
    (``[(name, rows then, rows now)]``) changed in the new database since
    the migration, outside and inside :data:`LIVENESS_TABLES`.

    ``current`` is :func:`pmtool.home_migrate.snapshot`'s ``tables`` for
    the new database now. The marker's ``digests`` (row count and SHA-256
    per table, from this version on) catch an update too; an older marker
    has row counts only (``rows``)."""
    digests = marker.get("digests")
    then_rows = marker.get("rows") or {}
    kept, dropped = [], []
    names = set(current) | set(digests or then_rows)
    for t in sorted(names):
        now = current.get(t)
        now_n = now[0] if now else 0
        if digests is not None:
            then = digests.get(t)
            changed = (list(then) if then else None) != \
                (list(now) if now else None)
            then_n = then[0] if then else 0
        else:
            then_n = then_rows.get(t, 0)
            changed = then_n != now_n
        if changed:
            (dropped if t in LIVENESS_TABLES else kept).append(
                (t, then_n, now_n))
    return kept, dropped


def kept_text(db_path, kept):
    return ("the new database %s was written after the migration without an "
            "event (%s); rolling back would lose that. Copy what you need "
            "first, or keep the new home" % (db_path, "; ".join(
                "%s: %d rows then, %d now%s" % (
                    t, a, b, "" if a != b else ", some changed")
                for t, a, b in kept)))


def dropped_text(dropped):
    return ("Not carried back: what the new database recorded after the "
            "migration in %s. These are liveness only, not your data; pm "
            "records them again the next time a host session runs it." % (
                "; ".join("%s (%s; %d rows then, %d now)" % (
                    t, LIVENESS_TABLES[t], a, b) for t, a, b in dropped)))
