# The masking contract

What pm's secret masker promises, what it does not, and how that changes.
It is written for three readers: a user deciding whether to trust pm with
agent text, a QA lead deciding whether a kept secret is a bug, and a
worker asked to change the masker.

Its executable form is `tests/test_masking_contract.py`: one test class
per promise and per limit below (the class names are in the tables). Each
run picks a fresh seed and prints it on failure.
`PM_MASK_CONTRACT_SEED=N python3 scripts/run_tests.py test_masking_contract`
replays a seed. `python3 -m tests.test_masking_contract --rates` prints
every measured rate for one seed.

Everything here describes the code as of this document's commit
(`pmtool/mask_rules.py`, `text_mask.py`, `transcript_mask.py`,
`usage_mask.py`). Where it was unclear, it says so.

**Why it exists.** For nine rounds, QA found a kept secret, a P0 was
filed, and the masker was extended to catch that form. Then the next
round found another one. The forms are an open combinatorial space, and
every widening also masked ordinary text, which can't be undone: a
masked value is lost. Two Insights analyses and the tech-stack spike
(`docs/spikes/tech-stack.md`) reached the same conclusion: what the masker
lacked was a written promise, not more code. Since then, a sample is
judged against this file. Inside a promise, it is a bug. Outside, it is a
proposal to change the contract, weighed against what over-masking would
cost.

## 1. What passes through it

The masker is a **net, not a vault**. It catches what an agent pastes by
accident (a `.env` it read, a key in a log). It is not a barrier against
an agent hiding a secret on purpose.

**Masked when written** (what is stored can't be recovered):

| Text | Rule |
| --- | --- |
| Every free-text field an agent writes through `pm`: task titles, details and notes; comments; sprint updates; triage items and reasons; requests and their messages; roadmap vision, dialogue and goals; run notes and verdicts; sprint, squad and milestone goals; knowledge base entries, attempts and outcomes; project goal, conventions and test command; Insights text; squad messages | `text_mask.WRITERS` lists every writing function and how it masks; `tests/test_text_mask.py` fails for one not listed |
| Every event's data, dict keys included, **whoever writes it** (also the user) | `db._log` |
| Every preference value, whoever writes it | `prefs.set_pref` |
| A spike's knowledge base page (`pm kb spike`) | `kb_spike` |

`pm` counts as an agent unless a person runs it at a terminal: stdin a
TTY, no agent marker (`PM_AGENT`, `CLAUDECODE`, `ANTIGRAVITY_AGENT`,
`CODEX_THREAD_ID`), and no `--author pm|worker|assistant|qa`
(`text_mask.cli_writer`).

**Refused, not masked:** identifiers (slugs, labels, branch names,
sprint, squad, view, model and project names, squad scopes, view
definitions, model fields, pref keys, session ids). An identifier holding
a secret is refused for every writer, with a message that doesn't repeat
it (`text_mask.check_identifier`). `pmtool/secret_columns.py` classifies
every column.

**Masked when read** (the source can't be rewritten): commit subjects pm
shows from git (git links, `pm review`), the branch names `pm orient`
lists, task template files. Also masked when shown: transcripts (the
board's transcript view, `pm run transcript`, the compacted archive copy
`pm` writes under `<db dir>/transcripts/`), `pm worker logs`,
`pm squad logs`, a failed run's detail, usage errors and every
`pm: error:` line, including the `--json` `error` (`usage_mask`).

**Not masked. This is where a wrong assumption hurts:**

- **What the user types on the board** is stored as typed. The board
  warns first, under the text box (`POST /api/secret-check`). The same
  goes for `pm` run by a person at a terminal (a warning on stderr).
- **`pm`'s output, `--json` or text**, shows what is stored. Nothing
  masks it again, so user-typed text comes back as typed. The exceptions
  are the read-time paths above.
- **Files in the repository** (code, docs, a branch's diff and its file
  names) and **git history** (commit bodies, every commit's content). pm
  masks only the subjects it shows.
- **The files agents and hosts write themselves**: Claude Code's
  `~/.claude/projects/.../*.jsonl`, Antigravity's and Codex's logs, a
  worker's or squad lead's raw stream-json log. pm masks them when it
  reads them. The originals keep whatever the agent printed.
- **Model keys kept in the macOS Keychain** are not known to the masker.
  It knows the keys it can read without a prompt (an environment variable,
  the file secret store) and masks any 16-character run of them in task
  text (`text_mask.KEY_RUN = 16`) or 8 in transcripts. A Keychain key is
  caught only by the patterns below.
- Anything that never passes through `pm`: the agent's own terminal, its
  tool output, what it sends to its model provider.

## 2. The promises

A promise is a rule you can check against a sample. A kept secret inside
one is a bug: **P0 when it was stored** (task text, events: it can't be
taken back), **P1 when it was only shown** (a transcript or log read;
the original file holds it anyway). "Kept" means QA's measure: 8
characters of the secret in a row are still in the output (all of it if
it is shorter).

| # | Promise (both maskers unless noted) | Test class |
| --- | --- | --- |
| P1 | **By position after a secret's name.** A value of **12 characters or more** (a literal `12` in `mask_rules.secret_value`) after a secret's name, in any listed form, is masked, unless it is plainly something else (`mask_rules.plain`, below). Judged on its first `VALUE_JUDGED = 256` characters, masked whole. | `PromiseAfterName` |
| P2 | **Provider key shapes.** Every listed prefix and shape (Appendix B) is masked wherever it stands, also joined to a word by `_`, `-`, `.` or punctuation (`OLD_ghp_...`, `ghp_..._old`). | `PromiseProviderKeys` |
| P3 | **New prefixes, by the judge.** A key with a prefix no rule lists is masked when its run, as written (prefix and joined words included), meets the standing judge (P5). No prefix is added for a new provider. | `PromiseUnlistedPrefix` |
| P4 | **Private keys.** A `-----BEGIN ... PRIVATE KEY-----` block (any type, OpenSSH, PGP `PRIVATE KEY BLOCK`) up to its END line, or to the end of the text when it has none; key material that ends at an END line; 3 or more lines of 40-70 base64 characters (two of them 60+) with upper and lower case, digits and `+` or `/`, also behind a short prefix (`cat -n`, `# `, `> `, `+`, a quote); two lone body lines of 64 or 70. A certificate's or public key's body is not a private key. | `PromisePrivateKeys` |
| P5 | **Random-looking runs standing alone** (`mask_rules.standing`). Every run of key characters (letters, digits, `- _ + / . ~`, `=` padding) of 16+ that the judge (`mask_rules.generated`) reads as generated is masked wherever it stands: after any header, separator or name, in brackets or quotes, in a URL path, on a line of its own. The judge's conditions, all of them: the run with `. _ - ~ /` stripped from its ends (and a trailing file extension) is **16+** characters; not all hex (`0-9 a-f _ -`); **8+ letters**; at least **two of** lower case, upper case, digits; **8+ different** characters; not standard base64 holding `+` or `/`; at least **`STANDING_NOISE = 8`** letters outside word-like parts **and** at least **`STANDING_SHARE = 0.5`** of its letters (waived for one case broken by digits in 4+ places with no `_ . + ~`, as base32 ids are written); not a placeholder, an alphabet or counting run, a path, a dotted or `UPPER_CASE` name, lower-case words joined by `-`/`_`, an ISO date, or base64 of text. A run holding `/` is judged by its pieces between `/` and `.`. One without `/` is judged whole first, then by its `.` pieces. | `PromiseStanding` |
| P6 | **URL passwords.** The password in `scheme://user:password@host`: 3+ characters, not a placeholder or a number. It may hold anything but a blank, a quote, `<`, `>` or a backquote (`/ # ? ] ( ) \| & ; , =` included). The user may be empty or an e-mail, the host a name, a bracketed IPv6 address or `name_with_underscores`, with a port. The host must be followed by what ends an authority: a path, query or fragment, a blank, a quote or bracket, `\|`, the end, or prose punctuation or Markdown emphasis (one to three `*`, one or two `~`: `**url**`, `~~url~~`) before a blank or the end. A password holding `@` is read to the last `@` before a dotted host with a port. Only the password is masked. | `PromiseUrlPasswords` |
| P7 | **Hex, UUIDs and base64 by context.** A hex string of 16+ characters (letters and digits) or a UUID after a secret's name that doesn't describe it (no META word after the secret word: `token: <hex>`, `api_key: <uuid>`); 32+ hex after a header or name whose last word holds a key (`Ocp-Apim-Subscription-Key:`, `x-functions-key:`, `X-Shopify-Access-Token:`), unless a word of it says lookup or hash (`cache_key`); 32+ hex joined to a word of 1-24 characters that names no hash (`shpat_`, `key-`, `dapi`); a URL path segment of 32+ hex on a host that is not a code host, after no commit or object segment. Base64: see P4 and the limits. | `PromiseHexUuidByContext` |
| P8 | **Multi-line and wrapped.** A masked secret that reaches the end of a line **40+** wide continues on the next lines that are one run of 4+ key characters, no wider, not plainly something else (`mask_rules.continued`). A run alone on its line, followed by a line of one run, is judged joined. A YAML block scalar's first line (`password: \|`). A double-quoted value across a line break. | `PromiseMultiLine` |
| P9 | **Invisible characters and escapes.** Every rule also reads the text with format and default-ignorable characters, control characters (other than tab and line breaks) and combining marks on key characters removed, NFKC folding (full-width letters), `\uXXXX`, `\xXX` and `%XX` escapes of key characters and quotes decoded, and HTML entities of quotes read as quotes. The span is masked whole in the original text. | `PromiseInvisible` |
| P10 | **What a masked span looks like.** The secret becomes `[masked]`, once per span. The name, separator, quotes, the URL's user and host stay (`DB_PASSWORD="[masked]"`, `postgres://app:[masked]@db/app`). Masking masked text changes nothing. A dict key that is masked and clashes with another becomes `[masked]2`. | `PromiseMaskedSpan` |

**The forms of P1** are listed in Appendix C.

**Which names** (the rule, not a list to memorise; the words are in
Appendix A): a name holds a secret when one of its words is a secret
word. That word can be `password` (and `passwd`, `pwd`, `passphrase`;
`pass` and `pw` only as words of their own: `DB_PASS`, not `bypass` or
`myPass`), `secret`, `token`, `credential(s)`, a word plus `key` for a
key that is kept (`api_key`, `signing_key`...), or `auth` or `salt` as a
word of its own. Up to 8 words of up to 40 characters may come before
it, and up to 5 after, joined by `_`, `.`, `-` or camelCase, with a
number after it allowed. The words after it decide whether the name
*describes* the secret instead (`META_WORDS`: `secret_id`,
`token_expires_at`, `password_hash`, `passwordPolicy`). After a
describing name, a hex string, a UUID or words run together
(`MinLength12Chars`) is kept. A bare `auth` takes only base64 values.

**Plainly something else** (`mask_rules.plain`, the one list of what a
value after a name may be and stay): a placeholder (`changeme`,
`<yours>`, `${X}`, `***`), a path, a URL, an ISO date or time, a number,
hex under 16 (a short SHA), a dotted or `UPPER_CASE` name, a lower-case
slug, an e-mail address, words and numbers with the punctuation between
words, or letters of one case and symbols that are mostly words (code, a
regex). Also code that reads the secret (`getpass()`, `os.environ["X"]`:
`mask_rules.code_name`) and a regex (`whsec_[A-Za-z0-9]{24,}`).

## 3. The documented limits

Measured by the test's own generators on three fresh seeds (1234, 5678,
9012), stored text. The band is what the test accepts. A rate outside it
fails both ways: a limit that silently got worse, and one silently
closed. Closing a limit is a contract edit: move it to the promises and
change the test.

| Limit | Kept (3 seeds) | Band | Why it stays a limit | Test class |
| --- | --- | --- | --- | --- |
| A value **under 12 characters** after a name (`hunter2`, `required`). Transcripts mask most of them (their generic `KEY=VALUE`, JSON and YAML rules) | 100%, 100%, 100% of 120 | 97-100% | Short values after a name are mostly words, flags and settings. The judge is what keeps sprint names, slugs and settings readable. | `LimitUnder12AfterName` |
| A **quoted value under 12**: a 12-character value that opens and closes with a quote is read as the shorter value inside (`"XTv9kCBhGd"` is a 10-character password). Defined exactly as `quoted_under_12` in `tests/test_mask_generated_causes.py` | the case itself: 100% of 60; over full-ASCII values: 0%, 0%, 0.11% of ~925 | 90-100%; 0-0.5% | QA: 1 of 14,103 (round 8's seeds) and 1 of 42,349 (follow-up), `docs/qa/sprint-18.md` | `LimitQuotedUnder12` |
| **Full-ASCII values after a name**, beyond the quoted limit: a value that holds by chance what reads as the next setting (`ab12;IKM=x`), the next flag, a URL (`cGxQS6://`), a relative path in lower case (`pqu23/n_oxr5`), or words of one case | 0% of ~920 on each seed | 0-0.5% | Round 8's fix: 6 of 93,590 (0.006%). QA's follow-up: 0 of 42,349. Each excuse reads as what it excuses, and taking any away masks real code and settings. | `LimitFullAsciiAfterName` |
| A random **run under 16** with no name before it | 100% of 300 (each seed) | 98-100% | The judge starts at 16. Below that, ordinary identifiers and words look random too. | `LimitRunUnder16` |
| **Judge misses**: random runs of 16+ that read as words (too few letters outside words). Letters and digits: 16 chars / 24 chars | 7.3%, 8.0%, 7.8% / 0.75%, 0.25%, 0.75% of 400 | 2.5-12.5% / 0-4.5% | `STANDING_NOISE` and `STANDING_SHARE` were tuned on the keep corpora, where every new span is an ordinary word lost. | `LimitJudgeMisses` |
| Same, URL-safe base64, 24 | 1.75% each seed | 0-4.5% | | `LimitJudgeMisses` |
| **One case plus digits**, 16: lower / upper | 11.5%, 15.5%, 13.5% / 13.3%, 12.5%, 17.8%; upper 32: 0-0.25% | 6-21% / 7-23%; 0-2% | | `LimitJudgeMisses` |
| **One case, letters only** (no digit) | 100% of 300 | 98-100% | The judge needs two of lower, upper and digits: one-case words, constants and slugs are this shape. | `LimitOneCaseLetters` |
| **Bare hex** with no context (no name, no key word joined, not a URL segment) | 100% of 300 | 98-100% | It is a SHA, a hash or an object id far more often than a key | `LimitBareHex` |
| **Standard base64** holding `+` or `/`, standing alone: kept as encoded data (a picture, a hash, a certificate). At 24 / 40 characters | 55%, 58%, 55% / 76%, 72%, 69% | 40-68% / 60-84% | A key's body is found by its lines (P4). Data URIs, SRI hashes and MIME bodies are this shape. | `LimitStdBase64` |
| **Base64 of a key** (`echo -n KEY \| base64`): base64 of text | 100% of 370 | 95-100% | Base64 of text is fixtures and encoded strings. Sprint 11's "not a key" plant, still kept (`docs/qa/sprint-18.md`). | `LimitBase64OfKey` |
| **A password holding symbols, with no name**: the symbols cut it into runs under 16. At 16 / 24 | 99.7%, 99.7%, 99.3% / 99.0%, 98.3%, 99.0% | 95-100% | With no name and no prefix, nothing tells it from punctuation-heavy text | `LimitSymbolPasswordNoName` |
| **A key behind an unlisted prefix whose words drag the run under the judge** (`egite_pat_I4xLg...`) | 0.75%, 1.75%, 0.75% of 400 | 0-3% | The whole run is judged, because a word joined to a value is how names are written | `LimitUnlistedPrefixReadAsWords` |
| **A key holding dots in a URL path**: its pieces between `.` are judged one by one | 62%, 74%, 65% of 300 | 55-85% | URL paths are dotted names, versions and file names | `LimitDottedRunInUrl` |
| **`@` inside a URL password** followed by what reads as a host and an end (`pw@b\|c@host`), before a host with no port: cut at that `@`, the rest kept | 4.0%, 3.75%, 2.25% of 400 | 1-9% | `user@host` inside a URL is how e-mail users and paths are written | `LimitUrlAtInsidePassword` |
| **Words run together after a describing name** (`passwordPolicy: <16 letters and digits>`): about 1 in 400 generated values read as words (`word_value`), and the judge masks most of those | 0%, 0%, 0.25% of 400 | 0-2% | `passwordPolicy: MinLength12Chars` is a setting | `LimitWordsAfterDescribingName` |

Other limits in the code, not measured here, are listed in Appendix D.

**What this file can't tell.** Appendix D was read from the code
and `docs/storage.md` and checked with one sample each, not measured.
The rarest rates (full-ASCII values, the quoted limit over the whole
generator, words after a describing name) can only be checked from
above at this test's size: a closed one would not show. The P0/P1 split
by stored and shown is this document's rule (the code has no notion of
priority), for the user to keep or change.

### What over-masking costs: why limits stay limits

Every limit above could be closed by masking more. The two measured
attempts at that:

- **Judging every token by its value** (masking-judge-every-token's first
  design, `scripts/mask/measure_every_token.py`): every 12+ character
  token run through the after-a-name judge. On its measurement, this
  changed 840 of 1,320 commit messages (64%) and 980 of 1,146 tracked
  files. Re-run on this commit: 993 of 1,530 commit messages (65%). The
  judge that shipped (P5) instead adds 0 spans in the fixture, the commit
  messages, the demo database and the docs (`tune_standing.py 8 0.5`).
- **Masking everything after a name except a small closed set** (round
  8's option A, `scripts/mask/measure_after_name.py`): at 12+ characters
  it newly masked 209 spans in the repository (244 on this commit) and 4
  commit messages. At any length: 882 and 30. Almost all were code that
  reads a secret, regexes and settings.

A limit is the price of not losing those.

### Gaps: promises the code does not keep yet

None at this commit. A gap is listed here with a sample and an expected
failure in `tests/test_masking_contract.py`; a sample of a listed gap is
a known P1, not news.

The last one, a URL followed right after its host by Markdown emphasis
(`**postgres://app:D5YwMo7dHcjn3@localhost**` was stored as written),
closed when `*` and `~` joined what ends an authority (P6,
`PromiseUrlPasswords.test_markdown_after_the_host`). Its cost, measured
with `scripts/mask/measure_candidate.py`: no new span in the fixture, the
commit messages or the demo database, and in the repository only the
gap's own four samples; `KeepContract.test_markdown_after_an_at` keeps
e-mail addresses, mentions, packages, digests and URLs with no password
in emphasis byte for byte.

## 4. The other guard: what it promises not to mask

Masking is irreversible, so the keep side is promised byte for byte in
stored text (`KeepContract`, every id and hash generated fresh):

- commit SHAs in git contexts (`commit <sha>`, a short SHA after
  `token_commit:`, commit, tree and gist URLs on code hosts);
- UUIDs (a session, a request, `secret_id: <uuid>`);
- session and request ids (`session_`, `msg_`, `req_`, `toolu_`; the
  `Claude-Session:` line);
- data URIs, SRI hashes (`sha512-`), image digests (`@sha256:`), `go.sum`
  lines (`h1:`);
- certificate and public key bodies;
- paths, temp folders included; values assigned to an id's name
  (`client_id=`, `username:`); `cache_key: <hex>`;
- code that reads a secret, regexes, placeholders, env settings
  (`PM_DB=/tmp/x`), dates, identifiers (`insertAdjacentHTML`),
  `passwordPolicy: MinLength12Chars`;
- QA's KeepText set (`tests/test_mask_standing.keep_cases`) and the code
  shapes of `tests/test_mask_generated_causes.KEEP`.

Transcripts keep the same, except what their generic rules mask by
design after a secret's name (`TX_BY_DESIGN` in
`tests/test_mask_standing.py`).

**And honestly: high-entropy ids nobody listed are masked.** Nanoids,
Stripe object ids (`cus_...`), ULIDs: by shape they are keys. Standing
alone, the share **kept** is 0.7-2.7% (nanoid), 2.7% (Stripe object
ids), 0% (ULIDs), of 150 each (`LimitUnlistedIdsMasked`). An id the user
needs readable belongs after an id's name (`request_id=`) or in a
proposal to add its prefix to the keep list (`_ID_PREFIX`). The keep list
is the one list the masker has.

## 5. Out of scope

- Secrets in images, PDFs or any binary file. This includes the images
  on Needs-you questions and answers (docs/needs-you.md, section 6): pm
  stores and hands them on exactly as sent, and `pm doctor secrets`
  doesn't scan them.
- Secrets the user types on the board, or into `pm` at a terminal
  (warned, stored as typed).
- A secret split across messages, fields, writes or commits.
- Anything encoded or encrypted, unless the encoded form itself looks
  generated (then P5 catches it: `sk&#45;ant...` and a Cyrillic `А` in
  `AKIA` followed by 16+ random characters are masked today).
- Deliberate evasion by an agent: masking is a net for accidents.

## 6. What masking does not replace

- **It is a net, not a vault.** Don't give agents secrets they don't
  need. Keep keys in the Keychain or the secret store (`pm model
  set-key`), not in task text.
- **`pm doctor secrets`** scans every text and identifier column of the
  store for what got in anyway (before a rule existed, or typed by the
  user). It reports where and what kind, never the value, and exits 1
  when it finds one.
- **When something slips, rotate it.** A secret that reached the store,
  a transcript or git is compromised: rotate it at its provider first.
  Then `pm doctor secrets --fix` masks the stored copies, after a backup
  that still holds them (delete the backup once checked). `--fix` is the
  user's to run: an agent asks. History outside pm (git, the host's own
  transcripts) has to be cleaned separately.

## 7. How the contract changes

- **Who decides:** the user, on a proposal. QA and workers propose. The
  PM brings the proposal to the user and doesn't merge a contract change
  on its own.
- **A kept secret inside a promise** is a QA bug (`qa` + `bug`) at the
  promise's priority (P0 stored, P1 shown). It is fixed in the judge or
  in an exception that reads as what it excuses, **never by adding the
  sample's form to a list**. Its test is a generated case in
  `tests/test_masking_contract.py`, measured on seeds the fix was not
  tuned on.
- **A kept secret outside the promises** is a proposal, not a P0: a
  supervisor-level task labelled `masking-contract` (not `qa` + `bug`).
  It must carry:
  1. the sample, as found (generated, never a real key);
  2. the form, generalised: the rule a person could check, not the
     string;
  3. the measured gain and cost.
     `python3 scripts/mask/measure_candidate.py candidate.py` gives how
     many of QA's form cases stay kept, and the new spans on the keep
     corpora: the repository, `tests/fixtures/task_text_sample.json`,
     every commit message, the demo database. For the judge's numbers,
     use `scripts/mask/tune_standing.py NOISE SHARE`.
  4. the edit to this file and to its test: the promise added, the limit
     moved or its band changed.
- The scripts in `scripts/mask/` refuse to run without a temp `HOME`,
  `PM_HOME` and `PM_DB` (`scripts/spike/bench_guard.py`), as
  `scripts/spike/` does.
- A change to the masker that moves a limit's rate out of its band fails
  `tests/test_masking_contract.py`. That is the point: the edit has to say
  so.

## Appendix A: the words

**Secret words** (`mask_rules._SECRET_ALTS`): `password`, `passwd`,
`pwd`, `passphrase`, `secret`, `token`, `apikey`, `credential`,
`credentials`, `pass` (a word of its own), `storepass` and `keypass`
(also with `src` or `dest` before them: keytool), `pw`, `auth`, `salt` (words of
their own), `sshpass`, and `key` after one of `api`, `access`,
`private`, `secret`, `signing`, `encryption`, `master`, `client`, `app`,
`license`, `deploy`, `account`, `auth`, `nonce`, `hmac`, `logged_in`
(joined by `_`, `.`, `-` or nothing).

**Describing words after it** (`mask_rules.META_WORDS`): `id ids at on ts
time date timestamp expires expiry exp expiration issued ttl age lifetime
count len length size max min limit name names type kind url uri endpoint
host file path dir env var ref refresh rotation rotated reset sha hash
digest fingerprint checksum prefix suffix hint format policy version rev
commit header field param scope scopes issuer label changed created
updated last mode rule rules flow store backend provider source status
state error fix test tests doc docs uuid index`.

**Header names** (task text): `Authorization`, `Proxy-Authorization`,
`X-Api-Key`, `Api-Key`, `X-Auth-Token`, `X-Goog-Api-Key`, with an
optional `Bearer`/`Basic`/`Token`/`Digest`. The value needs 16+
characters with letters and digits, not a date, code or a path.
`Bearer` followed by 16+ such characters anywhere. Transcripts also mask
`Cookie` and `Set-Cookie` values, and `Bearer` with 8+.

**URL query names**: the secret words plus `key`, `auth`, `sig`,
`signature`. The value needs 8+ characters and must look random
(`random_value`) or be 16+.

**Key words for hex after a name** (`_KEY_WORDS`): `key token secret
password passwd pwd pass auth credential credentials signature sig
apikey`. Unless the name holds a lookup word (`_LOOKUP_WORDS`: `cache
idempotency etag partition sort primary foreign object lookup dedup
routing public row map dict hash sha digest commit`).

**Id names** (a value after them is an id, `_ID_WORDS`): `id ids uuid
guid name names user username login email sha hash digest commit rev
revision version etag checksum fingerprint`.

## Appendix B: provider shapes

Both maskers (`transcript_mask.TOKEN_KINDS` + `mask_rules.TOKEN_KINDS`):

- Anthropic and OpenAI `sk-` + 16 or more; not a lower-case slug
  (`task-sk-some-name`).
- GitHub `ghp_` `gho_` `ghu_` `ghs_` `ghr_` + 20 or more, `github_pat_` +
  20 or more.
- AWS key ids `AKIA`/`ASIA` + 16 upper case or digits. An AWS secret
  access key is 40 base64 characters with upper and lower case and a
  digit, named `aws_secret_access_key` or within `AWS_WINDOW = 300`
  characters of a key id.
- Slack `xox[abposr]-` + 10 or more, `xapp-N-` + 20 or more, webhook
  URLs.
- Google `AIza` + 35, `ya29.` + 20 or more.
- JWTs: `eyJ` + 8 or more, `.`, 8 or more.
- PEM private key blocks.
- Stripe `sk_live_`, `rk_live_`, `sk_test_`, `rk_test_` + 24 or more.
  `whsec_` + 24 or more (Svix's base64 too).
- GitLab `glpat-` `gldt-` `glrt-` `glptt-` `glft-` `glimt-` `glagent-`
  `gloas-` `glsoat-` `glcbt-` `glffct-` + 20 or more, with a capital or
  digit in the first 20.
- npm `npm_` + 36. PyPI `pypi-AgE` + 50 or more. SendGrid `SG.` + 22 +
  `.` + 43. Twilio `SK` + 32 lower-case hex. DigitalOcean `dop_v1_`
  `doo_v1_` `dor_v1_` + 64 hex. Hugging Face `hf_` + 34 or more.

Any other provider: P3 (the judge), no new prefix.

## Appendix C: the forms of P1

The forms of P1 (`mask_rules.ASSIGN` and its siblings; one reader,
`mask_rules.Values`, reads every value):

- `name=v`, `name: v` (aligned with any number of blanks), `name := v`,
  `'name' => 'v'`, `name -> v`, any 2 to 4 marks holding `=` or `:` (`?=`,
  `+=`, `||=`, `??=`, `==>`), R's `<-` and `<<-`, one mark outside ASCII
  (`≔`, `↦`), `name<TAB>v`.
- A subscript (`os.environ["NAME"] = v`). A comma or blank before a quoted
  value (`define('NAME', 'v')`, `#define NAME "v"`, `WITH PASSWORD 'v'`).
- `--name=v`, `--name v`, `-name v`. `ENV NAME v`. SQL `IDENTIFIED BY v`.
  `gh secret set N --body v`. `redis-cli -a v`. `curl -u user:v`.
  `mysql -pV`, which also needs upper case, lower case and a digit
  (`-p` is also `pm -p PROJECT`).
- `.netrc`'s `login u password v`. `<password>v</password>` and
  `<add key="DbPassword" value="v"/>`.
- YAML tags and anchors (`password: !!str v`), block scalars.
- Prose: `the password is v`, `was`, `has been set to`.
- JSON, also escaped up to 15 backslashes before a quote (four levels,
  AWS `SecretString`).
- A quoted value is read to its closing quote, escapes honoured, on its
  line. Triple quotes, `r""`, `b''`, `f""`, `$'...'`, `@"..."` and
  `("...")` count as quotes. An unquoted value is read to the next blank,
  before a following `&name=` or `;name=` that reads as the next setting.

## Appendix D: limits not measured here

Each of these is kept unless the standing judge catches the value, so
they bite for values under 16 characters or holding symbols:

- An `auth` value that is not base64.
- An unquoted value after a blank, other than `ENV NAME v` and prose
  (`set -gx DB_PASSWORD v`).
- A backquoted value (`` password `v` ``).
- Generic names: `session_key=`, `bearer=`, `pin=`, a cookie's name.
- Names that run words together in upper case (`DBPASS`), or with more
  than 8 words before the secret word.
- A `-p` value without upper case, lower case and a digit.
- A YAML value two lines after its name, or on a block scalar's second
  line.
- A URL password with no scheme (`app:pw@host`), over 1024 characters,
  or holding a quote or `<>` and not looking generated.
- `?token=` values under 12 characters that look random (or under 16
  otherwise).
- A lowercased AWS key id in free text (identifiers catch it).
- A secret split by a visible blank: each piece is judged alone.
- A continuation line under 4 characters, or after a line under 40 wide.
