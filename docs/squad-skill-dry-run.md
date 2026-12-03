# Dry run: `/pm` supervisor and squad-lead modes on a two-squad toy repo

Date: 2026-11-26. `bin/pm` from the `pm/squad-skill` worktree. This follows the
*Squads* section of `skills/pm/SKILL.md` literally, with one difference: no real
leads were launched (`pm squad launch --dry-run` only), so both leads and their
workers were played by hand, one command per step, exactly as the skill tells a
headless lead to work (one command per Bash call, `git -C` instead of `cd`).

## Setup

- `$T` is a temp dir. `PM_DB=$T/pm.db` and `PM_HOME=$T/home`; the real
  `~/.claude/pm/pm.db` was never touched.
- Toy repo `$T/squadtoy` (project `squadtoy`, base `main`), one commit:
  `api/app.py` (`health()`), `api/__init__.py`, `web/index.js`, `test_api.py`,
  `.gitignore` (`__pycache__/`). `test_cmd` = `python3 -m unittest -q`.
- Squads: `api` owns `api/**` and `test_api.py`; `web` owns `web/**`.
- Worker worktrees and the two integration worktrees landed under
  `~/projects/.pm-worktrees/squadtoy/` (the CLI's fixed root) and were removed
  afterwards.
- Text output is shown (the skill uses `--json`; the JSON fields the skill
  relies on, `summary.out_of_scope` and friends, are shown once). File edits
  made by the "workers" (`printf ... >> file`) are left out of the transcript.

## What it covered

1. Supervisor: orient, brief, sprint, two squads with scopes (`pm squad which`
   checks), one task per squad, `pm status --squads`, `pm squad launch --dry-run`
   with the default (`broad`) profile and with `--trust tight --allow`.
2. Lead api: `pm next --squad api`, worker run, `pm review`, `pm merge --into squad/api`.
3. Lead web: the worker also edits `api/app.py`; `pm review` flags it
   (`out_of_scope: ["api/app.py"]`, owner squad api); sent back (`run finish
   --outcome failed`), follow-up reverts it, review clean, `pm merge --into squad/web`.
4. Escalation, cross-squad: lead web adds a supervisor-level task
   `web-xs-banner-text` (owner `pm`, no squad) and a squad task depending on it.
   The supervisor sees it in the `(supervisor)` row and `pm next --squad -`,
   creates `api-banner-text` in squad api and makes the escalation depend on it.
   Lead api does the task; its merge into `squad/api` conflicts (see gap 2) and
   is resolved in the worker's worktree. The supervisor integrates api and web,
   then closes the escalation, and only then is web's dependent task ready.
5. Escalation, in-progress: lead web blocks its task with owner `pm` and the
   question in `notes`; it shows in `pm status --squads` (as "needs you"); the
   supervisor answers in notes and moves it back to `backlog`; the lead finishes
   it; the supervisor integrates web again.
6. `pm squad integrate` refusing when there is nothing new; `pm squad resume
   --dry-run` refusing for a never-launched squad; sprint close; `pm gc`.

## CLI bugs and gaps found (not fixed here; workarounds are in the skill)

1. **`pm recover` is project-wide.** It lists, and with `--apply` resets, the
   `in_progress` tasks of every squad, including a task whose worker started
   seconds ago and has no branch yet. In an earlier pass, with both squads'
   tasks just started, `pm recover` printed
   `reset: api-version (pm/api-version: no branch)` and
   `reset: web-banner (pm/web-banner: no branch)`. A lead (or the supervisor)
   running `--apply` would knock the other squads' live tasks back to backlog.
   The default `pm squad resume` prompt also says "run pm recover".
   *Workaround (skill, step 0):* with squads, never `--apply`; move only your own
   tasks back with `pm task move <slug> backlog`. *Fix idea:* `pm recover --squad NAME|-`.
2. **`pm review` checks against the base, not the squad branch.** For
   `api-banner-text` it reported "merge clean" against `main`, then
   `pm merge api-banner-text --into squad/api` refused with a conflict in
   `api/app.py` (both tasks appended to it; `api-version` was already in
   `squad/api`). Its tests also ran on the base merge. *Workaround (skill,
   squad-lead Review/Merge):* on that refusal, `git -C <worker worktree> merge
   squad/<name>`, resolve, commit, merge again; `pm merge --into` runs `test_cmd`
   in the integration worktree, so the squad-branch test result comes from there.
   *Fix idea:* `pm review --against squad/NAME` (or default to it for squad tasks).
3. **A cross-squad dependency is met before its code is in the base.** A task
   counts as `done` as soon as it is merged into `squad/<owner>`, so anything
   depending on it directly becomes ready while the code is only on that squad's
   branch; a worker branching from the base won't have it. *Workaround (skill,
   supervisor step 5):* the waiting task depends on a supervisor-level
   escalation task, which depends on the provider's task; the supervisor
   integrates the provider squad first and only then moves the escalation to
   `done` (shown in the transcript: `web-banner-live` became ready only after that).
4. **`--trust` help text is wrong.** `pm squad launch --help` / `resume --help`
   say "default tight", but the code (and README) default to `broad`; the
   dry-run argv without `--trust` includes `Bash(python3 *)`. The skill states
   `broad` is the default.
5. **"needs you" includes supervisor escalations.** `pm status --squads` counts
   every `blocked` task as "needs you", also one with owner `pm` that is waiting
   on the supervisor, not the user. *Workaround (skill):* the supervisor treats
   blocked squad tasks with owner `pm` as its own escalations; owner `you` is the user.
6. **`pm squad resume` can't be dry-run before a real launch** (`launch --dry-run`
   records no session): "squad 'api' has no lead session to resume". Expected,
   noted in the skill (step 7).
7. Minor, not squad-specific: the sprint retro printed `Rework: none` while
   `pm stats` reported 40% rework (2 tasks with a failed run then an ok run).
   The retro seems to count only review-to-backlog moves.

Not tested here: real headless leads (permission denials, `pm squad ps|logs|stop`
against a live pid), a dirty main checkout during `pm squad integrate`, and
`pm squad integrate` conflicts.

## Transcript

```text
# --- Supervisor: orient and plan

$ pm orient
repo: $T/squadtoy
base: main  current: main  commits: yes
dirty: 0 file(s)
project squadtoy: not in the DB

$ pm recover
pm: error: unknown project 'squadtoy' (create it with `pm project set` or `pm task add`)
[exit 2]

$ pm project set --goal 'Toy app: version + banner text in api, status banner in web' --base main --test-cmd 'python3 -m unittest -q'
project: squadtoy
  goal: Toy app: version + banner text in api, status banner in web
  base: main
  test_cmd: python3 -m unittest -q
  max_workers: 6
  worker_model: opus
  prefers_pr: no
  auto_merge: yes
  auto_push: no
  updated: 2026-11-26T05:03:04Z

$ pm sprint add 'Sprint 1' --goal 'version endpoint and banner, end to end'
added sprint Sprint 1 (planned): version endpoint and banner, end to end

$ pm sprint start 'Sprint 1'
started Sprint 1 (active): version endpoint and banner, end to end

# --- Supervisor: split into squads

$ pm squad add api --goal 'HTTP API under api/' --scope 'api/**' test_api.py
added squad api  (idle; max 3 workers; opus)  HTTP API under api/

$ pm squad add web --goal 'Web front end under web/' --scope 'web/**'
added squad web  (idle; max 3 workers; opus)  Web front end under web/

$ pm squad which api/app.py
api

$ pm squad which web/banner.js
web

$ pm squad which .gitignore
(supervisor)

# --- Supervisor: seed first-sprint tasks per squad

$ pm task add api-version 'Add version endpoint' --squad api --priority P1 --detail 'api/app.py: version() returns 1; a test in test_api.py; python3 -m unittest -q passes'
added [P1] api-version  Add version endpoint  (pm; sprint: Sprint 1; squad: api)

$ pm task add web-banner 'Show status banner' --squad web --priority P1 --detail 'web/banner.js exports banner() returning ok; only web/ changes'
added [P1] web-banner  Show status banner  (pm; sprint: Sprint 1; squad: web)

$ pm status --squads
squadtoy squads (2), Sprint 1:
  api [idle]: 0 blocked, 0 review, 0 in progress, 1 backlog, 0 done; 1 ready
  web [idle]: 0 blocked, 0 review, 0 in progress, 1 backlog, 0 done; 1 ready
  (supervisor): 0 blocked, 0 review, 0 in progress, 0 backlog, 0 done; 0 ready

# --- Supervisor: launch leads (dry run only)

$ pm squad launch api --dry-run
claude -p '/pm squad-lead api: HTTP API under api/' --session-id 4f359838-e745-4b06-83da-a85cb5d180d5 --name squad-squadtoy-api --model opus --max-turns 400 --output-format stream-json --verbose --permission-mode dontAsk --strict-mcp-config --tools Bash,Read,Write,Edit,Glob,Grep,Agent,Skill,ListAgents,SendMessage,TaskStop --allowedTools 'Bash(git *)' 'Bash(python3 *)' 'Bash(pm *)' 'Bash(python3 -m unittest -q*)' Read Write Edit Glob Grep Agent Skill ListAgents SendMessage TaskStop

$ pm squad launch web --trust tight --allow 'Bash(npm *)' --dry-run
claude -p '/pm squad-lead web: Web front end under web/' --session-id 8abc50ac-e121-46d5-9f35-4dcc5e4dd35b --name squad-squadtoy-web --model opus --max-turns 400 --output-format stream-json --verbose --permission-mode dontAsk --strict-mcp-config --tools Bash,Read,Write,Edit,Glob,Grep,Agent,Skill,ListAgents,SendMessage,TaskStop --allowedTools 'Bash(git *)' 'Bash(pm *)' 'Bash(python3 -m unittest -q*)' Read Write Edit Glob Grep Agent Skill ListAgents SendMessage TaskStop 'Bash(npm *)'

$ pm squad ps
api  (idle)
web  (idle)

# --- Lead api (played by hand): pick up and start a worker

$ pm squad show api
squad: api
  status: idle  max_workers: 3  worker_model: opus
  goal: HTTP API under api/
  scope: api/**, test_api.py
  created: 2026-11-26T05:03:04Z  updated: 2026-11-26T05:03:04Z
  api [idle]: 0 blocked, 0 review, 0 in progress, 1 backlog, 0 done; 1 ready
  tasks:
    [P1] api-version  Add version endpoint  (pm; backlog; squad: api)

$ pm next --squad api
Sprint 1:
[P1] api-version  Add version endpoint  (pm; squad: api)

$ pm task move api-version in_progress --owner worker --branch pm/api-version
moved [P1] api-version  Add version endpoint  (worker; in_progress; pm/api-version; squad: api)

$ pm run start api-version --model opus
started run #1 on api-version

# --- Lead web (played by hand): pick up and start a worker

$ pm next --squad web
Sprint 1:
[P1] web-banner  Show status banner  (pm; squad: web)

$ pm task move web-banner in_progress --owner worker --branch pm/web-banner
moved [P1] web-banner  Show status banner  (worker; in_progress; pm/web-banner; squad: web)

$ pm run start web-banner --model opus
started run #1 on web-banner

# --- Workers (played by hand): commit on pm/<slug>; the web worker also edits api/app.py

$ git -C $T/squadtoy worktree add ~/projects/.pm-worktrees/squadtoy/api-version -b pm/api-version main
Preparing worktree (new branch 'pm/api-version')
HEAD is now at b77ed2b toy: api and web

$ git -C ~/projects/.pm-worktrees/squadtoy/api-version commit -qam 'api: version endpoint'

$ git -C $T/squadtoy worktree add ~/projects/.pm-worktrees/squadtoy/web-banner -b pm/web-banner main
Preparing worktree (new branch 'pm/web-banner')
HEAD is now at b77ed2b toy: api and web

$ git -C ~/projects/.pm-worktrees/squadtoy/web-banner add -A

$ git -C ~/projects/.pm-worktrees/squadtoy/web-banner commit -qm 'web: banner (plus an api helper)'

# --- Lead api: review and merge into squad/api

$ pm review api-version
review pm/api-version vs main: 1 commit(s), 2 file(s), merge clean, tests passed on merge (rc 0, 0.129s)
  434f0fa api: version endpoint
api/app.py  | 4 ++++
 test_api.py | 4 ++++
 2 files changed, 8 insertions(+)

$ git diff main...pm/api-version --stat
 api/app.py  | 4 ++++
 test_api.py | 4 ++++
 2 files changed, 8 insertions(+)

$ pm run finish api-version --outcome ok --verdict 'version endpoint, tests pass'
finished run #1 on api-version: ok in 1s

$ pm merge api-version --into squad/api
created squad/api from main
created integration worktree ~/projects/.pm-worktrees/squadtoy/_squad-api
merged pm/api-version into squad/api (37dee10) in ~/projects/.pm-worktrees/squadtoy/_squad-api, tests passed (0.077s); api-version done
removed worktree ~/projects/.pm-worktrees/squadtoy/api-version

# --- Lead web: review flags out-of-scope; send it back

$ pm review web-banner
review pm/web-banner vs main: 1 commit(s), 2 file(s), merge clean, tests passed on merge (rc 0, 0.13s)
  f6343e0 web: banner (plus an api helper)
api/app.py    | 4 ++++
 web/banner.js | 1 +
 2 files changed, 5 insertions(+)
warning: 1 file(s) outside the scope of squad web:
  api/app.py (squad api)

$ pm review web-banner --no-tests --json | python3 -c 'import json,sys; s=json.load(sys.stdin)["summary"]; print({k: s[k] for k in ("squad", "out_of_scope", "merge_clean")})'
{'squad': 'web', 'out_of_scope': ['api/app.py'], 'merge_clean': True}

$ pm run finish web-banner --outcome failed --verdict 'changed api/app.py, owned by squad api'
finished run #1 on web-banner: failed in 1s

$ pm run start web-banner --model opus --note 'revert api/app.py, keep the change inside web/'
started run #2 on web-banner

$ git -C ~/projects/.pm-worktrees/squadtoy/web-banner checkout main -- api/app.py

$ git -C ~/projects/.pm-worktrees/squadtoy/web-banner commit -qm 'web: keep banner inside web/'

$ pm review web-banner
review pm/web-banner vs main: 2 commit(s), 1 file(s), merge clean, tests passed on merge (rc 0, 0.118s)
  edc20ed web: keep banner inside web/
  f6343e0 web: banner (plus an api helper)
web/banner.js | 1 +
 1 file changed, 1 insertion(+)

$ pm run finish web-banner --outcome ok --verdict 'banner only, in scope'
finished run #2 on web-banner: ok in 0s

$ pm merge web-banner --into squad/web
created squad/web from main
created integration worktree ~/projects/.pm-worktrees/squadtoy/_squad-web
merged pm/web-banner into squad/web (6bb1ab5) in ~/projects/.pm-worktrees/squadtoy/_squad-web, tests passed (0.062s); web-banner done
removed worktree ~/projects/.pm-worktrees/squadtoy/web-banner

# --- Lead web: escalate a cross-squad need through the DB

$ pm task add web-xs-banner-text 'web needs banner_text() from api' --owner pm --priority P1 --detail 'From squad web: web/banner.js should show api.app.banner_text(); api/app.py is in squad api. Options: (a) api adds banner_text(), (b) web hard-codes the text.'
added [P1] web-xs-banner-text  web needs banner_text() from api  (pm; sprint: Sprint 1)

$ pm task add web-banner-live 'Banner shows the api text' --squad web --priority P1 --dep web-xs-banner-text --detail 'web/banner.js uses the api text'
added [P1] web-banner-live  Banner shows the api text  (pm; deps: web-xs-banner-text; sprint: Sprint 1; squad: web)

$ pm next --squad web
Sprint 1:
no ready tasks

# --- Supervisor: see and route the escalation

$ pm status --squads
squadtoy squads (2), Sprint 1:
  api [idle]: 0 blocked, 0 review, 0 in progress, 0 backlog, 1 done; 0 ready
  web [idle]: 0 blocked, 0 review, 0 in progress, 1 backlog, 1 done; 0 ready
  (supervisor): 0 blocked, 0 review, 0 in progress, 1 backlog, 0 done; 1 ready

$ pm next --squad -
Sprint 1:
[P1] web-xs-banner-text  web needs banner_text() from api  (pm)

$ pm task add api-banner-text 'Add banner_text() for web' --squad api --priority P1 --detail 'api/app.py: banner_text() returns "all systems go"; test in test_api.py'
added [P1] api-banner-text  Add banner_text() for web  (pm; sprint: Sprint 1; squad: api)

$ pm task update web-xs-banner-text --deps api-banner-text --notes 'Supervisor: option (a); squad api does it in api-banner-text, then I integrate api'
updated [P1] web-xs-banner-text  web needs banner_text() from api  (pm; backlog; deps: api-banner-text; sprint: Sprint 1)

$ pm next --squad -
Sprint 1:
no ready tasks

# --- Lead api: do the routed task

$ pm next --squad api
Sprint 1:
[P1] api-banner-text  Add banner_text() for web  (pm; squad: api)

$ pm task move api-banner-text in_progress --owner worker --branch pm/api-banner-text
moved [P1] api-banner-text  Add banner_text() for web  (worker; in_progress; pm/api-banner-text; squad: api)

$ pm run start api-banner-text --model opus
started run #1 on api-banner-text

$ git -C $T/squadtoy worktree add ~/projects/.pm-worktrees/squadtoy/api-banner-text -b pm/api-banner-text main
Preparing worktree (new branch 'pm/api-banner-text')
HEAD is now at b77ed2b toy: api and web

$ git -C ~/projects/.pm-worktrees/squadtoy/api-banner-text commit -qam 'api: banner_text for web'

$ pm review api-banner-text
review pm/api-banner-text vs main: 1 commit(s), 1 file(s), merge clean, tests passed on merge (rc 0, 0.081s)
  8351191 api: banner_text for web
api/app.py | 4 ++++
 1 file changed, 4 insertions(+)

$ pm run finish api-banner-text --outcome ok --verdict 'in scope'
finished run #1 on api-banner-text: ok in 1s

$ pm merge api-banner-text --into squad/api
pm: error: merging pm/api-banner-text into squad/api would conflict in: api/app.py
[exit 2]

# --- Lead api: resolve the conflict with squad/api in the worker's worktree

$ git -C ~/projects/.pm-worktrees/squadtoy/api-banner-text merge squad/api
Auto-merging api/app.py
CONFLICT (content): Merge conflict in api/app.py
Automatic merge failed; fix conflicts and then commit the result.
[exit 1]

(kept both additions in api/app.py)

$ git -C ~/projects/.pm-worktrees/squadtoy/api-banner-text commit -qam 'Merge squad/api into pm/api-banner-text'

$ pm merge api-banner-text --into squad/api
merged pm/api-banner-text into squad/api (8ccacb7) in ~/projects/.pm-worktrees/squadtoy/_squad-api, tests passed (0.043s); api-banner-text done
removed worktree ~/projects/.pm-worktrees/squadtoy/api-banner-text

# --- Supervisor: integrate both squads, then release the escalation

$ pm status --squads
squadtoy squads (2), Sprint 1:
  api [idle]: 0 blocked, 0 review, 0 in progress, 0 backlog, 2 done; 0 ready
  web [idle]: 0 blocked, 0 review, 0 in progress, 1 backlog, 1 done; 0 ready
  (supervisor): 0 blocked, 0 review, 0 in progress, 1 backlog, 0 done; 1 ready

$ pm next --squad -
Sprint 1:
[P1] web-xs-banner-text  web needs banner_text() from api  (pm; deps: api-banner-text)

$ git status --short

$ pm squad integrate api
integrated squad/api into main (66eb76c): 5 commit(s), 2 file(s), tests passed (0.043s); squad/api kept

$ pm squad integrate web
integrated squad/web into main (4dd5620): 3 commit(s), 1 file(s), tests passed (0.041s); squad/web kept

$ pm task move web-xs-banner-text done --note 'api-banner-text integrated into main'
moved [P1] web-xs-banner-text  web needs banner_text() from api  (pm; done; deps: api-banner-text)

$ pm next --squad web
Sprint 1:
[P1] web-banner-live  Banner shows the api text  (pm; deps: web-xs-banner-text; squad: web)

$ pm squad integrate web
pm: error: squad/web has no commits that are not on main; nothing to integrate
[exit 2]

$ git log --oneline --graph -14
*   4dd5620 Merge squad/web into main
|\  
| *   6bb1ab5 Merge pm/web-banner into squad/web: Show status banner
| |\  
| | * edc20ed web: keep banner inside web/
| | * f6343e0 web: banner (plus an api helper)
| |/  
* |   66eb76c Merge squad/api into main
|\ \  
| |/  
|/|   
| *   8ccacb7 Merge pm/api-banner-text into squad/api: Add banner_text() for web
| |\  
| | *   cc8132c Merge squad/api into pm/api-banner-text
| | |\  
| | |/  
| |/|   
| * | 37dee10 Merge pm/api-version into squad/api: Add version endpoint
|/| | 
| * | 434f0fa api: version endpoint
|/ /  
| * 8351191 api: banner_text for web
|/  
* b77ed2b toy: api and web

$ pm squad ps
api  (idle)
web  (idle)

$ pm squad resume api --dry-run
pm: error: squad 'api' has no lead session to resume; use `pm squad launch`
[exit 2]

$ pm status --squads
squadtoy squads (2), Sprint 1:
  api [idle]: 0 blocked, 0 review, 0 in progress, 0 backlog, 2 done; 0 ready
  web [idle]: 0 blocked, 0 review, 0 in progress, 1 backlog, 1 done; 1 ready
  (supervisor): 0 blocked, 0 review, 0 in progress, 0 backlog, 1 done; 0 ready

# --- Lead web: dependent task, blocked mid-way, then finished

$ pm task move web-banner-live in_progress --owner worker --branch pm/web-banner-live
moved [P1] web-banner-live  Banner shows the api text  (worker; in_progress; pm/web-banner-live; deps: web-xs-banner-text; squad: web)

$ pm run start web-banner-live --model opus
started run #1 on web-banner-live

$ git -C $T/squadtoy worktree add ~/projects/.pm-worktrees/squadtoy/web-banner-live -b pm/web-banner-live main
Preparing worktree (new branch 'pm/web-banner-live')
HEAD is now at 4dd5620 Merge squad/web into main

$ pm run finish web-banner-live --outcome failed --verdict 'needs a decision on the banner wording'
finished run #1 on web-banner-live: failed in 0s

$ pm task move web-banner-live blocked --owner pm
moved [P1] web-banner-live  Banner shows the api text  (pm; blocked; pm/web-banner-live; deps: web-xs-banner-text; squad: web)

$ pm task update web-banner-live --notes 'waiting on supervisor: show the api text verbatim or upper-case it?'
updated [P1] web-banner-live  Banner shows the api text  (pm; blocked; pm/web-banner-live; deps: web-xs-banner-text; sprint: Sprint 1; squad: web)

$ pm status --squads
squadtoy squads (2), Sprint 1:
  web [idle]: 1 blocked, 0 review, 0 in progress, 0 backlog, 1 done; 0 ready; needs you 1 (web-banner-live)
  api [idle]: 0 blocked, 0 review, 0 in progress, 0 backlog, 2 done; 0 ready
  (supervisor): 0 blocked, 0 review, 0 in progress, 0 backlog, 1 done; 0 ready

# --- Supervisor: answer and unblock

$ pm task update web-banner-live --notes 'Supervisor: verbatim'
updated [P1] web-banner-live  Banner shows the api text  (pm; blocked; pm/web-banner-live; deps: web-xs-banner-text; sprint: Sprint 1; squad: web)

$ pm task move web-banner-live backlog --owner pm
moved [P1] web-banner-live  Banner shows the api text  (pm; backlog; pm/web-banner-live; deps: web-xs-banner-text; squad: web)

# --- Lead web: restart, review, merge; supervisor integrates

$ pm next --squad web
Sprint 1:
[P1] web-banner-live  Banner shows the api text  (pm; pm/web-banner-live; deps: web-xs-banner-text; squad: web)

$ pm task move web-banner-live in_progress --owner worker --branch pm/web-banner-live
moved [P1] web-banner-live  Banner shows the api text  (worker; in_progress; pm/web-banner-live; deps: web-xs-banner-text; squad: web)

$ pm run start web-banner-live --model opus --note 'verbatim text'
started run #2 on web-banner-live

$ git -C ~/projects/.pm-worktrees/squadtoy/web-banner-live commit -qam 'web: banner shows the api text'

$ pm review web-banner-live
review pm/web-banner-live vs main: 1 commit(s), 1 file(s), merge clean, tests passed on merge (rc 0, 0.079s)
  c6189c5 web: banner shows the api text
web/banner.js | 2 +-
 1 file changed, 1 insertion(+), 1 deletion(-)

$ pm run finish web-banner-live --outcome ok --verdict 'in scope'
finished run #2 on web-banner-live: ok in 0s

$ pm merge web-banner-live --into squad/web
merged pm/web-banner-live into squad/web (4ce9a05) in ~/projects/.pm-worktrees/squadtoy/_squad-web, tests passed (0.039s); web-banner-live done
removed worktree ~/projects/.pm-worktrees/squadtoy/web-banner-live

$ pm squad integrate web
integrated squad/web into main (eefd137): 2 commit(s), 1 file(s), tests passed (0.037s); squad/web kept

$ pm status --squads
squadtoy squads (2), Sprint 1:
  api [idle]: 0 blocked, 0 review, 0 in progress, 0 backlog, 2 done; 0 ready
  web [idle]: 0 blocked, 0 review, 0 in progress, 0 backlog, 2 done; 0 ready
  (supervisor): 0 blocked, 0 review, 0 in progress, 0 backlog, 1 done; 0 ready

$ git -C $T/squadtoy worktree list
$T/squadtoy eefd137 [main]
~/projects/.pm-worktrees/squadtoy/_squad-api                                                              8ccacb7 [squad/api]
~/projects/.pm-worktrees/squadtoy/_squad-web                                                              4ce9a05 [squad/web]

# --- Supervisor: close the sprint

$ pm sprint close
closed Sprint 1: version endpoint and banner, end to end
  Done: api-version, web-banner, web-xs-banner-text, web-banner-live, api-banner-text
  Carried over: none
  Rework: none
  Blocked: none
  avg cycle time: 0.0h

$ pm gc
merged   kept    squad/api  ~/projects/.pm-worktrees/squadtoy/_squad-api
merged   kept    squad/web  ~/projects/.pm-worktrees/squadtoy/_squad-web
(dry run; pass --apply to remove merged/gone worktrees)

$ pm stats
stats for squadtoy (all sprints)
sprint    status  done  avg cycle  rework  success
Sprint 1  closed  5/5   2s         40%     67% (4/6)
slowest:
  web-banner       4s  Sprint 1
  api-version      2s  Sprint 1
  web-banner-live  2s  Sprint 1
  api-banner-text  1s  Sprint 1
rework:
  web-banner       1 rework  2 runs: 1 ok, 1 failed  done
  web-banner-live  1 rework  2 runs: 1 ok, 1 failed  done

```
