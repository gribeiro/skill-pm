"""Seeded data for tests/test_insights_check.py: this project's records that
the five insights of the Insights mock (docs/design/mocks/insights-2/data.js)
rest on, rebuilt in a temp database and a temp git repository.

- The repository holds the real files the receipts quote (QA reports,
  scripts/check.sh, docs/insights.md, CONTRIBUTING.md, the request-wait
  spike, tests/fake_owner.py, tests/qa/README.md), copied from commit
  PINNED of this repository (the ones changed since are kept in
  tests/fixtures/insights_check/pinned/), in one commit.
- The knowledge base is docs/kb/seed/servicepm.json (the real export),
  imported; the five problems the findings engine reports get the
  attempts of the engine's real output on 29 Nov 2026
  (docs/design/mocks/insights-2/findings-data.js: when each attempt and
  outcome was written, its outcome and task), and two entries the seed
  lacks are added with the text the mock quotes: ``check-wall-time`` (its
  real diagnosis, from a worker brief) and
  ``nudge-must-be-tested-from-the-reader``.
- Sprints 9 to 19 and 24 get as many done tasks, and tasks that needed a
  second worker run, as the mock's figures say (QA's "tasks delivered",
  and the share that needed a second run); Sprint 10 also gets the ten
  bugs QA filed for Sprint 9.
"""

import json
import os
import shutil
import subprocess

from pmtool import db, kb_import, runs, text_mask

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PINNED = "5ec471d"
FILES = ["docs/qa/sprint-10.md", "docs/qa/sprint-11.md",
         "docs/qa/sprint-12.md", "docs/qa/sprint-13.md",
         "docs/qa/sprint-14.md", "docs/qa/sprint-15.md",
         "scripts/check.sh", "docs/insights.md", "CONTRIBUTING.md",
         "docs/request-wait-spike.md", "tests/fake_owner.py",
         "tests/qa/README.md"]
PROJECT = "servicepm"

# sprint -> (tasks done, of them needing a second worker run)
SPRINTS = {"Sprint 9": (62, 2), "Sprint 10": (35, 3), "Sprint 11": (34, 0),
           "Sprint 12": (43, 0), "Sprint 13": (36, 0), "Sprint 14": (23, 0),
           "Sprint 15": (26, 1), "Sprint 16": (37, 0), "Sprint 17": (12, 1),
           "Sprint 18": (18, 0), "Sprint 19": (4, 0), "Sprint 24": (3, 0)}
QA_BUGS_S9 = ["qa-bug-relate-reverse-duplicate-message",
              "qa-bug-logo-hidden-on-phone",
              "qa-bug-burnup-strip-count-mismatch",
              "qa-bug-ask-result-sprint-sprint",
              "qa-bug-label-chip-no-ellipsis",
              "qa-bug-phone-move-button-40px", "qa-bug-touch-logo-link-24px",
              "qa-bug-settings-board-no-density",
              "qa-bug-squad-strip-sprint-name-390",
              "qa-bug-serial-tests-run-qa-suite"]

# The engine's trails (findings-data.js): entry -> title and, per attempt,
# (recorded, outcome, outcome recorded, task, change when the seed has no
# attempt at that time).
TRAILS = {
    "board-requests-hidden-from-pm": (
        "Board requests hidden from the PM by a list filter", [
            ("2026-11-26T22:04:30Z", "failed", "2026-11-28T01:11:43Z",
             "board-request-assistant", None),
            ("2026-11-27T05:05:52Z", "worked", "2026-11-27T08:40:49Z",
             "the-pm-can-miss-board-requests-the-assistant-alr", None),
            ("2026-11-27T18:30:08Z", "worked", "2026-11-27T21:04:28Z",
             "cli-fixes-s12", None),
            ("2026-11-28T22:40:57Z", "unknown", "2026-11-28T22:40:57Z",
             "pm-reads-requests-sooner", "pm status prints requests_waiting "
             "first, before the task list."),
            ("2026-11-28T23:41:31Z", "failed", "2026-11-28T23:41:31Z",
             "pm-reads-requests-sooner", "pm request wait and needs_pm were "
             "meant to cover approved roadmap goals through a hook")]),
    "header-overflow-untested-widths": (
        "Board header overflows at widths nobody measured", [
            ("2026-11-27T01:26:27Z", "failed", "2026-11-28T01:11:43Z",
             "design-touch-header", None),
            ("2026-11-27T05:30:39Z", "failed", "2026-11-27T07:15:20Z",
             "board-leftovers-4", None),
            ("2026-11-27T06:43:49Z", "worked", "2026-11-27T15:02:20Z",
             "header-tablet-widths", None),
            ("2026-11-27T07:25:45Z", "worked", "2026-11-27T15:02:20Z",
             "qa-fixes-s11-a", None),
            ("2026-11-27T09:27:09Z", "failed", "2026-11-27T21:04:28Z",
             "board-leftovers-6", None),
            ("2026-11-27T20:33:26Z", "worked", "2026-11-27T22:52:45Z",
             "board-fixes-s13", None),
            ("2026-11-28T06:29:47Z", "worked", "2026-11-28T08:46:24Z",
             "theme-shots-qa", "Theme screenshots at every width."),
            ("2026-11-28T20:22:22Z", "worked", "2026-11-28T20:22:22Z",
             "fix-s15-test-infra", "The header sweep runs at every width."),
            ("2026-11-28T21:12:56Z", "mixed", "2026-11-28T21:12:56Z",
             "knowledge-link-disappears-on-squads", "The Knowledge link "
             "keeps its place on /squads."),
            ("2026-11-29T01:44:06Z", "worked", "2026-11-29T01:44:06Z",
             "insights-link-same-rule", "View links first (nav-room.js): "
             "Board, Roadmap, Squads, plugin links and Insights keep their "
             "place at every width.")]),
    "secret-masking-forms-keep-slipping": (
        "Secret masking: QA finds new forms that slip past it, pass after "
        "pass", [
            ("2026-11-27T06:05:12Z", "failed", "2026-11-27T06:57:38Z",
             "mask-agent-text-on-board", None),
            ("2026-11-27T07:56:32Z", "mixed", "2026-11-27T10:56:16Z",
             "mask-gaps-s11", None),
            ("2026-11-27T18:34:48Z", "mixed", "2026-11-27T19:07:32Z",
             "mask-gaps-s12", None),
            ("2026-11-27T20:20:39Z", "mixed", "2026-11-27T22:52:45Z",
             "mask-gaps-s13", None),
            ("2026-11-27T20:06:40Z", "mixed", "2026-11-27T22:52:45Z",
             "mask-gaps-s13", None),
            ("2026-11-28T04:23:31Z", "mixed", "2026-11-28T08:58:45Z",
             "mask-gaps-s14", "Close the 9 Sprint 14 bugs."),
            ("2026-11-28T20:43:24Z", "worked", "2026-11-28T20:43:24Z",
             "fix-s15-masking", "Round 7: mask by position. After a secret's"
             " name a value of 12+ chars is masked unless it reads as a "
             "word.")]),
    "secret-over-masking": (
        "Secret masking destroys ordinary values (over-masking)", [
            ("2026-11-27T06:05:12Z", "failed", "2026-11-27T06:57:38Z",
             "mask-agent-text-on-board", None),
            ("2026-11-27T07:56:32Z", "mixed", "2026-11-27T10:56:16Z",
             "mask-gaps-s11", None),
            ("2026-11-27T18:20:40Z", "mixed", "2026-11-27T19:07:32Z",
             "mask-gaps-s12", None),
            ("2026-11-27T20:06:40Z", "mixed", "2026-11-27T22:52:45Z",
             "mask-gaps-s13", None),
            ("2026-11-28T04:23:31Z", "worked", "2026-11-28T04:23:31Z",
             "mask-gaps-s14", "Keep cases for dates and short SHAs."),
            ("2026-11-28T20:43:24Z", "worked", "2026-11-28T20:43:24Z",
             "fix-s15-masking", "Mask by position keeps ordinary values."),
            ("2026-11-28T20:58:20Z", "worked", "2026-11-28T20:58:20Z",
             "leftovers-s15-fix-round", "pm notes names it made itself "
             "(usage_mask.own) and cli._fail keeps exactly those readable in"
             " a usage error.")]),
    "flaky-serve-tests-port-and-identity": (
        "pm serve tests flake under parallel load: port and process-"
        "identity races", [
            ("2026-11-26T21:01:37Z", "failed", "2026-11-28T01:11:43Z",
             "conflict-free-lists", None),
            ("2026-11-27T04:38:23Z", "worked", "2026-11-27T05:57:36Z",
             "flaky-tests-2", None),
            ("2026-11-27T05:08:45Z", "worked", "2026-11-27T08:40:49Z",
             "merge-shows-flaky", None),
            ("2026-11-27T07:34:37Z", "worked", "2026-11-27T15:02:20Z",
             "flaky-serve-stale-restart", None),
            ("2026-11-28T03:21:32Z", "worked", "2026-11-28T03:21:32Z",
             "leftovers-s15-c", "A free port per test."),
            ("2026-11-28T03:21:34Z", "worked", "2026-11-28T03:21:34Z",
             "leftovers-s15-c", "The server's identity file is written "
             "last."),
            ("2026-11-28T03:21:35Z", "worked", "2026-11-28T03:21:35Z",
             "leftovers-s15-c", "Wait for the server's identity, not its "
             "port."),
            ("2026-11-28T20:22:22Z", "worked", "2026-11-28T20:22:22Z",
             "fix-s15-test-infra", "Fixed three flakes at the cause: feed "
             "rows drawn before the Knowledge plugin page was added, a port "
             "reused too soon, a stale server.")]),
}
EXTRA_ENTRIES = [
    ("check-wall-time", "The merge check takes minutes and six run at once",
     "Evidence: check-faster-again profile (one full run at load 25-29: "
     "568 s wall, 879 CPU-s). Cost by kind: in-process argparse builds 26%,"
     " about 16,500 git subprocesses a quarter of CPU and most of the sys "
     "time, child start-up 85 CPU-s, one masking performance test 21 CPU-s."
     " Scheduling was not the problem."),
    ("nudge-must-be-tested-from-the-reader",
     "A nudge that exists but does not reach its reader",
     "Three times on 2026-11-28 a signal was produced and never read: "
     "requests_waiting buried in pm status output, an approved roadmap goal"
     " that pm request wait could not see, a needs_pm line hidden by a "
     "wrapper's one-line summary. Test delivery from the reader's side."),
]


def git(repo, *args, **kw):
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull,
               GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="seed",
               GIT_AUTHOR_EMAIL="seed@example.invalid",
               GIT_COMMITTER_NAME="seed",
               GIT_COMMITTER_EMAIL="seed@example.invalid",
               GIT_AUTHOR_DATE=kw.get("date", "2026-11-29T02:00:00Z"),
               GIT_COMMITTER_DATE=kw.get("date", "2026-11-29T02:00:00Z"))
    p = subprocess.run(["git", "-C", repo] + list(args), env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       check=not kw.get("ok_fail"))
    return p.stdout


# Copies of the FILES that changed since PINNED: a checkout without that
# commit (a fresh `git init` of an export, a shallow clone) would quote
# today's text at the mock's line numbers and refuse the mock's receipts.
PINNED_COPIES = os.path.join(HERE, "fixtures", "insights_check", "pinned")


def source(path):
    """A file as it is at PINNED (bytes): its copy in PINNED_COPIES, else
    from git, else the checkout's (unchanged since PINNED)."""
    copy = os.path.join(PINNED_COPIES, path + ".pinned")
    if os.path.exists(copy):
        with open(copy, "rb") as f:
            return f.read()
    p = subprocess.run(["git", "-C", ROOT, "show", "%s:%s" % (PINNED, path)],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode == 0:
        return p.stdout
    with open(os.path.join(ROOT, path), "rb") as f:
        return f.read()


def make_repo(tmp):
    """A git repository holding FILES; returns ``(path, commit)``."""
    repo = os.path.join(tmp, "repo")
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "maintenance.auto", "false")
    git(repo, "config", "gc.auto", "0")
    for p in FILES:
        dest = os.path.join(repo, p)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(source(p))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "seed")
    return repo, git(repo, "rev-parse", "HEAD").decode().strip()


def _tasks(conn):
    for name in SPRINTS:
        db.add_sprint(conn, PROJECT, name)
    for name, (done, reworked) in SPRINTS.items():
        n = name.split()[1]
        for i in range(done):
            slug = "s%s-task-%d" % (n, i + 1)
            db.add_task(conn, PROJECT, slug, "Task %d of %s" % (i + 1, name),
                        sprint=name)
            if i < reworked:
                runs.start_run(conn, PROJECT, slug)
                runs.finish_run(conn, PROJECT, slug, "failed",
                                archive=False)
                runs.start_run(conn, PROJECT, slug)
                runs.finish_run(conn, PROJECT, slug, "ok", archive=False)
            db.update_task(conn, PROJECT, slug, status="done")
    for slug in QA_BUGS_S9:
        db.add_task(conn, PROJECT, slug, slug.replace("-", " "),
                    sprint="Sprint 10", labels=["qa", "bug"])


def _kb(conn):
    path = os.path.join(ROOT, "docs", "kb", "seed", "servicepm.json")
    parsed = kb_import.parse(kb_import.load(path))
    planned = kb_import.plan(conn, PROJECT, parsed)
    kb_import.apply(conn, PROJECT, planned, "docs/kb/seed/servicepm.json",
                    {"writer": text_mask.USER, "author": "you",
                     "host": "import"})
    with open(path, encoding="utf-8") as f:
        seed = {e["slug"]: e for e in json.load(f)["entries"]}
    with conn:
        for slug, (title, trail) in TRAILS.items():
            eid = conn.execute("SELECT id FROM kb_entries WHERE project = ?"
                               " AND slug = ?", (PROJECT, slug)).fetchone()[0]
            conn.execute("UPDATE kb_entries SET title = ? WHERE id = ?",
                         (title, eid))
            by_date = {a["date"]: a for a in seed[slug]["attempts"]}
            conn.execute("DELETE FROM kb_outcomes WHERE attempt_id IN (SELECT"
                         " id FROM kb_attempts WHERE entry_id = ?)", (eid,))
            conn.execute("DELETE FROM kb_attempts WHERE entry_id = ?", (eid,))
            for seq, (at, status, out_at, task, change) in enumerate(
                    trail, 1):
                a = by_date.get(at, {})
                cur = conn.execute(
                    "INSERT INTO kb_attempts (entry_id, seq, change, "
                    "rationale, predicted, files, writer, author, host, task,"
                    " created) VALUES (?, ?, ?, ?, ?, '[]', 'user', 'you', "
                    "'import', ?, ?)",
                    (eid, seq, change or a.get("change") or "Attempt %d"
                     % seq, a.get("rationale", ""), a.get("predicted", ""),
                     task, at))
                observed = (a.get("outcome") or {}).get("observed", "")
                conn.execute(
                    "INSERT INTO kb_outcomes (attempt_id, status, observed, "
                    "writer, author, host, created) VALUES (?, ?, ?, 'user', "
                    "'you', 'import', ?)", (cur.lastrowid, status, observed,
                                            out_at))
    from pmtool import kb
    for slug, title, summary in EXTRA_ENTRIES:
        kb.add_entry(conn, PROJECT, slug, title, summary=summary,
                     writer=text_mask.USER)


def make_db(tmp):
    """The seeded database; returns an open connection."""
    conn = db.connect(os.path.join(tmp, "pm.db"))
    db.upsert_project(conn, PROJECT, goal="SkillPM")
    _tasks(conn)
    _kb(conn)
    return conn


def fixtures():
    """The five insights, adapted to the check (tests/fixtures/
    insights_check/mock_insights.json; docs/insights-check.md, section 7,
    says what changed from data.js and why)."""
    path = os.path.join(HERE, "fixtures", "insights_check",
                        "mock_insights.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def cleanup(path):
    shutil.rmtree(path, ignore_errors=True)
