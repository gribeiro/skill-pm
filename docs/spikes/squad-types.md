# Spike: what a squad type is, and what stops a squad running in a project with no code

**Decision: a squad type is one short Markdown file (strict front matter, then `## Lead`, `## Worker` and `## Done when` sections), found the way task templates are found: pm's built-ins, then the user's pm home, then the repository's `.pm/templates/squads/`. A squad names its type in a project pref (no migration), and `pm squad launch` appends the type's text to the lead's system prompt, as it already appends the knowledge base, so the skill stays generic and its QA exception becomes the built-in `qa` type. Keep git as the one way work is delivered: a report, a document or a set of files goes through a branch exactly as QA's reports, the theory paper and the design notes already did; what a type changes is the checkable part that replaces "the tests pass": its own check command, its done checklist, a second agent's review pass, or the user's acceptance through the existing "Merge this?" question. A folder with no repository gets one only when the user agrees (pm offers `git init` and a first commit instead of stopping); a real no-git mode is not worth building now (36 places assume git, 7 of them hard to lift). A type can only ask for tools such as web access; the launch adds them only when the user allowed them for that squad, and otherwise refuses. First slice: the five built-in types, `--type` on squads, the type's text in the lead's prompt, a per-squad check command, web access on request, and a folder made a repository on consent, proved by a writing squad drafting a grant application in a plain folder of documents.**

Date: 2026-11-30. Task `squad-types-spike`, Sprint 20, `main` at f1be2cc. Read: `skills/pm/SKILL.md` (Squads, Supervisor mode, Squad-lead mode), `pmtool/squads.py`, `squad_runtime.py`, `squad_merge.py`, `squad_reach.py`, `squad_archive.py`, `worker_runtime.py`, `cli.py` (orient, review, recover, merge), `gitops.py`, `test_cli.py`, `qa.py`, `kb_spike.py`, `kb_setup.py`, `task_templates.py`, `needs_ask.py`, `pm_gate.py`, `plugin_trust.py`, `docs/design/squads.md`, `docs/paper/notes/`. Observed: real `pm` commands from this branch with a temp `HOME`, `PM_HOME` and `PM_DB`, in a temp folder with no git (`$T/grant`, `$T/event`) and in the same folder after `git init` (`$T/grant2`), with `PM_CLAUDE_BIN=/usr/bin/true` so no `claude` ever started; a stand-in "worker" was one commit made by hand. Paths below are shortened to `$T`. Line numbers are at f1be2cc.

## The short version

| Question | Answer |
| --- | --- |
| What a type defines | Lead text, worker text, a done checklist, what it delivers (`branch`, `document`, `decision`), how it is reviewed (`tests`, `checklist`, `agent`, `user`), an optional check command, the tools it asks for (`web`), a default scope. "Never touch" is the scope, which pm already checks. |
| Where it lives | A Markdown file in three places (built-in, pm home, repo), like task templates; the squad's choice in a project pref `squad.<name>.type`. |
| How the skill changes | One generic paragraph replaces the QA lead paragraph; the type's text reaches the lead through its system prompt. |
| What assumes git | 36 places: 21 easy, 8 medium, 7 hard to lift. With a repository made by `git init`, every one of them works today (observed); only the checks are empty. |
| No repository | Offer to make the folder a repository, with the user's consent. A real no-git mode would rewrite the 7 hard places (worktrees, review, scope check, merge, integrate, recover). |
| First slice | Built-in types, `--type`, type text in the prompt, per-squad check command, web on request, `git init` on consent; a writing squad on a grant application. |

## 1. Every place squads and workers assume a repository, a branch, a test command or a merge

"Easy" is a change in one function or a paragraph of text. "Medium" needs a decision or touches several callers. "Hard" means hard **without git**: with a repository (even one made a minute ago) it already works.

### Finding the project and the repository

| # | File, function | What it assumes | What breaks without it | How hard |
| --- | --- | --- | --- | --- |
| A1 | `cli.py` `Context.repo_root` (171) | cwd (or `--repo`) is inside a git work tree | every command that calls it exits 2: "not a git repository" | medium: one choke point, but its 21 call sites in 13 modules each need their own answer for a plain folder |
| A2 | `cli.py` `detect_project` (217) | the project is the repo's `pm.project` or the main work tree's folder name | without `-p`: "no project: pass --project NAME or run inside a git repository (looked at ...)" (observed) | easy: fall back to the folder name |
| A3 | `gitops.py` `orient` (308), `cli.py` `cmd_orient` (1600) | a repo to describe (base, dirty files, `pm/*` branches) | the skill's first step exits 2 (observed, quoted in section 5) | easy: return `git: null` and a reason; the project part needs no git |
| A4 | `SKILL.md`, "Orient first", line 141 | "Workers need a repo" | the PM stops and offers another repository | easy: text (line 142 already offers an initial commit for an empty repo) |
| A5 | `kb_setup.py` `lines` (237) | workers use a worktree and a `pm/<slug>` branch | the `setup` page states it for a folder with no git (observed) | easy |
| A6 | `task_templates.py` `project_dir` (160) | project templates sit at `<repo root>/.pm/templates/tasks` | no project templates outside a repo (built-in and user ones still work) | easy |

### Workers

| # | File, function | What it assumes | What breaks without it | How hard |
| --- | --- | --- | --- | --- |
| B1 | `SKILL.md` step 3, the worker brief (245, 246) | `git worktree add ... -b pm/<slug> <base>`, commits on the branch, `pm test <worktree>` | a worker can't start as briefed | medium: only text, but it is how every host isolates a worker |
| B2 | `worker_runtime.py` `cmd_launch` (429 to 523) | `main_worktree`, `ensure_worktree`, branch `pm/<slug>` | `pm worker launch` refuses | hard: the worktree is the isolation between parallel workers |
| B3 | `worker_runtime.py` `WORKER_TOOLS`, `allow_list` (63, 183) | Bash for git, pm and test_cmd, plus file tools | a research worker run by `pm worker launch` has no web tools | easy once C2's rule exists |
| B4 | `gc.py` `default_root` (44) | worktrees live in `~/projects/.pm-worktrees/<project>` | the user's documents are edited away from their folder until integrated | easy to change the path; whether to is a UX question (section 6) |

### Squad leads

| # | File, function | What it assumes | What breaks without it | How hard |
| --- | --- | --- | --- | --- |
| C1 | `squad_runtime.py` `_run` (803) | `cwd = ctx.repo_root()` | `pm squad launch`, even `--dry-run`, exits 2 (observed) | easy: the project's folder |
| C2 | `squad_runtime.py` `LEAD_TOOLS`, `build_argv` (107, 648) | `--tools` is a fixed list with no WebFetch or WebSearch | the theory squad's workers had no web; `--allow WebFetch` only pre-approves and can't add a tool `--tools` leaves out (from reading) | medium: the code is easy, the grant rule is the work |
| C3 | `squad_runtime.py` `_BASH_ALLOW`, `allow_list` (112, 620) | Bash for git, pm, python3 and the project's test_cmd | a type's own check command would be denied | easy |
| C4 | `squad_runtime.py` `LEAD_RULES`, `lead_rules`, `_launch` (49, 1042, 960) | one text for every lead; prompt `/pm squad-lead NAME: goal` | nowhere to put a type's instructions | easy: append the type's text as `kb_brief.inject` appends the knowledge base |
| C5 | `squads.py` `SQUAD_FIELDS`, `add_squad` (16, 121) | a squad is a goal plus repo-relative scope globs; no type | a type has nowhere to be recorded | easy: a project pref, as `qa.squad` (`qa.py` `configure`) |
| C6 | `squad_reach.py` `wake_repo`, `_is_repo_of` (305, 295) | a wake runs with `--repo` set to a git checkout of the project | a message to a stopped lead can't resume it when the last run's folder is gone | easy |
| C7 | `SKILL.md`, Squads "When" (338) | squads split along component paths with an interface between them | a writing or planning project never qualifies | easy: text |
| C8 | `squad_runtime.py` `CUT_OFF_MESSAGE`, `DEFAULT_RESUME_MESSAGE` (78, 43) | cut-off work is uncommitted changes in a worktree | resume instructions name worktrees | easy: text (follows B2) |

### Review

| # | File, function | What it assumes | What breaks without it | How hard |
| --- | --- | --- | --- | --- |
| D1 | `cli.py` `cmd_review` (1661), `gitops.py` `review` (740) | a branch; diff, merge check, test_cmd on the merge | outside git it exits 2; inside git with no test_cmd it says "no test_cmd" and checks nothing in a document (observed) | medium: the check per type is the real work |
| D2 | `cli.py` `_review_target` (1765) | the squad's `squad/<name>` branch | nothing to review against | hard |
| D3 | `cli.py` `_scope_check` (1784) | the changed files come from git's diff | the only check of "never touch" (it flagged `budget.md (no squad)` in the probe) | hard: needs a before-and-after list of files |
| D4 | `SKILL.md` step 4 checklist (264), Squad-lead "Review" (360) | "Do the tests pass?" is the checkable part | a document's review has nothing to check | easy: text, once types exist |
| D5 | `needs_ask.py` `builtin` (190) | "Merge this?": "Merge it" means `pm merge` of a branch | fine for a document; wrong words for a decision | easy |

### Tests

| # | File, function | What it assumes | What breaks without it | How hard |
| --- | --- | --- | --- | --- |
| E1 | `test_cli.py` `cmd_test` (42) | PATH is a git work tree of the project; the project has a test_cmd | "not inside a git work tree", "project 'grant2' has no test_cmd" (observed) | easy: a per-squad check command |
| E2 | `squad_merge.py` `merge_into_squad` (87), `_integrate_locked` (164); `cli.py` `_merge_into_base` (2057) | one test_cmd for the whole project | QA's scripts, the paper and plugins share one gate; a writing squad has none | medium: three call sites, the lead's allow list, `pm test` |

### Merge and integration

| # | File, function | What it assumes | What breaks without it | How hard |
| --- | --- | --- | --- | --- |
| F1 | `cli.py` `cmd_merge`, `_merge_into_base` (2010, 2052); `gitops.py` `merge_branch` (1111) | a `--no-ff` merge built aside, then a fast-forward of the base | exits 2: not a git repository (observed) | hard |
| F2 | `squad_merge.py` `merge_into_squad` (68) | `squad/<name>` and its `_squad-<name>` worktree | same | hard |
| F3 | `squad_merge.py` `cmd_integrate` (138) | a git merge of `squad/<name>` into the base | same (observed) | hard |
| F4 | `merge_train.py` `merge_lock` (279) | locks are named by target branch | no lock for a folder | medium |
| F5 | `pm_gate.py` `PM_ONLY`, rule `MERGE` | a lead's right to deliver is `pm merge --into squad/<its squad>` | a lead with no branch has no command it may use to deliver | medium |

### Recovery, history and the rest

| # | File, function | What it assumes | What breaks without it | How hard |
| --- | --- | --- | --- | --- |
| G1 | `cli.py` `cmd_recover` (1872) | work is commits ahead of the base or a dirty worktree | exits 2 when tasks are in progress; nothing tells work from no work | hard |
| G2 | `kb_spike.py` `locate`, `read_at` (592, 182) | the write-up is read from a commit | no page, a warning with `pm kb spike SLUG --from FILE`, which works | easy |
| G3 | `squad_archive.py` `_branch_item` (100) | an unmerged `squad/<name>` is an open item | archive refused (observed, section 5) | easy |
| G4 | `relations.py` (205) | `pm task relate ... duplicate` checks the branch for unmerged commits | skipped on error | easy |
| G5 | `qa.py` `build_brief`, `merge_sha` (178, 138) | QA tests merged work at a sha on the base and commits its report on a branch | QA of a non-code project names nothing to test | medium: it needs a "delivered" list that isn't a merge |
| G6 | `gitlinks.py` `repo_for` (127) | the board links a merge to a checkout | no links | easy |

**Count: 36 places; 21 easy, 8 medium (A1, B1, C2, D1, E2, F4, F5, G5), 7 hard (B2, D2, D3, F1, F2, F3, G1).** The 7 hard ones are the whole delivery path: isolation, review, the scope check, merge, integrate, recovery. That is the evidence for keeping git.

What already works with no git at all (observed with `-p grant`): `pm project set`, `pm pm claim`, `pm task add`, `pm squad add`, `pm squad which`, `pm next`, `pm status`, `pm recover` with nothing in progress, `pm run start`, `pm task move ... done`. The task store, the board's data and the knowledge base don't need a repository; only the work path does.

## 2. What "delivery" means for each kind of output

| Kind | Where it lives | What replaces "the tests pass" | Done | History and undo |
| --- | --- | --- | --- | --- |
| A merged branch (build, plugins; QA's scripts) | the base branch | the project's test_cmd on the merge, the diff, the scope check | merged into `squad/<name>`, then integrated | git: revert the merge |
| A report or document (QA's `docs/qa/sprint-N.md`, `docs/spikes/*.md`, `docs/paper/`, `docs/design/`) | files on a branch, then the base; a spike also a knowledge base page | the type's check command if any, its done checklist answered at review, a second agent's pass, the user's acceptance | merged, and accepted when the type asks the user | git, plus `kb_history` for a page |
| A set of files in a plain folder (a grant, an event plan) | the user's folder | as for a document | integrated into the folder (its main checkout) | git, once the folder is a repository (below) |
| A decision (which venue, which option) | a knowledge base page and the task's answer | the user's choice among options (`pm task ask`) | the user answered; the task moves to done with no branch | the page's history and the event log; undo is a new decision |

**Documents are already delivered as code.** Every non-code squad this project ran delivered through branches: QA's reports (`docs/qa/`, 8 sprints), the theory squad's notes and paper (`git log -- docs/paper`: eight commits, among them "Merge branch 'main' into pm/theory-evidence"), the design squad's note, mocks and screenshots (`docs/design/`, `docs/design/mocks/`). What they lacked was not a delivery mechanism; it was a checkable part. The probe in a fresh repository shows it: `pm review` printed `merge clean, no test_cmd`, `pm merge --into squad/writing` printed `no test_cmd; narrative done`, and `pm squad integrate` printed `2 commit(s), 2 file(s), no test_cmd`. The document landed and nothing looked at it.

**The checkable part, per type, in this order:**

1. **A check command** (optional): a mechanical test the type or the user names (a link checker, a word limit, `scripts/contrast_check.py` for design). It replaces the project's test_cmd for that squad's `pm test`, `pm review`, `pm merge --into` and `pm squad integrate` (E1, E2). For `build` and `qa` it is the project's test_cmd, as today.
2. **The done checklist**: the type's `## Done when` items become each task's done definition (the type names the task template its tasks start from). The lead answers each item at review and records it in the run's verdict and a comment. This is what the QA lead already does by hand ("do they check each done definition, do they pass, is every failure filed", SKILL.md line 361).
3. **A reviewer agent**: the lead files a review task for a different worker before the work is done, as the theory squad did with separate review and verification tasks (`docs/paper/notes/review.md`, `verification.md`). The knowledge base already separates a claim (the author) from an observation (someone else).
4. **The user's acceptance**: the type says the user accepts; the lead moves the task to `review` with owner `you` instead of merging, and the board asks "Merge this?" (`needs_ask.builtin`, which already names "Squad X's lead" as the one who merges). This is `auto_merge` off, for one squad.

**History and undo without git, honestly.** The choice is between two things:

| | Make the folder a repository (with consent) | A real no-git mode |
| --- | --- | --- |
| What pm does | `git init`, a `.gitignore` (`.DS_Store`, office lock files such as `~$*.docx`), a first commit of what is there | keeps its own copies: each task works in a copy of the folder; delivering copies files back after checking that neither side changed them since the copy; a snapshot per delivery to undo |
| Code | about 50 lines and one question to the user; the 36 places keep working | the 7 hard places rewritten for a second backend: isolation, review, scope check, merge, integrate, recovery; plus conflict rules for files |
| History, undo | git's, for free | pm's snapshots: as good as pm makes them |
| Costs | a hidden `.git` in the user's folder; large binaries (PDFs, scans) grow it | months of work for one kind of project; a second copy of every rule the 36 places encode |
| Risks | a repository in an iCloud or Dropbox folder synced by two machines can be corrupted; git can't merge `.docx` or `.xlsx` (two tasks on one such file conflict, and the fix is picking one side); the user's own edits make the checkout dirty and `pm merge` refuses until they are committed | every bug fixed twice; pm's own file-conflict rules, untested by years of use |

The recommendation is the first column, asked for, never done quietly: a hidden repository the user didn't ask for is a surprise in their folder, and the sync risk is theirs to take. A user who says no keeps today's behaviour (pm says it needs a repository and stops), with a clearer message.

## 3. The type model

### What a type defines

The smallest set, each with the reason it is needed:

| Field | Values | Why |
| --- | --- | --- |
| `description` | one line | `pm squad type list`, the board |
| `delivers` | `branch`, `document`, `decision` | tells the lead whether a task ends in a merge or an answer, and the board what to show |
| `review` | one or more of `tests`, `checklist`, `agent`, `user` | what replaces "the tests pass" (section 2) |
| `check` | a command, optional | the mechanical part of the review; replaces the project's test_cmd for this squad |
| `needs` | `web`, optional | tools the work can't be done without; a request, never a grant |
| `scope` | path globs, optional | the default scope; a squad's own `--scope` wins |
| `template` | a task template name, optional | the shape of the squad's tasks (`spike` for research) |
| `## Lead` | text | what the lead does differently from the generic squad lead |
| `## Worker` | text | what the lead puts in every worker's brief |
| `## Done when` | a checklist | the definition of done for the squad's tasks |

**"What it must never touch" is the scope.** A scope is already an allow-list that pm checks at review (`_scope_check`, D3: it flagged `budget.md (no squad)` in the probe), and the generic rule "change nothing outside it" is already in every worker's brief (SKILL.md line 359). A separate "forbidden" field would be a second list to keep in step with the first. The type's text says why (QA: "never fix product code").

### Where a type is stored

As task templates (`task_templates.py`, the docstring): files named `<type>.md`, later origins winning by name:

1. built-in: `pmtool/templates/squads/`;
2. the user's: `<pm home>/templates/squads/`;
3. the repository's: `.pm/templates/squads/`.

The squad's type is a project pref, `squad.<name>.type` (as `qa.enabled` and `qa.squad`, `docs/storage.md`; no migration). With no pref a squad is `build`, so every squad today keeps its behaviour. `pm squad show --json` gains `type: {name, origin, delivers, review, check, needs, digest}`; `/api/squads` gains the same for the board (`docs/design/squads.md` section 11's table gets one row: `type`, from the pref).

Front matter is strict `key: value` lines as in `task_templates.parse`: no YAML, unknown keys refused, the body must have a `## Done when` section, the file is masked when read (it is written outside pm).

### The five built-in types, and this project's squads in them

| Type | delivers | review | check | needs | Default scope | This project's case |
| --- | --- | --- | --- | --- | --- | --- |
| `build` | branch | tests | the project's test_cmd | | none (the PM sets it) | plugins; every squad before types |
| `qa` | branch (scripts and a report) | tests, checklist | the project's test_cmd | | `tests/qa/**`, `docs/qa/**`, `scripts/qa/**` | the QA squad: SKILL.md line 361 and `qa.py`'s rules move into its file |
| `design` | document | checklist, user | none by default (this project would set its contrast check) | | `docs/design/**` | the design squad: notes, mocks, screenshots at three widths in both themes, decisions listed for the user |
| `research` | document or decision | checklist, agent | none | web | `docs/research/**` | the theory squad's survey and evidence: every source opened, a verification pass by another worker |
| `writing` | document | checklist, agent, user | none | | `docs/**` | the theory squad's paper and review; the grant application |

The built-in `writing` file, as an example of the whole format:

```markdown
---
description: Writes a document people will read: drafts, a review by someone else, a final copy the user accepts.
delivers: document
review: checklist, agent, user
scope: docs/**
template: feature
---
## Lead

Each task is one document or one section. Plan a draft task, then a review
task for a different worker that depends on it, then a revision. Review the
draft against the checklist below and answer each item in the run's
verdict. When the review task and the revision are done, move the task to
review with owner you, so the user reads it before it is merged. Never
merge a document the user has not accepted.

## Worker

Write in Markdown in the paths of your squad's scope. Say where each fact
comes from. Keep a list of open questions at the end of the document
instead of guessing. Commit as you go.

## Done when

- The document answers what the task asked, in the order the reader needs.
- Every figure and claim names its source, or is listed as an open question.
- A reviewer other than the author read it and their points are answered.
- The user accepted it.
```

The QA type's text is SKILL.md line 361 nearly word for word, and its `## Done when` is `qa.build_brief`'s last line. The QA settings stay (`--qa`, `--qa-squad`, `--qa-scope`): `qa.ensure_squad` sets the new squad's type to `qa`.

### How a user defines their own, without code

`pm squad type new NAME [--from TYPE]` copies a built-in into the user's folder (or `--project` into the repo's) and prints its path; the user edits it in any editor; `pm squad type show NAME` checks it and prints what pm read; `pm squad add NAME --type NAME` uses it. The board's squad page shows the type's name with its text behind a disclosure, as the template picker shows a template's body. Editing a type on the board is left out of the first slice.

### Who may write a type, and what it can grant

A type's text is instructions an agent follows, and a type in the repository can arrive on a branch: any worker can write `.pm/templates/squads/x.md` and get it merged. So:

- **A type requests, it never grants.** `needs: web` makes the launch add WebFetch and WebSearch to the lead's `--tools` and `--allowedTools` only when the user allowed web access for that squad (a pref the user sets on the board or at a terminal; refused to agents as `pm plugin enable` is, `plugin_trust.trust_problem`). Without it, `pm squad launch` refuses: "squad research's type asks for web access, which you haven't allowed for it: allow it on the squad's page, or give the squad another type". The theory squad's silent failure becomes a refusal at launch.
- **Nothing in a type widens the launch profile.** Its `check` command is added to the Bash allow list only after the user accepted that exact file (below); `--trust`, `--allow`, `--budget` and `--max-turns` stay launch flags, never type fields. `FORBIDDEN_FLAGS` applies to everything.
- **The user accepts a non-built-in type once per version.** The first launch of a squad whose type comes from the user's folder or the repository records the file's digest (as `plugins/state.py` `digest` does for a plugin) only when the user accepts it; until then the launch refuses and the board shows "Squad X's type changed: read it and accept" in Needs you with the text. A changed file needs a new acceptance. Built-in types ship with pm and need none.
- **The PM may choose a type and propose a new one.** It may run `pm squad add --type` with any accepted type, and may write a proposed type file on a branch like any other change; that file does nothing until the user accepts it.

## 4. How the skill text changes

Today squad-lead mode is one text with a QA exception (SKILL.md line 361). Three ways to bring a type in:

1. **Pass the type's text in the launch prompt** (`lead_rules` appends it, as it appends the knowledge base): the skill keeps one generic squad-lead text and adds one paragraph: "Your squad's type: your system prompt carries its lead instructions, its done checklist, how it delivers and how it is reviewed (`pm squad show <name> --json`, `type`). Follow it where it differs from the steps below: review by its `review` list instead of only the tests, merge `--into squad/<name>` for `branch` and `document`, and for `decision` ask the user with `pm task ask` and move the task to done with no branch." The QA paragraph moves into `qa.md`.
2. Let a type replace whole sections of the skill: the skill becomes a template with holes; every type author must understand the skill; two types can contradict the same rule. No.
3. Only add to the skill: a section per built-in type. The skill grows with every type, and a user's type has no section. No.

**Recommendation: 1.** It keeps the skill generic for every project, makes a user's type equal to a built-in one, and reuses a path that already works (the knowledge base's brief is injected the same way, with the same fence). The lead's `## Worker` text reaches workers through the lead's briefs; `pm worker launch` adds it by itself, as it adds the knowledge base brief.

Other paragraphs that change with it: "Orient first" (line 141: offer to make the folder a repository instead of stopping), Squads "When" (line 338: a squad may also split by kind of work, a writing or research squad next to the build), step 4's checklist (line 264: "Does it pass the checks its type names?"), the squad-lead "Review" (line 360). `README_AGENTS.md` gets a "Squad types" section.

## 5. A project with no repository, step by step

The case: a user keeps a grant application in a plain folder of Markdown and Word files, opens Claude Code there and types `/pm Write the grant application`.

**What happens today** (`$T/grant` and `$T/event`, no git):

1. The skill's step 0 runs `pm pm claim --json`: exit 2, `{"error": "no project: pass --project NAME or run inside a git repository (looked at /private$T/event)"}`. `pm recover --json` and `pm squad list --json` give the same.
2. `pm orient --json`: exit 2, `{"error": "git rev-parse --show-toplevel failed (exit 128): not a git repository: /private$T/grant"}`.
3. The skill (line 141) says: say so, offer to work on a repo the user names; "Workers need a repo". The PM stops. That is where every user without code ends today.
4. If a PM went on with `-p grant` (the skill doesn't say to): `pm project set`, `pm pm claim`, `pm task add`, `pm squad add writing --scope "docs/**"`, `pm squad which docs/narrative.md` (`writing`), `pm next`, `pm status`, `pm run start` and `pm task move ... done` all work. Then:
   - `pm squad launch writing --dry-run`: `pm: error: git rev-parse --show-toplevel failed (exit 128): not a git repository: /private$T/grant`; the same for `pm review`, `pm merge`, `pm merge --into squad/writing`, `pm squad integrate` and `pm gc`;
   - `pm test`: `pm: error: not inside a git work tree: /private$T/grant`;
   - `pm squad archive writing`: ``pm: error: squad writing was not archived: 1 thing is still open: squad/writing couldn't be checked against the base: pm knows no checkout of the project. Archive it anyway with `pm squad archive writing --yes` (a running lead is stopped first; the rest is recorded on the archive event)``;
   - the `setup` page says "Repository: not known yet (run `pm project set` inside the repository)" and "Workers: each task in its own worktree `~/projects/.pm-worktrees/grant/<slug>` on branch `pm/<slug>`".

**The same folder after `git init` and one commit** (`$T/grant2`, a stand-in worker's commit on `pm/narrative` adding `docs/narrative.md` and a stray `budget.md`): `pm orient` works; `pm squad launch writing --dry-run` prints the full `claude` command line with the lead's rules; `pm test` says `project 'grant2' has no test_cmd`; `pm review narrative` says `1 commit(s), 2 file(s), merge clean, no test_cmd` and `warning: 1 file(s) outside squad writing's scope: budget.md (no squad)`; `pm merge narrative --into squad/writing` creates the branch and its worktree and merges with `no test_cmd`; `pm squad integrate writing` merges into `main` with `no test_cmd`. The whole path runs; nothing reads the document.

**What has to be true for a squad to run from start to finish:**

1. pm finds the project from the folder (A2) and `pm orient` answers without a repository, saying there is none (A3).
2. The skill asks the user, once, whether to make the folder a repository (pm keeps the history there; a hidden `.git` folder; the sync warning when the folder is in iCloud or Dropbox). On yes, `pm project init-repo` (user-run, or the PM after the user's answer) makes it with a `.gitignore` and a first commit. On no, pm stops as today with a plain message.
3. The squad has a type (`writing`), its text reaches the lead (C4), and its tasks start from the type's template with its done checklist.
4. Its review has a checkable part: the checklist answered at review, a review task for another worker, the user's acceptance on the board before the merge.
5. If it is a research squad, web access is allowed for it, or the launch refuses (C2).
6. The user doesn't edit the same files in the folder while the squad works, or commits their edits first: the main checkout must be clean for `pm squad integrate` to move it (SKILL.md, Merging details). This is the sharpest edge for a folder people also work in by hand (section 6).
7. The documents are text (Markdown). A squad that must deliver `.docx` works on Markdown and converts at the end; two tasks never edit one binary file.

## 6. The smallest end-to-end slice, what it leaves out, risks, and decisions for the user

### The slice

One real non-code example: a writing squad drafts a grant application (a call text, a narrative, a budget justification, a one-page summary) in a plain folder of Markdown documents that starts with no repository. It is done when the user accepted all four documents on the board, they are in the folder's `main`, every task's checklist was answered in its review, each draft was reviewed by a worker other than its author, and the report lists what broke. It runs on the built-in `writing` type, `git init` on the user's consent, the type's text in the lead's prompt, user acceptance before merge, and no check command (the type has none).

Deliberately left out: a real no-git mode; editing types on the board; types for squads that change the project's own code differently from `build`; a type for a team of people (a type is for agents); per-type knowledge base pages beyond what spikes already do; converting to `.docx`; any change to how the supervisor integrates; the masker.

### Risks and what reading could not settle

- **Not verified, from reading only:** that `claude --tools` limits the built-in tools so that `--allow WebFetch` cannot add one (C2). Settle it with one `--dry-run` and one cheap real launch in the follow-up's test, with the user's go-ahead.
- **Not verified:** whether a worker started by a headless lead with the Agent tool inherits the lead's tool set. The theory squad's experience says its workers had no web; whether adding the tools to the lead is enough for its workers is a guess until the follow-up runs it.
- **Not verified:** how the board and `pm serve` behave for a project with no repository (I did not start a server: the live board is on 8765).
- **Risk: a dirty folder.** A user who keeps editing their documents makes the main checkout dirty, and every integrate refuses. pm must never commit or stash the user's changes on its own (SKILL.md, Autonomy rules). The slice will show how often this bites.
- **Risk: sync services.** A repository inside an iCloud or Dropbox folder can be corrupted by two machines syncing it. pm should name the risk when it offers `git init`, and can detect the common folders by path.
- **Risk: a type is a prompt-injection surface.** A repository type arrives on a branch. The digest acceptance stops a changed file from reaching a lead unseen, but the user must actually read it; the board must show the whole text, not a summary.
- **Risk: checklists answered by the author.** A lead answering its own worker's checklist is a claim, not an observation. The `agent` review kind exists for this; types that skip it get the weaker guarantee, which is what spikes have today.

### Decisions for the user

1. **A folder with no repository.**
   - *Offer to make it a repository, with consent* (recommended): about one task of work; git's history and undo; the user carries the sync and dirty-folder risks above.
   - *Make it a repository quietly*: no question asked; the same code; the user finds a `.git` folder they didn't ask for.
   - *Build a real no-git mode*: the 7 hard places twice; months; only worth it if most users of pm have no repository.
2. **Who accepts a type that isn't built in.**
   - *The user, once per version of the file* (recommended): one Needs you item per new or changed type; a squad waits until it is accepted.
   - *Trust repository types like the rest of the repository*: no extra step; a merged branch can change what every lead of that type is told.
3. **Where work happens for a plain folder.**
   - *Worktrees under `~/projects/.pm-worktrees/`, as for code* (recommended for the slice): nothing new; the user sees documents in their folder only after integration.
   - *Workers write in the folder itself, one task at a time*: the user sees work as it happens; no parallel workers and no review before it lands, so the `user` review kind loses its meaning.

## Follow-up tasks

In dependency order; each a worker can finish and check.

1. **`squad-types-files`: type files and `pm squad type list|show|new`.** The loader (three origins, strict front matter, masked body, `## Done when` required), the five built-in files, the commands. Done when: `pm squad type list` shows the five built-ins with their origin; a user file overrides a built-in by name; a file with an unknown key or no `## Done when` is listed as broken and never used; `tests/test_squad_types.py` covers these; no migration.
2. **`squad-type-on-squads`: `--type` on squads, and the type in the lead's prompt.** `pm squad add|update --type` (pref `squad.<name>.type`, default `build`), `type` in `pm squad show --json` and `/api/squads`, `lead_rules` appends the type's text fenced as the knowledge base is, `pm worker launch` appends its `## Worker` text, `qa.ensure_squad` sets `qa`. Depends on 1. Done when: `pm squad launch NAME --dry-run` for a `writing` squad shows the type's lead text in `--append-system-prompt`, a `build` squad's command line is unchanged byte for byte, and the QA squad shows `type: qa`.
3. **`squad-type-checks`: the type's check command and review kinds.** `check` replaces the project's test_cmd for that squad in `pm test`, `pm review`, `pm merge --into` and `pm squad integrate`, and joins the lead's allow list; `pm review` prints the type's checklist; review kind `user` makes the lead's merge refuse until the user accepted ("Merge this?"). Depends on 2. Done when: tests show a squad's check command run (and the project's not) on each of the four paths, a failing check refuses the merge with its output, and a `user` squad's `pm merge --into` refuses a task the user hasn't accepted.
4. **`squad-type-grants`: web access on request.** `needs: web` adds WebFetch and WebSearch to `--tools` and `--allowedTools` only with the user's grant for that squad (refused to agents, as plugin trust); otherwise the launch refuses with the reason; non-built-in types accepted by digest. Depends on 2. Done when: `--dry-run` shows the web tools only with the grant, an agent's attempt to grant is refused, a changed type file refuses the launch until accepted again, and one cheap real launch (the user's go-ahead first) confirms a lead's worker can fetch a page.
5. **`folder-init-repo`: a folder with no repository.** `pm orient` answers with `git: null` and a reason; the project comes from the folder's name; `pm project init-repo` makes the repository (`.gitignore`, first commit) and names the sync risk for iCloud and Dropbox paths; the skill's "Not a git repo" bullet asks the user instead of stopping. Done when: in a temp folder with no git, `pm orient --json` exits 0 with `git: null`, `pm project init-repo` makes a repository whose first commit holds the folder's files, and nothing runs `git init` without that command.
6. **`squad-types-skill`: the skill text.** The generic "Your squad's type" paragraph, the QA paragraph moved into `qa.md`, Squads "When", step 4's checklist, Orient first; README_AGENTS.md's "Squad types" section. Depends on 2, 3 and 5. Done when: SKILL.md has no type-specific paragraph left in squad-lead mode, `tests/test_skill*.py` pin the new paragraph, and the QA squad's next launch reads the same rules from its type.
7. **`squads-page-type`: the type on the Squads page.** A type badge on each row and the type's text behind a disclosure on the squad's page, following `docs/design/squads.md` (a row in section 11's table). Depends on 2. Done when: the board shows each squad's type at 390, 1024 and 1440 px in both themes with no overflow, and the disclosure is keyboard operable.
8. **`grant-dogfood`: the real non-code example.** A writing squad on a grant application in a plain folder, from no repository to four accepted documents on `main`, with real leads (budget agreed with the user first). Depends on 3, 4, 5 and 6. Done when: `docs/squad-types-dogfood.md` reports each step's command and result, the four documents are in the folder's `main`, each task's checklist answer and reviewer are on record, and every problem found is in triage.
