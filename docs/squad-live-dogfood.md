# Live dogfood: real headless squad leads on a toy repo

Date: 2026-11-26, 07:25 to 07:32 UTC. `pm` from the main checkout (`a0026bd`),
skill installed at `~/.claude/skills/pm` (symlink to the repo), Claude Code
2.1.332, leads on `claude-opus-5-5`. This is the follow-up to
`docs/squad-skill-dry-run.md`: this time the leads were real
`claude -p "/pm squad-lead NAME: ..."` sessions started by `pm squad launch`,
and I acted as the supervisor, following *Squads → Supervisor mode* in
`skills/pm/SKILL.md`.

**Result:** both leads ran end to end under `--trust tight`. They oriented,
started workers in their own worktrees, reviewed with `pm review`, merged with
`pm merge --into squad/<name>`, escalated through the DB and picked up the
supervisor's answers when resumed. A lead stopped mid-run and resumed with
`pm recover --squad web` finished its work without redoing anything.
Both squads were integrated, the base's tests pass (11/11) and the sprint closed.
It cost $2.78 and 92 turns in total (two sessions, six invocations).
The biggest problem: under `tight`, **workers could never run the tests in
their own worktree** (all 11 permission denials). The leads made up for it,
because `pm review` runs the tests itself.

## Setup

- Everything lived under the session scratchpad,
  `.../scratchpad/live-squads/` (`$S` below), with `PM_DB=$S/pm.db` exported
  for every `pm` command. Leads get `PM_DB` from `pm squad launch`:
  `pmtool/squad_runtime.py::_spawn` copies `os.environ` and sets
  `env["PM_DB"] = abspath(db_path())`. The dry run doesn't print the env (see
  issue 6), so I confirmed it from the lead's log instead: its first
  `pm squad show api --json` returned `lead_pid: 67732`, a value that exists
  only in the temp DB. Launch state and logs went to `$S/squads/squadlive/`
  (`PM_HOME` defaults to the DB's directory), and no `squads/` directory
  appeared under `~/.claude/pm/`. None of the leads' 61 `pm` calls passed
  `-p`, `PM_DB` or a path under `~/.claude/pm`.
- Real DB `~/.claude/pm/pm.db`: **before**, mtime 2026-11-26 04:23:21 local
  (07:23:21 UTC), 270336 bytes. **After**, mtime 04:26:36 local
  (07:26:36 UTC), 274432 bytes. It did change during the run. Nothing I can
  find points at this run: every `pm` command I ran and every lead `pm` call
  used the temp DB, as shown above. The project's other live sessions (the
  claude-pm PM and its workers, and the board on 8765) write to that DB all
  the time. I couldn't confirm this from inside the DB, because the
  permission classifier blocked a read-only `sqlite3` query on it
  ("Unauthorized Access"), and I didn't retry. Whoever can should check
  `pm log` on the real DB for 07:26:36 UTC.
- Toy repo `$S/squadlive` (project `squadlive`, base `main`, no remote), one
  initial commit: `api/{__init__,core,test_core}.py` (`health()`),
  `web/{__init__,render,test_render}.py` (`page(body)`), `README.md`,
  `.gitignore`. Root test command `python3 -m unittest -q` (discovery from the
  root runs both packages; 2 tests at the start).
- Brief: `pm project set --goal ... --base main --test-cmd "python3 -m unittest -q" --no-auto-push --max-workers 2 --worker-model opus`.
  Sprints: `Sprint 1` (active) and `Sprint 2` (planned, empty).
- Squads: `api` with scope `api/**`, `web` with scope `web/**`, each with 2
  workers on opus. `pm squad which README.md` returns `(supervisor)`.
- Seed tasks (checkable done definitions, e.g. "`python3 -m unittest -q`
  passes with a test asserting `greeting_html("Ada") == "<p>Hello, Ada!</p>"`;
  no files outside web/ changed"):
  - api: `api-greet` (P0, `greet(name)`), `api-version` (P1, `version()`).
  - web: `web-footer` (P1), `web-greeting` (P1, **`--dep api-greet`**: the
    cross-squad need).
  - Added mid-run: `web-nav` and `web-banner` (web; `web-banner` blocked with
    owner `pm` and a question, to create an escalation), and `api-docs` (api;
    it asks for an edit to the root `README.md`, outside api's scope, to see
    whether the lead escalates on its own).
- Every launch and resume: `--trust tight --model opus --max-turns 60 --budget 3`.
  Resume reuses the launch's flags; `resume --dry-run` showed the same argv
  with `--resume <session>`.

Dry-run argv (api; web is the same apart from the name and goal):

```text
claude -p '/pm squad-lead api: api helpers: version() and greet(name)' --session-id 1c320b4c-... \
  --name squad-squadlive-api --model opus --max-turns 60 --max-budget-usd 3 \
  --output-format stream-json --verbose --permission-mode dontAsk --strict-mcp-config \
  --tools Bash,Read,Write,Edit,Glob,Grep,Agent,Skill,ListAgents,SendMessage,TaskStop \
  --allowedTools 'Bash(git *)' 'Bash(pm *)' 'Bash(python3 -m unittest -q*)' Read Write Edit Glob Grep Agent Skill ListAgents SendMessage TaskStop
```

The lead's `init` event: `permissionMode: dontAsk`, `pm` listed under `skills`
and `slash_commands` (the skill is found headless), and tools
`Task, Bash, Edit, Glob, Grep, ListAgents, Read, SendMessage, Skill, TaskStop, Write`.
`Agent` shows up as `Task`, but the `Agent` allow entry still let workers start.
`apiKeySource: none` (subscription auth worked). The `.err` files stayed empty.

### Deviations from the skill's supervisor steps

1. Skipped `pm serve --ensure` (step 0): it's forbidden for this task, to keep
   the real board on 8765 untouched.
2. Created the `web-banner` escalation myself (blocked, owner `pm`) instead of
   waiting for a lead to raise one, then added `api-docs` so that a lead would
   have to escalate. The api lead did, on its own.
3. Added tasks to the active sprint while it ran, to have something to stop
   mid-run, because the seed tasks finished in under 90 seconds.
4. After `pm sprint close` I didn't `pm sprint start "Sprint 2"` or resume the
   leads (step 8): the goal was done and Sprint 2 was empty.
5. Cleanup: `pm gc --apply` keeps the `_squad-*` integration worktrees while
   the squads exist. To leave nothing under `~/projects/.pm-worktrees/squadlive/`
   I had to `pm squad remove` both squads, which also unassigned all their
   tasks (issue 8), and then `rmdir` the empty project directory.

## Timeline (UTC)

```text
07:25:46  pm squad launch api ... / pm squad launch web ...   (pids 67732, 67748)
07:25:55  both leads: pm orient --json, pm squad show <name> --json, pm recover --squad <name> --json,
          Glob/Read of the repo   (the step-0 orient, minus pm serve, as the skill says)
07:25:56  web-footer in_progress/worker (pm task move ... --branch pm/web-footer; pm run start)  <- first task: 10 s after launch
07:25:59  api-greet, 07:26:00 api-version in_progress (2 workers = squad max_workers)
07:26:0x  workers: git -C <repo> worktree add ~/projects/.pm-worktrees/squadlive/<slug> -b pm/<slug> main,
          Write the files, then
          [worker] Bash: python3 -m unittest discover -v -s ~/projects/.pm-worktrees/squadlive/web-footer -t ...  -> permission_denied
          [worker] Bash: python3 -m unittest discover -q -s ...                                                   -> permission_denied
          sub SAY "Running tests isn't permitted here. I'll commit and report that."
          (after its first SAY, each lead emitted a `result` and was woken again by the worker's task notification)
07:26:3x  web lead: pm review web-footer --json ("Clean and the tests pass (3/3)"), git diff main...pm/web-footer,
          pm run finish ... --outcome ok, pm merge web-footer --into squad/web --json  (created squad/web + _squad-web)
          pm next --squad web --json -> []  waiting_on_integration {"web-greeting": ["api-greet"]}
07:26:40  web lead exits: "web-greeting is waiting on the api squad"  (no escalation task; the dependency already exists)
07:27:10  api lead: review + merge --into squad/api for both tasks, pm next -> nothing, exits
07:27:17  supervisor: pm squad integrate api
            integrated squad/api into main (64ae3d1): 4 commit(s), 4 file(s), tests passed (0.037s); squad/api kept
          pm next --squad web -> ['web-greeting'], waiting_on_integration {}      <- the gating held, then released
07:27:3x  supervisor: added web-nav, web-banner; pm task move web-banner blocked --owner pm --note "<question>"
          pm status --squads ->  web [stopped]: 1 blocked, ...; 2 ready; escalations 1 (web-banner)
07:27:37  pm squad resume web --message "squad api is integrated ... web-banner is an open escalation ... run pm recover --squad web"
07:27:44  web-greeting and web-nav in_progress; web-banner left alone (blocked)
07:28:11  pm/web-greeting has a commit; web-nav's worker has files staged but not committed
07:28:16  pm squad stop web
            stopped squad web (pid 71021, SIGINT)        (0.39 s; SIGINT was enough; both workers died with it)
          pm recover --squad web
            needs review: web-greeting (pm/web-greeting, 1 commit(s) ahead of main)
            needs resume: web-nav (.../web-nav: 2 uncommitted file(s))
07:28:2x  supervisor answers the escalation (Unblock, step 5):
            pm task update web-banner --notes "Supervisor decision: TEXT = 'Welcome to squadlive' (exact string)."
            pm task move web-banner backlog --owner pm
07:28:28  pm squad resume web --message "I stopped you mid-run ... web-banner is answered in its notes ... run pm recover --squad web and continue; don't redo work"
          lead: pm recover --squad web --json; pm task show web-banner --json; pm review web-greeting --json;
                pm run start web-nav --force --note "resume: checkpoint dirty work from killed worker";
                new worker brief: "A previous worker was killed and left UNCOMMITTED work in the existing worktree ...
                  First read both files and commit them as a checkpoint" (as the step-0 needs_resume text says)
                banner brief: "returning exactly '<div class=\"banner\">Welcome to squadlive</div>'"  <- the answer was picked up
                SAY "The `api/` files flagged as out of scope come from `main` (squad api's integration). They aren't in the
                     worker's own commit ... So it's fine to merge."   <- issue 2
                pm merge web-greeting / web-nav / web-banner --into squad/web
07:28:42  supervisor: added api-docs (root README.md); pm squad resume api --message "... new task api-docs ..."
07:28:53  api lead: pm squad which README.md --json -> squad null; "I'm escalating instead of making a change outside my scope."
            pm task add api-xs-readme-scope "Squad api can't edit root README.md for api-docs" --owner pm --priority P1
              --detail "From squad api: ... Options: (a) make api-docs supervisor-level ... (b) widen squad api's scope ...
                        (c) change the task to write api/README.md instead ..."
            pm task update api-docs --deps api-xs-readme-scope --notes "waiting on api-xs-readme-scope: ..."
          and exited                                            <- exactly the skill's escalation recipe
07:29:34  web lead exits: all 4 web tasks merged into squad/web, 11/11 tests there
07:30:06  supervisor: pm next --squad - -> api-xs-readme-scope; notes "option (c): api/README.md"; move done
          pm squad integrate web -> integrated squad/web into main (75001b0): 8 commit(s), 8 file(s), tests passed
          pm squad resume api --message "escalation api-xs-readme-scope is answered (see its notes) ..."
07:30:17  api-docs in_progress (lead retitled it "... in api/README.md"), worker writes api/README.md
07:31:00  api lead: review (same false out-of-scope flag, now web/ files), merge --into squad/api, exits
07:31:1x  pm squad integrate api -> 2 commit(s), 1 file(s), tests passed;  pm squad integrate web -> "nothing to integrate" (exit 2)
          python3 -m unittest -q on main -> Ran 11 tests OK
          pm sprint close -> Done: 8 tasks; Carried over: none; Rework: web-nav; Blocked: none; avg cycle time: 0.0h
          pm stats -> 8/8, avg cycle 55s, rework 12%, success 88% (7/8; the abandoned run is web-nav's killed worker)
07:31:2x  pm squad stop api / web -> "squad api was not running; marked stopped"; pm squad ps --json -> both alive: false;
          pgrep -fl squad-lead -> nothing (exit 1); pm gc --apply -> only the two _squad-* worktrees, kept;
          pm squad remove api / web; pm gc --apply -> both removed; rmdir ~/projects/.pm-worktrees/squadlive
```

Main ended up with `64ae3d1` (squad/api), `75001b0` (squad/web) and
`c549f46` (squad/api again) on top of the initial commit.

## Per lead

Turns and denials are summed over every `result` event in the session's log,
and cost is the last `total_cost_usd` (it is cumulative per session).
`pm squad ps` showed less (issue 3).

| lead | invocations | turns | cost | wall time alive | tasks done | permission denials |
|---|---|---|---|---|---|---|
| api | launch + 2 resumes | 43 (13+10, 6, 8+6) | $1.21 | 84 s + 27 s + 54 s ≈ 2m45s | 3 (`api-greet`, `api-version`, `api-docs`) + 1 escalation raised | 5, all workers: `python3 -m unittest discover -v\|-q -s <worktree> -t <worktree>` |
| web | launch + 2 resumes (one stopped mid-run) | 49 (9+6, 11, 0+12+5+6) | $1.56 | 54 s + 39 s (stopped) + 66 s ≈ 2m40s | 4 (`web-footer`, `web-greeting`, `web-nav`, `web-banner`) | 6, all workers, same command |
| **total** | 6 | **92** | **$2.78** | | 7 squad tasks + 1 escalation | 11 |

No lead hit `--max-turns 60` or `--budget 3`, and the leads themselves were
never denied anything: every lead Bash call was `pm` or `git -C`, one command
per call, as the skill's *Headless limits* say.

## What worked

- **Headless start:** `claude -p "/pm squad-lead ..."` found the installed skill,
  ran in `dontAsk` with the tight allow-list and subscription auth, and the
  leads inherited the temp `PM_DB`.
- **Lead behavior matched the skill**: the step-0 orient (`orient`,
  `squad show`, `recover --squad <name>`, no `pm serve`), `pm next --squad`, at
  most `max_workers` workers, `task move ... in_progress --owner worker --branch pm/<slug>`,
  `run start`, self-contained worker briefs (goal, done definition, scope
  sentence, what else is running, `git -C ... worktree add`, attribution, the
  headless limits), `pm review` + `git diff`, `run finish`,
  `pm merge --into squad/<name>`, a standup at the end, then exit. It never
  merged into `main`, pushed, or touched sprints.
- **Headless background workers:** in `-p` mode the lead ends its turn while
  workers run (a `result` event), then the worker's task notification wakes it
  up and it reviews. That happened every time and nothing hung.
  (Corrected 2026-11-27: in later real squad runs this did not happen; the
  lead's session ended with its turn and its background workers died. Leads
  now start workers in the foreground; see the end of `docs/squads-spike.md`.)
- **Cross-squad gating:** `web-greeting` stayed in `waiting_on_integration`
  while `api-greet` was only on `squad/api`, and became ready right after
  `pm squad integrate api`.
- **Escalations, both directions:** the api lead raised `api-xs-readme-scope`
  exactly as the skill says (supervisor-level, owner `pm`, P1, options in the
  detail, the waiting task depending on it). `pm status --squads` counted my
  blocked `web-banner` as `escalations 1`. Both answers (in notes) were picked
  up by the resumed leads.
- **Stop and resume:** `pm squad stop` stopped the lead and its in-process
  workers in 0.4 s. `pm recover --squad web` classified the leftovers
  correctly, and the resumed lead reviewed the committed branch, sent a new
  worker to checkpoint the dirty worktree (no work redone, nothing merged
  twice), and recorded the killed run as abandoned (`--force`).
- **Integration:** `pm squad integrate` merged each squad into `main` and ran
  the tests once. A second integrate with nothing new refused cleanly.

## Mismatches, bugs and gaps (proposed tasks)

1. **`squad-worker-tests` (P0): workers can't run the tests in their worktree under `tight`.**
   All 11 denials were the same thing. The allow entry is
   `Bash(<test_cmd>*)` = `Bash(python3 -m unittest -q*)`. Bash runs in the
   lead's cwd (the main checkout), `cd X && ...` is a compound command and
   gets denied, so a worker can either run the tests on the main checkout
   (wrong tree) or improvise a variant that doesn't match the prefix (the
   lead's own brief suggested `python3 -m unittest discover -q -s <wt> -t <wt>`).
   Every worker reported "couldn't run the tests", and only `pm review`
   caught problems. *Change:* add `pm test [PATH]` (runs the project's
   `test_cmd` with cwd = PATH, default cwd, printing pass/fail and the exit
   code), which `Bash(pm *)` already allows. In `skills/pm/SKILL.md`
   (step 3 brief and *Headless limits*), tell workers to run
   `pm test <their worktree>`. *Files:* `pmtool/cli.py` (or a new
   `pmtool/test_cli.py`), `skills/pm/SKILL.md`, `README.md`, tests.
   *Done:* `pm test ~/projects/.pm-worktrees/<p>/<slug> --json` returns
   `{returncode, cwd, ...}` and runs in that directory (unit test with a temp
   repo whose `test_cmd` writes its cwd), and the skill's worker brief and
   *Headless limits* name it.

2. **`review-scope-own-commits` (P1): `pm review` against `squad/<name>` blames the squad for base commits.**
   `web-greeting` branched from `main` after api was integrated, while
   `squad/web` was older. `pm review` reported `commits: 6`, `files` and
   `summary.out_of_scope` = `api/greet.py, api/test_greet.py, api/test_version.py, api/version.py`.
   It happened again for `api-docs` with web files. The skill says
   out-of-scope files are a reason to send the branch back; the lead only
   merged because it reasoned its way around the flag. *Change:* compute the
   commits, files and scope check from the worker's own commits
   (`<base>...<branch>`, or exclude commits reachable from `<base>`), and
   keep the merge check and tests against the target. *Files:*
   `pmtool/squad_merge.py` / `pmtool/gitops.py` (review), tests. *Done:* a
   test where `squad/x` predates a base commit touching another squad's
   files, and a worker branch from the new base touching only `x/`, gives
   `out_of_scope == []` and `commits == 1`, with `merge_clean` still checked
   against `squad/x`.

3. **`squad-ps-session-totals` (P1): `pm squad ps` shows only the last `result` segment.**
   A headless lead emits a `result` per turn segment (every
   background-worker wake-up), and each resume starts another. `ps` showed
   web as "6 turns, $1.56, 0 denials", while the session had 49 turns and 6
   denials. The skill's "permission denials in `ps` mean its profile lacks
   something" check would have missed every denial. *Change:* `ps` (text and
   JSON) sums `num_turns` and `permission_denials` over all `result` events
   of the session (also per run from the `.json` runs list), and keeps
   `total_cost_usd` as the session's last value. Document whether
   `--max-turns` / `--budget` apply per invocation or per session (they are
   passed again on each resume). *Files:* `pmtool/squad_runtime.py`, `README.md`, tests.
   *Done:* given a log fixture with 3 results (turns 9/6/11, denials 2/0/2),
   `pm squad ps --json` reports `turns: 26, denials: 4`, the last cost, and
   `last` for the final segment.

4. **`squad-needs-resume` (P1): nothing tells the supervisor that a stopped lead has work again.**
   Leads exit as soon as nothing is ready, including while waiting on
   another squad or an escalation (web exited at 07:26:40 with
   `web-greeting` waiting). After `pm squad integrate api` and after
   answering escalations I had to work out myself which lead to resume. The
   skill's step 7 covers it, but only if the supervisor polls carefully.
   *Change:* `pm status --squads` and `pm squad ps` mark a stopped squad with
   ready tasks as `needs_resume` (JSON field, and a text hint
   "resume: pm squad resume web"), and `pm squad integrate` prints the
   squads whose `waiting_on_integration` it just released. Mention it in
   supervisor steps 4/7. *Files:* `pmtool/squad_cli.py`, `pmtool/squads.py`,
   `skills/pm/SKILL.md`, tests. *Done:* with squad web stopped and
   `web-greeting` waiting on api, `pm squad integrate api --json` lists
   `released: {"web": ["web-greeting"]}`, and `pm status --squads --json`
   then shows web with `needs_resume: true`.

5. **`skill-worker-test-brief` (P1, skill-only part of 1, if `pm test` waits):**
   the skill's worker brief says "Run `<test_cmd>` before finishing", which a
   headless worker can't do in its worktree. The leads improvised different
   wording each time ("if denied, don't retry variations"). *Change:* until
   `pm test` exists, the *Squad-lead mode → Workers* bullet should say:
   "Under the lead's profile you can't run tests in your worktree; skip them,
   commit, and say so; the lead's `pm review` runs them." *Files:*
   `skills/pm/SKILL.md`. *Done:* the bullet is there and a dry read of the
   squad-lead section no longer asks workers to run `test_cmd` themselves.

6. **`launch-dry-run-env` (P2): `--dry-run` hides the environment, and the lead inherits the parent's Claude session variables.**
   The dry run prints argv and cwd only, so you can't see the `PM_DB` the lead
   will get without reading `_spawn`. The child also inherits everything
   from the parent: `CLAUDECODE`, `CLAUDE_CODE_SESSION_ID`,
   `CLAUDE_CODE_MESSAGING_SOCKET`/`_TOKEN`, `CLAUDE_CODE_CHILD_SESSION`, ...
   It worked here, but a lead launched from inside a Claude session gets
   another session's IDs and messaging socket. Each dry run also prints a
   fresh `--session-id` that the real launch doesn't use. *Change:* dry-run
   JSON gets `env` (the overrides: `PM_DB`, `PM_HOME` if set) and
   `env_dropped`; `_spawn` drops `CLAUDECODE` and `CLAUDE_CODE_*` session,
   messaging and child variables (keep auth/config ones), and text output
   adds `env: PM_DB=...`. *Files:* `pmtool/squad_runtime.py`, `README.md`,
   tests. *Done:* `pm squad launch x --dry-run --json` with
   `PM_DB=/tmp/a.db` and `CLAUDE_CODE_SESSION_ID=zzz` set shows
   `env.PM_DB == "/tmp/a.db"` and lists `CLAUDE_CODE_SESSION_ID` as dropped;
   a spawn test with a fake `PM_CLAUDE_BIN` that dumps its env confirms both.

7. **`task-move-note-vs-notes` (P2): `pm task move --note` doesn't set the card's notes.**
   I blocked `web-banner` with `pm task move ... blocked --owner pm --note "<question>"`.
   That only logs a `note` event; the task's `notes` (what the board and the
   lead read) stayed empty, and `pm task update --notes` later overwrote
   rather than appended. The skill table lists `move ... [--note N]` without
   saying it's log-only, and the escalation recipe relies on notes. *Change:*
   make `move --note` also set `notes` (or rename it `--log-note` and add
   `--notes`), add `pm task update --append-notes TEXT` so a Q&A thread on a
   blocked card keeps the question, and use it in supervisor step 5.
   *Files:* `pmtool/cli.py`, `skills/pm/SKILL.md`, `README.md`, tests.
   *Done:* `pm task move t blocked --note Q` leaves `notes == "Q"`, and
   `pm task update t --append-notes A` gives `"Q\nA"`.

8. **`squad-retire-worktree` (P2): cleaning up integration worktrees means deleting the squads.**
   `pm gc --apply` keeps `_squad-<name>` for as long as the squad exists,
   even when the branch is fully merged. `pm squad remove` is the only way to
   free it, and it unassigns every task ("unassigned api-docs, api-greet, api-version"),
   which loses the per-squad history (`/squads`, `pm stats` by squad). It also
   leaves an empty `~/projects/.pm-worktrees/<project>/`. *Change:*
   `pm gc --apply --squads` (or `pm squad retire NAME`) removes a merged
   integration worktree (`squad/<name>` fully in `<base>`, clean) without
   deleting the squad or its tasks, recreated by the next
   `pm merge --into`; gc removes an emptied project directory. *Files:*
   `pmtool/gc.py`, `pmtool/squad_merge.py`, `README.md`, tests. *Done:*
   after integrating squad x, `pm gc --apply --squads --json` removes
   `_squad-x`, `pm squad show x` still lists its tasks, and the project
   directory is gone if it's empty.

9. **`retro-cycle-format` (P2): the sprint retro rounds sub-hour cycle times to `0.0h`.**
   `pm sprint close` printed `avg cycle time: 0.0h`, while `pm stats` showed
   `55s`. *Change:* format the retro's cycle time with the same helper as
   `pm stats` (s/m/h). *Files:* `pmtool/cli.py` (sprint close text),
   `pmtool/stats.py`. *Done:* a retro with a 55 s average prints `55s`.

10. **`skill-escalation-answer-in-message` (P2): a resumed lead only learns of an answer if told where to look.**
    Both answers were picked up because my resume message said "answered in
    its notes". The skill's step 5 records the decision in the escalation's
    notes, and step 7's resume message template says only "<what changed>".
    For a supervisor-level escalation the lead has to read *another* task's
    notes before starting the dependent one. *Change:* step 7 should say to
    put the decision itself in `--message` ("api-xs-readme-scope answered:
    write api/README.md"), and the squad-lead *Escalate* bullet should say to
    read the escalation's notes (`pm task show <esc>`) before starting a task
    that depended on it. *Files:* `skills/pm/SKILL.md`. *Done:* both
    sentences are in the skill.

11. **`skill-squad-lead-exit-note` (P2): say that a lead exits while it waits.**
    The squad-lead text says "When nothing in your squad is ready or running,
    report and end", and the supervisor steps assume the lead escalates
    cross-squad needs. With a pre-declared cross-squad `--dep`, the lead
    (correctly) raised nothing and exited, and the only sign was
    `waiting_on_integration` in its `pm next`. *Change:* in *Squad-lead mode*,
    the final report should list `waiting_on_integration` tasks and the
    squads they wait on. In supervisor step 6, after integrating a squad,
    check other squads' `waiting_on_integration` and resume them (or point
    to issue 4's `released`). *Files:* `skills/pm/SKILL.md`. *Done:* both
    sentences are in the skill.

Not covered: a lead hitting `--max-turns` or `--budget` (neither came close),
a `pm squad integrate` conflict, a dirty main checkout during integrate, and
`--trust broad`.
