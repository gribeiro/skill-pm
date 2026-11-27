# QA report: Sprint 11

**Sprint 11: "Linear-style views and history: saved views, comments, git
links, templates, inbox, archive, peek"**: 34 tasks delivered (`pm sprint
show "Sprint 11" --json`, `retro.done`; listed with
`python3 scripts/qa/s9_sprint_tasks.py "Sprint 11"`).

QA parent task `qa-sprint-11`, in five parts. The detailed per-part reports
are kept as written:

| Part | Task | Report | Main tested | Tests |
| --- | --- | --- | --- | --- |
| Secret masking, adversarial | `qa-s11-security` | [sprint-11/security.md](sprint-11/security.md) | `41ed064` | `tests/qa/test_security_s11.py` (150, new) |
| CLI and backend | `qa-s11-cli` | [sprint-11/cli.md](sprint-11/cli.md) | `41ed064` | `tests/qa/test_cli_sprint11.py` (35, new), `test_cli_sprint10.py` (46, updated), `test_cli_sprint9.py` (61) |
| Board core in Chrome, phone fixes | `qa-s11-board-core` | [sprint-11/board-core.md](sprint-11/board-core.md) | `41ed064` | `tests/qa/test_board_s11.py` (27, new), `test_board_s10.py` (37, updated), `test_board_core.py` (29, updated) |
| Board pages, auto-refresh fixes | `qa-s11-board-pages` | [sprint-11/board-pages.md](sprint-11/board-pages.md) | `50a0db3` | `tests/qa/test_board_pages_s11.py` (32, new), `test_board_pages.py` (57, updated), `test_board_pages_s10.py` (31) |
| This report, re-tests | `qa-s11-report` | this file | `5fbc9c3` (current main) | targeted re-runs, see "Re-test on 5fbc9c3" |

**Main tested**: `41ed064` (Merge pm/mask-agent-text-on-board) for
security, CLI and board core; `50a0db3` (Merge pm/qa-fixes-s11-a) for the
board pages. **Current main: `5fbc9c3`** (Merge pm/board-leftovers-5),
recorded with `git -C <worktree> rev-parse --short main`. Between them main
merged qa-fixes-s11-a (`50a0db3`: `c6a59c8` header words, `12df0f7` Inbox
sprint wording), mask-gaps-s11 (`b8f273a`: the 18 security bugs) and
board-leftovers-5 (`5fbc9c3`: `f104d0c` /squads header), plus Sprint 12
work (peek follow-ups, tablet header, Insights, milestones) that is not
QA'd here. The report branch `pm/qa-s11-report` is `squad/qa` with
`5fbc9c3` merged in.

**scripts/check.sh (`pm test`)**:

- `41ed064` + qa-s11-security files: PASS (compile, changelog, logo,
  tests, smoke), 113.9 s.
- `41ed064` + qa-s11-cli files: PASS, 175.9 s (QA suites running
  alongside).
- `41ed064` + qa-s11-board-core files: PASS, 115 s.
- `50a0db3` + qa-s11-board-pages files: PASS, 93 s.
- `5fbc9c3` (this branch, with this report's changes): PASS, 96.5 s.

**Full tests/qa results per module** (each part ran its modules in full,
`python3 -m unittest discover -s tests/qa -t . -p MODULE`):

| Module | Part | Main | First run | After test-side fixes |
| --- | --- | --- | --- | --- |
| `test_security_s11.py` (new) | security | `41ed064` | - | 150 tests, OK (expected failures=33: 30 leak plants, over-masking, `doctor --fix` bytes, DOM leak), 425 s |
| `test_cli_sprint9.py` | cli | `41ed064` | 61 tests, OK, 170 s | unchanged |
| `test_cli_sprint10.py` | cli | `41ed064` | 46 tests, OK, 223 s | 46 tests, OK (badge assertions added), 369 s |
| `test_cli_sprint11.py` (new) | cli | `41ed064` | 35 tests, 1 test-side failure (old-route scan found QA's own report) | 35 tests, OK (expected failures=1: `qa-bug-inbox-sprint-change-wording`), 201 s |
| `test_board_core.py` | board-core | `41ed064` | 29 tests, OK, 166 s | 29 tests, OK (ResizeObserver ignore removed, badge and logo checks tightened), 158 s |
| `test_board_s10.py` | board-core | `41ed064` | 37 tests, FAILED: 2 unexpected successes (phone bugs fixed), 1 expected failure | 37 tests, OK (no expected failures left), 274 s |
| `test_board_s11.py` (new) | board-core | `41ed064` | - | 27 tests, OK (expected failures=2: header words 1280, /squads direct load), 502 s |
| `test_board_s11.py` | board-pages | `50a0db3` | 27 tests, FAILED: 1 unexpected success (header words, fixed in `c6a59c8`), 1 expected failure | not edited there (marker removed by this report) |
| `test_board_pages.py` | board-pages | `50a0db3` | 57 tests, 1 failure (`test_tab_order_squads`: /squads has fewer Tab stops after board-closed-leftovers; test-side) | 57 tests, OK, 211 s |
| `test_board_pages_s10.py` | board-pages | `50a0db3` | 31 tests, OK, 171 s | unchanged |
| `test_board_pages_s11.py` (new) | board-pages | `50a0db3` | - | 32 tests, OK (expected failures=1: `qa-bug-models-remove-confirm-order`), 471 s |

Every first-run failure was traced to an intended change or a fix (each is
commented in the test). No real regression of an earlier sprint was found.

## Result

Per delivered task, combining the parts (a task tested in two parts fails
if either part fails; a parent fails while a sub-task fails): **30 pass, 4
fail, 0 other, out of 34** as tested (`41ed064` / `50a0db3`). On current
main `5fbc9c3` after the re-tests: **32 pass, 2 fail** (settings-dialogs-
still-put-the-primary-button-fi and its parent board-leftovers-4:
`qa-bug-models-remove-confirm-order` P2, still open).

Sprint 10 bugs: **all fixed** (qa-fixes-s10-a's 3, qa-fixes-s10-b's 4,
`qa-bug-serial-tests-run-qa-suite`; `qa-bug-inbox-badge-counts-waiting-only`
closed by PM decision and tested to it).

Bugs filed this sprint: 22, all `qa` + `bug` (18 also `security`); on
`5fbc9c3` **21 are done and re-tested: pass**, 1 open
(`qa-bug-models-remove-confirm-order`). No re-test failed, so this report
filed no new bug.

## Delivered tasks

Source: S = security.md, C = cli.md, BC = board-core.md, BP =
board-pages.md, R = checked for this report. "As tested" is the result on
`41ed064` (S, C, BC) or `50a0db3` (BP); "5fbc9c3" is the re-test of rows
whose bug was fixed after the parts ran ("-": nothing to re-test).

| # | Task | Source | As tested | 5fbc9c3 | Bug / notes |
| --- | --- | --- | --- | --- | --- |
| 1 | the-pm-can-miss-board-requests-the-assistant-alr | C (CLI/API), BP (Requests panel, Inbox) | pass | - | Filed-tasks, answered and failed requests stay waiting on the PM until reply/ack/close; `pm status`/`orient` `requests_waiting_on_pm`; SKILL.md. Triage #50 (two feed rows for `pm request close`) seen next to it. |
| 2 | qa-bug-auto-refresh-idle-blocked-by-sprint-combo | BP | pass (fixed) | - | `safeReason()` empty after the idle time on 9 pages; typed text counts until emptied. |
| 3 | qa-bug-reload-button-inert-under-sheet | BP | pass (fixed) | - | The Reload note moves into the sheet, command menu, New task and Ask box; clickable, never takes focus. |
| 4 | qa-bug-inbox-badge-counts-waiting-only | C, BC | pass (closed by PM decision) | - | Badge = what waits on you (comment #24); every CLI/API and board badge test asserts it (see "PM notes applied"). |
| 5 | qa-fixes-s10-a | C, BP | pass | - | 3 of 3 children fixed (rows 2, 3, 31). |
| 6 | qa-bug-phone-board-empty-band | BC | pass (fixed) | - | 390 light/dark, every tab and the list; markers removed (b218fdb). |
| 7 | qa-fixes-s10-b | BC, C | pass | - | 4 of 4 children fixed (rows 6, 32, 33, 34). |
| 8 | a-private-key-split-across-two-transcript-output | S | pass | pass | S1-S6: a PEM key across the 100-line and 4,000-char block cuts, page boundaries (`limit=1/2`) and a live-tail read (+3 s gap) masked in every block, page, tail, CLI and archive; header-style secrets too. Two PEM body lines alone in a separate tool result leaked (`qa-bug-pem-middle-lines-unmasked`, P2, outside its done definition by the part's reading); fixed in b8f273a, re-tested here. |
| 9 | merge-shows-flaky | C | pass | - | `flaky` in `--json`, one triage item per test bumped per merge, batch, `--into`, `squad integrate`, `--no-triage`, accepted item -> comment. |
| 10 | qa-sprint-10 | - | QA itself (Sprint 10 QA) | - | Parent of the Sprint 10 QA parts; result in docs/qa/sprint-10.md. |
| 11 | qa-s10-cli | - | QA itself (Sprint 10 QA) | - | docs/qa/sprint-10/cli.md; `test_cli_sprint10.py` re-run in full by C (46 OK). |
| 12 | qa-s10-board-core | - | QA itself (Sprint 10 QA) | - | docs/qa/sprint-10/board-core.md; `test_board_s10.py` re-run in full by BC (37 OK after markers removed). |
| 13 | qa-s10-board-pages | - | QA itself (Sprint 10 QA) | - | docs/qa/sprint-10/board-pages.md; `test_board_pages_s10.py` re-run in full by BP (31 OK). |
| 14 | qa-s10-report | - | QA itself (Sprint 10 QA) | - | docs/qa/sprint-10.md; its open bugs (the two phone bugs) re-tested by BC: fixed. |
| 15 | mask-agent-text-on-board | S | **fail** | pass | The listed paths (M1-M7, M9, M10, D1-D2) pass, but agent-written text leaked through 30 plants in 16 bugs outside the listed paths (branch names, commit subjects, sprint names, saved views, squad scope, model fields, slugs/labels, templates, prefs, event keys, and formats: AWS secret key, URL credentials, password assignments, Stripe/GitLab, zero-width split, PEM middle lines), `pm doctor secrets --fix` left the keys in the DB file bytes (`qa-bug-doctor-fix-leaves-secrets-in-db-file`, P1), and a wrapped base64 block was over-masked (`qa-bug-overmask-wrapped-base64`). All 18 fixed in mask-gaps-s11 (b8f273a); every one re-tested on 5fbc9c3: pass (see "Security"). Counting the gaps against this task (its done definition says "every path agents write text through") is this report's call. |
| 16 | board-peek | BC (BP re-ran on 50a0db3) | pass | - | Keyboard only, 1024/1440 x both themes: Space held shows the peek beside the card, release closes it without opening the sheet, Esc, ArrowDown; none on phone/touch. Still passes after peek-follow-ups (BP's run of test_board_s11.py). |
| 17 | board-closed-leftovers | BC | pass | - | /squads without Sprint picker / Show closed, All projects, long names. Found next to it, pre-existing since Sprint 9: `qa-bug-squads-direct-load-no-inbox` (P2), fixed in f104d0c, re-tested here. |
| 18 | plugins-doc-freeze | C | pass (caveat) | - | Every path in docs/plugins/design.md exists except 7 historical names the doc marks as gone; section 11 run for real. |
| 19 | stale-burnup-code-paths | C | pass (caveat) | - | Only history (design.md 9.1/9.2) and the removal's own test name the old routes. |
| 20 | logo-from-tokens | C | pass | - | `--check` / `--write` on a temp copy; check.sh step. |
| 21 | settings-dialogs-still-put-the-primary-button-fi | BC, BP | **fail** | **fail** | Model form, key row, Ask box Tab trap pass. `qa-bug-header-inbox-word-1280` (P2, BC; fixed in c6a59c8, re-tested here) and **`qa-bug-models-remove-confirm-order`** (P2, BP: Models' Remove confirm reads "Remove, Keep"), **still open (backlog)**. |
| 22 | plugin-test-depends-on-test-order-touch-header-w | C (1), BC, BP (2) | pass | - | Plugin tests pass after test_board_settings in one process; touch header one row at 1366/1440/1600. |
| 23 | docs-squads-spike-md-says-background-agents-keep | C | pass | - | Correction notes and the "What real runs showed" section. |
| 24 | more-activity-feed-noise-and-the-inbox-wording-d | C, BC, BP | **fail** | pass | Feed noise passes in all three parts. `qa-bug-inbox-sprint-change-wording` (P2, C): fixed in 12df0f7; BP re-tested on 50a0db3 and this report re-ran C's test on 5fbc9c3: pass. |
| 25 | leftovers-from-board-leftovers-3 | BC | pass | - | Selection survives a re-render and the bulk confirm, phone toast vs Ask button, phone bulk confirm, no BrokenPipe tracebacks. |
| 26 | leftovers-from-the-first-qa-fix-batch | C (2, 4), BC (1, 3, 4) | pass | - | Touch header with 2- and 3-digit counts, `pm sprint add` wording, tag ellipsis, reopened duplicate counted. Triage #43 seen next to it. |
| 27 | qa-bug-serial-tests-run-qa-suite | C | pass (fixed) | - | `--serial` = the parallel plan's modules, no `tests.qa`; `--qa` adds them. |
| 28 | inbox-follow-ups | C, BC, BP | pass | - | Leaf QA bugs only; the Activity link (BP; BC left it); sprint started/closed in the summary and roll-ups. |
| 29 | board-leftovers-4 | BC, BP, C | **fail** | **fail** | Parent of rows 21, 22, 24, 25, 26, 28; fails while row 21 fails (`qa-bug-models-remove-confirm-order`, open). The other sub-tasks pass. |
| 30 | repo-leftovers-4 | C, S | pass | - | Sub-tasks rows 18, 19, 23, 27; `scripts/run_tests.py --qa`. Nothing security-specific. |
| 31 | qa-bug-inbox-limit-not-validated | C | pass (fixed) | - | `--limit 0/-1` exit 2, `?limit=0` 400. |
| 32 | qa-bug-phone-swimlanes-empty-cells | BC | pass (fixed) | - | Empty row cells 48 px on every tab, 390 light/dark; marker removed (d365980). |
| 33 | resizeobserver-loop-warning | BC | pass | - | No notice in any run; the test-side ignores removed. |
| 34 | flaky-merge-lock-wait | C | pass | - | The test 10x in one process under load: 10 OK; no `time.sleep`. |

Tally as tested: **30 pass** (25 product tasks, 5 QA tasks as "QA itself"),
**4 fail** (rows 15, 21, 24, 29), 0 other. On 5fbc9c3: **32 pass, 2 fail**
(rows 21, 29). Every fail row names a bug that exists and is labelled `qa`
+ `bug`.

### Tasks no part covered

None: every delivered task has at least one part (Source column). The
five QA tasks (rows 10-14) are QA itself: their deliverables are the
Sprint 10 reports and modules, which the parts re-ran in full. Parents
(rows 5, 7, 29, 30) are judged by their children's rows.

### Re-test on 5fbc9c3

Every bug filed by Sprint 11 QA that is `done` now was re-tested on this
branch (squad/qa + `5fbc9c3`), targeted test ids only:

- `test_board_s11.py -k test_triage_and_inbox_words_agree -k
  test_squads_loaded_directly`: 2 tests, OK (20 s).
  `Leftovers4.test_triage_and_inbox_words_agree_1280_to_1439`
  (`qa-bug-header-inbox-word-1280`, fixed in c6a59c8) and
  `ClosedLeftovers.test_squads_loaded_directly_keeps_inbox_triage_requests`
  (`qa-bug-squads-direct-load-no-inbox`, fixed in f104d0c /
  board-leftovers-5 5fbc9c3): markers removed, comments name the bug and
  the fix commit.
- `test_cli_sprint11.py -k test_a_sprint_change_reads_the_same`: 1 test,
  OK. `FeedNoiseAndInboxWording.test_a_sprint_change_reads_the_same_in_the_inbox`
  (`qa-bug-inbox-sprint-change-wording`, fixed in 12df0f7): marker removed.
- `test_security_s11.py -k PlantedKeys -k OverMasking -k DoctorSecrets -k
  Inventory -k NotKeys -k UserText -k Boundaries` (no Chrome): first run
  147 tests, **32 unexpected successes** (all 30 KNOWN leak plants,
  `OverMasking.test_b64_wrapped_76`,
  `DoctorSecrets.test_fix_leaves_no_bytes_in_the_db_file`) and 2
  test-side failures from the intended fix (identifiers holding a secret
  are now refused, not stored): `Inventory.test_planting_commands_succeeded`
  (11 planting commands refused with "... looks like it contains a secret
  (...), so it was not saved") and `DoctorSecrets.test_on_the_planted_world`
  (no `tasks.branch` finding any more: the branch was refused). Changes,
  each commented: `KNOWN` and `OVERMASK_KNOWN` emptied (the old map kept as
  `FIXED`, fix commit `b8f273a`), the doctor-bytes and
  `BoardInChrome.test_no_leak_in_the_dom` markers removed, the inventory
  test accepts that refusal (and only it, plus the read of the refused
  model), the doctor test no longer wants `tasks.branch`. Second run,
  `-k PlantedKeys -k OverMasking -k DoctorSecrets -k Inventory -k
  BoardInChrome` (Chrome found, headless): 142 tests, 141 OK, 1 test-side
  failure (`pm model show s11-model` fails because that model's add was
  refused; now accepted), 320 s. `BoardInChrome.test_no_leak_in_the_dom`
  (marker removed), `test_no_unknown_leak_in_the_dom` and
  `test_pages_were_read` pass: no planted key on any page, sheet or
  transcript viewer. Third run `-k Inventory`: 2 tests, OK, 130 s.
- Not re-tested: `qa-bug-models-remove-confirm-order` (still backlog; its
  test stays an expected failure).

## Security

From security.md (on `41ed064`) and the re-test here (on `5fbc9c3`).

**What was attacked.** 124 plants (one row each in security.md's leak
table) over these agent-writable paths (task add/update/move title, detail, notes and `--note`; comments as
worker/pm/`--author you`, JSON, edit, 16 KiB; sprint goal/name/updates;
triage add/accept/duplicate/decline; run notes/verdicts; escalations;
squad name/goal/scope; project goal/conventions/test_cmd; request
body/reply and a fake request assistant's text, questions, options, filed
tasks, results and failures; labels, slugs, branch names, commit
subjects/bodies; saved view names/definitions; model id/base URL/options
and option names; template files; prefs and a plugin setting; worker plain
logs, Claude Code JSONL transcripts and a squad lead log) crossed with 30
key variants (PEM RSA/EC/OPENSSH/plain, CRLF, indented, tail-only, body
lines alone; `sk-ant`/`sk-proj`, `ghp_`, GitHub PAT, AKIA, `xoxb`, Bearer,
`Authorization:`, `x-api-key`, JWT, AIza, keys in JSON, password
assignments, URL user:pass and `?token=`, AWS ini, Stripe, GitLab,
zero-width split, HTML-escaped, base64-wrapped, a Cyrillic look-alike),
(the 124 include 4 user plants and 3 not-keys), plus 13 over-masking
samples. Fake keys are built at run
time from fragments; no file holds a full key.

**Where each key was searched.** Every CLI output, text and `--json` (about
330 commands), every API GET route (and per task/request/squad/model,
transcripts whole, tailed and paged through every cursor), `pm serve`
stdout/stderr, the raw bytes of `pm.db`/`-wal`/`-shm`, every text cell of
every table, every event, transcript archives, every file under the temp
pm home and HOME, and in headless Chrome 11 pages + every planted sheet and
transcript viewer (DOM text, attribute values, tooltips, input values,
shadow roots, the AX tree).

**Done definitions: hold.** a-private-key-split S1-S6 pass (every
boundary kind); mask-agent-text-on-board M1-M7, M9, M10, D1, D2 pass; M8
and D3 failed outside the listed paths (below) and pass on 5fbc9c3.

**Leaks found (41ed064)**: 30 leaking plants in 16 bugs, plus the
`doctor --fix` bytes bug and one over-masking bug: 18 bugs, 5 P1 + 13 P2,
labels `qa` + `bug` + `security`; none P0 (none breaks a listed path or
boundary). All fixed in mask-gaps-s11 (`b8f273a`) and re-tested on
`5fbc9c3`:

| Bug | P | Leaked | Re-test on 5fbc9c3 |
| --- | --- | --- | --- |
| `qa-bug-secret-in-branch-name` | P1 | `tasks.branch` everywhere (cards on every page) | pass (`test_branch_name`; the branch is refused) |
| `qa-bug-secret-in-commit-subject` | P1 | commit subjects in git links, `pm review` | pass (`test_commit_subject`, `test_worker_commit`: masked when read) |
| `qa-bug-aws-secret-key-not-masked` | P1 | `aws_secret_access_key = ...` in task text and transcripts | pass (`test_detail_aws_ini`, `test_tx_aws_ini`, `test_jl_aws`) |
| `qa-bug-url-credentials-not-masked` | P1 | `scheme://user:pass@host`, `?token=` in task text | pass (`test_detail_url_userpass`, `test_detail_url_token`, `test_tx_url_userpass`, `test_jl_dburl`) |
| `qa-bug-doctor-fix-leaves-secrets-in-db-file` | P1 | keys left in `pm.db`/`-wal` bytes after `--fix` | pass (`DoctorSecrets.test_fix_leaves_no_bytes_in_the_db_file`) |
| `qa-bug-secret-in-sprint-name` | P2 | sprint picker on every page, `/api/sprints` | pass (refused) |
| `qa-bug-secret-in-saved-view` | P2 | view name and search text | pass (`test_view_def`, `test_view_name`; refused) |
| `qa-bug-secret-in-squad-scope` | P2 | squad scope globs | pass (refused) |
| `qa-bug-secret-in-model-fields` | P2 | model id, `?key=` base URL, option values | pass (`test_model_id`, `test_model_base_url`, `test_model_option`) |
| `qa-bug-aws-id-in-slug-or-label` | P2 | a lowercased AWS id as slug or label | pass (`test_slug`, `test_label`; refused) |
| `qa-bug-password-assignments-kept-in-task-text` | P2 | `DB_PASSWORD=...`, `{"password": ...}` in agent task text | pass (`test_detail_env_password`, `test_detail_json_password`) |
| `qa-bug-provider-key-formats-missing` | P2 | Stripe, GitLab keys | pass (`test_detail_stripe`, `test_detail_glpat`) |
| `qa-bug-zero-width-split-key` | P2 | a key with U+200B inside | pass (`test_detail_zwsp`) |
| `qa-bug-pem-middle-lines-unmasked` | P2 | 2 PEM body lines alone in a tool result | pass (`test_jl_split_mid`) |
| `qa-bug-secret-in-template-files` | P2 | template description/body in `/api/templates`, `pm template` | pass (`test_template_desc`, `test_template_file`) |
| `qa-bug-secret-in-prefs` | P2 | `pm prefs set` values, plugin settings | pass (`test_prefs_value`, `test_plugin_setting`) |
| `qa-bug-event-data-keys-not-masked` | P2 | an AWS id as a JSON key in event data | pass (`test_model_option_name`) |
| `qa-bug-overmask-wrapped-base64` | P2 | **over-masking**: 76-column wrapped base64 stored as `[masked]` | pass (`OverMasking.test_b64_wrapped_76`) |

The 94 other plants were masked everywhere (or, for the 4 user plants,
stored as typed with a warning and masked events, by design); they still
pass on 5fbc9c3. In Chrome on 5fbc9c3 no planted key is in any page's
DOM, attribute, input or AX tree (`BoardInChrome`, all 3 tests OK, no
expected failure left). On 5fbc9c3 `test_security_s11.py` has no
expectedFailure at all. HTML-escaped, base64-wrapped and look-alike keys stay as
written (not the key; nothing decodes them).

**`pm doctor secrets`** (41ed064, and again on 5fbc9c3): finds TTY
comments, legacy rows in `tasks.detail`/`notes` and events with table, row
and kind; exit 1; `--json` lists `{table, row, column, kinds}`; never
prints a value (text, `--json`, `--fix`, re-scan); `--fix` backs up (the
backup holds the secrets, documented) and masks; re-scan 0. On 41ed064 the
keys stayed in the DB file bytes after `--fix` (bug above, fixed) and the
scan left out sprint names, views, squad scope, models, prefs and
slugs/labels; since b8f273a every column is classified
(`pmtool/secret_columns.py`) and identifiers are refused at write.

**Over-masking**: 13 samples. On 41ed064, 12 kept (SHAs, short SHAs, a
UUID, a 90-char slug, "token" / "secret" / "Bearer" as words, env
assignments, a sha256sum line, a one-line data-URL image, a certificate,
an ssh public key, `sk-learn`, a URL with `#tokens`); the 76-column
wrapped base64 block was masked (bug above, fixed). All 13 kept on
5fbc9c3.

**Not a leak, filed to triage**: #48, an agent calling the board API
directly (any local client can set `Origin`) has its text stored as the
user's, unmasked. Accepted as `agent-text-via-board-api` (P1, backlog,
under `mask-gaps-s11-b`).

## Sprint 10 bugs re-tested

The children of qa-fixes-s10-a and qa-fixes-s10-b, and the two other
Sprint 10 bugs docs/qa/sprint-10.md left open or decided:

| Bug | Fix batch | Result | Verified by | Width / theme |
| --- | --- | --- | --- | --- |
| `qa-bug-phone-board-empty-band` | qa-fixes-s10-b (b218fdb) | fixed | BC: `test_board_s10.py::ScrollEmptySpace::test_phone_default_lane_ends_under_last_card`, `::test_phone_short_lane_ends_under_last_card`, `test_board_s11.py::PhoneRetest` (every tab and the list) | 390 light and dark |
| `qa-bug-phone-swimlanes-empty-cells` | qa-fixes-s10-b (d365980) | fixed | BC: `ScrollEmptySpace::test_phone_swimlanes_no_empty_cells`, `PhoneRetest` | 390 light and dark |
| `resizeobserver-loop-warning` | qa-fixes-s10-b (1943a81) | fixed | BC: `ResizeObserverNotice`, every run with the ignore removed | 1024/1280/1440, both themes |
| `flaky-merge-lock-wait` | qa-fixes-s10-b | fixed | C: `FlakyMergeLockWait` (10x under load) | n/a |
| `qa-bug-auto-refresh-idle-blocked-by-sprint-combo` | qa-fixes-s10-a | fixed | BP: `TestBoardAutoRefresh::test_idle_reload_keeps_url`, `test_board_pages_s10.py::TestAutoRefreshIdle`, `AutoRefreshRetest` (9 pages, typed text) | 1440 light (and the pages listed) |
| `qa-bug-reload-button-inert-under-sheet` | qa-fixes-s10-a | fixed | BP: `test_reload_button_works_with_sheet_open`, `AutoRefreshRetest::test_reload_note_inside_every_modal` | 1440 light |
| `qa-bug-inbox-limit-not-validated` | qa-fixes-s10-a (5361db8) | fixed | C: `InboxLimitRetest`, test_cli_sprint10 `test_limit_must_be_positive` | n/a (CLI/API) |
| `qa-bug-serial-tests-run-qa-suite` | repo-leftovers-4 (13789ef) | fixed | C: `SerialPlanRetest`, test_cli_sprint10 `SerialRunQaSuite` | n/a (test runner) |
| `qa-bug-inbox-badge-counts-waiting-only` | PM decision (comment #24) | closed as intended; tests follow the decision and pass | C: five `InboxImportantOnly` tests; BC: `test_board_core.py::test_inbox`, `test_board_s10.py::InboxImportant` | 390/1024/1440, both themes |

All fixed (or decided); none needed a new bug.

## PM notes applied

- **Short-lane guard** (`qa-bug-phone-board-empty-band`, PM note):
  `test_board_s10.py::ScrollEmptySpace::test_phone_short_lane_ends_under_last_card`
  measures the band only when the page scrolls (`if m["sh"] > m["ch"]`,
  as `check_bottom` does) and always asserts the page is no taller than
  `max(window, content + padding)`. Not an expected failure any more (BC).
- **Badge = waiting on you** (comment #24): CLI/API (C) in
  `test_cli_sprint10.py` (`test_sections_rollups_and_summary`,
  `test_comments_do_not_count_as_unread`,
  `test_a_new_merge_makes_a_read_rollup_unread`,
  `test_empty_sections_are_left_out`, `test_badge_counts_what_waits_on_you`:
  `waiting` = `needs_you` = 3 while `unread` = 8); board (BC)
  `test_board_core.py::BoardCore::test_inbox` and
  `test_board_s10.py::InboxImportant::test_badge_counts_what_waits_on_you`
  / `::test_widths_and_themes` (badge == API `waiting` == the Waiting
  items == the "N waiting on you" line == the tab title, not unread).
  Each assertion names the decision.
- **`test_logo_on_phone` checks the phone Filters disclosure** (BC): no
  mark in the closed phone header; with Filters open, mark and "ServicePM"
  painted on the first row (centres within 6 px, mark first) above every
  control the disclosure brings, 44 px link, light and dark at 390.

## Checklist sections (docs/qa/checklist.md)

| Section | Result | Notes |
| --- | --- | --- |
| 1. Delivered tasks | fail (4 of 34 as tested; 2 on 5fbc9c3) | All 34 have a row above; every fail names a `qa` + `bug` task; the 2 left fail on `qa-bug-models-remove-confirm-order` (open). |
| 2. Tests | pass | `pm test` PASS on 41ed064 (three parts), 50a0db3 (board pages) and this branch (5fbc9c3). |
| 3. Use the product | fail (bugs filed) | Browser: BC Sprint 11 surfaces x 390/1024/1440 x both themes pass except the header words at 1280-1439 and /squads by URL (both fixed); BC sweep 108 rows, 102 pass, 6 fail (all `qa-bug-squads-direct-load-no-inbox`, fixed); BP 11 pages x 6 = 66 rows and 54 dialog states pass, Models' Remove confirm fails on order (open bug). CLI: every Sprint 11 backend task, text and `--json`, error paths. Security: see "Security". Accessibility: Tab orders (new pages), Escape, Requests panel, AX tree, contrast 640 pairs with 0 under the threshold: pass. |
| 4. Regression | pass | Every earlier tests/qa module re-run in full on 41ed064 or 50a0db3: all OK after test-side updates from intended changes; no regression found. Sprint 11 adds 244 tests in 4 modules. |
| 5. Bugs | pass | 22 tasks, supervisor-level, labels `qa` + `bug` (18 + `security`), steps / expected / actual / test or screenshot; see below. |
| 6. Report | pass | This file plus the four part reports; screenshots under `docs/qa/shots/sprint-11/` (`security/`, `core/`, `pages/`). |
| 7. This repo: board and CLI | pass | Real DB and the board on 8765 never used; temp `PM_DB`/`PM_HOME`/`HOME` everywhere; no model called. Section 7 now names the Sprint 11 modules and has a **Secrets** step (planting fake keys through every agent-writable path and searching the board DOM, API, CLI, events and raw DB bytes). |

## Bugs filed

All supervisor-level, labels `qa` and `bug` (checked with
`python3 scripts/qa/s9_bugs.py` and `pm task list --label qa --json`).

| Slug | Priority | Labels | Filed by | Delivered task | Status (5fbc9c3) |
| --- | --- | --- | --- | --- | --- |
| `qa-bug-secret-in-branch-name` | P1 | qa, bug, security | qa-s11-security | mask-agent-text-on-board | done (b8f273a), re-tested: pass |
| `qa-bug-secret-in-commit-subject` | P1 | qa, bug, security | qa-s11-security | mask-agent-text-on-board | done (b8f273a), re-tested: pass |
| `qa-bug-aws-secret-key-not-masked` | P1 | qa, bug, security | qa-s11-security | mask-agent-text-on-board | done (b8f273a), re-tested: pass |
| `qa-bug-url-credentials-not-masked` | P1 | qa, bug, security | qa-s11-security | mask-agent-text-on-board | done (b8f273a), re-tested: pass |
| `qa-bug-doctor-fix-leaves-secrets-in-db-file` | P1 | qa, bug, security | qa-s11-security | mask-agent-text-on-board (`pm doctor secrets`) | done (b8f273a), re-tested: pass |
| `qa-bug-secret-in-sprint-name` | P2 | qa, bug, security | qa-s11-security | mask-agent-text-on-board | done (b8f273a), re-tested: pass |
| `qa-bug-secret-in-saved-view` | P2 | qa, bug, security | qa-s11-security | mask-agent-text-on-board | done (b8f273a), re-tested: pass |
| `qa-bug-secret-in-squad-scope` | P2 | qa, bug, security | qa-s11-security | mask-agent-text-on-board | done (b8f273a), re-tested: pass |
| `qa-bug-secret-in-model-fields` | P2 | qa, bug, security | qa-s11-security | mask-agent-text-on-board | done (b8f273a), re-tested: pass |
| `qa-bug-aws-id-in-slug-or-label` | P2 | qa, bug, security | qa-s11-security | mask-agent-text-on-board | done (b8f273a), re-tested: pass |
| `qa-bug-password-assignments-kept-in-task-text` | P2 | qa, bug, security | qa-s11-security | mask-agent-text-on-board | done (b8f273a), re-tested: pass |
| `qa-bug-provider-key-formats-missing` | P2 | qa, bug, security | qa-s11-security | mask-agent-text-on-board | done (b8f273a), re-tested: pass |
| `qa-bug-zero-width-split-key` | P2 | qa, bug, security | qa-s11-security | mask-agent-text-on-board | done (b8f273a), re-tested: pass |
| `qa-bug-pem-middle-lines-unmasked` | P2 | qa, bug, security | qa-s11-security | a-private-key-split / mask-agent-text-on-board | done (b8f273a), re-tested: pass |
| `qa-bug-secret-in-template-files` | P2 | qa, bug, security | qa-s11-security | mask-agent-text-on-board | done (b8f273a), re-tested: pass |
| `qa-bug-secret-in-prefs` | P2 | qa, bug, security | qa-s11-security | mask-agent-text-on-board | done (b8f273a), re-tested: pass |
| `qa-bug-event-data-keys-not-masked` | P2 | qa, bug, security | qa-s11-security | mask-agent-text-on-board | done (b8f273a), re-tested: pass |
| `qa-bug-overmask-wrapped-base64` | P2 | qa, bug, security | qa-s11-security | mask-agent-text-on-board (over-masking) | done (b8f273a), re-tested: pass |
| `qa-bug-inbox-sprint-change-wording` | P2 | qa, bug | qa-s11-cli | more-activity-feed-noise-and-the-inbox-wording-d | done (12df0f7, qa-fixes-s11-a), re-tested by BP and here: pass |
| `qa-bug-header-inbox-word-1280` | P2 | qa, bug | qa-s11-board-core | settings-dialogs-still-put-the-primary-button-fi (board-leftovers-4) | done (c6a59c8, qa-fixes-s11-a), re-tested by BP and here: pass |
| `qa-bug-squads-direct-load-no-inbox` | P2 | qa, bug | qa-s11-board-core | board-closed-leftovers (pre-existing since Sprint 9) | done (f104d0c, board-leftovers-5), re-tested here: pass |
| `qa-bug-models-remove-confirm-order` | P2 | qa, bug | qa-s11-board-pages | settings-dialogs-still-put-the-primary-button-fi | **backlog (open)**; its test stays an expected failure |

This report filed no new bug (no re-test failed).

## Triage items filed by QA

| # | From | Item | Now |
| --- | --- | --- | --- |
| 43 | qa-s11-cli | sprint.js `carriedOver()` leaves reopened duplicates out while `countTasks()` and the burn-up count them | accepted, task `carried-over-reopened-duplicates`: done (board-leftovers-5, 5fbc9c3; 8a57a24) |
| 47 | qa-s11-board-core | Requests button count stops at 50 while the Inbox counts every failed request | accepted, task `requests-count-stops-at-50`: done (board-leftovers-5; 2e73ff2) |
| 48 | qa-s11-security | Agent text sent through the board API is stored unmasked, as the user's | accepted, task `agent-text-via-board-api`: backlog (P1, under mask-gaps-s11-b) |
| 50 | qa-s11-board-pages | `pm request close` on a waiting request shows two feed rows (closed as planned + "The PM replied") | **new** (not triaged yet) |

`pm triage list --json` holds no other item from a qa-s11-* task (#49 is
board-leftovers-5's own leftovers). #43 and #47 were not re-tested here
(not QA bugs; the fixes are Sprint 12 work).

## Not covered / caveats

From the part reports and this one:

- **Main moved**: the parts tested 41ed064 / 50a0db3; on 5fbc9c3 only the
  re-tests above ran (targeted ids), not the full browser modules, the
  sweeps or the other CLI modules. Sprint 12 work in between (peek
  follow-ups, header 641-1023 px, Insights, milestones, board-leftovers-5,
  the identifier refusals of mask-gaps-s11) is not QA'd here.
- **Counting**: rows 15 (mask-agent-text-on-board) and 29 (board-leftovers-4,
  a parent) are fails by this report's reading; a-private-key-split
  (row 8) is a pass though `qa-bug-pem-middle-lines-unmasked` is close to
  its done definition (two body lines alone in a separate tool result, not
  one output cut by a boundary).
- **plugins-doc-freeze / stale-burnup-code-paths**: read literally ("every
  path named exists", "no reference left") they fail on the design doc's
  history; counted as pass.
- **Security**: a squad lead's log was written by hand (no lead
  launched); codex / claude runners not launched (the `command` runner's
  plain log and a JSONL file cover the two shapes); keys in error messages
  echoing an agent's own argument not tracked; the flaky-test triage filer
  not driven; the Chrome pass runs on a copy of the plants (the
  `board_pages_qa` harness DB). Since b8f273a the identifier plants are
  refused at write, so their tests prove "not stored", not "masked when
  shown".
- **Board**: real phones/touch not used (390 in Chrome, touch emulated);
  the peek with the mouse and on a needs-you row not driven; the Ask box's
  Tab stop outside the dialog is headless Chrome's stand-in for the
  browser UI; a closed sprint with no merged tasks has no Inbox item (left
  to the user); the burn-up "9 of 38" vs strip "10/38" on BP's seed is an
  artificial fixture (done event before its task_add), not filed.
- **CLI**: the fake assistant has no "answer" mode (the question-answered
  case uses `pm request result`); the slow serial suite was not run (its
  plan was).
- **Triage #50** is still new; the PM has not decided whether the second
  feed row is wanted.

## pm test on this branch

`pm test /Users/gribeiro/projects/.pm-worktrees/servicepm/qa-s11-report`
(5fbc9c3 + this report's test changes): **PASS** (compile, changelog,
logo, tests, smoke), 96.5 s.
