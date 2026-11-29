# QA regression suite

The QA squad's own tests (scope: `tests/qa/**`, `scripts/qa/**`,
`docs/qa/**`). They check delivered done definitions end to end, against
throwaway data only: every test sets its own `PM_DB`, `PM_HOME`, `HOME` and
`PM_SECRETS=file` in a temp dir and serves the board on a free port. They
never open the real DB (`~/.servicepm/pm.db`, or `~/.claude/pm/pm.db`
before `pm home migrate`), the Keychain or the live
board on port 8765, and never call a model (the request assistant is
`tests/fake_assistant.py` or a missing binary).

## Running

From the repo root:

```sh
python3 -m unittest discover -s tests/qa -t .            # everything, ~40 min
python3 -m unittest discover -s tests/qa -t . -p test_cli_sprint9.py   # one file
python3 -m unittest discover -s tests/qa -t . -k test_logo              # by name
python3 -m unittest discover -s tests/qa -t . -p test_board_s10.py -k ManualOrderDrag  # one class
```

Each module on its own (times from Sprint 10 and 11 QA, on a shared
machine):

| Module | Command (`-p`) | Needs | Time |
| --- | --- | --- | --- |
| `test_cli_sprint9.py` | `-p test_cli_sprint9.py` | git, python3 | ~3-9 min |
| `test_cli_sprint10.py` | `-p test_cli_sprint10.py` | git, python3, node (runs board JS on API data) | ~4-9 min |
| `test_cli_sprint11.py` | `-p test_cli_sprint11.py` | git, python3, node | ~3.5 min |
| `test_board_core.py` | `-p test_board_core.py` | Chrome | ~3 min |
| `test_board_s10.py` | `-p test_board_s10.py` | Chrome | ~5 min |
| `test_board_s11.py` | `-p test_board_s11.py` | Chrome | ~8 min |
| `test_board_pages.py` | `-p test_board_pages.py` | Chrome | ~3.5-6.5 min |
| `test_board_pages_s10.py` | `-p 'test_board_pages_s10.py'` | Chrome | ~3-5 min |
| `test_board_pages_s11.py` | `-p 'test_board_pages_s11.py'` | Chrome | ~8 min |
| `test_security_s11.py` | `-p test_security_s11.py` | git, python3; Chrome for `BoardInChrome` (skips without) | ~7 min |
| `test_board_s12.py` | `-p test_board_s12.py` | Chrome | ~30 min (the sweep ~13 min) |
| `test_security_s12.py` | `-p test_security_s12.py` | git, python3 | ~20 s |
| `test_cli_sprint12.py` | `-p test_cli_sprint12.py` | git, python3, node | ~3-6 min |
| `test_board_pages_s12.py` | `-p test_board_pages_s12.py` | Chrome | ~6-7 min |
| `test_security_s13.py` | `-p test_security_s13.py` | git, python3 | ~3 min |
| `test_cli_sprint13.py` | `-p test_cli_sprint13.py` | git, python3, node | ~2-5 min |
| `test_board_s13.py` | `-p test_board_s13.py` | Chrome | ~5 min |
| `test_cli_sprint14.py` | `-p test_cli_sprint14.py` | git, python3, node; `/usr/bin/python3` (3.9) for `Python39` | ~6-16 min |
| `test_board_s14.py` | `-p test_board_s14.py` | Chrome; fixed port 8937, so never two runs at once | ~16 min |
| `test_hosts_s14.py` | `-p test_hosts_s14.py` | git, python3, bash (install.sh against a temp HOME) | ~1-2 min |
| `test_security_s14.py` | `-p test_security_s14.py` | git, python3 | ~5 min |
| `test_board_scroll_bottom.py` | `-p test_board_scroll_bottom.py` | Chrome | ~1-2 min |
| `test_standalone_s15.py` | `-p test_standalone_s15.py` | git, python3, bash (install.sh with stubs against a temp HOME) | ~4 min |
| `test_cli_s15.py` | `-p test_cli_s15.py` | git, python3 (bounded CPU load for the races) | see report |
| `test_security_s15.py` | `-p test_security_s15.py` | git, python3 | see report |
| `test_kb_s16.py` | `-p test_kb_s16.py` | git, python3 | ~75 s |
| `test_board_kb_s16.py` | `-p test_board_kb_s16.py` | Chrome | ~45 s |
| `test_board_themes_s15.py` | `python3 scripts/qa/s15_board_lib.py tests` (or `-p test_board_themes_s15.py`) | Chrome (one, started with `--use-mock-keychain`) | ~6 min |
| `test_nudges_s18.py` | `-p test_nudges_s18.py` | git, python3 (a scripted fake lead; bounded CPU load for two races) | ~2.5 min |

One test or class of a module: add `-k NAME` (repeatable), e.g.
`-p test_security_s11.py -k PlantedKeys -k DoctorSecrets` (no Chrome
class), `-p test_board_s11.py -k test_triage_and_inbox_words_agree`.

- `-t .` matters: the modules are imported as `tests.qa.*`.
- The browser modules (`test_board_core.py`, `test_board_pages.py`,
  `test_board_s10.py`, `test_board_pages_s10.py`, `test_board_s11.py`,
  `test_board_pages_s11.py`, and `test_security_s11.py`'s
  `BoardInChrome`) need Google Chrome or Chromium (found the way
  `scripts/board_shots.py` finds it) and **skip** without it. The CLI
  modules need only git and python3 (plus node for a few
  `test_cli_sprint10.py` / `test_cli_sprint11.py` checks).
- `test_security_s11.py` builds its whole planted world once in
  `setUpModule` (~330 CLI commands, every API route, the raw DB bytes), so
  even one `-k` test takes a few minutes.
- **Fake secrets**: the security tests plant fake keys built at run time
  from fragments (`scripts/qa/s11_secrets_lib.py`, `make(variant, tag)`,
  unique per plant), and search for substrings ("probes") of them. **No
  file in the repo may contain a full key literal** (not in tests, scripts,
  reports, screenshots' names or task text): build any new one from
  fragments the same way. Screenshots show only fake keys.
- Run the browser modules one at a time: run alongside other heavy suites
  they can hit "page did not finish rendering in 20s".
- These are **not part of the default `scripts/check.sh`** / `pm test`:
  `scripts/run_tests.py` (parallel and, since repo-leftovers-4, `--serial`
  too) only collects `tests/test*.py`. `scripts/run_tests.py --qa` (or
  `CHECK_QA=1 scripts/check.sh`) adds the `tests/qa` modules.
- `@unittest.expectedFailure` marks an open bug; the comment names its
  slug. A fixed bug shows up as an "unexpected success", which fails the
  run: remove the marker, leave a comment naming the bug and the fix
  commit, and say so in the sprint's QA report.

## Files

| File | Covers |
| --- | --- |
| `test_cli_sprint9.py` | Sprint 9 CLI and API done definitions (one class per task: storage, merge train, plugins kernel/CLI/hooks/trust/example/built-ins, labels, triage, relations, templates, auto-archive, sprint updates, model registry, worker runner, QA on sprint close, merge off main, project rename, feed prefs, squad liveness). Runs the worktree's `bin/pm` in subprocesses in temp git repos; API checks start their own `pm serve --port 0`. Report: `docs/qa/sprint-9/cli.md`. |
| `test_board_core.py` | Sprint 9 board core in headless Chrome: closed sprints, command menu, quick edits and undo, burn-up, new task, Ask the PM, labels, display options, saved views, inbox, bulk edit, relations, the design tasks (header, cards, sheet, strips, phone, touch header, sweep), the logo. Report: `docs/qa/sprint-9/board-core.md`. |
| `test_board_pages.py` | Sprint 9 board pages in headless Chrome: Settings, Models form, Plugins (with a sample plugin), Triage, comments, git links, transcripts, templates, sprint updates, auto-archive, auto-refresh, Squads pages, and accessibility (Tab order, Escape, AX tree names/roles, contrast). Report: `docs/qa/sprint-9/board-pages.md`. |
| `test_cli_sprint10.py` | Sprint 10 CLI and API: lead-foreground-workers, squad-no-budget, merge-lock-per-target, cli-leftovers-3, board-prefs-server (API), settings-gaps (QA route), inbox-important-only (API/CLI), feed-noise-2 (runs the board's feed.js / sprint.js in Node on real API data), the Sprint 9 relation bugs, dropped connections in `pm serve`, the serial test plan. Builds on `S9Case` from `test_cli_sprint9.py`. Report: `docs/qa/sprint-10/cli.md`. |
| `test_board_s10.py` | Sprint 10 board core in headless Chrome: real drag and drop for manual order (`Board.drag`), keyboard and phone Move menu, the Sprint combobox (36 sprints), the Inbox sections and roll-ups, one feed row per edit, scrolling to the bottom (phone expectedFailures), header icons, board-leftovers-3 items. Report: `docs/qa/sprint-10/board-core.md`. |
| `test_board_pages_s10.py` | Sprint 10 pages in headless Chrome: Settings > Board and the QA switch (vs the CLI twin), prefs in two browser profiles (separate `--user-data-dir`) with a localStorage spy and the Sprint 9 key migration, plain-log transcripts (finished, live, mixed), the idle auto-refresh, the matrix and accessibility of the new surfaces. Report: `docs/qa/sprint-10/board-pages.md`. |
| `test_cli_sprint11.py` | Sprint 11 CLI and API: requests waiting on the PM, merge-shows-flaky (triage item per flaky test), plugins-doc-freeze (every path in docs/plugins/design.md), stale /api/burnup and /api/code references, logo-from-tokens (on a temp copy), plugin test order, docs/squads-spike.md, feed noise and the Inbox wording (feed.js in Node), first-QA-fix-batch leftovers, inbox follow-ups, the merge-lock test 10x, re-tests of `inbox --limit` and the serial plan. Builds on `S9Case`/`S10Case`. Report: `docs/qa/sprint-11/cli.md`. |
| `test_board_s11.py` | Sprint 11 board core in headless Chrome: the card peek (keyboard, Space held), closed-sprint leftovers (/squads header, All projects, long names), board-leftovers-3 and first-fix-batch items, no BrokenPipe tracebacks, touch header with 2- and 3-digit counts, tag ellipsis, board-leftovers-4 items, phone re-test (every tab and layout), ResizeObserver notice. Report: `docs/qa/sprint-11/board-core.md`. |
| `test_board_pages_s11.py` | Sprint 11 pages in headless Chrome: Settings button order (every row), the Ask box Tab trap, header words at 1024-1600 mouse/touch, touch header, Inbox follow-ups, feed noise, the Requests panel, auto-refresh re-tests (idle pages, typed text, the note in every modal), 11 pages x 3 widths x 2 themes, accessibility of the new pages. Report: `docs/qa/sprint-11/board-pages.md`. |
| `test_security_s11.py` | Sprint 11 secret masking, adversarial: one test per planted fake key (about 120 agent-writable paths x key variants: task fields, comments, triage, sprint updates, runs, escalations, request assistant, labels/slugs/branches/sprint/view/model/squad/template/prefs fields, commit subjects, transcripts across block, page and live-tail boundaries), searched in every CLI output (text and `--json`), every API route, the server log, the raw `pm.db`/`-wal` bytes, every table and event, archives and files; the user's own text (stored as typed, warned, events masked); over-masking samples; `pm doctor secrets` (and `--fix`); the board in Chrome (DOM, attributes, inputs, AX tree). Report: `docs/qa/sprint-11/security.md`. |
| `test_board_s12.py` | Sprint 12 board core in headless Chrome: Insights (charts vs the API and `pm stats`, widths/themes, empty/one/two-sprint states, keyboard and a11y, kept range, outlier arrow, "Most rework"), where the Insights link shows, the header at 641-1023 px (mouse/touch, both themes, three-digit counts, long names, six pages), the Project combobox, the Filters focus order, the search row's lines, the Requests count past 50, a carried reopened duplicate on the strip, the pinned peek and its ticking time (and the product's peek Chrome suite), the Sprint 11 bugs, every UI write with the page token (no 403), and a sweep of every core surface. Report: `docs/qa/sprint-12/board-core.md`. |
| `test_cli_sprint12.py` | Sprint 12 CLI and API: milestones (every `pm milestone` command, `pm sprint add/set --milestone`, `pm sprint list/show`, `pm status`, the `/api/milestones` and `/api/sprint-milestone` routes), `/api/insights` against `pm stats --sprint all` and `pm stats --by`, sprint updates (CLI, the update `pm sprint close` posts, API), board-leftovers-5 items (reserved plugin keys and `key_clash`, `carriedOver()` in Node on a real closed sprint, the flaky `test_serve_stale` tests 10x alone and with every CPU busy, `/api/requests` `older` with 56 requests, the `board.insights` pref, the served `/squads` page), board-leftovers-6 (plugin pages and `page_clash`, `pm milestone move`, `pm serve --status` on a hung server, `pm request close`'s note in the feed and Inbox), the Inbox's sprint-change wording vs feed.js, and the write token from the CLI side (`pm serve --ensure/--status/--stop --json`, `pm merge`'s board check). Report: `docs/qa/sprint-12/cli.md`. |
| `test_security_s12.py` | Sprint 12 security, adversarial: the board write token (every write route of the route table without / with a wrong, stale or other server's token, header and method variants, token in query/cookie/body, Origin/Host tricks, cross-site simple requests, keep-alive reuse, leaks in GET routes, errors, static files, logs, events, DB, files and `pm serve --ensure/--status`, randomness) and the new masking rules (task-text and transcript maskers on ~130 attack and ordinary-text cases, the identifier refusal through every CLI update path and the board API, doctor on raw identifier rows). `QA_S12_STRICT=1` (or `scripts/qa/s12_security_strict.py`) runs the bugs' expected failures as plain tests. No expected failure left since Sprint 15 (`qa-bug-overmask-word-value-after-meta-name` fixed in mask-gaps-s14, `becb438`; qa-s15-tidy emptied `OPEN_TEXT_BUGS`). Report: `docs/qa/sprint-12/security.md`. |
| `test_board_pages_s12.py` | Sprint 12 pages in headless Chrome: Settings > Milestones (rows vs `pm milestone list`, add, edit, close confirm, reopen, Move up/down by keyboard, a sprint in and out, every width and theme), the strip's milestone line and the Sprint pickers, sprint updates on the strip (post, health, delete confirm, every width and theme, phone), the re-test of `qa-bug-models-remove-confirm-order`, every Settings button row, every Settings write with the token (and after a server restart), plugin pages (`/hello`), accessibility, 13 pages and 4 states x 3 widths x 2 themes. Its expected failures use `known_bug(slug)`: any other error makes an unexpected success. Report: `docs/qa/sprint-12/board-pages.md`. |
| `test_security_s13.py` | Sprint 13 security: re-test of the 7 Sprint 12 security bugs through an agent's `pm`, and ~220 masking cases on the wider assignment and URL rules (quoting, names, CLI flags, URL passwords, invisible and control characters, provider formats), identifiers, over-masking on repo text. No expected failure left since Sprint 14 (mask-gaps-s13 fixed the 7 bugs, qa-s14-tidy removed the 101 markers), so `QA_S13_STRICT=1` changes nothing now. Report: `docs/qa/sprint-13/security.md`; the tidy: `docs/qa/sprint-14/tidy.md`. |
| `test_cli_sprint13.py` | Sprint 13 CLI: re-tests of cli-fixes-s12, `pm request list` (0-120 requests, `--limit`, `--status`, `--waiting`), `pm request close` in every state (feed.js in Node, Inbox), duplicate counts in every counter. Report: `docs/qa/sprint-13/cli.md`. |
| `test_board_s13.py` | Sprint 13 board in headless Chrome: re-tests of board-fixes-s12, the phone board after every page (by URL and link, Back/Forward), the grouped Sprint pickers at scale (6 milestones, 40 sprints), the phone header with a plugin link, duplicate counts on the page. Report: `docs/qa/sprint-13/board.md`. |
| `test_cli_sprint14.py` | Sprint 14 CLI: planner mode for requests (the done definition's main case with `tests/fake_assistant.py`, goal results refused and accepted, a malformed goal from `scripts/qa/s14_fake_goal.py`, `pm request close --sprint/--task`, Undo before and after a plan), `pm sprint delete` (CLI and API), the README split (README.md vs README_AGENTS.md, every SKILL.md command), leftovers-s13 CLI items, Python 3.9 (`Python39`), usage errors, re-tests of `pm status` duplicates and the closed burn-up. Goal tasks are filed with `pm task add --request N` (`file_tasks(rid=)`). One expected failure: `ArgparseValuesMasked.test_ordinary_values_stay` (`qa-bug-usage-error-masks-ordinary-values`). Helpers `scripts/qa/s14_cli_lib.py`, probe `s14_cli_probe.py`. Report: `docs/qa/sprint-14/cli.md`; the tidy: `docs/qa/sprint-15/tidy.md`. |
| `test_board_s14.py` | Sprint 14 board in headless Chrome: the Simple view matrix (390/768/1024/1440/1920 x both themes, every entry point, every Display option before and during, saved views, filters, plugins on and off, reload, exit "exactly as it was", accessibility), the planner request card (Requests panel, Ask box, Inbox), picker scrolling, the phone header with a plugin link, the leftovers (search row, combobox re-click, offline error wording, bulk Sprint menu, Delete sprint line). Server on port 8937; helpers `scripts/qa/s14_board_lib.py`, `s14_board_copy_shots.py`. Report: `docs/qa/sprint-14/board.md`. |
| `test_hosts_s14.py` | Sprint 14 host integrations (PR #1 Antigravity, PR #2 Codex): `install.sh` per flag and flag set against a temp HOME (since Sprint 15 the one install `~/.servicepm/app` and the host links into it; backups, re-runs, unknown options, `--uninstall`, nothing outside the temp HOME, the real home's install folders compared before and after), the four agent markers (`PM_AGENT`, `CLAUDECODE`, `ANTIGRAVITY_AGENT`, `CODEX_THREAD_ID`) in masking, plugin trust and `pm hooks add`, host variables dropped from child processes. Helpers `scripts/qa/s14_hosts_lib.py`. Report: `docs/qa/sprint-14/hosts.md`. |
| `test_security_s14.py` | Sprint 14 security: argparse usage errors that echo values (139 parsers, about 5,700 errors, in process and through `bin/pm`), new variants of the 7 Sprint 13 masking bugs, generated passwords in 9 forms (task text and transcripts), Antigravity `transcript.jsonl`, camelCase over-masking. No expected failure left (mask-gaps-s14, `72e8d7a`; `FIXED` records each bug's fix commit). Helpers `scripts/qa/s14_hosts_lib.py`. Report: `docs/qa/sprint-14/security.md`. |
| `test_board_scroll_bottom.py` | The board page stops scrolling at its last content (board-main-scroll-empty-space), in headless Chrome at 1440/1024/390 x lanes/list/swimlanes x both themes. Also run by `tests/test_board_scroll_bottom.py` with `PM_BROWSER_TESTS=1`. |
| `test_standalone_s15.py` | Sprint 17 standalone ServicePM, CLI only: `pm home status/migrate/--rollback` (dry run, refusals, a real migration, SIGKILL after every step and inside the atomic writes, races with writers, two migrations at once, every leaf command refusing mid-migration, `pm serve` and the migration), `install.sh` with stub `mkdir`/`ln`/`mv`/`rm` (every flag set, bad and relative HOMEs, `--uninstall`, the real home's install folders compared), the PM role (`pm pm claim/release/set`, claim races, preferred host, the one-hour rule, the PM-only gate for every host, forged ids, Codex sub-agents), `hosts.*`/`launch.*` prefs as an agent, model routing (task model and size, rules, `pm route`, `pm run start`). 7 expected failures, one per open bug. Helpers `scripts/qa/s15_standalone_lib.py`, `s15_migrate_kill.py`; probes `s15_standalone_probe.py` (logs in `docs/qa/sprint-15/standalone-logs/`). Report: `docs/qa/sprint-15/standalone.md`. |
| `test_cli_s15.py` | Sprints 15 and 17 CLI: launch-claim races under CPU load (squad launch/resume, worker launch, run start/finish, `pm pm claim`, `pm request close`), stale claims, launch claims hidden from prefs, batched reads vs the unbatched build (`git archive` of `3f97b4b^1`, `scripts/qa/s15_batch_capture.py`) and statement counts, the lazy parser vs a full build (in process and `bin/pm`), the CLI index, usage-error masking by position. 2 expected failures (`qa-bug-usage-error-masks-ordinary-values`). Helpers `scripts/qa/s15_cli_lib.py` (`CpuLoad`). Report: `docs/qa/sprint-15/cli-security.md`. |
| `test_security_s15.py` | The shared masking value reader's adversarial pass: Sprint 14's generator 5x larger at 12-32 characters with no digit forced, kept values counted by cause; 34 new forms in both maskers; nameless limits; samples through an agent's `pm task add`. 69 expected failures (6 open masking bugs), 1 skip (limit). `python3 scripts/qa/s15_strict.py` runs both Sprint 15 CLI/security modules' expected failures as plain tests. Report: `docs/qa/sprint-15/cli-security.md`. |
| `test_kb_s16.py` | Sprint 16 knowledge base, CLI side: every `pm kb` command (text and `--json`), error paths, off for the project, append-only for every host marker, provenance, planted keys masked in every field, briefs for every role and their fence against injection, size limits, injection points (worker launch, sprint close QA task, squad lead, request assistant), board API guards, spike pages at merge, import of the seed, docs. 6 expected failures. Helpers `scripts/qa/s16_kb_lib.py`. Report: `docs/qa/sprint-15/kb.md`. |
| `test_board_kb_s16.py` | The Knowledge page in one headless Chrome: 390/1024/1440 light and dark, HTML/script injection rendered as text, keyboard (G then K, search, open, edit), the user's edits vs agents' writes, remove with Undo and restore, origin labels vs the CLI, the spike page and task links, the page absent when off. 3 expected failures. Screenshots go to a temp dir unless `QA_SHOTS_DIR` is set (the committed set: `docs/qa/shots/sprint-15/kb/`). Skips without Chrome. Report: `docs/qa/sprint-15/kb.md`. |
| `test_board_themes_s15.py` | Sprint 15 board themes in one headless Chrome: 22 themes x Light (OS dark) / Dark (OS light) / System (OS light and dark) x 390/1024/1440 on the board and Settings > Board (overflow, colour tokens from each theme's file, fonts, corners, shadows, status colours, page contrast), first paint on reload per theme and mode, `scripts/contrast_check.py` over every theme, sprint health colours, the gallery and try-before-you-pick, picking and persistence, another tab, Mode vs Theme wording and AX tree, the command menu's Theme rows, Simple view Ask the PM, Sprint 14 board re-tests. 5 expected failures. Temp HOME/PM_HOME/PM_DB, free port; screenshots to a temp dir unless `QA_SHOTS_DIR` is set. Helpers `scripts/qa/s15_board_lib.py`. Report: `docs/qa/sprint-15/themes.md`. |
| `test_nudges_s18.py` | Sprints 18-19 nudges from the reader's side: squad messages to a running lead (fenced at the head of every lead command, once; parallel reads; a reader gone mid-read) and a stopped one (`pm squad wake` with the fake lead: prompt, races with writers, a resume and the lead's first read, the board's POST), unread counts; `pm request wait` woken by a board request, a roadmap goal (approve, edit, re-approve, the 2-hour rule by a back-dated ack), a lead's message and question, with latencies; `needs_pm` at the head of the PM's commands; every failed wake said once (missing or crashing claude, caps, lost session, folder gone, startup death); rights and injection fences. 5 expected failures (4 bugs). Latency evidence in `$TMPDIR/qa-s18-nudges/evidence.jsonl`. Helpers `scripts/qa/s18_nudges_lib.py`. Report: `docs/qa/sprint-18/nudges.md`. |

## Harness and helper scripts (`scripts/qa/`)

| Script | What it does |
| --- | --- |
| `board_qa.py` | Seeds a realistic temp DB, serves it with `pmtool.server.BoardServer`, drives Chrome over CDP (keys, mouse, touch, themes, widths). `python3 scripts/qa/board_qa.py sweep --out DIR` shoots 14 surfaces at 390/1024/1440 in light and dark and checks overflow, header rows, overlaps and contrast. |
| `board_pages_qa.py` | Same idea for the pages: temp DB, git repo, transcripts, a sample plugin. `python3 scripts/qa/board_pages_qa.py --out DIR` shoots every page at the three widths and both themes and writes `results.json`. |
| `s9_probe.py` | Runs the worktree's `bin/pm` against a throwaway DB for ad-hoc probing (`DB CWD pm-args...` or `--script DB CWD FILE`); refuses the real DB. |
| `s9_cli_defs.py` | Prints done definitions (`pm task show SLUG --json`, read-only). |
| `s9_sprint_tasks.py` | Prints a sprint's delivered tasks (`retro.done`) with titles: `python3 scripts/qa/s9_sprint_tasks.py "Sprint 9"` (`--defs` adds done definitions). Use it so the report has one row per delivered task. |
| `s9_bugs.py` | Lists tasks labelled `qa` + `bug` and all triage items (read-only), for the report's bug list. |
| `board_qa.py` (Sprint 10 additions) | `EventCDP` keeps CDP events (e.g. `Input.dragIntercepted`); `Board.drag(src, to, end="drop"\|"escape")` makes a real HTML5 drag: mouse pressed on the grip and moved with the button held, `Input.setInterceptDrags` hands the drag back, the rest is replayed with `Input.dispatchDragEvent` carrying Chrome's own drag data; `seed_s10` (36 sprints, merges, a QA bug, comments); `lane_ids`, `db_order`, `card_point`, `set_order`. |
| `board_pages_qa.py` (Sprint 10 additions) | `seed_s10` (QA-switch projects, plain/live/mixed transcript logs, a task with no runs), `Browser` (a second Chrome profile on the same server), a localStorage spy, network logging; sets the last project with `PUT /api/prefs` (`board.last-project`). |
| `s10_core_shots.py` | `python3 scripts/qa/s10_core_shots.py OUTDIR`: Sprint 10 board-core screenshots (drag held, combobox, Inbox, phone bottom, bulk confirm, Filters disclosure) at 390/1024/1440, light and dark. |
| `s10_probe_drag.py` | `python3 scripts/qa/s10_probe_drag.py [OUTDIR]`: prints the page's drag events for a mouse drag and a touch long-press (shows why touch drag can't be driven headless). |
| `s10_probe_misc.py` | `python3 scripts/qa/s10_probe_misc.py OUTDIR WHAT...` with WHAT in `detail-sprint`, `bulk-confirm`, `multi-drag`, `phone-bottom`: one-off probes with screenshots. |
| `s10_refresh_debug.py` | `python3 scripts/qa/s10_refresh_debug.py [SHOT_DIR]` (`--sheet` for the Reload-under-the-sheet case): the auto-refresh diagnostic (prints `pmBoardRefresh.safeReason()` and what blocks an idle reload). |
| `s10_copy_shots.py` | `python3 scripts/qa/s10_copy_shots.py [SRC_DIR]`: copies the representative pages screenshots into `docs/qa/shots/sprint-10/pages/`. |

| `board_qa.py` (Sprint 11 additions) | `Board.key_down` / `key_up` / `hold(key, seconds, during)` (a held key with repeats, for the peek); `seed_s11` (long project, sprint and squad names); `add_counts(conn, waiting, triage, requests)` (real data for the header counts); `sweep --s11` (18 surfaces). |
| `board_pages_qa.py` (Sprint 11 additions) | `Harness(fake_assistant=True)` (else `PM_CLAUDE_BIN` points at a missing binary), `Harness.view_size(width, height, theme, touch)`, `seed_s11` (QA bugs, a closed-sprint merge, a milestone), `button_rows(h)` (every Settings button row, DOM and on-screen order), `S11_PAGES`, `--s11`. |
| `s11_secrets_lib.py` | The security harness: `World` (temp `PM_DB`/`PM_HOME`/`HOME`, `PM_SECRETS=file`, `bin/pm` in subprocesses, own `pm serve --port 0`), `make(variant, tag)` (fake keys from fragments), `build()` (plants every path), `leaks(world, plant)` (searches every location). `python3 scripts/qa/s11_secrets_lib.py --md` builds a world and prints the leak table (path x variant x where found). |
| `s11_secrets_fake_claude.py` | Stand-in for `claude` behind `PM_CLAUDE_BIN`: makes the `pm request ask/result` and `pm task add` calls a real assistant makes, with keys in every field, and a failing run. |
| `s11_secrets_browser.py` | `python3 scripts/qa/s11_secrets_browser.py DIR`: plants the same keys into `board_pages_qa.Harness` and reads 11 pages, every planted task's sheet and every transcript viewer (DOM text, attributes, inputs, AX tree), with screenshots. |
| `s11_cli_docpaths.py` | `python3 scripts/qa/s11_cli_docpaths.py docs/plugins/design.md`: every repo path a doc names, and whether it exists. |
| `s11_cli_tasks.py` | `python3 scripts/qa/s11_cli_tasks.py [SLUG...]`: detail, notes and comments of tasks (read-only `pm task show`). |
| `s11_core_probe.py` | `python3 scripts/qa/s11_core_probe.py OUTDIR WHAT...` (peek, closed, header, allproj, combo, settings, triage, squadsbtn, phone): board-core probes with screenshots. |
| `s11_core_copy_shots.py` | Copies the board-core bug and representative shots into `docs/qa/shots/sprint-11/core/`. |
| `s11_pages_probe.py` | `python3 scripts/qa/s11_pages_probe.py OUTDIR WHAT...` (`tabs:PATH[:N]`, `tabto:PATH:SEL[:THEME]`, `js:PATH:EXPR`, `shot:PATH:W[:THEME[:touch]]`). |
| `s11_pages_copy_shots.py` | Copies the pages shots into `docs/qa/shots/sprint-11/pages/`. |
| `run_modules.py` | `python3 scripts/qa/run_modules.py OUTDIR test_a.py [test_b.py ...]`: runs the modules one after another (cwd = the checkout the script is in, so imports resolve there), one log per module in `OUTDIR`, and a line per module (ran, failures, errors, skipped, expected failures, unexpected successes, seconds) in `OUTDIR/summary.txt`. |
| `s12_core_*.py` | Sprint 12 board core: `s12_core_seed.py` (`seed_s12`: Sprint 11's seed plus `metrics`, five closed sprints for Insights' charts, and `solo`, one), `s12_core_sweep.py OUTDIR` (every core surface of Sprints 9-12 at 390/1024/1440 x both themes, with console errors and 403s), `s12_core_probe.py OUTDIR WHAT...` (api, insights, searchrow), `s12_core_peek_suite.py [--keep-home] [LOG]` (the product's peek tests with `PM_BROWSER_TESTS=1`), `s12_core_copy_shots.py` (into `docs/qa/shots/sprint-12/core/`). |
| `s12_security_lib.py` | Sprint 12 security harness: `text_cases()` (masking attack and ordinary-text cases), `visible()` (text as a reader sees it), `Server` (`pm serve --port 0` with a raw-socket client: exact headers, methods, Host), `fill(route)` (a concrete path for each route of the table), `db_state()`. `python3 scripts/qa/s12_security_lib.py text\|transcript` prints the masking matrix. |
| `s12_security_probe.py` | `python3 scripts/qa/s12_security_probe.py idents`: what the identifier check finds in ordinary and secret-holding identifiers (in-process). |
| `s12_security_strict.py` | `python3 scripts/qa/s12_security_strict.py OUTFILE [-k PATTERN]`: runs `test_security_s12.py` with `QA_S12_STRICT=1`. |
| `s12_pages_*.py` | Sprint 12 pages: `s12_pages_lib.py` (`seed_s12`: Sprint 11's pages seed plus four milestones (one overdue, one closed), more sprints, the example plugin `hello` enabled; `WRITES_JS`, a fetch wrapper that records every write and its status; `ms_rows`, `contrast` (computed text contrast inside given roots), `shot_clip`, `press_enter`), `s12_pages_probe.py OUTDIR WHAT...` (`js:`, `shot:`, `tabs:`, `py:FILE` with the harness as `h`), `s12_pages_copy_shots.py` (into `docs/qa/shots/sprint-12/pages/`). |
| `s13_security_lib.py`, `s13_security_strict.py` | Sprint 13 security: attack and keep cases, repo samples, identifier variants (`python3 scripts/qa/s13_security_lib.py text\|transcript\|ident\|samples`); `s13_security_strict.py OUTFILE` runs `test_security_s13.py` with `QA_S13_STRICT=1`. |
| `s13_board_lib.py` | Sprint 13 board: `seed_s13` (fleet: 6 milestones, 40 sprints; dups), picker and phone-screen probes; `python3 scripts/qa/s13_board_lib.py OUT py:FILE`. |
| `s14_cli_lib.py`, `s14_cli_probe.py`, `s14_fake_goal.py` | Sprint 14 CLI: `GoalMixin` (a goal request planned by the PM's SKILL.md steps), `skill_commands()`; the probe prints what pm says (`python3 scripts/qa/s14_cli_probe.py Probe.<name>`); the fake assistant records whatever goal result it is told to (malformed ones too). |
| `s14_board_lib.py`, `s14_board_copy_shots.py` | Sprint 14 board: `seed_s14` (Sprint 13's seed plus the `qa-panels` plugin), `plan_goal()`, `STATE_JS` / `full_sig()` (the board "exactly as it was"); `python3 scripts/qa/s14_board_lib.py OUT py:FILE`; shots into `docs/qa/sprint-14/shots/`. |
| `s14_hosts_lib.py` | Sprint 14 hosts and security: `World14` (every host variable removed, `run14(markers=..., tty=..., pty=...)`), `run_pty`, `InstallBox` (install.sh against a temp HOME; `InstallBox.app()`, `link_text(host)` for the `~/.servicepm/app` layout), `real_home_snapshot`; usage-error, variant, generated-password and Antigravity-transcript case builders. Probes: `python3 scripts/qa/s14_hosts_lib.py markers\|install\|usage\|variants\|adversarial\|adversarial-tx`. |
| `s15_standalone_lib.py` | Sprint 17 standalone: `guard` (refuses unless HOME, PM_DB and PM_HOME are inside the box's temp root, `PM_SECRETS=file`, never the real `~/.servicepm` or `~/.claude/pm`), the temp-home `Box`, the stubbed `InstallBox` (stub `mkdir`/`ln`/`mv`/`rm` first in PATH refuse any path outside the temp root). |
| `s15_migrate_kill.py` | Runs `pm` in process and SIGKILLs itself (or holds) at a chosen point of `pm home migrate` (after a step, inside an atomic write, mid file copy, during rollback). |
| `s15_standalone_probe.py` | The probes behind each standalone finding; their output is in `docs/qa/sprint-15/standalone-logs/`. |
| `s15_cli_lib.py` | Sprint 15/17 CLI and security harness: `World15` (a temp pm world with no host marker, racing `bin/pm` processes with `race()`, a fake runner for leads and workers), `CpuLoad` (bounded busy processes, killed on exit), `tree_at` (a commit's `pmtool`/`bin` by `git archive`, no worktree), `parse_like_main` / `full_pm_argv` (lazy parser vs a full build), value generators for the masking pass (`gen_cases15`, `form_cases`, from fragments). |
| `s15_batch_capture.py` | Runs one checkout's pmtool (e.g. a `git archive` of `3f97b4b^1`) to seed a DB and capture board API and `pm` read outputs and statement counts. |
| `s15_strict.py` | `python3 scripts/qa/s15_strict.py`: runs the expected failures of `test_cli_s15.py` and `test_security_s15.py` as plain tests; each must fail on its assertion, none error. |
| `s15_board_lib.py` | Sprint 15 themes harness (on `s14_board_lib.Harness`): temp HOME/PM_HOME/PM_DB guard, one Chrome with `--use-mock-keychain --password-store=basic`, themes switched in the page, `expected()` from each theme file. `python3 scripts/qa/s15_board_lib.py tests [--shots DIR]` (the module), `copy DIR` (into `docs/qa/shots/sprint-15/themes/`), `contrast` (`scripts/contrast_check.py` over every theme), `audit OUT.json --keep-home` (the product's `scripts/theme_audit.py`; it needs the real HOME because `board_shots.Chrome` has no mock-keychain flag, triage #82). |
| `s18_nudges_lib.py` | Sprints 18-19 nudges: `World18` (`World14` plus squad `api` and a scripted fake lead behind `PM_CLAUDE_BIN`: one plan per start, records its prompt and every `pm` output it read; `user`/`as_pm`/`as_lead`/`as_worker`, `times_seen`, `serve()` on port 0), `Waiter` (a background `pm request wait` with its exit time), `fence_parts`/`fences`/`outside_fences`, injection texts. |
| `s16_kb_lib.py` | Sprint 16 knowledge base: `KBCase` (temp HOME, PM_HOME, PM_DB, `PM_SECRETS=file` and a git repo per test; `run_pm(..., agent=MARKER, tty=True)`), `refuse_real`, `fence_parts`/`outside` (split a brief at its fence), `kb_seed`, `KBBoard` (`board_qa.Board` whose Chrome is also killed from `atexit`); `SHOTS` is `QA_SHOTS_DIR` or a temp dir. |

**Board writes need the page token** (since mask-gaps-s11-b, 2e6bb7b):
every write (any method but GET under `/api/`) sends `X-PM-Token`, else
the server answers 403. The helpers send it: `board_qa.Board.api()` and
`board_pages_qa.Harness.api()` use the in-process server's
`srv.write_token`; `ServerMixin.http()` (`test_cli_sprint9.py`) and
`s11_secrets_lib.World.api()` read it from the `<meta name="pm-write-token">`
of their own `pm serve --port 0` page. Pass `token=False` to `Board.api()`,
`Harness.api()` or `ServerMixin.http()` to send a write without it. In-page
writes go through the board's own `api.js`, which sends it; a raw `fetch()`
write in a test must read the meta tag itself.

The `s9_*` helpers take a sprint or slugs as arguments and work for later
sprints too (`python3 scripts/qa/s9_sprint_tasks.py "Sprint 10"`).
