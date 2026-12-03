# Plugin suggestions

pm can notice work your project keeps doing by hand and offer to have a
plugin built for it. You see the offers on the Insights page, under the
findings, in a section called **Suggested plugins**, and in a terminal
with `pm insights plugins`. Nothing is built, filed or turned on until you
say yes.

This page is for users. The design and every rule behind it are in
[`docs/spikes/plugin-suggestions.md`](spikes/plugin-suggestions.md); how a
plugin is written is in [`docs/plugins/authoring.md`](plugins/authoring.md).
What it found on this project's own history is in
[`docs/qa/plugin-suggestions-here.md`](qa/plugin-suggestions-here.md).

## What it looks at

Only your project's own records in pm's database, on this computer:

- **Tasks**: their slugs and the text of their details (the briefs).
- **The knowledge base**: problems and the attempts recorded on them.
- **QA bugs**: grouped by area (their labels, else their parent task).
- **Your requests** to the PM.

pm counts repetition from those records. It also reads task templates
and follows the test command within the local repository to avoid
suggesting steps the project already covers. Detection runs locally
without a model or network access.

It leaves out text pm writes itself (the QA briefs, the task templates,
the knowledge base brief added to every worker's brief), tasks labelled
`qa`, tasks closed as duplicates, and the task a suggestion filed (so
choosing Create never makes a suggestion look more repeated).

## What counts as repetition

Six kinds of repetition appear in the suggestions.

| What repeats | When it is suggested |
|---|---|
| A task filed again and again: the same slug with a different number (`board-leftovers-2`, `-3`, ...) | in 3 or more sprints |
| The same step, word for word, written into briefs (8 words or more) | in 5 or more briefs over 3 or more sprints, and not already in a convention page |
| A script under `scripts/` or `tests/` used as a step | in 5 or more briefs over 3 or more sprints, excluding scripts already run by the project's test command |
| A problem that keeps coming back | 5 or more attempts for one knowledge base problem, spanning at least 3 sprints or coming from at least 5 distinct tasks. For a QA bug area, 5 or more bugs over at least 3 sprints |
| Triage items filed again and again | 5 or more items from the same source over 3 or more sprints, grouped by text before the first colon. Case and spacing are ignored, and duplicates count |
| The same request asked again | 3 or more requests that share most of their words, on 3 or more days |

Two rules apply to all of them:

- **Sprints are the clock.** Repetition is counted in occurrences and in
  sprints, never in hours or days. A suggestion needs at least one
  occurrence in the last 5 sprints that started: something you stopped
  doing is not suggested. A done task in a sprint that has yet to start
  counts in the sprint when it last moved to Done.
- **Enough history first.** A project with fewer than 5 closed sprints or
  30 done tasks gets no suggestion, and one line saying why.

The evidence shows the count behind each suggestion, such as “used as a
step in 7 briefs over 6 sprints”, “5 attempts from 5 tasks”, or “5 triage
items over 4 sprints (2 closed as duplicates)”.

pm counts a script once per brief that uses its literal path as the
means of a step, unless the brief directly asks to build or edit that
script. The rule looks for run instructions, results such as “screenshots
from `scripts/probe_shots.py`”, checks or retakes that say “with” or
“using”, a parenthetical path after a check or pass, or an instruction to
reuse the script, including by import. A done definition can use any of
these forms. Bare paths in file lists, plain bug reports, and references
to another script as a neighbor do not supply a step. The rule reads
wording in the brief. It cannot tell whether the script ran, determine
which files a task actually changed, or recognize nicknames and uses
worded outside those patterns.

The test-command exclusion follows up to three levels of literal calls
in repository files of up to 256 KiB. It reads root-relative shell
commands and literal Python `subprocess` argument lists. Paths assembled
at runtime or relative to a changed working directory are outside that
rule.

Each suggestion says what kind of plugin it would be: a **command**, a
**check** (something that can stop a merge until its evidence is there),
a **board panel**, or **not a plugin** at all: a step that only needs to
be in every brief is offered as a convention page in the knowledge base.
A recurring knowledge base problem also gets a convention draft when every
counted attempt was recorded as worked. The draft starts with the diagnosis
and up to five successful changes. Other problems are offered as checks.
The outcomes are a heuristic for choosing the format.

## What it never does without your yes

- It never files a task, writes a page, builds, installs or turns on a
  plugin by itself.
- Only you answer a suggestion. The PM and every other agent can read the
  suggestions but are refused when they try to answer one ("only the user
  answers a plugin suggestion").
- A plugin built from a suggestion never runs until you enable it, in a
  terminal, yourself.

## Your three answers

Each suggestion has three buttons (or `pm insights plugins answer ID
create|later|never` in a terminal; the ID is shown by `pm insights
plugins`):

- **Create it.** One confirmation shows exactly what it files: one task
  for the PM, named `plugin-NAME`, in the backlog at P2 with the labels
  `from-user` and `plugin` and no sprint, so the PM plans it like any
  other task. Its brief tells the worker what to build, from the evidence,
  in your repository's `.pm/plugins/NAME/`, and never to install or
  enable it. For a step that only needs a convention page, Create opens
  the page's draft instead, and the page is written when you confirm it.
- **Not now.** Hides it. It comes back after 5 more sprints have started,
  or sooner if the count grows by half (and by at least 3).
- **Never suggest this again.** Hides it for good, however often the work
  repeats later.

**Undo** appears right after you answer, and every answer stays under
**Show answered**, each with its own Undo (`pm insights plugins answer ID
undo` in a terminal). Undo takes your answer back; the suggestion shows
again if it still counts. Undoing a Create does not delete the task it
filed: close or remove that task yourself if you no longer want it.

## Turning a suggestion down for good

Choose **Never suggest this again**, on the page or with `pm insights
plugins answer ID never`. That is the whole of it: a Never is kept as an
event in pm's database, it is not affected by turning the knowledge base
off, and it does not expire. If you change your mind, find it under Show
answered and press Undo.

If a whole area of the project is off limits (for example work you have
frozen), tag a knowledge base page with `frozen` and the area's name as
another tag (a page tagged `convention`, `frozen` and `masking` freezes
`masking`): nothing about that area is suggested.

## When the plugin arrives

The PM gives the task to a worker, who builds the plugin and commits it
under `.pm/plugins/NAME/`. When the PM merges that task:

- pm records that the plugin **arrived**. The Activity feed says "The
  plugin NAME arrived; it is not enabled", the merge says how to read it,
  and the Insights row says "Arrived, not enabled".
- It arrives **disabled**. pm reads only its manifest during the merge;
  none of its code is run or imported, and nothing is registered. It is
  listed as `available` by `pm plugin list`.
- **Settings > Plugins from suggestions** lists every arrived plugin you
  have not enabled yet, with its task, its kind, the command to enable it
  and a link to the suggestion's evidence.

## Reading and enabling it

1. Read the folder `.pm/plugins/NAME/` in your repository: the manifest
   `pm-plugin.json` says what it provides, `plugin.py` is all of its
   code. The task's Code section on the board links the merged change,
   and `pm plugin info NAME` prints what it provides.
2. In a terminal in the repository, run `pm plugin enable NAME`. Only you
   can: pm refuses any agent and any command that does not come from a
   terminal. Enabling pins the folder's contents; if the plugin changes
   later, it stops until you enable it again.
3. `pm plugin doctor` checks it loads. The Insights row then says
   "Enabled on DATE".

To stop it: `pm plugin disable NAME` (or remove the folder). To run pm
with no plugin at all for one command: `pm --no-plugins ...`.

## From another device

When the board is open on your network (`pm serve --lan`, see
[`docs/lan.md`](lan.md)), a phone or another computer can see the
suggestions and their evidence but not answer them: the buttons are not
shown there, and pm refuses an answer that does not come from the
computer running the board. Answer on that computer, or in its terminal.
