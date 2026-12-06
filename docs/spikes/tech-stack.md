# Spike: does the stack need architecture changes, a library, or Rust?

**Decision: keep the stack (Python standard library, SQLite, `pm serve`, plain JS and CSS, a linked checkout); no dependency and no Rust.** Do four small architecture tasks, in this order: (1) stop hand-editing `README_AGENTS.md`, which is in 96 of the 117 hand-resolved merges among the last 300 (each feature writes its own reference fragment and the tables are generated); (2) cut `pm` start-up by trimming its import graph (masker regexes compiled when first used, plugin state and heavy modules imported only by the commands that need them), from about 250 ms of CPU per call to about 100 ms; (3) make `/api/stats` stop decoding every event on every call (930 ms at 5,000 tasks and 50,000 events, 7 ms on the demo); (4) run the browser sweep's classes in parallel and cut reloads per width (67 minutes, serial). For the secret masker, the change is to its specification, not its technology: write down the forms it promises to catch and stop extending it after each QA sample. A library would not have prevented any of the 26 recorded problems I could read, and a Rust CLI would save at most 3 minutes of CPU per sprint (about 1 minute once the imports are trimmed). Look again at Rust or a packaged runtime only if `pm` is sold as an installed product with a single binary as a requirement, or if a profile after task 2 still shows more than 100 ms of CPU per `pm` call that is not Python's own start-up. Look again at a front-end framework only if view-state bugs like `board-shows-on-another-view` keep recurring after the one-place rule.

Date: 2026-11-29. Task `tech-stack-spike`, Sprint 20, `main` at 47bbb35. macOS, Python 3.15.2 (Homebrew), SQLite through the standard `sqlite3`, rustc 1.100.0. The machine was shared with three workers running test suites: the load average was 25 to 55 throughout, so I give **CPU time** (user + sys, which barely depends on load) as the main number and wall time with its load beside it. Measurement scripts (throwaway, in my scratch folder, not in the repo; see "Reproducing") are named in each section.

## The short version

| Question | Answer | Why, in one line |
| --- | --- | --- |
| Architecture | Yes, four targeted changes; no rewrite | The costs we pay are merge conflicts in one doc file, import-heavy start-up, one unbounded read, and a serial sweep. Each has a local fix. |
| Libraries | No | Nothing slow or fragile here is slow because it is hand-written; a first dependency would turn "link a checkout" into an install with a resolver, for three agent hosts and Python 3.9. |
| Rust | No | `pm` costs about 250 ms of CPU per call, of which about 30 ms is the interpreter and 15 ms the actual query; lean Python gets most of the rest. 700 calls per sprint make the remaining gap about 1 minute of CPU per sprint. |

## Evidence

### Where the time goes in `pm`

`scripts`: `bench_cpu.py` (11 runs each, demo DB from `scripts/demo_story.py`, load 46 to 55), `phases.py` (in-process split), `python3 -X importtime`, `cProfile`.

| Command | CPU median | Wall median (p10) at load ~50 | Wall median (p10) at load ~30 |
| --- | ---: | ---: | ---: |
| `/usr/bin/true` | 3 ms | 7 (6) ms | 5 (4) ms |
| Rust prototype: open the DB, count tasks by status | 7 ms | 17 (12) ms | |
| `python3 -c pass` | 29 ms | 45 (37) ms | 53 (30) ms |
| `python3 -I` + the same query through `sqlite3` | 40 ms | 65 (49) ms | |
| `import pmtool.cli` alone | 137 ms | 646 (416) ms | |
| `pm --version` | 184 ms | 1,088 (642) ms | 338 (207) ms |
| `pm -p bookings status` | 256 ms | 1,396 (1,207) ms | 759 (449) ms |
| `pm -p bookings --json next` | 231 ms | 1,097 (730) ms | 665 (292) ms |
| `pm -p bookings task list` | 217 ms | 1,178 (992) ms | 700 (352) ms |

Wall time is 3 to 5 times CPU time on this machine at this load: the process waits for a core. On a quiet laptop wall time is close to CPU time.

What the 256 ms of `pm status` is made of (from `-X importtime`, `phases.py` and a profile; the profile inflates pure-Python work, so read the shares, not the absolute numbers):

| Part | Share | Notes |
| --- | --- | --- |
| Interpreter start | ~30 ms | Python's floor; nothing in the project changes it |
| Imports of `pmtool.cli` | ~105 ms | 164 modules. The masker alone (`mask_rules`, `text_mask`, `transcript_mask`, `usage_mask`) is about 30 ms, compiling about 170 regexes at import, pulled in by `db.py` through `archive.py` even for `pm --version`. Python 3.15's `_colorize` (argparse colour) is another 27 ms. |
| Building the parser and mounting plugins | ~50% of `main` in the profile | `_register_all`, `register_git` (imports `merge_train`), plugin state opened read-only (`plugins/state.py`) |
| Lazy imports inside `status` | large | `_add_requests_waiting` imports `assistant`, `worker_runtime`, `model_registry` |
| The status query and its text | ~15 to 20 ms, 61 SQL statements | `_status_data` was about 5% of the profiled run |

`pm --version` does no query at all and still costs 184 ms of CPU. So start-up is an import-graph problem. The project has already done the first round (`lazy_parser.py`, the per-command git cache from `check-wall-time`); the next round is about which modules import which.

### How many times agents call `pm`

`count_pm_calls.py` counts Bash tool calls that run `pm` in the Claude Code transcripts for this repo (345 transcript files, main sessions and sub-agents; it counts only, never prints text). It is approximate: the pattern can miss calls through wrappers and can count a `pm` named in a heredoc.

| | Count |
| --- | ---: |
| Bash tool calls | 27,461 |
| Bash tool calls that ran `pm` | 5,406 |
| `pm` invocations in them | 13,851 |
| Per day (Nov 26 to 29) | 2,363 to 2,814 (plus 3,896 lines with no timestamp) |
| Per sprint (20 sprints) | about 700 |
| Top subcommands | `task` 3,214, `squad` 1,212, `kb` 1,097, `request` 983, `status` 810, `merge` 577 |

At 700 calls per sprint, the whole CLI costs about 700 × 0.25 s = **3 minutes of CPU per sprint**. The import trim would save about 2 of them; Rust would save about 1 more. An agent's tool call takes seconds of model time on its own, so neither is visible to the user. Most `pm` calls in the test suite are in-process (`cli.main`, 5,007 calls per check run in the `check-wall-time` profile), where start-up is paid once per process and the parser build is what costs.

### Board server reads

`bench_serve.py`: a `BoardServer` on a free port (never 8765) on a temp DB, 7 runs (demo) or 5 runs (big) per path, statements counted with `set_trace_callback`. Big DB: `board_shots.seed(n_tasks=5000)` plus events padded to 50,000. Load 38 to 43.

| Read | Demo (32 tasks): median | Big (5,000 tasks): median | Size (big) | Statements |
| --- | ---: | ---: | ---: | ---: |
| `/api/tasks?archived=0&sig=1` (the full refresh) | 5.3 ms | 376 ms | 3.0 MB | 12 |
| `/api/squads` | 7.2 ms | 399 ms | 276 KB | 11 |
| `/api/stats` (run badges) | 7.1 ms | **933 ms** | 1.1 MB | 12 |
| `/api/events?since=0` | 4.7 ms | 26 ms | 32 KB | 2 |
| `/api/sprints` | 4.5 ms | 3.3 ms | 1 KB | 4 |
| `/` (the page) | 48 ms | 29 ms | 42 KB | 0 |

The N+1 queries the database spike found are gone: statement counts no longer grow with the board. What grows is Python work and payload size. `prof_route.py` on `/api/stats`: `db.status_history` and `runs.runs_by_task` read every event of the project and `json.loads` each one (28,239 decodes per call). That is the one read that does not scale; the fix is a cache keyed on the last event id or doing the filtering in SQL (`json_extract`), not a faster language. On the demo board every read is under 10 ms. The real board was measured at 3,289 tasks in Sprint 15 (`db-postgres-spike`), so the large case is real.

### The checks

`scripts/check.sh` with `CHECK_JOBS=4`, timed with `/usr/bin/time -l` (`check1.*`), load 25 at the start and 32 to 44 during the run: **1,325 s wall (22 min), 1,154 s user + 579 s sys = 1,733 CPU-s**, exit 0, 3,612 tests (`scripts/run_tests.py --list`). Sys time is a third of the CPU: processes and git, not Python. The `check-faster-again` profile at load 25 to 29 was 568 s wall, so the wall time here mostly measures the other workers' load.

From the shared test-times file (the slowest classes across recent runs): the three `test_real_home_guard.EveryCommandFromACopy*` classes take 66 to 89 s each, then the generated masking tests (`test_mask_generated_causes`, 27 to 48 s), then end-to-end host tests. 3,410 of 3,996 recorded items take under 2 s. The `check-faster-again` profile (one run at load 25 to 29: 568 s wall, 879 CPU-s) found the costs are argparse builds in-process (26%), about 16,500 git subprocesses (a quarter of CPU, most of the sys time) and child start-up; none of them is the test runner's fault, and none would change with pytest or Rust.

The browser sweep (`scripts/browser_sweep.py`, last full run by `browser-test-sweep`): **119 classes in 66.8 min**, one class at a time, one Chrome at a time. The 10 slowest classes are 32 min (48%); they are width sweeps that reload the page per width, page and pointer kind. `test_header_tablet_widths` is 13 widths × 6 pages × 2 pointer kinds = 156 loads at about 1.5 s = its 232 s. 59 classes under 10 s take 4.9 min together. So the sweep is slow by design (serial, reload per width), not because of the home-made CDP client: Playwright or Selenium would load pages at the same speed.

### Size of the code

`git ls-files`, text files only.

| Area | Files | Lines |
| --- | ---: | ---: |
| `pmtool/*.py` | 146 | 61,845 |
| `pmtool/routes/` | 41 | 3,776 (128 `@route` handlers) |
| `pmtool/static/` JS | 162 | 29,762 |
| `pmtool/static/` CSS | 109 | 6,498 |
| `tests/` | 312 | 94,698 (3,623 tests) |
| `tests/qa/` | 35 | 31,856 (1,141 tests) |
| `scripts/` | 80 | 25,099 |
| `docs/` (text) | 94 | 26,556 |

Test-to-code lines: 94.7k against 101.9k of product code (0.93), 1.24 with the QA suites. Largest modules: `cli.py` 2,357, `db.py` 2,252, `mask_rules.py` 2,106, `kb.py` 1,553, `home_migrate.py` 1,549. The masker is 3,388 lines (`mask_rules`, `text_mask`, `transcript_mask`, `usage_mask`) plus about 4,400 lines of masking tests. JS files at the 400-line cap: 3 exactly at 400 (`views-menu.js`, `stale.js`, `plugins.js`), 13 between 390 and 400. CSS files are all small. `db.MIGRATIONS` has 19 steps.

### Merge conflicts and chores (git history)

`merges.py`: a merge whose result differs from both parents (`git show --cc` lists files) is a hand-resolved merge (the same proxy `kb-docs-seed` used). The repo has 1,433 commits in 5 days (Nov 25 to 29), 645 of them merges. Where each was resolved (re-derived on 2026-12-02 with a small read-only script over `git rev-list --merges -n 300`): a hand-resolved merge on main's first-parent line (`git rev-list --first-parent`) counts as into `main`; one off that line whose subject is `Merge branch 'main' into ...` or `Merge main into ...` counts as `main` into a branch; the rest are other merges. The history was rewritten to a new identity on 2026-12-01, so 47bbb35 is no longer on `main`: the same commit is now 4f303da (same tree, date and subject), and both give the same counts.

| Last 300 merges | Count |
| --- | ---: |
| Hand-resolved | 117 (39%): 3 into `main`, 111 of `main` into a worker branch, 3 other (two of `squad/qa` into worker branches, one CLI-index rewrite) |
| ... touching `README_AGENTS.md` | **96** |
| ... touching `README.md` | 22 |
| ... touching `pmtool/cli_index.json` (generated) | 20 |
| ... touching `pmtool/cli.py` | 15 |
| ... touching `skills/pm/SKILL.md` | 13 |
| ... touching `docs/storage.md` | 10 |
| ... touching `db.py` | 5 |
| ... touching `server.py` | 1 |
| ... touching any file under `pmtool/static/` | 1 |
| Hand-resolved merges that do not touch `README_AGENTS.md` | 21 |

The first version of this table said "56 into `main`, 61 of `main` into a worker branch": it counted the 50 `Merge main into pm/...` merges as merges into `main`. With the corrected split, almost every conflict is resolved by a worker or lead bringing `main` into a branch, which confirms task 1 rather than changing it: a conflict-free reference document removes the conflicts where they are actually resolved, before review.

In the last 788 non-merge commits, 22 touch only `README.md`, `README_AGENTS.md` or `cli_index.json` ("keep the API table cell under 300 characters", "Rewrite the CLI index after merging main"), and 31 touch `cli_index.json`. The new-file convention works for code: the server dispatch, `app.js`, the CSS and the changelog have nearly left the conflict list. The cost moved to the reference document.

## The record: would a technology change have prevented it?

26 problem entries (the 10 in `docs/kb/seed/servicepm.json` plus those quoted in this sprint's knowledge briefs; I could not read the live knowledge base, which is the user's data). "Library" and "Rust" mean the candidates below; "architecture" means a change to our own structure.

| Problem | Verdict |
| --- | --- |
| `merge-conflicts-on-shared-lists` | Architecture, cheaper: the remaining conflicts are `README_AGENTS.md` (task 1). No library or language touches it. |
| `readme-became-agent-reference` | Same as above; the split was right, the reference now needs the same file-per-feature treatment. |
| `secret-masking-forms-keep-slipping` | Specification. The forms are an open combinatorial space; no library promises to close it (see Libraries). Deciding the promised scope would have ended the cycle. |
| `secret-over-masking` | Specification and tests (keep-side cases). Write-time masking being irreversible is a deliberate choice that still holds. |
| `flaky-serve-tests-port-and-identity` | No difference: three were real process-identity bugs in our code; a framework's test client would remove the port choice for some tests only. |
| `check-wall-time` | Architecture of the tests (git subprocesses, parser builds), already worked on; pytest or Rust no difference. |
| `chrome-sweep-cost` | Test design: page loads per width, serial. Parallel classes make it cheaper (task 4); a browser library no difference. |
| `chrome-orphans-after-tests` | Process lifecycle; Playwright manages its browsers and would have made it cheaper, at the price of a dependency for the suite. |
| `header-overflow-untested-widths` | Process (which widths are tested) and demo data; no technology difference. |
| `line-clamp-cuts-mid-word` | CSS behaviour; no difference. |
| `theme-state-colours-told-apart` | Test coverage; no difference. |
| `board-shows-on-another-view` | View state set from two places. A front-end framework that renders from state might have prevented it; the one-place rule did, for free. |
| `board-server-stale-after-merge` | Architecture: the install is a link to a live checkout that `git merge` rewrites under a running process. A versioned install (a snapshot per release) would prevent it; a compiled binary would too, but so does copying. Relevant to packaging (below). |
| `file-state-tmp-rename-race` | Our code (shared temp name); keeping that state in SQLite would have prevented it. Fixed. |
| `double-launch-race`, `pm-role-claims`, `message-over-stdout-once` | Concurrency design; Postgres or Rust would have the same bugs (the database spike showed this for claims). |
| `detached-start-dies-silently`, `headless-lead-ends-turn`, `hosts-subagent-identity` | Behaviour of detached processes and of the agent hosts; a supervisor service would help the first, but "no always-on service" is the user's choice. Language no difference. |
| `rejected-merge-picked-up-from-main` | Process (merge in a temp worktree); fixed. |
| `board-requests-hidden-from-pm`, `nudge-must-be-tested-from-the-reader` | Specification; no difference. |
| `kb-brief-frame-injection` | Prompt-security design; no difference. |
| `slow-board-reads-n-plus-1` | Fixed by batching (statement counts are now flat); what remains is `/api/stats` (task 3). Rust would make it faster by a constant; the fix is to stop reading every event. |
| `tests-fail-inside-agent-session` | Test hygiene (inherited environment variables); no difference. |

Tally: a library or Rust would have **prevented none** of them and made one cheaper (`chrome-orphans-after-tests`). An architecture change prevents or cheapens six (`merge-conflicts-on-shared-lists`, `readme-became-agent-reference`, `board-server-stale-after-merge`, `file-state-tmp-rename-race`, `chrome-sweep-cost`, `slow-board-reads-n-plus-1`). The other nineteen are about process, specification and tests. The home migration (`home_migrate.py`, 1,549 lines) was a data-layout change; its entry was not in what I could read.

## 1. Architecture

**Yes: four targeted changes. No: everything else on the list.**

| Candidate | Verdict | Evidence |
| --- | --- | --- |
| `README_AGENTS.md` as one hand-edited file | **Change (task 1)** | 96 of 117 hand-resolved merges; 22 doc-only chore commits. Command and route tables can be generated from `cli_index`/argparse help and `@route(doc=)` (the server docstring already is); prose per area goes in fragments the way `changes/` does. |
| `pm` import graph | **Change (task 2)** | 184 ms of CPU for `pm --version`; the masker's regexes compiled on every call; plugin state read for commands that never use plugins. |
| `/api/stats` and the full refresh at large sizes | **Change (task 3)** | 933 ms and 28,239 JSON decodes per call at 5,000 tasks; `/api/tasks` sends 3 MB. |
| Browser sweep shape | **Change (task 4)** | 66.8 min, serial; 48% in 10 width-sweep classes. |
| `server.py` dispatch and `routes/` | Keep | Already a route registry (128 handlers, 4 path checks left in `server.py`), 1 conflict in 117, reads under 10 ms on the demo. |
| `db.py` and the migration list | Keep | 5 conflicts in 117; 19 migrations; the database spike's decision holds. `db.py` at 2,252 lines could be split by area some day; no recorded cost. |
| JS feature modules, 400-line cap, numbered CSS | Keep | `pmtool/static/` is in 1 conflict in 117: the trade still pays. The cap does push 16 files to 390 to 400 lines, so features get split where a line count says rather than where the design says; worth watching, but no problem is recorded against it. |
| How leads, workers and sessions start and are tracked | Keep | The recorded problems are detached-process and host behaviour; a supervisor service would help but is ruled out by the user. |
| Plugin loading | Trim only (inside task 2) | Mounting reads plugin state on every command. |
| `pmtool` vs `scripts` split | Keep | No recorded cost. |
| Test suite shape (process per class, fork server, Chrome gated) | Keep | Costs are git subprocesses and parser builds (`check-wall-time`), not the runner. |
| Secret masker | **Change the specification, not the code** | Nine rounds; each QA pass samples the same combinatorial space. Write the promise (provider formats, private keys, URL credentials, known stored values, assignments to secret-looking names, with the listed separators and quoting; invisible-character folding) as the grammar test's scope, treat a QA find outside it as a scope decision instead of a bug, and accept documented misses. The architecture (write-time, irreversible, writer-aware) is the right kind of thing for "never store a secret an agent pasted"; what it lacks is an edge. |

## 2. Libraries

**No dependency.** What stdlib-only is worth: `install.sh` links one checkout into Claude Code, Codex and Antigravity with nothing to install, it runs on macOS's own Python 3.9, there is no build step, upgrades are `git pull`, agents never debug a resolver, and the licence story is the Python licence alone. What it costs: hand-written code (the CDP client, the runner, the masker, the HTTP layer) to own and test. A first runtime dependency means a virtual environment or a vendored copy per host, a pinned version that works on 3.9 to 3.15, and an install that can fail. It would have to pay for that with a recorded problem it fixes; none does.

| Candidate | Verdict | Why |
| --- | --- | --- |
| Web framework or ASGI server (Flask, Starlette with uvicorn) | No | Demo reads are 3 to 7 ms; the slow read is our own event decoding. A framework would add import time to the server and nothing to `/api/stats`. |
| CLI library (click, Typer) | No | The cost is building a parser with hundreds of commands; click builds one too, and Typer adds its own imports. `lazy_parser.py` already does what they would. |
| ORM or query builder (SQLAlchemy, Peewee) | No | Queries are 8 µs each (database spike) and now batched; plugins get a raw `sqlite3` connection by contract. An ORM adds import time on every `pm` call (not measured here). |
| Front-end framework, bundler, TypeScript | No | No build step is part of the product; the recorded front-end problems are CSS and width coverage. A type check over the existing JS with JSDoc (`tsc --checkJs`, dev-only, Node is on the machine) would not change the install; there is no recorded type bug to justify it yet. |
| pytest (with xdist) | No | It would run the existing unittest classes, but the custom runner's fork server, per-class temp homes, retry and FLAKY banner would have to be rebuilt as plugins; none of the check's measured costs is the runner's. A dev-only dependency at most. |
| Playwright or Selenium in place of `board_shots.py`'s CDP client | No | Page loads cost the same; Playwright downloads its own browsers (hundreds of MB) and needs Node or a pip package. It would have made `chrome-orphans-after-tests` cheaper; that one is fixed. |
| Secret detection: `detect-secrets` (Yelp, Apache-2.0, Python), `gitleaks` (MIT, Go binary), `trufflehog` (AGPL-3.0, Go) | No as a dependency; maybe as data | They are built to scan repositories and report findings: provider-token formats, private keys, keyword assignments and high-entropy strings. From what I know of them, they do not fold invisible or combining characters, do not unescape JSON inside prose, and do not judge over-masking in ordinary task text, which are most of QA's recent finds; I have not checked their current versions. `trufflehog`'s AGPL would be a problem for selling. Worth one small task: compare our provider list with `gitleaks`' rule list (a TOML file of regexes, MIT) and copy missing formats as data, with attribution. |
| Vendoring a single-file library | No candidate | Nothing above is single-file, and nothing small would replace a measured cost. |

## 3. Rust

**No.** The candidates and what each would buy, from the numbers above:

| Part | Interface | What it buys | What it costs |
| --- | --- | --- | --- |
| The whole CLI | A separate binary | `pm status` from about 256 ms of CPU to about 10 ms (prototype floor 7 ms). After task 2 the gap is about 90 ms: 700 calls × 0.09 s ≈ **1 minute of CPU per sprint**. | Rewriting 62k lines, or two CLIs side by side; tests call `cli.main` in-process 5,007 times per check and would have to spawn a binary; plugins are Python and receive a `sqlite3` connection; per-platform binaries for three hosts; agents and contributors in two languages. |
| `pm serve` | A separate binary | `/api/stats` faster by a constant factor | The board's 128 route handlers and the plugin routes are Python; task 3 removes the cost with a cache. |
| The masker | A Python extension | Regex compile at import (about 30 ms) and the masking performance test (21 CPU-s per check) | A build step and wheels for every platform; making the regexes lazy gets the start-up part for free. |
| The store | Extension or binary | Nothing: SQLite is already native; statements take about 8 µs. | |

The prototype (`rust/status.rs`, 30 lines, linked against the system `libsqlite3`, no crates, built with `rustc -O` in my scratch folder) opens the demo DB and counts tasks by status in 7 ms of CPU, against 40 ms for the same query from `python3 -I` and 256 ms for `pm status`. The users are one person on a laptop and agents calling `pm` about 700 times a sprint; at a quarter of a second each that is invisible next to the model's own seconds per tool call. Per-call latency times call count does not reach the cost of a build step.

## Recommendation, in order

1. **Reference fragments for `README_AGENTS.md`** (1 to 2 days, one worker; low risk). Generate the command and API tables from `cli_index.json` and `@route(doc=)`; move each area's prose into `docs/reference/<area>/<feature>.md` fragments assembled into `README_AGENTS.md` by a script that a test checks is current (as `changes/` and `CHANGELOG.md`). `tests/test_readme.py` keeps its coverage rule against the assembled file. Done when: a repeat of `merges.py` over the next 100 merges shows `README_AGENTS.md` in under 10 hand-resolved merges (today 96 of 300, so about 32 per 100), and `tests/test_parallel_features.py` adds a doc fragment on both branches with zero conflicts.
2. **Trim `pm`'s start-up** (1 day; low risk). Compile the masker's rules on first use, not at import (`db.py` → `archive.py` → `text_mask`); keep `merge_train`, `assistant`, `worker_runtime` and `model_registry` out of the parser build and `pm status`'s path; skip the plugin-state read for built-in commands that plugins do not hook; check whether `ArgumentParser(color=False)` avoids `_colorize` on 3.15. Add a test that budgets the modules `pm --version` imports (as the statement counts are budgeted). Done when: `bench_cpu.py` shows `pm --version` under 80 ms and `pm status` under 120 ms of CPU on the demo DB, and the `check-wall-time` profile's parser-build share drops.
3. **Bound `/api/stats`** (1 day; medium risk, the run badges must not change). Cache `status_history` and `runs_by_task` per project keyed on the last event id, or filter in SQL with `json_extract`, so a call costs work proportional to new events. Done when: `bench_serve.py` on the 5,000-task DB shows `/api/stats` under 100 ms with the same JSON as before (compare the bodies), and a statement-count test covers it.
4. **A faster browser sweep** (1 day; medium risk, Chrome flakes under load). Run 3 or 4 classes at once (each already has its own profile folder and server) and change the widest sweeps to resize the viewport (`Emulation.setDeviceMetricsOverride`, already used by 10 test modules) instead of reloading where a reload is not what is tested. Done when: a full sweep finishes in under 30 min with no new flaky classes in two runs.
5. **The masker's specification** (half a day, the PM and QA rather than a worker). Write the promised scope at the top of `tests/test_mask_grammar.py` and in `docs/`; QA files finds outside it as scope proposals. Optional follow-up: compare provider formats with `gitleaks`' rules and copy missing ones as data.

### Re-measured on 2026-12-06: both targets are met

Sprint 20's QA measured cold `/api/stats` at 141 to 166 ms and `pm status` at 197 ms of child CPU, at a one-minute load of 37 to 39. Re-measured on a quiet machine (Apple M4, 4 performance and 6 efficiency cores; one-minute load 4.2 to 6.1, `fseventsd` using one core throughout, every other process under 20 % of a core) with `scripts/spike/bench_serve.py build OUTDIR 5000 50000`, then `time OUTDIR/big.db demo 5`, and `scripts/spike/bench_cpu.py 5 OUTDIR/demo.db bookings`. Each commit was measured in its own temp worktree with its own scripts and its own fixture. Stats numbers are wall time, median of 5 (the in-process server's CPU per request was within 3 ms of it); `pm` numbers are the child's CPU time (user + sys), median of 5.

| Code | `/api/stats` cold, default sprint | cold, `sprint=all` | `pm status` CPU | `pm --version` CPU |
| --- | --- | --- | --- | --- |
| 8fe41d12 (stats task merged) | 44 ms | 46 ms | 87 ms | 80 ms |
| 61dda805 (start-up task merged) | 61 ms | 52 ms | 57 ms | 13 ms |
| v0.6.0 | 49 ms | 50 ms | 76 ms | 13 ms |
| 154a65f7 (release tag of 2026-12-03) | 49 ms | 69 ms | 78 ms | 14 ms |
| main at 1f2af8d0 | 45 ms | 48 ms | 88 ms | 21 ms |

Targets: stats under 100 ms, `pm status` at most 120 ms, `pm --version` at most 60 ms. All are met at every point since the tasks landed, and `compare` still finds every sprint scope identical to the old reads. QA's numbers were the load: on this machine child CPU time is not independent of load, because at a load of 39 on 10 cores much of the work runs on the efficiency cores, which spend more CPU time on the same work (88 ms became 197 ms; stats wall time 45 ms became 166 ms). Read a speed target only at a one-minute load under about 6.

`pm status` has grown from 57 to 88 ms of CPU since the start-up task (19 ms of it before v0.6.0; the demo story also grew). The largest single piece today: `triage.new_count` builds every triage item (`list_items`) only to count the new ones, and when there are items it imports `skill_source_outputs` to attach source attributions, which pulls in `skills`, `skill_sources`, `model_registry` and `source_folder` (about 20 ms of imports; `pm status` loads 222 modules against 179 at 61dda805). Counting without the attributions (a `list_items` flag that skips them, used by `counts`) would give most of that back if the headroom is needed.

Do nothing about: a web framework, a CLI library, an ORM, a front-end framework or bundler, pytest, Playwright, Postgres (decided in `db-postgres-spike`), Rust.

## If the product is sold later

Selling would bring requirements this spike did not optimise for: a `LICENSE` file (the repo has none), installation without a git checkout, and updates without `git pull`. The cheapest path keeps the stack: a versioned install (a copy or a `python -m zipapp` file per release instead of a link to a live checkout), which also prevents `board-server-stale-after-merge`. A single native binary would need either a Rust rewrite (above) or a bundler such as PyInstaller (a build per platform, not measured here). Stdlib-only means the dependency licence list is just Python's, which helps in a sale. None of this should change the technical answer now.

## What I did not measure or could not know

- **Quiet-machine wall times.** The load never went below 25; wall numbers are 3 to 5 times CPU at load 50. CPU times are the reliable figures; a quiet laptop's wall time should be close to them, but I did not see it.
- **The live knowledge base.** It is the user's data (`~/.skillpm`), so I used the seed file and the problems quoted in this sprint's knowledge briefs: 26 entries, not all 27, and some entries truncated.
- **Calls per sprint** come from regex over transcripts: approximate both ways, and blind to `pm` calls made by other hosts (Codex, Antigravity) or outside this repo's transcript folders.
- **A full browser sweep** was not run (67 min, and the machine was loaded); I used the last full run's summary.
- **The real board's size today.** The 3,289 tasks are from Sprint 15's spike; the 5,000-task DB is synthetic (`seed()` titles, padded events), so its event mix is not real.
- **Library numbers**: import times of click, SQLAlchemy and Flask, Playwright's page-load speed, and the current features of `detect-secrets`, `gitleaks` and `trufflehog` are from memory, not measured or checked here.
- **The Rust CLI** is a 30-line floor, not a port: the real one would do argument parsing, masking on writes and output formatting, so 10 ms is a lower bound.
- **Python 3.9** (macOS's own) start-up and import times were not measured; 3.9 has no `_colorize`, so `pm` is probably somewhat faster there.

## Reproducing

The scripts are throwaway and were not added to the repo; the PM may file `bench_cpu.py` and `bench_serve.py` as `scripts/spike/` helpers if the numbers should be re-run after tasks 2 and 3. Each takes a temp DB (never the real one) built by `make_dbs.py OUTDIR 5000 50000`, which writes `demo.db` (`demo_story.seed_story`) and `big.db` (`board_shots.seed(n_tasks=5000)`, events padded to 50,000):

- `bench_cpu.py N DB PROJECT`: wall and child CPU per command (the `pm` table).
- `phases.py ARGS`: one `pm` command in-process: import time, `main` time, subprocesses started, SQL statements.
- `bench_serve.py DB PROJECT N`: board reads over HTTP on a free port, with statement counts.
- `prof_route.py DB PROJECT tasks|stats|squads`: one route handler under `cProfile`.
- `merges.py N`: hand-resolved merges among the last N and the files in them.
- `count_pm_calls.py`: `pm` calls in this repo's Claude Code transcripts (counts only).
- `rust/status.rs`: `rustc -O -o status status.rs`, then `./status DB PROJECT`.
