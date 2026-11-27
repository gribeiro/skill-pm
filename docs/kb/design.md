# Knowledge base: design

The knowledge base (`pm kb`) is shared, per-project knowledge for the agents
that work on a project, and for the user when they want to read or correct
it. It holds two kinds of entry:

- a **problem**: something that keeps coming back (a flaky test, a merge
  that races, a tool that misbehaves), with its diagnosis and the ordered,
  append-only record of every attempt to fix it: the change, why, what it
  was expected to do, what it actually did, and who did it where;
- a **page**: a plain wiki page (how the project works, a convention).

This document says what the paper behind it found, how each finding shapes
the design, the data model, what is deliberately not done, and how to
evaluate it later. The commands and JSON shapes are in
[README_AGENTS.md](../../README_AGENTS.md#knowledge-base); the code is
`pmtool/kb.py` (storage), `pmtool/kb_cli.py` (`pm kb`) and the built-in
plugin `pmtool/plugins/builtin/kb/`.

The user's choices, which this design takes as given: a built-in plugin
shipped with pm that can be turned off per project; knowledge scoped to
one project; agents write without an approval step and the user can edit
or remove anything; agents get knowledge both automatically in their brief
and on demand through `pm kb`; rationale, predicted and observed outcomes
and provenance are kept, not just conclusions, also when a change failed;
search is plain text with the standard library; agent text is masked for
secrets like other agent text.

## 1. The paper

Yu et al., *Self-Improvement Memory Enables Continual Recursive
Self-Improvement*, arXiv 2611.18856 (Google, November 2026), 35 pages,
read in full for this design.

**What it studies.** An LLM "harness optimizer" (a proposer that suggests
edits to an agent's harness code and a selector that picks one, both
Gemini 3.8 Flash in the main runs) improves a harness over 10 rounds with
5 candidates per round (§3.1, §4.1, App. C.1). The question is what to
carry over when optimization *continues* after the benchmark or the
policy model changes ("continual RSI", §3.1). Their answer, **SIM**, is a
memory for the optimizer, not for the agent solving tasks (abstract, §1,
App. A.3): entries grouped by a root-cause hypothesis, each with its
attempts.

**The record** (§3.2, Eq. 2; App. D.3; Figures 9, 10, 12). An entry is
`m_i = (c_i, [(a_ij, o_ij, p_ij)])`: a root cause `c_i` and, in order, the
attempts `j`, each with the modification and its rationale `a_ij`, the
predicted and observed task outcomes `o_ij`, and provenance `p_ij`
(domain, benchmark, policy, round). As stored, an attempt is `{round,
sample, accepted, backfilled, what, files, predicted, fixed, missed,
passed, total, domain}`: `predicted` lists the tasks the edit should fix,
written before evaluation; `fixed`/`missed` are measured afterwards
(§3.2, App. D.3).

**How it is written** (§3.2, App. D.1). Each proposal cites an existing
root cause or names a new one; the proposer itself decides whether a
diagnosis matches (no similarity model). Only the selected candidate is
recorded, including its measured outcome when it regresses or fails to
fix what it predicted. The update appends to the cited entry or creates
one; entries with identical root-cause text are merged without dropping
history (`aliases` keeps the old ids). An edit can later be replaced in
the harness while its record stays (App. F.2, entry P8).

**How it is read** (§3.2, App. D.2). Every round the proposer gets the
complete SIM in its system prompt and the selector reads the same record,
"without retrieval or truncation". The prompt guidance (App. D.2, eight
points) says: treat entries as prior experience, check the setting behind
each one, start from an existing diagnosis when it explains the failure,
reassess an edit after a change of setting, revisit a tested direction
only with new evidence, open a new entry when no diagnosis fits, and
weigh evidence less when the setting differs.

**What it measured.**

| Finding | Evidence | Kind |
|---|---|---|
| Full SIM finished highest in all six cross-dataset settings: +2.43 to +4.35 points over no memory ("Harness Transfer"), +0.20 to +6.06 over root causes only ("Problem-Only Memory") | §4.2, Figure 3, Table 5 | measured, one run per condition |
| Root causes alone had mixed effects: from 1.82 below to 2.40 above no memory | §4.2, App. E.4.1 | measured, one run per condition |
| Across model families (Opus 5.5 to Gemini 3.8 Flash), Full SIM finished highest in all four domains, +3.60 to +11.33 over no memory, above root causes only in all four | §4.3.1, Figure 4, Table 6 | measured, one run per condition |
| Across model generations, continuing with SIM beat a fresh start in two of three later generations (0.8 points lower on the third) | §4.3.2, Table 1 | measured, one run each |
| Ten independent source runs (coding only): SIM higher in 9 of 10 pairs, mean +2.36 points, paired t(9) = 4.06, p = 0.003 | §4.4, Table 3, Figure 5c, App. C.4 | measured, the only repeated experiment; compares SIM with *no* memory, not with root causes only |
| Without SIM a run re-edited the inherited completion gate four times, twice to repair deadlocks it caused, and misattributed the gate to its own round 1; with SIM it kept the gate and added target checks | §4.4, App. F.3, Figure 11b | case study |
| Source performance was retained about equally with either memory condition | App. E.3, Figure 8 | measured, one trace |
| The choice of optimizer model matters (Opus as proposer and selector gained more) | App. E.4.2, Table 7 | measured |
| SIM's roles, from the cases: rationale informs what to keep; a transferable rationale can need a new implementation; new outcomes add evidence to an existing diagnosis; experience stays available after an edit is replaced | App. F.6 | interpretation of cases |

**Its limits, in its own words** (Limitations): repeated runs only for
coding, one run per condition elsewhere; compatible harness interfaces
only; SIM is evaluated as a complete procedure (inherited memory plus
updates), so the paper does not say which part of the record (rationale,
outcomes or provenance) carries the gain. It never compares reading the
whole memory with retrieving part of it.

## 2. What the task's summary got right and wrong

The task text summarised the paper from another agent's reading. Checked
against the paper:

1. *"The full record beat keeping only the diagnoses."* Supported (§4.2,
   §4.3.1), with caveats the summary left out: outside the coding study
   each condition is one run; the margin over root causes only is as
   small as 0.20 points in one setting; the repeated, significant result
   (§4.4) is SIM versus no memory, not versus root causes only; and the
   ablation is all-or-nothing, so it doesn't show which fields matter.
2. *"Entries are grouped by recurring problem and appended to rather than
   rewritten."* Supported (§3.2, App. D.1, F.4). Details that matter here:
   the grouping key is a free-text root-cause *hypothesis* chosen by the
   writing agent, merged only on identical text; related problems stay
   separate entries with no link (App. F.2: P5 and P8 concern the same
   gate); and the stored `what` field is truncated (Figure 9 caption), so
   the "full record" is not verbatim.
3. *"Agents read the whole memory without retrieval, so prefer whole
   entries over snippets while the knowledge base is small."* The first
   half is what the paper *did* (§3.2), not something it tested. The
   memory was tiny: one recorded attempt per round, 10 rounds, about ten
   entries of two or three attempts each (App. D.3's `next_id: 10`;
   Figures 9, 10, 12). "Prefer whole entries" is our inference.

What the summary missed:

- **SIM is memory for the optimizer**, the agent that changes the system,
  not for the agent solving tasks (abstract, §1, App. A.3). Our workers
  are closer to the optimizer (they change the project) than to the
  policy, so the setting carries over better than the summary implies.
- **Only the selected change is recorded** (§3.2); candidates that were
  proposed and not chosen are not in SIM.
- **Predictions are concrete and checkable** (lists of tasks expected to
  pass), written before the evaluation, and outcomes are **measured by
  the benchmark's verifier**, not reported by the optimizer (§3.2,
  App. D.3, Ethics statement: held-out feedback is kept from the
  optimizer).
- **Provenance is the setting** (domain, benchmark, policy, round), and
  the read guidance (App. D.2 points 2 and 8) uses it to discount evidence
  from a different setting.

## 3. Where our setting differs, and what follows

| Paper | ServicePM | What follows (inference or our choice) |
|---|---|---|
| One optimizer loop writes, one round at a time | Many agents (PM, squad leads, parallel workers) write at once, plus the user | Provenance names the author role, host, task, run and model; appends are concurrency-safe (attempt numbers are assigned under the write lock); edits and removals are recorded with before/after |
| About 10 entries, a few attempts each | Hundreds of entries with dozens of attempts each over a project's life | Whole-memory injection won't fit a brief; select by linked task, tags and search, and inject *whole* entries for what is selected (inference from §3.2: the paper's readers saw whole entries) |
| Outcomes measured by a frozen verifier | Outcomes are tests, reviews and merges, reported by the agent | `observed` should cite evidence (a test command and its result, a merge); `unknown` is a status; who recorded the outcome is kept separately from who made the attempt; a wrong outcome is corrected by a new record, never edited |
| Predictions are lists of task ids | Predictions are free text | We ask for a checkable prediction ("test_merge passes 20 of 20"), written before checking; not enforced |
| Only the selected edit is recorded | Agents record what they actually tried | An attempt is a change that was made and checked, not an idea; the selector's filter has no equivalent, so expect noisier records |
| No wiki pages | The user asked for plain pages too | Entries have `kind: page` (no attempts expected); pages are our addition, not from the paper |
| Related problems unlinked (F.2) | Entries link to tasks | Task links are ours; entry-to-entry links are not done (section 8) |

## 4. Data model

Schema v12 (`db.MIGRATIONS[11]`; additive, `IF NOT EXISTS`). The paper's
`m_i = (c_i, [(a_ij, o_ij, p_ij)])` maps to:

| Paper | Here |
|---|---|
| entry, root cause `c_i` | `kb_entries` row: `slug`, `kind`, `title`, `summary` (the diagnosis for a problem), `body` (the page, or notes), `tags` |
| attempt: modification and rationale `a_ij`, `files` | `kb_attempts`: `seq` (1, 2, ... per entry), `change`, `rationale`, `files` |
| predicted outcome | `kb_attempts.predicted` (free text, written with the attempt) |
| observed outcome (`fixed`, `missed`, `passed/total`) | `kb_outcomes`: `status` (`worked`, `failed`, `mixed`, `unknown`) and `observed` (the evidence); a correction is a new row with `corrects` = the row it corrects |
| provenance `p_ij` (domain, benchmark, policy, round) | on every attempt, outcome and history row: `writer` (user/agent), `author` (you, pm, worker, lead, assistant, qa, agent), `host` (terminal, claude-code, codex, antigravity, pm-agent, script, board), `task`, `run`, `model`, `commit_sha`, `created` |
| `aliases` (merged entries) | not done (section 8) |
| (none) | `kb_links` (entry to task slugs) and `kb_history` (every add, edit, link, unlink, remove and restore of an entry, with `before` and `after`) |

Tables, columns and how each is protected from secrets are in
`pmtool/secret_columns.py`; `docs/storage.md` lists the functions.

**Ids.** An entry is its slug (unique per project, the task slug rules),
an attempt is `ENTRY` plus its number. Both are short and stable: nothing
renumbers.

### Write rules

- **Append-only attempts and outcomes.** `pmtool/kb.py` has no function
  that changes an attempt's change, rationale, prediction or files, or an
  outcome; a test checks that the module never issues an `UPDATE` (or a
  `DELETE`) on `kb_attempts`, `kb_outcomes` or `kb_history`. An outcome is
  recorded once per attempt (a partial unique index enforces it in the
  database too); `--correct` adds a new outcome that names the current one
  and becomes current, and the old one stays and is shown ("Corrected
  outcome"). Failed attempts are kept and shown like the others.
- **Entries are editable**, by agents and the user, because a diagnosis
  and a page should get better over time; every edit is a `kb_history`
  row with the changed fields before and after, so the entry's past can be
  rebuilt (`pm kb show --history`, a test replays it).
- **Removing is the user's**, as the task says. Remove is a soft delete
  (`removed` set; the entry leaves lists, search and briefs, keeps
  everything, and refuses new attempts until restored); `pm kb restore`
  undoes it. A removed entry can be purged (`pm kb remove --purge`): its
  rows are deleted for good and only a `kb_purge` event with its slug and
  attempt count stays. Purge exists for a mistake or a secret the user
  typed in; agents can't remove, restore or purge (they can edit an entry
  to say it is out of date, or add an attempt). Chosen over an "archive"
  state because one flag with undo is simpler and the history already
  says when and by whom.
- **Concurrency.** An attempt's number is computed in the same `INSERT`
  that adds it, so it is read under SQLite's write lock (a test runs three
  writers at once). Entry slugs are unique per project.

### Provenance: what is recorded and what can be spoofed

pm records provenance from the environment and the arguments, validated:

- `writer`: `text_mask.cli_writer()`: the user only for a person at a
  terminal (stdin a TTY, no `PM_AGENT`, `CLAUDECODE`, `ANTIGRAVITY_AGENT`
  or `CODEX_THREAD_ID`); an agent otherwise. `author` "you" is refused
  for an agent.
- `host`: from those same variables (`CODEX_THREAD_ID` codex,
  `ANTIGRAVITY_AGENT` antigravity, `CLAUDECODE` claude-code, only
  `PM_AGENT` pm-agent; else terminal for the user, script for anything
  else).
- `task`, `run`, `model`: `--task`, `--run`, `--model`, defaulting to the
  variables pm sets for a worker run (`PM_WORKER_TASK`, `PM_WORKER_RUN`,
  `PM_WORKER_MODEL`). The task must exist in the project and the run must
  be one of its runs (`pm run start` events).
- `commit_sha`: `--commit` (a hash, or a ref resolved with `git rev-parse`
  in the repo).
- `created`: pm's clock.

An agent **can** claim any agent role (`--author pm`), any existing task
and run, any model name and any commit, and can set the worker variables
itself; nothing in free text is trusted as provenance. It **can't** be
recorded as the user without faking a terminal and clearing the agent
variables on purpose (the same limit as all of pm's masking, `README.md`,
Security), choose timestamps, change an attempt or outcome once written,
or remove, restore or purge anything.

### Masking

Title, summary, body, change, rationale, predicted and observed are free
text: masked when an agent writes them (`text_mask.prepare`), stored as
typed for the user with the usual warning on stderr. Slugs, tags, task
links, files and the model name are identifiers: refused if they look like
a secret. `kb_history.before/after` hold values as already stored. Event
data is masked for everyone (`db._log`). `pm doctor secrets` scans the kb
tables like the others (it now knows how to find a kb row's project).
Writers are registered in `text_mask.WRITERS`, columns in
`secret_columns.COLUMNS`.

## 5. Plugin or core

The knowledge base is the **built-in plugin `kb`**
(`pmtool/plugins/builtin/kb/`, `default_enabled`), as the user chose:
`pm plugin disable kb --this-project` turns it off for one project
(`pm plugin disable kb` everywhere; `pm plugin enable kb` in a terminal or
the Settings toggle turns it back on). The pieces:

- **Storage is a core migration (v12)**, not plugin-owned tables. The
  plugin system has no migrations by design ("No plugin-owned DB
  migrations", `docs/plugins/design.md` section 1); adding them would mean
  per-plugin schema versions, uninstall semantics and a second migration
  path to keep in step with `secret_columns`, `project_rename.TABLES`,
  `doctor secrets` and the tests that check every column. The tables are
  inert when the plugin is off (the data stays; turning it on again shows
  everything). **Back up the database before merging.**
- **`pm kb` is a core command** (`pmtool/kb_cli.py`) that asks
  `kb.enabled(conn, project)` and, when off, fails with "the knowledge base
  is off: ...". Registering it from the plugin would make every `pm`
  command build a plugin kernel (`boot.CLI_PROVIDES`: a default-enabled
  built-in with commands wakes the CLI; `tests/test_plugin_builtin.py`
  `TestCliCost`), and a disabled plugin's command would just vanish
  ("invalid choice") instead of saying the knowledge base is off.
- **The plugin owns the board side**: its routes under `/api/x/kb/`
  (reads, and the user's writes: add, edit, attempts, outcomes, remove,
  restore, link, unlink; README_AGENTS.md, JSON API) and its board
  modules (`static/kb.js` and helpers): the page `/kb`, its header link,
  the task sheet's Knowledge section. They exist only while it is
  mounted, and the per-project routes are 404 where it is off; the page,
  the link, `G` then `K` (registered by the core module
  `pmtool/static/kb-events.js`, which the plugin turns on and off with its
  page, so `pm plugin doctor` sees no key clash) and the section follow
  `GET /api/x/kb`, which says where it is on. `--no-plugins` and
  `PM_NO_PLUGINS` turn the knowledge base off for that run too.
- **The board page** is for reading first, a wiki for agents that the
  user can read: the list (search, kind, tag, removed), an entry with its
  attempt timeline (section 7: the whole entry, failed attempts
  included, predicted next to observed, self-reported outcomes told apart
  from those the PM or the user recorded by their provenance), and the
  user's edits (no edit of an attempt or outcome: a correction is a new
  outcome). Agent text is rendered as text nodes with a few plain-text
  conventions (paragraphs, lists, code blocks, `code`, http(s) links,
  task slugs), never as HTML. What the user writes there has host
  `board`.
- `kb.enabled()` is what brief injection (next task) checks: off means
  nothing injected.

## 6. Search

Plain text, standard library: every word of the query must match
somewhere (case-insensitive `LIKE`, with `%` and `_` escaped) in the
title, slug, tags, summary, body, or an attempt's change, rationale,
prediction or observed outcome. Results are ranked by where each word
matched (title 8, slug and tags 6, summary 4, body 2, attempts 1, summed
over the words, +4 when the whole query is in the title), then most
recently updated. Each result says which fields matched and gives a short
snippet.

FTS5 is available in this machine's SQLite, but it is not used: it is
optional in SQLite builds, so the schema would differ by machine, and its
shadow tables would need triggers kept in step with masking, `doctor
secrets --fix` and the column-classification tests. At the target size
(300 entries with 30 attempts each, about 9,000 attempts) listing plus two
searches take well under a second (`tests/test_kb.py`,
`test_hundreds_of_entries_stay_fast`). Revisit if a project grows an
order of magnitude beyond that.

## 7. Reading: the contract for brief injection and the board

- **Whole entries.** The paper's readers saw every entry whole (§3.2), and
  the full record beat the diagnosis alone (§4.2, §4.3.1). So when an
  entry is shown to an agent, show all of it: diagnosis, every attempt
  with rationale, prediction, outcome(s) and provenance, failed ones
  included. `kb.entry_markdown()` / `pm kb show` / `pm kb export` is that
  rendering. If a brief has to cut, cut whole entries, not the attempts
  inside one (inference; the paper didn't test truncation).
- **Selection, because we are bigger** (inference, section 3): entries
  linked to the task first, then entries whose tags match the task's
  labels, then search hits on the task title, then pages tagged as
  conventions, up to a budget. The brief tells the agent to run
  `pm kb search` / `pm kb show` for more. That is the next task's design;
  `pm kb list --task`, `--tag` and `pm kb search --json` give it what it
  needs.
- **How to use it**, adapted from App. D.2, for the brief and the skill:
  check the task, run and model behind each attempt before trusting it;
  start from an existing entry when its diagnosis explains the failure
  (`pm kb attempt`), open a new one only when none does (`pm kb add`);
  don't repeat a failed attempt without new evidence; write the
  prediction before checking; record the outcome even when it failed.

## 8. Events

Every write logs one event, project-scoped with no task id (so the Inbox
never turns them into items and the poll doesn't refetch a task):

| kind | data (plus `author`, `writer`, and `task`/`run` when known) |
|---|---|
| `kb_add` | `entry`, `kind`, `title` |
| `kb_edit` | `entry`, `fields`, `before`, `after` |
| `kb_attempt` | `entry`, `attempt` (its number), `status` if recorded with it |
| `kb_outcome` | `entry`, `attempt`, `status`, `corrects` (the previous status) when a correction |
| `kb_link` / `kb_unlink` | `entry`, `task` |
| `kb_remove` / `kb_restore` | `entry`, `title` |
| `kb_purge` | `entry`, `attempts` (how many were deleted) |

Attempt text is not copied into events (the tables hold the record).
`pmtool/static/kb-events.js` gives `kb_add`, `kb_attempt` and
`kb_outcome` an Activity-feed sentence with `board: false` (no refetch),
each row a link to the entry while the page is on the board; `kb_edit`,
`kb_link`, `kb_unlink`, `kb_remove`, `kb_restore` and `kb_purge` are
quiet (the PM's decision; `tests/test_feed_quiet.py` allows them as
their own entries). One thing to watch: the Inbox
scans the newest 5,000 events of its window (`inbox_feed.SCAN_MAX`), so a
very busy knowledge base could push older items out of that scan; leaving
`kb_%` out of the scan's query (as `inbox_%` already is) fixes it.

## 9. Deliberately not done

- **Entry merging and aliases** (App. D.1, D.3). Two entries about one
  problem stay two; an agent or the user edits one to point at the other.
  Merging would rewrite attempt ownership, which append-only forbids
  unless it is a recorded move; wait for a real case.
- **Entry-to-entry links** ("refines", "related"). The paper had none
  (App. F.2); task links cover the common need.
- **Recording unselected candidates.** The paper records only the chosen
  edit (§3.2); we record what was tried and checked.
- **Structured predictions** (lists of tests with fixed/missed). Free
  text with a request to make it checkable; structure can come later if
  the evaluation below shows predictions are rarely checkable.
- **Approval of agent writes, and agent removal.** By the user's choice
  agents write freely; removal stays the user's.
- **Embeddings, similarity search, FTS5, a new dependency.** No.
- **Cross-project knowledge.** One project only, by the user's choice.
- **Database-level triggers for append-only.** They would block
  `pm doctor secrets --fix`, which must rewrite a masked secret in place;
  the guarantee is the storage API plus the tests.

## 10. How to evaluate it later

The paper's controlled comparison (same start, matched budgets, with
memory, with diagnoses only, without, §3.3, Figure 6) can't be run on live
projects, but its pieces can:

1. **Record quality** (from the tables, no experiment): share of attempts
   with a prediction, with an outcome, with an outcome that cites
   evidence; share of `unknown`; corrections per outcome.
2. **Repeated failures** (the failure SIM is meant to prevent, §1,
   App. F.3): how often an attempt repeats an earlier *failed* attempt on
   the same entry without new evidence. Measure by review of a sample,
   then by text overlap.
3. **Task outcomes**: rework (runs per task) and first-pass rate
   (`pm stats`, Insights) for tasks linked to an entry, before and after
   the knowledge base, and against unlinked tasks of the same sprints.
4. **The paper's ablation, transplanted**: replay a set of past tasks
   whose entries exist, with three briefs (no knowledge, diagnosis only,
   full entries) at matched budgets, several runs each, and compare pass
   rate and runs to done. This is the only one that separates the full
   record from the diagnosis in our setting.
5. **Reads**: whether agents use `pm kb search`/`show` on demand; needs a
   read log, which this task doesn't add (open question).

## 11. Open questions

- Should the PM agent be allowed to remove (or merge) entries, given it
  curates the backlog? Today it can only edit.
- Should reads be logged (which entries a brief injected, which an agent
  opened) so that evaluation item 5 is possible?
- Should `inbox_feed` leave `kb_%` events out of its scan now, before a
  busy project hits `SCAN_MAX`?
