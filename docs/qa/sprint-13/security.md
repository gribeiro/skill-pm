# QA Sprint 13: security (re-test of the Sprint 12 bugs, new assignment and URL rules)

Task: `qa-s13-security`. Tested on main **3040580** (worktree branch
`pm/qa-s13-security`, from main). The fix under test is mask-gaps-s12
(merge **a699f72**), which closed the 7 Sprint 12 security bugs.

Tests: `tests/qa/test_security_s12.py` (tidied: no expected failures left)
and `tests/qa/test_security_s13.py` (new). Helpers:
`scripts/qa/s13_security_lib.py` (attack and keep cases, repo samples,
identifier variants; `python3 scripts/qa/s13_security_lib.py
text|transcript|ident|samples` prints the matrix) and
`scripts/qa/s13_security_strict.py` (runs the module with `QA_S13_STRICT=1`,
so the expected failures run as plain tests). Fake keys and passwords are
built at run time from fragments (`s11_secrets_lib.make` / `rand`); no file
holds a full key.

Safety: every `pm` runs as `bin/pm` with temp `PM_DB`, `PM_HOME`, `HOME` and
`PM_AGENT` set (an agent's write). No server was started; the live board
(8765) and the real DB were not touched. Repo text for the over-masking
sweep was read from files (docs/qa, changes/) and planted in the temp DB.

Run:

    python3 scripts/qa/run_modules.py /tmp/out test_security_s12.py test_security_s13.py
    python3 scripts/qa/s12_security_strict.py /tmp/s12.log
    python3 scripts/qa/s13_security_strict.py /tmp/s13.log     # bugs' reasons

## Results

| Module | Ran | Pass | Expected failures (filed bugs) | Skipped (not bugs, reasons below) | Failures |
| --- | --- | --- | --- | --- | --- |
| test_security_s12.py | 313 | 274 | 0 | 39 | 0 |
| test_security_s13.py | 404 | 249 | 101 | 54 | 0 |

`QA_S12_STRICT=1` run (before the tidy-up): all 313 pass, 39 skipped, so
each of the 59 former expected failures passes as a plain test.
`QA_S13_STRICT=1` run: the tests that fail are exactly the 101 expected
failures, each for the reason its bug gives. tests/test_mask_gaps.py (the
fix's own tests, including `Performance.test_large_single_tokens`, the
flaky-mask-perf-test case) passed twice in a row while the other QA workers
loaded the machine.

## Sprint 12 security bugs: pass/fail on main 3040580

| Bug | Result | Checked by |
| --- | --- | --- |
| qa-bug-password-forms-not-masked (P1) | **pass** | s12 `TextMasking.test_assign_*` / `test_name_*`, `StoredThroughCli.test_assign_cli_flag`, `test_name_pass`, `test_assign_xml` (plain tests now); s13 `S12RetestCli.test_password_forms` (13 forms through `pm task add --detail`, `pm task update --notes`, `pm comment add -`) and `test_password_forms_keep_guard` (`PM_DB=/tmp/x`, prose, `${VAR}` kept). Other forms still get past the rule: filed below |
| qa-bug-invisible-marks-split-key | **pass** | s12 `invis-cgj`, `-vs16`, `-vs1`, `-hangul-filler`, `-combining-acute`, `-cgj-every-6`, `Identifiers.test_branch_cgj_inside`, `test_sprint_name_cgj`; s13 `S12RetestCli.test_invisible_marks` (CLI: U+034F every 6th character, U+FE0F/U+3164/U+0301/U+FE00/U+FFA0, a branch and a sprint name refused) and `invis-tag-a`, `-vs-supplement`, `-khmer-vowel`, `-mongolian-fvs`, `-hangul-choseong-filler`, `-enclosing-circle`, `-combining-on-digit`, a mark in the `ghp_` prefix. Control characters still split a key: filed below |
| qa-bug-url-password-with-slash-or-at | **pass** | s12 `url-pass-with-slash`, `-with-at`; s13 `S12RetestCli.test_url_password_slash_and_at`, `url-pass-slash-and-at`, `-with-colon`, `-pct40`, `-pct-encoded`. `#`, `?`, `]`, an empty user, an `@` in the user and IPv6 hosts: filed below |
| qa-bug-provider-formats-whsec-gldt | **pass** | s12 `stripe-webhook`, `gitlab-deploy`, `gitlab-runner`; s13 `S12RetestCli.test_provider_formats` (CLI), `glrt-routable`, `glpat-routable-dot`, `glcbt`, `glsoat`, `whsec-in-env`. `whsec_` in base64 (Svix): filed below |
| qa-bug-overmask-values-after-secret-names | **pass** | s12 `keep-timestamp-after-token-name`, `keep-sha-after-token-name`, `keep-uuid-after-secret-name`, `test_sprint_name_with_timestamp_accepted`; s13 `S12RetestCli.test_overmask_values_kept` (stored as written through the CLI) and the over-masking sweep below |
| qa-bug-project-rename-skips-secret-check | **pass** | s12 `test_project_rename_to_aws_id`; s13 `S12RetestCli.test_project_rename_refused` (with `--db-only --force`, `--force` and `--dry-run`: refused, name not echoed, nothing renamed), `IdentifierVariantsCli.test_rename_variants_refused` (`ghp_` and `sk-proj-` lowercased, `team-<id>`, `team.<id>`). A lowercased AWS id joined by `_` or a letter: filed below |
| qa-bug-squad-lead-session-unchecked | **pass** | s12 `test_squad_lead_session`; s13 `S12RetestCli.test_lead_session` (a key refused and not echoed, a UUID accepted and shown), `test_lead_session_variants_refused` (lowercased AWS id, spaces around, `whsec_`, a trailing dot), `IdentifierChecks.test_session_id_shape` (also `requests.session_id`: same `check_session_id`) |
| flaky-mask-perf-test | **pass** | tests/test_mask_gaps.py passed twice under load (see above) |

## What was attacked (test_security_s13.py)

223 masking cases (145 attacks, 78 ordinary texts), run through
`text_mask.mask_text` (task text) and `transcript_mask.mask` (attacks
only: transcripts are documented to over-mask more), then one case per bug
through an agent's `pm` (DB rows, the raw DB file, `pm task show` /
`pm comment list`, as stored and as a reader sees it: invisible and control
characters removed, NFKC).

- **Assignment rule, quoting**: triple quotes, Python `r""`/`b''`, bash
  `$'...'`, C# `@"..."`, `("...")`, escaped JSON (`{\"password\":\"...\"}`,
  double-escaped, AWS `SecretString`), smart quotes, YAML `!!str`, TOML
  inline tables, Go `NAME string = "..."`, JS template literals, aligned
  `=`, tab separator.
- **Assignment rule, values**: a quoted value holding `& ; , | ( < [ {`,
  a space or the other quote; values starting with `/ . ~ % {`, holding a
  `.`, an example word, 11 characters, a diceware phrase.
- **Assignment rule, names and forms**: `PASSWORD2`, `db_password1`,
  camelCase after the secret word (`passwordValue`, `secretString`,
  `tokenValue`, `apiKeyProd`), `api.key`, `spring.datasource.password`,
  `pass_phrase`, `MYSQL_PWD`, `apiKey`/`ApiKey`, `PGPASSWORD`, `DBPASS`,
  `auth_key`, `session_key`, `cookie_secret`, `JWT_SECRET`, `bearer=`,
  `privateKey`, `refresh_token`, `X-Auth-Token:`, full-width names and
  separators, a zero-width space in the name, NBSP and U+2028 separators,
  CR/LF between name and separator; CLI flags (`"--password=v"`,
  `docker run -e`, `--build-arg`, `kubectl --from-literal`, `keytool
  -storepass/-keypass`, `psql -password`, `openssl -passin pass:`, `curl -u
  user:pass`, `sshpass -p`, `gh secret set --body`), heredocs (`.env`,
  YAML into `kubectl apply`), PowerShell `$env:`, `.netrc`.
- **URL rule**: passwords with `/`, `@`, both, `:`, `#`, `?`, `]`, `%40`,
  all `%`-encoded; an empty user (`redis://:pw@`, `rediss://`), an e-mail
  as user (plain and `%40`), IPv6 hosts, `_` in the host, multi-host
  MongoDB, schemes `redis`, `amqps`, `jdbc:postgresql`, JDBC `?password=` and
  `;password=`, `postgresql+psycopg2`, `PostgreSQL`, a 17-letter scheme,
  `https://oauth2:token@`, a full-width `@`, URLs in quotes.
- **Invisible characters** (inside an `sk-ant-` key): DEL, BEL, ESC, NUL,
  C1 controls (U+0080, U+0085, U+009B), U+2028, hair space, several word
  joiners, invisible times, Khmer vowels, tags, variation selector
  supplement, Mongolian selectors, Hangul choseong filler, enclosing and
  combining marks on a digit, U+FFFC/U+FFFD, full-width plus U+034F after
  every character, U+034F inside the prefix.
- **Provider formats**: `whsec_` + base64, `whsec_` in an env line,
  lower-case-only `gldt-`, routable `glrt-t1_` / `glpat-...01...`,
  `glcbt-`, `glsoat-`.
- **Identifiers** (`check_identifier`, `check_session_id`; CLI:
  `pm project rename`, `pm squad update --lead-session`, slugs, labels):
  lowercased AWS id alone, after `-`, `.`, `_` or a letter, before a digit,
  mixed case; `ghp_`, `sk-ant-`, `sk-proj-` (as is and lowercased),
  `whsec_`, `glrt-`; spaces around, a newline, a trailing dot, 129
  characters, a path; ordinary names accepted (UUIDs, `lead-2026-11-27.1`,
  `secret-scanning-2026` as a project name, `fix-token-expires-at-2026`).

## Over-masking

No over-mask found in task text.

- 78 ordinary texts kept byte for byte in process and through
  `pm task add --detail`: git SHAs (40, 12 and 7 characters, a `git log`
  line), UUIDs (also after `session_id:` and `secret_id:`), ISO times,
  `token_expires_at:` with an ISO time, fractions and offset, epoch
  seconds and an RFC 1123 date, `token_issued_at` JSON, `secret_rotated:`,
  `token_hash:` + SHA-256, `fix token-refresh: <sha>`, prose about
  passwords, tokens, secrets and secret scanning, code (`password =
  getpass()`, `getpass.getpass("Password: ")`, type hints, `Optional[str]`,
  `${DB_PASSWORD}`, `${DB_PASSWORD:-}`, `os.environ["SECRET"]`,
  `os.environ.get(...)`, `settings.SECRET_KEY`, `request.form[...]`,
  `$(gh auth token)`, `${{ secrets.X }}`, `bcrypt.hashpw`, dataclass
  fields, keyword arguments, JS destructuring, `"********"`, k8s
  `secretKeyRef`), CLI help (`--password PASSWORD`, `--token TOKEN`,
  `--token-file PATH`, `docker login --password-stdin [host]`,
  `--api-key-env`, `--token-ttl 3600`), URLs without credentials (GitHub,
  `ssh://git@host:22/...`, `localhost:8080/users/@me`, npm scopes,
  `:8443/pkg@v2`, `user:password@` and `${VAR}` placeholders, plain queries),
  e-mails, Unix/Windows/relative paths, slugs, task ids, labels, versions,
  `PM_DB=/tmp/x`, a base64 image prefix, CSS colours, test names, Markdown
  tables, `[masked]`, HTML inputs, `%VAR%` XML placeholders, token counts,
  rate-limit headers.
- Real agent text: 680 paragraphs of docs/qa (Sprints 9-12, checklist) and
  every changes/*.md, in process (`RepoSamples`) and through `pm task add
  --detail` in 12,000-character batches (`OverMaskCli`): none changed.
- Identifiers: the ordinary names above accepted.
- The transcript masker still over-masks some of these
  (`token_expires_at:`, `secret_id: <uuid>`, `token: Optional[str]`,
  `token_file=/run/...`), as documented (masked on read, the log is kept);
  not run as tests, not a bug.

## Bugs filed (Sprint 14, labels qa, bug, security; supervisor level)

| Bug | Priority | Summary | Tests (expected failures) |
| --- | --- | --- | --- |
| qa-bug-escaped-json-password-kept | P1 | `{\"password\":\"v\"}` (JSON in a string: log lines, `aws secretsmanager` SecretString, kubectl's last-applied-configuration) kept in full; the transcript masker catches SecretString only | 9 |
| qa-bug-url-password-hash-empty-user-ipv6 | P1 | URL passwords kept in full with `#`/`?`/`]` in the password, an empty user (`redis://:pw@`, Heroku Redis), an `@` in the user, or an IPv6 host; both maskers | 19 |
| qa-bug-quoted-password-cut-at-punctuation | P2 | a quoted value stops at `& ; , \| ( < [ {`, a space or the other quote (nothing masked if the head is under 12); triple quotes, `r""`, `b''`, `$'...'`, `@"..."`, `("...")` not read | 28 |
| qa-bug-password-name-suffix-and-flag-forms | P2 | `PASSWORD2=`, `db_password1=`, `passwordValue=`, `secretString=`, `apiKeyProd=`, `api.key=`, `keytool -storepass`, `psql -password`, `curl -u user:pass`, `.netrc`, tab separator | 22 |
| qa-bug-control-chars-split-key | P2 | DEL, BEL, ESC, NUL or a C1 control inside a key: the rest is kept (shown as nothing). `pm comment add` refuses control characters, task text and notes do not | 16 |
| qa-bug-whsec-base64-secret-partly-kept | P2 | `whsec_` + base64 (Svix format) masked only up to the first `+` or `/`, or not at all | 3 |
| qa-bug-aws-id-joined-in-identifier | P2 | a lowercased AWS id after `_` or a letter, or before a digit, accepted in `pm project rename`, `--lead-session`, slugs and labels | 4 |

No P0: every delivered task's done definition holds (its own forms pass).
Each bug was checked through an agent's `pm` against the temp DB (rows and
the raw file) and `pm` output. `pm task list --label qa` held no open
security bug before filing.

## Not bugs (skipped, reason in `LIMITS`)

Documented in docs/storage.md, or judged rare or generic:

- values the rule treats as not random, as documented: under 12
  characters, a lower-case word phrase (`correct-horse-battery-staple`), an
  example word inside (`...example...`, `your...`), a value starting with
  `/`, `.` or `~` (a path), one holding a single `.` between letters (a
  dotted name), starting with `%` or `{` (a template). **Noted for the PM**:
  a generated password can look like these (`a7SaoH.Q7ZF...`, base64
  starting with `/`); masking them would over-mask paths and names, so
  they were left as limits, not filed;
- generic names: `DBPASS=` (`pass` must be a word of its own), `auth_key=`,
  `session_key=`, `bearer=`; `sshpass -p` (a bare `-p`, like `mysql -p`);
  `gh secret set NAME --body v` (the flag's name holds no secret word);
- line breaks: U+2028 or CR/LF between name and value, U+2028 inside a key;
- visible splits: a hair space, U+FFFC, U+FFFD inside a key;
- a YAML `!!str` tag, a Go/C# type between name and `=`, an unquoted `&`
  (it ends a shell word), a 17-letter scheme with no `+`;
- a lower-case-only `gldt-` string (a slug, by design);
- a key split by `.` into parts shorter than its rule (a deliberate split);
- the Sprint 12 limits (NBSP, U+3000, Braille blank, HTML entities, a
  wrapped key, one PEM line, unnamed AWS secret, `user:pass@host` with no
  scheme...) still hold and are still skipped in test_security_s12.py.

## Limits of this pass

- No board, browser or HTTP work: the board token and API were attacked in
  Sprint 12 and mask-gaps-s12 did not change them.
- `requests.session_id` was checked through `check_session_id` in process
  only (it is set from the assistant's output; no fake assistant run).
- NUL could not go through the CLI (an argument can't hold it); it was
  checked in process, and `pm comment add -` refuses it.
- Over-masking was checked on task text; the transcript masker's known
  over-masking was not re-measured.
