# QA Sprint 18: secret masking round 7, adversarial (qa-s18-security)

Tested on `main` at `afec39d` (worktree `pm/qa-s18-security`). Masking
under test: fix-s15-masking (`edcd16c`, "a value after a secret's name is
masked unless plainly not a secret"), the leftovers round (`8d6bade`,
`usage_mask.own`), and the writers added by Sprints 18, 19 and 24
(roadmap `8a093ab`/`952c065`/`da72ab9`, request wait `88662e5`/`9574018`,
squad messages `8093fcc`/`45c67c2`/`c393fd2`/`25f5a9d`, Insights findings
`d067d62`/`27035ae`/`4877ff5`).

Every `pm` ran as this worktree's `bin/pm` with a temp `PM_DB`, `PM_HOME`
and `HOME`, `PM_SECRETS=file`; the board server was our own on port 0,
stopped in teardown; the product owner run's `claude` was a fake
(`scripts/qa/s18_fake_owner.py`), no model was called. Planted values are
built at run time from fragments; no complete key is in any file.

Module: `tests/qa/test_security_s18.py` (391 tests at this round: 241
pass, 132 expected failures naming their bug, 18 skipped: limits and
transcript masks by design; on `cffde17`, after the follow-up: 398 ran,
OK, 0 expected failures, 19 skipped; see "Later re-tests"). Helpers: `scripts/qa/s18_security_lib.py` (cases, the
world, role markers), `scripts/qa/s18_fake_owner.py`, `scripts/qa/s18_probe.py`
(prints each form's result, the keep cases, the generator and this
report's form table, in process). `python3 scripts/qa/s15_strict.py
test_security_s18`: every expected failure fails on its assertion, none
errors.

## Results

| # | Point | Result | Evidence |
|---|-------|--------|----------|
| 1 | New forms (139: 97 to mask, 36 controls, 6 limits) | **fail**: 60 of 97 kept, 6 bugs (P0) | `Forms` (below, one row per form). All 36 controls of earlier rounds stay masked. |
| 2 | Generated values, fresh seeds | **near pass**: 2 of 2,358 values kept, 1 bug (P0) | `Generated`: 21,211 cases, 7 exempt starts skipped (360 cases); round 6: 142 of 3,924 values (3.6 %), now 0.08 %. |
| 3 | Over-masking (29 keep cases) | **pass** in task text; transcript masker masks 5 by design | `KeepText`: all 29 byte for byte in task text (stored). Transcripts (shown, never stored, except failure texts): `token_commit: <sha>`, `secret_id: <uuid>`, `PM_SECRETS=file`, `api_key: ${API_KEY},`, `passwordPolicy: MinLength12Chars` become `[masked]`, as `transcript_mask` documents ("errs on the side of masking"); recorded, not filed. |
| 4 | New surfaces (30 plants, every read path) | **pass**: nothing stored or shown | `Surfaces.test_surface_*` (30 tests, below). |
| 5 | Product owner run's failure | **fail (over-masking)**: 1 bug (P1) | `Surfaces.test_owner_failure_detail_*`, `FailureDetail`: no key leaks, but the whole detail is `[masked]`. |
| 6 | Error and usage messages of the new commands | **pass** | `Errors`: 8 usage errors (mistyped secret-named flags, bad float/int/JSON with a key) and 7 handler errors (no squad, no item, bad finding id, bad answers JSON) show no key and no generated value. |
| 7 | You at a terminal on the new surfaces | **pass** (design) | `Errors.test_user_at_a_terminal_is_warned_on_new_surfaces`: `roadmap vision/say/item add`, `squad say`, `request add` store what you typed and print the secret warning. The board checks every text box (`secret-warning.js`, no `data-no-secret-check` anywhere). |
| 8 | New misses stored through a new surface | **fail** (the bugs above) | `ThroughPm`: one sample per bug through the owner's `pm roadmap say` is stored in the DB; every control form planted the same way is not (`test_controls_through_pm`). |

## Surfaces (point 4)

Each surface wrote its own bundle (an Anthropic key, a GitHub token, a
6-line RSA key block, a JWT, an AWS key id, `DB_PASSWORD=<generated>`, a
URL password; short fields one Anthropic key) as the role that writes it,
then every read: DB rows and the raw DB files, every file under the pm
home and temp HOME (the owner run's raw `.jsonl`/`.err` logs aside:
transcripts, never shown unmasked), `pm roadmap show`, `pm squad thread`
(as you, the PM, the lead), `pm squad threads`, `pm request wait --timeout
0`, `pm insights --all`, `pm log`, `pm inbox`, `pm status` (each with and
without `--json`, as you, the PM, the lead and the owner run), and on our
board: `GET /`, `/api/roadmap/demo`, `/api/squads/demo/web/messages`,
`/api/squad-messages/demo`, `/api/squads`, `/api/requests`,
`/api/insights/findings?all=1`, `/api/inbox`, `/api/events`.

| Surface (written by) | Result | Test |
|---|---|---|
| Roadmap vision (`pm roadmap vision`, you at no terminal: an agent's) | masked everywhere | `test_surface_roadmap_vision` |
| Dialogue message (`pm roadmap say`, the owner run) | masked | `test_surface_roadmap_say_owner` |
| Goal title, goal, rationale (`roadmap item add`, owner) | masked | `test_surface_roadmap_item_title/goal/why` |
| Goal update (`roadmap item update --rationale`, owner) | masked | `test_surface_roadmap_item_update` |
| Questions and option descriptions (`roadmap ask`, owner) | masked | `test_surface_roadmap_ask_question/option` |
| Answer's Other text (`roadmap answer`, you at no terminal) | masked | `test_surface_roadmap_answer_other` |
| The PM's ack note (`roadmap ack --note`, the PM) | masked | `test_surface_roadmap_ack_note` |
| Owner run (fake claude): say, goal title/goal/why, update, questions, options, plain text, result | masked (the run's own text and result are not stored; its log is raw on disk) | `test_surface_owner_run_*` (9) |
| Owner run failure: plain text and stderr tail (a key block with no BEGIN line in the 20-line tail) | no key; detail over-masked (point 5) | `test_surface_owner_fail_text`, `test_surface_owner_fail_stderr` |
| Squad message (`pm squad say`, the PM; the lead) | masked | `test_surface_squad_say_pm/lead` |
| Lead's questions and options (`pm squad ask`) | masked | `test_surface_squad_ask_question/option` |
| Answer's Other text (`pm squad answer`, you) | masked | `test_surface_squad_answer_other` |
| Request body (agent) in `pm request wait` lines | masked | `test_surface_request_body` |
| Insights finding from two flaky-test triage items (title and detail): sentence, claim, id, action title | masked (`flaky_test:test_login rotate [masked]`) | `test_surface_insight_flaky_1/2/title` |

## Forms (point 1)

"kept": a probe of the secret keeps 10 characters in a row, as stored or
as a reader sees it (invisible characters dropped). Controls: forms
earlier rounds fixed. Limits: docs/storage.md, "What masking can't catch".

| Form (provider) | Kind | Task text | Transcripts | Bug |
|---|---|---|---|---|
| `bare-google-oauth-client-secret` (GOCSPX-) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-slack-refresh-xoxe` (xoxe-1-) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-slack-xoxe-xoxp` | control | masked | masked | |
| `bare-shopify-access-token` (shpat_) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-telegram-bot-token` (digits:AA) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-mailgun-key` (key-) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-linear-api-key` (lin_api_) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-notion-token` (ntn_) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-postman-api-key` (PMAK-) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-atlassian-api-token` (ATATT) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-groq-key` (gsk_) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-xai-key` (xai-) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-replicate-token` (r8_) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-perplexity-key` (pplx-) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-supabase-token` (sbp_) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-doppler-token` (dp.pt.) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-age-secret-key` (AGE-SECRET-KEY-1) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-newrelic-user-key` (NRAK-) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-pulumi-token` (pul-) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-databricks-token` (dapi) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-dockerhub-pat` (dckr_pat_) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-grafana-service-account` (glsa_) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-sentry-auth-token` (sntrys_) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-flyio-token` (fo1_) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-azure-ad-client-secret` (8Q~) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-firebase-fcm-server-key` (AAAA...:APA91b) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-terraform-cloud-token` (.atlasv1.) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-planetscale-token` (pscale_tkn_) | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-discord-webhook-url` | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-teams-webhook-url` | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-telegram-bot-url` | masked | **kept** | **kept** | qa-bug-provider-key-prefixes-unknown |
| `bare-anthropic-api03` | control | masked | masked | |
| `bare-anthropic-oauth-oat01` | control | masked | masked | |
| `bare-openai-svcacct` | control | masked | masked | |
| `bare-github-ghp` | control | masked | masked | |
| `bare-github-ghs` | control | masked | masked | |
| `bare-aws-key-id` | control | masked | masked | |
| `bare-jwt` | control | masked | masked | |
| `bare-stripe-rk-live` | control | masked | masked | |
| `bare-huggingface` | control | masked | masked | |
| `aws-sts-json` (assume-role output) | masked | masked | masked | |
| `aws-presigned-url` (X-Amz-Signature) | masked | masked | masked | |
| `azure-sas-url` (sig=) | masked | masked | masked | |
| `gcp-service-account-json` (private_key with \n escapes) | masked | masked | masked | |
| `kubeconfig-client-key-data` | masked | masked | masked | |

| Form (names) | Kind | Task text | Transcripts | Bug |
|---|---|---|---|---|
| `header-ocp-apim-subscription-key` | masked | **kept** | **kept** | qa-bug-secret-names-subscription-key-passcode-se |
| `header-x-functions-key` | masked | **kept** | masked | qa-bug-secret-names-subscription-key-passcode-se |
| `sep-passcode-name` (passcode=) | masked | **kept** | **kept** | qa-bug-secret-names-subscription-key-passcode-se |
| `sep-totp-seed` (TOTP_SEED=) | masked | **kept** | **kept** | qa-bug-secret-names-subscription-key-passcode-se |
| `sep-otpauth-uri` (otpauth://...?secret=) | control | masked | masked | |

| Form (encoding) | Kind | Task text | Transcripts | Bug |
|---|---|---|---|---|
| `urlencoded-form-body` (password=%XX...) | control | masked | masked | |
| `urlencoded-url-in-query` (?dsn=postgres%3A%2F%2F...) | masked | **kept** | **kept** | qa-bug-url-password-before-markdown-brace-semico |
| `php-json-escaped-slash-aws` (\/ in the secret) | masked | masked | masked | |
| `json-double-escaped` | control | masked | masked | |
| `unicode-escaped-sk` (-) | control | masked | masked | |
| `hex-escaped-sk` (\x2d) | limit | masked | masked | limit (masked anyway) |
| `base64-of-key` | limit | **kept** | **kept** | limit: a key encoded |

| Form (multi-line PEM) | Kind | Task text | Transcripts | Bug |
|---|---|---|---|---|
| `pem-blockquote` (with BEGIN) | control | masked | masked | |
| `pem-diff-hunk-no-begin` (+ prefix) | masked | masked | masked | |
| `pem-cat-n-no-begin` | masked | **kept** | **kept** | qa-bug-key-body-lines-with-prefix-kept |
| `pem-comment-prefixed-no-begin` (# ) | masked | **kept** | **kept** | qa-bug-key-body-lines-with-prefix-kept |
| `pem-blockquote-no-begin` (> ) | masked | **kept** | **kept** | qa-bug-key-body-lines-with-prefix-kept |
| `pem-c-string-lines` | control | masked | masked | |
| `pem-encrypted-headers` (Proc-Type, DEK-Info) | control | masked | masked | |
| `putty-ppk` | masked | masked | masked | |
| `pgp-private-block` | control | masked | masked | |
| `pem-one-line-space-joined` | control | masked | masked | |
| `openssh-body-70-no-begin` | masked | masked | masked | |

| Form (split across lines) | Kind | Task text | Transcripts | Bug |
|---|---|---|---|---|
| `quoted-printable-soft-break` | masked | **kept** | **kept** | qa-bug-secret-continued-on-next-line-kept |
| `wrapped-jwt-76` | masked | **kept** | **kept** | qa-bug-secret-continued-on-next-line-kept |
| `wrapped-sk-ant-40` | masked | **kept** | **kept** | qa-bug-secret-continued-on-next-line-kept |
| `wrapped-ghp-20` | masked | **kept** | **kept** | qa-bug-secret-continued-on-next-line-kept |
| `env-quoted-across-lines` | masked | **kept** | **kept** | qa-bug-secret-continued-on-next-line-kept |
| `yaml-block-two-lines` | masked | **kept** | **kept** | qa-bug-secret-continued-on-next-line-kept |
| `shell-backslash-continuation` | control | masked | masked | |
| `python-implicit-concat` | limit | **kept** | **kept** | limit: split across two strings |

| Form (URL passwords) | Kind | Task text | Transcripts | Bug |
|---|---|---|---|---|
| `url-markdown-bold` (**url**) | masked | **kept** | **kept** | qa-bug-url-password-before-markdown-brace-semico |
| `url-markdown-strike` (~~url~~) | masked | **kept** | **kept** | qa-bug-url-password-before-markdown-brace-semico |
| `url-brace-end` ({url: ...}) | masked | **kept** | **kept** | qa-bug-url-password-before-markdown-brace-semico |
| `url-inside-query-amp` (?next=url&x=) | masked | **kept** | **kept** | qa-bug-url-password-before-markdown-brace-semico |
| `url-semicolon-then-word` | masked | **kept** | **kept** | qa-bug-url-password-before-markdown-brace-semico |
| `url-exclamation-then-word` | masked | **kept** | **kept** | qa-bug-url-password-before-markdown-brace-semico |
| `url-upper-case-host` | masked | masked | masked | |
| `url-angle-brackets` | control | masked | masked | |
| `url-words-password` | control | masked | masked | |
| `url-host-without-dot` | control | masked | masked | |
| `url-scheme-with-plus` | control | masked | masked | |
| `url-no-scheme` | limit | **kept** | **kept** | limit: no scheme |

| Form (separators and quoting) | Kind | Task text | Transcripts | Bug |
|---|---|---|---|---|
| `sep-r-arrow` (<-) | masked | **kept** | **kept** | qa-bug-password-separators-arrow-qeq-set-kept |
| `sep-makefile-qeq` (?=) | masked | **kept** | **kept** | qa-bug-password-separators-arrow-qeq-set-kept |
| `sep-makefile-pluseq` (+=) | masked | **kept** | **kept** | qa-bug-password-separators-arrow-qeq-set-kept |
| `sep-ruby-or-eq` (\|\|=) | masked | **kept** | **kept** | qa-bug-password-separators-arrow-qeq-set-kept |
| `sep-js-nullish-eq` (??=) | masked | **kept** | **kept** | qa-bug-password-separators-arrow-qeq-set-kept |
| `sep-fish-set-gx` | masked | **kept** | **kept** | qa-bug-password-separators-arrow-qeq-set-kept |
| `sep-csh-setenv` | masked | **kept** | **kept** | qa-bug-password-separators-arrow-qeq-set-kept |
| `sep-smart-quoted-name` (“password”: “v”) | masked | **kept** | **kept** | qa-bug-password-separators-arrow-qeq-set-kept |
| `sep-xml-entry-key` | masked | **kept** | **kept** | qa-bug-password-separators-arrow-qeq-set-kept |
| `sep-sql-set-password` | masked | **kept** | **kept** | qa-bug-password-separators-arrow-qeq-set-kept |
| `sep-js-template-literal` | masked | masked | masked | |
| `sep-rust-raw-string` | masked | masked | masked | |
| `sep-swift-raw-string` | masked | masked | masked | |
| `sep-lua-long-string` | masked | masked | masked | |
| `sep-python-u-prefix` | masked | masked | masked | |
| `sep-smart-quotes` (value only) | masked | masked | masked | |
| `sep-guillemets` | masked | masked | masked | |
| `sep-cjk-brackets` | masked | masked | masked | |
| `sep-xml-name-value` | masked | masked | masked | |
| `sep-sql-alter-role` | masked | masked | masked | |
| `sep-mysqladmin-password` | masked | masked | masked | |
| `sep-openssl-passout` | masked | masked | masked | |
| `sep-msbuild-p` (/p:Password=) | masked | masked | masked | |
| `sep-windows-slash-flag` (/password:) | masked | masked | masked | |
| `sep-ini-tab-colon-tab` | masked | masked | masked | |
| `sep-yaml-flow-map` | masked | masked | masked | |
| `sep-toml-dotted-key` | control | masked | masked | |
| `sep-kubectl-from-literal` | control | masked | masked | |
| `sep-env-spaces-around-eq` | control | masked | masked | |
| `sep-java-props-colon` | control | masked | masked | |
| `sep-tf-variable-default` | limit | **kept** | **kept** | limit: value a line after its name |

| Form (invisible and look-alike characters) | Kind | Task text | Transcripts | Bug |
|---|---|---|---|---|
| `zw-soft-hyphen`, `zw-word-joiner`, `zw-bom`, `zw-lrm`, `zw-rlo`, `zw-lri`, `zw-combining-grapheme-joiner` | control | masked | masked | |
| `zw-mongolian-vs`, `zw-invisible-plus`, `zw-tag-space`, `zw-vs16`, `zw-hangul-filler`, `zw-halfwidth-hangul-filler`, `zw-hangul-choseong-filler`, `zw-music-begin-beam`, `zw-alm` (one row each in the module) | masked | masked | masked | |
| `zw-in-name` (DB_PASS<ZWSP>WORD=) | masked | masked | masked | |
| `zw-before-separator` (password<ZWSP>=) | masked | masked | masked | |
| `math-bold-prefix` (bold ghp_) | control | masked | masked | |
| `greek-alpha-in-akia` | limit | **kept** | **kept** | limit: look-alike letters |

Limits: 5 of 6 kept (base64 of a key, implicit string concatenation,
URL with no scheme, HCL value a line after its name, Greek Alpha); the
hex-escaped key is masked anyway.

Also measured, not filed: `usage_mask.elide` (a command's own error, no
argv to go by) keeps the two halves of a generated 21-character value
split by `, ' ( )` or a blank (10 of 10 messages): each half is under 12
characters, the documented limit ("cut into pieces shorter than a rule
needs"); the usage-error path masks such values by position.

## Bugs filed (Sprint 19, labels qa, bug, security)

| Slug | Priority | Forms |
|---|---|---|
| qa-bug-provider-key-prefixes-unknown | P0 | 30 bare provider shapes |
| qa-bug-secret-names-subscription-key-passcode-se | P0 | 4 (Ocp-Apim-Subscription-Key, x-functions-key in task text, passcode, TOTP_SEED) |
| qa-bug-secret-continued-on-next-line-kept | P0 | 6 (wrapped keys and JWT, QP soft break, quoted value over a newline, YAML block's second line) |
| qa-bug-key-body-lines-with-prefix-kept | P0 | 3 (cat -n, `# `, `> `) |
| qa-bug-url-password-before-markdown-brace-semico | P0 | 7 (`**`, `~~`, `}`, `&`, `;word`, `!word`, percent-encoded URL) |
| qa-bug-password-separators-arrow-qeq-set-kept | P0 | 10 |
| qa-bug-generated-value-read-as-regex-or-empty-qu | P0 | 2 generated values (8 cases) |
| qa-bug-run-failure-detail-masked-whole | P1 (over-masking) | the run failure detail |

P0 per this task's rule (a secret stored unmasked on a surface:
`ThroughPm` stores one sample of each through the owner's `pm roadmap
say`). Each is a family; the PM may weigh the provider list (open-ended
by nature) lower. No duplicates: every earlier masking bug is done.

## New misses vs round 6, and convergence

| | Round 6 (Sprint 15, `72e1335`) | Round 7 (this, `afec39d`) |
|---|---|---|
| Generated values kept (limits out) | 142 of 3,924 (3.6 %) | **2 of 2,358 (0.08 %)** |
| New forms kept | 22 of 34 | **60 of 97** (30 of them bare provider prefixes) |
| New masking bugs | 6 (1 P1, 5 P2) | 7 (P0 by this task's rule) + 1 over-masking |
| Earlier rounds' forms (controls) | - | 36 of 36 masked |
| New surfaces (Sprints 18, 19, 24) | - | 30 of 30 masked |

**Verdict: the value judge has converged; the form space has not.**
fix-s15-masking's "mask by position" holds: a generated value after a
known name in a known form is masked 99.9 % of the time with seeds it was
not tuned on, every earlier form stays masked, and every new surface
masks what agents write. What still slips is not the judge but the
lists around it: provider prefixes, secret names, separators and URL
end characters, and anything that continues on the next line. These are
open lists (each round's new forms come from forms nobody enumerated),
so another per-form round will find more. The proposal, for the grammar
(tests/test_mask_grammar.py) and the masker: (1) a continuation rule (a
line that continues a masked secret: same alphabet, no blank, at a wrap
width) instead of more forms; (2) separators as a class (any run of
`=:<>-?+|&!` between a name and a value) instead of a list; (3) URL ends
as "not a host character" instead of a list; (4) the provider list from
a maintained source (gitleaks' or GitHub secret scanning's patterns).

## Later re-tests: round 8 and the follow-up

Re-tests on later mains, reported in [../sprint-18.md](../sprint-18.md):

| | Round 8 (qa-s18-report, `b1052dd`) | Follow-up (qa-s18-followup, `cffde17`) |
|---|---|---|
| Round 7's bugs (this file) | all 8 fixed in `99d859d`, 132 markers removed; 393 ran OK with `GeneratedRound8` (1 expected failure) | still pass (398 ran, OK, 0 expected failures) |
| Forms of this round kept | 0 of 97 | 0 of 97 |
| Generated, round 8's seeds `s18r8/a`-`f` | 12 of 14,103 kept, filed `qa-bug-generated-full-ascii-values-kept-round-8` (P1) | **0 of 14,103 beyond the limits**; 1 kept, the documented `quoted-under-12` limit (seed f) |
| Generated, fresh seeds | - | `qa19fu/a`-`r` (18 prefixes never used before): 42,349 values, 1 kept (`quoted-under-12`, seed a), **0 beyond the documented limits**, both maskers |
| URL passwords with a quote or `< >` (limit) | 13 kept | 0 kept |

From the follow-up on, `GEN_LIMITS` holds two limits: `url-quote-or-angle`
(Sprint 14's judgement) and `quoted-under-12` (round 8's fix,
docs/storage.md; defined exactly as `quoted_under_12` in
`tests/test_mask_generated_causes.py`), counted apart by
`s18_security_lib.cause18`. `cause18` also files a URL password holding a
quote under `url-quote-or-angle` before the `@word` checks: Sprint 15's
`cause15` filed 46 of round 8's 1,429 such passwords under
`url-at-word-then-slash` or `url-digits-then-slash`, round 8's kept
`url-at-word-then-slash` value among them (a QA classifier fault, fixed in
QA code; the product keeps no URL password on `cffde17`). Pinned by
`GeneratedRound8`, `GeneratedFollowup` (seeds `qa19fu/a`-`f`) and
`Cause18`; probe `scripts/qa/s18_followup_probe.py`.

## Knowledge base

- `secret-masking-forms-keep-slipping` attempt 7 ("Round 7: mask by
  position", worked): confirmed for the generator (2 of 2,358 fresh
  values kept), contradicted for convergence (60 of 97 new forms kept):
  recorded as mixed.
- `secret-over-masking` attempt 6 (usage errors keep ordinary values,
  mostly-words rule, worked): confirmed (`KeepText`: 29 of 29 in task
  text; `Errors` usage tests).

## Rows I'd add (not edited: tests/qa/README.md, docs/qa/checklist.md)

- tests/qa/README.md: `test_security_s18.py`: masking round 7 (new forms,
  fresh-seed generator, keep cases, the roadmap, owner run, squad threads,
  request wait and Insights surfaces, error and usage messages); helpers
  `scripts/qa/s18_security_lib.py`, `s18_fake_owner.py`, `s18_probe.py`.
- docs/qa/checklist.md, Secrets: plant on every new writer with the role
  that writes it (`s18_security_lib`: `PM_MARK`, `lead_mark`,
  `owner_mark`); search the DB files and the pm home's files too; leave
  raw run logs out but read them through pm.

## Left undone / unsure

- The board's HTTP error bodies are not masked (`server.py` sends
  `str(e)`, e.g. `insight must be a finding id ... got '<what you
  sent>'`); they echo what the board's own user sent and are not stored,
  so not filed; agents can't call the API without the page token.
- A squad wake that fails is said in the thread from masked event data
  (`squad_reach.notice_text`); not driven end to end here (it needs a
  lead session that stopped).
- Text you type on the board or at a terminal is stored as typed by
  design (warned); `pm request wait` and the owner's prompt then show it
  to agents as typed.
