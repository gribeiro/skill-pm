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
2. entries with a tag equal to one of the task's labels;
3. entries whose words overlap the task's title and detail;
4. pages tagged `convention`, `conventions` or `project-wide`.

Each entry goes in whole or not at all, and a "Left out" line names what
didn't fit. The entries sit in one fenced block under "Reference data,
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
tool (`skills/pm/SKILL.md`).

## Self-reported and checked outcomes

An outcome is **self-reported** when the agent that made the attempt
recorded it. It is **checked at review** when the PM, a squad lead, QA or
you recorded it (author `pm`, `lead`, `qa` or `you`). The PM records or
confirms outcomes after `pm review`/`pm merge`, with the run and commit:

```
pm kb outcome flaky-merge-lock 2 worked --correct --author pm \
  --task fix-merge-lock --run 1 --commit <sha> --observed "pm review: test_merge_lock 20/20"
```

`--correct` adds a new outcome and keeps the first one. With the same
status it reads "Confirmed outcome"; with a different status it reads
"Corrected outcome". `pm kb show`, the briefs and the board's Knowledge
page use the same words. `pm run finish` and `pm merge` remind (they
never refuse) when the task's attempts have no outcome.

`--author pm`, `lead` and `qa` come from who is running the command, not
from the flag: pm refuses them for a `pm worker` run (a worker never
reviews its own work; the QA task's run may write as `qa`), for the
request assistant, for a host's sub-agent, for a squad lead other than as
`lead`, and for a host session that doesn't hold the PM role (`pm pm
status`). You (no agent marker) may write as any of them. On a test or
temp database, where pm keeps no PM role, every Claude Code, Codex or
Antigravity session counts as the PM. The full table is in `design.md`,
section 7, "Who checked it". The label is still a guide for the reader:
the line under each outcome says who wrote it, where and for which task.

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
- An outcome counts as checked only when the file says who checked it
  (`checked_by`: `pm`, `lead` or `qa`). It then reads "the file says qa
  checked it". Without `checked_by` it reads "not checked at review", so
  an imported outcome never looks like one checked here.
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
          "outcome": {
            "status": "failed",
            "observed": "scripts/run_tests.py test_merge_lock x20: 0 of 20",
            "checked_by": "qa",
            "commit": "d386d92...",
            "date": "2026-11-21"
          }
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

Optional fields and their rules:

- `project`: when given, it must match the project you import into.
- `kind`: `problem` (the default) or `page`. A page has no attempts.
- `author`: one of `pm`, `worker`, `lead`, `assistant`, `qa`, `agent`.
- `date`: `YYYY-MM-DD` or `YYYY-MM-DDTHH:MM:SSZ`.
- `key`: a slug of up to 80 characters, unique within its entry.
- Text limits are those of `pm kb add` and `pm kb attempt`: a body of at
  most 16,384 characters, a summary of at most 4,000.

The format has no Markdown front matter: JSON only.
