"""A populated board for the batched-reads tests (tests/test_batch_reads.py)
and for capturing outputs before a change to the read paths: two projects;
tasks with every status and priority, labels, dependencies (met, unmet,
missing, cross-squad through an integration branch), sub-tasks, duplicate
and related links, runs, comments, squads, sprints (closed with carried
tasks, active, planned), a milestone, triage items, and done tasks old
enough to be archived next to recent ones.

``build(conn, n=...)`` is deterministic for a given clock: every timestamp
comes from :func:`clock` (patch ``db.now`` with it), so two builds made
with a fresh clock are equal row for row."""

import contextlib
import itertools
from datetime import datetime, timedelta, timezone
from unittest import mock

from pmtool import (archive, comments, db, milestones, relations, runs,
                    squads, triage)

LABELS = ("api", "ui", "infra", "docs", "urgent")


@contextlib.contextmanager
def clock(now=None, step_s=60):
    """Patch ``db.now`` with a clock that starts 40 days before ``now``
    (default: the real now), so early done tasks are archived and late ones
    are not, and moves ``step_s`` seconds per call. With a fixed ``now`` it
    also freezes the archive's notion of now (``archive._now``). Yields a
    function that jumps the clock to ``days`` days before ``now``."""
    fixed = now is not None
    now = (now or datetime.now(timezone.utc)).replace(microsecond=0)
    state = {"t": now - timedelta(days=40)}

    def tick():
        state["t"] += timedelta(seconds=step_s)
        return state["t"].strftime("%Y-%m-%dT%H:%M:%SZ")

    def jump(days):
        state["t"] = max(state["t"], now - timedelta(days=days))
    real_now = archive._now
    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch.object(db, "now", tick))
        if fixed:
            stack.enter_context(mock.patch.object(
                archive, "_now", lambda t: now if t is None else real_now(t)))
        yield jump


def build(conn, n=60, project="alpha", other="beta", jump=None):
    """Fill ``conn`` with about ``n`` tasks in ``project`` (plus a few in
    ``other``). ``jump``: the function :func:`clock` yields."""
    jump = jump or (lambda days: None)
    db.upsert_project(conn, project, goal="Ship the board", base="main")
    db.upsert_project(conn, other, goal="Docs")
    squads.add_squad(conn, project, "core", goal="Core work",
                     scope=["pmtool/"])
    squads.add_squad(conn, project, "web", goal="The board",
                     scope=["pmtool/static/"])
    for name in ("s1", "s2", "s3"):
        db.add_sprint(conn, project, name, goal="Goal " + name)
    milestones.add_milestone(conn, project, "m1", goal="First release")
    milestones.set_sprint_milestone(conn, project, "s1", "m1")
    milestones.set_sprint_milestone(conn, project, "s2", "m1")
    db.start_sprint(conn, project, "s1")

    pri = itertools.cycle(("P0", "P1", "P2", "P1"))
    squad_of = itertools.cycle(("core", "web", None))
    slugs = []
    for i in range(n):
        slug = "t%03d" % i
        deps = []
        if i % 7 == 3 and i > 2:
            deps.append(slugs[i - 2])
        if i % 11 == 5:
            deps.append(slugs[i - 1])
        if i == 9:
            deps.append("not-there")
        labels = [LABELS[j] for j in range(len(LABELS)) if (i >> j) % 3 == 1]
        db.add_task(conn, project, slug, "Task %d" % i,
                    detail="Detail of task %d" % i, priority=next(pri),
                    depends_on=deps,
                    sprint=("s1" if i % 3 == 0 else
                            "s2" if i % 3 == 1 else None),
                    squad=next(squad_of), labels=labels)
        slugs.append(slug)
    # Sub-tasks: t000..t002 are parents of the next few.
    for parent, kids in (("t000", ("t004", "t005", "t006")),
                         ("t001", ("t007",)), ("t002", ("t008", "t010"))):
        for k in kids:
            relations.set_parent(conn, project, k, parent)
    # Runs: one finished with rework, one open.
    for slug in ("t004", "t012"):
        runs.start_run(conn, project, slug, model="opus")
        runs.finish_run(conn, project, slug, "failed", archive=False)
        runs.start_run(conn, project, slug, model="opus")
    runs.finish_run(conn, project, "t004", "ok", archive=False)
    # Statuses, early ones done long ago (archived), late ones recently.
    moves = {}
    for i, slug in enumerate(slugs):
        moves[slug] = ("done" if i % 5 == 0 else "in_progress" if i % 5 == 1
                       else "review" if i % 5 == 2 else
                       "blocked" if i % 10 == 3 else "backlog")
    for slug in slugs[: n // 2]:
        if moves[slug] == "done":
            db.update_task(conn, project, slug, status="in_progress")
            db.update_task(conn, project, slug, status="done")
    db.update_task(conn, project, "t004", status="done")
    db.update_task(conn, project, "t005", status="done")
    db.update_task(conn, project, "t007", status="done")
    # Cross-squad dependency through an integration branch: t013 (web)
    # depends on t011 (core), merged into squad/core, not integrated; t017
    # depends on t015, merged and integrated afterwards.
    for dep, dependant in (("t011", "t013"), ("t015", "t017")):
        db.update_task(conn, project, dependant, squad="web")
        db.update_task(conn, project, dep, squad="core")
        db._set_deps(conn, project, dependant, [dep])
        db.update_task(conn, project, dep, status="done")
        db.log_event(conn, project, "merge", db.task_id(project, dep),
                     {"into": "squad/core", "squad": "core"})
    db.log_event(conn, project, "squad_integrate", None, {"squad": "core"})
    db.log_event(conn, project, "merge", db.task_id(project, "t011"),
                 {"into": "squad/core", "squad": "core"})
    db.update_task(conn, project, "t013", status="backlog")
    # Relations.
    relations.relate(conn, project, "t020", "duplicate", "t019", force=True)
    relations.relate(conn, project, "t021", "related", "t022")
    relations.relate(conn, project, "t021", "related", "t003")
    relations.relate(conn, project, "t023", "duplicate", "t003", force=True)
    db.update_task(conn, project, "t023", status="review")  # reopened dup
    # Comments.
    for slug in ("t001", "t001", "t003", "t030"):
        comments.add_comment(conn, project, slug, "A note on " + slug)
    # Close s1 (unfinished tasks carried to s2), start s2.
    db.close_sprint(conn, project, "s1")
    db.start_sprint(conn, project, "s2")
    jump(3)
    for slug in slugs[n // 2:]:
        if moves[slug] != "backlog":
            db.update_task(conn, project, slug, status="in_progress")
        if moves[slug] == "blocked":
            db.update_task(conn, project, slug, status="blocked",
                           owner="you")
        elif moves[slug] in ("done", "review"):
            db.update_task(conn, project, slug, status=moves[slug])
    db.update_task(conn, project, slugs[-1], owner="you",
                   notes="Waiting on a decision")
    db.update_task(conn, project, slugs[-2], status="blocked", owner="pm",
                   notes="Escalated")
    # Triage: one from a task, one accepted into a task, one plain.
    a = triage.add_item(conn, project, "Found a bug", "Detail",
                        from_task="t003", labels=["api"])
    triage.add_item(conn, project, "Another finding", "More")
    triage.accept(conn, project, a["id"], slug="from-triage")
    triage.add_item(conn, project, "Third", "x", from_task="t030")
    # The other project.
    db.add_task(conn, other, "write-docs", "Write docs", priority="P2")
    db.add_task(conn, other, "old-docs", "Old docs", priority="P1")
    db.update_task(conn, other, "old-docs", status="done")
    return slugs


# What the batched-reads change must leave byte for byte as it was: the
# board's task and squad lists and the CLI's status, next and task list
# (JSON and text). (name, path) for the API, (name, argv) for ``pm``.
API_CALLS = (
    ("api_tasks", "/api/tasks?project=alpha"),
    ("api_tasks_archived", "/api/tasks?project=alpha&archived=1"),
    ("api_tasks_only", "/api/tasks?project=alpha&archived=only"),
    ("api_tasks_all_projects", "/api/tasks?archived=1"),
    ("api_tasks_all_projects_0", "/api/tasks"),
    ("api_tasks_squad", "/api/tasks?project=alpha&squad=web&archived=1"),
    ("api_tasks_squad_0", "/api/tasks?project=alpha&squad=web"),
    ("api_tasks_supervisor_0", "/api/tasks?project=alpha&squad=(supervisor)"),
    ("api_tasks_done_0", "/api/tasks?project=alpha&status=done"),
    ("api_squads", "/api/squads?project=alpha"),
    ("api_squads_s2", "/api/squads?project=alpha&sprint=s2"),
    ("api_squad_core", "/api/squads/alpha/core"),
    ("api_task", "/api/tasks/alpha/t001"),
)
CLI_CALLS = (
    ("status", ["status", "--project", "alpha"]),
    ("status_archived", ["status", "--project", "alpha", "--archived"]),
    ("status_sprint", ["status", "--project", "alpha", "--sprint", "s1"]),
    ("status_all", ["status", "--all"]),
    ("status_all_archived", ["status", "--all", "--archived"]),
    ("next", ["next", "--project", "alpha"]),
    ("next_all_sprints", ["next", "--project", "alpha", "--sprint", "*"]),
    ("next_squad", ["next", "--project", "alpha", "--squad", "web"]),
    ("task_list", ["task", "list", "--project", "alpha"]),
    ("task_list_label", ["task", "list", "--project", "alpha", "--label",
                         "api"]),
    ("task_list_all", ["task", "list", "--project", "alpha", "--all"]),
    ("task_list_archived", ["task", "list", "--project", "alpha",
                            "--archived"]),
    ("task_show", ["task", "show", "t013", "--project", "alpha"]),
    ("squad_status", ["status", "--squads", "--project", "alpha"]),
)


def capture(dbfile, api_calls=API_CALLS, cli_calls=CLI_CALLS):
    """``{name: text}`` of every call on the board in ``dbfile`` (``PM_DB``
    must point at it, plugins off): API bodies as served, and ``pm`` runs
    as ``"rc=N\\n"`` + their output, JSON and text."""
    import http.client
    import io
    import threading
    from pmtool import cli, server
    out = {}
    srv = server.BoardServer("127.0.0.1", 0, db_path=dbfile)
    srv.quiet = True
    th = threading.Thread(target=srv.serve_forever, args=(0.05,),
                          daemon=True)
    th.start()
    try:
        for name, path in api_calls:
            c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=30)
            c.request("GET", path,
                      headers={"Host": "127.0.0.1:%d" % srv.port})
            r = c.getresponse()
            out[name + ".json"] = "%d\n%s" % (r.status,
                                               r.read().decode("utf-8"))
            c.close()
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(5)
    for name, argv in cli_calls:
        for fmt in ("json", "text"):
            buf, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(buf), \
                    contextlib.redirect_stderr(err):
                rc = cli.main((["--json"] if fmt == "json" else [])
                              + argv + ["--no-plugins"])
            out["%s.%s" % (name, fmt)] = "rc=%s\n%s" % (rc, buf.getvalue())
    return out
