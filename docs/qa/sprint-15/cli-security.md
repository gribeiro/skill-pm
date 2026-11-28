# QA Sprints 15 and 17: CLI and security (qa-s15-cli-security)

Tested on `main` at `72e1335` (worktree `pm/qa-s15-cli-security`), CLI
only, every `pm` on a temp `PM_DB`/`PM_HOME`/`HOME` with
`PM_SECRETS=file`, fake runners only (never a model), own servers on
port 0, CPU load bounded and killed.

Delivered tasks covered: db-atomic-writes (75a0b1b), db-contention-test
(in 75a0b1b), db-batch-task-reads (3f97b4b), leftovers-s15-c (210959e:
launch claims, lazy CLI parser), leftovers-s17-tests / leftovers-s17-2 /
leftovers-s17-4 (af98ded: claim snapshot, launch prefs hidden, CLI index),
mask-gaps-s14 (72e8d7a) with qa-bug-usage-error-echoes-split-or-dash-value,
qa-bug-url-password-at-then-symbol-kept and
qa-bug-unquoted-password-with-stop-char-kept.

Modules: `tests/qa/test_cli_s15.py` (points 1 to 4),
`tests/qa/test_security_s15.py` (point 5); helpers
`scripts/qa/s15_cli_lib.py`, `scripts/qa/s15_batch_capture.py` (runs one
checkout's pmtool to seed and capture), `scripts/qa/s15_strict.py` (runs
the expected failures as plain tests: each fails on its assertion, none
errors).

## Results

| # | Point | Result | Evidence |
|---|-------|--------|----------|
| 1 | Atomic writes and launch claims | **pass** | `test_cli_s15.LaunchRaces`, `RunAndRequestRaces`, `StaleClaims`, `ClaimsHidden` (all pass, under `CpuLoad` = one busy process per CPU). `pm squad launch`/`resume`: 5 rounds x 6 racers, each round exactly 1 rc 0 and 5 rc 2 ("being launched by another pm process" / "already running"), 1 fake lead recorded, new events exactly the winner's `squad` + `squad_<verb>`, no claim left. `pm worker launch` (command runner = QA fake): 3 tasks x 6 racers, 1 worker each, 1 `run_start`, at most 1 `kb_brief`, no claim left. `--dry-run` x 12 at once: no event, no claim, nothing spawned. `pm run start` 6 tasks x 8 racers: 1 winner, losers rc 2 "has an unfinished run", events exactly one `run_start`. `pm run finish` 4 x 8: one `run_finish`. `pm pm claim` 6 sessions at once: 1 won (rc 0), 5 rc 1 (its documented "not the PM"), one `pm_claim`, no `pm_demote`. `pm request close` 6 at once with a different `--task` each: all 6 rc 0, all 6 slugs kept (no lost update), at most one close message. Stale claims: a dead pid on this host and ages 121 s / 3600 s are replaced; 110 s with a live pid refuses (rc 2, names the pid, no event, claim untouched); another host refuses until 121 s; a future time, broken JSON, a list, no `t`: replaced, no traceback. `launch.*` hidden from `GET /api/prefs` and `pm prefs get`; an agent's `pm prefs set launch.squad.y` exits 2. |
| 2 | Batched reads | **pass** | `test_cli_s15.BatchedReads`. The merge's own fixture (`tests/batch_reads_fixture.py` at 3f97b4b) at 240 tasks plus a comment on every 3rd, label on every 4th and run on every 7th task, seeded by `3f97b4b^1` (5d26548, extracted with `git archive`: no worktree), the DB copied per build. 45 outputs (13 board API calls, 16 `pm` reads x JSON and text): `3f97b4b^1` vs `3f97b4b` **0 of 45 differ** (byte-identical). Main vs `3f97b4b^1`: 25 differ, all additions (new keys such as `model`/`size`; one new `model: opus (squad web default)` line in `pm task show`), nothing changed or dropped. Statements on main at 240 tasks: `/api/tasks` 12, `?archived=1` 11, `?archived=only` 11, all projects 14-15, `/api/squads` 14-15, `pm task list` 12-13, `db.list_tasks` 6, `pm next` 21-25, `pm task show` 40, `pm status` 41 (the product test's own budget for `pm status` is 50: it does more than list); the unbatched build: 729 for `/api/tasks`, 2,079 for `pm status`. Every call takes the same count at 120 and 240 tasks (no N+1 left). Note: `pm status` (41) is over the "under 15" figure the done definition gives for the board refresh; the PM's test documents it as accepted, so not filed. |
| 3 | Lazy CLI parser and CLI index | **pass** | `test_cli_s15.LazyParserInProcess`, `LazyParserThroughPm`, `CliIndex`. In process (`cli._main`'s parse with the lazy parser and its fallback vs every parser built): `-h` of all 167 commands and subcommands identical; 792 usage errors per value (unknown `--flag=v`/`--flag v`, secret-named unknown flag, extra positional, unknown subcommand, every choice and int option, positional choices) for a generated value and for "Sprint 15": identical text and exit code; missing arguments and wrong types for every command: identical; 58 edge command lines (abbreviated `--pro`/`--js`/`--re`/`--no-plug`, `-pdemo`, `-p=demo`, `-p task list`, a value that is a command name, `--`, `-h` before/after a subcommand, unknown commands with "maybe you meant", non-ASCII): identical. Through `bin/pm` (lazy, index stubs) vs `bin/pm` forced to build everything: `-h` and an unknown-flag error of all 34 top-level commands identical. A user plugin whose configure hook sets `parser.epilog` (the recorder can't model it: `NeedFull`) plus argument groups, a mutually exclusive group and a positional choice: `pm qa15 -h`, `pm -h`, bad type, bad choice, mutex error and `pm task lst` identical; the command runs. Index: `cli_index.build()` equals `pmtool/cli_index.json` entry for entry (27 modules, every `cli.PLUGINS` module present); a changed fingerprint or a command a module adds makes `stubs_for` import it; a broken or missing index loads as empty. |
| 4 | Usage-error masking by position | **fail (over-masking)**: qa-bug-usage-error-masks-ordinary-values (P2) | Generated values (a provider key, 24 generated, 20 with symbols) under an unknown flag, `--flag=`, an extra positional, a bad choice, a bad int and a bad positional choice: masked (pass). Sprint 14's 6,981 usage errors with its 9 values on main: 0 leaks. But **every value after an unknown flag is masked**, however ordinary: `pm task list --sprint "Sprint 15"` gives `unrecognized arguments: --sprint [masked]` (the lead's case), also `worker`, `frontend`, `qa-s15-cli-security`, `Fix the login page`, `2026-11-28`, `main`, `P1`, `/Users/x/file.py`. **Decision: over-masking**, filed P2: `usage_mask`'s own docstring says it keeps every ordinary word or slug; the same value is kept under a known flag (`argument --status: invalid choice: 'Sprint 15'`) and as an extra positional; and Sprint 14 QA's keep guard `test_cli_sprint14.ArgparseValuesMasked.test_ordinary_values_stay` fails on main (`'--statsu backlog'` -> `--statsu [masked]`): a regression from mask-gaps-s14's positional rule. The bug proposes keeping values that are not `random_value` and not short mixed strings. Related (same bug): `elide` masks a squad session UUID in "already running (pid N, session [masked])". Tests: `UsageMaskByPosition` (2 expected failures). |
| 5 | Shared masking value reader: convergence | **not converged**: 6 new bugs (1 P1, 5 P2) | See "Convergence" below. `test_security_s15.py`: 105 tests, 69 expected failures, 1 skip (limit). |
| - | `pm test` on main | **pass** | `pm test` on the clean worktree before any commit: compile, changelog, logo, tests, smoke ok (87.4 s), PASS. |
| - | Checklist, CLI parts (section 7: CLI, Secrets, Regression) | **pass, with notes** | Every command touched above run with and without `--json`, error paths exit 2 with `{"error": ...}` (racers' losers checked). Secrets: the new agent-writable surface (launch claims in prefs) hidden and refused. Regression on main: `test_security_s14.py` 182 ran, 0 failures, **42 unexpected successes** (every Sprint 14 masking bug fixed: its markers should go, mask-gaps-s14's prediction holds); `test_security_s13.py` 404 ran, OK; `test_cli_sprint14.py` 53 ran, 18 failures, 2 unexpected successes: 17 are the goal-plan tests that file tasks without `--request N` (leftovers-s17-3 item 4, the QA helpers; qa-s15-tidy's scope), 1 is `test_ordinary_values_stay` (bug of point 4). |

## Convergence of the value reader (point 5)

Sprint 14's adversarial generator (5 alphabets x 9 forms x 40 values at 20
characters, 1,767 cases) keeps **0** on main: mask-gaps-s14 closed
everything Sprint 14 found, and the three re-tested done definitions hold
(`S14BugsRetest`: split and dash-first values in 6 x ~110 usage errors,
`@` then `! % * & ^ $ ~ + =` in URL passwords at 3 lengths, the 12 stop
characters in the unquoted forms).

The same generator **5 times larger** (200 values per alphabet at 12, 16,
24 and 32 characters: 4,000 values, 35,227 cases, 34,578 after the
exempt ones) and nothing forcing a digit into the values (Sprint 14's
`s11.rand` adds `Q7`...`z9` to its own alphabets) keeps:

| Cause (bug) | Task text: values / cases | Transcripts: values / cases | Example |
|---|---|---|---|
| letters only, or < 3 classes and no digit (qa-bug-password-of-letters-only-kept, **P1**) | 62 / 496 | 62 / 64 | `DB_PASSWORD=FtLjnjzXbSZC` (base64 alphabet: 272 cases; symbols: 208) |
| judged on a cut part or as code (qa-bug-unquoted-password-judged-on-a-cut-part) | 60 / 232 (88 trimmed under 12, 48 quote/bracket start, 44 read as code, 28 `&x=` cut, 24 read as regex) | 57 / 127 | `DB_PASSWORD=o(0PNQAJiQ#L/n[!-HU2h,#9`, `...=[masked]&hkL=7un09wIjHt\|Q` |
| URL `@word` then `/ ? #`, or digits then `/ ? #` (qa-bug-url-password-at-word-then-slash-kept) | 20 / 20 | 20 / 20 | `postgres://app:[masked]@NEo9MiZV?U@db...`, `postgres://app:1#QMeMpPK&%i@db...` |
| URL password with a quote or `< >` (Sprint 14 limit, skipped) | 22 / 22 | 22 / 22 | |

Kept rate (task text, distinct values, limits out): **142 of 3,924
values (3.6 %)**; letters and digits (alnum, urlsafe) keep 0; base64 and
symbol alphabets lose only the letters-only values; full ASCII loses
about 3 % of its cases.

New forms (`NewForms`, 34 forms, both maskers): 12 pass (Basic auth
headers, `-passin pass:`, PowerShell `$env:`, JDBC `;password=`, escaped
JSON URL with a port, full-width `＝`, libpq `key=value`, git credential
lines, `X-Auth-Token`, SQL `WITH PASSWORD`, mongo shell `pwd:`, `.netrc`
`default`). 22 kept, filed as 3 bugs:

- qa-bug-secret-names-pw-auth-accountkey-unknown: `DB_PW=`, `--pw`,
  `SSHPASS=`, docker `config.json` `"auth"`, `.npmrc` `_auth=`, Azure
  `AccountKey=`, wp-config `AUTH_KEY`/`NONCE_SALT`, `HMAC_KEY=`,
  `redis-cli -a` (10 in task text; the transcript masker masks
  `AccountKey=` and `HMAC_KEY=`).
- qa-bug-password-forms-space-yaml-block-kept: Dockerfile `ENV NAME
  value`, YAML `|` and `>-` block scalars, `!!str` tags, `&pw` anchors,
  `password -> v`, `IDENTIFIED BY 'v'`, `gh secret set NAME --body v`,
  "the password is v", ODBC `PWD={v}` (10, both maskers).
- qa-bug-url-password-before-escaped-quote-or-pipe: a host followed by
  `\"` (escaped JSON without a port) or `|` (a markdown table cell).

Through an agent's `pm task add --detail` (`ThroughPm`): the passing
forms and a 1-in-40 sample of the passing generated cases (over 500)
leave nothing in the DB rows, the
DB file, pm output or `pm log`; one sample of each bug leaks there
(expected failures).

Limits counted, not filed: exempt by PM decision (start `/ . ~`, dotted
name): 199 cases (111 `/`, 44 `.`, 35 `~`, 9 dotted); Sprint 13 template
starts `$ % { <`: 450 cases; values with no name at all (QA judgement):
5 of 5 kept (`.pgpass` line, `htpasswd -b`, `keyring set`, `smbclient -U
user%pw`, `ConvertTo-SecureString "v"`); URL quote or angle: 22.

**Verdict: not converged.** Sprint 14 found 9 new bugs, Sprint 15 finds 6
new masking bugs (plus 1 over-masking), each a family Sprint 14's sample
was too small or too regular to reach: misses went from 0 of 1,767 on
Sprint 14's own sample to 142 of 3,924 values (3.6 %) on a 5x sample
with irregular values, and 22 of 34 new forms. The reader itself held
(nothing kept because a quoted value was cut, the escaped-JSON and
over-256 fixes hold); what remains is the judge (`random_value`'s class
rule and the code/regex exemptions), the unquoted end rules, the URL end
set and the list of names and separators. The grammar test
(`tests/test_mask_grammar.py`) should take these dimensions: values
without digits, the full ASCII alphabet with every position for the
stop characters, URL ends `\` and `|`, value-on-next-line forms, and the
names above.

## Bugs filed (Sprint 16, labels qa + bug)

| Slug | Priority | Point |
|---|---|---|
| qa-bug-usage-error-masks-ordinary-values | P2 | 4 (over-masking) |
| qa-bug-password-of-letters-only-kept | P1 (security) | 5 |
| qa-bug-unquoted-password-judged-on-a-cut-part | P2 (security) | 5 |
| qa-bug-url-password-at-word-then-slash-kept | P2 (security) | 5 |
| qa-bug-url-password-before-escaped-quote-or-pipe | P2 (security) | 5 |
| qa-bug-secret-names-pw-auth-accountkey-unknown | P2 (security) | 5 |
| qa-bug-password-forms-space-yaml-block-kept | P2 (security) | 5 |

No P0: every done definition tested holds (the over-masking is not in
mask-gaps-s14's done definition; it breaks Sprint 14 QA's keep guard).

## Knowledge base

- `double-launch-race` attempt 2 (worked): confirmed by
  `LaunchRaces.test_squad_launch_and_resume_one_lead_per_round` (5 rounds
  x 6 racers under load: one lead per round) and the worker race (recorded
  with `--author qa`).
- `secret-masking-forms-keep-slipping` attempt 6 (worked, "whether it has
  converged is unknown until QA's next adversarial pass"): corrected to
  mixed with this pass's numbers (recorded with `--author qa`).

## Rows I'd add (not edited: tests/qa/README.md and docs/qa/checklist.md)

tests/qa/README.md, module list:

- `test_cli_s15.py`: launch-claim races under CPU load (squad
  launch/resume, worker launch, run start/finish, pm pm claim, request
  close), stale claims, batched reads vs the unbatched build (git
  archive of `3f97b4b^1`, `scripts/qa/s15_batch_capture.py`), lazy
  parser vs a full build (in process and `bin/pm`), CLI index, usage
  masking by position. Helpers `scripts/qa/s15_cli_lib.py`.
- `test_security_s15.py`: the value reader's adversarial pass (5x
  Sprint 14's generator, new forms, nameless limits, through pm);
  `python3 scripts/qa/s15_strict.py` runs both modules' expected failures
  as plain tests.

docs/qa/checklist.md, section 7 Regression list:

- since Sprint 15, `tests/qa/test_cli_s15.py` (claims, batched reads,
  lazy parser and index, usage masking) and `tests/qa/test_security_s15.py`
  (value reader convergence); `scripts/qa/s15_strict.py` checks every
  expected failure still fails on its assertion.

docs/qa/checklist.md, a new item in section 7:

- **Races:** for any read-then-write path a sprint adds, race 6+ `bin/pm`
  processes under `s15_cli_lib.CpuLoad` (bounded, killed) with the QA
  fake runner; exactly one winner, losers exit 2 and the event log grows
  only by the winner's events.
- **Generated values:** use generators that don't force digits (Sprint
  14's `s11.rand` does for its own alphabets) and several lengths; count
  kept values by cause, not only pass/fail.

## Left undone / unsure

- The CPU load is one busy process per CPU for the race tests; the
  contention test of db-contention-test (12 writers) was not re-run under
  extra load beyond `pm test`.
- `pm status` takes 41 statements at 240 tasks (constant): over the 15 of
  the board refresh, within the PM's documented 50; not filed.
- The 17 `test_cli_sprint14` failures from goal tasks filed without
  `--request` are QA helper updates (qa-s15-tidy), not product bugs.
