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
| M2 | task **titles, details, notes** (`pm task add/update`, `--append-notes`, `pm task move --note/--append-note`) | **pass** | 8 paths x 8 variants, plus 23 variants in task detail (see the table) |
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
| D3 | `--fix` backs up and masks | see below | backup made and holds the secrets (documented); rows masked; re-scan finds 0 |

## Leak table (path x variant)

TABLE

Chrome (DOM, attributes, inputs, AX tree; 59 pages and sheets): the keys
found are exactly those of rows marked LEAK whose value the board renders:
`branch-name` (card branch chip, every page), `slug`, `label` and
`sprint-name` (cards, pickers, every page), `commit-subject` and
`worker-commit` (Code section of the detail sheet), `model-id` (Settings,
Models), and the task-detail gaps (`detail-aws-ini`, `detail-url-*`,
`detail-env-password`, `detail-json-password`, `detail-stripe`,
`detail-glpat`, `detail-zwsp`) and transcript gaps (`jl-aws`, `jl-dburl`,
`tx-url-userpass`) in their sheets/viewers. No masked key appears in any
attribute, tooltip, input value or AX name.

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
- Commit bodies are not shown anywhere; the model's stored key (file
  secret store) never appears.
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

## Re-running

```sh
python3 -m unittest discover -s tests/qa -t . -p test_security_s11.py
python3 scripts/qa/s11_secrets_lib.py --md      # the leak table (temp env)
python3 scripts/qa/s11_secrets_browser.py DIR   # Chrome pass + shots
```
