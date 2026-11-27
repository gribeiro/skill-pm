#!/usr/bin/env python3
"""Seed data for QA of Sprint 12's board core (qa-s12-board-core).

``seed_s12(conn)`` is ``board_qa.seed_s11`` (the shop with two closed
sprints, the blog with none, the long project/sprint/squad names) plus:

- ``metrics``: five closed sprints and an active one, every closed sprint
  with done tasks whose cycle times are known (a fake clock while seeding),
  runs on two models (ok, failed then ok = rework, abandoned), labels,
  priorities, QA bugs, a done duplicate (left out) and one very slow task
  (Sprint 4) for the cycle-time axis' outlier arrow. Insights draws charts
  for it (3+ sprints).
- ``solo``: one closed sprint with two done tasks (Insights' one-sprint
  state: numbers, not charts).
- the blog keeps no closed sprint (Insights' empty state).

Used by tests/qa/test_board_s12.py and scripts/qa/s12_core_sweep.py.
Standard library only; never opens the real DB (the caller's conn is a
temp DB set up by board_qa.Board).
"""

import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
for p in (str(ROOT), str(ROOT / "scripts" / "qa")):
    if p not in sys.path:
        sys.path.insert(0, p)

import board_qa as qa  # noqa: E402

METRICS = "metrics"
SOLO = "solo"
METRIC_SPRINTS = ["Sprint 1", "Sprint 2", "Sprint 3", "Sprint 4", "Sprint 5"]
OUTLIER = "m4-very-slow"

# per sprint: (slug suffix, priority, labels, hours in progress, runs)
# runs: list of outcomes in order ("ok", "failed", "abandoned"); model
# alternates opus / sonnet by task.
PLAN = {
    "Sprint 1": [("a", "P0", ["api"], 2, ["ok"]), ("b", "P1", ["ux"], 5, ["ok"]),
                 ("c", "P1", [], 3, ["failed", "ok"]), ("d", "P2", ["api"], 8, ["ok"])],
    "Sprint 2": [("a", "P0", ["api"], 4, ["ok"]), ("b", "P1", ["ux"], 6, ["ok"]),
                 ("c", "P2", ["ux"], 2, ["ok"]), ("d", "P1", ["qa", "bug"], 1, ["ok"]),
                 ("e", "P2", [], 9, ["failed", "failed", "ok"])],
    "Sprint 3": [("a", "P0", ["api"], 3, ["ok"]), ("b", "P1", [], 4, ["abandoned", "ok"]),
                 ("c", "P2", ["ux"], 5, ["ok"])],
    "Sprint 4": [("a", "P1", ["api"], 2, ["ok"]), ("b", "P1", ["ux"], 3, ["ok"]),
                 ("c", "P2", ["qa", "bug"], 2, ["ok"]), ("d", "P0", ["api"], 4, ["ok"]),
                 ("very-slow", "P2", ["api"], 480, ["ok"])],
    "Sprint 5": [("a", "P0", ["api"], 6, ["ok"]), ("b", "P1", ["ux"], 1, ["failed", "ok"]),
                 ("c", "P2", ["api"], 2, ["ok"]), ("d", "P1", [], 3, ["ok"])],
}


def slug_of(sprint, suffix):
    return "m%s-%s" % (sprint.split()[-1], suffix)


def seed_metrics(conn, clock):
    from pmtool import db, relations, runs
    db.upsert_project(conn, METRICS, goal="Metrics for Insights", base="main")
    for n in METRIC_SPRINTS + ["Sprint 6"]:
        db.add_sprint(conn, METRICS, n, goal="%s goal" % n)
    k = 0
    for sprint in METRIC_SPRINTS:
        db.start_sprint(conn, METRICS, sprint)
        clock.step(1)
        rows = PLAN[sprint]
        for suffix, pri, labels, hours, outcomes in rows:
            db.add_task(conn, METRICS, slug_of(sprint, suffix), "%s task %s" % (sprint, suffix),
                        priority=pri, owner="worker", sprint=sprint, labels=labels)
            clock.step(0.5)
        for suffix, pri, labels, hours, outcomes in rows:
            slug = slug_of(sprint, suffix)
            model = ("opus", "sonnet")[k % 2]
            k += 1
            db.update_task(conn, METRICS, slug, status="in_progress")
            per = hours / float(len(outcomes))
            for o in outcomes:
                runs.start_run(conn, METRICS, slug, model=model)
                clock.step(per)
                runs.finish_run(conn, METRICS, slug, o, archive=False)
            db.update_task(conn, METRICS, slug, status="review")
            clock.step(0.5)
            db.update_task(conn, METRICS, slug, status="done")
            clock.step(0.25)
        if sprint == "Sprint 2":
            # a duplicate, done: left out everywhere
            db.add_task(conn, METRICS, "m2-dup", "Sprint 2 duplicate", priority="P2",
                        owner="pm", sprint=sprint)
            relations.relate(conn, METRICS, "m2-dup", "duplicate", slug_of(sprint, "a"))
        if sprint == "Sprint 5":
            # one unfinished task, carried on at close
            db.add_task(conn, METRICS, "m5-carried", "Sprint 5 carried", priority="P2",
                        owner="worker", sprint=sprint, labels=["ux"])
        clock.step(12)
        db.close_sprint(conn, METRICS, sprint, carry_to="Sprint 6")
        clock.step(2)
    db.start_sprint(conn, METRICS, "Sprint 6")
    db.add_task(conn, METRICS, "m6-open", "Sprint 6 open task", priority="P1",
                owner="worker", sprint="Sprint 6", labels=["api"])


def seed_solo(conn, clock):
    from pmtool import db, runs
    db.upsert_project(conn, SOLO, goal="One closed sprint", base="main")
    db.add_sprint(conn, SOLO, "First", goal="The only closed sprint")
    db.add_sprint(conn, SOLO, "Second", goal="Next")
    db.start_sprint(conn, SOLO, "First")
    for slug, hours in (("solo-a", 3), ("solo-b", 7)):
        db.add_task(conn, SOLO, slug, "Solo task %s" % slug[-1], priority="P1",
                    owner="worker", sprint="First", labels=["api"])
        db.update_task(conn, SOLO, slug, status="in_progress")
        runs.start_run(conn, SOLO, slug, model="opus")
        clock.step(hours)
        runs.finish_run(conn, SOLO, slug, "ok", archive=False)
        db.update_task(conn, SOLO, slug, status="done")
        clock.step(1)
    db.close_sprint(conn, SOLO, "First", carry_to="Second")


def seed_s12(conn):
    from pmtool import db
    facts = qa.seed_s11(conn)
    real_now = db.now
    clock = qa.Clock(time.time() - 60 * 86400)
    db.now = clock
    try:
        seed_metrics(conn, clock)
        seed_solo(conn, clock)
    finally:
        db.now = real_now
    facts.update(metrics=METRICS, solo=SOLO)
    return facts


if __name__ == "__main__":
    print(__doc__)
