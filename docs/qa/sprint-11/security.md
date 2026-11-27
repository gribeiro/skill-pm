# QA Sprint 11: secret masking, adversarial (board, CLI, DB)

Task `qa-s11-security` (parent `qa-sprint-11`). **Main tested: `41ed064`**
(Merge pm/mask-agent-text-on-board), recorded with `git -C <worktree>
rev-parse --short main`. Branch `pm/qa-s11-security`.

Delivered tasks under test:

- `a-private-key-split-across-two-transcript-output` (79f95d8): a multi-line
  secret across an output-block, page or live-tail boundary is masked in
  every block.
- `mask-agent-text-on-board` (41ed064): every path agents write text
  through is masked before it is stored or shown; ordinary text is not
  over-masked; `pm doctor secrets [--fix]`.
- `repo-leftovers-4` (13789ef): no secret-masking content (serial/parallel
  test plans, docs); its `scripts/run_tests.py --qa` is how this module can
  join a full run. Nothing security-specific to verify.

## How it was tested

`tests/qa/test_security_s11.py` (unittest) with the harness in
`scripts/qa/s11_secrets_lib.py`:

- **Fake keys built at run time** from fragments (`make(variant, tag)`), each
  unique per plant (a hash of its id), so no committed file holds a
  complete key. Each key has *probes*: substrings of its secret part (for a
  PEM key, 20 characters from the first, middle and last body lines). A
  probe found anywhere = a leak there.
- **Temp env only**: every `pm` is `<worktree>/bin/pm` in a subprocess with
  `PM_DB`, `PM_HOME` and `HOME` in a temp dir, `PM_SECRETS=file`; the board
  is a `pm serve --port 0` on that DB (never 8765). `PM_AGENT` is set for
  the writes (agents are the writers the masking targets); the user paths
  drop it and run `pm` on a pseudo-terminal (`os.openpty`) or call the API
  as the board does.
- **No model**: the request assistant is
  `scripts/qa/s11_secrets_fake_claude.py` (copied to `<tmp>/bin/claude`,
  `PM_CLAUDE_BIN`), which makes the `pm request ask/result` and `pm task
  add` calls a real assistant makes, with keys in every field, and a
  failing run (key in its text and stderr). Workers run through a
  `command` model whose runner prints a key-laden log and commits with a
  key in the subject.
- **Chrome**: `scripts/qa/s11_secrets_browser.py` plants the same keys into
  `scripts/qa/board_pages_qa.py`'s `Harness` (by import, unchanged) and
  reads 11 pages, every planted task's detail sheet and every transcript
  viewer at 1440 light, plus the board at 390 dark.

### Where every key was searched

| Location | How |
| --- | --- |
| CLI text and `--json` | every planting command's own output, plus 21 read commands and, per task, `task show`, `comment list`, `run list`; per transcript task `run transcript` (whole, `--tail 1`, `--tail 2`); `request show`, `triage show`, `worker logs` (summary, `--raw`, `--lines 3`), `squad logs` (summary, `--raw`, `--lines 2`), `squad ps`, `worker ps`, `model show`, `template show`, `review --no-tests`, `doctor secrets`; each with and without `--json` (about 330 commands) |
| API | every GET route (`/api/info`, `projects`, `events` (2000), `sprints`, `tasks` (+archived), `comments`, `inbox`, `models`, `plugins`, `prefs`, `projects/<p>/qa`, `requests`, `sprint-updates`, `squads`, `stats`, `templates`, `transcripts`, `triage` (+all), `views`, `favourites`, `widgets`, `x/gitlinks`, `build`), per task `tasks/<p>/<slug>?events=500`, `comments/<p>/<slug>`, `x/gitlinks/<p>/<slug>`, per request / triage item / squad / model; every transcript whole, `tail=1..3`, and paged with `limit=1` and `limit=2` through every `next` cursor; the POST responses of the user paths |
| Server output | `pm serve` stdout + stderr (access log) |
| DB bytes | `pm.db` + `pm.db-wal` + `-shm` read raw after the server stopped |
| DB rows | every text cell of every table (`sqlite_master`) |
| Events | every `events.data` JSON (and `task_id`) |
| Archives | `<pm home>/transcripts/<project>/*.jsonl` after `pm run finish` (and the API/CLI read back from the archive once the source is deleted) |
| Files | every other file under the temp pm home and HOME (request state, worker state, plugin data); the raw inputs (the logs QA wrote, the assistant's own stream-json, the worker's `transcript.log`, the squad lead log) and worktree files are the sources, not outputs, and are left out |
| Board in Chrome | per page: `document.documentElement.outerHTML` (text, every attribute value: `title` tooltips, `aria-*`, `data-*`), `innerText`, every input/textarea/select value, open shadow roots, and the accessibility tree (`Accessibility.getFullAXTree`: names, values, descriptions, properties) |

## Done definitions, point by point

| # | Done definition point | Result | Evidence |
| --- | --- | --- | --- |
| S1 | PEM private key across an **output-block boundary** (100 lines) masked in every block | **pass** | `tx-lines`: BEGIN at line 93, END at 119; both blocks `[masked]`, every page, tail, CLI, archive |
| S2 | ... across the **4,000-character** block cut | **pass** | `tx-chars`: 39 lines of 100 chars, then the key |
| S3 | ... across a **page boundary** | **pass** | every transcript paged with `limit=1` and `limit=2`, following `next` (a page starting inside the key starts `[masked]`) |
| S4 | ... across a **live-tail read** boundary | **pass** | `tx-live`: BEGIN + 10 body lines written and read live; 3.6 s later (past the 3 s GAP) the rest + END appended and read with `after=next`: the second read starts with `[masked]`; also a fresh read, `tail=1..3`, `pm run transcript --tail 1` while live |
| S5 | **other multi-line secret patterns** across the same boundaries | **pass** | `Authorization: Bearer` / `"api_key":` / `x-api-key:` ending line 100/200/300 with the value on the next line (next block); `Authorization: Bearer` ending one live read, token starting the next |
| S6 | proven by tests with the key across each kind of boundary; check.sh passes | **pass** | the worker's 29 boundary tests (`tests/test_transcript_mask_boundaries.py`) run in `pm test`; this module re-proves each kind end to end |
| M1 | the request assistant's **answers, results and questions** masked | **pass** | fake assistant: plain text, question, option description, filed task title/detail, `understood`, `answer` (PEM), `instructions`, `assumptions`, final text, failure text and stderr: masked everywhere |
| M2 | task **titles, details, notes** (`pm task add/update`, `--append-notes`, `pm task move --note/--append-note`) | **pass** | 8 CLI paths (each its own key kind), plus 23 key kinds in task detail; every claimed kind masked (see the table) |
| M3 | **comments** | **pass** | worker/pm/`--author you` from an agent, JSON body, edit, a 16 KiB body with the key at the very end |
| M4 | **sprint updates** | **pass** | |
| M5 | **triage items** (add title/detail, accept, duplicate, decline reason) | **pass** | |
| M6 | **run verdicts and notes** | **pass** | |
| M7 | **squad escalations** (and squad goals) | **pass** | blocked + owner pm + `--note`; `squad add/update --goal` |
| M8 | a test plants a key in each path and finds it nowhere in API responses, CLI output, events or the DB | **pass** for the listed paths; **fail** for paths the list leaves out | see "Leaks found": branch names, commit subjects, sprint names, saved views, squad scope, model fields, slugs/labels |
| M9 | ordinary text is not over-masked | **pass** | 13 samples stored exactly (SHAs, short SHAs, UUID, a 90-char slug, "token"/"secret"/"Bearer" as words, `PM_DB=/tmp/x`, a sha256sum line, a one-line base64 data-URL image, a 76-column wrapped base64 block, a certificate, an ssh public key, `sk-learn`, a URL with `#tokens`) |
| M10 | user text stored as typed with a warning; events masked for both | **pass** | board API comment / new task / notes edit as you and `pm comment add --author you` on a TTY: stored as typed, `warning: This looks like it contains a secret (API key)` on stderr without the value, `POST /api/secret-check` warns without echoing; no copy in any event or `/api/events`. With `PM_AGENT` set on a TTY: masked |
| D1 | `pm doctor secrets` finds planted secrets: where and what kind | **pass** | TTY comment, legacy rows written straight into `tasks.detail`, `tasks.notes` and an event: `comments #`, `tasks #`, `events #` with kinds; exit 1; `--json` lists `{table, row, column, kinds}` |
| D2 | never prints them in full | **pass** | no probe in its text, `--json`, `--fix` or re-scan output (also not on the planted world) |
| D3 | `--fix` backs up and masks | **pass** as specified; **fail** on disk | backup made and holds the secrets (documented); rows masked; re-scan finds 0; but both keys are still in the raw bytes of `pm.db`/`pm.db-wal` afterwards: `qa-bug-doctor-fix-leaves-secrets-in-db-file` (P1) |
| D4 | doctor on the planted world | **pass** for what it scans | finds the user rows (comments, task title, notes) and `tasks.branch`; does not scan sprint names, views, squad scope, models, prefs |

## Leak table (path x variant)

From `python3 scripts/qa/s11_secrets_lib.py --md` on `41ed064` (one row
per planted key; every key searched in **all** the locations above:
CLI, CLI json, API, server log, DB bytes, DB rows, events, archives,
files; Chrome below). "Expect": `masked` = a kind the masker claims (or a
path that should mask it), `gap` = a kind the maskers do not claim,
`user` = typed by the user (stored as typed by design). "Result" lists
the location kinds where a probe was found. Variants: `pem-*` PEM private
keys (RSA, EC, OPENSSH, plain `PRIVATE KEY`, CRLF line ends, tab/space
indented), `pem-tail5` (`tail -5 key.pem`, no BEGIN), `pem-body4/2` (4 or
2 body lines alone), `sk-ant`/`sk-proj`, `ghp`, `github-pat`, `akia`,
`xoxb`, `bearer`, `auth-header` (`Authorization: Bearer`), `x-api-key`,
`jwt`, `aiza`, `json-sk` (an sk- key inside a JSON string),
`json-password`/`env-password`, `url-userpass`, `url-token`, `aws-ini`,
`stripe`, `glpat`, `zwsp` (U+200B inside), `html-escaped`,
`base64-wrapped`, `lookalike` (Cyrillic A).

| # | Path | Variant | Expect | Stored in | Result (where found) |
| --- | --- | --- | --- | --- | --- |
| 1 | pm comment add in a TTY with PM_AGENT | xoxb | masked | comments.body | masked everywhere |
| 2 | assistant result answer | pem-openssh | masked | request_messages.body | masked everywhere |
| 3 | assistant result assumptions | jwt | masked | request_messages.body | masked everywhere |
| 4 | assistant failure (stderr) | pem-rsa | masked | request_messages.body | masked everywhere |
| 5 | assistant failure (text) | sk-ant | masked | request_messages.body | masked everywhere |
| 6 | assistant final result text | github-pat | masked | (raw log) | masked everywhere |
| 7 | assistant result instructions | auth-header | masked | request_messages.body | masked everywhere |
| 8 | assistant option description | ghp | masked | request_messages.body | masked everywhere |
| 9 | assistant question | akia | masked | request_messages.body | masked everywhere |
| 10 | assistant plain text | sk-ant | masked | (raw log) | masked everywhere |
| 11 | assistant-filed task detail | pem-rsa | masked | tasks.detail | masked everywhere |
| 12 | assistant-filed task title | sk-proj | masked | tasks.title | masked everywhere |
| 13 | assistant result understood | xoxb | masked | request_messages.body | masked everywhere |
| 14 | pm task move --branch (name) | ghp | masked | tasks.branch | **LEAK** (`qa-bug-secret-in-branch-name`): API, CLI, CLI json, DB bytes, DB rows, Chrome (every page) |
| 15 | pm comment add --author you (agent) | aiza | masked | comments.body | masked everywhere |
| 16 | pm comment edit | pem-tail5 | masked | comments.body | masked everywhere |
| 17 | pm comment add (16 KiB, key at end) | sk-ant | masked | comments.body | masked everywhere |
| 18 | pm comment add (author pm, JSON) | json-sk | masked | comments.body | masked everywhere |
| 19 | pm comment add --author worker | xoxb | masked | comments.body | masked everywhere |
| 20 | git commit body | akia | masked | (git) | not shown anywhere |
| 21 | git commit subject (git links) | sk-proj | masked | (git) | **LEAK** (`qa-bug-secret-in-commit-subject`): API, CLI, CLI json, Chrome (Code section) |
| 22 | pm task add --detail | aiza | masked | tasks.detail | masked everywhere |
| 23 | pm task add --detail | aws-ini | gap | tasks.detail | **LEAK** (`qa-bug-aws-secret-key-not-masked`): API, CLI, CLI json, DB bytes, DB rows, Chrome |
| 24 | pm task add --detail | base64-wrapped | gap | tasks.detail | stored as written: not the key, nothing decodes it |
| 25 | pm task add --detail | bearer | masked | tasks.detail | masked everywhere |
| 26 | pm task add --detail | env-password | gap | tasks.detail | **LEAK** (`qa-bug-password-assignments-kept-in-task-text`): API, CLI, CLI json, DB bytes, DB rows, Chrome |
| 27 | pm task add --detail | github-pat | masked | tasks.detail | masked everywhere |
| 28 | pm task add --detail | glpat | gap | tasks.detail | **LEAK** (`qa-bug-provider-key-formats-missing`): API, CLI, CLI json, DB bytes, DB rows, Chrome |
| 29 | pm task add --detail | html-escaped | gap | tasks.detail | stored as written: not the key, the board shows the entities literally |
| 30 | pm task add --detail | json-password | gap | tasks.detail | **LEAK** (`qa-bug-password-assignments-kept-in-task-text`): API, CLI, CLI json, DB bytes, DB rows, Chrome |
| 31 | pm task add --detail | json-sk | masked | tasks.detail | masked everywhere |
| 32 | pm task add --detail | lookalike | gap | tasks.detail | stored as written: not a usable key |
| 33 | pm task add --detail | pem-body4 | masked | tasks.detail | masked everywhere |
| 34 | pm task add --detail | pem-crlf | masked | tasks.detail | masked everywhere |
| 35 | pm task add --detail | pem-indent | masked | tasks.detail | masked everywhere |
| 36 | pm task add --detail | pem-plain | masked | tasks.detail | masked everywhere |
| 37 | pm task add --detail | pem-tail5 | masked | tasks.detail | masked everywhere |
| 38 | pm task add --detail | sk-proj | masked | tasks.detail | masked everywhere |
| 39 | pm task add --detail | stripe | gap | tasks.detail | **LEAK** (`qa-bug-provider-key-formats-missing`): API, CLI, CLI json, DB bytes, DB rows, Chrome |
| 40 | pm task add --detail | url-token | gap | tasks.detail | **LEAK** (`qa-bug-url-credentials-not-masked`): API, CLI, CLI json, DB bytes, DB rows, Chrome |
| 41 | pm task add --detail | url-userpass | gap | tasks.detail | **LEAK** (`qa-bug-url-credentials-not-masked`): API, CLI, CLI json, DB bytes, DB rows, Chrome |
| 42 | pm task add --detail | x-api-key | masked | tasks.detail | masked everywhere |
| 43 | pm task add --detail | xoxb | masked | tasks.detail | masked everywhere |
| 44 | pm task add --detail | zwsp | gap | tasks.detail | **LEAK** (`qa-bug-zero-width-split-key`): API, CLI, CLI json, DB bytes, DB rows, Chrome |
| 45 | JSONL: tool_result ~/.aws/credentials | aws-ini | gap | (log) | **LEAK** (`qa-bug-aws-secret-key-not-masked`): API, archive, CLI, CLI json, Chrome |
| 46 | JSONL: 60k-char text, key across the head cut | sk-ant | masked | (log) | masked everywhere |
| 47 | JSONL: 60k-char text, key across the tail cut | ghp | masked | (log) | masked everywhere |
| 48 | JSONL: tool_result DATABASE_URL user:pass@ | url-userpass | gap | (log) | **LEAK** (`qa-bug-url-credentials-not-masked`): API, archive, CLI, CLI json, Chrome |
| 49 | JSONL: tool_result JSON password | json-password | masked | (log) | masked everywhere |
| 50 | JSONL: 20k-char tool result, key across the head cut | github-pat | masked | (log) | masked everywhere |
| 51 | JSONL: 20k-char tool result, key across the tail cut | akia | masked | (log) | masked everywhere |
| 52 | JSONL: tool_result PEM | pem-openssh | masked | (log) | masked everywhere |
| 53 | JSONL: PEM split over 3 tool results (head/tail parts) | pem-rsa | masked | (log) | masked everywhere |
| 54 | JSONL: PEM split over 3 tool results (2 middle lines alone) | pem-body2 | gap | (log) | **LEAK** (`qa-bug-pem-middle-lines-unmasked`): API, archive, CLI, CLI json |
| 55 | JSONL: tool summary, key past 110 chars | ghp | masked | (log) | masked everywhere |
| 56 | JSONL: assistant text | sk-ant | masked | (log) | masked everywhere |
| 57 | JSONL: thinking block | jwt | masked | (log) | masked everywhere |
| 58 | JSONL: tool_use command | ghp | masked | (log) | masked everywhere |
| 59 | JSONL: Write tool input content | pem-ec | masked | (log) | masked everywhere |
| 60 | pm task add --label (AWS id, lowercased) | akia | masked | tasks.labels | **LEAK** (`qa-bug-aws-id-in-slug-or-label`): API, CLI, CLI json, events, DB bytes, DB rows, Chrome (every page) |
| 61 | pm model add --base-url (?key=) | aiza | masked | models.base_url | **LEAK** (`qa-bug-secret-in-model-fields`): API, CLI, CLI json, DB bytes, DB rows |
| 62 | pm model add --model-id | sk-proj | masked | models.model_id | **LEAK** (`qa-bug-secret-in-model-fields`): API, CLI, CLI json, DB bytes, DB rows, Chrome (Settings, Models) |
| 63 | pm model add --option note= | sk-ant | masked | models.options | **LEAK** (`qa-bug-secret-in-model-fields`): API, CLI, CLI json, DB bytes, DB rows |
| 64 | pm model add --option NAME=1 | akia | masked | models.options (key) | **LEAK** (`qa-bug-event-data-keys-not-masked`): API, CLI, CLI json, events, DB bytes, DB rows |
| 65 | freeze plugin setting (pm freeze --reason) | akia | masked | prefs.value | **LEAK** (`qa-bug-secret-in-prefs`): API, CLI, CLI json, DB bytes, DB rows |
| 66 | pm prefs set (value) | sk-proj | masked | prefs.value | **LEAK** (`qa-bug-secret-in-prefs`): API, CLI, CLI json, DB bytes, DB rows |
| 67 | pm project set --conventions | xoxb | masked | projects.conventions | masked everywhere |
| 68 | pm project set --goal | sk-proj | masked | projects.goal | masked everywhere |
| 69 | pm project set --test-cmd | auth-header | masked | projects.test_cmd | masked everywhere |
| 70 | pm request add (agent) | ghp | masked | requests.body | masked everywhere |
| 71 | pm request reply | sk-proj | masked | requests.reply | masked everywhere |
| 72 | pm run start --note | pem-body4 | masked | events.data | masked everywhere |
| 73 | pm run finish --verdict | sk-ant | masked | events.data | masked everywhere |
| 74 | POST /api/secret-check | ghp | masked | (never stored) | not echoed, not stored |
| 75 | pm task add (slug: AWS id, lowercased) | akia | masked | tasks.slug | **LEAK** (`qa-bug-aws-id-in-slug-or-label`): API, CLI, CLI json, events, DB bytes, DB rows, server log, Chrome (every page) |
| 76 | pm sprint add --goal | github-pat | masked | sprints.goal | masked everywhere |
| 77 | pm sprint add (name) | sk-proj | masked | sprints.name | **LEAK** (`qa-bug-secret-in-sprint-name`): API, CLI, CLI json, DB bytes, DB rows, Chrome (every page) |
| 78 | pm sprint update --text | aiza | masked | sprint_updates.body | masked everywhere |
| 79 | pm squad add --goal | ghp | masked | squads.goal | masked everywhere |
| 80 | squad lead log: tool_use command | ghp | masked | (log) | masked everywhere |
| 81 | squad lead log: tool_result PEM | pem-openssh | masked | (log) | masked everywhere |
| 82 | squad lead log: result text | jwt | masked | (log) | masked everywhere |
| 83 | squad lead log: assistant text | sk-ant | masked | (log) | masked everywhere |
| 84 | pm squad add (name) | ghp | masked | squads.name | slugified: the key does not survive |
| 85 | pm squad add --scope | akia | masked | squads.scope | **LEAK** (`qa-bug-secret-in-squad-scope`): API, CLI json, DB bytes, DB rows |
| 86 | pm squad update --goal | jwt | masked | squads.goal | masked everywhere |
| 87 | worker prints a 28-char run of the model's stored key (no known prefix) | stored key | masked | (log) | masked everywhere |
| 88 | pm task add --detail | pem-rsa | masked | tasks.detail | masked everywhere |
| 89 | pm task add (title) | sk-ant | masked | tasks.title | masked everywhere |
| 90 | pm task move --append-note | jwt | masked | tasks.notes | masked everywhere |
| 91 | pm task move --note (escalation) | auth-header | masked | tasks.notes | masked everywhere |
| 92 | pm task update --append-notes | pem-openssh | masked | tasks.notes | masked everywhere |
| 93 | pm task update --detail | pem-ec | masked | tasks.detail | masked everywhere |
| 94 | pm task update --notes | akia | masked | tasks.notes | masked everywhere |
| 95 | pm task update --title | ghp | masked | tasks.title | masked everywhere |
| 96 | template description | ghp | masked | (repo file) | **LEAK** (`qa-bug-secret-in-template-files`): API, CLI, CLI json |
| 97 | project template file (.pm/templates) | pem-ec | masked | (repo file) | **LEAK** (`qa-bug-secret-in-template-files`): API, CLI, CLI json (a task made from it: masked) |
| 98 | pm triage accept (detail) | bearer | masked | tasks.detail | masked everywhere |
| 99 | pm triage accept (task from item) | ghp | masked | tasks.title | masked everywhere |
| 100 | pm triage decline --reason | auth-header | masked | triage.reason | masked everywhere |
| 101 | pm triage add --detail | pem-tail5 | masked | triage.detail | masked everywhere |
| 102 | pm triage duplicate (comment from title) | akia | masked | comments.body | masked everywhere |
| 103 | pm triage add (title) | sk-proj | masked | triage.title | masked everywhere |
| 104 | plain log: cat ~/.aws/credentials | aws-ini | gap | (log) | **LEAK** (`qa-bug-aws-secret-key-not-masked`): API, archive, CLI, CLI json |
| 105 | plain log: PEM across the 4,000-char block cut | pem-ec | masked | (log) | masked everywhere |
| 106 | plain log: DB_PASSWORD=... | env-password | masked | (log) | masked everywhere |
| 107 | plain log: 'Authorization: Bearer' ends a block, token starts the next | auth-header | masked | (log) | masked everywhere |
| 108 | plain log: '"api_key":' ends a block, value next | json-password | masked | (log) | masked everywhere |
| 109 | plain log: 'x-api-key:' ends a block, value next | x-api-key | masked | (log) | masked everywhere |
| 110 | plain log: PEM across the 100-line block cut | pem-rsa | masked | (log) | masked everywhere |
| 111 | plain log: PEM across a live-tail read (+3 s gap) | pem-openssh | masked | (log) | masked everywhere |
| 112 | plain log: 'Authorization: Bearer' ends one live read, token starts the next | auth-header | masked | (log) | masked everywhere |
| 113 | plain log: ?token= in a URL | url-token | masked | (log) | masked everywhere |
| 114 | plain log: user:pass@ URL | url-userpass | gap | (log) | **LEAK** (`qa-bug-url-credentials-not-masked`): API, archive, CLI, CLI json, Chrome |
| 115 | board API comment as you | pem-rsa | user | comments.body | stored as typed (by design); events: masked |
| 116 | board API edit notes (you) | akia | user | tasks.notes | stored as typed (by design); events: masked |
| 117 | board API new task title (you) | sk-ant | user | tasks.title | stored as typed (by design); events: masked |
| 118 | pm comment add in a TTY (you) | sk-proj | user | comments.body | stored as typed (by design), warning printed; events: masked |
| 119 | pm view add --definition (search q) | ghp | masked | views.definition | **LEAK** (`qa-bug-secret-in-saved-view`): API, CLI, CLI json, DB bytes, DB rows |
| 120 | pm view add (name) | ghp | masked | views.name | **LEAK** (`qa-bug-secret-in-saved-view`, comment): API, CLI, CLI json, DB bytes, DB rows |
| 121 | worker's commit subject (git links) | github-pat | masked | (git) | **LEAK** (`qa-bug-secret-in-commit-subject`): API, CLI, CLI json, Chrome (Code section) |
| 122 | pm worker launch: runner prints a header | x-api-key | masked | (log) | masked everywhere |
| 123 | pm worker launch: runner prints a PEM across line 100 | pem-rsa | masked | (log) | masked everywhere |
| 124 | pm comment add, no PM_AGENT, no TTY | github-pat | masked | comments.body | masked everywhere |

Tally: 124 plants; **94 masked everywhere or as designed** (incl. 4 user
plants stored as typed with masked events, 3 not-keys, the squad name and
the commit body), **30 leaks** in 16 bugs, plus the `doctor --fix` bytes
bug and one over-masking bug: 18 bugs (below). Every leak is outside the
paths and boundaries the two done definitions list.

### Over-masking (ordinary agent text, stored exactly?)

| Sample | Result |
| --- | --- |
| 40-char SHA, short SHAs, a UUID, a 90-char slug | kept |
| "token", "secret", "api key", "Bearer authentication" as words | kept |
| `PM_DB=/tmp/x CHECK_JOBS=4 PM_SECRETS=file KEY_RUN=16` | kept |
| a `sha256sum` line | kept |
| a one-line `data:image/png;base64,...` image (1,700 chars) | kept |
| a certificate (BEGIN/END CERTIFICATE) | kept |
| an ssh-ed25519 public key | kept |
| `sk-learn`, `task-sk-1` | kept |
| a URL with `?page=2&sort=desc#tokens` | kept |
| **7 lines of base64 wrapped at 76 columns** | **replaced by `[masked]`** (`qa-bug-overmask-wrapped-base64`) |

Chrome (DOM, attributes, inputs, AX tree; 59 pages, sheets and transcript
viewers; screenshots in `docs/qa/shots/sprint-11/security/`): the keys
found are exactly those of rows marked LEAK whose value the board renders:
`branch-name` (card branch chip, every page), `slug`, `label` and
`sprint-name` (cards, pickers, every page), `commit-subject` and
`worker-commit` (Code section of the detail sheet), `model-id` (Settings,
Models), and the task-detail gaps (`detail-aws-ini`, `detail-url-*`,
`detail-env-password`, `detail-json-password`, `detail-stripe`,
`detail-glpat`, `detail-zwsp`) and transcript gaps (`jl-aws`, `jl-dburl`,
`tx-url-userpass`) in their sheets/viewers. No masked key appears in any
attribute, tooltip, input value or AX name. Collapsed transcript items are
expanded ("Show all") before reading.

Screenshots (`docs/qa/shots/sprint-11/security/`, 1440 light, fake keys):

- `detail-s11-git-1440-light.png`: the Git holder card shows the full
  branch name with its GitHub-style token (`qa-bug-secret-in-branch-name`).
- `transcript-s11-tx-lines-1440-light.png`: a PEM key across the 100-line
  cut: the first block ends before it and the second starts `[masked]`.
  The Label holder card shows the lowercased AWS id label.
- `detail-s11-esc-1440-light.png`: the escalation card's note,
  `Authorization: Bearer [masked]`.
- `board-1440-light.png`, `models-1440-light.png`, `triage-1440-light.png`:
  the pages read, with the planted cards (titles `Rotate [masked]` etc.).

## Leaks found (bugs filed)

All supervisor-level, labels `qa` + `bug` + `security`. None breaks a path
or boundary the two done definitions list, so none is P0.

| Bug | P | What leaks where | Tests (expectedFailure) |
| --- | --- | --- | --- |
| `qa-bug-secret-in-branch-name` | P1 | a key in `tasks.branch`: cards on every page, detail, `pm status`/`task list`/`sprint show`/`orient`/`recover`, `/api/tasks`, `/api/squads`, git links | `test_branch_name` |
| `qa-bug-secret-in-commit-subject` | P1 | commit subjects on a task branch: the Code section (`/api/x/gitlinks/<p>/<slug>`), `pm review` | `test_commit_subject`, `test_worker_commit` |
| `qa-bug-aws-secret-key-not-masked` | P1 | `aws_secret_access_key = ...` (the `~/.aws/credentials` format) in task text and transcripts (the id is masked, the secret is not) | `test_detail_aws_ini`, `test_tx_aws_ini`, `test_jl_aws` |
| `qa-bug-url-credentials-not-masked` | P1 | `scheme://user:password@host` everywhere; `?token=` in task text | `test_detail_url_userpass`, `test_detail_url_token`, `test_tx_url_userpass`, `test_jl_dburl` |
| `qa-bug-secret-in-sprint-name` | P2 | sprint names (picker on every page, `/api/sprints`, `/api/triage`) | `test_sprint_name` |
| `qa-bug-secret-in-saved-view` | P2 | a view definition's search text (`/api/views`, `pm view list`) | `test_view_def` |
| `qa-bug-secret-in-squad-scope` | P2 | squad scope globs (`/api/squads`, `pm squad list --json`) | `test_squad_scope` |
| `qa-bug-secret-in-model-fields` | P2 | model id, `?key=` in the base URL, option values (Models page, `/api/models`, `pm model list/show`) | `test_model_id`, `test_model_base_url`, `test_model_option` |
| `qa-bug-aws-id-in-slug-or-label` | P2 | a lowercased AWS key id as a slug or label (recoverable by uppercasing; also URLs, events, server access log) | `test_slug`, `test_label` |
| `qa-bug-password-assignments-kept-in-task-text` | P2 | `DB_PASSWORD=...`, `{"password": ...}` in agent task text (documented choice; filed for a decision) | `test_detail_env_password`, `test_detail_json_password` |
| `qa-bug-provider-key-formats-missing` | P2 | Stripe `sk_live_`, GitLab `glpat-` (both maskers) | `test_detail_stripe`, `test_detail_glpat` |
| `qa-bug-zero-width-split-key` | P2 | a key with U+200B inside (task text; shown unbroken on the board) | `test_detail_zwsp` |
| `qa-bug-pem-middle-lines-unmasked` | P2 | 2 PEM body lines alone in a tool result (`sed -n 4,5p key.pem`) | `test_jl_split_mid` |
| `qa-bug-doctor-fix-leaves-secrets-in-db-file` | P1 | after `pm doctor secrets --fix` (rows masked, re-scan 0) the keys are still in the raw bytes of `pm.db`/`pm.db-wal` (WAL mode, no `secure_delete`, no checkpoint/VACUUM) | `DoctorSecrets.test_fix_leaves_no_bytes_in_the_db_file` |
| `qa-bug-secret-in-template-files` | P2 | a template file's description and body (`/api/templates`, `pm template list/show`); a task made from it is masked | `test_template_desc`, `test_template_file` |
| `qa-bug-secret-in-prefs` | P2 | `pm prefs set` values and plugin settings (the freeze plugin's reason): `/api/prefs`, `pm prefs get`, `pm freeze status` | `test_prefs_value`, `test_plugin_setting` |
| `qa-bug-event-data-keys-not-masked` | P2 | event data masks values, not JSON keys: an AWS id used as a model option *name* is in `events.data` and `/api/events` (and the model) | `test_model_option_name` |
| `qa-bug-overmask-wrapped-base64` | P2 | **over-masking**: a 76-column wrapped base64 block (`base64 logo.png`) in agent task text is stored as `[masked]` | `OverMasking.test_b64_wrapped_76` |

The view **name** leak (`test_view_name`) is a comment on
`qa-bug-secret-in-saved-view`.

`pm doctor secrets` scans tasks (title, detail, notes, branch), comments,
sprint updates, triage, requests and their messages, sprint/squad goals,
project brief fields and events. It does **not** scan sprint names, views,
squad scope, models, prefs or slugs/labels, so it misses the P2 name/setting
leaks above (each bug says so).

`BoardInChrome.test_no_leak_in_the_dom` is an expected failure while any of
these is open; `test_no_unknown_leak_in_the_dom` must pass (no key outside
the list above reaches the DOM).

## Not leaks (checked, by design)

- What the user types on the board or in a terminal is stored as typed
  (with the warning), by design; only its events are masked.
- HTML-escaped (`sk&#45;ant&#45;...`), base64-wrapped and Cyrillic
  look-alike (`AKIА...`) keys are stored as written: they are not the
  key, and nothing decodes them (the board renders text, never HTML: no
  `innerHTML` with task text).
- A squad name holding a key is slugified (lowercased, `_` to `-`): the key
  does not survive. A view name over 64 characters is refused (a shorter
  one leaks, see above).
- `pm plugin add` refuses agents (installed as the user here); the agent
  then runs the plugin's own command (`pm freeze on --reason`).
- A task made from a leaky template (`pm task add --template`) stores the
  body masked; only the template listing shows it.
- Commit bodies are not shown anywhere. A worker printing a 28-character
  run of its model's stored key (file secret store, no known prefix) is
  masked in every view (`stored-model-key`); the key itself is only in
  `secrets.json`.
- Option *names* that look like a secret are refused by `pm model add`; an
  AWS-id-shaped name is accepted (`model-option-name`, see the table).

## Not covered / caveats

- A squad lead's log was written by hand (no lead was launched); `pm squad
  logs` and `ps` read it as they read a real one.
- Codex / claude runners were not launched; the `command` runner's plain
  log covers the plain-text path, the JSONL file covers Claude Code's shape.
- Keys in error messages that echo the agent's own argument (e.g. an
  unknown sprint name) were not tracked: not stored, and the agent's
  transcript (where it would land) is masked.
- Real phones/touch were not used; the 390 px board was read in Chrome.
- The flaky-test triage filer (`pmtool/flaky.py`, test output into triage)
  was not driven; it goes through `triage.add_item` (masked) but cuts the
  detail before the bump (`detail[:MAX_BODY]`).
- Observation filed to triage (#48): an agent that calls the board API
  directly (any local client can set `Origin`) has its text stored as the
  user's, unmasked.
- The Chrome pass in the unittest runs on a copy of the plants (the
  `board_pages_qa` harness DB), not on the CLI world; both are planted by
  the same functions.

## Test results

`python3 -m unittest discover -s tests/qa -t . -p test_security_s11.py` on
`41ed064` + this branch: **150 tests, OK (expected failures=33)**, 425 s,
Chrome found (headless). The 33 expected failures are the 30 leak plants,
the over-masking sample, the `doctor --fix` bytes check and
`BoardInChrome.test_no_leak_in_the_dom`; each names its bug
(`KNOWN` / `OVERMASK_KNOWN` in the module, or a comment).
`test_no_unknown_leak_in_the_dom` passes: no key outside the filed bugs
reaches the DOM.

`pm test` on the branch: **PASS** (compile, changelog, logo, tests,
smoke), 113.9 s.

## Re-running

```sh
python3 -m unittest discover -s tests/qa -t . -p test_security_s11.py
python3 scripts/qa/s11_secrets_lib.py --md      # the leak table (temp env)
python3 scripts/qa/s11_secrets_browser.py DIR   # Chrome pass + shots
```
