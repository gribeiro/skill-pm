# QA report: Sprints 15, 16 and 17

QA parent `qa-sprint-15` ("QA of Sprint 15", filed in Sprint 16) covers
three sprints:

- **Sprint 15** (closed): "Theme system for the board: 20 themes, each in
  light and dark": **53 delivered** (`python3 scripts/qa/s9_sprint_tasks.py
  "Sprint 15"`, `retro.done`).
- **Sprint 16** (active): "Project knowledge base for agents (built-in
  plugin)": **10 done** so far (`pm sprint show "Sprint 16"`; the sprint has
  no retro yet, so `s9_sprint_tasks.py` prints 0): the five knowledge base
  tasks and five of this round's QA tasks. The other 29 are open (this
  report, its parent and the 27 bugs below).
- **Sprint 17** (planned, every task done): "Standalone ServicePM: one
  install and DB for all hosts, PM selection, model routing": **12 done**
  (`pm sprint show "Sprint 17"`; no retro, so `s9_sprint_tasks.py` prints 0).

**Main tested by every part: `72e1335`** (Merge pm/theme-shots-qa, after
every merge of the three sprints). This report ran no product test of its
own; it collects the parts below (their own runs, and the lead's
verification runs, which matched each count).

| Part | Task | Report | Main tested | Module (tests, expected failures) |
| --- | --- | --- | --- | --- |
| Tidy the QA suites | `qa-s15-tidy` | [sprint-15/tidy.md](sprint-15/tidy.md) | `72e1335` | 22 Sprint 9-14 modules updated and re-run: all OK, 1 expected failure |
| Standalone home, install.sh, PM role, routing (Sprint 17) | `qa-s15-standalone` | [sprint-15/standalone.md](sprint-15/standalone.md) | `72e1335` | `test_standalone_s15.py` (85, 7) |
| CLI and security: claims, batched reads, CLI index, masking | `qa-s15-cli-security` | [sprint-15/cli-security.md](sprint-15/cli-security.md) | `72e1335` | `test_cli_s15.py` (34, 2), `test_security_s15.py` (105, 69) |
| Knowledge base (Sprint 16) | `qa-s15-kb` | [sprint-15/kb.md](sprint-15/kb.md) | `72e1335` | `test_kb_s16.py` (51, 6), `test_board_kb_s16.py` (10, 3) |
| Themes, gallery, Mode vs Theme, Simple view Ask (Sprint 15) | `qa-s15-themes` | [sprint-15/themes.md](sprint-15/themes.md) | `72e1335` | `test_board_themes_s15.py` (34, 5) |
| This report and the regression index | `qa-s15-report` | this file | `72e1335` (squad/qa) | none new |

Source letters in the tables: T = tidy.md, St = standalone.md, CS =
cli-security.md, K = kb.md, Th = themes.md, pm = read through `pm`.

## Result

| Sprint | Rows | Pass | Fail | Not tested |
| --- | --- | --- | --- | --- |
| Sprint 15 | 53 | 36 | 3 | 14 |
| Sprint 16 (done so far) | 10 | 6 | 4 | 0 |
| Sprint 17 | 12 | 3 | 5 | 4 |
| **All** | **75** | **45** | **12** | **18** |

**27 bugs filed this round: 1 P0, 4 P1, 22 P2** (11 also labelled
`security`); every fail names one. **Masking: not converged** (see
"Masking convergence"). Of Sprint 14's 18 QA bugs, all done now: 16
re-tested pass, 1 fails again in a new way (the usage-error fix now
over-masks), 1 has no test (`qa-bug-request-state-tmp-file-race`).

"Not tested" means no part checked the task's done definition; each row
says why. Parents are judged by their children: fail if one fails, pass
if all pass, else "not tested (in part)".

## Sprint 15 (base `72e1335`)

| # | Task | Source | Result | Evidence / bugs |
| --- | --- | --- | --- | --- |
| 1 | theme-mechanism (2f881d0) | Th | pass | Theme separate from mode in Light, Dark, System; no flash on reload for every theme in 3 modes (66 reloads, app.js held back); fonts, corners, shadows as each file says; 22 themes discovered by `GET /api/themes`; contrast check 22 x 742, 0 failed (`EveryThemeInChrome`, `ThemeFiles`, `Gallery`). Next to it: `qa-bug-direction-md-calls-mode-switch-theme-swit` (P2, wording). |
| 2 | check-faster-again (cd65092) | - | not tested | Its done definition is a timing (30 % faster, median of 3, 5 passes in a row); no part re-timed `scripts/check.sh`. `pm test` on main passed (CS 87.4 s, T 81.7 s), with no before figure. |
| 3 | theme-picker (b097f92) | Th | pass | Gallery of 22 cards in each theme's real colours, fits at 390/1024/1440 in four modes, keyboard and AX radiogroup, a pick survives reload, follows to another tab; command menu Theme rows. Bug next to it: `qa-bug-gallery-esc-ignored-for-a-hover-preview` (P2). |
| 4 | themes-well-known (f1f700b) | Th | **fail** | Ten files, contrast 0 failed, lanes/P0-P2/danger Delta E >= 15. Sprint health is not checked apart: Gruvbox On track = At risk (Delta E 0, both modes): `qa-bug-sprint-health-colours-not-told-apart` (**P0**), `ThemeFiles.test_sprint_health_colours_tell_apart` (xfail). |
| 5 | themes-original (2b83b22) | Th | pass | Ten originals with their own fonts/corners/shadows, bundled fonts load, Sightline AAA; Gloaming's health pair (12.6 / 14.8) is part of the P0 above. |
| 6 | qa-sprint-14 | T | pass | QA deliverable: [sprint-14.md](sprint-14.md); its modules re-run on `72e1335` by T, all OK. |
| 7 | db-postgres-spike (968218e) | K | not tested | A doc-only spike (docs/db-spike.md); no part read the doc against its done definition. K saw its knowledge base page (`pm kb list --tag spike` lists it). |
| 8 | qa-s14-tidy | T | pass | QA deliverable; the Sprint 13 modules it tidied run OK on `72e1335` (T). |
| 9 | qa-s14-cli | T | pass | QA deliverable; `test_cli_sprint14.py` 53 OK, 1 expected failure (T, after filing goal tasks with `--request N`). |
| 10 | qa-s14-board | T | pass | QA deliverable; `test_board_s14.py` 43 OK (T, 4 markers removed). |
| 11 | qa-s14-hosts-security | T | pass | QA deliverable; `test_hosts_s14.py` 29 OK (updated for the standalone layout), `test_security_s14.py` 182 OK, 0 expected failures (T). |
| 12 | qa-s14-report | T | pass | QA deliverable: [sprint-14.md](sprint-14.md). |
| 13 | simple-view-ask-button (f9e28a5) | Th | pass | Header button at 1024/1440, floating button at 390, both open the Ask box and return focus; off: `#ask-head` hidden; keyboard and name (`SimpleViewAsk`). |
| 14 | qa-bug-goal-plan-takes-other-requests-tasks | T | pass (fixed, 5696e5a) | `GoalUndo.test_two_goals_in_one_sprint` marker removed, passes. |
| 15 | qa-bug-simple-view-commands-open-hidden-panels | T, Th | pass (fixed, 4b57b33) | Requests panel opens with Enter; "Show Activity" not offered in Simple view (PM decision). Bug next to it: `qa-bug-cmdk-click-show-requests-does-nothing` (P2, a click instead of Enter). |
| 16 | db-contention-test (in 75a0b1b) | CS | pass | In the default suite; `pm test` on main PASS (CS). Not re-run under extra load (CS "Left undone"). |
| 17 | db-batch-task-reads (3f97b4b) | CS | pass | 45 outputs byte-identical to the unbatched build; `/api/tasks` 12 statements at 240 tasks (729 before), constant from 120 to 240 (`BatchedReads`). `pm status` 41, within its documented 50; not filed. |
| 18 | mask-gaps-s14 (72e8d7a) | CS, T | **fail** | Parent of rows 26-33 and 38; fails while row 26 fails. Its 9 bugs' own cases all pass (T removed 42 markers in `test_security_s14.py`, 1 in `test_security_s12.py`). |
| 19 | fixes-s14 (d9ba4f0) | T, Th | pass | Parent of rows 14, 15, 24, 25, 34-36, 40: all pass. |
| 20 | theme-shots-qa (72e1335) | Th | pass | `scripts/theme_audit.py` re-run: 0 failed over 44 theme x mode combinations x 23 scenes at 1440, 3 warnings (disabled controls); contact sheet exists; README documents choosing and adding a theme. Run with the real HOME: see "Deviations". |
| 21 | leftovers-s15 (421ba0d) | Th | not tested (in part) | Parent of rows 22-23: row 23 passes, row 22 not tested. |
| 22 | leftovers-s15-1 | - | not tested | No part covered its four items (handler errors echoing values, `PM_REQUEST` in the env drop list, sprint delete and saved views/snoozed triage, the Undo next line). |
| 23 | leftovers-s15-2 | Th, T | pass | Shift+V/V open next to a visible control, Escape keeps focus; purple edge stays (PM decision); one "Anywhere" bullet; QA README paths (T). |
| 24 | qa-bug-goal-close-sprint-no-tasks | T | pass (fixed, 8e5e84c) | `GoalClose.test_sprint_with_no_tasks_is_refused`; marker removed. |
| 25 | qa-bug-goal-withdraw-wording | T | pass (fixed, 7a79123) | `GoalUndo.test_withdraw_wording` marker removed. |
| 26 | qa-bug-usage-error-echoes-split-or-dash-value | CS, T | **fail** | The leak is fixed (split and dash-first values in 6 x ~110 usage errors, `S14BugsRetest`; 6,981 Sprint 14 usage errors, 0 leaks). The fix masks **every** value after an unknown flag (`pm task list --sprint "Sprint 15"` prints `--sprint [masked]`): `qa-bug-usage-error-masks-ordinary-values` (P2), a regression from the positional rule (746bbe3) that breaks Sprint 14 QA's keep guard `ArgparseValuesMasked.test_ordinary_values_stay` (now xfail). Fail by CS point 4. |
| 27 | qa-bug-url-password-at-then-symbol-kept | CS, T | pass (fixed) | `@` then `! % * & ^ $ ~ + =` at 3 lengths (`S14BugsRetest`). Next to it: `qa-bug-url-password-at-word-then-slash-kept`, `qa-bug-url-password-before-escaped-quote-or-pipe` (P2). |
| 28 | qa-bug-unquoted-password-with-stop-char-kept | CS, T | pass (fixed) | The 12 stop characters in the unquoted forms. Next to it: `qa-bug-unquoted-password-judged-on-a-cut-part` (P2). |
| 29 | qa-bug-escaped-json-u0022-quotes-kept | T, CS | pass (fixed) | Markers removed in `test_security_s14.py`, passes; CS: the escaped-JSON fix holds. |
| 30 | qa-bug-assigned-secret-over-256-chars-tail-kept | T, CS | pass (fixed) | Markers removed, passes; CS: the over-256 fix holds. |
| 31 | qa-bug-curl-u-joined-password-kept | T | pass (fixed) | Marker removed, passes. |
| 32 | qa-bug-whsec-base64-starting-with-slash-kept | T | pass (fixed) | Marker removed, passes. |
| 33 | qa-bug-aws-id-joined-by-underscore-in-task-text | T | pass (fixed) | Markers removed, passes. |
| 34 | qa-bug-simple-view-popovers-lose-focus | Th | pass (fixed) | Display and Views not at the corner; Escape keeps focus on a shown control (`Sprint14Fixes`). |
| 35 | qa-bug-simple-view-keeps-owner-stripe | T, Th | pass (PM decision, 6e0b061) | The edge marks needs-you, not the owner; `test_needs_you_edge_stays_in_simple_view`. |
| 36 | qa-bug-combobox-reclick-same-point-no-select | T, Th | pass (fixed, eeb0151) | Demo and fleet, 30 % and 50 %: text selected on reopen. |
| 37 | qa-bug-request-state-tmp-file-race | - | not tested | No test since Sprint 14 (seen once in ~10 runs then); no part tried to reproduce it. |
| 38 | qa-bug-overmask-word-value-after-meta-name | T | pass (fixed, becb438) | `test_security_s12.TextMasking.test_keep_camel_word_value` passes; `OPEN_TEXT_BUGS` emptied. |
| 39 | plugin-conn-contract (in 210959e) | - | not tested | Docs only; no part read docs/plugins/authoring.md for it. Its done definition ("the doc tests pass") is covered by `pm test` on main passing (CS), not checked on its own. |
| 40 | qa-bug-cmdk-enter-runs-recent-not-top-match | T, Th | pass (fixed, 615d88c) | "Order by title" is the top match and Enter runs it. |
| 41 | leftovers-s15-b (e3a28f7) | St, Th | not tested (in part) | Parent of rows 42-46: rows 44-45 pass, 42, 43, 46 not tested. |
| 42 | leftovers-s15-b-1 | - | not tested | SKILL.md wording on `pm sprint delete` and its CLI table not checked by any part. |
| 43 | leftovers-s15-b-2 | - | not tested | The docs' agent-marker lists not read; the behaviour (every marker in `plugin_trust.AGENT_ENVS` for masking and trust) passes in K (`test_every_marker_is_an_agent_for_masking_and_trust`). |
| 44 | leftovers-s15-b-3 | St | pass | install.sh with HOME empty, missing, a file, `/`, `//`, `///`: exit 2 before any write (`test_bad_homes_refused_before_any_write`, stubs). A relative HOME is a new bug, filed against standalone-home (Sprint 17 row 1). |
| 45 | leftovers-s15-b-4 | Th | pass | Items 2 and 4 by reading the code; item 1 not checked, item 3 (test speed) not re-timed. |
| 46 | leftovers-s15-b-kb | - | not tested | Its three items (kb_brief logged before the runner check, `qa.kb_section`'s unused argument, the QA brief heading's date) not checked by any part. |
| 47 | leftovers-s15-c (210959e) | CS, Th | not tested (in part) | Parent of rows 48-53 (and row 39): rows 49, 51, 53 pass, 48, 50, 52 not tested. |
| 48 | leftovers-s15-c-1 | - | not tested | A product flaky-test fix; not repeated by any part. |
| 49 | leftovers-s15-c-2 | CS | pass | `LaunchRaces`: 5 rounds x 6 racers under CPU load, exactly one lead per round; worker launch, run start/finish, pm claim, request close races; stale claims (`StaleClaims`). |
| 50 | leftovers-s15-c-3 | - | not tested | A product flaky-test fix; not repeated by any part. |
| 51 | leftovers-s15-c-4 | Th, T | pass | Item 1 (squads.js singular) checked; item 3 by T; item 4 not re-measured. |
| 52 | leftovers-s15-c-6 | K | not tested | `pm kb spike --all` was not run on this project (that would read the real store). K found the same warning for a page saved by hand (`qa-bug-kb-spike-all-warns-page-exists`, P2), counted against kb-spike-results. |
| 53 | leftovers-s15-c-7 | CS | pass | Lazy parser vs a full build: `-h` of 167 commands, 792 usage errors per value, 58 edge command lines identical; `bin/pm` 34 top-level commands identical; a plugin's own parser hooks (`LazyParserInProcess`, `LazyParserThroughPm`). |

Tally: **36 pass, 3 fail, 14 not tested**. The fails: one leaf with a P0
(row 4), one leaf whose fix regressed (row 26) and its parent (row 18).

## Sprint 16 (base `72e1335`; done so far)

| # | Task | Source | Result | Evidence / bugs |
| --- | --- | --- | --- | --- |
| 1 | kb-design-store (a8348a8) | K | **fail** | Every `pm kb` command with and without `--json`, error paths, off for the project, append-only for every host marker, provenance, masking of planted keys in every field, docs: pass (`TestCommands`, `TestAppendOnly`, `TestProvenance`, `TestMasking`, `TestDocs`). Bugs: `qa-bug-kb-worker-claims-checked-outcome` (P2, security), `qa-bug-kb-agent-can-turn-kb-off` (P2, security), `qa-bug-kb-one-attempts-plural` (P2). |
| 2 | kb-briefs (fc0f425) | K | **fail** | Every role, every body field inside the fence byte for byte, size limits, selection order, injection points (worker launch, sprint close QA task, squad lead, request assistant): pass. Entry titles are outside the fence: `qa-bug-kb-brief-titles-outside-fence` (**P1**, security). |
| 3 | kb-board-page (f19ca31) | K | **fail** | API token and provenance guards, 390/1024/1440 light and dark, HTML/script injection as text, keyboard G then K, edits, remove with Undo: pass (`TestBoardAPI`, `test_board_kb_s16.py`). Bugs: `qa-bug-kb-checked-label-cli-board-disagree` (P2), `qa-bug-kb-headings-uppercase-names` (P2). Residual (documented since Sprint 12, not filed): a local client that fetches `/` gets the write token. |
| 4 | kb-spike-results (03e58f9) | K | **fail** | Merge saves the page, warning without a Decision line, long docs, masking, board spike page: pass (`TestSpikePages`, `test_7_spike_page_and_task_links`). Bugs: `qa-bug-kb-spike-all-warns-page-exists` (P2), `qa-bug-kb-spike-any-task-absolute-path` (P2). |
| 5 | kb-docs-seed (5d26548) | K | pass | Seed validates, imports, second import adds nothing; never overwrites; claims shown "imported"; malformed files write nothing; masked; end-to-end worker cycle; guide (`TestImport`, `TestEndToEnd`, `TestDocs`). |
| 6 | qa-s15-tidy | T | pass | QA deliverable; 22 modules OK on `72e1335` (lead's run matched). |
| 7 | qa-s15-standalone | St | pass | QA deliverable; `test_standalone_s15.py` 85, 7 xfail (lead's run matched). |
| 8 | qa-s15-cli-security | CS | pass | QA deliverable; `test_cli_s15.py` 34/2, `test_security_s15.py` 105/69 (lead's run matched). |
| 9 | qa-s15-kb | K | pass | QA deliverable; `test_kb_s16.py` 51/6, `test_board_kb_s16.py` 10/3 (lead's run matched). |
| 10 | qa-s15-themes | Th | pass | QA deliverable; `test_board_themes_s15.py` 34/5 (lead's run matched). |

Tally: **6 pass, 4 fail, 0 not tested**. Every knowledge base task but the
seed fails on a P1 or P2 of its own.

## Sprint 17 (base `72e1335`)

| # | Task | Source | Result | Evidence / bugs |
| --- | --- | --- | --- | --- |
| 1 | standalone-home (b068eda) | St, T | **fail** | `pm home status/migrate/--rollback`: dry run writes nothing, refusals, real migration (rows equal, old home frozen), SIGKILL after each of 10 steps and inside the atomic writes, races with writers, every one of 144 leaf commands refuses mid-migration; install.sh every flag set, unknown flags, bad HOMEs, `--uninstall`, real home's install folders unchanged: pass (`HomeMigrateReal`, `HomeKills`, `HomeRaces`, `EveryCommandRefuses`, `InstallFlags`). Bugs (all P2): `qa-bug-rollback-drops-non-event-writes`, `qa-bug-killed-migrate-journal-tmp-blocks-rerun`, `qa-bug-migrate-misses-foreground-pm-serve`, `qa-bug-install-relative-home-dangling-links`. T updated `test_hosts_s14.py` for the new layout (drift). |
| 2 | db-atomic-writes (75a0b1b) | CS | pass | Launch claims, run start/finish, pm claim, request close raced by 6-8 processes under CPU load: one winner, losers exit 2, no lost update, no claim left (`LaunchRaces`, `RunAndRequestRaces`, `StaleClaims`). |
| 3 | host-presence-pm-role (4479b91) | St | **fail** | Claim, release, set, 6-way claim race, preferred host and the one-hour rule, the 19 PM-only commands refused for other sessions, forged ids, prefs as an agent: pass (`PmRoleBasics`, `PreferredAndIdle`, `PmOnlyGate`, `PrefsAsAgent`). Bugs: `qa-bug-pm-hosts-0-turns-off-pm-gate-real-db` (**P1**, security), `qa-bug-claim-after-release-prints-demotion` (P2). Documented limit (triage #79): a session is its id. |
| 4 | task-model-routing (edac0a6) | St | pass | Task model and size, rules (order, first match, each condition, update/remove), skipped models warned, `pm route` per host, rule writes gated, `pm run start` records the route (`TaskModelAndSize`, `RouteRules`, `RouteWritesGate`, `RunStartRecordsRoute`). `pm worker launch --help`'s default is stale: triage #80. Board parts (bulk model buttons) not tested. |
| 5 | standalone-docs (d70603b) | St | pass | README.md, README_AGENTS.md, SKILL.md describe home and migration, install flags, PM role, sub-agents, routing (`StandaloneDocs`); two claims are contradicted by the bugs of rows 1 and 3, counted there. |
| 6 | leftovers-s17-tests (af98ded) | St, CS, T | **fail** | Parent of rows 8-12; fails while row 12 fails. |
| 7 | leftovers-s17-product (d6ec700) | St | **fail** | Codex sub-agent parent and claim before project pass (`test_subagent_worker_rights_only`, `test_claim_before_project`). A sub-agent or worker drops the PM's role with `pm pm release --force`: `qa-bug-subagent-worker-release-force-drops-pm` (**P1**, security). Host alias form and bulk model buttons (board) not tested. |
| 8 | leftovers-s17-1 | - | not tested | The theme manifest parser's wrapped `word:` line was not exercised; all 22 theme files load (Th). |
| 9 | leftovers-s17-2 | CS | not tested (in part) | Item 4 passes (launch claims hidden from `GET /api/prefs` and `pm prefs get`, `ClaimsHidden`); items 1-3 and 5 are product test hygiene, not checked. |
| 10 | leftovers-s17-3 | T | not tested (in part) | Item 4 (QA helpers file goal tasks with `--request N`, markers removed) done by T, `test_cli_sprint14.py` OK; items 1-3 (tmp-rename races, `_state_lock`, `#cmdk-q` `aria-expanded`) not checked. |
| 11 | leftovers-s17-4 | CS | not tested (in part) | Item 2 (lazy imports, the CLI index: `cli_index.build()` equals `pmtool/cli_index.json`, `CliIndex`) passes; items 1, 3-8 not checked. |
| 12 | leftovers-s17-5 | St, T | **fail** | (2) Codex sub-agent parent: fails on the release bug of row 7; (3) claim before project: pass; (4) QA docstrings naming `~/.claude/pm/pm.db`: fixed by T; (1) host alias form: not tested (board). |

Tally: **3 pass, 5 fail, 4 not tested**.

## Checklist sections (docs/qa/checklist.md)

| Section | Result | Evidence |
| --- | --- | --- |
| 1. Delivered tasks | done, with gaps | 75 rows above; 18 not tested (each with its reason). |
| 2. Tests | pass | `pm test` on main `72e1335` PASS (CS, 87.4 s); on the tidy branch PASS (T, 81.7 s); on this branch: see "pm test". |
| 3. Use the product: web UI | pass, with bugs | See "Board surfaces and widths". |
| 3. Use the product: CLI | pass, with bugs | See "CLI". |
| 3. Use the product: accessibility | pass, with bugs | See "Accessibility". |
| 4. Regression | pass | T: all 22 Sprint 9-14 modules OK on `72e1335`, 1 expected failure (`qa-bug-usage-error-masks-ordinary-values`). |
| 5. Bugs | done | 27 filed, supervisor-level, labels `qa` + `bug`, in Sprint 16 (list below). |
| 6. Report | done | This file, the five part reports, 6 new modules and 8 helper scripts. |
| 7. Done definitions against main | done | Every part tested `72e1335`. |
| 7. Board, every surface | pass, with bugs | Themes and the Knowledge page at 390/1024/1440 light and dark; older surfaces through the re-run modules (T). |
| 7. Drag and drop | not tested this round | No sprint changed it; the Sprint 10/11/14 modules that drive it run OK (T). |
| 7. CLI | pass, with bugs | Every command touched, with and without `--json`, error paths exit 2 with `{"error": ...}` (CS, St, K). |
| 7. Accessibility | pass, with bugs | See "Accessibility". |
| 7. Regression | pass | As section 4. |
| 7. Secrets | fail | Not converged: 6 new masking bugs (CS); kb fields masked in every output (K). |
| 7. Bugs / Report / Regression tests | done | Bugs filed, reports written, modules added (README and checklist updated). |
| 7. QA never fixes product code | pass | No product file changed by any part or this report. One QA deviation: see "Deviations". |
| 8. Simple view matrix | pass | `test_board_s14.py` 43 OK (T); Ask button (Th). |
| 8. Planner mode with the fake assistant | pass | `test_cli_sprint14.py` OK with `--request N` (T). |
| 8. install.sh per flag | pass, with a bug | `test_hosts_s14.py` 29 OK (T), `InstallFlags` (St); relative HOME: `qa-bug-install-relative-home-dangling-links`. |
| 8. Host markers in masking and plugin trust | pass | `test_hosts_s14.py` OK (T); every marker for kb writes (K); host ids for the PM role (St). |
| 8. Security (usage errors, variants, generated passwords) | fail | `test_security_s14.py` 0 expected failures (T); usage errors over-mask, generated-password families kept (CS). |
| 9. Since Sprint 15 | new | Added by this report from the parts' rows: themes, Chrome with a temp HOME, knowledge base, home migration, install.sh with stubs, PM role, model routing, races, CLI index, masking convergence pass. |

## Board surfaces and widths

| Surface | Widths | Modes / themes | Result | Source |
| --- | --- | --- | --- | --- |
| Board (lanes) | 390, 1024, 1440 | 22 themes x Light (OS dark), Dark (OS light), System (OS light and dark) | pass: no horizontal scroll, tokens, fonts, corners, shadows, status colours, page contrast | Th `EveryThemeInChrome` |
| Board, first paint on reload | 1440 | 22 themes x 3 modes | pass (no flash) | Th |
| Settings > Board (theme gallery) | 390, 1024, 1440 | 22 themes x 4 modes | pass; Esc during a hover preview fails (P2) | Th `Gallery` |
| 23 scenes of `scripts/theme_audit.py` | 1440 | 22 themes x light, dark (System) | pass: 0 failed, 3 warnings (disabled controls) | Th (real HOME, see "Deviations") |
| Command menu (Theme and Mode rows, Go to) | 1440 | light, dark | pass; click on "Show requests" and "Go to Board" off the board fail (P2) | Th |
| Simple view header, Ask the PM | 390, 1024, 1440 | default and Greenbar, light and dark | pass | Th `SimpleViewAsk` |
| Knowledge page (list, entry, edit, remove, off) | 390, 1024, 1440 | light, dark | pass; upper-case headings and labels disagreeing with the CLI fail (P2) | K `test_board_kb_s16.py` |
| Knowledge spike page, task sheet section | 1440 | dark / light | pass | K |
| Simple view matrix (Sprint 14) | 390, 768, 1024, 1440, 1920 | default, light and dark | pass (re-run) | T `test_board_s14.py` |
| Every other page (Sprints 9-14 modules) | 390, 1024, 1440 | default, light and dark | pass (re-run) | T |
| Settings > Models host alias form, bulk model buttons | - | - | not tested (St is CLI only; no board part covered them) | - |

Older pages were swept in the default theme only; the other 21 themes
are covered by the theme sweeps (board, Settings > Board) and the
product's 23 scenes at 1440.

## CLI

Pass, with the bugs listed. `pm home status/migrate/--rollback`, `pm pm
claim/release/set/status`, `pm route`, `pm task --model/--size`, rule
commands, `pm prefs` as an agent (St); launch and run commands under
races, `pm request close`, the lazy parser over all 167 commands and
subcommands, usage errors (CS); every `pm kb` command, `pm kb brief`,
`import`, `spike` (K). Every one with and without `--json`; error paths
exit 2 with `{"error": ...}`. CLI bugs: the usage-error over-masking,
the migration and PM role bugs, five of the kb bugs.

## Accessibility

Pass, with one bug. Theme gallery: AX `radiogroup "Theme"` with 22 named
radios, one checked; `group "Mode"` in Settings and the header; Tab lands
on the checked card, arrows try, Enter/Space pick, Tab leaves in one step
(Th). Simple view Ask button: Tab, Enter, role, name, `aria-keyshortcuts`,
focus ring (Th). Knowledge page: G then K, search, Tab to a row, Enter
opens with focus on the title, Edit by keyboard, Escape returns focus,
every control named (K); its section headings are exposed upper case
(`qa-bug-kb-headings-uppercase-names`, P2). Contrast:
`scripts/contrast_check.py` 22 themes x 742 checks, 0 failed; page
contrast in the pinned modes at three widths, 0 findings (Th).

## Masking convergence

**Verdict: not converged** (CS point 5, [sprint-15/cli-security.md](sprint-15/cli-security.md)).
Sprint 14's own generator (1,767 cases) keeps 0 on main, so mask-gaps-s14
closed what Sprint 14 found. A 5x larger generator with irregular values
(4,000 values, 34,578 cases after exemptions, no digit forced) keeps
**142 of 3,924 values (3.6 %)** in task text, in three families: values
of letters only or under three classes (P1), unquoted values judged on a
cut part or as code, URL passwords with `@word` or digits before `/ ? #`.
Of 34 new forms, 22 are kept (unknown secret names, block/space forms,
URL ends `\"` and `|`). 6 new masking bugs (1 P1, 5 P2), plus the
usage-error over-masking. The reader itself held; what remains is the
judge, the unquoted end rules, the URL end set and the list of names.

Knowledge base: `secret-masking-forms-keep-slipping` attempt 6 is
**mixed** (CS recorded mixed with these numbers; T had recorded
"worked" from its own re-run of Sprint 14's cases; the lead confirmed
mixed).

## Bugs filed this round

All supervisor-level, labels `qa` + `bug` (`security` where shown),
status `backlog`, sprint "Sprint 16" (`python3 scripts/qa/s9_bugs.py`,
`pm sprint show "Sprint 16"`).

| Slug | P | Labels | Filed by | Counts against | One line |
| --- | --- | --- | --- | --- | --- |
| `qa-bug-sprint-health-colours-not-told-apart` | P0 | qa, bug | qa-s15-themes | themes-well-known, themes-original | The colour check has no sprint health group; Gruvbox On track = At risk, Gloaming under 15. |
| `qa-bug-pm-hosts-0-turns-off-pm-gate-real-db` | P1 | qa, bug, security | qa-s15-standalone | host-presence-pm-role | `PM_HOSTS=0` turns the PM-only gate off on the default home for any agent. |
| `qa-bug-subagent-worker-release-force-drops-pm` | P1 | qa, bug, security | qa-s15-standalone | leftovers-s17-product, host-presence-pm-role | A sub-agent or worker run drops the PM's role with `pm pm release --force`. |
| `qa-bug-password-of-letters-only-kept` | P1 | qa, bug, security | qa-s15-cli-security | masking (convergence) | A generated password of letters only (or under three classes, no digit) after a secret name is kept. |
| `qa-bug-kb-brief-titles-outside-fence` | P1 | qa, bug, security | qa-s15-kb | kb-briefs | Entry titles sit outside the reference-data fence and can forge its end. |
| `qa-bug-migrate-misses-foreground-pm-serve` | P2 | qa, bug | qa-s15-standalone | standalone-home | `pm home migrate` runs under a foreground `pm serve`, which keeps serving the frozen old DB. |
| `qa-bug-rollback-drops-non-event-writes` | P2 | qa, bug | qa-s15-standalone | standalone-home | `--rollback` goes ahead over writes that log no event (host heartbeats) and drops them. |
| `qa-bug-killed-migrate-journal-tmp-blocks-rerun` | P2 | qa, bug | qa-s15-standalone | standalone-home | A kill in the first journal write leaves `migration.json.tmp-PID`, blocking every later migrate. |
| `qa-bug-claim-after-release-prints-demotion` | P2 | qa, bug | qa-s15-standalone | host-presence-pm-role | A reclaim after a release prints the demotion text while it wins the role. |
| `qa-bug-install-relative-home-dangling-links` | P2 | qa, bug | qa-s15-standalone | standalone-home (install.sh) | A relative HOME exits 0 with every host link dangling. |
| `qa-bug-usage-error-masks-ordinary-values` | P2 | qa, bug | qa-s15-cli-security | qa-bug-usage-error-echoes-split-or-dash-value (mask-gaps-s14) | Every value after an unknown flag is masked, ordinary ones too. |
| `qa-bug-unquoted-password-judged-on-a-cut-part` | P2 | qa, bug, security | qa-s15-cli-security | masking (convergence) | Unquoted passwords judged on a cut part or exempted as code are kept. |
| `qa-bug-url-password-at-word-then-slash-kept` | P2 | qa, bug, security | qa-s15-cli-security | masking (next to qa-bug-url-password-at-then-symbol-kept) | `@word` then `/ ? #` keeps the rest; leading digits read as a port. |
| `qa-bug-url-password-before-escaped-quote-or-pipe` | P2 | qa, bug, security | qa-s15-cli-security | masking | A URL password before `\"` or `|` is kept in full. |
| `qa-bug-secret-names-pw-auth-accountkey-unknown` | P2 | qa, bug, security | qa-s15-cli-security | masking | `DB_PW`, `SSHPASS`, `_auth`, `AccountKey`, `AUTH_KEY`, `HMAC_KEY`, `redis-cli -a` are not known names. |
| `qa-bug-password-forms-space-yaml-block-kept` | P2 | qa, bug, security | qa-s15-cli-security | masking | Dockerfile ENV, YAML block scalars, tags/anchors, `IDENTIFIED BY`, `gh secret set`, prose, ODBC forms kept. |
| `qa-bug-kb-worker-claims-checked-outcome` | P2 | qa, bug, security | qa-s15-kb | kb-design-store, kb-briefs | A worker can record its own outcome as `--author pm`, shown "checked at review". |
| `qa-bug-kb-agent-can-turn-kb-off` | P2 | qa, bug, security | qa-s15-kb | kb-design-store | An agent can turn the knowledge base off for the project, hiding it from every brief. |
| `qa-bug-kb-one-attempts-plural` | P2 | qa, bug | qa-s15-kb | kb-design-store | "1 attempts: 1 worked." in show, export and briefs. |
| `qa-bug-kb-checked-label-cli-board-disagree` | P2 | qa, bug | qa-s15-kb | kb-board-page | The board and the CLI label the same outcomes differently. |
| `qa-bug-kb-headings-uppercase-names` | P2 | qa, bug | qa-s15-kb | kb-board-page | Section headings exposed as "DIAGNOSIS", "ATTEMPTS". |
| `qa-bug-kb-spike-all-warns-page-exists` | P2 | qa, bug | qa-s15-kb | kb-spike-results | `pm kb spike --all` warns "no page yet" for a page saved by hand. |
| `qa-bug-kb-spike-any-task-absolute-path` | P2 | qa, bug | qa-s15-kb | kb-spike-results | `pm kb spike SLUG --from FILE` takes any task and stores the file's absolute path. |
| `qa-bug-gallery-esc-ignored-for-a-hover-preview` | P2 | qa, bug | qa-s15-themes | theme-picker | Esc does nothing during a hover preview unless focus is in the gallery. |
| `qa-bug-direction-md-calls-mode-switch-theme-swit` | P2 | qa, bug | qa-s15-themes | theme-mechanism / theme-picker (wording) | docs/design/direction.md calls the mode switch "the theme switch" (8 places). |
| `qa-bug-cmdk-click-show-requests-does-nothing` | P2 | qa, bug | qa-s15-themes | command menu (older), seen via fixes-s14 | A click on "Show requests to the PM" opens and closes the panel at once. |
| `qa-bug-cmdk-no-go-to-board-off-the-board` | P2 | qa, bug | qa-s15-themes | command menu (older) | No "Go to Board" off the board; typing it runs "Go to Inbox". |

**27 bugs: 1 P0, 4 P1, 22 P2** (11 security): 7 from standalone, 7 from
CLI and security, 8 from the knowledge base, 5 from themes, 0 from the
tidy and this report.

## Triage items filed by QA

| # | From | Item |
| --- | --- | --- |
| 79 | qa-s15-standalone | The PM's identity is environment-only and `pm pm status --json` hands every agent the full id and pid (documented limit) |
| 80 | qa-s15-standalone | `pm worker launch --help` still says `--model` defaults to the project's worker_model; it is the task's routed model |
| 81 | qa-s15-cli-security | Flaky test: `test_squad_liveness.LeadEndsEarlyTest.test_cut_off_worker_resume_message` |
| 82 | qa-s15-themes | `board_shots.Chrome` hangs on its first navigation when HOME is a temp dir (macOS keychain); add `--use-mock-keychain --password-store=basic` |

All four are `new`.

## Deviations

- **The temp-HOME rule** (qa-s15-themes): the product's
  `scripts/theme_audit.py` was run once with the **real HOME** (PM_HOME
  and PM_DB temp, `PM_SECRETS=file`), because the product's headless
  Chrome (`board_shots.Chrome`) hangs on its first navigation with a
  fresh temp HOME on macOS (it waits on a login keychain). Triage #82
  asks for a mock-keychain option in `board_shots.Chrome`. QA's own
  Chrome (`s15_board_lib`, `s16_kb_lib` through `board_qa`) passes
  `--use-mock-keychain --password-store=basic` and runs with a temp HOME.
- **Screenshots in the repo tree** (qa-s15-kb): `test_board_kb_s16.py`
  wrote its screenshots into `docs/qa/shots/sprint-15/kb/` on every run.
  Fixed in this branch: `scripts/qa/s16_kb_lib.SHOTS` is now
  `QA_SHOTS_DIR` if set, else `<tmp>/pm-qa-s16-kb/shots`, as
  `test_board_themes_s15.py` does. To refresh the committed set, run with
  `QA_SHOTS_DIR=docs/qa/shots/sprint-15/kb`. Not re-run after the change
  (it only moves where files go; the module compiles).

## Knowledge base outcomes recorded by QA

- `double-launch-race` attempt 2: worked, confirmed (CS).
- `secret-masking-forms-keep-slipping` attempt 6: mixed (CS; see above).
- `home-migration-never-two-dbs` 1: mixed; `pm-role-claims` 1 and 2:
  worked; `hosts-subagent-identity` 1: mixed (St).
- `tests-fail-inside-agent-session` attempt 5: worked (K).

## Not covered / caveats

- The 18 not-tested rows above, mostly docs-only items, product
  flaky-test fixes and test-hygiene leftovers, plus `check-faster-again`'s
  timing.
- Board parts of Sprint 17 (Settings > Models host alias form, bulk model
  buttons, the hosts on the board): St was CLI only and no board part took
  them.
- Real Codex and Antigravity sessions (simulated hosts only); the one-hour
  rule by back-dated timestamps; `pm home migrate` with backups,
  `secrets.json` and plugin folders (St).
- The contention test was not re-run under extra load (CS).
- Older pages were not swept in the 21 non-default themes beyond the
  product's 23 scenes at 1440.

## pm test on this branch

`pm test /Users/gribeiro/projects/.pm-worktrees/servicepm/qa-s15-report`
(squad/qa on main `72e1335` + this report): **PASS** (compile, changelog,
logo, tests, smoke), 70.1 s. It does not run `tests/qa`; the parts' runs
and the lead's verification runs do. The parts: PASS on main (CS, 87.4 s)
and on the tidy branch (T, 81.7 s).
