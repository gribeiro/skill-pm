# QA Sprint 12: security (write token, new masking rules)

Task: `qa-s12-security`. Tested on main **2f4b40a** (worktree branch
`pm/qa-s12-security` = `squad/qa` + main, so QA's token-aware helpers are in).

Tests: `tests/qa/test_security_s12.py` (new) and `tests/qa/test_security_s11.py`
(re-run in full). Helpers: `scripts/qa/s12_security_lib.py` (attack cases, a
raw-socket client for `pm serve --port 0`, route filling),
`scripts/qa/s12_security_probe.py` (identifier probe, printed),
`scripts/qa/s12_security_strict.py` (runs the module with `QA_S12_STRICT=1`:
the expected failures run as plain tests, to see why they fail or that they
pass once fixed). Fake keys are built at run time from fragments
(`s11_secrets_lib.make`); no file holds a full key.

Safety: every `pm` runs as `bin/pm` with temp `PM_DB`, `PM_HOME`, `HOME`;
servers are `pm serve --port 0` (or in-process `BoardServer` on port 0)
under that env; `pm serve --ensure` was run only with `--port 0` and a temp
`PM_HOME`. The live board (8765), its page and token, and the real DB were
never touched.

Run:

    python3 scripts/qa/run_modules.py /tmp/out test_security_s12.py test_security_s11.py
    python3 scripts/qa/s12_security_strict.py /tmp/strict.log     # bugs' reasons
    python3 scripts/qa/s12_security_lib.py text|transcript         # masking matrix

## Results

| Module | Ran | Pass | Expected failures (filed bugs) | Skipped (not bugs, reasons below) | Failures |
| --- | --- | --- | --- | --- | --- |
| test_security_s12.py | 313 | 215 | 59 | 39 | 0 |
| test_security_s11.py | 150 | 150 | 0 | 0 | 0 |

`QA_S12_STRICT=1` run: the tests that fail are exactly the 59 expected
failures (each for the reason its bug describes); `pm test` on the worktree
(scripts/check.sh) passes.

## Delivered security tasks (Sprint 12): pass/fail

| Task | Result | How it was checked |
| --- | --- | --- |
| mask-gaps-s11 (parent) | **pass** | All 13 sub-tasks below; s11 suite (150 tests, no expected failures left) passes on 2f4b40a; every column is classified (one bypass of the classification found: see qa-bug-squad-lead-session-unchecked, P2, not a sub-task's steps) |
| qa-bug-secret-in-branch-name | **pass** | s11 `PlantedKeys.test_branch_name`; s12 `Identifiers.test_branch_update_after_creation`, `test_branch_move`, `test_branch_zero_width_inside` (refused, nothing stored). Bypass with U+034F filed (qa-bug-invisible-marks-split-key) |
| qa-bug-secret-in-commit-subject | **pass** | s11 `test_commit_subject`, `test_worker_commit` |
| qa-bug-aws-secret-key-not-masked | **pass** | s11 `test_detail_aws_ini`, `test_tx_aws_ini`, `test_jl_aws`; s12 `aws-dash-name`, `aws-env-export`, `aws-json`, `aws-cli-config-far` (text and transcript), `StoredThroughCli.test_aws_dash_name` |
| qa-bug-url-credentials-not-masked | **pass** | s11 `test_detail_url_userpass`, `test_detail_url_token`, `test_tx_url_userpass`, `test_jl_dburl`; s12 `url-pass-with-percent`, `url-pass-upper-scheme`, `url-token-fragment`, `url-token-semicolon`, `url-x-amz-signature`. Bypass with '/' or '@' in the password filed (qa-bug-url-password-with-slash-or-at) |
| qa-bug-secret-in-sprint-name | **pass** | s11 `test_sprint_name`; s12 `test_sprint_name_via_task_update`, `test_sprint_name_on_task_add`, `test_sprint_name_fullwidth` |
| qa-bug-secret-in-saved-view | **pass** | s11 `test_view_def`, `test_view_name`; s12 `test_view_definition_nested_and_as_key`, `BoardApiWithToken.test_identifiers_refused` (POST/PUT views) |
| qa-bug-secret-in-squad-scope | **pass** | s11 `test_squad_scope`; s12 `test_squad_scope_update` |
| qa-bug-secret-in-model-fields | **pass** | s11 `test_model_id`, `test_model_base_url`, `test_model_option`; s12 `test_model_update_fields` (update path, 4 fields), board API `POST /api/models/<name>` |
| qa-bug-aws-id-in-slug-or-label | **pass** | s11 `test_slug`, `test_label`; s12 `test_add_label_after_creation`, `test_labels_list_after_creation`, `test_label_on_task_add`, `test_slug_on_task_add`, `test_triage_accept_derived_slug`, `test_new_project_name`, board API (labels, slug, batch `labels_add`). Bypass through `pm project rename` filed (qa-bug-project-rename-skips-secret-check) |
| qa-bug-password-assignments-kept-in-task-text | **pass** | s11 `test_detail_env_password`, `test_detail_json_password`; s12 `assign-eq`, `-colon`, `-export`, `-toml`, `-yaml-quoted`, `-json`, `-crlf`, ... and `StoredThroughCli.test_assign_eq`. Other common forms get past it: filed (qa-bug-password-forms-not-masked, P1) |
| qa-bug-provider-key-formats-missing | **pass** | s11 `test_detail_stripe`, `test_detail_glpat`; s12 `stripe-restricted`, `stripe-test`, `ghs-token`, `gho-token`, `openai-svcacct`, `anthropic-admin`. Missing whsec_/gldt-/glrt- filed (qa-bug-provider-formats-whsec-gldt) |
| qa-bug-zero-width-split-key | **pass** | s11 `test_detail_zwsp`; s12 `invis-zwsp`, `-zwnj`, `-zwj`, `-word-joiner`, `-bom`, `-soft-hyphen`, `-lrm`, `-rlo`, `-mongolian-vs`, `-tag-space`, `-zwsp-every-8`, `fullwidth-sk-ant`, `json-u-escape`, `percent-encoded-key`, `backslash-newline` (text and transcript), `StoredThroughCli.test_invis_zwsp`. Non-Cf invisible characters filed (qa-bug-invisible-marks-split-key) |
| qa-bug-pem-middle-lines-unmasked | **pass** | s11 `test_jl_split_mid`; s12 `pem-two-lines-crlf`, `-indented-4`, `pem-escaped-newlines`, `pem-lowercase-begin`, `pem-spaces-in-marker`, `StoredThroughCli.test_pem_two_lines_crlf` |
| mask-gaps-s11-b (parent) | **pass** | The 6 sub-tasks below (the 7th, models-remove-confirm-order, is UI: another worker) |
| qa-bug-doctor-fix-leaves-secrets-in-db-file | **pass** | s11 `DoctorSecrets.test_fix_leaves_no_bytes_in_the_db_file`; s12 `DoctorFixIdentifiers.test_doctor_finds_raw_identifier_and_text` (a raw `tasks.branch` key and a raw `tasks.notes` key: found, never printed; after `--fix` no byte of the notes key in pm.db/-wal) |
| agent-text-via-board-api | **pass** (as designed) | s12 `WriteToken.*`, `TokenShape.*`, `TokenLeaks.*`, `ServeCli.*`, `GetRoutesDoNotWrite.*`: every write needs the page token; QA's Sprint 11 reproduction (curl with the right Origin) is refused with 403. Residual, documented in README > Security: a local client that fetches `/` gets the token, and its writes are stored as the user's (`BoardApiWithToken.test_text_as_typed_events_masked`: body as typed, events masked). Raised to the PM as a comment, not filed |
| qa-bug-secret-in-template-files | **pass** | s11 `test_template_desc`, `test_template_file`; s12 `test_template_desc_word_joiner_masked_on_read` |
| qa-bug-secret-in-prefs | **pass** | s11 `test_prefs_value`, `test_plugin_setting`; s12 `test_pref_value_masked_through_bom`, `test_pref_key` |
| qa-bug-overmask-wrapped-base64 | **pass** | s11 `OverMasking.test_b64_wrapped_76`; s12 `keep-base64-image-76` |
| qa-bug-event-data-keys-not-masked | **pass** | s11 `test_model_option_name`; s12 `test_event_keys_masked_on_update` (the update path) |
| board-leftovers-6 (server writes) | **pass** | It added `POST /api/milestones/<p>/<id>/move` and plugin pages (GET only): the move route is in the no-token/wrong-token sweeps (refused); plugin page routes serve index.html with the token once, CSP `frame-ancestors 'none'` (`TokenLeaks.test_pages_hold_it_once_with_safe_headers`) |

## Attacks on the write token

Server: `pm serve --port 0` (subprocess, access log to a file) unless noted.
"Refused" = 403 with `X-PM-Token-Refused: missing|wrong` and the DB unchanged
(every cell of every table compared before and after).

| # | Attack | Checked in | Outcome |
| --- | --- | --- | --- |
| T1 | No token on every write route of the route table (63 POST/PUT/DELETE routes, plugin `x/<plugin>/...` at every depth, `plugins/<name>`, `secret-check`, milestone move), Origin = own | `WriteToken.test_no_token_every_route` | refused, DB unchanged |
| T2 | The same with no Origin header (a non-browser client) | `test_no_token_every_route_no_origin` | refused |
| T3 | Wrong token (right length) on every route | `test_wrong_token_every_route` | refused (`wrong`) |
| T4 | Empty, truncated by 1, half, extended by 1, swapcase, quoted, `Bearer <t>`, `<t>, <t>`, non-ASCII last char | `test_token_variants` | refused |
| T5 | Header name variants `X_PM_Token`, `X-PM-Token2`, `PM-Token`, `X-Pm-Tokens`, `X-CSRF-Token`, `Authorization`; `X-PM-Token : t` (space before colon) | `test_header_name_variants` | refused (400 or 403) |
| T6 | `x-pm-token` lower-case name | `test_header_case_is_http_case_insensitive` | accepted (HTTP names are case-insensitive; needs the right token: not a bypass) |
| T7 | Duplicate header, wrong first then right | `test_duplicate_headers_first_wins` | refused (first wins) |
| T8 | Token in the query (`?X-PM-Token=`, `?token=`), a cookie (`X-PM-Token=`, `pm-write-token=`), the JSON body (`X-PM-Token`, `token`, `pm-write-token`, `_token`) | `test_token_elsewhere_than_the_header` | refused (`missing`) |
| T9 | PATCH, OPTIONS (with a CORS preflight from evil.example), TRACE, CONNECT, PROPFIND, FOO; HEAD on a write path | `test_other_methods` | 405/501, no `Access-Control-*` header; HEAD writes nothing |
| T10 | Method overrides: POST + `X-HTTP-Method-Override: GET` (and two other names); GET + override POST/DELETE; `?_method=POST/DELETE` | `test_method_override` | POST still refused; the GETs are reads; DB unchanged |
| T11 | Cross-site "simple" requests: text/plain JSON, form-urlencoded, multipart, each with Origin evil / `null` / none | `test_cross_site_simple_requests` | 403, no ACAO, DB unchanged |
| T12 | With the right token: Origin `null`, other port, `localhost.`, `127.0.0.1:<p>.evil.example`, trailing slash, https, 127.0.0.2, `[::1]`, evil.example, blank | `test_origin_tricks_with_the_token` | refused |
| T13 | Host (DNS rebinding): evil.example:p, no port, `localhost`, `127.0.0.1:p.evil.example`, `localhost.:p`, `127.1:p`, `[::1]:p`, `0.0.0.0:p`, a list; no Host (1.1 and 1.0) | `test_host_header_tricks` | 400, no token in the body |
| T14 | Keep-alive: request 1 with the token, request 2 on the same connection without | `test_token_is_per_request_not_per_connection` | 201 then 403; the second comment not stored |
| T15 | Chunked body without the token | `test_chunked_without_token` | 403 |
| T16 | Plugin write routes with the hello plugin enabled (POST/PUT at depth 0, 1, 6) and `PUT /api/plugins/hello` | `test_plugin_routes_need_the_token` | refused |
| T17 | Refusal echoes the sent token? | `test_refusal_does_not_echo` | no |
| T18 | Token length/alphabet; two servers; restart (stale token); server B's token on A | `TokenShape.test_length_alphabet_and_uniqueness` | 43 url-safe chars (`secrets.token_urlsafe(32)`, 256 bits); different per server and per restart; stale and other-server tokens refused (`wrong`); stable within a process |
| T19 | In-process `BoardServer` x2; token in `os.environ`? | `test_in_process_servers_differ` | different; not in the environment |
| T20 | Constant-time compare | `test_compare_is_constant_time` (source) | `secrets.compare_digest`, no `==` |
| T21 | Token in any GET route's body or headers (all 39 GET routes of the route table, filled), 404s, traversal, `?callback=`, `/api`, write errors (no token, bad JSON, unknown route, 405) | `TokenLeaks.test_every_get_route_and_error` | not found |
| T22 | JSONP | `test_jsonp_not_supported` | `application/json`, body is JSON |
| T23 | Every static file under pmtool/static (except index.html) | `test_static_files_hold_no_token` | not found |
| T24 | Page routes `/`, `/index.html`, `/squads`, `/settings`, `/settings/models`, `/triage`, `/squad/x`, `/hello` (plugin page): token count, CSP, nosniff, no-store, ACAO | `test_pages_hold_it_once_with_safe_headers` | once in the `<meta>`; `frame-ancestors 'none'` (no `X-Frame-Options`: only very old browsers ignore CSP), nosniff, no-store, no ACAO |
| T25 | Server access log (after writes with and without it), DB bytes (WAL included), every file under PM_HOME and HOME, `pm log --json` | `test_not_logged_stored_or_in_events` | not found |
| T26 | `pm serve --ensure --port 0 --json` (twice: start, reuse), `--status` (text and JSON), serve.json, serve.log | `ServeCli.test_ensure_status_stop` | not found |
| T27 | GET/HEAD of every GET route with a query full of write-looking params (`q=<key>&body=x&title=x&status=done&read=1`) | `GetRoutesDoNotWrite.test_every_get_route` | no table changed (inbox read marks allowed) |
| T28 | A local non-page client fetches `/` and reads the token | by design, README > Security | works, as documented ("not a barrier against a local program that sets out to get around it"); comment to the PM on qa-s12-security |
| T29 | A token-carrying write by an agent: masked, or marked as the user's? | `BoardApiWithToken.test_text_as_typed_events_masked` | stored as typed, as the user's (documented); event data masked |
| T30 | Identifiers through the board API with the token (task labels and slug, task edit labels, batch `labels_add`, view name/definition, view rename, model id, project base) | `BoardApiWithToken.test_identifiers_refused` | refused (4xx), value not echoed, nothing stored |

Not attacked: browsers' own behaviour (preflight, Origin on form posts) is
inferred from the server's answers, not driven in Chrome; the board-core
worker covers the page's token refresh after a restart.

## Attacks on the masking rules (in-process)

`TextMasking` runs `pmtool.text_mask.mask_text` (task text, at write),
`TranscriptMasking` runs `pmtool.transcript_mask.mask` (transcripts, on read)
on each case of `s12_security_lib.text_cases()`. A probe (a run of the secret
part) found in the output, or in the output as a reader sees it (format
characters, combining marks, variation selectors and blank fillers removed,
NFKC), is a leak. "keep" cases must come back unchanged (task text only).

| Group | Cases | Task text | Transcripts |
| --- | --- | --- | --- |
| Password assignments | `=`, `: `, export, TOML, YAML quoted, JSON, CRLF, `set`, `X-Secret:`, python kwarg, dict, `" :  "`, upper, camelCase, `;` | masked | masked |
| | `=>` (quoted / bare), `:=`, XML `<password>`, `--password VALUE` | **leak** (P1 bug) | **leak** |
| | backticks, 5+ spaces after `:`, `--password=VALUE` | **leak** (P1 bug) | masked |
| | YAML value on the next line / block scalar, `-pVALUE` | leak (limit, noted) | leak |
| Key names | PWD, passwd, secret_key, client_secret, api_key, api-key, API-KEY, apiKey, auth_token, access-token, credential, MYSQL_ROOT_PASSWORD, webhook-secret | masked | masked |
| | DB_PASS, passphrase | **leak** (P1 bug) | **leak** |
| | private-key, signing_key, encryption_key, master_key | **leak** (P1 bug) | masked |
| | auth, pin, session_cookie | leak (limit: too generic) | leak |
| Invisible characters (in an sk-ant key) | U+200B/C/D, U+2060, U+FEFF, U+00AD, U+200E, U+202E, U+180E, U+E0020, one every 8 | masked | masked |
| | U+034F (one, and every 6th), U+FE0F, U+FE00, U+3164, U+FFA0, U+0301 | **leak** (P2 bug) | **leak** |
| | NBSP, U+202F, U+3000, U+2800 | second half kept (limit: a visible blank splits the key) | same |
| Encodings / look-alikes | full-width (NFKC), every char `%XX`, `%2D` in a `?token=` URL, JSON `​`, backslash-newline | masked | masked |
| | `&#45;` inside the key, `GHP_` upper prefix | kept (limit: accepted in Sprint 11 / not a valid token) | kept |
| | key wrapped over two lines (LF, CRLF) | second half kept (limit) | same |
| URL credentials | `%2F` in the password, upper-case scheme, `#access_token=`, `;token=`, `X-Amz-Signature=` | masked | masked |
| | `/` in the password; `@` in the password | **leak / partial** (P2 bug) | same |
| | `user:pass@host` with no scheme | kept (limit) | kept |
| AWS | `aws-secret-access-key:` (dashes), `export AWS_SECRET_ACCESS_KEY=`, JSON `SecretAccessKey`, id and named secret 300+ chars apart | masked | masked |
| | 40 base64 chars alone, no name, no id | kept (documented limit) | kept |
| Provider formats | rk_live_, sk_test_, ghs_, gho_, sk-svcacct-, sk-ant-admin01- | masked | masked |
| | whsec_, gldt-, glrt- | **leak** (P2 bug) | **leak** |
| | glpat- with 19 chars | kept (limit: real tokens have 20) | kept |
| PEM | two body lines CRLF, indented 4, a whole PEM as one `\n`-escaped JSON string, lower-case BEGIN, double space in marker | masked | masked |
| | one body line alone; two lines in a quoted `"...\n" +` literal | kept (limit) | kept |
| Over-masking (keep) | 40-char SHA, UUID, prose with "password", `token_count=1234567`, `max_tokens: 200000`, `password_changed: 2026-11-27`, `secretName: web-tls-cert-2026`, `PASSWORD=${DB_PASS}`, paths, module paths, `PM_DB=/tmp/x`, `getpassword(prompt)`, `tokenizer==0.15.2`, 76-col base64 image, long slug, CSS hex, `MinLength12Chars`, test names, a sha256 in prose | kept | (not run: transcripts over-mask by design) |
| | `token_expires_at: <ISO time>`, `fix token-refresh: <12-char SHA>`, `secret_id: <UUID>` | **masked for good** (P2 bug) | |

## Attacks on the identifier refusal (CLI, agent, and board API)

`Identifiers` (an agent's `pm`, PM_AGENT set, no TTY): refused = non-zero
exit, the value not echoed by the secret check's message, no probe in any
table or the DB file.

| Path | Outcome |
| --- | --- |
| `task update --branch pm/<ghp_>` after creation; `task move --branch pm/<github_pat_>`; branch with U+2060 inside | refused |
| branch with U+034F inside | **accepted, stored** (qa-bug-invisible-marks-split-key) |
| `task update --add-label`, `--labels ok,<akia lower>`, `task add --label`, slug = lowercased AKIA id | refused |
| `task update --sprint "Sprint <sk-proj>"`, `task add --sprint ...` | refused ("no sprint ..." error, which repeats the caller's own input on stderr; nothing stored: noted, not a bug) |
| `sprint add` full-width key | refused |
| `sprint add` key with U+034F | **accepted** (qa-bug-invisible-marks-split-key) |
| `squad update --scope keys/<AKIA>/**` | refused |
| `squad update --lead-session <sk-ant>` | **stored** (qa-bug-squad-lead-session-unchecked) |
| `model update --model-id`, `--base-url ...?key=`, `--option note=<key>`, `--option <AKIA>=1` | refused |
| `view add` with the key nested in a list / as a definition key | refused (unknown-key error repeats the input on stderr; nothing stored) |
| `project set --base pm/<ghp_>`; `-p <akia lower>` (new project) | refused |
| `project rename <old> <akia lower>` | **accepted, every row renamed** (qa-bug-project-rename-skips-secret-check) |
| `prefs set board.<ghp_>` (bad-key error repeats the input), `prefs set board.<akia lower>` | refused |
| pref value with U+FEFF inside a key | masked |
| `triage accept` deriving the slug from a title holding a lowercased AKIA id | no slug holds it |
| `milestone add "M <sk-proj>"` (TEXT) | masked |
| `milestone add --target <ghp_>` | refused (date check) |
| template file description with U+2060 inside a key, PEM body | masked on read (`template show/list --json`) |
| `model update --option <AKIA>=1` event data key | masked / refused |
| Ordinary identifiers: `rotate-aws-secret-access-key-2026`, label `secret-scanning`, `Sprint 12 (token: refresh)`, model id `Qwen/Qwen2.5-Coder-32B-Instruct-GPTQ-Int4`, base URL `?api-version=2024-10-21`, branch `pm/fix-password-reset-Q4x2026abc` | accepted |
| Sprint name `Sprint token: 2026-11-27T10:00Z` | **refused** (over-refusal, qa-bug-overmask-values-after-secret-names) |
| A key split over two writes (`--notes` with 14 chars, then `--append-notes` with the rest) | the stored notes hold the key wrapped over two lines (skipped: as key-split-newline; deliberate splits are out of reach per docs/storage.md) |

`StoredThroughCli` repeats one case per text bug through an agent's
`pm task add --detail` and checks the DB rows, the DB file and
`pm task show --json` (expected failures for the bugs; controls `assign-eq`,
`invis-zwsp`, `aws-dash-name`, `pem-two-lines-crlf` pass).

## Bugs filed

| Slug | Priority | One line |
| --- | --- | --- |
| qa-bug-password-forms-not-masked | P1 | `--password=`, `--password X`, `DB_PASS=`, `<password>`, `=>`, `:=`, backticks, aligned spaces, passphrase/signing_key/encryption_key/master_key/private-key names get past the new assignment rule in agent task text (transcripts miss several too) |
| qa-bug-invisible-marks-split-key | P2 | U+034F, variation selectors, Hangul fillers and combining marks inside a key get past both maskers and the identifier refusal (branch, sprint name) |
| qa-bug-url-password-with-slash-or-at | P2 | A URL password holding an unencoded `/` (kept whole) or `@` (kept in part) |
| qa-bug-provider-formats-whsec-gldt | P2 | Stripe whsec_, GitLab gldt-/glrt- not recognised |
| qa-bug-overmask-values-after-secret-names | P2 | ISO timestamps, short SHAs and UUIDs after a token/secret name are masked for good; a sprint name with one is refused |
| qa-bug-project-rename-skips-secret-check | P2 | `pm project rename` accepts a lowercased AWS key id as the new name |
| qa-bug-squad-lead-session-unchecked | P2 | `squads.lead_session` (classified OPAQUE) stores any string from `pm squad update --lead-session` |

None breaks a delivered done definition (each sub-task's own steps pass), so
none is P0. No bug against the write token.

## Not bugs (skipped tests, with the reason in the test)

Visible blanks splitting a key; the HTML-escaped and upper-case-prefix
variants; a key wrapped over two lines or two writes; 40 base64 chars with no
context; one PEM line alone or PEM lines inside a string literal; glpat- with
19 characters; bare `auth=`, `pin=`, cookie names; YAML values on the next
line; `-pVALUE`; `user:pass@host` without a scheme. Validation errors that
repeat the caller's own (refused) input on stderr (unknown sprint, bad pref
key, unknown view key): nothing is stored; the secret check's own message
never repeats it (checked).

## Final run

On main 2f4b40a (worktree = squad/qa + main):

    test_security_s12.py rc=0 OK ran=313 skipped=39 expected_failures=59 (18 s)
    test_security_s11.py rc=0 OK ran=150 skipped=0 expected_failures=0 (396 s)
    pm test <worktree>: compile, changelog, logo, tests, smoke ok (PASS)
