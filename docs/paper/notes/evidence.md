# Evidence: what this project's own history shows

Notes for the paper. Everything here comes from the repository: git
history and committed files. Nothing comes from the live task store, the
live knowledge base, transcripts, or the web.

- **Counted at:** main `f91e6dd07883982b3b7da09392afce1a50e1fa89`
  (`git rev-parse main`), 2026-11-29 21:32 -0300, "Merge
  pm/no-pm-session-alert-while-pm-runs". Every git count below uses
  `R=f91e6dd`. Re-run them with that sha, not `main`, because main keeps
  moving.
- **Written:** 2026-11-29, task `theory-evidence`.
- **How I counted.** The worker shell allowed one command per call and no
  pipes, so I ran plain `git -C <worktree> ...` commands and
  `python3 -I -c` one-liners that call git or read files. The derivations
  below are written as ordinary shell pipelines that give the same
  numbers. Where I used Python, the equivalent pipeline is given.
- **File:line references** are to files at `f91e6dd`. A figure quoted from
  a doc is the doc's own figure. "Re-derived" means I recomputed it from
  git and got the same value.

## 1. Scale: what was built, in how many sprints and merges

- **1,518 commits** reachable from main. `git rev-list --count $R`
- **680 merges, 838 non-merge commits.**
  `git rev-list --count --merges $R`, `git rev-list --count --no-merges $R`
- **290 commits on main's first-parent line: 271 merges and 19 direct
  commits.** `git rev-list --count --first-parent $R`, the same with
  `--merges` and `--no-merges`. The 19 direct commits, listed with
  `git log --first-parent --no-merges --oneline $R`, are the initial commit
  (`36bc623`), skill and README edits, one spike write-up (`4ac4e8e`), and
  a few test fixes made directly on main (for example `ca4cea2`, `b6a8fad`,
  `c104ac6`).
- **256 task branches merged into main** (`Merge pm/<slug>` on the
  first-parent line), each a different branch: no slug was merged twice.
  `git rev-list --count --first-parent --merges --grep='^Merge pm/' $R` gives
  256, and
  `git log --first-parent --merges --format=%s --grep='^Merge pm/' $R | sed -E 's/^Merge (pm\/[^ :]+).*/\1/' | sort -u | wc -l`
  also gives 256.
- **313 `Merge pm/` merges in all**, counting merges into squad branches.
  `git rev-list --count --merges --grep='^Merge pm/' $R`
- **342 merges of main into a branch** (a worker or lead bringing its branch
  up to date). `git rev-list --count --merges -E --grep='^Merge (branch .?main.? into|main into)' $R`
- **Time span: 2026-11-25 22:46 to 2026-11-29 21:32 (-0300), about 95
  hours.** First commit: `git log --max-parents=0 --format='%h %ad' --date=iso $R`
  (`36bc623`). Last: `git log -1 --format=%ad --date=iso $R`.
- **Commits per day** (author date, -0300): 25 Nov 10, 26 Nov 482, 27 Nov
  484, 28 Nov 257, 29 Nov 285.
  `git log --format=%ad --date=format:%Y-%m-%d $R | sort | uniq -c`
- **Merges into main per day:** 4, 114, 62, 46, 45.
  `git log --first-parent --merges --format=%ad --date=format:%Y-%m-%d $R | sort | uniq -c`
- **Sprints.** Sprint numbers go up to at least 24. docs/qa/sprint-18.md:11
  covers "Sprint 24". docs/qa/sprint-18.md:5 dates Sprint 18's close to
  2026-11-29T02:24Z. Sprints 12, 13 and 14 all closed on 2026-11-27
  (docs/qa/sprint-12.md:5, sprint-13.md:5, sprint-14.md:4). The tech-stack
  spike counts "20 sprints" at `47bbb35` (docs/spikes/tech-stack.md:57). The
  repo does not hold an exact count of closed sprints (see section 7).
- **Delivered tasks per QA'd sprint**, as each QA report counts them from
  the sprint's retro:
  - Sprint 9: 62 (docs/qa/sprint-9.md:4)
  - Sprint 10: 35 (sprint-10.md:4)
  - Sprint 11: 34 (sprint-11.md:4)
  - Sprint 12: 43 (sprint-12.md:4-5)
  - Sprint 13: 36 (sprint-13.md:3-5)
  - Sprint 14: 30 done, 23 in the QA brief (sprint-14.md:3-7)
  - Sprint 15: 53 (sprint-15.md:6-8)
  - Sprint 16: 10 done when QA ran (sprint-15.md:9-13)
  - Sprint 17: 12 (sprint-15.md:14-16)
  - Sprint 18: 19 (sprint-18.md:5-8)

  Total: 327 tasks over Sprints 9 to 18, using the brief's 23 for Sprint 14
  and the 10 done for Sprint 16 (334 with Sprint 14's 30). *Corrected in
  review: the draft said 354, which the listed figures do not add to; each
  figure was re-read at its file:line and holds.* These are the reports' numbers. The repo
  cannot recompute them: they came from `pm sprint show` on the live store.
- **Changelog:** 182 fragments in `changes/` (`ls changes/*.md | wc -l`),
  plus 65 bullets in CHANGELOG.md written before the fragment rule
  (`grep -c '^- ' CHANGELOG.md`).
- **Tests:** 272 top-level test modules in `tests/` with 3,761
  `def test_` functions; `tests/qa/` holds 33 modules with 1,131.
  Commands:
  `ls tests/test*.py | wc -l`,
  `grep -hE '^\s*def test_' tests/test*.py | wc -l`,
  `find tests/qa -name 'test*.py' | wc -l`,
  `grep -rhE '^\s*def test_' --include='test*.py' tests/qa | wc -l`.
  Generated and parameterized cases are not counted. The tech-stack spike's
  runner reports 3,612 tests at `47bbb35` (docs/spikes/tech-stack.md:79).
- **Code size at `47bbb35`,** as the spike counted it
  (docs/spikes/tech-stack.md:87-100, `git ls-files` plus line counts):
  `pmtool/*.py` has 146 files and 61,845 lines, and `tests/` has 312 files
  and 94,698 lines. Run the same counts at `47bbb35` to reproduce it. I did
  not re-run them.
- **README.md is 132 lines; README_AGENTS.md is 1,182 lines** at `$R`
  (`wc -l`).

## 2. How the work was divided

- **One human author, two model co-authors.**
  - `git shortlog -sn $R`: every commit has the same human author name,
    spelled four ways (name and email variants).
  - `git shortlog -sn --committer $R`: 3 commits have the committer
    "GitHub", from pull-request merges.
  - Co-author trailers on the 838 non-merge commits: 835 have one, 731
    "Claude Opus 5.5" and 104 "Claude Fable 5.2". Count with
    `git log --no-merges --format=%B $R | grep -c 'Co-Authored-By: Claude Opus 5.5'`,
    and the same for Fable 5.2.
  - Over all 1,518 commits the trailers number 817 Opus 5.5 and 157 Fable
    5.2.
  - The first Fable 5.2 trailer is dated 2026-11-26 01:52 and the last
    2026-11-29 21:02. Find them with
    `git log --format=%ad --date=iso --grep='Fable 5.2' $R | sed -n '1p;$p'`.
  - Only 139 of the 680 merge messages carry a trailer.
  - Git does not record which role (PM, lead, worker, QA) made a commit
    (section 7).
- **The PM merges and workers build.**
  - 271 of the 290 first-parent commits on main are merges (section 1).
    Main is written almost only by `pm merge`.
  - 245 of the 271 merge task branches that are not QA.
  - 11 merge QA branches: 6 `pm/qa-*` and 5 `pm/qa-bug-*`.
  - 12 merge squad branches into main.
  - 3 are other merges: two GitHub pull requests (#1 Antigravity, #2
    Codex) and one `origin/main`.
  - To reproduce: `git log --first-parent --merges --format=%s $R`, then
    classify by the branch prefix after "Merge".
- **Squads in the history: qa, design, plugins.** `pm/*` branches merged
  into squad branches: `squad/qa` 42, `squad/design` 8, `squad/plugins` 6
  (56 in all). `git log --merges --format=%s $R | grep -oE 'into squad/[a-z-]+' | sort | uniq -c`
  Squad branches merged onward: `squad/qa` 10, `squad/design` 4,
  `squad/plugins` 3 (`grep -oE '^Merge (branch .)?squad/[a-z-]+'` on the
  same list).
- **The QA squad.**
  - 53 merges of `pm/qa*` branches:
    `git rev-list --count --merges --grep='^Merge pm/qa' $R`.
  - 8 QA reports (docs/qa/sprint-{9,10,11,12,13,14,15,18}.md) and 34 part
    reports under docs/qa/sprint-*/. `docs/qa` holds 43 `.md` files in all,
    including checklist.md.
  - Each pass was split into parts, each part one QA task: four parts in
    Sprint 9 (sprint-9.md:7-15) and Sprint 10 (sprint-10.md:8-16), five in
    Sprint 11 (sprint-11.md:8-17), six in Sprint 12 (sprint-12.md:8-18),
    four in Sprint 13 (sprint-13.md:7-15), six report rows in Sprint 14
    (sprint-14.md:13-23), six in Sprints 15-17 (sprint-15.md:23-30), and
    eight in Sprints 18-24 (sprint-18.md:21-30).
  - QA ran from Sprint 9 on: "No earlier sprint had QA scripts"
    (sprint-9.md:194).
- **What a lead may run** *(added in review)*: every lead runs with
  `--permission-mode dontAsk`; under `tight` its allowed Bash is `git *`,
  `pm *` and the project's test command; under `broad`, the default,
  `python3 *` as well (README_AGENTS.md:1017-1020).
- **Mid-run worker sessions.** One squad-lead dogfood on a toy repository
  ran two headless leads with 7 squad tasks for $2.78 and 92 turns
  (docs/squad-live-dogfood.md:11-17, :177-179). That run is the only record
  of a lead's turn counts in the repo.

## 3. What QA found per pass, and what happened to it

Pass and fail are per delivered task. "Re-test" means the same report's
re-run on a later main, after fixes merged. Bugs are the report's tasks
labelled `qa` + `bug`.

| Pass | Tasks judged | As tested | After re-test | Bugs filed | Fate of the previous pass's bugs | Source |
| --- | --- | --- | --- | --- | --- | --- |
| Sprint 9 | 62 | 56 pass, 6 fail | 60 pass, 2 fail | 10 (6 fixed by the report's re-test) | (first pass) | sprint-9.md:39-44 |
| Sprint 10 | 35 | 32 pass, 3 fail | 34 pass, 1 fail | 6 (3 fixed, 1 closed by PM decision, 2 open) | Sprint 9's: 13 of 13 fixed | sprint-10.md:52-63 |
| Sprint 11 | 34 | 30 pass, 4 fail | 32 pass, 2 fail | 22, 18 of them security (21 fixed and re-tested) | Sprint 10's: all fixed | sprint-11.md:63-76 |
| Sprint 12 | 43 | 40 pass, 3 fail | (no re-test needed) | 19 (1 P0, 2 P1, 16 P2; 7 security) | Sprint 11's: all fixed | sprint-12.md:77-88 |
| Sprint 13 | 36 | 34 pass, 2 fail | unchanged | 11 (0 P0, 4 P1, 7 P2; 7 security) | Sprint 12's: all 19 fixed | sprint-13.md:76-89 |
| Sprint 14 | 25 rows | 20 pass, 5 fail | unchanged | 18 (0 P0, 2 P1, 16 P2) | Sprint 13's: all 11 fixed | sprint-14.md:34-38 |
| Sprints 15-17 | 75 rows | 45 pass, 12 fail, 18 not tested | (none) | 27 (1 P0, 4 P1, 22 P2; 11 security) | Sprint 14's 18: 16 pass, 1 fails again in a new way, 1 untested | sprint-15.md:37-48 |
| Sprints 18, 19, 24 | 25 rows | 18 pass, 6 fail, 1 not tested | 24 pass | 30 (13 P0, 6 P1, 11 P2); the parts' 27 fixed and re-tested, the last 3 fixed in the follow-up | see below | sprint-18.md:38-67 |

- **143 QA bugs filed over 8 passes**: 10+6+22+19+11+18+27+30, the
  "Bugs filed" column.
- **Previous pass's bugs.** Every pass from Sprint 10 to Sprint 14 reports
  all of the previous pass's bugs fixed. The Sprint 15 pass is the first
  where one of them failed again: the usage-error fix "now over-masks"
  (sprint-15.md:46-48, :83).
- **Fate of the Sprints 15-17 bugs.** sprint-18.md gives no per-bug count.
  It does show every Sprints 15-17 QA module running with 0 expected
  failures on `b1052dd` (sprint-18.md:395-410). At `72e1335` those modules
  had 7, 2, 69, 6, 3 and 5 (sprint-15.md:26-29).
- **Bugs and done definitions.** Most bugs did not break a done definition.
  In Sprint 14 none of the fails is P0 "since each done definition's own
  steps hold" (sprint-14.md:79-84). In Sprint 18, three rows pass "with a
  smaller bug beside it" (sprint-18.md:45-48).
- **The later passes found more P0s.** Sprint 18's 13 P0s
  (sprint-18.md:50) came from the real-db guard and masking parts:
  - 3 P0s from the guard: `pm plugin doctor` and `pm serve` run from a
    worktree wrote to the real home, and the home's subfolders were not
    guarded (sprint-18.md:212, :453-456);
  - 7 P0s from masking round 7 (sprint-18.md:276, :458-464);
  - 2 P0s from lead message delivery (sprint-18.md:449-450);
  - 1 P0 from the tidy: a home migration redone after the preflight
    (sprint-18.md:473).

## 4. What recurred, and how it stopped

The knowledge-base seed (docs/kb/seed/servicepm.json) covers history up to
`e3a28f7` (line 5). It holds 14 entries: 10 problems and 4 pages. The 10
problems have 37 attempts: 13 failed, 9 mixed, 12 worked, 3 unknown. 22 of
the attempts have an outcome checked by QA (4 failed, 7 mixed, 11 worked).
To reproduce:

    python3 -c "import json,collections as c; d=json.load(open('docs/kb/seed/servicepm.json')); \
    a=[x for e in d['entries'] for x in e.get('attempts',[])]; \
    print(len(a), c.Counter(x['outcome']['status'] for x in a), \
    c.Counter(x['outcome']['status'] for x in a if x['outcome'].get('checked_by')=='qa'))"

Later attempts, numbered up to 9 and 11 in section 4.1 and the header-width
problem, were recorded only in the live knowledge base. The repo has only
QA's sentences about them (docs/qa/sprint-18.md:489-504).

### 4.1 Secret masking: forms that kept slipping (`secret-masking-forms-keep-slipping`, `secret-over-masking`)

- **Seed attempts.** The seed lists 5 attempts for the forms problem (seed
  lines 23-108): 1 failed, then 4 mixed, all checked by QA. The
  over-masking problem has 4 (lines 127-195): 1 failed, then 3 mixed.
- **The masking bugs QA filed in each pass went 18, 7, 7, 9, 6, 8, 1,
  then 0:**
  - Sprint 11: 18 security bugs (sprint-11.md:73), with 30 leak plants in
    16 bugs (sprint-11.md:101);
  - Sprint 12: 7 (sprint-12.md:86);
  - Sprint 13: 7 (sprint-13.md:87);
  - Sprint 14: 9 new (seed line 103, citing docs/qa/sprint-14/security.md);
  - Sprint 15: 6 new masking bugs (sprint-15.md:234);
  - Sprint 18, round 7: 7 P0 and 1 P1 (sprint-18.md:276);
  - Sprint 18, round 8: 1 P1 (sprint-18.md:53);
  - follow-up on `cffde17`: 0 (sprint-18.md:62-67).
- **Generated values kept by the masker**, limits out
  (sprint-18.md:289; round 6 also at sprint-15.md:230):
  - round 6: 142 of 3,924 (3.6 %);
  - round 7: 2 of 2,358;
  - round 8: 12 of 14,103 fresh-seed values;
  - follow-up: 0 of 42,349 beyond the documented `quoted-under-12` limit,
    with 1 of 42,349 inside that limit (sprint-18.md:65-67, :185-187).
- **New forms kept:** 22 of 34 in round 6, 60 of 97 in round 7, and 0 of
  97 in round 8 (sprint-18.md:295).
- **How it stopped.** Fixing each reported form did not end the cycle:
  each fix added the forms QA had just reported (seed line 22). A grammar
  test that enumerated the space found new families, but QA still filed 9
  bugs after it (seed lines 93-107). What changed the counts was the
  approach:
  - a judge of every long token (`99d859d`) took new forms to 0 of 97;
  - but on fresh seeds it kept the same 0.085 % of generated values as
    before (sprint-18.md:302-315);
  - a fix by cause (`cffde17`) then took fresh seeds to 0 beyond the
    limit (sprint-18.md:317-323).

  The tech-stack spike reads the same history as a specification problem:
  "Nine rounds; each QA pass samples the same combinatorial space"
  (docs/spikes/tech-stack.md:169).
- **Attempt numbers.** QA records attempt 8 as "mixed" and attempt 9 as
  "worked", both observed (sprint-18.md:491-504). Attempts 6 and 7 are not
  in the repo.
- **The QA reports' own caveat.** "consistent with that rate, not proof of
  zero" (sprint-18.md:197-198, :531-533).
- **After the pinned sha** *(added in review)*: main's next merges after
  `f91e6dd` include `d72a53c`, "Secret masker: write down the forms it
  promises to catch, test exactly those, and stop extending it per QA
  sample" (`git log --oneline --first-parent f91e6dd..main` on 2026-11-29).
  The masking story continued past this record.
- **The per-pass counts are not like for like.** Each pass's security part
  chose its own generators, seeds and form lists (for example round 8's
  14,103 values against the follow-up's 42,349, sprint-18.md:289), so the
  sequence 18, 7, 7, 9, 6, 8, 1, 0 is of bugs filed, not of a fixed test.

### 4.2 Nudges that did not reach their reader

- **Requests waited too long.** Board requests waited a median 17 minutes
  for the PM, with 14 of 18 waits over 10 minutes
  (docs/request-wait-spike.md:11-17). These figures were read from the live
  store with `pm request list`, so the repo holds only the result.
- **Why.** The PM looked only when a worker landed. `requests_waiting` was
  in `pm status --json` output but not read (docs/request-wait-spike.md:23-24).
- **An earlier version of the same problem.** A list filter hid requests
  from the PM (`board-requests-hidden-from-pm`, seed lines 655-716). It had
  3 attempts: the first failed, and two worked as observed by QA
  (sprint-11.md:87 and sprint-13.md:120, cited in the seed).
- **How it stopped: test from the reader's side.** The Sprint 18 QA judged
  every nudge by what its reader receives (docs/qa/sprint-18/nudges.md:8-11).
  It found 2 P0 and 2 P2 bugs: a message shown 2 to 4 times to parallel
  lead commands, a message lost when the lead's output pipe closed
  mid-read, and two wrong failure notices (nudges.md:20-25, :36-37).
- **After the fix.** All four were fixed in `8f9bfeb` and re-tested 38 of
  38 (sprint-18.md:233-235, :271). The wait now wakes the PM in 0.06 to
  0.52 s (sprint-18.md:210, :271). No count of real requests after the fix
  is in the repo: the spike's planned re-measure over the next ten
  requests (request-wait-spike.md:41) has no recorded result.

### 4.3 Merge conflicts on shared lists (`merge-conflicts-on-shared-lists`, `readme-became-agent-reference`)

- **Proxy for a hand-resolved merge:** the merge result differs from both
  parents, so `git show --cc --format= --name-only <merge>` lists at least
  one file. This is the same proxy as seed line 500 and
  docs/spikes/tech-stack.md:104.
- **286 of the 680 merges are hand-resolved.**

      for h in $(git rev-list --merges $R); do
        [ -n "$(git show --cc --format= --name-only $h)" ] && echo $h
      done | wc -l

- **Where they were resolved** *(added in review)*: of the 286, 19 are on
  main's first-parent line, 262 are merges of main into a branch (subject
  `Merge branch 'main' into ...` or `Merge main into ...`), and 5 are
  other merges (into squad branches, a pull request). Same loop, classifying
  each hit by `git rev-list --first-parent --merges $R` membership and the
  subject. So most conflicts were resolved by workers and leads bringing
  main into their branch, before review. The same split over the spike's
  last 300 merges at `47bbb35` is 3 on main's first-parent line, 111 main
  into a branch, 3 other, as docs/spikes/tech-stack.md:108 now says too
  (it first said "56 into `main`, 61 of `main` into a worker branch",
  counting the 50 `Merge main into pm/...` merges as merges into main).
- **The files in them:** README.md 128, README_AGENTS.md 110,
  skills/pm/SKILL.md 57, pmtool/cli.py 52, CHANGELOG.md 42,
  pmtool/cli_index.json 24. Get them with the same loop, printing
  `git show --cc --format= --name-only $h`, then `sort | uniq -c | sort -rn`.
- **The conflicts moved from one shared file to the next.** I re-derived
  each period over the seed's ranges (seed lines 500, 527, 541). Each
  number is the count of hand-resolved merges in
  `git rev-list --merges <range>`:
  - **Up to `128c240^`** (before conflict-free-lists): 54 of 127.
    CHANGELOG.md 40, README.md 27, app.css 16, index.html 14, app.js 9.
    This matches the seed.
  - **`128c240..5a08ea7`:** 105 of 247. README.md 87, SKILL.md 25,
    cli.py 21, CHANGELOG.md 2, and 0 for app.css, app.js and index.html.
    This matches the seed: the removed lists stopped conflicting.
  - **`5a08ea7..e3a28f7`** (after the README split): 15 of 35, 14 of them
    in README_AGENTS.md. This matches the seed, except README.md: I count
    4 where seed line 541 says 3.
  - **`e3a28f7..47bbb35`:** 91 of 234, 82 of them in README_AGENTS.md.
  - **The spike's own figure re-derives exactly.** Over the last 300
    merges at `47bbb35` (`git rev-list --merges -n 300 47bbb35`), 117 are
    hand-resolved and 96 of those touch README_AGENTS.md. At that sha the
    repo has 1,433 commits and 645 merges, as docs/spikes/tech-stack.md:3,
    :104 and :108-109 say.
  - **The latest fix is too recent to judge.** README_AGENTS.md has been
    generated from per-feature fragments since `9374739` (merged
    2026-11-29 20:20). In `9374739..$R`, 8 of the 9 merges are
    hand-resolved, 5 of them in README_AGENTS.md. Most of those 9 merges
    brought main into branches that started before the fix, so the
    history does not yet show whether the fix stopped the conflicts. The
    spike's done criterion was "under 10 in the next 100 merges"
    (tech-stack.md:201).
- **README.md size.** README.md went from 38 lines to 750 lines before the
  split (seed line 730). It is 132 lines at `$R` (`wc -l README.md`); the
  test's cap is 200.

### 4.4 Flaky tests under load (`flaky-serve-tests-port-and-identity`)

- **Seed attempts.** The seed lists 4 attempts (lines 419-485): 1 failed,
  then 3 worked, all three observed by QA. Two of the flakes "were real pm
  serve bugs" (process identity), and a third was a third bug (line 418).
- **What QA observed.** QA passed six named test targets (three test
  classes and three single tests), each listed 5 times, to one
  `scripts/run_tests.py` run under load: 70 test cases, all OK, in 138 s.
  The worker had said it ran them 30 times each. QA ran fewer repetitions;
  it did not contradict the worker's 30 (docs/qa/sprint-10.md:75,
  docs/qa/sprint-10/cli.md:37). *Corrected in review: "six named tests 5
  times each (70 OK)" read as 30 runs giving 70; the 70 counts test cases
  inside the listed classes, over 5 repetitions.*
- **Making flakes visible.** `pm merge` now prints a FLAKY line and files
  each flaky test in triage (seed lines 452-466, observed in
  sprint-11.md:95). A flake QA hit later is triage #53
  (docs/qa/sprint-12.md:31-33).
- **Flakes were still being fixed on 29 Nov.** 10 non-merge commits name a
  flaky test in their subject. Five of them, all on 2026-11-29, belong to
  `s20-flaky-tests` (merged as `b6481ed`).
  `git log --no-merges --format='%h %ad %s' --date=short $R | grep -i flak`
- **Flakes that were product bugs.** changes/s20-flaky-tests.md:1-2 names
  two product bugs in the board server as the cause of two flaky tests.
  Line 3 is a third product change, to `pm home migrate`.
- **Why it has not stopped: the machine.** Chrome lost its connection
  mid-module twice in one day of long runs (sprint-18.md:375-385). The
  spike measured under load 25 to 55 from other workers
  (tech-stack.md:5). Nothing in the history shows the problem ending; it
  shifted from ports to load and timing.

### 4.5 The others in the seed (for completeness)

- **Board header width bugs** (`header-overflow-untested-widths`): 6
  attempts in the seed. Three failed because each change was measured at
  a few named widths and the gaps broke (lines 302-401). QA records
  attempt 11 as worked (sprint-18.md:496-497).
- **Headless lead ends its turn** (`headless-lead-ends-turn`): the spike
  claimed background subagents keep a headless lead alive; real runs
  showed the opposite (seed lines 559-606). A prompt rule failed; the fix
  was foreground calls.
- **Rejected merge picked up from main**
  (`rejected-merge-picked-up-from-main`): `7d21991` was rolled back off
  main after a worker had already merged it into
  `pm/plugins-core-wiring` (`ccff3d0`). The fix builds merges in a
  temporary worktree (seed lines 619-651). Check with
  `git log --oneline --ancestry-path 7d21991..ccff3d0`.
- **Tests that fail inside an agent session**
  (`tests-fail-inside-agent-session`): adding one host marker took edits
  to 8 test files (seed lines 262-268).

## 5. What it cost, where the docs record cost

The repo records cost in a few places only.

- **Squad-lead dogfood:** $2.78 and 92 turns for two leads, six
  invocations and 7 tasks on a toy repo (docs/squad-live-dogfood.md:17,
  :177-179).
- **Squads spike experiments:** $0.0008 to $0.142 per headless session.
  Each fresh session writes 13 to 18k tokens of system prompt to the cache
  (docs/squads-spike.md:282-295).
- **The first real Insights analyst run: $1.77**
  (docs/insights-store.md:812-813). Its caps are $2 and 40 turns per run
  (docs/insights-store.md:638) and $0.50 and 12 turns per question
  (:815-823).
- **CPU per `pm` call:** about 250 ms; `pm --version` costs 184 ms
  (docs/spikes/tech-stack.md:13, :28-29). The scripts are not in the repo
  (tech-stack.md:226), so the figure can be re-measured, not re-derived.
- **One full check run:** 1,325 s wall and 1,733 CPU-s under load
  (tech-stack.md:79).
- **Browser sweep:** 66.8 min serial (tech-stack.md:83, also commit
  `b916844`).
- **QA pass check times:** `pm test` times are recorded in each QA report,
  for example 93 to 349 s (sprint-10.md:27-31, sprint-11.md:32-38) and
  224 s and 347 s in Sprint 18 (sprint-18.md:249, :438-439).
- **Test time per QA module** is in each report's module table, up to
  1,933 s for `test_board_s12.py` (sprint-18.md:421).

## 6. What failed

- **A worker stopped mid-run by a usage limit.** Commit `c2c8134`
  (2026-11-29 02:37 -0300) is titled "QA tidy: checkpoint of work in
  progress (worker cut off by usage limit)".
  docs/qa/sprint-18/tidy.md:3-4 says "Run 1 (cut off by a usage limit, its
  work checkpoint-committed) and run 2". The repo says "usage limit". It
  does not say it was an account spend limit, how long work stopped, or
  what else stopped with it.
- **A spike's write-up overwrote another spike's knowledge page.** On
  2026-11-29 the request assistant linked the older `db-postgres-spike`
  page to `tech-stack-spike` as related reading. Merging the new spike
  wrote its write-up over that page, twice, the second time with the PM's
  `pm kb spike` by hand (docs/kb/design.md:829-837). Fixed in `e5ea2e4`
  (2026-11-29 19:02), merged as `fefb249`
  (changes/kb-spike-overwrites-linked-page.md:1-12).
- **A worker's unsafe delete command: not found in the repo.** I searched
  docs, changes/, CHANGELOG.md, README_AGENTS.md, CONTRIBUTING.md, the
  skill and commit messages for rm/delete/unsafe/destructive and found no
  record of it. The nearest records:
  - QA declined to run install.sh with an empty HOME because it "targets
    `/.agents`, `/.claude`..." (docs/qa/sprint-14/hosts.md:84,
    sprint-14.md:241; triage #65).
  - The next pass tested install.sh with stub `mkdir`, `ln`, `mv` and `rm`
    first in PATH, which refuse any path outside the temp root
    (docs/qa/sprint-15/standalone.md:28-29, docs/qa/checklist.md:309-313).
  - Workers overwrote each other's scratch files once, giving a misleading
    test result. That is "the PM's worker brief; not in the repo" (seed
    line 782).
- **Claimed outcomes that were not borne out.**
  - The project's first Insights run found the knowledge base saying
    "worked" for fixes the next QA pass found broken: "the outcome was
    written at merge by the session that made or merged the change, from
    its own tests" (docs/kb/design.md:359-362).
  - The PM itself wrote that masking "converged only when the approach
    changed (round 7)". Round 7's "worked" was written in the same minute
    as the change, and the last QA verdict was "not converged"
    (docs/design/insights-2.md:61-68).
  - The engine's figures behind this were: 13 outcomes recorded in the
    same minute as their change, 10 of them "worked", against 24 observed
    later (9 worked, 8 partly, 7 failed)
    (docs/design/mocks/insights-2/data.js:59-65). *Corrected in review:
    these are the attempts of the five problems in that finding ("Outcomes
    of the five problems' 37 attempts", data.js:62), not the whole live
    knowledge base, and the file is a design mock's data, said to match the
    engine's output (docs/insights-check.md:219-226).* Those figures come from
    the live knowledge base on 29 Nov (docs/insights-check.md:223-226) and
    cannot be re-derived from the committed seed.
  - The response was a rule: every outcome now says "claimed" or
    "observed" (changes/kb-outcome-claimed-until-observed.md,
    docs/kb/design.md:357-390).
  - In the seed, 22 of the 37 attempts have a QA-observed outcome. The
    other 15 have none (section 4 command).
- **Merges damaged by hand conflict resolution:** four `@media` blocks lost
  their closing brace (seed line 500, commit `6fef895`).
- **Real-home writes from a worktree** (P0, Sprint 18): see section 3.
- **A spike's claim corrected by real runs:** `headless-lead-ends-turn`
  (section 4.5, docs/squads-spike.md "What real runs showed").

## 7. Could not be re-derived from the repo (left out or flagged)

- **The exact number of sprints**, and which numbered sprints (19 to 24)
  were closed rather than planned. The live store holds it. The spike's "20
  sprints" (tech-stack.md:57) is its own count.
- **Tasks delivered per sprint:** the QA reports quote `pm sprint show`. I
  report their numbers but cannot recompute them.
- **Which role made a commit** (PM, squad lead, worker, QA) and which model
  each role ran. Git has one author name and a co-author trailer naming a
  model, not a role.
- **The total cost of the project** in money or tokens. Only the runs in
  section 5 are recorded. No per-sprint or per-task cost is committed.
- **`pm` calls per sprint** (about 700) and the transcript counts
  (13,851 `pm` invocations) in docs/spikes/tech-stack.md:49-58. They come
  from the user's transcripts, outside the repo.
- **Request wait times** (docs/request-wait-spike.md:13-17): read from the
  live store.
- **Knowledge-base attempts after `e3a28f7`.** That includes masking
  attempts 6 to 9, header-width attempts 7 to 11, and the 13-versus-24
  claimed/observed split. The seed stops at `e3a28f7`; later attempts are
  only in the live knowledge base. QA's reports quote some of them.
- **How many merges were rejected because of flaky tests** ("about six
  merges falsely rejected", seed line 431, from the PM's brief).
- **Wall-clock time spent by the human** steering, reviewing or waiting.
- **The worker's unsafe delete command** and an **account spend limit**
  stop, as described in the brief. See section 6 for what the repo does
  hold.

## 8. What the history does not show

- **One project.** Every figure is from one repository, a tool that built
  itself, so the work and the tool under test are the same thing.
- **One user.** One human author steered every sprint. There is no
  evidence about other users, teams or levels of experience.
- **One model family.** All co-author trailers are Claude (Opus 5.5 and
  Fable 5.2). The Codex and Antigravity hosts were added (PR #1, #2), but
  no work in this history is attributed to another model.
- **No controlled comparison.** There is no baseline: nothing was built
  the same way without the PM, squads, QA or the knowledge base. A drop in
  a count after a change (masking bugs per pass, conflicts per file)
  happens at the same time as the change. It is not shown to be caused by
  it.
- **QA is the same system.** The QA squad uses the same models and the
  same tool. Its "observed" is independent of the author's session, not of
  the method.
- **Short and dense.** About 95 hours of commits. Nothing here says how
  the design behaves over weeks, or with the human away for long.
- **Survivorship in the record.** The repo keeps what was committed.
  Abandoned branches, reverted work, transcripts and the live store are
  not in it, so failures that left no commit or doc are invisible.
