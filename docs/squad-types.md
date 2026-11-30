# Squad types

A squad type says what kind of work a squad does: what its lead does,
what goes into every worker's brief, when a task is done, what the work
delivers and how it is reviewed. A squad that writes code is reviewed by
its tests; a squad that writes a grant application, researches a question
or designs a page needs other checks: a checklist, a second reader, your
acceptance. The decision and its reasons are in
[docs/spikes/squad-types.md](spikes/squad-types.md).

A type is one short Markdown file. You read it, copy it and edit it like
a task template (`pm template`).

## The five built-in types

| Type | Delivers | Reviewed by | Asks for | Default scope | For |
| --- | --- | --- | --- | --- | --- |
| `build` | branch | tests | | | changing code or files, checked by the project's tests: what every squad does today |
| `qa` | branch | tests, checklist | | `tests/qa/**`, `docs/qa/**`, `scripts/qa/**` | testing delivered work and reporting it; every problem filed as a task, product code never changed |
| `design` | document | checklist, user | | `docs/design/**` | a design note, mocks and screenshots, looked at before delivery, with the choices left for you |
| `research` | document | checklist, agent | web | `docs/research/**` | answering a question from sources: each opened and cited, claims attributed, what couldn't be verified said plainly, a second worker checking the sources |
| `writing` | document | checklist, agent, user | | `docs/**` | a document drafted against a brief, reviewed by a different worker, and accepted by you |

`pm squad type list` lists them with where each comes from, and
`pm squad type show NAME` prints a whole file, its path and its digest.

## Making your own

```sh
pm squad type new grant --from writing   # copies writing.md to your pm home as grant.md
pm squad type show grant                 # checks it and prints what pm read
```

`pm squad type new NAME` copies a type's file byte for byte into
`<pm home>/templates/squads/NAME.md` (with `--in-repo`, into the
repository's `.pm/templates/squads/`) and prints the path; edit it in any
editor. Without `--from` it copies the built-in of the same name, or
`build`. It never overwrites a file.

Types are found in three places, the later winning by name: the
built-ins that ship with pm, your pm home's `templates/squads/`, and the
repository's `.pm/templates/squads/`. So a `writing.md` of your own
replaces the built-in `writing` everywhere, and a repository's replaces
yours in that repository; `pm squad type list` says which one wins.

## The file

```markdown
---
description: Plans an event: a date, a venue and a budget the user agrees to.
delivers: document
review: checklist, user
check: python3 scripts/check_budget.py
needs: web
scope: plans/**, notes/*.md
template: feature
---
## Lead

What the lead does differently from the generic squad lead.

## Worker

What the lead puts in every worker's brief.

## Done when

- One item per line, each one the lead can answer yes or no with evidence.
```

- `description` (required): one line, at most 200 characters.
- `delivers` (required): `branch`, `document` or `decision`.
- `review` (required): one or more of `tests`, `checklist`, `agent`
  (a second worker's pass), `user` (your acceptance), separated by commas.
- `check`: a command that checks the work. pm stores it and shows it;
  reading a type never runs it.
- `needs`: tools the work can't be done without; only `web` today. A type
  asks; it never grants.
- `scope`: default path globs for the squad, repository-relative,
  separated by commas.
- `template`: the task template the squad's tasks start from; it must
  exist (`pm template list`).
- Then exactly three sections, in this order: `## Lead`, `## Worker` and
  `## Done when`, none of them empty. Inside a section use `###` headings
  or smaller. `## Done when` is a checklist: each item a line starting
  with `- `.

A type file is instructions an agent will follow, so pm guesses nothing.
A file with an unknown, repeated or empty key, a bad value, a missing,
repeated, misplaced or empty section, a Done when that isn't a checklist,
a heading or text outside the sections, a code fence never closed, an
invisible or control character (they can hide text from you), more than
32 KB, or a name that isn't a plain slug (lowercase letters, digits and
dashes) is refused, with one sentence naming the file and the line. Its
name is then broken: `pm squad type list` shows it as broken and pm never
falls back to the file it would have replaced.

Each type has a digest, `sha256:` of the file's exact bytes: change one
byte and it changes. It is how pm will know that the type you accepted is
the one a squad uses.

## Not built yet

- Squads don't use types yet: there is no `--type` on `pm squad add`, and
  no type's text reaches a lead or a worker. That is the next step.
- Accepting a type that isn't built in (once per version of the file, by
  its digest), the `check` command replacing the project's test command,
  the review kinds, and web access for `needs: web` come after it.
- No editing of types on the board.
