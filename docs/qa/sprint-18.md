# QA report: Sprints 18, 19 and 24

QA parent `qa-sprint-18` covers:

- **Sprint 18** (closed 2026-11-29T02:24Z): "Plan future sprints: a Roadmap
  view with an AI product owner": **19 delivered**, no leftovers
  (`python3 scripts/qa/s9_sprint_tasks.py "Sprint 18"`, `retro.done`;
  `pm sprint show "Sprint 18"`: 19 done, none carried over).
- **Sprint 19**, the four squad message tasks: `squad-msg-store`,
  `squad-msg-lead`, `squad-msg-board`, `squad-wake-never-silent`.
- **Sprint 24**, the two Insights findings tasks: `insights-findings`,
  `insights-findings-followup` (the rest of Sprint 24, the analyst and the
  rebuilt page, came after this pass; only its Chrome test is run below).

**Base tested by this report: main `b1052dd`** (Merge
pm/qa-bug-phone-filters-taller-than-screen), merged into `pm/qa-s18-report`
(from `squad/qa` at `637941b`, which already held it: "Already up to
date"). Every re-test and the final regression run below are on that
base. The parts tested earlier mains:

| Part | Task | Report | Main tested | Module (tests, expected failures then) |
| --- | --- | --- | --- | --- |
| Nudges from the reader's side, squad messages | `qa-s18-nudges` | [sprint-18/nudges.md](sprint-18/nudges.md) | `6da166b` | `test_nudges_s18.py` (38, 5) |
| Real-db guard, self-restarting board | `qa-s18-guard-server` | [sprint-18/guard-server.md](sprint-18/guard-server.md) | `6da166b` | `test_guard_server_s18.py` (41, 6) |
| Roadmap end to end, rights, injection; Insights findings | `qa-s18-roadmap` | [sprint-18/roadmap.md](sprint-18/roadmap.md) | `afec39d` | `test_roadmap_s18.py` (34, 1) |
| Design pass in a real browser | `qa-s18-design` | [sprint-18/design.md](sprint-18/design.md) | `afec39d` | `test_board_s18.py` (30, 7) |
| Masking round 7 | `qa-s18-security` | [sprint-18/security.md](sprint-18/security.md) | `afec39d` | `test_security_s18.py` (391, 132) |
| Tidy the QA suites | `qa-s18-tidy` | [sprint-18/tidy.md](sprint-18/tidy.md) | `e670be5`, then `cd18a64` | 33 modules, 3 new bugs |
| Re-tests, round 8, this report | `qa-s18-report` | this file | **`b1052dd`** | all 33 modules (below) |
| Follow-up: the last three fixes, round 8's limit, fresh seeds | `qa-s18-followup` | this file ("Follow-up on `cffde17`") | **`cffde17`** | `test_security_s18.py` (398, 0), `test_board_s14.py` (45, 0), product `test_insights_page` |

Source letters in the tables: N = nudges.md, G = guard-server.md, R =
roadmap.md, D = design.md, S = security.md, T = tidy.md, Q = this report's
own run on `b1052dd`.

## Result

| Sprint | Rows | Pass at the part's run | Fail at the part's run | Pass now (`b1052dd`) | Not tested |
| --- | --- | --- | --- | --- | --- |
| Sprint 18 | 19 | 14 | 4 | 18 | 1 (a spike) |
| Sprint 19 (squad messages) | 4 | 2 | 2 | 4 | 0 |
| Sprint 24 (findings) | 2 | 2 | 0 | 2 | 0 |
| **All** | **25** | **18** | **6** | **24** | **1** |

"Fail" means a point of the task's done definition broke (the row names
the bug); a task whose done definition held with a smaller bug beside it
(rows 5, 13 and 16 of Sprint 18) counts as a pass, the bug named in its
row.

**30 bugs filed this pass (27 by the parts, 3 by this report): 13 P0, 6 P1,
11 P2.** All 27 earlier ones are done on main and **every one passes its
test on `b1052dd`, run by this report** (Part A below). The three new ones
are open: `qa-bug-generated-full-ascii-values-kept-round-8` (P1),
`qa-bug-plugin-render-hook-waits-for-next-render` (P2; the cause of
`test_board_s14`'s occasional wide-width failure) and
`qa-bug-insights-page-test-stale-none-state` (P2, a product Chrome test
that fails on main). The first two are the only expected failures left in
`tests/qa`. **Masking: the forms converged,
the value judge sits at a floor it has had since round 7** (see "Masking
convergence").

**Follow-up (`qa-s18-followup`, main `cffde17`): all three are fixed and
re-tested**, each by its own test passing on `cffde17` (below); no
expected failure is left in `test_security_s18` or `test_board_s14`.
Round 8's fix holds on 18 seed prefixes nobody had used: 1 of 42,349
generated values kept, and that one is the limit the fix documents
(`quoted-under-12`); 0 beyond the documented limits.

## Part A: fixes merged since the parts ran, re-tested here

Each marker was removed, the test run on `b1052dd`, and the result is
what this report saw.

| Bug | Fix | Test(s) | Result here |
| --- | --- | --- | --- |
| `qa-bug-nav-later-link-stays-after-one-gives-way` | fix-s18-board-docs (`0c23175`) | `test_board_s18.HeaderSweep.test_bug_nav_later_link_stays_after_one_gives_way`; its `KNOWN` rows moved to `FIXED`, so the generic `test_header_rule_at_every_width_on_every_view` and `test_view_links_in_the_same_place_on_every_view` no longer excuse it | **pass** (4 of 4 HeaderSweep, 960 measurements) |
| `qa-bug-phone-sprint-name-cut-mid-word` | `0c23175` | `Surfaces.test_bug_phone_sprint_name_cut_mid_word`, and `test_no_midword_ellipsis` with nothing excused | **pass** (648 looks) |
| `qa-bug-ellipsis-cuts-words-in-update-and-triage` | `0c23175` (`cb156d5`, `a8c63e7`) | `Surfaces.test_bug_ellipsis_cuts_words_in_update_and_triage` | **pass** |
| `qa-bug-phone-show-requests-command-does-nothing` | `0c23175` | `SurfaceDetails.test_requests_command_on_a_phone` | **pass** |
| `qa-bug-plugin-board-panel-shows-on-squads` | `4684353` (merged `09a4dc4`) | `SurfaceDetails.test_bug_plugin_board_panel_shows_on_squads` (30 s on `/squads`), and `test_page_heads_share_one_rule` with nothing excused | **pass** |
| `qa-bug-docs-readme-pass2` | `0c23175` | `DocsVsBoard.test_readme_matches_the_board`, after dropping `DOC_STRINGS`' row for `docs/design/shots/roadmap/roadmap-desk-light.png` (the README keeps that path: the image was retaken) | **pass** |
| `qa-bug-docs-readme-agents-pass2` | `0c23175` | `DocsVsBoard.test_readme_agents_matches_the_board` | **pass** |
| `qa-bug-docs-contributing-shortcut-sections` | `0c23175` | `DocsVsBoard.test_contributing_matches_the_board` | **pass** |
| `qa-bug-pm-roadmap-env-widens-rights` | `02b87a6` (in `0c23175`) | `test_roadmap_s18.TestRights.test_pm_roadmap_marker_never_widens` | **pass** (34 of 34) |
| `qa-bug-provider-key-prefixes-unknown`, `-secret-names-subscription-key-passcode-se`, `-secret-continued-on-next-line-kept`, `-key-body-lines-with-prefix-kept`, `-url-password-before-markdown-brace-semico`, `-password-separators-arrow-qeq-set-kept`, `-generated-value-read-as-regex-or-empty-qu`, `-run-failure-detail-masked-whole` | masking-judge-every-token (`99d859d`) | `test_security_s18.py`: the 119 form tests (60 forms in both maskers, one in task text only), the 6 `ThroughPm.test_stored_*` samples, the 4 `Generated.test_gen_*`, `FailureDetail` (2) and `Surfaces.test_owner_failure_detail_keeps_the_exit_line`: 132 markers, all removed (`FIXED` in the module) | **pass** (391 ran, 0 failures, 18 skips by design) |
| (documented limits closed by `99d859d`) | `99d859d` | `test_security_s11.NotKeys`: the HTML-escaped key and the look-alike AWS id (Cyrillic A) are now masked: `test_html_escaped_masked_never_decoded` and `test_lookalike_masked` replace the two tests that said "stored as written"; base64 of a key is still a limit (`test_base64_unchanged`) | **pass** (151 ran) |
| `qa-bug-migrate-after-preflight-redoes-migration` | `1e4a6a2`, `b69ba53` (merged `6b42f34`) | `test_standalone_s15.HomeRaces.test_migrate_checked_before_another_ran_refuses_after_it` (marker removed) and `test_two_migrations_at_once` (the `[0, 0]` escape removed: it now asserts `[0, 2]` every round) | **pass, 5 runs of 5** (6 of 6 HomeRaces each; 15 rounds of two migrations at once, all `[0, 2]`; it was about 1 round in 5 before) |
| `qa-bug-phone-filters-taller-than-screen` | `0876134` (merged `b1052dd`) | `test_board_s14.SimpleViewWidths.test_bug_phone_filters_taller_than_screen` (marker removed); 390 px put back in `test_every_width_and_theme` and `("390", "dark")` in `test_combined_options_at_390_and_1024` | **pass** (`SimpleViewWidths` 4 runs of 4, 5 of 5 tests each, 390 px included in every test) |
| Fixed before this report, re-tested by the tidy | fix-s18-lead-messages (`8f9bfeb`), fix-s18-real-home-guard (`47db96b`) | T removed 5 markers in `test_nudges_s18.py` and 6 in `test_guard_server_s18.py` | **pass** again here (see the regression table) |

`test_board_s14.SimpleViewWidths.test_every_width_and_theme` failing now and
then at 1440 and 1920: **both: the test waited wrong, and the board is
wrong underneath.** `s14_board_lib.Harness.open` waited at most 4 s for
qa-panels' main panel and **gave up silently**, and never waited for its
header button; the test compares the board before entering Simple view
with the board after leaving it (`full_sig()`: header items, main items,
panels), so a plugin part that came between the two looks made "exit
differs". Making the wait strict (20 s, failing loudly) turned five other
tests into errors on the `fleet` project, where the parts never came in
time; the probe (`scripts/qa/s18_report_s14_probe.py`) showed why: on
`fleet` the panel and button are missing at 1, 5 and 15 s and come at 35 s,
with the board's next refetch, while one `ui.render()` by hand puts them in
at once. A plugin's `board.onRender` hook registered when the plugin loads
(after the board's first render) runs only at the **next** render
(`plugins.js` `add()` runs a new chip, detail or sprint registration at
once, not a render one). On `demo` a second render usually follows within
a second, which is why the matrix only failed now and then. Filed
`qa-bug-plugin-render-hook-waits-for-next-render` (P2), pinned by
`test_board_s14.PluginRenderHook.test_on_render_hook_runs_for_the_board_already_drawn`
(expectedFailure), made deterministic: the fleet board drawn with qa-panels
off, the plugin turned on and loaded (`loadPlugins()`), its card chip
there after 0.3 s (mounted), its render parts still absent 16 s later
(`scripts/qa/s18_report_s14_hook_probe.py`). `open()` now renders the board
by hand (`core.js` `ui.render()`, as `tests/test_insights_page.py` does)
until qa-panels' parts are in when the plugin is mounted, failing after 20
s, then waits for the header row to settle (shown items and give-way marks
the same twice, 0.3 s apart). With it: `SimpleViewWidths` 4 runs of 4 and
the five `fleet` tests pass.

`tests/test_insights_page.TestInsightsPageInChrome` (a product test, run
with `python3 scripts/qa/run_product_browser.py test_insights_page -k
TestInsightsPageInChrome`, `PM_BROWSER_TESTS=1`, its own temp HOME):
**fails**, 6 subtests of `test_1_every_state_at_every_width_and_mode`, the
`none` state at 390, 1024 and 1440 in light and dark: it expects
"Insights can't be written from this board yet", and the page reads "None
yet. ... Write insights now ... It runs by itself when a sprint closes"
(this pm has the analyst run's route, so the board offers the button).
Its other expectations hold, and the other six tests pass (one skipped:
"this pm has the reaction routes"). A stale expectation in the test, not a
board fault; the product's check runs without `PM_BROWSER_TESTS`, so it
never saw it. Filed `qa-bug-insights-page-test-stale-none-state` (P2).

Known, not re-filed: `EveryCommandRefuses` and `pm insights answer` with
no arguments exit on a usage error before the migration message (in
triage).

## Follow-up on `cffde17` (qa-s18-followup)

Branch `pm/qa-s18-followup` from `squad/qa`, main `cffde17` merged in
(Merge pm/qa-bug-generated-full-ascii-values-kept-round-8; it holds
`a9908df`, the render hook fix, and the Insights test fix that came with
it).

| Bug | Fix | Test | Result on `cffde17` |
| --- | --- | --- | --- |
| `qa-bug-plugin-render-hook-waits-for-next-render` | `a9908df` | `test_board_s14.PluginRenderHook.test_on_render_hook_runs_for_the_board_already_drawn`, marker removed | **pass** (alone: 1 of 1, 13 s; in the full module: 45 ran, OK, 0 expected failures, `SimpleViewWidths.test_every_width_and_theme` passing too) |
| `qa-bug-insights-page-test-stale-none-state` | `a9908df` (with the render hook task) | `python3 scripts/qa/run_product_browser.py test_insights_page` (product test, not edited) | **pass**: 16 ran, OK, 1 skipped ("this pm has the reaction routes"); `test_1_every_state_at_every_width_and_mode` passes, `none` state included |
| `qa-bug-generated-full-ascii-values-kept-round-8` | `602c546`, `e5accb7` (merged `cffde17`) | `test_security_s18.GeneratedRound8.test_no_generated_value_kept`, marker removed (`BUG_GEN8` in `FIXED`) | **pass**: 1 of 14,103 values kept, the documented `quoted-under-12` limit (seed `s18r8/f`), nothing else |

**The limit, counted apart.** `GEN_LIMITS` in `test_security_s18` gains
`quoted-under-12`, defined exactly as `quoted_under_12` in
`tests/test_mask_generated_causes.py` (the value opens with a quote after
up to two `r`/`b`/`u`/`f` prefix letters, and what it holds up to the
matching quote is under 12 characters; docs/storage.md documents it).
`s18_security_lib.quoted_under_12` and `cause18` (cause15 with that limit
first) do the counting; `Generated.test_quoted_under_12` is a skip naming
it, as `test_url_quote_or_angle` is.

**Cause 15 and URL passwords holding a quote: QA's classifier, not the
product.** `s15_cli_lib.cause15` checks `@word` then `/ ? #` (and digits
then `/`) before it checks for a quote, so a URL password holding a quote
and an `@word` is filed under `url-at-word-then-slash`, a bug cause,
instead of the `url-quote-or-angle` limit. Over round 8's seeds 46 of the
1,429 quote-holding URL passwords are filed so (41 under
`url-at-word-then-slash`, 5 under `url-digits-then-slash`;
`python3 scripts/qa/s18_followup_probe.py urls s18r8/a ... s18r8/f`),
among them **round 8's one kept `url-at-word-then-slash` value (seed
`s18r8/a`): it holds a quote**, so round 8's "six causes" were five plus
a limit misfiled. Fixed in QA's code: `cause18` files a URL password
holding a quote, `<`, `>` or a backquote under `url-quote-or-angle` first
(`Cause18.test_url_quote_before_at_word`); `s15_cli_lib` is left as
Sprint 15's report counted it. The product does not misfile anything
here: on `cffde17` no URL password is kept at all, quote or not (round 8
kept 13 under that limit on `b1052dd`, now 0).

**Fresh seeds.** Sprint 15's generator (`gen_cases18`: 5 alphabets x 9
forms x 120 values at 12, 16, 20 and 28 characters) with 18 seed prefixes
no one had used (`qa19fu/a` to `qa19fu/r`; not round 7's `s18/adv`, round
8's `s18r8/*` or the fix's own `r9final/*`), both maskers,
`python3 scripts/qa/s18_followup_probe.py qa19fu/a ...`; the first six are
pinned by `test_security_s18.GeneratedFollowup`:

| Seeds | Values (exempt out) | Kept, text masker (stored) | Kept, transcript masker | Beyond the documented limits |
| --- | --- | --- | --- | --- |
| `qa19fu/a`-`f` | 14,124 | 1 (`quoted-under-12`, seed a, a 12-character full-ASCII value in env, yaml, flag-eq, flag-sp) | 1 (the same, flag-sp only) | **0** |
| `qa19fu/g`-`r` | 28,225 | 0 | 0 | **0** |
| **All 18** | **42,349** | **1 (0.002 %)**, all `quoted-under-12` | 1 (0.002 %) | **0 of 42,349** |
| Round 8's `s18r8/a`-`f` and `s18/adv`, re-run | 16,461 | 1 (`quoted-under-12`, seed f) | 1 | 0 |

Kept per cause on the fresh seeds: `quoted-under-12` 1 (a documented
limit); every other cause (read-as-code, next-assign-shape,
unquoted-trimmed, quote-or-bracket-start, read-as-regex, the URL causes,
`url-quote-or-angle`) 0. No real miss beyond the documented limits, so no
bug filed. The generator's only full-ASCII alphabet holds about a fifth of
the values; at about 8,500 full-ASCII values the product's own measure (15
of 93,590 full-ASCII, 9 of them this limit, so 6 beyond it) predicts
about 0.5 kept beyond the limit, and none came: consistent with that
rate, not proof of zero.

## Sprint 18 (19 delivered)

| # | Task | Source | At the part's run | Now (`b1052dd`) | Evidence / bugs |
| --- | --- | --- | --- | --- | --- |
| 1 | roadmap-store | R | pass | pass | Vision, dialogue, proposed goals and their state through every `pm roadmap` command and the board API: `TestPlanEndToEnd.test_vision_to_planned_sprint`, `TestBoardAPI.*` (R points 1-7); Q: 34 of 34. |
| 2 | roadmap-owner-run | R, S | pass | pass | The owner run (fake `claude`) proposes goals and replies, resumes the same session on a follow-up, double start refused (3 at once: one run), failure shown and retried (R 1, 2, 20, 21); its prompt and resume message keep 85 injection markers inside the fence (R 15, 16); its rights (R 12, `TestOwnerRunRogue`: 17 writes, all exit 2); everything it writes masked (S point 4, 9 surfaces). |
| 3 | roadmap-view | R, D | pass | pass | API side: review, edit, move, remove and Undo, Approve all with the page token, no route plans or acks (R 3, 8). In Chrome: the Roadmap at 390/1024/1440 x 2 modes x 6 themes, 31-40 focus stops each, all reached and ringed (D surfaces table). |
| 4 | roadmap-handoff | R | pass | pass | Only approved goals reach `roadmap_to_plan`/`needs_pm`; `planned` and `task add --roadmap` refused for removed, proposed, unplanned and wrong-sprint goals; a sprint delete sends the goal back to approved (R 4, 6, 7). |
| 5 | roadmap-docs-e2e | R, D | pass; README's roadmap words stale (P2) | pass | `pm roadmap ack` all or none, re-wake rules incl. the 2-hour rule (R 5, 6). The README said "Open sprint" and showed a pre-pass shot: `qa-bug-docs-readme-pass2`, fixed, Q pass. |
| 6 | request-wait-causes (spike) | - | not tested | not tested | A spike; its outcome is tasks 7 and 8, tested below. |
| 7 | pm-reads-requests-sooner | N | pass | pass | `pm request wait` woken by a board request in 0.06 s, a CLI request, an approved or edited goal, a lead's message and question in 0.50-0.52 s; stopped once acknowledged; no wake loop; `needs_pm` at the head of `status`, `next`, `run finish`, `review`, `merge` (N section 1). Q: 38 of 38. |
| 8 | request-wait-on-board | D, N, S | pass | pass | Wait lines read as sentences ("Waiting for the PM..."), metas "#N, ..." at 3 widths in the panel and the Ask box (`SurfaceDetails.test_wait_lines_read_as_sentences`, Q pass); request body masked in `pm request wait` (S). |
| 9 | real-db-migration-guard | G, T | **fail**: 3 P0, 1 P1 | pass | 7 trees x 7 ways refused, path tricks refused (G A1-A7). Failed: `pm plugin doctor` and `pm serve` from a worktree wrote the real home, subfolders of the home were not guarded, a newer-schema database was switched to WAL (`qa-bug-checkout-plugin-doctor-writes-real-home`, `qa-bug-checkout-serve-writes-real-home`, `qa-bug-guard-misses-real-home-subfolders`, `qa-bug-newer-schema-db-switched-to-wal`). Fixed in `47db96b`; T removed the 6 markers, all pass in both the `~/.skillpm` and a pre-rename `~/.servicepm` home; Q: 49 ran, OK. |
| 10 | board-restarts-itself-when-stale | G | pass (B8 on a real home: the guard bug above) | pass | Hand-over keeps port and token, no restart mid-merge, a broken build kept off, rolled-back merges, merges in a row, slow request and write in flight drained, 3,353 polls through a hand-over with 0 failed (G B1-B9). Triage #92 (`--ensure` from a worktree moves the board onto its code, as documented). |
| 11 | design-pass-plan | D | pass | pass | No CSS capitals and no capitalised AX name on any surface; the sprint band pinned under the header while the lanes scroll (D; Q: `test_no_css_capitals`, `test_sprint_band_pinned_while_lanes_scroll`, `test_no_accessible_name_in_capitals`). |
| 12 | design-board-pipeline | D | **fail**: P1 | pass | Empty board invitation and its two buttons, no overflow 320-1920. Failed: "Board poli…" on every phone board (`qa-bug-phone-sprint-name-cut-mid-word`), fixed, Q pass. Lane positions and Simple view were not re-measured by D; Simple view by `test_board_s14` (Q: `SimpleViewWidths` 4 of 4 runs, 390 px included again). |
| 13 | design-inbox-triage-kb | D | pass, with a P2 cut | pass | Inbox, Triage, Knowledge list and entry, 3 widths x 2 modes x 6 themes, 0 unnamed controls. Triage's task name cut mid-word at 390 in Sightline (`qa-bug-ellipsis-cuts-words-in-update-and-triage`), fixed, Q pass. Triage #99 (the entry's head has no sentence). |
| 14 | design-settings-gallery | D | pass | pass | 22 gallery descriptions end at a whole word at 390/1024/1440 in 6 themes, light and dark. |
| 15 | design-page-heads-meta | D | pass | pass | One head rule on 9 pages x 3 widths x 12 looks (20 px / 600, 24 px under the header, 13 px sentence), no " · " on 18 surfaces; Q pass with nothing excused (the Squads head the plugin panel moved, `qa-bug-plugin-board-panel-shows-on-squads`, fixed). |
| 16 | design-roadmap-requests | D | pass, with a P2 | pass | No dots, no label over the vision, wait lines as sentences. "Show requests to the PM" did nothing at 390 (`qa-bug-phone-show-requests-command-does-nothing`, older than the pass), fixed, Q pass. |
| 17 | design-sheet-dialogs | D | pass | pass | Sheet (23 stops), shortcuts dialog (4), command menu (2): every stop reached and ringed; no overflow at 390. |
| 18 | header-and-shortcut-help-leftovers | D | **fail**: P1 and 3 P2 docs | pass | The header sweep (960 measurements): the order of giving way broke at 1024 touch and 641 px (`qa-bug-nav-later-link-stays-after-one-gives-way`); README, README_AGENTS and CONTRIBUTING still described the board before the pass (3 P2). All fixed, Q pass. |
| 19 | insights-link-same-rule | D | **fail**: the same P1 | pass | View links first: the same sweep and bug as row 18; Q: view links in the same place on every view from 1024, the current page's link never hidden. |

Rows 9, 12, 18 and 19 failed at the part's run and pass now; the bugs
beside rows 5, 13 and 16 are fixed and re-tested too. Row 6 is not
tested.

## Sprint 19: squad messages (4 done)

| # | Task | Source | At the part's run | Now (`b1052dd`) | Evidence / bugs |
| --- | --- | --- | --- | --- | --- |
| 1 | squad-msg-store | N, S | pass | pass | Unread counts per reader (you 3 / PM 3 / lead 0), marks move for the reader only, an agent's read marks nothing; rights of every caller (25 cases); every message masked (S: PM's and lead's say, ask, answer). |
| 2 | squad-msg-lead | N, T | **fail**: 2 P0 | pass | Every lead command leads with the new message, fenced, once. Failed: parallel lead commands showed a message 2-4 times (`qa-bug-lead-parallel-reads-show-message-twice`), a reader gone mid-read lost it (`qa-bug-lead-message-lost-when-output-unread`). Fixed in `8f9bfeb`; T removed the markers; Q: 38 of 38. |
| 3 | squad-msg-board | N, D | pass | pass | `POST .../messages` wakes a stopped lead, `GET` never marks (N); the thread at 3 widths x 2 modes x 6 themes, 7 stops reached, ringed and named, marks and the question at three widths (D; Q: `test_thread_marks_and_question_at_three_widths`). |
| 4 | squad-wake-never-silent | N, T | **fail**: 2 P2 | pass | Every failed wake said once (missing or crashing claude, lost session, folder gone, startup death). Failed: a cap was said as "exit status 0" (`qa-bug-wake-at-cap-says-exit-status-0`), a startup death quoted a traceback header (`qa-bug-wake-startup-death-quotes-traceback-heade`). Fixed in `8f9bfeb`; Q pass. Triage #91 (never launched: no `Lead:` line): T checks the thread's `Lead: not started` since `8f9bfeb`. |

## Sprint 24: Insights findings (2 done)

| # | Task | Source | At the part's run | Now (`b1052dd`) | Evidence / bugs |
| --- | --- | --- | --- | --- | --- |
| 1 | insights-findings | R, S | pass | pass | `TestInsights.test_findings_shape_windows_and_api`: `bug_area`, `sent_back`, `came_back`, `flaky_test` found on seeded data, one sentence each (`claim; detail.`), an action with a label, evidence tasks that exist, ranks 1..N; windows sprint / 1 / 3 / all and bad windows exit 2; the API gives the CLI's ids; no planted key in any output (R 22-24); Insights plants masked (S). |
| 2 | insights-findings-followup | R | pass | pass | `test_followup_from_a_finding` (`pm task add --insight` shows as `followup: {kind: task, slug}`), `test_empty_project` ("Nothing stands out", an unknown project exits 2) (R 25). |

## Checklist sections (docs/qa/checklist.md)

| Section | Result | How |
| --- | --- | --- |
| 1. Delivered tasks | done | One row per task above, each on `b1052dd` (Q) and on the part's main. |
| 2. Tests (`pm test`) | **PASS** | `pm test <worktree>` (`scripts/check.sh`: compile, changelog, logo, tests, smoke) on `b1052dd` plus this branch: PASS in 224 s (run while the Chrome batch ran). |
| 3. Use the product as a user would | done | Web UI in headless Chrome at 390/1024/1440 (and 320-1920 for the header), 6 themes, light and dark (D, T); CLI against temp stores, error paths included (N, G, R, S). |
| 4. Regression | done | Every `tests/qa` module on `b1052dd`, one at a time (table below). |
| 5. Bugs | done | 30 bugs, each its own supervisor-level task in Sprint 19, labels `qa` and `bug` (list below). |
| 6. Report | done | This file, the six sub-reports, the regression tests named in each. |
| 7. This repo: done definitions against main | done | Every part tested main, never a task branch; this report on `b1052dd`. |
| 7. Tests | **PASS** | as section 2. |
| 7. Board, every surface | done | 18 surfaces x 3 widths x 2 modes x 6 themes (D, Q: 648 looks); the header on 10 views x 24 widths (D, Q). |
| 7. Drag and drop | done (regression only) | `test_board_s10` real drags re-run (table below); no Sprint 18 task changed drag. |
| 7. CLI | done | Every new command with and without `--json`, its error paths and exit 2 (R, N, G, S Errors). |
| 7. Accessibility | done | Below. |
| 7. Regression | done | Below. |
| 7. Secrets | done | Masking round 7 (S) and round 8 (Q); `test_security_s11` to `s18` re-run. |
| 7. Bugs, Report, Regression tests | done | Every finding is a task with a test that names it. |
| 8. Since Sprint 14 (Simple view, planner, install.sh, host markers, security) | done | `test_board_s14`, `test_cli_sprint14`, `test_hosts_s14`, `test_security_s14` re-run. |
| 9. Since Sprint 15 (themes, Chrome with a temp HOME, kb, home migration, install stubs, PM role, routing, races, CLI index, masking convergence) | done | `test_board_themes_s15`, `test_kb_s16`, `test_board_kb_s16`, `test_standalone_s15` (HomeRaces 5 of 5), `test_cli_s15`, `test_security_s15` re-run; convergence verdict below. |
| 10. Since Sprint 18 (new) | done | Added by this report: roadmap, owner run and rights, hand-off, request wait, squad messages, the real-db guard (`~/.skillpm` included), self-restart, design pass rules, Insights findings and the rebuilt page, masking with fresh seeds, `PM_INSIGHTS_AUTO=0`, `run_modules.py --browser`. |

## The six focus areas

| # | Area | Verdict | Evidence |
| --- | --- | --- | --- |
| 1 | Nudge delivery (requests, roadmap goals, squad messages) | **pass now** (2 P0 and 2 P2 found, fixed, re-tested) | Every nudge judged from its reader: the wait wakes in 0.06-0.52 s, stops when acknowledged, never loops; a running lead gets each message once and fenced; a stopped lead woken in 0.12-0.18 s with the message in its prompt; every failed wake said once. [nudges.md](sprint-18/nudges.md); Q: `test_nudges_s18` 38 of 38. |
| 2 | Real-db guard | **pass now** (3 P0 and 1 P1 found, fixed, re-tested) | The database guard held for every tree, way and path trick except home subfolders; the files beside the database (`serve-running/`, `serve.json`, `plugins/status.json`) were not guarded. All fixed in `47db96b`; T re-ran the module on both the `~/.skillpm` and a pre-rename `~/.servicepm` home. [guard-server.md](sprint-18/guard-server.md); Q: 49 ran OK. |
| 3 | Self-restarting board | **pass** | B1-B9 of [guard-server.md](sprint-18/guard-server.md): one record after every hand-over, nothing lost in flight; keep-alive connections are closed by the hand-over (clients reconnect: observed, by design). |
| 4 | Roadmap end to end, rights, injection | **pass now** (1 P2 found, fixed, re-tested) | Vision to planned sprint with the fake owner, every caller's rights, 85 injection markers fenced, double start and retry; `PM_ROADMAP` widened rights (P2), fixed in `02b87a6`. [roadmap.md](sprint-18/roadmap.md); Q 34 of 34. Triage #94 (`pm roadmap show` unfenced for agents; `307b998` fences it, not re-tested here). |
| 5 | Design pass | **pass now** (2 P1 and 5 P2 found, 1 P2 by T, all fixed, re-tested) | 648 looks with no overflow, no " · ", no CSS capitals, one head rule; 1,218 focus stops reached and ringed; 2,323 controls named, none lost against `573d087`. Found: the give-way order, two kinds of mid-word ellipsis, the phone requests command, three stale docs, and (T) a plugin panel on `/squads`. [design.md](sprint-18/design.md), [tidy.md](sprint-18/tidy.md); Q: `test_board_s18` 31 of 31 with `KNOWN` empty. |
| 6 | Masking round 7 and round 8 | **forms: pass now; values: pass now** (follow-up on `cffde17`) | Round 7 ([security.md](sprint-18/security.md)): 60 of 97 new forms kept, 2 of 2,358 generated values, 7 P0 and 1 P1; all fixed in `99d859d`. Round 8 (Q): 0 of 97 forms kept, round 7's seed keeps 0, but six fresh seeds keep 12 of 14,103 values: `qa-bug-generated-full-ascii-values-kept-round-8` (P1), fixed in `cffde17`; follow-up: round 8's seeds keep only the documented `quoted-under-12` limit (1), 18 fresh seed prefixes `qa19fu/a`-`r` keep 1 of 42,349, the same limit, 0 beyond. Details below. |

## Masking: round 8 re-check and the convergence verdict

On `b1052dd`, in process (`python3 scripts/qa/s18_report_probe.py round8
s18r8/a s18r8/b s18r8/c s18r8/d s18r8/e s18r8/f`; pinned by
`test_security_s18.GeneratedRound8`): Sprint 15's generator (5 alphabets x
9 forms x 120 values at 12, 16, 20 and 28 characters,
`s18_security_lib.gen_cases18(seed=...)`) with six seed prefixes no fix has
seen, through the text masker (what is stored) and the transcript masker.

| | Round 6 (Sprint 15, `72e1335`) | Round 7 (`afec39d`) | Round 8 (`b1052dd`, this report) | Follow-up (`cffde17`, qa-s18-followup) |
| --- | --- | --- | --- | --- |
| Generated values kept, limits out | 142 of 3,924 (3.6 %) | 2 of 2,358 (0.085 %) | round 7's seed: **0 of 2,358**; six fresh seeds: **12 of 14,103 (0.085 %)** | round 8's seeds: **0 of 14,103**; round 7's: 0 of 2,358; 18 fresh prefixes `qa19fu/a`-`r`: **0 of 42,349** |
| Kept by seed (a-f) | | | 1, 0, 2, 2, 4, 3 | `s18r8`: 0, 0, 0, 0, 0, 1 (the limit); `qa19fu` a-f: 1 (the limit), 0, 0, 0, 0, 0; g-r: 0 each |
| Kept by cause | | read-as-regex, quote-or-bracket-start | read-as-code 2, next-assign-shape 3, unquoted-trimmed 3, quote-or-bracket-start 2, read-as-regex 1, url-at-word-then-slash 1 (holds a quote: a misfiled `url-quote-or-angle`, see the follow-up) | `quoted-under-12` 1 (limit) on each seed set; every other cause 0 |
| Alphabet of the kept values | | full ASCII | full ASCII, every one | full ASCII (the limit's value) |
| Limits (URL password with a quote or `< >`) | | (out) | 13 (out) | 0 |
| Limit `quoted-under-12` (counted from the follow-up on) | | | not counted apart (in the 12 above as quote-or-bracket-start or not at all) | 1 of 14,103 (`s18r8/f`); 1 of 42,349 (`qa19fu/a`) |
| New forms of round 7 kept | 22 of 34 (round 6's own) | 60 of 97 | **0 of 97** (both maskers) | 0 of 97 (module passes) |
| Earlier rounds' controls | | 36 of 36 masked | 36 of 36 masked (module passes) | 36 of 36 masked |
| Sprint 11's "not a key" plants | | stored as written | HTML-escaped and look-alike **masked now** (two limits closed); base64 of a key still kept (a limit) | not re-run |

The transcript masker keeps the same 12 values in the env, flag and yaml
forms less often (only `flag-sp` in seed e and f), the same causes.

**Verdict: the form space has converged for what QA has enumerated; the
value judge has not moved since round 7.** masking-judge-every-token
replaced the lists with a judge of every long token, and every one of
round 7's 97 forms is now masked, with no regression in the 36 controls,
the 29 keep cases (byte for byte) or Sprint 11's world. But the two
generated values round 7 reported were fixed as values, not as causes: the
same generator with fresh seeds keeps the same 0.085 % as before, by the
same family of causes (a full-ASCII password that reads as code, a regex,
a next assignment, or starts with quotes or brackets). About one generated
password in 1,200 after its own name is stored unmasked. Filed as P1, not
P0, because the rate is a floor that has not changed across two rounds and
the PM may judge it a limit (then document it in docs/storage.md and have
the test count it); the next fix should be measured on fresh seeds, not on
the reported ones.

**Follow-up verdict (`cffde17`): the value judge moved.** Round 8's fix
went by cause (each value exception must read as what it excuses), and on
seeds nobody had used it keeps 0 of 42,349 values beyond its documented
limit (the floor of rounds 7 and 8 was about 1 in 1,200, so about 35
would have been kept at the old rate). What is left is the limit it
documents, a quoted value under 12 characters inside its quotes, 1 value
in each seed set.

## Surfaces and widths

From D on `afec39d` and Q on `b1052dd` (`test_board_s18`, 31 of 31): 18
surfaces (Board, empty board, the pinned band, task sheet, shortcuts,
command menu, Inbox, Triage, Knowledge list and entry, Settings, theme
gallery, Roadmap, Requests panel, Ask the PM, Squads, the squad thread,
Insights) x 390 / 1024 / 1440 x light / dark x 6 themes (default,
Gruvbox, Gloaming, Greenbar, Foolscap, Sightline): no horizontal overflow,
no mid-word ellipsis, no " · ", no CSS capitals, one page head rule, the
band pinned. The header: 10 views x 24 widths (320-1920 with every
boundary) x mouse and touch x two projects: one row from 641 px, every
control named, the three words all or none, the give-way order right
(Q). Simple view at 390/768/1024/1440/1920 in both modes (`test_board_s14`
`SimpleViewWidths`, 4 of 4 runs, the phone with Filters open fits now).
The rebuilt Insights page at 390/1024/1440 in both modes: every state but
`none` as the product test expects (above).
Screenshots: `docs/qa/shots/s18/` (62, D).

## Accessibility

Real Tab presses reach every one of 1,218 focus stops on the 54 surface x
width pages, each with a visible ring and none on a hidden control; Chrome's
AX tree names all 2,323 interactive controls, none in capitals; against the
board before the design pass (`573d087`), the 117 controls with an id keep
their names (0 lost, 0 changed) (D; Q: `Keyboard.*` 5 of 5,
`NamesVsBefore` pass). Not measured here: ring contrast (Sprint 15's theme
audit does, re-run in `test_board_themes_s15`).

## Tidy

[tidy.md](sprint-18/tidy.md): every module brought to the current main
(the `~/.skillpm` home, `PM_INSIGHTS_AUTO=0` in every QA env, the rebuilt
Insights page and its capability probe, "view links first", design pass 2's
fonts and flat panels, the new `/api/info` keys), 11 markers removed for
fixed bugs, 3 new bugs with tests, `run_modules.py --browser`. This report
adds: `run_modules.py -k NAME` and drops the session's `PM_DB` / `PM_HOME`
/ `PM_SQUAD` from the child (an agent session carries the real `PM_DB`;
every module sets its own, this makes sure); `run_product_browser.py` (a
product test module with its Chrome classes on); `s18_bugs.py`;
`s18_report_probe.py`; `s18_report_s14_probe.py` and
`s18_report_s14_hook_probe.py` (the late render hook);
`gen_cases18(seed=)`; `s14_board_lib.Harness.open` waits for qa-panels
(above); `test_board_s18`'s `KNOWN` is empty, its
fixed bugs' findings kept as `FIXED` for each bug's own test.

## Regression run on `b1052dd`

Every module once, one at a time per batch (`python3
scripts/qa/run_modules.py OUTDIR ...`, the Chrome modules with
`--browser`); the non-browser batch ran beside the browser batch. Three
first runs did not count: `test_board_s18` lost its Chrome mid-module
("websocket closed by Chrome" in `SurfaceDetails`, every later test a
broken pipe; run again alone: 31 of 31), and `test_board_themes_s15` had one
stale pin (`ThemeFiles.test_readmes_and_themes_doc_say_mode_and_theme`
still quoted README's "(System / Light / Dark, in the header)", which the
fix of `qa-bug-docs-readme-pass2` rewrote; pin updated, run again: OK).
`test_board_s12` lost its Chrome once in `CoreSweep` ("Broken pipe"), then
passed alone (the first batch had also reached the 2-hour limit of a
background run). Two Chrome crashes in one day of long runs; no leftover
Chrome was running (checked), nothing points at the board; noted, not
filed.

| Module | Ran | Result | Expected failures (open bug) | Skipped | Seconds |
| --- | --- | --- | --- | --- | --- |
| `test_cli_sprint9.py` | 61 | OK | 0 | 0 | 52 |
| `test_cli_sprint10.py` | 46 | OK | 0 | 0 | 77 |
| `test_cli_sprint11.py` | 35 | OK | 0 | 0 | 48 |
| `test_cli_sprint12.py` | 41 | OK | 0 | 0 | 84 |
| `test_cli_sprint13.py` | 14 | OK | 0 | 0 | 51 |
| `test_cli_sprint14.py` | 53 | OK | 0 | 0 | 80 |
| `test_cli_s15.py` | 34 | OK | 0 | 0 | 63 |
| `test_kb_s16.py` | 51 | OK | 0 | 0 | 72 |
| `test_nudges_s18.py` | 38 | OK | 0 | 0 | 133 |
| `test_roadmap_s18.py` | 34 | OK (marker removed) | 0 | 0 | 77 |
| `test_security_s11.py` | 151 | OK (`NotKeys` updated), with `BoardInChrome` | 0 | 0 | 383 |
| `test_security_s12.py` | 313 | OK | 0 | 39 | 11 |
| `test_security_s13.py` | 404 | OK | 0 | 54 | 19 |
| `test_security_s14.py` | 182 | OK | 0 | 3 | 40 |
| `test_security_s15.py` | 105 | OK | 0 | 1 | 17 |
| `test_security_s18.py` | 393 | OK (132 markers removed, `GeneratedRound8` added) | 1 (`qa-bug-generated-full-ascii-values-kept-round-8`; `s15_strict.py`: fails on its assertion) | 18 (limits, transcript masks by design) | 29 |
| `test_hosts_s14.py` | 29 | OK | 0 | 0 | 21 |
| `test_standalone_s15.py` | 86 | OK (marker and `[0, 0]` escape removed; `HomeRaces` 5 more runs, 6 of 6 each) | 0 | 0 | 110 |
| `test_guard_server_s18.py` | 49 | OK | 0 | 1 (by design) | 109 |
| `test_board_s14.py` | 45 | OK (marker removed, 390 px back; `PluginRenderHook` added) | 1 (`qa-bug-plugin-render-hook-waits-for-next-render`) | 0 | 747 |
| `test_board_s18.py` | 31 | OK (8 markers removed, `KNOWN` empty; earlier the same day 31 of 31 too) | 0 | 0 | 665 |
| `test_board_themes_s15.py` | 34 | OK (one README wording pin updated to `0c23175`'s text) | 0 | 0 | 372 |
| `test_board_core.py` | 29 | OK | 0 | 0 | 156 |
| `test_board_pages.py` | 57 | OK | 0 | 0 | 216 |
| `test_board_pages_s10.py` | 31 | OK | 0 | 0 | 197 |
| `test_board_pages_s11.py` | 32 | OK | 0 | 0 | 416 |
| `test_board_pages_s12.py` | 29 | OK | 0 | 0 | 421 |
| `test_board_s10.py` | 37 | OK | 0 | 0 | 287 |
| `test_board_s11.py` | 27 | OK | 0 | 0 | 521 |
| `test_board_s13.py` | 18 | OK | 0 | 0 | 327 |
| `test_board_scroll_bottom.py` | 5 | OK | 0 | 0 | 42 |
| `test_board_kb_s16.py` | 10 | OK | 0 | 0 | 55 |
| `test_board_s12.py` | 24 | OK (run alone; an earlier run lost its Chrome in `CoreSweep`, "Broken pipe") | 0 | 0 | 1933 |

**All 33 `tests/qa` modules pass on `b1052dd`**, with two expected
failures, each naming an open bug filed by this report.

Product test run by this report (not QA code): `tests/test_insights_page`
`TestInsightsPageInChrome`: 7 ran, **6 subtests failed** (the `none`
state), 1 skipped: `qa-bug-insights-page-test-stale-none-state`.

Follow-up on `cffde17` (qa-s18-followup), the modules it touched:

| Module | Ran | Result | Expected failures | Skipped | Seconds |
| --- | --- | --- | --- | --- | --- |
| `test_security_s18.py` | 398 | OK (`GeneratedRound8` marker removed; `GeneratedFollowup`, `Cause18` and the `quoted-under-12` skip added) | 0 | 19 (limits, transcript masks by design) | 46 |
| `test_board_s14.py` (`--browser`) | 45 | OK (`PluginRenderHook` marker removed) | 0 | 0 | 847 |
| product `tests/test_insights_page` (`run_product_browser.py`) | 16 | OK | - | 1 | 65 |

`pm test <worktree>` (`scripts/check.sh`: compile, changelog, logo,
tests, smoke) on `cffde17` plus `pm/qa-s18-followup`: **PASS** in 347 s.

## Bugs filed this pass (Sprint 19, labels qa and bug)

`python3 scripts/qa/s18_bugs.py 2026-11-28T22:00` and `pm task list
--label bug --json`. "Fixed, re-tested" means this report (Q) or the tidy
(T) saw its test pass on main after the fix.

| Slug | Priority | Status | Found by | Test | Re-test |
| --- | --- | --- | --- | --- | --- |
| `qa-bug-lead-parallel-reads-show-message-twice` | P0 | done | [N](sprint-18/nudges.md) | `test_nudges_s18.RunningLeadDelivery.test_concurrent_reads_by_the_lead_show_a_message_once` | fixed, re-tested (T, Q) |
| `qa-bug-lead-message-lost-when-output-unread` | P0 | done | [N](sprint-18/nudges.md) | `RunningLeadDelivery.test_lead_output_lost_mid_read_keeps_the_message` | fixed, re-tested (T, Q) |
| `qa-bug-wake-at-cap-says-exit-status-0` | P2 | done | [N](sprint-18/nudges.md) | `FailedWakeSaid.test_resumed_lead_at_budget_cap_says_budget`, `..._turn_cap_says_turn_cap` | fixed, re-tested (T, Q) |
| `qa-bug-wake-startup-death-quotes-traceback-heade` | P2 | done | [N](sprint-18/nudges.md) | `FailedWakeSaid.test_startup_death_notice_names_the_error` | fixed, re-tested (T, Q) |
| `qa-bug-checkout-plugin-doctor-writes-real-home` | P0 | done | [G](sprint-18/guard-server.md) | `test_guard_server_s18.CommandsFromACopy.test_plugin_doctor` | fixed, re-tested (T, Q) |
| `qa-bug-guard-misses-real-home-subfolders` | P0 | done | [G](sprint-18/guard-server.md) | `PathTricks.test_database_in_a_subfolder_of_the_real_home` | fixed, re-tested (T, Q) |
| `qa-bug-newer-schema-db-switched-to-wal` | P1 | done | [G](sprint-18/guard-server.md) | `NewerSchema.test_newer_rollback_journal_database_left_as_it_was` | fixed, re-tested (T, Q) |
| `qa-bug-checkout-serve-writes-real-home` | P0 | done | [G](sprint-18/guard-server.md) | `CommandsFromACopy.test_foreground_serve_writes_nothing_in_the_real_home`, `test_ensure_from_a_copy_*` | fixed, re-tested (T, Q) |
| `qa-bug-pm-roadmap-env-widens-rights` | P2 | done | [R](sprint-18/roadmap.md) | `test_roadmap_s18.TestRights.test_pm_roadmap_marker_never_widens` | fixed, re-tested (Q) |
| `qa-bug-provider-key-prefixes-unknown` | P0 | done | [S](sprint-18/security.md) | `test_security_s18.Forms.test_bare_*` (60), `ThroughPm.test_stored_bare_google_oauth_client_secret` | fixed, re-tested (Q) |
| `qa-bug-secret-names-subscription-key-passcode-se` | P0 | done | [S](sprint-18/security.md) | `Forms.test_header_ocp_apim_*`, `..._x_functions_key_text`, `..._sep_passcode_name_*`, `..._sep_totp_seed_*`, `ThroughPm.test_stored_header_ocp_apim_subscription_key` | fixed, re-tested (Q) |
| `qa-bug-secret-continued-on-next-line-kept` | P0 | done | [S](sprint-18/security.md) | `Forms` (6 forms x 2), `ThroughPm.test_stored_wrapped_sk_ant_40` | fixed, re-tested (Q) |
| `qa-bug-key-body-lines-with-prefix-kept` | P0 | done | [S](sprint-18/security.md) | `Forms` (3 x 2), `ThroughPm.test_stored_pem_cat_n_no_begin` | fixed, re-tested (Q) |
| `qa-bug-url-password-before-markdown-brace-semico` | P0 | done | [S](sprint-18/security.md) | `Forms` (7 x 2), `ThroughPm.test_stored_url_markdown_bold` | fixed, re-tested (Q) |
| `qa-bug-password-separators-arrow-qeq-set-kept` | P0 | done | [S](sprint-18/security.md) | `Forms` (10 x 2), `ThroughPm.test_stored_sep_fish_set_gx` | fixed, re-tested (Q) |
| `qa-bug-generated-value-read-as-regex-or-empty-qu` | P0 | done | [S](sprint-18/security.md) | `Generated.test_gen_read_as_regex_*`, `test_gen_quote_or_bracket_start_*` | fixed for its two values, re-tested (Q); its causes still keep fresh values: the new P1 below |
| `qa-bug-run-failure-detail-masked-whole` | P1 | done | [S](sprint-18/security.md) | `FailureDetail.*`, `Surfaces.test_owner_failure_detail_keeps_the_exit_line` | fixed, re-tested (Q) |
| `qa-bug-nav-later-link-stays-after-one-gives-way` | P1 | done | [D](sprint-18/design.md) | `test_board_s18.HeaderSweep.test_bug_nav_later_link_stays_after_one_gives_way` | fixed, re-tested (Q) |
| `qa-bug-phone-sprint-name-cut-mid-word` | P1 | done | [D](sprint-18/design.md) | `Surfaces.test_bug_phone_sprint_name_cut_mid_word` | fixed, re-tested (Q) |
| `qa-bug-ellipsis-cuts-words-in-update-and-triage` | P2 | done | [D](sprint-18/design.md) | `Surfaces.test_bug_ellipsis_cuts_words_in_update_and_triage` | fixed, re-tested (Q) |
| `qa-bug-phone-show-requests-command-does-nothing` | P2 | done | [D](sprint-18/design.md) | `SurfaceDetails.test_requests_command_on_a_phone` | fixed, re-tested (Q) |
| `qa-bug-docs-readme-pass2` | P2 | done | [D](sprint-18/design.md) | `DocsVsBoard.test_readme_matches_the_board` | fixed, re-tested (Q) |
| `qa-bug-docs-readme-agents-pass2` | P2 | done | [D](sprint-18/design.md) | `DocsVsBoard.test_readme_agents_matches_the_board` | fixed, re-tested (Q) |
| `qa-bug-docs-contributing-shortcut-sections` | P2 | done | [D](sprint-18/design.md) | `DocsVsBoard.test_contributing_matches_the_board` | fixed, re-tested (Q) |
| `qa-bug-migrate-after-preflight-redoes-migration` | P0 | done | [T](sprint-18/tidy.md) | `test_standalone_s15.HomeRaces.test_migrate_checked_before_another_ran_refuses_after_it`, `test_two_migrations_at_once` | fixed, re-tested (Q, 5 of 5) |
| `qa-bug-plugin-board-panel-shows-on-squads` | P2 | done | [T](sprint-18/tidy.md) | `test_board_s18.SurfaceDetails.test_bug_plugin_board_panel_shows_on_squads` | fixed, re-tested (Q) |
| `qa-bug-phone-filters-taller-than-screen` | P1 | done | [T](sprint-18/tidy.md) | `test_board_s14.SimpleViewWidths.test_bug_phone_filters_taller_than_screen` | fixed, re-tested (Q, 4 of 4) |
| `qa-bug-generated-full-ascii-values-kept-round-8` | P1 | done (`cffde17`) | Q (this file) | `test_security_s18.GeneratedRound8.test_no_generated_value_kept` (marker removed by qa-s18-followup) | **fixed, re-tested** (qa-s18-followup on `cffde17`: only the documented `quoted-under-12` limit kept; fresh seeds `qa19fu/a`-`r` 0 of 42,349 beyond it) |
| `qa-bug-plugin-render-hook-waits-for-next-render` | P2 | done (`a9908df`) | Q (this file) | `test_board_s14.PluginRenderHook.test_on_render_hook_runs_for_the_board_already_drawn` (marker removed by qa-s18-followup) | **fixed, re-tested** (qa-s18-followup on `cffde17`) |
| `qa-bug-insights-page-test-stale-none-state` | P2 | done (`a9908df`) | Q (this file) | `tests/test_insights_page.TestInsightsPageInChrome.test_1_every_state_at_every_width_and_mode` (a product test, not edited) | **fixed, re-tested** (qa-s18-followup on `cffde17`: 16 ran, OK, 1 skipped) |

Triage (not bugs), from `pm triage list`: #91 (N; accepted as
`squad-say-never-launched`, the `Lead: not started` line T checks), #92
(G; accepted as `serve-ensure-from-worktree`), #94 (R; accepted as
`roadmap-show-fence-for-agents`, `307b998` on main), #98 and #99 (D;
accepted as `sprint-stats-label`, `kb-entry-page-head`), #109 (T: a flaky
product test, the host trial's sprint close started the analyst; still
`new`, though small-fixes-s19 `6accddb` "a host trial starts no analyst"
looks like its fix).

## Knowledge base outcomes recorded by this report

- `secret-masking-forms-keep-slipping` attempt 8 (the bare-token judge,
  `99d859d`): **mixed** (`--correct`): forms 0 of 97, but fresh seeds keep
  12 of 14,103 values.
- `secret-over-masking` attempt 8: **worked** (`--correct`): KeepText 29 of
  29 byte for byte, `test_security_s11` 151 OK.
- `header-overflow-untested-widths` attempt 11 (`0c23175`): **worked**
  (`--correct`): HeaderSweep 4 of 4 with nothing excused.
- `home-migration-never-two-dbs` attempt 4 (`1e4a6a2`): **worked**
  (`--correct`): HomeRaces 5 of 5 runs, 15 rounds all `[0, 2]`.
- Follow-up (qa-s18-followup): `secret-masking-forms-keep-slipping`
  attempt 9 (round 8's fix by cause, `cffde17`): **worked** (`--correct`,
  was mixed): round 8's seeds keep only the `quoted-under-12` limit (1 of
  14,103), fresh seeds `qa19fu/a`-`r` 1 of 42,349, the same limit, 0
  beyond.

## Left undone, or unsure

- Round 8 ran the generator in process (both maskers); the 12 kept values
  were not also written through `pm` (round 7's `ThroughPm` did that for
  each form family, and the text masker is what `pm` stores with). No
  value is printed or written anywhere: the probe prints counts, causes
  and forms only.
- The `test_board_s14` wide-width failure itself did not show in this
  pass's runs; its cause was found through the `fleet` errors of the strict
  wait (Part A) and pinned deterministically, not caught in the act at 1440.
- `home-migration-never-two-dbs` attempt 5 (rollback freezes the new
  database before moving it aside, `ae88e77`): the standalone module's
  rollback tests pass on `b1052dd`, but none of them holds a writer on the
  busy timeout across the move, so no kb outcome was recorded for it.
- Sprint 24 beyond the two findings tasks (the analyst run, the store and
  check, reactions, the dialogue, the rebuilt page) had no QA part of its
  own in this pass; only the product's Chrome test was run (one bug).
- masking-judge-every-token's claim to watch in real use (ids a user
  needed, masked) cannot be measured on temp stores; the keep cases and
  Sprint 11's world show no over-mask.
- Triage #109 is still `new`; the accepted triage items' tasks (#91, #92,
  #94, #98, #99) were not re-tested by this report.
- Follow-up (qa-s18-followup): only the modules it touched
  (`test_security_s18`, `test_board_s14`) and the product's
  `test_insights_page` were run on `cffde17`, not all 33. The fresh-seed
  pass used Sprint 15's generator only (its five alphabets, about 8,500
  full-ASCII values); 0 kept beyond the limit there is consistent with the
  product's own 6 in 93,590 full-ASCII, not proof of zero. Unlike
  `s18_report_probe.py`, `s18_followup_probe.py` prints the kept
  generated values (stdout only; none is a real key, none written to a
  store).
