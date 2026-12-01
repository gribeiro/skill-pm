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
| `insights-reactions` | the reaction commands and routes on `add_reaction`, the `analyst-corrections` page, filing with `--insight-run ID --insight KEY` (10.2; built: section 12) |
| `insights-analyst-run` | `pm insights write`, `POST /api/insights/<project>/run`, the launcher on `start_run` / `update_run` / `fail_run`, the prompt, the sprint-close start (10.3) |
| `insights-page-2` | the board page on `GET /api/insights/<project>/current` (10.4) |
| `insights-dialogue` | `POST /api/insights/<project>/<insight>/ask` (10.5; built: section 14) |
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
    says `by`. Only `you` dismisses, marks wrong and undoes (`ALLOWED`
    `react`); `you` and `pm` record an action taken (`ALLOWED` `act`,
    insights-reactions: the PM files the tasks it agrees with at a
    sprint close).
13. **The page's actions name their kind**: `file_task`, `convention`,
    `goal`, `setting` (labels "File a task", "Add as a convention", "Add a
    roadmap goal", "Change the setting"). "Ask about this" is on every
    insight, not an action.
14. **The API here is read-only.** Writes come with the tasks that own
    their logic: the run start (`insights-analyst-run`), reactions
    (`insights-reactions`, which also writes the knowledge base: section
    12), the question (`insights-dialogue`).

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
| `changed` | optional, at most 1,000 characters, may cite receipts: what changed in the evidence since the user dismissed this key or marked it wrong. **Required to raise such a key again** (section 12.4); kept in the `add` event, read back as the insight's `changed` |

Each of `receipts`, `actions` and `trend` is at most 64 KB of JSON. Any
other field is refused.

### 3.3 An insight as stored and read (`pm insights show --json`)

The fields sent, plus the store's: `id`, `run`, `created`; each action's
`index` (0-based, what a reaction and the board's routes name; `pm
insights show` and `pm insights act` count from 1, N = index + 1) and
default `label`; each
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
  "…"` (or "No reason given."), "You marked this wrong on {date}".
- `acted`: every action taken, oldest first; `followup` is what it made,
  read now: `{kind: "task", slug, status}` (`status` null: deleted since),
  `{kind: "kb", slug, exists}`, `{kind: "goal", id, state}` or `{kind:
  "setting", name}`. Page: "Filed as SLUG on {date}." + status badge.
- `reactions`: all of them, oldest first, as stored.
- `history`: the same key in earlier `done` runs, newest first (at most
  20), with the state each was left in. Empty: a new conclusion. The page's
  "Also on {date}" is `history[0].at`.
- `changed`: null, or `{text, after: {insight, run, state, at} | null}`
  when the analyst raised a dismissed or wrong key again (section 12.4):
  `text` is what it says changed (cited like the prose), `after` the
  earlier insight and the reaction it overrides.
- A `setting` follow-up names a project setting (`db.PROJECT_FIELDS`):
  then it also has `value` (now) and, when the action suggested one,
  `suggested` and `set` (whether it is set as suggested now).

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
0-based index, or null for a task filed from the insight that is none of
its actions; else null), ref, by: "you", at}`. `ref`: for `acted`, what the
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
`hosts.detect`: the user (no agent marker) is `you`, a host session
holding the PM role (or any host session with hosts off) is `pm`, anyone
else is `agent`. `PM_INSIGHTS` only ever narrows: it makes the analyst of
a process pm started for it (role `analyst`) or of your own terminal (no
agent marker, no `PM_ROADMAP`); the PM, a worker, the assistant, the
product owner run or a sub-agent that sets it is `agent`.

| Action (function) | you | the PM | the analyst run | other agents |
|---|---|---|---|---|
| read: show, runs, history (`show`, `current`, `history`, `list_runs`, `dismissed_keys`) | yes | yes | yes | yes |
| start a run (`start_run`) | yes | yes | no | no |
| record the launcher's facts (`update_run`) | yes | yes | no | no |
| say what it reads (`set_activity`, `pm insights say`) | no | no | its own run | no |
| add an insight (`add_insight`, `refuse_insight`, `pm insights add`) | no | no | its own run | no |
| finish (`finish_run`, `pm insights done`) | yes | yes | its own run | no |
| fail (`fail_run`, `pm insights fail`) | yes | yes | its own run | no |
| dismiss, mark wrong, undo (`add_reaction` dismissed/wrong/undo, `insights_reactions.react`) | yes | no | no | no |
| record an action taken (`add_reaction` acted, `insights_reactions.act`, `pm task add --insight-run`) | yes | yes (not a roadmap goal: the roadmap's rule) | no | no |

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

The reaction commands (`dismiss`, `wrong`, `undo`, `act`, `memory`) are
in section 12.3.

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

Unknown project, run or insight: 404; a bad key or limit: 400. The
reaction writes are in section 12.5.
`/api/insights/findings` keeps its path (its module registers first).

## 8. Events

| Kind | Data | Feed row |
|---|---|---|
| `insight_run` | `{action, run, kind, state, by, ...}`; `start` (+`sprint`), `activity` (+`activity`), `update` (+`fields`), `add` (+`insight, key, rank, headline`), `refused` (+`key, refusal, problems`), `dropped` (+`key`), `done` (+`insights, dropped`), `failed` (+`reason, discarded`) | `start`, `done`, `failed`, `dropped` only: "The analyst started reading the project (after sprint S closed)", "The analyst wrote 5 insights", "The analyst stopped before it finished: {reason}", "An insight was dropped: its figures could not be checked ({key})" |
| `insight_reaction` | `{reaction, insight, run, key, headline, kind, action, ref, by, made, preview}` (`made`: the action's kind, for `acted`) | "You filed SLUG from the insight “{headline}”" (the PM: "The PM filed ..."), "You added the convention SLUG from ...", "You proposed roadmap goal #N from ...", "You went to the setting NAME from ...", "You dismissed the insight “…”: {reason}", "You marked the insight “…” wrong: {reason}", "You brought back the insight “…”" |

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

### 10.2 insights-reactions (built: section 12)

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

Built: section 14 (a table, `insight_questions`, migration v19).

## 11. Not done here

- The run launcher, `pm insights write`, `POST .../run`, the page, the
  dialogue: the tasks above. (The reactions are section 12, the run 13,
  the dialogue 14.)
- "Getting worse since {date}": not a field (decision 10).
- A run's log path ("Open the log"): the launcher's state file names it.

## 12. Reactions (insights-reactions)

Code: `pmtool/insights_reactions.py` (act, react, the corrections page,
what the next run is given), `pmtool/insights_reactions_cmd.py` (`pm
insights dismiss|wrong|undo|act|memory`, mounted by
`insights_store_cmd.add_to`), `pmtool/routes/insights_reactions.py` (the
board's writes), `pm task add --insight-run RUN --insight KEY`
(`pmtool/cli.py`). Tests: `tests/test_insights_reactions.py`. No
migration: the reactions table and its kinds are v18's.

### 12.1 What each reaction does

| Reaction | Writes, in one transaction | Leaves in the read shape (3.3) |
|---|---|---|
| act `file_task` | a backlog task (`db.add_task`; its `task_add` event carries `insight_run`, `insight_key`, `insight_id` beside its `source`, which is `local-board` from the board), an `acted` reaction with `ref` = the slug | `acted[]` `{by, ref, action, at, followup: {kind: task, slug, status}}`; `status` read now, null once the task is deleted |
| act `convention` | a knowledge base page (kind `page`, tags `convention`, `insights`; briefs include it as a project-wide page), by you (or the PM); its `kb_add` event names the insight | `followup: {kind: kb, slug, exists}` |
| act `goal` | a proposed roadmap goal by you (`roadmap.add_item`; the PM may not propose goals: refused) | `followup: {kind: goal, id, state}` |
| act `setting` | only the reaction, `ref` = the setting's name: pm doesn't change settings from here, the page links to Settings | `followup: {kind: setting, name, value?, suggested?, set?}` (`value`: now, for a project setting) |
| act with `ref` | links what exists (a task, entry, goal or setting) | as above |
| dismiss | a `dismissed` reaction with your reason (optional) | `state: dismissed`, `folded: {kind, text, at, by}`; the key is in `dismissed_keys` |
| wrong | your reason appended to the knowledge base page `analyst-corrections` (created on first use, by you; restored if you had removed it), a `wrong` reaction with `ref: analyst-corrections` | `state: wrong`, `folded: {kind, text, ref: "analyst-corrections", at, by}` |
| undo | an `undo` reaction; for a "wrong", its section is removed from `analyst-corrections` | `state: open`, `folded: null`; `acted` unchanged (what was done stays) |

Refused: a reason missing for wrong ("say what is wrong with it ..."); acting on, dismissing or marking
wrong a folded insight ("undo that first"); undo of an open one; the same
action and ref twice; an insight of a run that isn't done; and every
refusal of section 4.

### 12.2 Who

| | you | the PM | the analyst run | other agents |
|---|---|---|---|---|
| dismiss, wrong, undo | yes | no | no (pm_gate) | no |
| act: file a task, add a convention, record a setting, link with `--ref` | yes | yes: shown as "The PM filed SLUG from this" | no (pm_gate) | no |
| act: propose a roadmap goal | yes | no (the roadmap's rule: the PM plans approved goals, it doesn't propose them) | no | no |
| `pm insights memory` | yes | yes | (it gets it in its prompt) | yes |

A refusal is a plain sentence, as for approving a roadmap goal:
"`pm insights dismiss|wrong|undo` is for you, and this is the PM: only
the user reacts to an insight: on the board's Insights page, or with pm
insights dismiss|wrong|undo in a terminal" (exit 2; 403 on the board,
which always writes as you).

### 12.3 Commands

| Command | Example |
|---|---|
| `pm insights act INSIGHT [N] [--ref REF] [--slug S] [--title T] [--detail TEXT\|-] [--priority P] [--sprint NAME] [--label L] [--dry-run]` | `pm insights act review-passes-what-qa-fails 1 --slug merge-runs-area-qa` → `Filed as merge-runs-area-qa, backlog on 29 Nov`. N counts from 1, as `pm insights show` lists the actions (`action 1, File a task: ...`); out of range: `insight #2 has 1 action(s): N must be 1`. `--dry-run --json` gives the draft with `action` (the 0-based index) and `number` (N) |
| `pm task add SLUG TITLE --insight-run RUN --insight KEY` | `pm task add reader-side-tests "Reader-side tests" --insight-run 2 --insight pm-signals-unread` (the PM's sprint-close path; the first `file_task` action not taken yet; an insight that offers no task, only "Add as a convention" say, still takes it, recorded with `action` null: "The PM filed SLUG from this") |
| `pm insights dismiss INSIGHT [REASON\|-]` | `pm insights dismiss merge-conflicts-flat "Not now: the fragments land next sprint"` |
| `pm insights wrong INSIGHT REASON\|-` | `pm insights wrong pm-signals-unread "The waits are fixed since Sprint 22."` |
| `pm insights undo INSIGHT` | `pm insights undo '#14'` → `insight #14 (pm-signals-unread) shows again` / `Its correction was removed from analyst-corrections.` / `Undo doesn't undo what was done from it: filed as ...` |
| `pm insights memory` | prints what the next run is given (12.4) |

`INSIGHT` is `#12`, `12` or a key (the newest finished run's insight
with it). `N` defaults to the first action not taken yet. Every command
takes `--json` (the route's body).

### 12.4 What every later run is given, and the dismissed-key rule

`insights_reactions.memory(conn, project)` is `{corrections: {slug, body,
updated} | null, dismissed: dismissed_keys(...)}`;
`insights_reactions.memory_text(conn, project)` is the same as the text
the analyst's prompt carries inside its reference-data fence
(insights-analyst-run puts it there):

```
Corrections (knowledge base page analyst-corrections):

<the page's body, as stored>

Conclusions the user dismissed or marked wrong, newest first. Do not raise one of these keys again unless its evidence changed; to raise it, send "changed": what changed in its evidence since that date.

- merge-conflicts-flat: dismissed on 2026-11-29 ("Not now: the fragments land next sprint")
- pm-signals-unread: marked wrong on 2026-11-29 ("The waits are fixed since Sprint 22.")
```

**The rule lives in the store's add path**: `insights_store.raised_again
(conn, project, insight) -> [reason]`, called first by
`insights_store.verify` (so `pm insights add` refuses it like a check
failure: once returned to the analyst to fix, dropped the second time)
and again by `add_insight` (so no other path stores it). A key in
`dismissed_keys` is refused unless the insight has a non-empty `changed`:
"the user dismissed the conclusion merge-conflicts-flat on 2026-11-29
("Not now"): raise it again only with "changed", what changed in its
evidence since then". `insights_check.check` doesn't need to know it.

### 12.5 Board API

| Route | Body | Returns |
|---|---|---|
| `POST /api/insights/<project>/<insight>/react` | `{kind: dismissed\|wrong\|undo, text}` | `{insight, corrections: {slug, added} \| {slug, removed} \| null, kept: [acted, ...]}` |
| `GET /api/insights/<project>/<insight>/actions/<n>` | | the dialog's draft: `{insight, action, kind, label, fields}`; `<n>` is the action's 0-based `index` (the page sends it), not the CLI's N |
| `POST /api/insights/<project>/<insight>/actions/<n>` | the dialog's fields (any left out keep the draft's), or `{ref}` | 201 + `{insight, made}` (`made`: the follow-up) |

`fields` by kind: `file_task` `{slug, title, detail, priority, labels,
sprint}` (slug: a free one from the title; detail: "What to change. ..."
from the insight, then the action's detail, then "From the insight “…”
on the Insights page (key K, run #R, insight #I)."; sprint: the active
one); `convention` `{slug (conv-...), title, summary, body, tags}`;
`goal` `{title, goal, rationale}`; `setting` `{field, value, href:
"/settings"}`. The page opens the board's own dialog with them and posts
them when you confirm; nothing is saved before. Example:

```
POST /api/insights/servicepm/12/actions/0  {"title": "Merge check runs the QA modules", "priority": "P1"}
201 {"insight": {...acted: [{"by": "you", "ref": "merge-check-runs-the-qa-modules", ...}]},
     "made": {"kind": "task", "slug": "merge-check-runs-the-qa-modules", "status": "backlog"}}
POST /api/insights/servicepm/14/react  {"kind": "wrong", "text": "The waits are fixed since Sprint 22."}
200 {"insight": {"state": "wrong", ...}, "corrections": {"slug": "analyst-corrections", "added": true}, "kept": []}
```

Errors: 400 (a missing reason has `field: "text"`; a folded insight;
unknown fields), 403 (refused), 404 (unknown project, insight, action,
or a `ref` that doesn't exist), 409 (a race).

### 12.6 The page's words for each state (design note 8)

| State (read shape) | Copy |
|---|---|
| `acted[]` task, `by: you` | `Filed as SLUG on {date}.` + `followup.status` badge |
| `acted[]` task, `by: pm` | `The PM filed SLUG from this on {date}.` + badge |
| `acted[]` kb | `Added as the convention SLUG on {date}; briefs include it from now on.` (`exists: false`: removed since) |
| `acted[]` goal | `Proposed as roadmap goal #N on {date}.` + `followup.state` |
| `acted[]` setting | `You went to the setting NAME on {date}.` (+ `Now {value}` when known) |
| `state: dismissed` | `You dismissed this on {date}` + `Your reason: "{folded.text}"`, or `No reason given.` |
| `state: wrong` | `You marked this wrong on {date}` + `Saved as a correction in the knowledge base (analyst-corrections): "{folded.text}"` |
| after undo, `acted` not empty | `Undo brings it back; what you did from it stays (SLUG stays filed).` |
| `changed` set | `Raised again after you dismissed it (or marked it wrong) on {after.at}: {changed.text}` |

### 12.7 The `analyst-corrections` page

Kind `page`, title "Analyst corrections", tags `insights`, written by you
(provenance: author `you`, host `terminal` or `board`). Its body, which
the analyst reads verbatim:

```
# Analyst corrections

What the user marked wrong on the Insights page, in the user's own words. The Insights analyst is given this page on every run: do not repeat a claim corrected here, and do not raise its key again unless its evidence changed (then say what changed). One section per correction, oldest first. pm writes this page when the user marks an insight wrong, and removes the section when the user undoes it.

## 2026-11-29: “Signals meant for the PM keep being written where the PM does not read”

Key `pm-signals-unread`, insight #14 of run #2. Marked wrong by the user on 2026-11-29 at 08:00 UTC. What is wrong with it, in the user's words:

> The waits are fixed since Sprint 22.
```

Each line of the reason is quoted (`> `), so nothing in it reads as a
heading or as a section's key line; the headline is the analyst's
(masked) text without its citation marks. Undo removes the section whose
key line names that insight and run; a section you edited away is simply
not found (`corrections.removed: false`). You may edit the page like any
other; at 48,000 characters it is full and marking wrong asks you to
shorten it first.

## 13. The analyst run (insights-analyst-run)

Code: `pmtool/insights_run.py` (start, settle, the prompt's data),
`pmtool/insights_run_cli.py` (`pm insights write`, and the additions to
`pm sprint close` and `pm project show`), `pmtool/routes/insights_run.py`,
the prompt `pmtool/templates/insights_analyst_prompt.md` with its one
checked example `pmtool/templates/insights_analyst_example.json`. Tests:
`tests/test_insights_run.py` with the fake analyst `tests/fake_analyst.py`
(it never calls a model). No migration.

### 13.1 Starting a run

| Start | Who | Kind | Answer |
|---|---|---|---|
| `pm insights write [--wait S] [--sprint NAME]` | you, the PM | `manual` | the run (3.1) and its log path |
| `POST /api/insights/<project>/run` `{}` (optional `{sprint}`) | the board (as you): Write insights now, Look again, Try again | `manual` | **202** `{run, launch}`; **409** while a run is running (or another pm is starting one: the launch claim, kind `insights`); **400** when the assistant is off (`error`: "The analyst uses the assistant, which is turned off for this project (assistant.enabled in Settings > Assistant)."); 404 unknown project; 400 unknown field |
| `pm sprint close` when `insights.auto` is on (default on) | the PM, you | `close` (`sprint` = the closed sprint) | a line in the close output, `retro.insights` in its JSON (13.5) |
| `GET /api/insights/<project>/run` | anyone | | `{latest, launch}` after settling |

`launch` is `{session, log, max_turns, budget_usd, model}` (or null): the
transcript ("Open the log") is `launch.log`, a stream-json file in
`<state>/insights/`. The run itself is the store's run (3.1); the page
reads it from `GET .../current` (`latest`), which settles first (13.3).
Try again is a new start: a failed run kept nothing, so a retry is a new
run in a new session.

Settings (project prefs, no migration; `pm prefs set KEY VALUE`):
`insights.auto` (true/false, default true: a sprint close starts a run),
`insights.max_turns` (default 40), `insights.budget_usd` (default 2,
passed as `--max-budget-usd`); the model and the on/off switch are the
assistant's (`assistant.model`, `assistant.enabled`). `pm project show`
prints `insights: written at each sprint close (insights.auto on); at
most 40 turns and $2 a run` and its JSON has `insights: {auto,
max_turns, budget_usd}`. `PM_INSIGHTS_AUTO=0` turns the sprint-close
start off for a process (tests/__init__.py sets it for every test).

What a start does, in order: settle the project's runs (13.3); take the
launch claim; collect the reference data; **`start_run`** (the run is
`running` from here: this row is the pending record a reader settles if
the start dies); render the prompt; spawn `claude -p` under the wrapper
(`pmtool/worker_wrap.py`, exit record) in the project's main checkout,
with `PM_AGENT=1 PM_INSIGHTS=<run id>` and no other run's marker; record
the pid in the state file and the session with `update_run`. `run.commit`
is always the checkout's `HEAD` at the start: the commit the analyst
reads and the check reads files at.

The session: `assistant.build_argv` (the assistant's model, `--max-turns`
from `insights.max_turns`, `--max-budget-usd` from `insights.budget_usd`,
`--permission-mode dontAsk`, `--strict-mcp-config`, `--tools
Bash,Read,Glob,Grep`), name `insights-<project>`, and `--allowedTools`
only `Bash(pm -p <project> <read> *)` for the reads below plus `Read`,
`Glob`, `Grep`. pm_gate checks every `pm` command again
(`ANALYST_READS` and `pm insights runs|show|history|add|say|done|fail`);
`pm insights write`, `dismiss`, `wrong`, `undo`, `act`, `pm task add`,
`pm kb add`, `pm roadmap approve`, `pm prefs set` and every other write
are refused (exit 2).

### 13.2 States and the page's band

A run is the store's (3.1, 4): `running` -> `done` | `failed`.

| `latest` | The page shows |
|---|---|
| `state: running`, `activity: null` | the analyst is starting (it has not said anything yet) |
| `state: running`, `activity` set | "The analyst is reading the project: {activity}. ..." |
| `state: done` | its insights (`run`); `insights: 0` and `dropped: 0`: "The analyst found nothing worth a conclusion" |
| `state: failed`, `reason` | "The analyst stopped before it finished: {reason}. Nothing it wrote was kept." with Open the log and Try again; the previous run's insights stay |

The **activity** strings the analyst is told to say, in this order
(`pm insights say`): `Reading the findings`, `Reading the sprint figures`,
`Reading the knowledge base`, `Reading QA reports, 2 of 7` (its numbers
vary), `Reading the code`, `Checking insight 2` (before each add),
`Finishing`. They are the analyst's words, so treat them as text (at most
200 characters); the list is `insights_run.ACTIVITIES`.

### 13.3 How a run ends, and its reasons

The analyst ends its run with `pm insights done` (or `fail REASON`).
Anything else is settled by the **next reader** (`insights_run.reconcile`,
called by `pm insights show|runs|write`, every `GET
/api/insights/<project>/...` route, and every start), once, under the
state file's lock: the run is failed with one of these reasons (the
`reason` field; plain words that follow "The analyst stopped before it
finished: "):

| Case | `reason` |
|---|---|
| no `claude` on PATH | `it runs through Claude Code's claude command for now, and claude wasn't found on the board server's PATH (install Claude Code or set PM_CLAUDE_BIN)` |
| the spawn raised | `it could not be started: {error}` |
| started, but no process recorded 60 s later (the starting pm died) | `it was started but its process never ran (the pm that started it stopped first)` |
| the process exited before its first event (start-up death) | `it stopped as it started, before reading anything: exit status 1: {its last stderr line}` |
| the process crashed after starting | `it stopped with an error: exit status 3: {its last stderr line}` |
| the turn cap | `it reached its limit of 40 turns` |
| the cost cap (also before its first turn) | `it reached its budget of $2` |
| it ended normally without `done` or `fail` | `the analyst stopped before it finished: it ended without pm insights done` |
| the process vanished with no exit record (killed, a restart) | `its process ended without finishing (it may have been stopped, or the computer restarted)` |
| `done` with every insight dropped by the check | `every insight it wrote was dropped: their figures could not be checked (3 dropped)` (`pm insights done` fails the run instead: the previous insights stay) |

The texts are `insights_run.REASONS`. A failed run's insights are deleted
(4). After the process ends, the reader also records the session's
`cost_usd` and `turns` on the run (`update_run`).

An insight refused twice is dropped for the run: sending its key a third
time is refused without a check ("was dropped earlier in this run").

### 13.4 The prompt

`pmtool/templates/insights_analyst_prompt.md`: what an insight is (and is
not), three true conclusions over five thin ones and none over padding,
where patterns hide, the corrections and dismissed keys first, the
previous run (say what changed; keep the key), the rights and caps, the
activity words, the shape, the receipt types, the check's ten common
refusals and what words are free, the refusal line and what to do on one
(fix every problem named, send once more, a second refusal drops it),
one complete checked example (the fixture `pm-signals-unread`), how to
send JSON in one line, and the steps. Its reference data, in one fence
longer than any run of backticks inside it (nothing inside can close it;
placeholders inside it are never filled), first what the user told the analyst (`insights_reactions.memory_text()`: the corrections page and dismissed keys) and the previous run's insights, then the sprints, `pm stats` for
every sprint and all, the findings uncapped (`pm insights --all`), the
knowledge base (every entry, attempt and outcome with times, and whether
each outcome was written in the same minute as its attempt), the QA
reports at the run's commit. Over 400,000 characters the knowledge
base's texts are cut shorter, then the rest (the prompt is one argument).
`insights_run.reference_data()` also gives the run's `sources`.

### 13.5 `pm sprint close`

After the close (and its QA plan and update), when `insights.auto` is on,
the assistant is on and the caller is you or the PM: a `close` run
starts, and the output says `  insights: the analyst is writing insights
about the project (run #N); they replace the Insights page's when it
finishes (pm insights show)`. A start that fails is a warning line, never
a failed close: `warning: insights were not started: {why} (pm insights
write starts them)` (a 409, a refusal), or `warning: insights were not
written: the analyst stopped before it finished: {reason} (pm insights
write tries again)` (it failed at once). JSON: `retro.insights` is
`{run}`, `{error}` or `{off}`.

## 14. Questions about an insight (insights-dialogue)

Code: `pmtool/insights_ask.py` (the store: questions, the answer's check,
the read shape), `pmtool/insights_ask_run.py` (the session that answers,
which session, settling), `pmtool/insights_ask_cmd.py` (`pm insights
ask|answer`, mounted by `insights_store_cmd.add_to`),
`pmtool/routes/insights_ask.py`, the prompt
`pmtool/templates/insights_ask_prompt.md`, the page
`pmtool/static/insights-ask.js` and `css/546-insights-ask.css`, the feed
`pmtool/static/insights-ask-feed.js`. Tests: `tests/test_insights_ask.py`
(with the fake analyst), `tests/test_insights_ask_page.py` (Chrome).

### 14.1 Decisions

1. **A table, not events** (migration v19, `insight_questions`, additive
   and idempotent). A question has a state (running, answered, failed), a
   cap counted per insight, a running one to find on every read, a
   session to resume and a cost: as rows these are one indexed query each;
   from events every read would fold the whole `insight_question` history.
   The events stay the feed and the audit trail. Registered in
   `project_rename.TABLES`, `secret_columns.COLUMNS` and
   `text_mask.WRITERS`. **Back up the real database before merging**:
   `pm` migrates it on first use.
2. **The thread stays with the insight it was asked about; a later run's
   insight with the same key shows it as history, and starts its own.**
   An answer's figures were checked against that insight's receipts at
   that time; a later run rewrote the conclusion from newer records, so
   the old answer may no longer hold for the new text, and carrying it
   over as live would show an unchecked answer under a checked insight.
   But the questions are what the user doubted, so they are not lost: the
   later insight's read shape has `earlier` (the same key's questions,
   newest first, answers as plain text), the page shows them folded as
   "Asked about this conclusion before (N)", and the next run's prompt
   lists the previous insights' questions and answers. The five questions
   are per insight, so a new run's insight starts with five.
3. **One question at a time per insight: a second is refused** (409, "The
   analyst is still answering your last question about this insight; ask
   the next one when its answer shows."), not queued. A follow-up usually
   depends on the answer, and a queued one would be answered before the
   user read the first. Questions about different insights run side by
   side (each has its own session: one never resumes a session another
   running question uses), and so do a question and an analyst run (the
   question is about a finished run's insight; if the new run finishes,
   the answer stays with its insight and shows under the new one's
   `earlier`).
4. **Five per insight** (`MAX_QUESTIONS`). A question that failed before
   the analyst read anything (claude missing, a start error, a start-up
   death, never ran: `spent` 0) doesn't count; one that was answered,
   refused or died later does, because it cost a session. The sixth:
   400 "You have asked the 5 questions an insight allows. To dig further,
   file a task from it or ask the PM." (`insights_ask.CAP`, field `text`;
   exit 2 in the CLI); the page shows that sentence in place of the field.
5. **Which session answers** (`insights_ask_run.plan`): the thread's last
   session, resumed (it holds this insight and its thread, and it is
   small); else the run's own session, resumed, only while it is warm
   (the run, or the last question that used it, ended under `WARM_S` = 5
   minutes ago); else a new session given, in one fence nothing inside can
   close, the insight (headline, facts, why, change, trend), its receipts,
   the thread so far, the earlier questions on its key, the corrections
   page and dismissed keys (`insights_reactions.memory_text`) and the
   question. A session is resumable only when its log shows it started
   and its working directory exists; a resume that dies before its first
   event (the session is gone) starts once more as a new session.
   *Why not always resume the run:* a run's transcript is long (it read
   400,000 characters of reference data, then the QA reports and code).
   Resumed after the prompt cache has expired, its whole history is
   written to the cache again: at Opus 5.5's prices ($4 per million input
   tokens, cache writes at 1.25 times that) a 150,000-token transcript
   costs about $0.75 before the first word, half the first real run's
   $1.77. While warm, the same history is a cache read ($0.20 per million
   tokens: about $0.03), the cheapest way to answer.
6. **Caps: 12 turns and $0.50** (`insights.ask_max_turns`,
   `insights.ask_budget_usd`, project prefs like the run's). A new
   session's prompt is the insight, its receipts and the thread: about
   10,000 to 20,000 tokens. Answering takes a few turns (read the
   receipts' files, perhaps a `pm kb show`, send, perhaps send once more
   after a refusal): about $0.10 to $0.30 at Opus 5.5's prices, $0.05 to
   $0.15 resumed warm. $0.50 leaves room for a refusal and a few reads and
   stops a question from costing a third of a run; 12 turns is the same
   margin (a run gets 40). These are estimates from prices and the run's
   size; the first real questions' `cost_usd` and `turns` (stored on each
   question) will say whether to lower them.
7. **Only the user asks; the PM reads.** `pm insights ask` and the route
   are the user's (`insights_ask.ALLOWED`); the PM, workers, leads and the
   analyst are refused with a plain sentence. `pm insights answer` is the
   analyst's, and only the session pm started for that question
   (`PM_INSIGHTS_QUESTION` names it, `PM_INSIGHTS` its insight's run); its
   other rights are the run's (pm_gate: `ANALYST_READS`, now with
   `insights_ask_cmd.cmd_answer`). It can't add insights (the run is
   done), react, ask, file or change anything.
8. **"This is wrong" from the thread** is one click, prefilled with the
   user's own question: "Mark it wrong, from my question" (under the last
   answer or failure) opens the insight's This is wrong form with the
   last question as the reason, editable, nothing saved until Mark as
   wrong. The question is usually the doubt itself, in the user's words,
   which is what the corrections page keeps; the analyst's answer is not
   copied into it (the page is the user's words only).

### 14.2 The read shape (added to every insight of 3.3)

```json
{"thread": [{"id": 7, "text": "Which wait matters most?", "by": "you",
             "asked": "2026-11-29T08:02:00Z", "state": "answered",
             "answer": {"text": "Mostly the {{median of 17 minutes|e3}} ...",
                        "receipts": [{"id": "n1", "type": "doc", "kind": "Doc", ...}],
                        "at": "2026-11-29T08:03:10Z"},
             "failure": null, "cost_usd": 0.12, "turns": 4}],
 "ask": {"max": 5, "used": 1, "left": 4, "running": null},
 "earlier": [{"question": 3, "insight": 9, "run": 1, "asked": "...",
              "text": "...", "state": "answered", "answer": "plain text"}]}
```

- `state`: `running`, `answered` or `failed`. `answer.receipts` are only
  the new receipts the answer brought; its text may also cite the
  insight's receipts by their ids (the page opens those in the insight's
  evidence).
- `failure`: `{kind: "stopped", reason, problems: []}` ("The analyst
  stopped before it answered: {reason}.") or `{kind: "refused", reason:
  insights_ask.REFUSED, problems: [the check's last reasons]}`.
- `ask.running`: the id of the question being answered, or null.
- The page re-renders an insight when any of this changes (its card's
  signature is the whole insight), and while a question runs it reads
  `GET .../current` every 4 seconds, which settles a dead session.

### 14.3 The answer and its check

`pm insights answer --data '{"text": "...", "receipts": [...]}'`:
`text` 1 to 2,000 characters; `receipts` 0 to 10 new ones in the shape of
3.2, with ids the insight doesn't use. Every cited id must be the
insight's or a new one. Then `insights_ask.verify` runs
`insights_check.check` on an insight-shaped view of the answer
(`checked_shape`): the answer as `facts`, the insight's receipts it cites
(and those they refer to through `uses`, `@id` in a derive or a chart),
with only the derives of figures it cites, its new receipts, and the
insight's chart only when the answer claims a change over time. Files are
read at the commit the checkout's HEAD was at when the question was asked
(`commit` on the question), so a reused receipt whose file changed since
the run must be given again as a new receipt. A refusal goes back to the
analyst with every problem ("the figure 113 in the answer has no
receipt"); the second fails the question (`failure: refused`), and the
answer is not stored.

### 14.4 How a question ends, and its reasons

| Case | `reason` (after "The analyst stopped before it answered: ") | counts |
|---|---|---|
| no `claude` on PATH | `it runs through Claude Code's claude command for now, and claude wasn't found on the board server's PATH (install Claude Code or set PM_CLAUDE_BIN)` | no |
| the spawn raised | `it could not be started: {error}` | no |
| no process recorded 60 s later | `it was started but its process never ran (the pm that started it stopped first)` | no |
| died before its first event (a new session) | `it stopped as it started, before reading anything: {exit and stderr}` | no |
| crashed after starting | `it stopped with an error: exit status 3: {last stderr line}` | yes |
| the turn cap | `it reached its limit of 12 turns` | yes |
| the cost cap | `it reached its budget of $0.5` | yes |
| ended without `pm insights answer` | `it ended without sending an answer (pm insights answer)` | yes |
| vanished (killed, a restart) | `its process ended without answering (it may have been stopped, or the computer restarted)` | yes |
| refused twice by the check | (`failure: refused`) `The analyst could not support its answer with the project's records: pm's check refused it twice, so it is not shown.` | yes |

Settled by the next reader (`insights_ask_run.reconcile`: every `GET
/api/insights/<project>/...`, `pm insights show|runs`, the next
question), under the state file's lock; it also records the session's
`cost_usd` and `turns`. Under each failure the page offers **Ask again**
(the same text, a new question). State and transcripts:
`<state>/insights/<project>-ask.json`, `<project>-q<id>-*.jsonl`.

### 14.5 Commands, route, events

| | |
|---|---|
| `pm insights ask INSIGHT TEXT\|- [--wait S]` | you: ask; prints the question (and with `--wait` its answer) and how many are left; JSON `{question, insight}` |
| `pm insights answer --data JSON\|--file F` | the question's analyst session only |
| `POST /api/insights/<project>/<insight>/ask` `{text}` | 202 `{question, insight}`; 400 empty, the sixth, a folded insight, the assistant off, unknown fields; 403 refused; 404 unknown project or insight; 409 one is running about this insight |
| `pm insights show` | each insight's questions and answers, for the PM |

Event `insight_question` (`board: false`): `{action: ask|session|refused|
answered|failed, question, insight, run, key, state, ...}`; feed rows for
`ask` ("You asked the analyst about the insight “…”: …"), `answered`,
`failed`. The page reloads on it, as on every `insight_*` event.
