# QA Sprint 14: security (usage errors, re-test of the Sprint 13 masking bugs, adversarial pass)

Task: `qa-s14-hosts-security`. Tested on main **8606b5e** (worktree branch
`pm/qa-s14-hosts-security`, from `squad/qa` = main + the QA tidy; no
product file differs from main). Under test:

- **argparse-errors-echo-values** (done in leftovers-s14, merge
  **ebb17f8**): `cli._Parser.error` passes argparse's message through
  `pmtool/usage_mask.clean`.
- The 7 Sprint 13 masking bugs, fixed by **mask-gaps-s13** (merge
  **09c7b8d**).
- PR #1's new agent-readable path: Antigravity `transcript.jsonl` parsing
  (merge **1826ef5**).

Test module: `tests/qa/test_security_s14.py` (new). Helpers in
`scripts/qa/s14_hosts_lib.py`: `usage_values` / `usage_argvs` /
`usage_error` (every usage error of every subcommand, parsed in process,
never run), `variant_cases` / `identifier_cases` (new variants of the
Sprint 13 bugs), `gen_cases` / `exempt` / `cause` (generated passwords),
`agy_transcript` (an Antigravity transcript with planted values in every
step shape). Probes: `python3 scripts/qa/s14_hosts_lib.py
usage|variants|adversarial|adversarial-tx`. Planted values are built at run
time from fragments (`s11_secrets_lib.make` / `rand`); no file or task holds
a complete key, and the bugs below describe values by shape only.

Safety: in-process parsing used a temp `PM_DB`/`PM_HOME`; every `pm` ran as
`bin/pm` with temp `PM_DB`, `PM_HOME`, `HOME` and every host variable
removed, then the markers each test sets. The real DB, the live board and
the real HOME were not touched.

Run:

    python3 scripts/qa/run_modules.py /tmp/out test_security_s14.py test_security_s13.py

## Results

| Module | Ran | Pass | Expected failures (filed bugs) | Skipped (limits, reasons below) | Failures |
| --- | --- | --- | --- | --- | --- |
| test_security_s14.py (new) | 182 | 135 | 44 (9 bugs) | 3 | 0 |
| test_security_s13.py (regression) | 404 | 350 | 0 | 54 | 0 |
| test_security_s12.py (regression) | 313 | 273 | 0 | 39 | **1** (`test_keep_camel_word_value`: qa-bug-overmask-word-value-after-meta-name) |

The usage-error matrix alone covers 139 parsers: about 5,700 usage errors
(9 planted values x about 640 argument lists), each run with and without
`--json`.

PM decision kept (qa-xs-s13-integrate-and-decide): the masker's documented
exemptions (a value starting with `/`, `.` or `~`; a dotted name, one `.`
between letters) are limits, not bugs. The adversarial pass skips such
values and counts them (`Adversarial.test_exempt_counted`); it also skips
values starting with `$ % { <` (template starts, a Sprint 13 QA limit).

## Delivered tasks: pass/fail on main 8606b5e

| Delivered | Result | Checked by |
| --- | --- | --- |
| argparse-errors-echo-values (leftovers-s14, ebb17f8) | **pass** for keys and generated values; **fail** for values split into short pieces or starting with `-`: qa-bug-usage-error-echoes-split-or-dash-value | `UsageErrorsInProcess`: 139 parsers (pm and the built-in plugins' commands), per value about 640 usage errors: unknown `--flag=v` / `--flag v`, an unknown secret-looking flag, an extra positional, an unknown subcommand, every option with choices (`--opt v`, `--opt=v`) or an int/float type, every positional with choices; also with `--json` (the `{"error"}` text). A provider key, a 24-character generated value and a 20-character one with symbols are never echoed (pass). `UsageErrorsShortSecretFlag`: an 8-character value under `--db-password`/`--api-token=`/`--client-secret` is `[masked]` (pass). `UsageErrorsCli`: 6 commands x 3 values x with/without `--json` through `bin/pm` as an agent for each of the 4 markers, as a person on a real pty, and with no terminal and no marker (pass); `model set-key NAME KEY` refuses the extra argument without echoing it (pass). |
| qa-bug-escaped-json-password-kept | **pass** (7 of 8 new variants); `"` quotes: qa-bug-escaped-json-u0022-quotes-kept | `S13Variants*`: capitalised name, `client_secret`, `api_key` in a body string, three escape levels (7 backslashes), an escaped quote inside the value, kubectl last-applied-configuration, a logfmt line holding JSON; through pm `ej-capital-name`, `ej-log-line`, `ej-escaped-quote-in-value` |
| qa-bug-url-password-hash-empty-user-ipv6 | **pass** (5 of 8 new variants); `@` then a symbol: qa-bug-url-password-at-then-symbol-kept | IPv6 zone id (`%25en0`), empty user with `#`, `redis+sentinel`, `?` and `#` together, IPv4 host; through pm `url-ipv6-zone`, `url-empty-user-hash` |
| qa-bug-quoted-password-cut-at-punctuation | **pass** (7 of 9 new variants); over 256 characters: qa-bug-assigned-secret-over-256-chars-tail-kept | every stop character in one quoted value, `\'` and `\"` inside, a triple-quoted value holding a quote, `rb''`, `$'...\'...'`, TOML literal holding `"`; through pm `qp-many-stops`, `qp-escaped-dq`. Generated passwords in quoted forms: 0 kept (below) |
| qa-bug-password-name-suffix-and-flag-forms | **pass** (13 of 14 new variants); `curl -uUSER:PW`: qa-bug-curl-u-joined-password-kept | `PASSWORD_2`, `Password2`, `dbPassword2Prod`, `apiKey2`, `API_KEY_PROD`, `my.api.key`, `ADMIN_PASS_2`, `-srcstorepass`, `-deststorepass`, `curl --user`, `--proxy-user`, a multi-line `.netrc`, `.netrc` with `account`; through pm `nm-PASSWORD_2`, `nm-netrc-multiline` |
| qa-bug-control-chars-split-key | **pass** (all 13 new variants) | U+0001, U+0002, U+0008, U+000E, U+0010, U+001F, U+0081, U+008D, U+009F inside a key, DEL every 4th character, ESC inside an assigned value, BEL inside a URL password, NUL inside a `ghp_` token; through pm `cc-1f`, `cc-9f`, `cc-in-url-password` |
| qa-bug-whsec-base64-secret-partly-kept | **pass** (4 of 5 new variants); starting with `/`: qa-bug-whsec-base64-starting-with-slash-kept | starting with `+`, `==` padding, inside JSON, the 24-character minimum; through pm `whsec-padded` |
| qa-bug-aws-id-joined-in-identifier | **pass** (all 8 new identifier variants, in process and through pm: slug, label, lead session); in task text an id joined by `_`: qa-bug-aws-id-joined-by-underscore-in-task-text | `-prod` suffix, `aws:` prefix, dots on both sides, upper case joined by `_`, the id twice, camelCase, `asia...`, a digit before; `asia-pacific-rollout-2026` and a plain slug accepted |
| PR #1 Antigravity transcript.jsonl (1826ef5) | **pass** | `AntigravityTranscript`: 13 provider/key shapes, 6 Sprint 13 variants and 36 generated passwords in USER_INPUT, PLANNER_RESPONSE (thinking, content, a tool call's JSON-quoted `CommandLine`, `CodeContent`, a dict arg and `toolSummary`), GENERIC output and errors and an unknown step type; `pm run start --transcript` (as `ANTIGRAVITY_AGENT`), `pm run transcript` (`--json` and text, live and archived), `pm run finish` (archive of all items): no probe in any output, in the DB (rows, `pm.db`/`-wal`/`-shm`) or in any file under the pm home and the temp HOME but the source transcript |

## Adversarial pass: generated passwords

40 generated 20-character passwords per alphabet (letters+digits;
+`!@#$%^&*`; full printable ASCII; base64; URL-safe), each in 9 forms
(`DB_PASSWORD=v`, `="v"`, `='v'`, YAML plain and double-quoted, JSON
(escaped as JSON), `--password=v`, `--password v`, a postgres URL; a
quoted form skips a value holding its own quote). A case fails when the
whole value or 10 characters of it in a row survive.

| Forms | Task text | Transcripts |
| --- | --- | --- |
| quoted (`"v"`, `'v'`, YAML `"v"`), JSON: all alphabets | **0 kept** | **0 kept** |
| any form, letters+digits, base64, URL-safe | **0 kept** | **0 kept** |
| unquoted (`=v`, YAML plain, `--password=v`, `--password v`) with `!@#$%^&*` | 7 of 40 per form kept (whole value: the part before `&` is under 12) | 7 of 40 (`=v`, `--password=v`, `--password v`), 2 of 40 (YAML): the tail after `&` |
| unquoted, full ASCII symbols | 29 of 37 per form | 6 to 29 of 37 |
| URL, `!@#$%^&*` | 1 of 40 (`@` then a symbol) | 1 of 40 |
| URL, full ASCII | 19 of 37 (5: `@` then a symbol; 14: an unencoded quote or `< >`) | same |

Filed: qa-bug-unquoted-password-with-stop-char-kept (the unquoted rows;
Sprint 13 left the *shell* case as a limit, but `.env`, YAML and properties
files do not quote such values), qa-bug-url-password-at-then-symbol-kept.
Left as a limit (QA judgement): a URL password holding an unencoded quote
or `<`/`>` (they end a URL in prose and HTML).

Through pm (`AdversarialCli.test_through_pm`): every generated case the
masker handles (over 1,000, 60 per task, in `--detail` and `--notes`) is
in no DB row, no raw DB file, no `pm task show` (text and `--json`) and no
`pm log --json` output. The same values in the Antigravity transcript
(above): nowhere either.

## Limits (skipped with the reason)

- `akia-text-lower` (a lowercased AWS key id in prose): not a usable key as
  written; identifiers, where tools lowercase names, refuse it.
- `Adversarial.test_url_quote_or_angle`: a URL password holding `"`, `'`,
  `<` or `>` unencoded.
- Values the masker exempts by PM decision (`/ . ~` starts, a dotted name)
  and the `$ % { <` template starts: skipped in the adversarial pass and
  counted.

## Bugs filed

All supervisor-level, labels `qa`, `bug`, `security`, P2 (no done
definition broken: each fix's own cases still pass):

| Slug | Re-test of | Expected failures |
| --- | --- | --- |
| qa-bug-usage-error-echoes-split-or-dash-value | argparse-errors-echo-values | `UsageErrorsInProcess.test_usage_split_*` / `test_usage_dash_first*` (12), `UsageErrorsCli.test_split_value_through_cli` |
| qa-bug-url-password-at-then-symbol-kept | qa-bug-url-password-hash-empty-user-ipv6 | `S13VariantsText`/`Transcript.test_url_at_then_*` (6), `S13VariantsCli.test_url_at_then_bang_detail`, `Adversarial.test_url_at_then_symbol` |
| qa-bug-unquoted-password-with-stop-char-kept | qa-bug-quoted-password-cut-at-punctuation (unquoted side) | `Adversarial.test_unquoted_stop_char_text` / `_transcript`, `AdversarialCli.test_unquoted_stop_char_through_pm` |
| qa-bug-escaped-json-u0022-quotes-kept | qa-bug-escaped-json-password-kept | `S13Variants*.test_ej_u0022_quotes` (2), `S13VariantsCli.test_ej_u0022_quotes_detail` |
| qa-bug-assigned-secret-over-256-chars-tail-kept | qa-bug-quoted-password-cut-at-punctuation | `S13VariantsText.test_qp_quoted_300` / `test_qp_unquoted_300`, `S13VariantsTranscript.test_qp_quoted_300`, `S13VariantsCli.test_qp_unquoted_300_notes` |
| qa-bug-curl-u-joined-password-kept | qa-bug-password-name-suffix-and-flag-forms | `S13Variants*.test_nm_curl_u_joined` (2), `S13VariantsCli.test_nm_curl_u_joined_detail` |
| qa-bug-whsec-base64-starting-with-slash-kept | qa-bug-whsec-base64-secret-partly-kept | `S13Variants*.test_whsec_starts_with_slash` (2), `S13VariantsCli.test_whsec_starts_with_slash_detail` |
| qa-bug-aws-id-joined-by-underscore-in-task-text | qa-bug-aws-id-joined-in-identifier (task text side) | `S13Variants*.test_akia_text_underscore` / `_suffix` (4), `S13VariantsCli.test_akia_text_underscore_detail` |
| qa-bug-overmask-word-value-after-meta-name | over-masking regression from qa-bug-password-name-suffix-and-flag-forms (camelCase names) | `OverMaskCamelNames.test_camel_meta_names_kept`, `test_through_pm`; and `test_security_s12.TextMasking.test_keep_camel_word_value` fails (not this task's module, left as is) |

The last one was found by the regression run, not the attack: Sprint 12's
over-masking guard `passwordPolicy: MinLength12Chars` (kept on 3040580) is
now masked, since mask-gaps-s13 reads `passwordPolicy` as a secret name and
the meta word after it (`Policy`) only excuses hex and UUID values. Its own
pm task shows the bug: its title and detail, written by an agent, came out
masked.

## Regression

`python3 scripts/qa/run_modules.py /tmp/out test_security_s13.py
test_security_s12.py test_security_s11.py` on this branch (product code =
main 8606b5e): test_security_s13.py 404 ran, 0 failures (the 7 Sprint 13
bugs' own cases stay fixed); test_security_s12.py 313 ran, 1 failure (the
over-mask above); test_security_s11.py 150 ran, 0 failures. `pm test` on the branch:
PASS (compile, changelog, logo, tests, smoke).
