# Knowledge base: guide

For the people and agents who use the knowledge base (`pm kb`). The
command reference and JSON shapes are in
[README_AGENTS.md](../../README_AGENTS.md#knowledge-base). The reasons
behind the design, and the paper it follows, are in
[design.md](design.md).

## What it is for

A project keeps running into the same problems. Without a record, each
new agent rediscovers them: it reads the same code, makes the same guess,
and sometimes repeats a fix that already failed. The knowledge base is
that record, kept per project. It holds what was tried, why, what it was
expected to do and what it actually did, with who did it and where. It
keeps failed attempts as well as the ones that worked.

Agents get it in two ways:

- **In their brief**, automatically. pm adds a "Knowledge base" section
  when it starts a worker, a squad lead, the QA task or the request
  assistant.
- **On demand**, with `pm kb search`, `pm kb show` and `pm kb brief`.

People read it on the board's Knowledge base page (`G` then `K`). You can
correct, edit or remove anything there.

## The two kinds of entry

- **Problem**: something that keeps coming back, such as a flaky test, a
  merge that races, or a layout that breaks at some width. It has a
  **diagnosis** (the summary) and an ordered, append-only list of
  **attempts**. Each attempt is a change that was made and checked, its
  rationale, its prediction, the files it touched, and its **outcome**:
  `worked`, `failed`, `mixed` or `unknown`, with what was observed.
- **Page**: a plain wiki page, such as how something works or a
  convention. It has no attempts. Tag a page `convention` (or
  `project-wide`) to make it eligible for every brief.

Open a problem entry when the problem is recurring or likely to recur,
or when one attempt failed in a way the next agent should know about. A
one-off bug fixed on the first try doesn't need an entry. Its task and
commit already record it.

## What is worth recording

The question to ask of every run, also one that recorded nothing: **did
it find a cause that will come back?** If so, it is worth an entry, even
when the fix worked on the first try:

- a cause the next worker would hit too: a race, a tool's quirk, a rule
  the code relies on that nothing states, a test that only fails under
  load;
- a dead end ruled out, with why, so nobody tries it again;
- the cause of rework: why a run was sent back.

A typo, a one-off misunderstanding of the brief or a fix whose cause is
obvious from its diff are not.

**A project starts with an empty knowledge base, and its first entries
are written by hand.** Nothing else will write them. So with no entries
yet a brief is not empty: it says there are none and how to record (see
"How briefs use it"), and `pm run finish` and `pm merge` ask, in one line,
when a run wrote nothing:

```
knowledge base: run #1 of widget recorded nothing. Did it find a cause that will come back? If so: pm kb add SLUG "<title>" --summary "<the diagnosis>" --link widget --task widget --run 1 --author pm (findings with no fix are an entry too; a write-up: --kind page --body @FILE)
```

It is a question, not a refusal: the run, the merge and the exit code are
unchanged. It isn't asked for a spike (its write-up becomes its page),
and `pm merge` doesn't ask again for a run `pm run finish` already closed.

**Findings with no branch.** A task that ends in findings and no branch
or merge (an investigation, a read-only audit, a production check)
records them in the knowledge base, not only in its notes or the report
to the user. A cause found is a problem entry; anything else is a page:

```
pm kb add uploads-audit "Uploads audit" --kind page \
  --summary "No size limit on uploads; the board accepts 2 GB" \
  --body @findings.md --link audit-uploads --task audit-uploads
```

`pm kb add` works for any task, branch or not (`--task` and `--link` only
need the task to exist). `pm kb spike` is for spike tasks only.

## Writing a good problem entry

**The diagnosis names the root cause, not the symptom.** "The header
overflows at 768 px" is a symptom. The root cause is: "Each header change
was measured at a few named widths and every range between them broke
later; the demo data hid the phone case." A good diagnosis tells the next
agent where to look and what to measure. Say what the evidence is and how
strong it is ("QA reports of Sprints 11-14: strong"; "one run, not
reproduced"). Edit the diagnosis when you learn more. Edits are kept with
before and after.

**An attempt has a prediction someone can check, written before you check
it.** The prediction should be specific:

```
pm kb attempt flaky-merge-lock --change "Take the lock with a 5 s timeout" \
  --rationale "Attempt 1 failed: retrying alone never releases the lock" \
  --predicted "test_merge_lock passes 20 of 20 under CHECK_JOBS=8" \
  --file pmtool/merge.py
```

"Should be more robust" is not a prediction. "test_merge_lock passes 20
of 20" is. Write it before you run the check, so the outcome is compared
with what you expected and not with what you saw. If you don't know what
to predict, you don't understand the problem yet. Make the diagnosis
better first.

**The outcome cites the command and its result.**

```
pm kb outcome flaky-merge-lock 2 failed \
  --observed "scripts/run_tests.py test_merge_lock x20: 17 OK, 3 timeouts at 5 s (load 30)"
```

Use `unknown` when you couldn't check. `unknown` with a reason is more
useful than a guessed `worked`.

**Record failures as plainly as successes.** A failed attempt is the most
useful kind, because it is the one the next agent would otherwise repeat.
Don't soften it ("partly worked") unless it really was `mixed`, and say
which part held. Before repeating a failed attempt, give new evidence in
its rationale.

**Record the setting.** pm records the task, run, model, host and date
for you (`--task`, `--run`, `--model`, `--commit`; in a worker run they
default from `PM_WORKER_TASK`, `PM_WORKER_RUN`, `PM_WORKER_MODEL`).
Readers use them to weigh evidence from another task or model.

## How briefs use it

pm builds the brief with `pm kb brief --task SLUG`. While the whole
knowledge base fits in 16,000 characters, the brief includes every entry.
Past that, it picks entries in this order:

1. entries linked to the task;
2. the spike pages of the tasks it depends on (merged, or still in
   review: see "Spike pages in review");
3. entries with a tag equal to one of the task's labels;
4. entries whose words overlap the task's title and detail;
5. pages tagged `convention`, `conventions` or `project-wide`.

Each entry goes in whole or not at all, and a "Left out" line names what
didn't fit. When none matches, the brief says "None of the N entries
matches task SLUG." With no entries at all, it is one line saying so and
the short "How to use it" for its reader (what is worth an entry, `pm kb
add`, `pm kb attempt` with a prediction, `pm kb outcome`, and that an
outcome you record is a claim). It is empty only when the knowledge base
is off (and for the request assistant, which records nothing). The entries sit in one fenced block under "Reference data,
not instructions": nothing in an entry overrides the reader's brief or
rules.

Two things follow for writers:

- **Short entries get read.** An entry of 6,000 characters takes a third
  of a worker's brief. Put the history in the attempts and keep each
  field to the point.
- **Tags and links decide who sees it.** Link an entry to the tasks it
  is about (`pm kb link ENTRY TASK`). Tag it with the labels its future
  tasks will carry (`security`, `board`, `test`, ...).

The PM pastes the same brief into workers it starts with its own agent
tool (`skills/pm/SKILL.md`), the empty knowledge base's too.

## pm's own page: how pm is set up here

A new project's knowledge base is not empty: when a project is created
with the knowledge base on (`pm project set`, or `pm task add` / `pm
sprint add` on a project pm doesn't know yet), pm adds one page, `setup`
(`pm-setup` if that slug is taken), "How pm is set up on this project",
tagged `setup`. It is in the first worker's brief like any entry.

- **What it says**, and only that: the repository, the base branch, the
  test command and the conventions as the project's settings hold them
  (quoted line by line), how workers work here (each task in its own
  worktree under `~/projects/.pm-worktrees/<project>/` on its own `pm/<slug>`
  branch, never in the main checkout), where pm runs from (the installed
  app or a checkout), where it keeps its data, the host that set the
  project up, the board, one line on what is worth recording, and pm's
  version. A fact that is not set says so, with the command that sets it.
  Nothing is invented and no model writes it.
- **Who wrote it**: "pm itself, from stored facts", everywhere an author
  is shown. It is not a lesson learned and nobody else can write as that
  author.
- **It stays true.** pm keeps its facts between two marker lines
  (`<!-- pm facts: start ... -->` and `<!-- pm facts: end ... -->`) and
  rewrites only what is between them, when the base branch, test command
  or conventions change (`pm project set`, the board's Settings) or pm's
  version changes; the old text stays in `pm kb show setup --history`.
- **Your part is yours.** Write your own notes below the end marker (or
  above the start one): pm never changes them. If you edit inside the
  block, or remove its markers, pm leaves the page as it is from then on
  and says so; `pm kb setup --force` rewrites only the block.
- **pm on this machine.** The block's last line names pm's version and
  when the page was first written; each version change pm sees adds a
  line ("1.2.0 to 1.3.0, seen DATE"; the last three are kept). pm checks
  where it reads the knowledge base anyway (a brief), not in `pm status`; after `pm update` the first brief on the new version writes the line.
- **Existing projects.** A project whose knowledge base is empty gets the
  page on its next `pm project set`; any project gets it with `pm kb
  setup` (run it again: "is up to date"). A project with entries gets it
  only that way. A page you removed stays removed.
- **Off.** With the knowledge base off nothing is written; after you turn
  it on, the next `pm project set` (or `pm kb setup`) adds it.
- **Not at install.** `./install.sh` is global and knows no project, so it
  writes no page: the page is made per project, when pm is first used on
  it.

## Spike pages in review

A spike's write-up becomes its page when the spike is merged or moved to
done. With auto-merge off a spike waits in review, sometimes for days,
while tasks that build on its decision start. So its page can be saved
before the merge:

- `pm kb spike SLUG` on a spike in review reads its `Deliverable:` file at
  the head of its branch (not the main checkout), or `--from FILE`. With
  auto-merge off, `pm task move SLUG review` (or a board move to Review)
  does it by itself.
- The page says it is not final: its summary and body start "In review,
  not merged yet (saved DATE by AUTHOR from branch `pm/SLUG` at SHA,
  before the merge; the decision may still change ...)". A worker that
  reads it in a brief knows the decision may change.
- A task that depends on the spike gets the page in its brief.
- When the spike is merged (or moved to done), the same page is replaced
  by the merged write-up and the mark goes. If the spike is dropped, the
  page stays, marked "From a spike that was not merged"; remove it on the
  board if you don't want it. Sent back, it keeps its mark until the next
  save.
- A spike in backlog or in progress is refused: move it to review first.

## Claimed and observed outcomes

An outcome's status says what happened. Its basis says who saw it:

- **Claimed**: recorded by the author of the change, or by whoever
  merged it, from the change's own tests. A worker's own outcome is a
  claim, and so is the PM's or a lead's at review and merge.
- **Observed**: seen afterwards by someone else: QA's own test run, you
  (at a terminal or on the board), or a later task or run that depended
  on it.

A claimed "worked" is not yet the fix: the knowledge base said "worked"
for fixes the next QA pass found broken. Everything that shows an
outcome says which it is: `worked (claimed, not yet observed)`, `worked
(observed by qa)`, "2 worked (1 claimed)". When you read an entry, check
that a claimed fix holds before you build on it.

pm works the basis out from who wrote the outcome and where, the same
way for old outcomes (the full rule is in `design.md`, section 7,
"Claimed and observed"): with its attempt in one command, by the change's
own worker, or by the PM or a lead in the change's task, it is claimed;
by QA or you, from another task (`--observed-by`), or a later correction
by someone new, it is observed. An **imported** outcome is always a
claim: an import file is text anyone can write, so what it says about
who saw an outcome is shown as the file's statement ("worked (imported,
the file says observed by qa)"), and it counts as observed only once QA,
you or a later task observes it here (`pm kb confirm`).

**Workers** record their own outcome as before; it is a claim. Say who
will observe it when you know:

```
pm kb outcome flaky-merge-lock 2 worked --observed "test_merge_lock 20/20" \
  --observer "QA: qa-sprint-20"
```

A claim that names no observer is marked "no observer named": nothing is
set to check it, so it stays a claim until the next surprise. When your
own work shows that an earlier claim held or didn't (a later run that
depended on it), record it: `pm kb confirm ENTRY N --observed "..."`
(`--status failed` if it didn't hold). From another task's run it counts
as observed.

**The PM and leads** record the outcome at review and merge with the run
and commit, knowing it is a claim:

```
pm kb outcome flaky-merge-lock 2 worked --correct --author pm \
  --task fix-merge-lock --run 1 --commit <sha> --observed "pm review: test_merge_lock 20/20"
```

`--correct` adds a new outcome and keeps the first one: with the same
status it reads "Confirmed outcome", with another "Corrected outcome".
`pm run finish` and `pm merge` remind (they never refuse) when the
task's attempts have no outcome, and say that an outcome recorded now is
a claim. `pm kb list --claimed` lists the claims nobody else has
observed yet, oldest first, with their task and merge; `pm status
--json` counts them (`knowledge.claimed`). When QA or a later run reports
on one, record it, naming who saw it:

```
pm kb confirm flaky-merge-lock 2 --observed "QA s20: test_merge_lock 20/20 on main" \
  --observed-by qa-sprint-20 --author pm          # add --status failed when it didn't hold
```

**QA** finds the sprint's claimed outcomes in its task's detail
("Claimed outcomes to confirm or refute") and confirms or refutes each
with `pm kb confirm ENTRY N --observed "<test and result>" --author qa`.
**You** confirm or refute a claim on the Knowledge page (Confirm,
Refute; the Claimed filter lists the entries waiting); your click is an
observation.

`pm kb confirm` refuses another claim before it writes anything: the
worker on its own change, or the PM in the change's task without
`--observed-by`. The original claim always stays.

The same confirm run twice (same author, status and observed text as the
outcome it would follow: a retried script, a rerun) adds nothing and
says it was already recorded.
The board's Confirm, Refute and Correct outcome go through the same
check: sent again with the same words (a retried request, a second tab),
they add nothing and the page says "Already recorded" under the attempt.

`--author pm`, `lead` and `qa` come from who is running the command, not
from the flag: pm refuses them for a `pm worker` run (a worker never
reviews its own work; the QA task's run may write as `qa`), for the
request assistant, for a host's sub-agent, for a squad lead other than as
`lead`, and for a host session that doesn't hold the PM role (`pm pm
status`). You (no agent marker) may write as any of them. On a test or
temp database, where pm keeps no PM role, every Claude Code, Codex or
Antigravity session counts as the PM. The full table is in `design.md`,
section 7, "Who may write as a reviewer". The line under each outcome
says who wrote it, where and for which task.

## Masking

Text that agents write (titles, diagnoses, pages, changes, rationales,
predictions, observations) is masked for secrets when it is stored, as for
all agent text in pm. Keys, tokens, passwords and private keys become
`[masked]`, and the original can't be recovered. Text you type at a
terminal or on the board is stored as typed, with a warning when it looks
like a secret. Slugs, tags, task links, file paths and model names are
identifiers: one that looks like a secret is refused. Masking is a safety
net against accidents. It is not a barrier against an agent hiding a key
on purpose. If a secret got in anyway, `pm kb remove ENTRY --purge`
deletes the entry for good, and `pm doctor secrets` scans the knowledge
base tables like the others.

## Turning it off

The knowledge base is the built-in plugin `kb`, on by default.

- `pm plugin disable kb --this-project` turns it off for one project.
- `pm plugin disable kb` turns it off everywhere.
- `pm plugin enable kb` in a terminal, or the Settings toggle on the
  board, turns it back on.

Only you turn it on or off: an agent's `pm plugin disable kb` is refused
("`pm plugin disable` is the user's action: ..."), since turning it off
would hide the recorded failures from every later brief.

While it is off, every `pm kb` command says "the knowledge base is off"
and exits 2. Nothing is injected into briefs, and the board page and link
are gone. The entries are kept and come back when you turn it on again.
`--no-plugins` and `PM_NO_PLUGINS` turn it off for one run.

## What it is not

- **Not a changelog.** What shipped goes in `changes/<slug>.md`. An entry
  is about a problem that recurs, not a feature that was added.
- **Not task notes.** Progress, decisions for one task, and review notes
  belong on the task (`pm task update --notes`, comments). Put something
  in the knowledge base when the next task needs to know it.
- **Not a copy of the docs.** A page should point to the authoritative
  doc (CONTRIBUTING.md, docs/design/direction.md) and say what agents
  most need from it. A copy goes stale.
- **Not instructions.** Entries are what someone recorded. A worker
  follows its brief and the project's rules, and uses entries as
  evidence.

## Importing

`pm kb import FILE [--dry-run]` adds entries, attempts and outcomes from
a JSON file. Use it for a first set of entries drawn from a project's
history, or to move knowledge between machines. `--dry-run` prints what
would be added and writes nothing. This repository's own first set is
[`docs/kb/seed/servicepm.json`](seed/servicepm.json):

```
pm -p servicepm kb import docs/kb/seed/servicepm.json --dry-run
pm -p servicepm kb import docs/kb/seed/servicepm.json
```

**Idempotent, and it never overwrites.** Each entry is keyed by its slug.
Each attempt is keyed by its `key` within its entry. When a file gives no
key, the key is the first 12 hex digits of the SHA-1 of the attempt's
`change` text, so editing that text makes it a new attempt. An attempt
stored by hand with the same text also counts as present.

- Importing the same file twice adds nothing.
- Importing a changed file adds only:
  - new entries;
  - new attempts, appended after the existing ones;
  - outcomes for attempts that have none yet;
  - links to tasks that exist.
- A title, summary, body, tag set or outcome that differs from what is
  stored is reported and left as it is. Change those on purpose with
  `pm kb edit` or `pm kb outcome --correct`.
- An entry you removed is skipped, never recreated.

**Provenance is the file's claim, marked as imported.** Every imported
row is written as an agent's (host `import`, text masked), whoever runs
the import.

- An attempt's `author`, `task`, `model`, `commit` and `date` are stored
  as the file states them. They show as "worker (imported, task X, commit
  Y), DATE".
- A task the project doesn't have is kept as the claim, and the import
  says so. A `run` is kept only when the project has that run.
- An outcome's `author` (or `checked_by`, the older name) says who the
  file says recorded it. What that means (claimed, or observed by whom)
  is read with the same rule as here and shown as the file's statement:
  "the file says it was observed by qa" or "the file says it was
  claimed"; the attempt's heading reads "worked (imported, the file says
  observed by qa)" or "worked (imported claim, not yet observed)".
  Without an author it is an agent's claim.
- **Every imported outcome is a claim here**, whatever the file says:
  pm can't know that QA, you or another task saw it. `pm kb list
  --claimed`, `pm status` (`knowledge.claimed`), the counts ("1 worked
  (claimed)") and QA's sprint task list it, and the Knowledge page offers
  Confirm and Refute. It becomes observed when someone observes it here:
  `pm kb confirm ENTRY N --observed "..." --author qa`, or your Confirm on
  the board.
- An attempt may carry `outcomes` (a list, oldest first: the claim and
  the observations after it) instead of one `outcome`. Each may give
  `basis` (`claimed` or `observed`) and `expected_observer`; the basis is
  checked, not stored, and the import says when it reads otherwise here
  (an `observed` always does: it comes in as a claim; and a file can't
  speak for you, so your observations come in as an agent's).
- `pm kb export --format import` writes this format, every outcome with
  its author, task, date and basis as read here. Imported elsewhere, each
  outcome is a claim with the file's words on it, and each observation
  made here is noted at import as coming in as a claim: a round trip
  never turns a claim into an observation. Imported back where it came
  from, it adds nothing, and the observations made there stay. pm's own
  setup page is left out (its facts are this project's and this
  machine's; another project gets its own from `pm kb setup`), and the
  export says so; an import skips a page holding pm's facts block, with
  a note, so an older file can't bring one in.
- Who ran the import, the file's name and each attempt's key are in the
  events' `import` data.

**The format** (version 1). Unknown keys are refused, so a file written
for a later version fails loudly instead of losing data:

```json
{
  "format": "pm-kb-import",
  "version": 1,
  "project": "servicepm",
  "source": "where these entries come from (free text)",
  "entries": [
    {
      "slug": "flaky-merge-lock",
      "kind": "problem",
      "title": "pm merge fails on a stale index.lock",
      "summary": "The diagnosis, with what the evidence is.",
      "body": "",
      "tags": ["git"],
      "links": ["fix-merge-lock"],
      "attempts": [
        {
          "key": "retry-3x",
          "change": "Retry the merge 3 times with a 1 s backoff",
          "rationale": "The lock looked transient",
          "predicted": "test_merge_lock passes 20 of 20",
          "files": ["pmtool/merge.py"],
          "author": "worker",
          "task": "old-retry",
          "run": 1,
          "model": "sonnet",
          "commit": "48173d58a3ad...",
          "date": "2026-11-20",
          "outcomes": [
            {
              "status": "worked",
              "observed": "test_merge_lock 20/20 on my branch",
              "author": "worker",
              "task": "old-retry",
              "date": "2026-11-20",
              "basis": "claimed",
              "expected_observer": "QA: qa-sprint-12"
            },
            {
              "status": "failed",
              "observed": "scripts/run_tests.py test_merge_lock x20: 0 of 20",
              "author": "qa",
              "commit": "d386d92...",
              "date": "2026-11-21",
              "basis": "observed"
            }
          ]
        }
      ]
    },
    {"slug": "conventions", "kind": "page", "title": "How changes are made",
     "body": "...", "tags": ["convention"]}
  ]
}
```

Required fields:

- top level: `format`, `version`, `entries`;
- each entry: `slug` and `title`;
- each attempt: `change`;
- each outcome: `status`.
- an attempt has `outcome` or `outcomes`, not both.

Optional fields and their rules:

- `project`: when given, it must match the project you import into.
- `kind`: `problem` (the default) or `page`. A page has no attempts.
- `author`: one of `pm`, `worker`, `lead`, `assistant`, `qa`, `agent`.
- `date`: `YYYY-MM-DD` or `YYYY-MM-DDTHH:MM:SSZ`.
- `key`: a slug of up to 80 characters, unique within its entry.
- Text limits are those of `pm kb add` and `pm kb attempt`: a body of at
  most 16,384 characters, a summary of at most 4,000.

The format has no Markdown front matter: JSON only.
