# Insights store: the contract

Sprint 24, task `insights-store`, for roadmap goal 6. The store under the
second Insights design ([design/insights-2.md](design/insights-2.md),
approved by the user: "insights are good"): an AI analyst writes three to
five conclusions from the project's records, every figure bound to a
receipt, `pm` checks every figure before an insight is stored, and the
user acts on one or pushes back. The findings engine
([insights.md](insights.md), `pm insights` alone) is unchanged: it is the
lower half of the page and the analyst's most reliable evidence.

Code: `pmtool/insights_store.py` (storage, rights, reads),
`pmtool/insights_store_cmd.py` (`pm insights runs|show|history|add|say|
done|fail`, mounted by `pmtool/insights_cli.py`),
`pmtool/routes/insights_store.py` (read-only API),
`pmtool/static/insights-store-feed.js` (feed sentences). Tests:
`tests/test_insights_store.py`.

The six tasks that build on this code against this page:

| Task | Fills |
|---|---|
| `insights-check` | `pmtool/insights_check.py` with `check(conn, project, run, insight) -> [reason]` (section 10.1) |
| `insights-reactions` | the reaction commands and routes on `add_reaction`, the `analyst-corrections` page, filing with `--insight-run ID --insight KEY` (10.2) |
| `insights-analyst-run` | `pm insights write`, `POST /api/insights/<project>/run`, the launcher on `start_run` / `update_run` / `fail_run`, the prompt, the sprint-close start (10.3) |
| `insights-page-2` | the board page on `GET /api/insights/<project>/current` (10.4) |
| `insights-dialogue` | `POST /api/insights/<project>/<insight>/ask` (10.5) |
| `insights-uncapped` | `pm insights --all` (no store change) |

## 1. Decisions

Each open point of the design note, decided here, with its reason.

1. **A separate doc, not a section of `insights.md`.** The findings
   contract is already 285 lines about one engine; the store is a second
   contract with its own readers (four tasks in parallel). `insights.md`
   points here.
2. **The analyst's marker is `PM_INSIGHTS=<run id>`** (with `PM_AGENT`, as
   pm sets for every process it starts; `hosts.INSIGHTS_ENV`, role
   `analyst` in `hosts.detect`). It names the *run*, not the project (the
   roadmap's `PM_ROADMAP` names the project): a run writes only into
   itself, so a stale analyst from an earlier run can't add to the next
   one, and `pm insights add` needs no `--run`. A marker that is set but
   isn't a run id is still the analyst and may write nowhere.
3. **Outside `pm insights` the analyst only reads** (`pm_gate._analyst`,
   checked whether hosts are on or not, like the product owner run):
   `pm_gate.ANALYST_READS` is the owner's reads plus `pm insights`
   (findings), `pm stats` and `pm triage list`. It never files, changes or
   approves anything. `insights-analyst-run` may widen the list (for
   example `pm insights --all`, which is the same handler).
4. **A run is atomic.** Insights are stored as the analyst writes them,
   but the page shows the newest `done` run; a running run's insights show
   nowhere. A **failed run's insights are deleted** ("Nothing it wrote was
   kept", design note 8): keeping them invisible would make `history` and
   `dismissed_keys` count conclusions nobody saw. Their number is in the
   `failed` event (`discarded`).
5. **One running run per project.** `start_run` refuses a second one
   (`db.Conflict`, 409 on the board). A run that died without ending is
   the launcher's to settle (`fail_run`, 10.3).
6. **At most five insights per run** (`MAX_INSIGHTS`), ranks 1 to 5, one
   per rank and one per key. Zero is allowed: "The analyst found nothing
   worth a conclusion".
7. **The store checks shape; `verify` checks truth.** `clean_insight`
   checks types, sizes, receipt types, that a cited receipt exists, that
   the trend names a receipt and has one value per label. Whether a figure
   is in its receipt, every digit is cited, a quote is verbatim, a derive
   is right: that is `insights-check`, behind `verify` (10.1).
8. **Receipt types** are the check table's (design note 5.2) plus `qa`:
   `finding`, `stat`, `kb`, `qa`, `doc`, `code`, `task`. `qa` is a `doc`
   under `docs/qa/` shown as "QA report"; the mock's `sprints` is `stat`,
   its `repo` is `code`. `kind`, the word the page shows, is set by the
   store from the type, whatever was sent.
9. **Reactions are folded by the store**, in the read shape the page needs
   (section 3.3): `state`, `folded`, `acted` with each action's follow-up
   now. `undo` undoes a dismissal or a "wrong", never an action taken (a
   filed task stays filed).
10. **"Also on {date}" is `history`**: the earlier `done` runs with the
    same key, newest first, each with its state then. A run's date is its
    `ended` (when its insights became the ones shown). The CLI prints
    "Also on 28 Nov." (several: "Also on 26 Nov, 27 Nov and 28 Nov"); the
    page formats its own. "Getting worse since {date}" is not stored: the
    analyst says it in the prose, from the previous run's trend, which it
    reads (10.3).
11. **Run facts the launcher knows are columns** (`model`, `session`,
    `commit`, `cost_usd`, `turns`, `sources`), added now because a column
    later is a migration: `session` is what the dialogue resumes, `commit`
    is what `doc` and `code` receipts are checked at, `sources` the counts
    of the page sentence ("from 24 sprints, 7 QA reports, ..."), counted
    by pm, not written by the analyst.
12. **The reactor column is `author`** (`by` is an SQL keyword); the JSON
    says `by`. It allows `pm` in the schema for later, but only `you`
    reacts today (`ALLOWED`).
13. **The page's actions name their kind**: `file_task`, `convention`,
    `goal`, `setting` (labels "File a task", "Add as a convention", "Add a
    roadmap goal", "Change the setting"). "Ask about this" is on every
    insight, not an action.
14. **The API here is read-only.** Writes come with the tasks that own
    their logic: the run start (`insights-analyst-run`), reactions
    (`insights-reactions`, which also writes the knowledge base), the
    question (`insights-dialogue`).

## 2. Data model (migration v18)

Additive only and idempotent: three new tables, every one going with its
project (`ON DELETE CASCADE`), no existing table or row touched.

```
insight_runs (id, project, kind close|manual, sprint, state
              running|done|failed, reason, activity, sources JSON,
              model, session, commit_sha, cost_usd, turns, dropped,
              started_by you|pm, started, ended)
insights (id, run -> insight_runs, project, key, rank, headline, facts,
          why, change, trend JSON|NULL, actions JSON, receipts JSON,
          created; UNIQUE (run, key), UNIQUE (run, rank))
insight_reactions (id, insight -> insights, project, kind
                   acted|dismissed|wrong|undo, text, action, ref,
                   author you|pm, at)
```

Indexes: `insight_runs (project, state, id)`, `insights (project, key,
run)` (the history by key), `insight_reactions (insight, id)`. Registered
in `project_rename.TABLES` (`ref` kept: slugs survive a rename),
`secret_columns.COLUMNS` (with `trend`, `actions`, `receipts` as JSON) and
`text_mask.WRITERS`.

## 3. JSON shapes

### 3.1 A run (`pm insights runs --json`, `run` and `latest` below)

```json
{"id": 2, "project": "servicepm", "kind": "close", "sprint": "Sprint 24",
 "state": "done", "reason": null, "activity": "QA reports, 4 of 7",
 "sources": {"sprints": 24, "qa_reports": 7, "kb_entries": 36,
             "findings": 5},
 "model": "claude-opus-4-5", "session": "8c1f...", "commit": "d257492",
 "cost_usd": 1.42, "turns": 31, "dropped": 1, "insights": 5, "by": "pm",
 "started": "2026-11-29T02:11:40Z", "ended": "2026-11-29T02:15:02Z"}
```

`kind`: `close` (a sprint close started it; `sprint` is that sprint) or
`manual` (Look again, `pm insights write`; `sprint` optional). `reason`:
set when failed, plain words ("it reached its limit of 40 turns").
`activity`: what it reads now (`pm insights say`), for the band.
`dropped`: insights the check refused twice ("1 insight was dropped: its
figures could not be checked"). `insights`: how many it holds. `by`: who
started it.

### 3.2 An insight as the analyst sends it (`pm insights add --data`)

```json
{"key": "review-passes-what-qa-fails", "rank": 1,
 "headline": "Work passes review, then fails QA: the bugs sit outside the done definitions",
 "facts": "In Sprints 9 to 17 at most {{9%|a1}} of a sprint's tasks needed a second worker run ...",
 "why": "QA's reports give the reason ... {{“none breaks a delivered done definition”|a4}} ...",
 "change": "Have the merge check run the QA modules for the area a task touches ...",
 "trend": {"type": "rows", "caption": "Per 10 tasks delivered, by QA round, on one scale",
           "x": ["S9", "S10"], "receipt": "a2",
           "rows": [{"label": "Bugs QA filed", "tone": "strong", "values": [1.6, 1.7]},
                    {"label": "Sent back at review", "tone": "quiet", "values": [0.3, 0.9]}]},
 "actions": [{"kind": "file_task", "title": "Merge check runs the QA modules for the task's area",
              "priority": "P1", "labels": ["qa", "test"], "detail": "... Done when: ..."}],
 "receipts": [
   {"id": "a1", "type": "stat", "title": "Share of tasks that needed a second worker run",
    "where": "pm stats --sprint all", "quote": "Sprint 9: 3.2%. ...",
    "sprint": "Sprint 9", "measure": "rework_rate"},
   {"id": "a4", "type": "qa", "title": "QA, Sprint 13",
    "where": "docs/qa/sprint-13.md:250",
    "quote": "Bugs filed (none breaks a delivered done definition, so none P0)",
    "path": "docs/qa/sprint-13.md", "line": 250}]}
```

| Field | Rule |
|---|---|
| `key` | lowercase words joined by `-`, at most 60 characters; the conclusion's stable name across runs |
| `rank` | 1 to 5, or null/absent: the next free one |
| `headline` | one line, at most 160 characters |
| `facts` | required, at most 4,000 characters; `why`, `change` optional, same limit |
| prose | a figure is cited as `{{text\|receipt id}}` (`insights_store.citations(text)` parses it); a cited id must be a receipt of the insight |
| `receipts` | 1 to 30; `{id, type, title, where?, quote?, ...refs}`; `id` is 1 to 16 of `[A-Za-z0-9_-]`, unique; `quote` at most 1,000 |
| refs | optional at the store, typed when given; what `verify` resolves: `finding` (a finding id, `finding`), `stat` (`sprint`, `measure`), `kb` (`entry`, `attempt` number), `qa`/`doc`/`code` (`path`, `line` number), `task` (`task`). Other keys (`derive`, `values`, ...) are kept as sent, for the check |
| `trend` | null, or one of four forms (design note 6), each with `caption` and `receipt` (one of the insight's): `rows` `{x, rows: [{label, tone strong\|quiet, values}]}`, `stack` `{x, series: [...same]}`, `split` `{bars: [{label, parts: [[name, count]]}]}`, `bars` `{x, values, unit?, n?}`; every value list has one number per `x` label |
| `actions` | 0 to 4: `{kind: file_task\|convention\|goal\|setting, label?, title, detail?, priority? P0-P2, labels?, field?, value?}`; `label` defaults from the kind |

Each of `receipts`, `actions` and `trend` is at most 64 KB of JSON. Any
other field is refused.

### 3.3 An insight as stored and read (`pm insights show --json`)

The fields sent, plus the store's: `id`, `run`, `created`; each action's
`index` (0-based, what a reaction names) and default `label`; each
receipt's `kind`; and the folded reactions and history:

```json
{"id": 12, "run": 2, "key": "review-passes-what-qa-fails", "rank": 1,
 "headline": "...", "facts": "...", "why": "...", "change": "...",
 "trend": {...}, "receipts": [{"id": "a1", "type": "stat", "kind": "Sprint figures", ...}],
 "actions": [{"index": 0, "kind": "file_task", "label": "File a task", "title": "...",
              "detail": "...", "priority": "P1", "labels": ["qa", "test"]}],
 "provenance": [{"type": "stat", "kind": "Sprint figures", "n": 1},
                {"type": "qa", "kind": "QA report", "n": 4}],
 "created": "2026-11-29T02:13:10Z",
 "state": "open",
 "folded": null,
 "acted": [{"id": 3, "kind": "acted", "text": "", "action": 0,
            "ref": "merge-runs-area-qa", "by": "you", "at": "2026-11-29T08:00:00Z",
            "followup": {"kind": "task", "slug": "merge-runs-area-qa", "status": "backlog"}}],
 "reactions": [{"id": 3, "kind": "acted", "text": "", "action": 0,
                "ref": "merge-runs-area-qa", "by": "you", "at": "2026-11-29T08:00:00Z"}],
 "history": [{"run": 1, "insight": 4, "at": "2026-11-28T02:15:00Z", "rank": 2,
              "headline": "...", "state": "dismissed"}]}
```

- `provenance`: the receipts counted by type, in the order of
  `RECEIPT_TYPES`: the page's "Rests on sprint figures, 4 QA reports ...".
- `state`: `open`, `dismissed` or `wrong`. `folded`: the reaction that
  folded it (`{id, kind, text, at, by, ref}`; `text` is the user's reason
  or correction, `ref` for `wrong` the knowledge base entry it went to),
  null when open. Page: "You dismissed this on {date}" + `Your reason:
  "…"`, "You marked this wrong on {date}".
- `acted`: every action taken, oldest first; `followup` is what it made,
  read now: `{kind: "task", slug, status}` (`status` null: deleted since),
  `{kind: "kb", slug, exists}`, `{kind: "goal", id, state}` or `{kind:
  "setting", name}`. Page: "Filed as SLUG on {date}." + status badge.
- `reactions`: all of them, oldest first, as stored.
- `history`: the same key in earlier `done` runs, newest first (at most
  20), with the state each was left in. Empty: a new conclusion. The page's
  "Also on {date}" is `history[0].at`.

### 3.4 The page's payload (`pm insights show [RUN] --json`, `GET .../current`)

```json
{"project": "servicepm", "run": {...run 2...}, "latest": {...run 3, running...},
 "insights": [...ranked...],
 "counts": {"insights": 5, "open": 3, "dismissed": 1, "wrong": 1, "acted": 1}}
```

- `run`: the run shown, the newest `done` one (or `RUN`); null when none
  has finished. `latest`: the newest run in any state. The page's band:
  `latest.state == "running"` (and `latest.id != run.id`): "The analyst is
  reading the project: {activity}"; `failed`: the alert band with
  `latest.reason`. Re-render on a new `run.id`, `latest.id`, `latest.state`
  or any `reactions` length.
- `counts.acted` counts insights with at least one action taken.

### 3.5 History by key (`pm insights history KEY --json`)

```json
{"project": "servicepm", "key": "masking-by-form-never-converges",
 "insights": [{"run": 3, "insight": 14, "at": "2026-11-29T02:15:00Z", "rank": 3,
               "headline": "...", "state": "open"},
              {"run": 1, "insight": 3, "at": "2026-11-28T02:15:00Z", "rank": 2,
               "headline": "...", "state": "dismissed"}]}
```

### 3.6 A reaction (a row of `reactions`)

`{id, kind: acted|dismissed|wrong|undo, text, action (acted: the action's
index, else null), ref, by: "you", at}`. `ref`: for `acted`, what the
action made (a task slug, a knowledge base slug, a roadmap item id as
text, a setting name); for `wrong`, optionally the knowledge base entry
the correction went to; else null.

### 3.7 Dismissed keys, for the next run

`insights_store.dismissed_keys(conn, project)`: `[{key, state, text, at,
insight, run}]`, the keys whose newest insight (in a done run) is
dismissed or wrong, newest first. A key the analyst raised again in a
later run and the user left open is no longer in it.

## 4. States

```
run:      start_run -> running --finish_run--> done
                       running --fail_run----> failed (its insights deleted)
insight:  open --dismissed--> dismissed --undo--> open
          open --wrong------> wrong     --undo--> open
          open --acted------> open (acted += 1; repeatable per action and ref)
```

Refused: a second running run; writing (`add`, `say`, `done`, `fail`) to
a run that isn't running; a sixth insight, a key or rank twice; a reaction
to an insight of a run that isn't `done`; `dismissed`, `wrong` or `acted`
on a folded insight ("undo that first"); `undo` on an open one; `wrong`
without text; `acted` with an action index the insight doesn't have, a
task, entry or goal that doesn't exist, or the same action and ref twice.

## 5. Who may do what

From who the caller is (`insights_store.caller`), never from a flag:
`PM_INSIGHTS` set at all is the analyst; otherwise `hosts.detect`: the
user (no agent marker) is `you`, a host session holding the PM role (or
any host session with hosts off) is `pm`, anyone else is `agent`.

| Action (function) | you | the PM | the analyst run | other agents |
|---|---|---|---|---|
| read: show, runs, history (`show`, `current`, `history`, `list_runs`, `dismissed_keys`) | yes | yes | yes | yes |
| start a run (`start_run`) | yes | yes | no | no |
| record the launcher's facts (`update_run`) | yes | yes | no | no |
| say what it reads (`set_activity`, `pm insights say`) | no | no | its own run | no |
| add an insight (`add_insight`, `refuse_insight`, `pm insights add`) | no | no | its own run | no |
| finish (`finish_run`, `pm insights done`) | yes | yes | its own run | no |
| fail (`fail_run`, `pm insights fail`) | yes | yes | its own run | no |
| react (`add_reaction`) | yes | no | no | no |

The store functions take `by=` and check it against `ALLOWED` themselves
(`Refused`), and with `by="analyst"` that the marker names the run. Outside
`pm insights`, the analyst may run only `pm_gate.ANALYST_READS` (section
1, decision 3).

## 6. Commands

| Command | Who | Does |
|---|---|---|
| `pm insights runs [--limit N]` | all | the runs, newest first |
| `pm insights show [RUN]` | all | the newest done run's insights (or RUN's), with the band, reactions and "Also on" |
| `pm insights history KEY` | all | one conclusion across done runs |
| `pm insights add --data JSON\|--file F` | analyst | `clean_insight`, then `verify`; stored, or refused with the reasons (exit 2): "Fix it and send it once more; a second refusal drops it", then "It was refused twice, so it is dropped" |
| `pm insights say TEXT\|-` | analyst | the run's `activity` |
| `pm insights done [--run N]` | analyst, you, PM | the run is done |
| `pm insights fail REASON [--run N]` | analyst, you, PM | the run failed; nothing kept |

`pm insights` alone, with `--window`, is the findings, as before. Every
command takes `--json`. Text of `show`:

```
Insights for servicepm: 5 conclusions the analyst wrote on 29 Nov (run #2)

1. Work passes review, then fails QA ...  [review-passes-what-qa-fails, #12]
   Rests on sprint figures, 4 QA reports and 2 places in the code. Also on 28 Nov.
   In Sprints 9 to 17 at most 9% of a sprint's tasks ...
   Why. ...
   What to change. ...
   action 0, File a task: Merge check runs the QA modules ...
   filed as merge-runs-area-qa, backlog on 29 Nov
   receipt a1, Sprint figures: Share of tasks ... (pm stats --sprint all)
```

## 7. Board API (read-only)

| Route | Body |
|---|---|
| `GET /api/insights/<project>/current` | 3.4 |
| `GET /api/insights/<project>/runs?limit=` | `{project, runs}` (limit 1 to 200, default 20) |
| `GET /api/insights/<project>/runs/<run>` | 3.4 for that run |
| `GET /api/insights/<project>/history/<key>` | 3.5 |

Unknown project, run or insight: 404; a bad key or limit: 400.
`/api/insights/findings` keeps its path (its module registers first).

## 8. Events

| Kind | Data | Feed row |
|---|---|---|
| `insight_run` | `{action, run, kind, state, by, ...}`; `start` (+`sprint`), `activity` (+`activity`), `update` (+`fields`), `add` (+`insight, key, rank, headline`), `refused` (+`key, refusal, problems`), `dropped` (+`key`), `done` (+`insights, dropped`), `failed` (+`reason, discarded`) | `start`, `done`, `failed`, `dropped` only: "The analyst started reading the project (after sprint S closed)", "The analyst wrote 5 insights", "The analyst stopped before it finished: {reason}", "An insight was dropped: its figures could not be checked ({key})" |
| `insight_reaction` | `{reaction, insight, run, key, headline, kind, action, ref, by, preview}` | "You dismissed / marked as wrong / restored / acted on the insight “{headline}”: {ref or text}" |

Both are `board: false` (no task list changes).

## 9. Masking

The analyst's text is masked always (`text_mask.AGENT`): headline, facts,
why, change, activity, reason, and `receipts`, `actions`, `trend` value by
value, after the check ran on the unmasked text. The user's reaction text
is stored as typed (`writer`, as task text; a CLI that writes one warns).
Event data is masked always. `key`, `model`, `session`, `ref` are
identifiers: a secret in one is refused.

## 10. For the tasks that build on this

### 10.1 insights-check

Built: the rules are [insights-check.md](insights-check.md). Besides the
refs above, a receipt may carry `findings` (a list of finding ids),
`attempts` (a list of attempt numbers), `tasks`, `status` and `label`
(task receipts), `measure` with `values` or `sprint` and `value` (stat
receipts), `end` (a line range), `derive`, `uses` and `chart`; any other
field is refused by the check. `verify` imports the module with
`importlib.import_module`, so a test can replace it in `sys.modules`.

Add `pmtool/insights_check.py` with `check(conn, project, run, insight)
-> [reason]`; `insights_store.verify` imports it when it exists (no edit to
the store needed). `insight` is `clean_insight`'s output (receipts typed,
`kind` set, actions indexed), `run` the run dict (`commit`, `sources`).
`pm insights add` calls `verify`, then `refuse_insight` (which counts the
refusal and drops the second) or `add_insight`. Use
`insights_store.citations(text)` for the `{{text|id}}` spans. To use the
mock's five as fixtures, map its receipt types `sprints` to `stat` and
`repo` to `code`, and add the refs (`path`/`line`, `entry`/`attempt`).

### 10.2 insights-reactions

Build `pm insights react|dismiss|wrong|undo` (or one `react` with a kind)
and `POST /api/insights/<project>/<insight>/react` on
`add_reaction(conn, project, insight, kind, text, action, ref, by="you",
writer)`, in one `db.write_tx` with what each one writes elsewhere
(the `analyst-corrections` section for `wrong`, removed on its `undo`; the
task for `acted`). The fold, the follow-up and the events are done. Use
`dismissed_keys` for "re-raised without what changed".

### 10.3 insights-analyst-run

Start with `start_run(conn, project, kind, sprint, by, model, sources,
commit)` (it refuses a second running run), launch with `PM_AGENT=1
PM_INSIGHTS=<run id>`, record `update_run(..., session, cost_usd, turns)`
as the session reports them, and settle the end: the analyst calls `pm
insights done`; a session that exits without it, crashes or hits a cap
gets `fail_run(..., reason)`. The prompt's inputs: `dismissed_keys`, and
the previous run's insights from `show(conn, project)` (their trends, for
"getting worse").

### 10.4 insights-page-2

Poll `GET /api/insights/<project>/current` (3.4). Every string of section
8 of the design note maps to a field here; nothing needs a second
request.

### 10.5 insights-dialogue

Resume `run.session` with the insight (`get_insight`) and its receipts in
scope. Questions and answers need a place to live: a table
(`insight_messages`) in its own migration, or `insight_reactions` rows of a
new kind, which needs a migration too (the kinds are a `CHECK`). Not
decided here.

## 11. Not done here

- Reaction commands and routes, the knowledge base corrections, the run
  launcher, `pm insights write`, `POST .../run`, the page, the dialogue:
  the tasks above.
- "Getting worse since {date}": not a field (decision 10).
- A run's log path ("Open the log"): the launcher's state file names it.
