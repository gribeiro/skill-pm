"""Seeds for the Insights page (tests/test_insights_page.py and its
screenshots): the second mock's five insights (tests/fixtures/
insights_mock.json, docs/design/mocks/insights-2/data.js in the store's
shape) stored through the store's own functions, the mock's reactions, a
run reading or failed, and knowledge base problems that make the findings
engine say something. No analyst exists yet: these are the only way to
see the page with insights on it."""

import json
import os

from pmtool import db, insights_store as st, kb

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures",
                       "insights_mock.json")
SOURCES = {"sprints": 24, "qa_reports": 7, "kb_entries": 36, "findings": 5}


def mock_insights():
    with open(FIXTURE, encoding="utf-8") as f:
        return json.load(f)["insights"]


def done_run(conn, project, items=None, sources=None, kind="manual"):
    """A finished run holding ``items`` (default: the mock's five);
    returns ``{key: insight id}``."""
    r = st.start_run(conn, project, kind=kind, sources=sources or SOURCES)
    for ins in (mock_insights() if items is None else items):
        st.add_insight(conn, project, r["id"], ins)
    st.finish_run(conn, project, r["id"])
    return {i["key"]: i["id"] for i in st.show(conn, project)["insights"]}


def running_run(conn, project, activity="QA reports, 4 of 7"):
    r = st.start_run(conn, project, kind="manual", sources=SOURCES)
    if activity:
        st.set_activity(conn, project, r["id"], activity)
    return r["id"]


def failed_run(conn, project, reason="it reached its limit of 40 turns"):
    rid = running_run(conn, project, activity="the knowledge base, 30 of 36")
    st.fail_run(conn, project, rid, reason)
    return rid


def acted(conn, project, ids):
    """The mock's state 4: insight 1 filed as a task, 3 added as a
    convention, 4 marked wrong, 5 dismissed (as the store records them;
    the reaction routes are insights-reactions')."""
    db.add_task(conn, project, "merge-runs-area-qa",
                "Merge check runs the QA modules for the task's area",
                priority="P1")
    kb.add_entry(conn, project, "conv-change-method-after-three-partials",
                 "Three partial fixes in a row: change the method", kind="page",
                 body="When a problem's last three outcomes are partly worked, change the method.",
                 tags=["convention", "insights"])
    st.add_reaction(conn, project, ids["review-passes-what-qa-fails"], "acted",
                    action=0, ref="merge-runs-area-qa")
    st.add_reaction(conn, project, ids["masking-by-form-never-converges"], "acted",
                    action=1, ref="conv-change-method-after-three-partials")
    st.add_reaction(conn, project, ids["pm-signals-unread"], "wrong",
                    text="pm-reads-requests-sooner merged after this run: the last six requests got a "
                         "reply within 2 minutes. The waits are fixed; the reader-side test is still "
                         "worth having, but not as the PM's problem.", ref="analyst-corrections")
    st.add_reaction(conn, project, ids["merge-conflicts-flat"], "dismissed",
                    text="Not now: a README_AGENTS conflict takes a minute to resolve. Raise it again "
                         "if one breaks something.")


PROBLEMS = [
    ("header-overflow-untested-widths", "Board header overflows at widths nobody measured",
     ["failed", "worked", "failed", "mixed", "worked", "worked", "failed", "worked", "mixed", "worked"]),
    ("secret-masking-forms-keep-slipping", "Secret masking: QA finds new forms that slip past it",
     ["failed", "mixed", "mixed", "mixed", "mixed", "mixed", "worked"]),
    ("board-requests-hidden-from-pm", "Board requests hidden from the PM by a list filter",
     ["failed", "worked", None, "worked", "failed"]),
]


def findings(conn, project):
    """Knowledge base problems with many attempts: came_back findings
    (docs/insights.md), each with tasks to link."""
    slugs = [t["slug"] for t in db.list_tasks(conn, project)][:8]
    for slug, title, outcomes in PROBLEMS:
        kb.add_entry(conn, project, slug, title, summary="It keeps coming back.",
                     tasks=slugs[:6] if slug.startswith("header") else slugs[:2])
        for i, o in enumerate(outcomes):
            kb.add_attempt(conn, project, slug, "Attempt %d: change the rule for case %d" % (i + 1, i + 1),
                           outcome=o, observed=("Observed by QA in round %d" % (i + 1)) if o else "")
