# Spike: what repeats in a project's history, and which of it a plugin could take over

Task `plugin-suggest-design`, Sprint 29, 2026-12-03, `main` at f2e92906.
First task of the roadmap goal "Plugin suggestions in Insights: spot work
a project keeps repeating and offer to build a plugin for it". The goal's
five build tasks (`plugin-suggest-detect`, `-answers`, `-insights-ui`,
`-arrives-disabled`, `-prove-here`) build from this page alone; section 12
gives each one its files, shapes and "Done when".

Decision: find repeated work with five detectors that count rows and use
no model: a task shape filed again sprint after sprint (`repeated_task`),
one step written into brief after brief (`brief_step`), a repository
script or test that briefs keep telling workers to run (`named_script`),
a problem that keeps coming back in the knowledge base or in QA bugs of
one area (`problem_returns`) and the same request asked again
(`same_request`). A project with fewer than 5 closed sprints or 30 done
tasks gets no suggestion and one line saying why; a suggestion needs 3
sprints of evidence, one of them among the last 5 started. "What it would
save" is the count of occurrences behind it ("named in 12 briefs over 9
sprints"), never hours. The answers (Create it, Not now, Never suggest
this again) are the user's only and are stored as `plugin_suggestion`
events with no migration; Not now comes back after 5 sprints or when the
evidence grows by half (at least 3), Never never comes back. Create files
one task for the PM with a fixed brief whose result is a project plugin
under `.pm/plugins/<name>/`, which pm's discovery already shows as
`available` and never runs until the user types `pm plugin enable NAME`;
a suggestion of the kind "knowledge page" instead opens the knowledge base
convention draft the user confirms, as Insights' "Add as a convention"
does. Offered kinds are a command, a check (a before-merge or
before-run-start veto) and a board panel; a check that wraps the test
command is not offered, because test runners have no call site in pm
today. On this project's history (a read-only snapshot: 24 closed sprints,
754 done tasks) the detectors find 9 candidates worth discussing: 2 are
real (a board screenshot check, a single-module rerun for suspected flakes),
the others are already done by pm, stale, frozen by the user or boilerplate.

## 1. How this was measured

- **The data.** A read-only snapshot of the project's database that the PM
  made for this task (`pm-copy.db` in this task's scratch folder; it
  appeared moments after the task started), opened with SQLite's
  `mode=ro&immutable=1`. The real pm home was never opened. Project
  `skillpm`: 803 tasks (754 done), 32 sprints (24 closed), 7,556 events
  from 2026-11-26 to 2026-12-03, 605 run starts, 289 triage items, 152
  knowledge base entries (19 convention pages), 179 attempts, 32
  requests. The other project in the database (`dez`: 10 closed sprints,
  118 done tasks) was only counted, to check the minimum-history rule.
- **The detectors.** A throwaway script (`probe/detect.py` in the scratch
  folder, not in the repo) implements the five detectors of section 3 as
  SQL plus Python over those rows; it runs in under 2 seconds. Its output
  is in section 4. Task text appears here only as the normalized repeated
  sentence a candidate is about, and task slugs as evidence.
- **The code read.** `docs/plugins/design.md` and `authoring.md`,
  `pmtool/plugins/` (kernel, api, boot, state, board), `plugin_trust.py`,
  `docs/insights.md` (findings), `docs/insights-store.md` (the analyst's
  store and reactions), `pmtool/findings.py`, the Insights page modules,
  `kb_brief.py`, `qa.py`, `task_templates.py`.

## 2. What can be detected without a model, and what needs one

| Repetition | Without a model | Why or why not |
|---|---|---|
| The same task filed every sprint | yes | its slug has the same shape with the number changed (`qa-s#-report`); counted per sprint |
| The same step written into brief after brief | yes, when the words are the same | sentences normalized (case, numbers, backticked text) and counted across task details |
| A script or test the briefs keep naming | yes | a path under `scripts/` or `tests/` in a brief is a fact, not a judgement |
| A problem that keeps coming back | yes | knowledge base attempts per problem, QA bugs per label: the counts `findings.py` already uses |
| The same request or report asked again | yes, roughly | word-set overlap (Jaccard) between request bodies |
| The same step in other words | **needs a model** | the screenshot check is one exact sentence in 13 briefs, but the widths 390 and 1024/1440 are named in 75 non-QA briefs over 19 sprints in many phrasings |
| Telling a rule from a pointer | **needs a model** | "its follow-up list has this task's full done definition" repeats 8 times; it is a pointer to another doc, not a step to automate |
| Whether a step can be automated at all, and how | **needs a model** | that is building the plugin, the worker's job after Create |
| Rework reasons that mean the same | **needs a model** | here only 28 of 478 tasks with runs needed a second run, and the 23 abandoned runs give 9 different reasons, none a product step |

**Decision: no model in detection.** The five detectors are deterministic
and cheap; the model work happens once, in the worker that builds the
plugin after the user says Create. The suggestion's sentence is a
template per detector filled with the counted facts (section 3), so every
word of it can be checked against the rows.

Rejected: letting the Insights analyst propose plugins in its run. Each
run costs money, its claims about repetition could only be checked by the
same counts the detectors make, and the analyst's check
(`insights_check.py`) verifies figures in receipts, not "this keeps
happening". Rejected too: embeddings or fuzzy clustering in the standard
library (no dependency is allowed, `tech-stack-spike`); the paraphrase
gap is real but the exact matches already find the real candidates here,
and Never handles the noise.

A later step, not in this goal: the analyst may cite a suggestion as a
receipt (`finding` type with the suggestion id) when it writes about the
same work; no change to its store is needed for that.

## 3. The detectors

All five read in one snapshot (`db.read_tx`) with a fixed number of
statements, whatever the project's size, as `findings.load()` does. Each
returns suggestions in the shape of section 5.

**Common rules.**

- **Sprints are the clock.** "Seen in N sprints" counts the distinct
  sprints of the tasks behind it (a task with no sprint counts by the
  sprint active when it was added, from its `task_add` event; none: not
  counted). Fresh means at least one occurrence in the last 5 started
  sprints (`FRESH_SPRINTS = 5`); a stale repetition is not suggested.
  Days were rejected: this project ran 24 sprints in 8 days, others run
  one a fortnight, and sprints are each project's own rhythm.
- **pm's own text is not the project's repetition.** Left out before
  counting: everything from a `## Knowledge base (pm kb brief)` heading
  on (the brief pm injects), the sentences of `qa.build_brief(...)` (the
  QA task pm files), of every task template (`task_templates.load_all`)
  and of the roadmap hand-off line (`roadmap_handoff`); tasks labelled
  `qa` (QA tasks and QA bugs are written from pm's QA template and quote
  other tasks' done definitions, which would count each sentence twice).
- **The task filed for a suggestion is the answer, not one more
  occurrence.** A task whose `task_add` names a suggestion (section 6)
  names the script or quotes the step in its own brief; no detector counts
  it (its text, its slug, the knowledge base attempts recorded on it), for
  its own suggestion or any other, so Create never turns "5 times" into
  "6 times". The suggestion's id does not depend on it.
- **What pm already automates is not suggested.** The project's
  `test_cmd` (pm runs it at review and merge), a task family pm files
  itself (`pm qa plan`), and a repetition whose suggestion is already
  answered Create and whose plugin arrived.

| Detector | Counts | Threshold | Evidence it shows | Kind it offers |
|---|---|---|---|---|
| `repeated_task` | tasks whose slug, numbers replaced by `#`, has the same shape (`board-leftovers-#`) | 3 or more sprints, fresh | the tasks (newest first), how many sub-tasks they grouped | command (files or does the recurring task) |
| `brief_step` | normalized sentences of 8 or more words (not a heading ending in `:`) in task details | 5 or more tasks, 3 or more sprints, fresh; not already in a live convention page (half of its 6-word shingles found in one) | the tasks, the sentence | knowledge page; check when the sentence names a script, test or command |
| `named_script` | `scripts/…` and `tests/…` paths named in task details | 5 or more tasks, 3 or more sprints, fresh; not the `test_cmd` | the tasks, the path | check (a veto that asks for its evidence) or command (runs it for a task) |
| `problem_returns` | knowledge base problems by attempts; QA bugs by area (the `bug_area` grouping of `findings.py`: labels, else parent, else relations) | a problem with 5 or more attempts from 3 or more tasks, or an area with 5 or more bugs over 3 or more sprints; fresh (an attempt or a bug in the last 5 started sprints) | the entry and its attempts' tasks, or the bugs | check |
| `same_request` | requests whose word sets overlap by 0.6 or more (Jaccard, short words and a fixed stop list removed) | 3 or more requests on 3 or more days, one in the last 5 started sprints | the requests | command, or board panel when the requests ask for a view or a report |

The thresholds are counts, as in `findings.py`: one occurrence is
anything, two can be chance, three in three sprints is a habit; 5 tasks
for brief and script detectors because a brief sentence is cheap to
repeat by copy and paste.

**The sentence**, one template per detector (the page and the CLI show
it as written; the quoted part is the project's own text, fenced as other
people's words for agent readers):

- `repeated_task`: "A task shaped like `board-leftovers-#` was filed in 5
  sprints (5 tasks, 15 sub-tasks). A command could file or do it."
- `brief_step`: "This step was written into 13 briefs over 3 sprints:
  “….” A convention page would put it in every brief." One end mark,
  inside the closing quote: the step's own `.`, `?`, `!` or `…`, else a
  full stop in place of a trailing `;`, `,` or `:`.
- `named_script`: "Briefs told workers to run `scripts/board_shots.py` 12
  times over 9 sprints. A check could ask for its result before a merge."
- `problem_returns`: "The problem “…” needed 11 attempts from 11 tasks,
  7 failed or mixed. A check could catch it before a merge."
- `same_request`: "You asked for much the same thing in 3 requests on 3
  days: #4, #9 and #15. A command or a board panel could answer it."

## 4. What the detectors found here

Window (last 5 started sprints): Sprint 21, Sprint 22, Screenshots,
Sprint 23, Sprint 25. Counts are from the snapshot. "Real" is my reading
for the PM to confirm at review.

| # | Candidate (id) | Evidence (counted) | Tasks and entries behind it | Fresh | Real? |
|---|---|---|---|---|---|
| 1 | `named_script:scripts/board_shots.py`, with `brief_step` "done when scripts/check.sh passes with new tests and it's verified in a real browser at #/#/# px in both themes" | the script named in 12 briefs over 9 sprints; the exact sentence in 13 briefs over 3 sprints; the widths 390 and 1024/1440 named in 75 non-QA briefs over 19 sprints, 16 of them in the window; the problem `header-overflow-untested-widths` has 11 attempts from 11 tasks, 7 failed or mixed; 14 QA bug titles are about a width, the phone or overflow | `board-screenshot-script`, `design-direction`, `readme-screenshots`, `board-inbox`, `board-insights`, `board-settings`, `board-peek`, … ; entry `header-overflow-untested-widths` | yes | **Real.** A check plugin (`board-shots`): a command `pm board-shots SLUG` that runs `scripts/board_shots.py` against the task's worktree at 390, 1024 and 1440 px in both themes and records the paths as a task comment, plus a before-merge veto that refuses a branch touching `pmtool/static/` with no such comment newer than its last commit |
| 2 | `named_script:scripts/run_tests.py` | named in 10 briefs over 7 sprints; 31 "Flaky test:" triage items (5 in the window); `flaky-serve-tests-port-and-identity` 9 attempts from 7 tasks; `machine-sleep-jumps-the-wall-clock` 5 attempts, all in the window | `assistant-test-flake`, `check-faster-again`, `flaky-assistant-test-crash`, `flaky-tests-2`, `real-db-migration-guard`, … | yes | **Real**, as a command: `pm rerun MODULE` runs one test module alone 3 times and says flake or failure, adding the sighting to its flaky triage item. As a test runner that reruns by itself it is not possible today (section 7) |
| 3 | `named_script:scripts/check.sh` | named in 189 briefs over 22 sprints | most tasks | yes | **Not real**: it is the project's `test_cmd`, which pm already runs at review and merge. Left out by the `test_cmd` rule |
| 4 | `repeated_task:qa-sprint-#` (and `qa-s#-report` 9 sprints, `qa-s#-cli` 7, `qa-s#-security` 5, `qa-s#-board-core` 4, `qa-s#-board-pages` 4, `qa-s#-tidy` 4, `qa-s#-board` 3, `qa-fixes-s#-a` 3) | 12 tasks over 10 sprints, 48 sub-tasks | `qa-sprint-9` … `qa-sprint-14`, … | no (last in Sprint 19) | **Not real**: pm files the QA task itself (`pm qa plan`), and the user paused QA. Left out twice: pm-filed family, stale |
| 5 | `repeated_task:board-leftovers-#` (and the `leftovers-s…` tasks: 27 over 5 sprints, 24 sub-tasks, in several shapes) | 5 tasks over 5 sprints, 15 sub-tasks; 8 triage duplicates folded into `board-leftovers-3` | `board-leftovers-2` … `board-leftovers-6`, `leftovers-s17-2`, … | no (last on 29 Nov) | **Was real, not now**: the PM gathered a sprint's accepted triage items under one parent by hand; it stopped. Freshness hides it, correctly. Note: the slug rule splits the `leftovers-s…` family into several shapes; the build keeps the rule (section 11) |
| 6 | `problem_returns:kb:header-overflow-untested-widths` | 11 attempts from 11 tasks, 3 failed, 4 mixed | the entry and its 11 tasks | no (last attempt 29 Nov) | Real, but the same work as candidate 1; it shows there as evidence |
| 7 | `problem_returns:label:security`, `kb:secret-masking-forms-keep-slipping`, `kb:secret-over-masking`, `repeated_task:mask-gaps-s#` | 61 QA bugs labelled security over 6 sprints (all done); 12 and 8 attempts; 4 sprints of `mask-gaps-s#` with 37 sub-tasks | `mask-gaps-s11` … `-s14`; the two entries | no | **Not real for this project**: masking is frozen by the user (`conv-masking-is-frozen`). Stale anyway; if it were fresh, it is what Never is for |
| 8 | `brief_step` "its follow-up list has this task's full done definition: follow it" | 8 briefs over 3 sprints | `folder-init-repo`, `grant-dogfood`, `squad-type-checks`, `squad-type-grants`, … | yes | **Not real**: a pointer the PM writes when filing a spike's follow-ups, not a step. The detector's known blind spot (section 2) |
| 9 | `same_request` | 32 requests: no group of 3; the largest is 2 | — | — | Nothing found: the user does not ask for the same report twice here |

Other `problem_returns` problems pass the counts but are stale (no attempt
in the window): `tests-fail-inside-agent-session` (7 attempts),
`home-migration-never-two-dbs` (7), `headless-lead-ends-turn` (5),
`board-requests-hidden-from-pm` (5). Applied to this snapshot with every
rule, the feature would show **two suggestions** (1 and 2), which is what
the roadmap's check asks the user to agree with.

## 5. A suggestion's shape

```json
{"id": "named_script:scripts/board_shots.py",
 "detector": "named_script",
 "kind": "check",
 "plugin": "board-shots",
 "sentence": "Briefs told workers to run `scripts/board_shots.py` 12 times over 9 sprints. A check could ask for its result before a merge.",
 "subject": "scripts/board_shots.py",
 "evidence": {"tasks": ["readme-screenshots", "design-direction", "..."],
              "kb": [], "triage": [], "requests": [],
              "sprints": ["Sprint 22", "..."],
              "counts": {"occurrences": 12, "sprints": 9, "in_window": 2}},
 "saving": {"occurrences": 12, "sprints": 9, "unit": "briefs",
            "text": "named in 12 briefs over 9 sprints"},
 "answer": null}
```

- `id` is `<detector>:<subject>`, stable while the repetition holds:
  `repeated_task:<slug shape>`, `brief_step:<first 12 hex of sha1 of the
  normalized sentence>`, `named_script:<path>`,
  `problem_returns:kb:<entry slug>` or `problem_returns:label:<label>`
  (or `parent:<slug>`, `related:<slug>`), `same_request:<lowest request
  id of the group>`. One line, at most 200 characters.
- `kind`: `command`, `check`, `panel` or `page` (section 7).
- `plugin`: the proposed plugin name, `^[a-z][a-z0-9-]{1,31}$`, from the
  subject (`board_shots.py` → `board-shots`; a slug shape drops `#`;
  `brief_step` and `page` kinds have none, null); a name taken by an
  installed plugin gets `-2`.
- `evidence.tasks` most relevant first (newest first), all of them in
  the JSON; the page shows 3 and "and N more".
- `answer`: null, or the folded answer of section 6.

The payload (`pm insights plugins --json`, the route):
`{project, generated, history: {closed_sprints, done_tasks, enough},
suggestions: [...], answered: [...], note}`. `suggestions` holds the open
ones (no answer, or Not now that came back), ranked by occurrences;
`answered` the created ones still worth showing (filed, arrived) so the
page can show their state; `note` is the one line for too little history
("Too little history for plugin suggestions: 3 closed sprints and 12 done
tasks; they start at 5 and 30.") or for nothing found ("Nothing repeats
often enough to suggest a plugin."), else null.

## 6. Answers, and where declined suggestions are stored

**Decision: events, no migration.** Each answer is a `plugin_suggestion`
event, `board: false`, on no task:

```
{action: "create"|"later"|"never"|"undo"|"arrived", id, detector, kind,
 plugin, counts: {occurrences, sprints}, sprints_started, by: "you",
 task?: slug, entry?: slug, digest?, version?}
```

`counts` and `sprints_started` (how many sprints had started when it was
answered) are what the comeback rule compares with. No free text from the
project is stored in the event. The fold is the newest event per id
(`undo` clears it back to none; `arrived` adds to a `create`).

| Answer | Effect | Comes back |
|---|---|---|
| Create it | kinds `command`, `check`, `panel`: files one task (section 8) and records it; kind `page`: writes the convention page the user confirmed | no; the page shows the task's state, then "arrived" |
| Not now | hidden | when 5 more sprints have started, or its occurrences reached the answer's count + max(3, half of it), whichever is first |
| Never suggest this again | hidden | never, however much the evidence grows |
| Undo (CLI only, and the page's "Undo" right after a click) | the answer is gone | at once, if it still passes the rules |

**Who.** All answers are the user's (`insights_store.caller` is `you`):
an agent, the PM included, is refused with "pm insights plugins answer is
for you: only the user answers a plugin suggestion, on the Insights page
or in a terminal" (exit 2; 403 on the board, which writes as you). The
goal's task asked this for Create and Never; Not now is the user's too,
because a PM that answered Not now would hide a suggestion from the user
for 5 sprints. Reading (`pm insights plugins`) is open to everyone.

Rejected: a table (a migration for a few rows a project will ever have;
events already fold this way for the Insights reactions); prefs (16 KiB
per value, and `plugins.*` is the reserved trust namespace); a knowledge
base page like `analyst-corrections` (agents read and edit pages, and a
user can turn the knowledge base off, which would bring every Never back).

## 7. What the plugin system can and cannot do, per kind

| Kind | Can today | Cannot today | Offered? |
|---|---|---|---|
| Command | a new top-level command (`api.command`), `--json`, the CLI's contract; a project plugin's command mounts when pm runs inside the repository | add options to a core command; run in the board server (a route does that) | yes |
| Check | `api.before_merge` and `api.before_run_start` vetoes, before any git work or test run, 10 s default and 120 s at most, `on_error` allow or deny; post-commit `api.on_event` hooks that can record (a comment, a note) but never block | veto a status move (to review or done), a sprint close or a task add; run inside the test command: `api.test_runner` registers, but no pm code calls `boot.test_runner` (open question 10), and `api.model_runner` is the same; a veto that runs Chrome for minutes (it times out and allows) | yes, as a veto that checks for evidence (a comment, a file) or as a command the PM runs; never as a test runner |
| Board panel | `board.page` with `provides.pages`, `board.detailSection`, `board.cardChip`, `board.sprintStrip`, `board.settingsSection`, `board.command`, `board.navLink`, routes under `/api/x/<name>/` | a slot inside the Insights page; the server sees a project plugin only once enabled (it has no repository root, so it mounts project plugins from their enable record's path) | yes |
| Knowledge page | not a plugin: a knowledge base page tagged `convention` is in every brief (`kb_brief.PROJECT_WIDE_TAGS`, within the conventions' share) | a plugin cannot add text to briefs: there is no brief hook | yes, as a page the user confirms (no task, no plugin) |

Rejected: adding a brief hook so a plugin can inject text into briefs. It
would let any enabled plugin write into every agent's prompt, a new trust
surface for something a convention page already does with the user's
yes and the knowledge base's provenance. Rejected too: offering test
runners and leaving the call site for later; `plugin-suggest-arrives-disabled`
would have to say "not offered" anyway, so the detectors never map to it.

**Arriving disabled is already how project plugins work.** A plugin
committed under `<repo>/.pm/plugins/<name>/` shows in `pm plugin list` as
`available`, origin `project`; it never mounts until `pm plugin enable
NAME`, which refuses any agent (`CLAUDECODE`, `ANTIGRAVITY_AGENT`,
`CODEX_THREAD_ID`, `PM_AGENT`) and needs a terminal; enabling pins the
directory's digest, so a later edit stops it (`changed`) until the user
enables it again; the board's toggle refuses a project plugin with no
enable record. Nothing new has to stop it running; what is new is saying
that it arrived (section 9).

## 8. What Create files

One task, through `db.add_task(..., log_extra={"suggestion": ID})` so
its `task_add` event names the suggestion, labels `from-user` and `plugin`, priority P2, no sprint
(the PM plans it), slug `plugin-<name>` (a free one), template `feature`
sections filled as below. Kind `page` files nothing: Create opens the
convention draft (`{slug: "conv-…", title, summary, body, tags:
["convention", "plugin-suggestion"]}`) in the board's dialog, and the page
is written only when the user confirms it, by `you`, as Insights'
`convention` action does (`insights_reactions` path); the event records
`entry`.

The task's title: "Build the <name> plugin: <the suggestion's last
sentence without 'A … could'>", e.g. "Build the board-shots plugin: ask
for screenshots before a merge". Its detail, exactly these sections:

```
Suggested by plugin suggestions on the Insights page (id ID), from the
project's own history; the user chose Create on DATE.

## Why
<the suggestion's sentence>. Counted: <saving.text>.

## Evidence
- Tasks: <every evidence task slug>
- Knowledge base: <entry slugs, or none>
- Triage / requests: <ids, or none>

## What to build
A project plugin named <name>, kind <kind>, in .pm/plugins/<name>/ of this
repository: pm-plugin.json (manifest 1, api 1, "pm" range from pm --version,
provides only what it uses: <commands|hooks|routes|static|pages per kind>)
and plugin.py with setup(api). Read docs/plugins/authoring.md first; start
from examples/plugins/hello/. <One line per kind: command — the command's
name and output; check — the veto's rule, what evidence it accepts, its
on_error; panel — where it shows (page, task-sheet section, card chip)>.

## Rules
- It arrives disabled. Never run pm plugin add or pm plugin enable (they
  refuse agents); never write plugins.* prefs. The user reads and enables it.
- Test it with a temp PM_DB and PM_HOME and PM_PLUGIN_TRUST=1, as
  tests/test_plugin_*.py do; never against the real database.
- A check never runs longer than its timeout; slow work is a command.

## Done when
- pm plugin list in this repository shows <name> as available, origin
  project, and pm plugin doctor (after enabling it in the temp project)
  reports no problem.
- tests/test_plugin_<name>.py mounts it in a temp project and shows it
  doing <the suggestion's job> on a planted case, and doing nothing on a
  case it must leave alone.
- The full check passes.
```

`pm task lint` passes on it (it has a "Done when" section). A second
Create on the same id returns the task already filed ("Already filed as
plugin-board-shots, backlog") and files nothing.

## 9. How a suggested plugin arrives, and what the user sees

- `pm merge` of a task whose `task_add` carries `suggestion` reads
  `.pm/plugins/<plugin>/pm-plugin.json` from the merge commit (JSON only,
  never imported). Found: it logs `plugin_suggestion` `{action:
  "arrived", id, plugin, version, digest, task}` (digest as
  `plugins.state.digest` computes it, from the merged tree). Not found: a
  `warning:` line "task SLUG was built from plugin suggestion ID but no
  .pm/plugins/<plugin>/pm-plugin.json is in the merge", and no event. It
  never blocks the merge, like the spike page save.
- Nothing is registered: no `plugins.enabled` record, no
  `plugins.disabled` entry. Writing either from `pm merge` would be pm
  writing the trust namespace on an agent's behalf. Rejected for that.
- The Insights section shows a created suggestion as "Filed as SLUG
  (STATE)" until it arrives, then "Arrived, not enabled: read
  .pm/plugins/NAME/ and run pm plugin enable NAME in a terminal in the
  repository" with a link to the task and its Code section (built-in
  `gitlinks`). Once `pm plugin list` would show it enabled (a
  `plugins.enabled` record with its name and origin `project`), the
  section shows "Enabled on DATE" and then drops it after 5 sprints.
- Settings > Plugins gets a block (a `board.settingsSection`-like core
  module, `pmtool/static/plugins-suggested.js`) listing arrived suggested
  plugins not enabled yet: "Built from a suggestion, not enabled yet",
  the command to enable it, a link to its suggestion's evidence. The
  board does not discover project plugins (no repository root), so the
  block is fed by the `arrived` events, not by `GET /api/plugins`.

## 10. The page and the commands

- CLI: `pm insights plugins [--all] [--json]` (the payload; `--all` also
  lists answered ones with their answer), `pm insights plugins answer ID
  create|later|never|undo [--dry-run] [--json]` (`--dry-run` prints the
  task or the convention draft that Create would make). Mounted from
  `pmtool/insights_cli.py` the way `insights_store_cmd.add_to(p)` is,
  from a new `pmtool/plugin_suggest_cmd.py`.
- API: `GET /api/plugin-suggestions/<project>` (the payload) and `POST
  /api/plugin-suggestions/<project>/answer` `{id, answer}` (Origin
  checked, loopback only, writes as you; 201 with `{suggestion, made}`
  for create, 200 otherwise; 400 unknown answer or id not currently
  suggested, 409 already answered). Its own namespace, so nothing can
  shadow the Insights store's `insights/<project>/<insight>/…` routes.
- Board: a section "Suggested plugins" on the Insights page, under the
  findings, from `pmtool/static/insights-plugins.js`; loaded when the
  page shows and on `plugin_suggestion` events (feed sentences in
  `pmtool/static/plugin-suggest-feed.js` via `eventKind`: "You asked for
  the plugin NAME to be built (filed SLUG)", "You put off the plugin
  suggestion about SUBJECT", "You turned down the plugin suggestion about
  SUBJECT for good", "The plugin NAME arrived; it is not enabled").
- Cost: the detectors run on each request, with a fixed number of
  statements (test: equal statement counts at two sizes); the probe, with
  no care for speed, takes about 1.5 seconds on this 931-task database,
  most of it splitting details into sentences; the build splits each
  detail once and is expected to stay in the range of `findings` (about
  0.2 s at 2,000 tasks), which its test measures rather than assumes.

## 11. Not decided here, and why

- **The slug-shape rule splits some families**: the 27 leftovers tasks
  shape as `leftovers-s#-#` (7), `leftovers-s#-c-#` (6), `leftovers-s#-b-#`
  (4), `leftovers-s#` (3) and a dozen one-offs. Kept: a looser shape (strip every
  number and the letter before it) merged unrelated tasks in the probe's
  first try, and the family it splits here is stale anyway. Revisit if
  `plugin-suggest-prove-here` finds a fresh family split.
- **Paraphrased steps** (the 75 width briefs against 13 exact ones) stay
  unfound by `brief_step`; `named_script` catches this project's case.
  Whether a later model pass is worth its cost can only be judged on a
  second project's history.
- **Frozen work** (masking): detectors do not read conventions to know
  that the user froze an area. Never covers it; a rule that reads "frozen"
  out of convention text would need a model.

## 12. Build tasks

The goal's tasks, with what this spike decided. Each fits a worker day.

### `plugin-suggest-detect`: Find repeated work: the detectors and `pm insights plugins` (depends on this spike)

- Files: `pmtool/plugin_suggest.py` (`load(conn, project)` one snapshot,
  fixed statements; `suggest(conn, project, now=None, all=False)` → the
  payload of section 5 with `answer` folded from events; one function per
  detector; `MIN_CLOSED_SPRINTS = 5`, `MIN_DONE = 30`, `MIN_SPRINTS = 3`,
  `FRESH_SPRINTS = 5`; the exclusions of section 3),
  `pmtool/plugin_suggest_cmd.py` (`pm insights plugins [--all] [--json]`,
  mounted by one line in `insights_cli.register`),
  `pmtool/routes/plugin_suggest.py` (`GET /api/plugin-suggestions/<project>`),
  `reference/plugin-suggest-detect.md`, `changes/plugin-suggest-detect.md`,
  `tests/test_plugin_suggest.py`.
- No model, no migration. The text output fences the quoted project text
  as other people's words (as `findings.fmt_text` quotes).
- Done when: a seeded project (6 closed sprints, 40 done tasks) with three
  planted repetitions (a slug family in 3 sprints, a script named in 5
  briefs over 3 sprints, a knowledge base problem with 5 attempts from 3
  tasks) and two near-misses (the `test_cmd` named in 10 briefs; a family
  in 3 sprints all older than the last 5) returns exactly the three; a
  project with 4 closed sprints returns none and the note; pm's own QA
  brief and kb brief text in task details count for nothing; the same
  history gives the same ids twice; statement counts are equal at two
  sizes; `tests/test_startup_imports.py` passes (nothing new imported by
  cheap commands); the full check passes.

### `plugin-suggest-answers`: Create it, Not now, Never suggest this again (depends on `plugin-suggest-detect`)

- Files: `pmtool/plugin_suggest_answers.py` (`answer(conn, project, id,
  answer, by, dry_run=False)`, the fold, the comeback rule, the task
  brief of section 8, the convention draft for kind `page`),
  `pm insights plugins answer` in `plugin_suggest_cmd.py`,
  `POST /api/plugin-suggestions/<project>/answer` in the route file,
  `eventKind("plugin_suggestion", …)` in
  `pmtool/static/plugin-suggest-feed.js`, `tests/test_plugin_suggest_answers.py`.
- Event `plugin_suggestion` as section 6; the filed task's `task_add`
  event (through `db.add_task`'s `log_extra`) carries `suggestion`; the task: labels `from-user`, `plugin`, P2, slug
  `plugin-<name>`, the detail of section 8.
- Done when: each answer's effect is tested; Not now returns after 5
  started sprints and after the evidence grows by max(3, half), not
  before; Never does not return when evidence doubles; Undo restores;
  a second Create returns the first task; an agent caller (each marker of
  `plugin_trust.HOST_AGENT_ENVS` and `PM_AGENT`, and the PM role) is
  refused for every answer and gets 403 on the board; the filed task
  passes `pm task lint`; a `page` Create with `--dry-run` writes nothing;
  the full check passes.

### `plugin-suggest-insights-ui`: the Suggested plugins section (depends on `plugin-suggest-answers`)

- Files: `pmtool/static/insights-plugins.js` (≤ 400 lines; one export the
  page calls after the findings, or a slot `insights.js` exposes; it is
  not a shared file), `pmtool/static/css/<NNN>-insights-plugins.css`
  (tokens only), `tests/test_insights_plugins_board.py`.
- Words: heading "Suggested plugins"; buttons "Create it" ("Files a task
  for the PM to build it; it arrives disabled"), "Not now" ("Hides it for
  5 sprints or until it comes up more"), "Never suggest this again"; the
  note line of section 5; created states of section 9.
- Done when: Chrome checks at 390, 1024 and 1440 px, light and dark, of
  each state (suggestions, none, too little history, created, arrived,
  declined gone); buttons work with the board's write guards; task and
  entry text is escaped (rendered with `textContent`); a poll keeps focus
  and an open evidence list; the full check passes.

### `plugin-suggest-arrives-disabled`: a plugin built from a suggestion arrives disabled (depends on `plugin-suggest-answers`)

- Files: `pmtool/plugin_suggest_arrive.py` (`after_merge(conn, project,
  task, merge_sha, repo)`: reads the manifest from the merge commit, logs
  `arrived` or returns the warning), its one call in `pm merge`'s
  post-merge path beside `kb_spike.after_finish` (one line in each of the
  merge and the train), `pmtool/static/plugins-suggested.js` (the Settings
  block of section 9), a section "Plugins built from a suggestion" in
  `docs/plugins/authoring.md`, `tests/test_plugin_suggest_arrive.py`.
- Kinds not offered: test runners and model runners (no call site);
  a veto that would need longer than 120 s.
- Done when: an end-to-end test in a temp project goes from a planted
  repetition to a suggestion, Create, a branch adding
  `.pm/plugins/<name>/`, `pm merge`, the `arrived` event and
  `pm plugin list` showing it `available`; `pm plugin enable` succeeds
  for the user (`PM_PLUGIN_TRUST=1`, temp DB) and is refused with
  `PM_AGENT=1` and with `CLAUDECODE=1`; no `plugins.*` pref was written by
  the merge; a merge without the manifest warns and does not fail; the
  full check passes.

### `plugin-suggest-prove-here`: two real suggestions, one built from the button (depends on `plugin-suggest-arrives-disabled`, `plugin-suggest-insights-ui`)

- On a read-only copy of this project's database in a temp home: list
  every suggestion with its evidence and the worker's verdict, compared
  with section 4 of this page (expected: the board screenshot check and
  the single-module rerun); build one from Create to an enabled plugin in
  the temp project and show it working; write `docs/plugin-suggestions.md`
  for users (what it looks at, what it never does without a yes, how to
  turn a suggestion down for good).
- Done when: the report lists every suggestion with evidence and a
  verdict; one is built and shown working (command output or a panel
  screenshot); the PM asks the user with `pm task ask` which suggestions
  are real; the full check passes.
