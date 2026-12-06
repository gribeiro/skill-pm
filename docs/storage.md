# Storage for the board features (migration v7)

Migration v7 (the 7th entry of `db.MIGRATIONS`) adds every table the queued
board features need, so **a feature adds no migration of its own**: it
uses the module listed for its table. If a feature needs a schema change
after all, it appends v8; it never edits v7.

## Conventions

- Every function takes an open `conn` (from `db.connect()`) first, as the
  functions in `pmtool/db.py` do, and returns plain dicts.
- Bad input raises `ValueError` (the CLI exits 2, the server answers 400);
  a missing project, task or row raises `KeyError` (exit 2, 404). Ids of
  comments, views, sprint updates and requests are scoped: a function takes
  the project too, and an id from another project is a `KeyError`.
- Every write logs an event (`db._log`) in the same transaction; a write
  that changes nothing logs nothing. Global rows (global prefs, models) log
  under project `""`, so they don't show in a project's feed. Each event
  kind has a sentence in `static/feed.js` or is registered quiet with
  `eventKind(k, { quiet: true })` (`static/feed-quiet.js`: `pref_*`,
  `inbox_*`, `favourite_move`, no feed row and no refetch; a test checks
  this), and a kind
  logged with a task id that changes only that task is in `TASK_KINDS` in
  `static/poll.js` (the board then refetches just that task).
- Limits (`pmtool/storage.py`): bodies 16 KiB of text (a request's reply
  32 KiB), JSON values 16 KiB, names 64 characters. Text is stripped;
  control characters other than newline and tab are refused.
- Free text is masked for secrets before it is stored
  (`pmtool/text_mask.py`): every function that writes text a person or an
  agent typed takes `writer=` (`text_mask.AGENT`, the default for None:
  masked; `text_mask.USER`: stored as typed, for what the user typed on
  the board), and `db._log` masks every event's data. The board's API
  routes pass `text_mask.USER`, so they are for the user only: every write
  needs the page token (`X-PM-Token`, handed out only in the served page;
  `README.md`, Security), which keeps agents that call the API with `curl`
  from having their text stored as the user's. Agents write through `pm`.
  Reading the token out of the page gets around this on purpose; the token
  is a guard against accidents, like the masking itself. A new writing
  function in these modules needs an entry in `text_mask.WRITERS` saying
  how it masks (`tests/test_text_mask.py` checks).
- Every column of every table is classified in `pmtool/secret_columns.py`
  (`tests/test_secret_columns.py` fails for a column that isn't, so a
  migration that adds one must say how it is covered):
  - **text**: masked when written, as above; event data and pref values
    are masked whoever writes them (settings are never secrets). JSON is
    masked value by value, dict keys included.
  - **identifier**: slugs, labels, branch names (`tasks.branch`,
    `projects.base`), sprint, squad, view, model and project names, squad
    scope globs, view definitions, model ids, base URLs, key variables,
    runners and options, pref keys, session ids (`squads.lead_session`,
    `requests.session_id`: `text_mask.check_session_id` also refuses
    anything not shaped like an id). A project name is checked when it is
    created and when `pm project rename` gives it. A secret in one is
    **refused** for
    every writer (`text_mask.check_identifier`, a `ValueError`: "this
    slug looks like it contains a secret (AWS key id), so it was not
    saved: choose one without it"; the message never shows the value; a
    400 on the board). Identifiers also catch a lowercased AWS key id.
    Changing an identifier silently would break what refers to it.
  - **opaque**: ids, enums, timestamps, numbers, flags, `models.key_hint`.
  - **external** (`secret_columns.EXTERNAL`): commit subjects read from
    git (the git links' Code section, `pm review`'s commit list) and the
    branch names `pm orient` lists are masked when read: git history can't be rewritten; so are task
    template files (description, title prefix, body), which an agent can
    write in the repo.
- Both maskers share the rules in `pmtool/mask_rules.py`: prefixed
  provider keys (Anthropic `sk-ant-`, OpenAI `sk-`/`sk-proj-`, GitHub
  `ghp_`/`gho_`/`ghu_`/`ghs_`/`ghr_`/`github_pat_`, GitLab `glpat-`,
  `gldt-`, `glrt-`, `glptt-` and the other `gl*-` tokens, Stripe
  `sk_live_`/`rk_live_`/`sk_test_` and `whsec_` webhook secrets (also
  Svix's, in base64), Slack `xox?-`/`xapp-`/webhook
  URLs, Google `AIza`/`ya29.`, npm `npm_`, PyPI `pypi-AgE`, SendGrid
  `SG.`, Twilio `SK`+32 hex, DigitalOcean `dop_v1_`, Hugging Face `hf_`,
  AWS key ids), AWS secret access keys (40 base64 characters named
  `aws_secret_access_key` or within 300 characters of a key id), the
  password of a URL (`postgres://app:[masked]@db/app`: only the
  password, up to the first `@` followed by a host or a bracketed IPv6
  address, so an unencoded `/`, `@`, `#`, `?` or `]` in it is masked too;
  the user name may be empty, `redis://:pw@host`, or an e-mail address),
  `?token=`-style query values, `curl -u user:password`, `.netrc` lines
  (`login u password p`), `password=`/`secret:`/`"token": "..."`
  assignments whose value is a secret (12+ characters and not plainly
  something else: `mask_rules.secret_value`), in the forms `--password=v`,
  `--password v`, `-storepass v` (one dash), `name := v`,
  `'name' => 'v'`, `` name=`v` ``, aligned (`name:` and any number of
  blanks), `name<TAB>v`, a subscript (`os.environ["NAME"] = v`), a comma
  or a blank before a quoted value (`define('NAME', 'v')`,
  `#define NAME "v"`, `WITH PASSWORD 'v'`), `<password>v</password>` and
  `<add key="DbPassword" value="v"/>`, also inside escaped JSON
  (`{\"password\":\"v\"}`, up to 15 backslashes before a quote, four
  levels: a JSON string inside JSON, AWS `SecretString`). A quoted value is read to its closing quote,
  escapes honoured (`\"` inside `"..."` is part of it), so it may hold
  `&`, `;`, `,`, brackets or a blank (quoted words such as `"see the
  vault"` are kept); triple quotes, `r""`/`b''`/`f""`, `$'...'`,
  `@"..."` and `("...")` are quotes. Names hold `password`, `passwd`,
  `pwd`, `passphrase`, `pass` as a word of its own (`DB_PASS`, not
  `bypass`), `storepass`/`keypass`, `secret`, `token`, `credential`, or
  `api`/`access`/`private`/`secret`/`signing`/`encryption`/`master`/
  `client`/`app`/`license`/`deploy` + `key` (`api.key` too), with words
  before and after it joined by `_`, `.`, `-` or in camelCase, and a
  number after it (`PASSWORD2`, `passwordValue`, `apiKeyProd`). A value
  is judged as the second look reads it (an invisible character inside a
  date doesn't make it random). A secret: 12+ characters that are not
  plainly something else (`mask_rules.plain`; letters only in mixed case
  are a secret too), or random-looking: 12+ characters of three
  character classes, or letters with digits; not a path, a word, a dotted or `UPPER_CASE` name,
  `$VAR`, `<placeholder>`, an example word such as `changeme`, an ISO
  date or time, or a hex string under 16 (an abbreviated SHA). A hex
  string or UUID is masked only when the name ends with the secret word
  (`token: <sha>`, `api_key: <uuid>`), not when words after it say the
  name is about the secret (`secret_id`, `token_expires_at`,
  `tokenExpiresAt`, `token-refresh`, `password_hash`:
  `mask_rules.META_WORDS`); because
  agent text can't be recovered, that ambiguity is resolved towards
  keeping. Two private-key body lines alone are masked too.
  Each is checked against `tests/fixtures/task_text_sample.json` (real
  task text: nothing in it changes) and negative cases in
  `tests/test_mask_gaps.py`; `tests/test_mask_grammar.py` enumerates a
  grammar of names, forms, quoting and escaping, value shapes and
  invisible or control characters (about 22,000 combinations, every pair
  of choices covered) and checks each is masked or kept as the rules say.
- Before matching, a second look normalises the text: invisible
  characters are removed: every format character (zero-width spaces and
  joiners, soft hyphens, bidi marks, BOM), every Unicode
  Default_Ignorable_Code_Point (combining grapheme joiner, variation
  selectors, Hangul fillers, Mongolian selectors, tags...), every control
  character (C0, DEL and C1: NUL, BEL, ESC, NEL, CSI...) except the five
  that show as a blank or a line break (tab, LF, VT, FF, CR), and
  combining marks that sit on a key character (`a` + U+0301; a decomposed accent
  in ordinary text is kept); compatibility forms folded (NFKC: full-width
  letters), `\uXXXX`, `\xXX` and `%XX` escapes of key characters and
  quotes decoded, the HTML entities of quotes (`&quot;`, `&#34;`,
  `&#x22;`, `&apos;`, `&#39;`) read as quotes and backslash-newline
  continuations joined; what it finds is masked in the original text (the
  whole span, invisible characters included). Plain ASCII text with no
  escapes, no `&` and no control characters skips it. Both maskers stay
  linear (a 300 KB single token is a test).
- **The value after a secret's name** (`password=`, `--token v`,
  `<password>`, `curl -u user:`, `.netrc`, `-pVALUE`...) is read by one
  reader (`mask_rules.Values`), whatever the rule: a quoted value runs to
  its closing quote (escapes honoured, on its line, any length); an
  unquoted one to the next blank or line end (`.env`, YAML and
  `--password=` take `& , ; | ( ) < > { } [ ]` and quotes unquoted),
  before a following `&name=` or `;name=` that reads as the next
  setting (below), without the closing punctuation it ends on. It is
  judged on its first 256 characters, at the length it is written (a
  `%XX` or `\xXX` escape of a key character counts as written), and
  masked whole. `tests/test_mask_grammar.py` enumerates names x forms x
  quotes x values x insertions x contexts, URL passwords, provider keys
  joined to words, and usage errors.
- **What masking can't catch.** Masking is a safety net against
  accidents (an agent pasting what it read), not a barrier against an
  agent hiding a secret on purpose. What it promises, its documented
  limits with their measured rates, what it promises not to mask, what is
  out of scope (text the user types, files in the repo, git history, the
  hosts' own transcript files, `--json` output showing what is stored)
  and how a kept secret is judged are in **`docs/masking-contract.md`**;
  `tests/test_masking_contract.py` is its executable form. In short:
  every run of 16+ key characters the judge reads as generated is masked
  wherever it stands (`mask_rules.standing`); a value after a secret's
  name from 12 characters; hex, UUIDs and base64 by their context. The
  main limits are values under 12 after a name, runs under 16 or holding
  symbols with no name, bare hex, base64 (also of a key) and ids that
  look generated, which are masked rather than kept. `pm doctor secrets`
  finds what got in before (it scans text and identifier columns;
  `--fix` masks text and leaves identifiers, which it tells you to
  rename).
- Timestamps are UTC `YYYY-MM-DDTHH:MM:SSZ` (`db.now()`).
- `pm task drop` (`db.delete_task`) removes the task's comments, task
  favourites and inbox rows; its `task_delete` event counts them
  (`comments`, `favourites`, `inbox_items`).
- A write that depends on something it read first (a claim, a
  "only one may be active" rule, a list read and written back) runs the
  read and the write in one `db.write_tx`: next section.

## Where pm's files live

One install and one database serve every host (Claude Code, Codex,
Antigravity): the SkillPM home, `~/.skillpm`. No service runs in the
background; every `pm` process finds the home itself. Two older homes may
still exist: `~/.servicepm` (the home before the rename to SkillPM) and
the oldest, `~/.claude/pm` (inside Claude Code's folder). Until `pm home
migrate` moves the data, pm keeps using the older home that holds it; a
moved home is left as it was, with a `moved.json` pointer to the next and
a database that refuses writes.

```
~/.skillpm/
  app -> <your checkout>   install.sh's link: the one install (skills, bin/pm)
  pm.db                    the database (WAL: pm.db-wal, pm.db-shm)
  secrets.json             API keys when not in the Keychain (0600)
  serve.json, serve.log    the board server (pm serve)
  squads/ workers/ requests/   leads', workers' and the request assistant's state and logs
  transcripts/             archived run transcripts
  plugins/ plugin-data/    user plugins and their data
  templates/               your task templates
  backups/                 database copies (pm project rename)
  images/                  images on Needs-you questions and answers (the board, --image)
  merge-*.lock             merge locks
  migrated.json            written last by pm home migrate
  rolled-back-<time>/      what a rolled-back migration made (never deleted)
```

Worktrees are not here: they stay under `~/projects/.pm-worktrees/`.

### Resolution order

`pmtool/home.py` is the one resolver: `db.db_path()`, `paths.pm_home()`
(so `squad_runtime.state_dir()`, `server.state_dir()`, plugin folders,
templates, transcripts), the secrets store's choice of backend and plugin
trust's "real database" all go through `home.resolve()`. First match wins
(`tests/test_home.py`, `ResolveTest`; `tests/test_home_skillpm.py`,
`ResolveChainTest`):

1. `PM_DB`: the database file. The other files go in `PM_HOME` if set, else
   the database's folder (so a test's temp `PM_DB` keeps every file next to
   it, as before).
2. `PM_HOME`: the home, and the database `PM_HOME/pm.db`.
3. `~/.skillpm` when it holds `migrated.json` or `pm.db` (only the `app`
   link, a warning stamp or rolled-back folders: not a home yet).
4. Each older home, newest first (`~/.servicepm`, then `~/.claude/pm`):
   when it holds `moved.json`, the folder that names, following pointer
   after pointer (`home.follow`) to the newest; a pointer whose
   destination has no `migrated.json` yet is a migration in progress; a
   loop (only a hand edit makes one) raises `home.PointerLoop`. Else, when
   it holds `pm.db` or `migrated.json`, that older home itself.
5. `~/.skillpm`, for a fresh install.

So on a machine moved once already (`~/.claude/pm` frozen, pointing at
`~/.servicepm`), pm keeps using `~/.servicepm` until `pm home migrate`
moves it on; after that both older homes point on and pm uses
`~/.skillpm`. `pm home status [--json]` shows the answer and why
(`source`), the history of moves (each home's `migrated.json`: `history`)
and what to run next. The Keychain service stays `claude-pm`: it names no
path, so nothing in the Keychain moves; the Keychain is used for any of
`home.default_db_paths()` (each of the three homes' databases and every
`--to` destination a pointer names), the file backend for anything else,
as before. `secrets.json`, when there is one, is copied with its mode.

**Never two databases.** A migration in progress must not let one process
write to the old database and another to the new one:

- While the destination holds `migration.json` (the journal) and no
  `migrated.json`, or an older home's `moved.json` names a destination
  with no `migrated.json`, steps 3 and 4 raise `home.MigrationInProgress`:
  every command but `pm home` refuses with "a SkillPM home migration ...
  has started and not finished" and writes to neither side.
- `db.connect` refuses a database whose folder holds a `moved.json` naming
  it (`home.check_db_file`): `PM_DB` set to the old file, a squad lead or
  board started with it, gets `DatabaseMoved` ("was moved to ...", naming
  the newest home when the pointers go on). It also refuses the
  destination's database while the migration is unfinished (a journal and
  no marker), except in the migration's own process (the journal's
  `pid`): a resume copies the database again, so a write made there with
  `PM_DB` would be lost.
- The detached board server never hands over to a successor while its
  database is being moved or has been moved (`serve_handover.
  home_unsettled`); the successor would refuse it anyway. `pm home migrate`
  refuses while any board server runs, so this is a second line.
- An older `pm` knows none of this and can't follow a pointer, so the
  migration leaves the old database in place (an older pm would otherwise
  create a new empty one there) with triggers on every table that abort
  any write with "SkillPM moved this database to ...". SQLite checks the
  schema on every statement, so this stops connections opened before the
  migration too. Reads still work there (stale data); writes can't.
- The migration holds `BEGIN EXCLUSIVE` on the old database from before
  the journal is written until the triggers are committed, so a writer
  that resolved the old home just before waits, then hits the triggers.
- **Two migrations never both run.** A migration takes the migration lock
  (`flock` on `<dest>/.migration.lock`) and then the old database's
  `BEGIN EXCLUSIVE`, and only then makes its decisions: every check is
  made again under both locks, the journal is read after them, and
  nothing that decides whether to copy was read before. A second `pm home
  migrate` that passed its first checks while another was running and
  gets the locks after it finished finds the pointer saying `done` (or the
  marker, or the freeze) and refuses with exit 2: `nothing to migrate: the
  data has already moved to ~/.skillpm; nothing to do`, the message a
  moved home gets. Before this it ran the whole migration again and
  copied the frozen old database over the new one, losing everything
  written since (qa-bug-migrate-after-preflight-redoes-migration; two
  migrations started together did it in a fifth to a half of the rounds on a small home).
- **A rollback freezes the new database before it lets go of it.** It
  checks "nothing new" (below) under `BEGIN EXCLUSIVE` on the new
  database, writes its journal and sets the marker aside while holding
  it, then commits the same freeze triggers in that transaction, naming
  the old database ("SkillPM is rolling back the move of its data to this
  database ...: nothing was written here. The data is back in ... once
  the rollback finishes: run the command again"), and only then moves the
  files aside. Before this it rolled the transaction back first: a `pm`
  that had opened the new database before the journal existed, waiting on
  the busy timeout, committed in between, its write went into the copy set
  aside and it reported success
  (rollback-freeze-before-move-aside). Holding the lock across the move
  would not do: a rename leaves open files open (macOS and Linux alike),
  so that writer would commit into the moved file once the lock went,
  while the triggers are in the file itself and also stop a connection
  that writes later. Such a writer now gets exit 2 with the
  unfinished-migration refusal (the journal is still there when pm reports
  it) or, after the rollback, the freeze's words. The copy set aside stays
  frozen. A rollback killed or failing after the freeze leaves the journal:
  every command refuses, `pm home migrate` says "a `pm home migrate
  --rollback` ... stopped before it finished: run `pm home migrate
  --rollback` again to finish it" (the journal's `state` is
  `rolling_back`; it never copies forward over a database the rollback
  froze), and running the rollback again finishes it.
  The forward migration has no such gap: its `BEGIN EXCLUSIVE` on the old
  database is taken before its copy reads anything and the freeze is
  committed in that transaction, and the old file is never moved.
- **The refusal comes first.** While a migration is unfinished (or
  `PM_DB` names a moved database), a command that fails before it opens
  the database (argparse's usage error, or its own checks: `pm insights
  answer` with no `--file`/`--data`, `pm merge` with no slug) reports the
  home's refusal instead (`cli._unsettled_home`); `pm home` keeps its own
  errors.
- **A migration never replaces a live database**
  (`home_migrate.overwrite_problems`), whatever the checks said: before
  the journal, at the copy and right before `place_db` it refuses when the
  destination holds a `migrated.json`, when the journal there is not this
  run's (pid and start time), or when a `pm.db` is there that this
  migration did not place or that changed since: at `place_db` the journal
  records the row counts and SHA-256 of what it placed (`placing` before
  the rename, `placed` after), and a resume replaces only a file equal to
  one of them.

`tests/test_home.py`, `ConcurrentTest`, races writer processes against a
migration (each write lands in exactly one database and none is lost) and
checks that six processes started mid-migration all refuse.
`tests/test_home_migrate_races.py` holds a migration (or a rollback)
between its first checks and the lock while another runs to the end, then
writes, then lets it go on; starts two migrations together for 20 rounds;
and reaches the overwrite refusal with the checks bypassed.
`tests/test_home_rollback_freeze.py` holds a `pm task add` that opened the
database before a rollback (and before a migration) until the lock is
taken, so it writes while it is held; kills or fails a rollback after
`rb_frozen`, `rb_moved` and `rb_unfrozen`; and runs every command of the
parser with no arguments mid-migration (each must give the refusal).

A database or home on a network drive or in a file-sync folder (iCloud
Drive, Dropbox, OneDrive, Google Drive; by path, and on macOS by the
volume's `statfs` flags, on Linux by `/proc/self/mounts`) gets a warning
from `pm home status` and, once a day per folder (a `.location-warned`
stamp), from `db.connect` on stderr, never under `--json`; `pm home
migrate` refuses such a destination (`docs/db-spike.md`, follow-up 7).

### Which code may open the real database

**The rule, in one paragraph.** Only the installed app touches a real
home. A real home is `~/.skillpm`, the older `~/.servicepm` and
`~/.claude/pm` (kept until migrated) and a `pm home migrate --to`
destination (for `$HOME` and the password database's home), with
everything inside it at any depth: the database and its backups,
`serve.json`, `serve-running/`, `plugins/`, `squads/`, `workers/`,
`requests/`, `roadmap/`, logs, `secrets.json`, templates. The installed
app is the `pmtool` that `~/.skillpm/app` names (else the
`~/.servicepm/app` an install from before the rename left), by real path. Any other code (a worktree, a copy, another clone) is refused, with
exit 2, before it reads or writes anything there and before it stops,
signals or replaces a process recorded there (the board server, squad
leads, workers, the request assistant). The check sits where pm finds its
home, so no command can get around it. With no `app` link there is no
check. The one way past it is the user's own `PM_REAL_HOME_FROM_CHECKOUT`.

On 2026-11-28 a worker ran `cli.build_parser([], plugins=True)` from its
worktree with no `PM_DB`: building the parser read plugin state through
`db.connect`, which migrates, and the real database went to an unmerged
schema version. QA then found the same mistake beside the database
(Sprint 18): a worktree's `pm serve --ensure` wrote the real home's serve
records and replaced the user's board with its own code, `pm plugin
doctor` wrote `plugins/status.json`, and a database in `backups/` was
migrated. `pmtool/install_guard.py` closes the class:

- **One question, one place.** `install_guard.home_problem(path)`: is
  `path` inside an installed real home (`install_guard.real_homes()`, from
  `home.default_db_paths()`: `~/.skillpm`, `~/.servicepm`, `~/.claude/pm`
  and pointer destinations, each guarded by that user's newest app link,
  `home.app_link`: `~/.skillpm/app`, else the `~/.servicepm/app` an install
  from before the rename left; by real path and file identity, so a link, a
  hard link to a database or other letter case is found), and is the
  running code not that home's installed app
  (`install_guard.runs_installed_app(app)`)? It is asked by
  `install_guard.resolve()`, which `db.db_path()` and `paths.pm_home()` /
  `state_dir()` go through, and by `install_guard.check(path)` in every
  `db.connect` (and `pm home migrate`, which writes both homes) for a path
  given directly. Every state file is a path under the resolved home and
  every process pm signals is found through a record there or in the
  database, so the refusal comes first. `pm serve` resolves its home before
  it binds a port.
- **The board of another checkout.** `pm serve --ensure` from a checkout
  other than the one the recorded board runs from (`/api/info`'s `code`)
  reuses that board and says so on stderr (`other_checkout` in `--json`),
  instead of stopping it and starting its own code on the port: a
  worktree's `--ensure` on a shared temp database never puts unmerged code
  behind the board. To move the board: `pm serve --stop`, then `pm serve
  --ensure` from the checkout you want. A board too old to report `code`
  is restarted as before.
- **Across a move.** `pm home migrate` makes `~/.skillpm/app` point where
  `~/.servicepm/app` does (when it has none), so the same checkout is the
  installed app for all three homes before, during and after: the
  installed pm is refused mid-migration only by the migration ("has
  started and not finished"), never by the guard, and a copy is refused at
  every step (`tests/test_home_skillpm.py`, `GuardAcrossTheMoveTest`). A
  rollback leaves `~/.skillpm/app` (pm ignores it in a home with no data).
- **No `app` link, no check.** A fresh install before `install.sh`, a
  hand-made home and every test's temp home behave as before.
- **The message** (`install_guard.NotInstalledApp`, a ValueError: `pm`
  exits 2): for the home, `refusing to open your real pm database's home
  ~/.skillpm from code that is not the installed app: ...`; for the
  database, `refusing to open your real pm database ~/.skillpm/pm.db
  from code that is not the installed app (it would upgrade it from
  schema version X to Y): this pm runs from <checkout>/pmtool, and the
  installed app (~/.skillpm/app) is <install>/pmtool. ... export
  PM_DB="$(mktemp -d)/pm.db" (and PM_HOME next to it); or run the
  installed pm`. The upgrade clause appears only when the file's header
  says its version is lower.
- **The override.** `PM_REAL_HOME_FROM_CHECKOUT` set to the real path of
  the running checkout (the folder holding `pmtool`); any other value is
  refused, so it can't be set by accident or once for every checkout.
  Refused under an agent marker (`plugin_trust.agent_problem()`, as `pm
  plugin disable`); each use is said on stderr once per process and
  appended to `checkout-access.log` in that home.
- **Cost.** The answer is cached per process for the same path and
  environment: the first one pays a `realpath` and a `stat` per folder
  level, later ones a dict lookup (the board server connects per request).
- **A newer schema.** `db.connect` (and `db.migrate`) raise
  `db.SchemaTooNew` for a database whose `user_version` is above
  `len(MIGRATIONS)`, for any database, before switching it to WAL: a
  refusal writes nothing, not even the journal-mode bytes of the header. An upgrade never trips it: `git pull` or `pm merge` makes the
  code on disk at least as new as the database. A process started before
  the upgrade (a running board) is older than the database once a newer
  `pm` migrated it, and is refused until restarted.
- **Parse time opens nothing.** `cli._mount_plugins` reads plugin state
  only for a command line that runs a command or names one that isn't
  built in; `build_parser()`, `build_parser([])`, `pm`, `pm --help`, `pm
  --version`, help for a built-in command, `cli_index` and `import
  pmtool` open no database (`pm --help` therefore doesn't list plugin
  commands). `plugins.state.read` opens the database read-only
  (`mode=ro`), never migrates, and returns empty state when the guard
  refuses or the schema is newer; the command that then connects says why.
- **Tests.** `tests/__init__.py` gives a session started without
  `PM_DB`/`PM_HOME` (a module run by hand) a temp `HOME`, `PM_HOME` and
  `PM_DB`; `scripts/run_tests.py` sets the last two per child.
  `tests/test_install_guard.py` checks all of the above against a fake
  installed home; `tests/test_real_home_guard.py` runs every leaf command
  from a copy under an audit hook and fails if a write, a SQLite open, a
  signal to the recorded board or a `pm serve` start lands in the fake
  real home, or if any file there changes.

### Moving to the SkillPM home

`pm home migrate [--dry-run] [--to PATH] [--no-backups] [--rollback]`
(`pmtool/home_migrate.py`) moves the older home that holds the data
(`~/.servicepm`, or straight from `~/.claude/pm` when the data never moved)
to `~/.skillpm` (or `PATH`). A home reached through a `--to` pointer is not
offered a move. Checks first, all
read-only (nothing is written or logged until they pass, and every one
runs again under the locks, right before the journal is read; see "Two
migrations never both run" above): the data has not moved already (the
old home's `moved.json` says `done` or names another destination, the
destination's `migrated.json` is from this home, or the old database is
frozen: "nothing to migrate: the data has already moved to ..."); no
other `pm home migrate` or rollback holds the destination's migration
lock (so `--dry-run` says so instead of offering to resume a run that is
alive); no `pm serve` alive on the old home, whether
recorded in `serve.json` (`--ensure`) or started in a terminal; no squad
lead, `pm worker` run or request assistant alive, no merge lock held; the
destination empty (the installer's `app` link, rolled-back folders,
`serve-running/` and a `migration.json.tmp-<pid>` / `migrated.json.tmp-<pid>`
/ `moved.json.tmp-<pid>` whose process is gone don't count; the run removes
those temp files once it holds the migration lock) or holding this
migration's journal, not in or around the old home, not on a network drive
or in a sync folder; free space for the copy plus 10 % and 16 MB. Then,
each step recorded in the journal:

| step | does |
|---|---|
| `lock` | the migration lock, then `BEGIN EXCLUSIVE` on the old database (2 s, else "another pm process is writing"); then every check again |
| `journal` | `migration.json` in the destination, `moved.json` (`migrating`) in the old home |
| `copy_db` | SQLite backup API from a read snapshot to `pm.db.partial` |
| `verify` | `integrity_check`, `user_version`, rows and SHA-256 per table equal the source |
| `copy_files` | every other entry of the old home: `secrets.json` with its mode, `backups/` unless `--no-backups`; not `serve.json`, `serve.log`, `serve-running/`, lock or temp files, nor what an earlier migration left there (its `migrated.json`, a journal, `rolled-back-*/`, `pm.db.partial`). The `app` link is not copied: when the destination has none, `<dest>/app` is made with the same target |
| `rewrite` | on the copy only, one transaction: stored paths into the old home (below), a `home_migrate` event; then the row count and SHA-256 of every table (`digests`, for the rollback check); then the copied `.json` state files (top level and in folders) and transcript-archive headers |
| `place_db` | `pm.db.partial` renamed to `pm.db` |
| `freeze` | the old database's write-refusing triggers, committed (the lock ends) |
| `marker` | `migrated.json`, atomically (temp file, fsync, rename): pm now uses the new home |
| `done` | `moved.json` says `done`; the journal is removed |

Stored paths: every text column of every table is scanned for the old
home (as given and with symlinks resolved). A JSON value (`events.data`:
`run_start`'s `transcript`, `brief_file`, `exit_file`; `run_transcript`'s
`archive`; `project_rename`'s and `pm doctor`'s `backup` and `journal`;
`prefs.value`: the plugin enable records' `path`; `models.options`) has
each string that is a path under the old home rewritten; a value that is
a whole path is rewritten; a mention inside free text (task notes,
comments, bodies) is left as written and counted in the dry run.
`worktree` paths point under `~/projects/.pm-worktrees`, not the home, and
are unchanged.

An interrupted migration (killed or failed after any step) resumes with
`pm home migrate` (it copies again from the untouched old database; after
`marker` it only finishes step 10, since pm may have written to the new
one) or is undone with `pm home migrate --rollback`: the journal is written
first, the marker set aside, the entries the migration created moved into
`<dest>/rolled-back-<time>/` (never deleted), the triggers dropped, the
pointer removed and the journal last. A finished migration can be rolled
back the same way while the new database has nothing new; after that it
refuses. The rollback reads the journal, the marker, the pointer and the
freeze again once it holds the migration lock, and checks that they name
these two homes: a rollback that decided before a resume finished (and
pm wrote to the new home) refuses over those writes instead of moving the
live database aside, and one that decided before another rollback
finished finds "there is no migration ... to roll back" instead of
failing half-way with a journal left behind. `--rollback --dry-run` runs
the same checks read-only and says `Would refuse:` (exit 1) when the real
one would. `FaultTest` kills the process after every step
(`PM_HOME_MIGRATE_FAULT=<step>:kill`, tests only) and checks both.

**What "nothing new" means** (`pmtool/home_guards.py`). The rollback moves
the new database aside, so anything written there since the migration
would be lost from what pm uses. Under `BEGIN EXCLUSIVE` on the new
database it refuses when there are events newer than the migration's own,
and then when any table's row count or SHA-256 differs from the marker's
`digests`: that catches writes that log no event (a `prefs` launch claim
left behind, a row written by a script or an older pm), whose loss the
event check alone missed (qa-bug-rollback-drops-non-event-writes). The
one exception is liveness rows, `LIVENESS_TABLES`: today only
`host_sessions`, the heartbeats each host session's `pm` command writes
(never an event, by design, see `docs/hosts.md`). They say only that a
session was alive at some time; the role itself (`pm_roles`) logs events
and is covered by the first check. Losing them loses no user data and the
next `pm` command a host session runs writes them again, so the rollback
goes ahead, drops them and prints `Not carried back: ...` naming the table
and its row counts. A marker written before this rule (no `digests`) is
compared by row count per table, so an update without an event is not
seen there; an insert or delete is. A table added or removed since (a
newer pm's schema change) counts as a change.

**A board server on the home** (`pmtool/serve_presence.py`). `serve.json`
records only the `--ensure` server, so a `pm serve` started in a terminal
was not seen and the migration went ahead under it
(qa-bug-migrate-misses-foreground-pm-serve). Every board server, either
way it was started, now holds an exclusive `flock` on
`<home>/serve-running/<pid>.json` (its pid, URL, port and database) while
it runs. The check counts a file only while its lock is held, so a server
killed with SIGKILL or SIGTERM leaves a file that never blocks; a clean stop
(Ctrl-C) removes it and the next server to start removes leftovers. The
refusal names the pid and address: stop it with Ctrl-C in its terminal or
`kill <pid>`. A server from before this change holds no record and is seen
only through `serve.json`.

## Making a claim atomic

Several processes write to one database at once: the PM, workers, squad
leads, the request assistant, the board server, plugin hooks. Python's
`sqlite3` starts a transaction only at the first INSERT/UPDATE/DELETE, so a
function that reads a row, decides, and then writes in `with conn:` can be
overtaken between the read and the write. Two processes then both "win":
the spike (`docs/db-spike.md`, "Atomic claims") had more than one winner
in 95 of 100 rounds with 6 racers. Postgres at READ COMMITTED would have
the same bug.

`db.write_tx(conn)` is the only way to write a claim:

- It runs `BEGIN IMMEDIATE`, so the write lock is held (waiting up to the
  busy timeout) **before** the block reads anything. It commits when the
  block ends and rolls back when it raises.
- Nesting: inside a transaction that is already open (an outer `write_tx`,
  or one the caller began) the block is a savepoint of it. An error rolls
  back only the block's writes, and the outermost transaction commits.
  On a `db.connect()` connection (`db.Connection`), a `with conn:` block
  inside a `write_tx` is a savepoint too, so store functions that commit
  in `with conn:` (`db.log_event`, `db.add_task`, ...) can be called
  inside one and stay part of it. On a plain `sqlite3.connect()`
  connection they would commit early: use `db.connect()`.
- `@db.atomic` runs a whole `fn(conn, ...)` in one.
- Keep the block short and local: no subprocesses, network or slow file
  work, and no second connection that writes, which would wait on this
  one's lock. Do the slow work (masking big text, hashing, spawning)
  before it.

The pattern:

```python
with db.write_tx(conn):
    n = conn.execute(
        "UPDATE hosts SET role = 'pm', updated = ? WHERE project = ?"
        " AND role IS NULL", (db.now(), project)).rowcount
    # or: INSERT ... ON CONFLICT (key) DO UPDATE ... WHERE <still free>
    if n != 1:
        raise db.Conflict("someone else holds it")   # or return False
    db._log(conn, project, "pm_claim", None, {...})  # only on a win
```

1. Make the write conditional on the state you expect (`WHERE status =
   'backlog'`, `WHERE role IS NULL`, `ON CONFLICT ... DO UPDATE ...
   WHERE`), or read the row inside the block and check it there.
2. Check `rowcount` (or the re-read) to know whether you won.
3. Log the event inside the block, and only on a win: a losing racer
   logs nothing.

`db.update_task(..., expect_status="backlog")` is this pattern for a task:
it changes the task only if its status is still the expected one, and
raises `db.Conflict` (a `ValueError`: `pm` exits 2, the board answers 400)
with nothing written otherwise. `runs.start_run` and `runs.finish_run`
check for an open run inside one, so of two concurrent `pm run start` on a
task one starts the run and the other is refused.
`tests/test_db_atomic.py` races 12 processes for 100 rounds: one winner of
each per round, and one `run_start` and one `status` event per task.

Read-then-write paths and what was done about each (the audit of task `db-atomic-writes`):

| Path | Verdict |
|---|---|
| `db.update_task` | Converted: re-reads and compares inside `write_tx` (the event's `from` is the row it replaced); `expect_status=` makes it a claim. A no-op still takes no lock. |
| `runs.start_run`, `runs.finish_run` | Converted: open-run check and write in one `write_tx` (a forced start's abandon and start commit together). |
| `db.start_sprint`, `close_sprint`, `add_sprint` | Converted (`@db.atomic`): only one sprint can become active; a sprint is closed (carried tasks, retro, event) once; the name-clash check holds. |
| `triage.accept`, `decline`, `duplicate`, `snooze`, `reopen` | Converted (`@db.atomic`): two accepts made two tasks from one item; two declines or duplicates logged twice (and added the comment twice). |
| `ranking.move` | Converted: ranks are read and written under one lock, so two moves can't slot into the same gap. `place_new` already runs after its INSERT, inside `add_task`'s transaction. |
| `requests_store.update_request` | Converted (`@db.atomic`): the change set and its event are computed from the row under the lock. |
| `assistant.record_result`, `pm request close` | Converted: `task_slugs` is read, extended and written back in one `write_tx`, so a result and a close at once keep both lists of tasks. |
| `assistant.reconcile` | Converted, with a file lock: its "run ended" state is in a JSON file, so the check and the settle run under an `flock` on the request's `<id>.lock` (and the in-process lock). When the board and a `pm request` command notice the same end, one records it (one failure message, one nudge) and the other finds it settled by another process. |
| `assistant.answer`, `retry`, `undo`, `record_questions` | Left: `answer`, `retry` and `undo` are board-only and serialised by the server's in-process lock; `record_questions` is called only by the request's own assistant session, one call at a time. |
| `prefs.set_pref` | Converted (`@db.atomic`): two equal sets logged two `pref_set`. `unset_pref` is one `DELETE` with `rowcount`: already atomic. |
| plugin enable/disable (`plugins/state.py`) | Converted: the enabled records and disabled lists are JSON read-modify-writes; two at once lost one. |
| `squad_runtime._mark_exited` (`squad_exit`) | Converted: a claim on "still running this lead pid", so two processes noticing a dead lead log one `squad_exit`, and a lead launched meanwhile is not marked stopped. `squad_stop` always writes, as before. |
| `pm squad launch` / `resume`, `pm worker launch` | Converted, with a "starting" claim (`pmtool/launch_claim.py`): a write lock can't be held across a spawn, so after the "already running" check a launch writes a claim in one `write_tx` (a `prefs` row `launch.squad.<name>` or `launch.worker.<slug>`, no event), only if no fresh claim is held and no lead or run was recorded since it looked. The loser exits 2 naming the holder's pid, before it builds a brief, creates a worktree or logs anything; the winner spawns, records and releases (also on failure). A claim whose process died, or older than 120 s, is stale and replaced, unless its holder is the same live process on this host (pid and `ps` start time, `pstart`): a machine sleep moves the wall clock while the launch is frozen. The refusal names the holder's pid and when it claimed (its age by the wall clock and, from the claim's `awake` reading of a clock that stops in sleep, in awake time); a claim held 5 minutes or more of awake time by that live process is stuck: the refusal (CLI, the board's start answer, the thread's failed-wake notice) gives its command line and `kill PID`, and `pm recover` lists it (`pmtool/launch_claim.py` `LONG_S`). `ps` is never asked under the write lock: `launch_claim.look` asks before it, and `launch_claim.judged` decides inside it with that answer only while the claim's token is unchanged (else by its pid alone, and never calls it stuck). `tests/test_launch_claim.py` races 12 processes on the claim and 6 real `pm` launches of one squad and one worker. |
| `pm merge`, the merge train, squad merges | Safe: every merge holds the `flock` merge lock on its target ref (`merge_train.merge_lock`), and the train re-checks each branch in git under it; marking a merged task `done` twice logs nothing the second time. |
| `squads.add_squad`, `db.add_task`, `kb` entries | Safe: a duplicate name or slug fails on the table's unique key (`IntegrityError` or the explicit check, both a `ValueError` or `sqlite3.Error`, nothing written). |
| `kb.add_attempt` numbering | Safe: the number is computed inside the one `INSERT ... SELECT COALESCE(MAX(seq), 0) + 1`; a single statement holds the write lock from its read to its write, and `UNIQUE (entry_id, seq)` backs it up. |
| `hosts.claim`, `hosts.release` (v14) | Built so: the role is read and written in one `write_tx`, the write conditional on the holder read (`ON CONFLICT (project) DO NOTHING`, `UPDATE ... WHERE session_id = ?`), events only on a win. `tests/test_hosts_race.py` races 12 processes for a free role and for a stale one: one winner per round. The heartbeat (`hosts.touch`) is one upsert that decides nothing, with a 200 ms busy cap. |
| `routing.add_rule`, `update_rule`, `remove_rule`, `move_rule` (v15) | Built so: each reads the project's rules and renumbers them inside one `write_tx`, so two edits at once never leave two rules with one number. |
| `squads.update_squad`, `comments`, `views`, `inbox`, `milestones`, `sprint_updates` | Left: last write wins on the fields given, which is what an edit means; nothing there is a claim. |

## Connection settings

`db.connect` sets these on every connection (`tests/test_db_contention.py`
reads them back):

| Setting | Value | Why |
|---|---|---|
| `journal_mode` | `WAL` | Readers (the board's poll) never block the writer and the writer never blocks them; the spike measured 2.4 to 3.6 times the throughput of the rollback journal. It is stored in the file. |
| busy timeout | `db.BUSY_TIMEOUT_S` = 10 s | How long a write waits for the write lock before `database is locked`. Writers collide constantly (the spike counted 8k to 34k collisions in 8 s with the timeout at 0) and 10 s absorbs all of them; 1 s already let some through with 24 writers. |
| `synchronous` | `NORMAL`, only when the journal is WAL | With WAL, NORMAL can lose the last commits on a power cut but can't corrupt the file, and it skips an fsync per commit. Without WAL (an in-memory database, a file system that refuses WAL) it stays at the default, FULL, where NORMAL would not be safe. |
| `foreign_keys` | `ON` | The schema's `REFERENCES ... ON DELETE CASCADE` only work with it. |
| isolation | Python's default (a deferred `BEGIN` before the first write) | Not changed globally: `db.write_tx` takes the lock early where a write depends on a read (previous section). |
| `PRAGMA optimize` | `db.optimize(conn)`: `analysis_limit = 400`, `optimize = 0x10002`, busy timeout 100 ms | Keeps the query planner's statistics fresh: it runs `ANALYZE` (sampling 400 rows per index, a few ms) only on tables whose statistics are missing or stale, usually nothing. The board server runs it on a request's connection as it closes, once an hour of the server's life (`db.OPTIMIZE_EVERY_S`; the first hour is skipped, so short-lived test servers never do). It never raises, never waits more than 100 ms for the lock, and is skipped inside a transaction. `pm` commands don't run it: each is short and many run at once. |

Measured with `scripts/spike/db_bench.py contend --writers 12 --seconds 8`
(a polling board server alongside), 3 runs each, interleaved, on a machine
at load average 40 to 46 on 10 cores: before (main: synchronous FULL, no
`write_tx`) 518 / 458 / 276 writes/s, p95 97 / 135 / 211 ms; the new
`write_tx` code with the old pragmas (`--variant current`) 418 / 448 /
419 writes/s, p95 137 / 121 / 149 ms; everything as shipped now
(`--variant shipped`) 523 / 400 / 296 writes/s, p95 126 / 150 / 204 ms.
No busy errors in any run. As in the spike, the differences are inside the
machine's noise: neither `synchronous = NORMAL` nor `BEGIN IMMEDIATE` in
`update_task` shows a separable effect here. NORMAL is kept for the fewer
fsyncs, which matter more on slower disks than this one.

## Reading many tasks

The board's refresh, `/api/squads`, `pm status`, `pm next` and `pm task
list` read every task of a project. They take a fixed number of SQL
statements whatever the number of tasks (task `db-batch-task-reads`;
`docs/db-spike.md`, follow-ups 3 to 5):

- `db.list_tasks` reads the rows, then the deps, sub-tasks and relations
  of all of them in one query each (`db._task_dicts`,
  `relations.decorate_many`): four statements, where it took three per
  task. Ids go in as one parameter, `x IN (SELECT value FROM
  json_each(?))` (`db.id_list`, `db.IN_IDS`), so there is no limit on how
  many.
- `db.ready_tasks(..., tasks=)` reuses dicts the caller already has, and
  the integration-branch check (`db.waiting_on_integration`) is three
  queries for all the tasks (`db._integration_waits`).
- Archived tasks are only counted where they are left out
  (`archive.unarchived`: their ids and done times, never their deps or
  links). The board fetches them once per scope (`archived=only`) and
  again only when `archived_sig` (`/api/tasks?sig=1`,
  `archive.signature`) changes; each refresh asks for `archived=0`.
- **One snapshot.** `db.read_tx(conn)` wraps several reads in a deferred
  `BEGIN`: under WAL every SELECT in it sees the database as of its first
  read, so a write committed between two of them (a status move between
  reading the tasks and reading their deps) is seen entirely or not at
  all. It takes no lock and never blocks a writer. Inside a transaction
  that is already open it does nothing. `list_tasks` and `get_task` use
  it, and so do the routes and commands above around all their reads.
  Keep writes out of it.
- Don't add a query per task to these paths: compute what you need for
  all the tasks at once. `tests/test_batch_reads.py` counts the
  statements on a board of 50 and of 200 tasks and fails, naming the
  query that repeated, when a call takes more for the bigger board (or
  the refresh more than 15).

Index v13, `idx_events_kind (project, kind, id)`, serves the reads of one
kind of event: `db.push_paused` (two probes of it), `db.status_history`,
`archive.last_done`, the squad-integration check and the Activity feed's
first page. It costs about 10 µs more per event insert (42 to 52 µs per
insert and commit, measured on the 10× copy).

## Tables and modules

| feature | table(s) | module |
|---|---|---|
| task comments | `comments` | `pmtool/comments.py` |
| sprint updates | `sprint_updates` | `pmtool/sprint_updates.py` |
| saved views, favourites | `views`, `favourites` | `pmtool/views.py` |
| inbox | `inbox_state`, `inbox_seen` | `pmtool/inbox.py` |
| board display options, Settings page | `prefs` | `pmtool/prefs.py` (+ `GET`/`PUT /api/prefs`, `pm prefs`) |
| auto-archive | `projects.archive_after_days` | `db.upsert_project(conn, name, archive_after_days=N)` |
| worker-model registry | `models` | `pmtool/models.py` |
| Ask the PM | `requests`, `request_messages` | `pmtool/requests_store.py` |
| sub-tasks and links (v8) | `tasks.parent`, `task_relations` | `pmtool/relations.py` (`set_parent`, `relate`, `unrelate`; `db.delete_task` makes sub-tasks top level) |
| triage queue (v9) | `triage` | `pmtool/triage.py` (`add_item`, `list_items`, `accept`, `decline`, `duplicate`, `snooze`, `reopen`; `db.delete_task` clears items' links to the task, counted as `triage_items`) |
| manual order (v10) | `tasks.rank` | `pmtool/ranking.py` (`move`, `move_before`, `move_after`, `move_to_top`, `move_to_bottom`; a REAL per project, midpoint inserts, a rebalance when a gap gets too small; `db.add_task` puts a new task at the bottom of its priority group) |
| knowledge base (v12) | `kb_entries`, `kb_attempts`, `kb_outcomes`, `kb_links`, `kb_history` | `pmtool/kb.py` (see below; design in `docs/kb/design.md`) |
| host sessions and the PM role (v14) | `host_sessions`, `pm_roles` (+ prefs `hosts.preferred_pm`, `hosts.connected_minutes`, `hosts.pm_stale_minutes`) | `pmtool/hosts.py` (`detect`, `touch`, `claim`, `release`, `status`, `settings`, `set_settings`; the PM-only gate in `pmtool/pm_gate.py`; design in `docs/hosts.md`) |
| model routing (v15) | `tasks.model`, `tasks.size`, `route_rules` | `pmtool/routing.py` (`add_rule`, `update_rule`, `remove_rule`, `move_rule`, `list_rules`, `decide`, `annotate`, `route_task`; design in `docs/routing.md`) |
| roadmap (v16) | `roadmaps`, `roadmap_messages`, `roadmap_items` | `pmtool/roadmap.py` (`view`, `set_vision`, `say`, `ask`, `answer`, `add_item`, `update_item`, `move_item`, `remove_item`, `restore_item`, `approve`, `unapprove`, `mark_planned`, `approved_items`, `caller`, `check`; the contract in `docs/roadmap.md`) |
| squad threads (v17) | `squad_messages`, `squad_reads` | `pmtool/squad_messages.py` (`view`, `say`, `ask`, `answer`, `mark_read`, `unread`, `summary`, `needs_you`, `for_prompt`, `caller`, `check`; the contract in `docs/squad-messages.md`) |
| insights (v18) | `insight_runs`, `insights`, `insight_reactions` | `pmtool/insights_store.py` (`start_run`, `set_activity`, `update_run`, `finish_run`, `fail_run`, `clean_insight`, `verify`, `add_insight`, `refuse_insight`, `add_reaction`, `show`, `current`, `history`, `dismissed_keys`, `list_runs`, `get_run`, `get_insight`, `caller`, `check`; the contract in `docs/insights-store.md`) |
| insight questions (v19) | `insight_questions` | `pmtool/insights_ask.py` (`add_question`, `can_ask`, `set_session`, `record`, `fail_question`, `clean_answer`, `verify`, `refuse_answer`, `store_answer`, `answer`, `read_shape`, `earlier`, `thread`, `running`, `get_question`; the session: `pmtool/insights_ask_run.py`; the contract in `docs/insights-store.md`, section 14) |
| event host sessions (v20) | `events.host_session` | `pmtool/event_host.py` (`writer`, filled by `db._log` for every event: `<host>:<id>` with ids cut to 8 characters, `<host>:<parent>/<id>` for a sub-agent, NULL for the user, the board and pm's own agents; `parse`; design in `docs/hosts.md`, "Events name their host session") |
| images on Needs-you questions and answers (v21) | `images` (+ files `<pm home>/images/<id>.<ext>`) | `pmtool/images.py` (see below; design in `docs/spikes/needs-you-images.md`) |
| hidden projects (v22) | `projects.hidden` | `db.upsert_project(conn, name, hidden=True)`, `db.hidden_projects`; the rules in `pmtool/project_hidden.py` (see "Hidden projects" below) |
| Skill board saved jobs and run history (v23) | `skill_jobs`, `skill_runs` | `pmtool/skills.py` (see below) |
| Saved job schedules (v25) | `skill_scheduler`, `skill_schedules`, `skill_schedule_attempts`, `skill_schedule_deleted_spend` | `pmtool/skill_schedules.py` (see below) |
| Saved job sources (v26) | `skill_sources`, `skill_source_approvals`, `skill_job_sources`, `skill_source_outputs`, `skill_source_undos` | `pmtool/skill_sources.py` (see below) |
| milestones (v11) | `milestones`, `sprints.milestone_id` | `pmtool/milestones.py` (`add_milestone`, `update_milestone`, `close_milestone`, `reopen_milestone`, `remove_milestone`, `move_milestone`, `set_sprint_milestone`; reads `list_milestones`, `get_milestone`, `progress(conn, project, name=None)`; removing one sets its sprints' `milestone_id` to NULL) |

### `comments`: `pmtool/comments.py`

`id`, `task_id` (FK `tasks`, cascades), `author` (`you`/`pm`/`worker`),
`body`, `created`, `edited` (NULL until edited). Index `(task_id, id)`.

- `add_comment(conn, project, slug, body, author="you")`
- `get_comment(conn, project, comment_id)`, `list_comments(conn, project, slug)` (oldest first)
- `comment_counts(conn, project)` -> `{slug: n}` for card badges
- `edit_comment(conn, project, comment_id, body)`, `delete_comment(conn, project, comment_id)`
- Events (on the task): `comment_add`, `comment_edit`, `comment_delete`.

### `sprint_updates`: `pmtool/sprint_updates.py`

`id`, `project`, `sprint` (FK `sprints(project, name)`, follows renames and
deletes), `health` (`on-track`/`at-risk`/`off-track`), `body` (may be
empty), `author` (`you`/`pm`/`worker`), `created`.

- `add_sprint_update(conn, project, sprint, health, body="", author="pm")`
- `get_sprint_update`, `list_sprint_updates(conn, project, sprint=None)` (newest first), `latest_sprint_update(conn, project, sprint)` (or None)
- `delete_sprint_update(conn, project, update_id)`
- Events: `sprint_update`, `sprint_update_delete`.

### `views` and `favourites`: `pmtool/views.py`

`views`: `id`, `project`, `name` (unique per project), `definition` (JSON
object), `position`, `created`, `updated`. A definition's keys are
`VIEW_KEYS`: `q`, `pri`, `owner`, `status` (lists of those values), `labels`,
`sprint`, `squad`, `sort`, `group`, `needs_you`, and for the board's saved
views `display` (the display options object, `static/display.js` shape v1),
`show_closed` and `running` (bools); `clean_definition()` validates them. To
add a key, extend `VIEW_KEYS` and `clean_definition`. The built-in views'
names (`BUILTIN_NAMES`: All tasks, Needs me, Running now, Recently done)
can't be taken by a saved view.

`favourites`: `project`, `kind` (`task`/`view`), `ref` (task slug or view
id as text), `position`, `created`; the hidden `task_id` / `view_id`
columns are foreign keys, so favourites go with their task or view.

- `add_view(conn, project, name, definition, position=None)`, `update_view(conn, project, view_id, name=None, definition=None, position=None)`, `delete_view`
- `get_view(conn, project, view_id)`, `find_view(conn, project, name)`, `list_views(conn, project)`
- `add_favourite(conn, project, kind, ref, position=None)` (again: moves it), `remove_favourite`, `is_favourite`, `list_favourites(conn, project)`
- `reorder_views(conn, project, ids)`, `reorder_favourites(conn, project, [(kind, ref)])`: positions 1..n in that order
- HTTP (`pmtool/routes/views.py`): `GET|POST /api/views/<project>`, `PUT|DELETE /api/views/<project>/<id>`, `PUT /api/views/<project>/order`; `GET|POST /api/favourites/<project>`, `DELETE /api/favourites/<project>/<kind>/<ref>`, `PUT /api/favourites/<project>/order`. CLI: `pm view list|show|add|delete`.
- Events: `view_add`, `view_update`, `view_delete`, `favourite_add`, `favourite_move`, `favourite_remove`.

### `inbox_state` and `inbox_seen`: `pmtool/inbox.py`

The inbox computes its items itself (from tasks and events); the tables keep
only what the user did. `inbox_state`: `project`, `item_key`, `task_id`,
`read_at`, `snoozed_until`, `updated`; `inbox_seen`: `project`,
`last_seen`, `last_event_id`.

`item_key` is the feature's stable id of an item: up to 200 characters, no
spaces. **Start keys about a task with `task:<slug>`** (for example
`task:fix-login:review`): the row is then linked to that task and is
deleted with it. Other keys (`event:1234`, `sprint:S3:update`) are not
linked to anything.

- `mark_read(conn, project, key, read=True)`, `snooze(conn, project, key, until)` (`None` un-snoozes), `clear_item`
- `get_item(conn, project, key)`, `inbox_state(conn, project)` -> `{project, last_seen, last_event_id, items: {key: {...}}}`
- `set_last_seen(conn, project, event_id=None)` (default: the newest event)
- The items are computed by `pmtool/inbox_feed.py` (`build`, `inbox`; `set_read` moves `read_at` on when a read item got a newer event; `snooze(..., until_change=True)` stores `9999-12-31T23:59:59Z`, and any newer event of the item's task brings it back). Keys in use: `task:<slug>`, `request:<id>`, `push`, `squad:<name>`, `event:<id>`, and the sprint roll-ups of merged tasks `sprint:<name>:merged` (whitespace in the name as `_`), `nosprint:merged`, `sprints:earlier:merged` (a merged task still read under its `task:<slug>` key counts as read in its roll-up; marking a roll-up unread clears those too).
- Events: `inbox_read`, `inbox_unread`, `inbox_snooze`, `inbox_clear`, `inbox_seen`. These are logged too, so ignore `inbox_*` kinds when counting what's new.

### `prefs`: `pmtool/prefs.py`

`scope` (`global`/`project`), `project` (`""` for global), `key`
(`[a-z0-9._-]{1,64}`), `value` (JSON, not `null`, at most 16 KiB),
`updated`. A project pref overrides the global one with the same key.
Namespace keys by feature (`board.density`, `board.card.fields`,
`settings.<name>`).

- `set_pref(conn, scope, key, value, project=None)` (`value=None` deletes), `unset_pref`
- `get_pref(conn, key, project=None, default=None)` (merged), `get_prefs(conn, project=None)` (merged dict), `list_prefs(conn, scope, project=None)` (one layer), `prefs_view(conn, project=None)`
- HTTP: `GET /api/prefs?project=` returns `prefs_view`: `{project, global, overrides, prefs}`. `PUT /api/prefs` with `{scope, project?, key, value}` sets or deletes one pref (`value: null`) and returns the same payload. Both have the server's write guards (Host, Origin, the page token, JSON content type, 64 KiB body).
- CLI: `pm prefs get [KEY]`, `pm prefs set KEY VALUE`, `pm prefs unset KEY` (`--global` for global prefs).
- Events: `pref_set` (with the value when it is at most 200 bytes, else `bytes`), `pref_unset`.
- Keys in use: `board.display` (object), project-scoped, or global for the board's "All projects" view (a project without its own uses the global one): the board's display options, written by `static/display.js`; its JSON shape (version 1: `layout`, `group`, `showEmpty`, `order`, `dir`, `density`, `fields`) is documented at the top of that file and read back with `getDisplay()` / `setDisplay()`.
- Keys in use: `qa.enabled` (bool) and `qa.squad` (squad name), project-scoped, written by `pm project set --qa/--no-qa/--qa-squad` (`pmtool/qa.py`); the QA scope is the squad's own `scope`.

### `models`: `pmtool/models.py`

`name` (PK; what `worker_model` holds), `provider`
(`anthropic`/`openai`/`openai-compatible`/`command`), `model_id`,
`base_url`, `api_key_env` (optional env var name), `runner` (a runner
kind: `agent` = the Agent tool's `model` parameter; `claude`, `codex`,
`command` = how `pm worker launch` runs it; `""` = by provider, see
`pmtool/worker_runtime.py`), `options` (JSON object; for `pm worker`:
`command` argv template, `stdin`, `env`, `allow`, `format`), `enabled`,
`has_key`, `key_hint` (at most 4 characters, enforced by a CHECK),
`created`, `updated`.

**No column holds an API key.** The secret store (task `model-registry`)
keeps the key; it calls `set_key_state(conn, name, has_key, key_hint)`
with the key's last 4 characters. Seeded: `opus`, `sonnet`, `haiku` (provider
`anthropic`, runner `agent`), plus any other `worker_model` in use when the
DB was upgraded.

- `add_model(conn, name, provider, model_id="", **fields)`, `update_model(conn, name, **fields)` (`FIELDS`), `delete_model(conn, name)`: refused (ValueError) while a project or squad uses it as `worker_model`
- `get_model(conn, name)` (or None), `list_models(conn, enabled=None)`, `model_users(conn, name)` -> `{projects, squads}`
- Events (project `""`): `model_add`, `model_update`, `model_key` (never the hint), `model_delete`.
- `db.check_worker_model(value, conn)` requires an enabled registered model (when the DB has the table); `db.upsert_project` and `squads.add_squad`/`update_squad` call it. Disabling a model in use is refused like deleting it.

#### API keys: `pmtool/secrets_store.py` and `pmtool/model_registry.py`

Keys live outside the DB, in one of two backends with the same interface
(`set_key`, `get_key`, `has_key`, `delete_key`, `backend_name`), picked by
`secrets_store.get_backend(db_path)`:

- **keychain** (macOS, default for the default DB): generic password, service `claude-pm`, account = model name, through `/usr/bin/security`. Stored with `security -i` and the `add-generic-password` command on stdin, so the key is never in argv; read with `find-generic-password -w` (key on a pipe).
- **file** (`PM_SECRETS=file`, non-macOS, or any non-default `PM_DB`): `secrets.json` next to the DB, `{"version": 1, "keys": {name: key}}`, 0600, written atomically under an `flock` (`secrets.json.lock`); a too-open file gets a warning on read.

Use `model_registry`, not the backends, so `has_key`/`key_hint` stay in step:

- **`model_registry.resolve_key(conn, name) -> str | None`**: the key to use for a model: the env var named by `api_key_env` if set and non-empty, else the stored key, else None (KeyError for an unknown model). Pass it to a child process through its environment, never argv, and never log it.
- `set_key(conn, name, key)`, `clear_key(conn, name)`, `remove(conn, name)` (deletes the key too), `add`/`update`/`set_enabled` (presets; option names that look like secrets are refused), `test_model(conn, name, timeout=None)`, `worker_model_error(conn, value)`.
- Nothing here returns, logs or raises a key; provider error text is redacted (`secrets_store.redact`).

### `requests` and `request_messages`: `pmtool/requests_store.py`

`requests`: `id`, `project`, `body` (the opening message), `status`
(`new`/`working`/`answered`/`planned`/`declined`), `reply`, `task_slugs`
(JSON list, at most 50, not checked against tasks), `session_id`, `pid`,
`cost_usd`, `created`, `updated`. `request_messages`: `id`, `request_id`
(FK, cascades), `author` (`you`/`assistant`/`pm`), `body`, `created`.

- `add_request(conn, project, body)`, `update_request(conn, project, request_id, **fields)` (`FIELDS`), `delete_request`
- `get_request(conn, project, request_id, messages=False)`, `list_requests(conn, project, status=None)` (newest first)
- `add_message(conn, project, request_id, body, author="you", writer=None, via=None)` (`via="close"`: `pm request close`'s note, left out of the Activity feed and the Inbox), `list_messages(conn, project, request_id)`
- Events: `request_add`, `request_update`, `request_message`, `request_delete`.
- Waiting on the PM, computed from these rows (`pmtool/request_waiting.py`): `waiting_ids(conn, project)` (`{id: since}`: status not `working`/`declined` and no `pm` message newer than every other message), `is_waiting(req, msgs)`.

### `images`: `pmtool/images.py` (v21)

One row per image file `<pm home>/images/<id>.<ext>` (folder 0700, files
0600; `<pm home>` is `paths.pm_home()`, so no path is stored and `pm home
migrate` copies the folder as it is). `id` is `secrets.token_hex(16)`;
`ext` comes from the checked `type` (`png`, `jpeg` as `jpg`, `webp`,
`gif`), never from an uploaded name. Columns: `id`, `project` (FK,
cascades), `type`, `bytes`, `width`, `height`, `sha256` (the ETag; the
same bytes twice in one draft are refused), `author`
(`you`/`pm`/`lead`/`assistant`), `state` (`draft`/`attached`),
`draft_key` (`task:SLUG`, `squad:NAME`, `request:ID`; NULL once
attached), `owner` (`task_ask`, `task_answer`, `squad_question`,
`squad_answer`, `request_question`, `request_answer`), `task_id` (FK,
cascades; set on a task item's drafts too), `event_id` (no FK: events
are history), `squad_message_id`, `request_message_id` (FKs, cascade),
`position` (0-based order in its question or answer), `created`,
`attached`, `removed` (set by `pm image prune` when the file is deleted;
the row stays). No free text.

- Accepted by content only: `check(data, name="This file")` -> `(type, width, height)` or `Refused` (a ValueError with `.status`): PNG, JPEG, WebP, GIF by their first bytes, the size from the header (nothing decoded); SVG refused by name; at most `MAX_BYTES` (8 MB), `MAX_SIDE` (16384) a side, `MAX_PIXELS` (40,000,000); `MAX_COUNT` (6) per question or answer; `PROJECT_MAX_BYTES` (512 MB) per project, rows not `removed`.
- Files: `write_file(data, name, conn=None)` -> `{id, type, width, height, bytes, sha256}` (checked, `.tmp-<id>` with `O_EXCL` 0600, fsync, renamed; always pass `conn`), `discard(info)`, `path_of(row)`, `read_file(row)` (None when missing; never follows a symlink), `folder()`, `ensure_folder()`.
- The home guard: `home_matches(conn)` / `check_home(conn)`: a write or a delete of a file is refused (`Refused`, 409) unless the open database is the one in `paths.pm_home()`, so a test or a copy with `PM_DB` elsewhere never touches another home's images; the sweep then counts nothing (`checked: false`) and `pm gc` says so.
- Writes: `add_draft(conn, project, key, data, author="you", name=...)` (the board's upload: the key is checked cheaply, `check_key`, never through `needs_ask.items`), `add_attached(conn, project, info, author, owner, position=0, task_id=None, event_id=None, squad_message_id=None, request_message_id=None)`, `attach_drafts(conn, project, key, ids, owner, ...)`, `to_drafts(conn, project, event_id, key)` (Undo), `remove_draft(conn, project, id)` (refuses an attached one), `prune(conn, project, older_than, apply=False)`.
- Reads: `get`, `drafts(conn, project, key)`, `of_event`, `of_squad_message`, `of_request_message`, `list_images`, `project_bytes`, `where(conn, row)`; shapes `board_shape(row)` (a URL, never a path) and `agent_shape(row)` (a path, never a URL).
- Files are never unlinked inside a transaction. `sweep(conn, apply=True)` removes a `<32 hex>.<ext>` file older than 10 minutes with no row, a `.tmp-*` file older than an hour and every draft older than 24 hours (row, then file), never another name and never a file with a row; it runs on every upload, when `pm serve` starts and in `pm gc --apply` (plain `pm gc` counts it).
- `db.delete_task` deletes the task's rows (`task_delete` counts them as `images`); a squad, request, squad message or project deleted takes its rows by cascade; the sweep takes the files. `pm project rename` rewrites `project` and `task_id` only (no file moves). pm's database backups hold the rows, not the files.
- Events: `image_add` `{id, type, bytes, key}`, `image_remove` `{id, key}`, `image_prune` `{count, bytes, older_than}`; `gc` gains `images: {orphans, drafts, bytes, removed, checked}`; `task_ask`, `task_answer` and the squad and request message events gain `images: [id]` when they carry some, `task_answer_undo` `images: N`.
- Built on it: `pmtool/question_images.py` (`--image` on the three ask commands, the path rules), `pmtool/answer_images.py` (an answer's images: board drafts and terminal files, tied to a task answer's event, a squad answer message or a request answers message), `pmtool/image_delivery.py` (the agent shape with absolute paths, the lines and the sentence agents read). The user-facing rules: `docs/needs-you.md`, section 6.

### Hidden projects: `projects.hidden` (v22)

`0` (shown, the default) or `1`: the project is left out of the board's
Project picker and of what All projects adds up or lists (lanes, Needs
you, inbox, activity). Display only: its tasks, sprints, runs and knowledge
base are untouched, its PM and workers keep running and every `pm` command
works on it by name; `pm project list` marks it `(hidden)`. It is a field
of `pm project set` (`--hidden/--no-hidden`) and `POST /api/projects/<name>`
(`{hidden}`), logged as a `project` event like the others. Only the user
changes it: the CLI refuses agents and a process without a terminal
(`pmtool/project_hidden.py`), and the board's write needs the page token.
On the page, `static/projects-shown.js` is the one filter; on the server,
`GET /api/needs` without a project and `GET /api/events?hidden=0` leave
hidden projects out.

### `milestones`: `pmtool/milestones.py` (v11)

`id`, `project` (FK, cascades), `name` (unique per project; whitespace
collapsed, at most 80 characters, not `-`/`none`/`all`/`*`, no slug clash
with another), `goal`, `target` (`YYYY-MM-DD` or NULL), `status`
(`open`/`closed`), `position`, `created`, `updated`, `closed`.
`sprints.milestone_id` (FK, `ON DELETE SET NULL`) puts a sprint in at most
one milestone; sprint rows carry it as `milestone_id`.

- `add_milestone(conn, project, name, goal="", target=None, writer=None)`, `update_milestone(conn, project, name, new_name=None, goal=None, target=..., writer=None)` (adds `changed`)
- `close_milestone(conn, project, name, force=False)` (ValueError while a sprint of it is open, unless `force`), `reopen_milestone`, `remove_milestone` (detaches its sprints)
- `move_milestone(conn, project, name, before=None, after=None, top=False, bottom=False)`: exactly one; rewrites the project's `position`s 1..n (open milestones still list first); adds `moved` (False: already there, nothing written)
- `set_sprint_milestone(conn, project, sprint, milestone)` (`None`: no milestone; a closed milestone takes no new sprint)
- Reads: `get_milestone(conn, project, name)` (then case-insensitive), `get_by_id`, `list_milestones(conn, project, status=None)` (open first, by position), `milestone_of(conn, project, sprint)`, `progress(conn, project, name=None)` (each milestone plus `sprints`, `sprint_counts`, `tasks` `{done, total, duplicates}` counted as `pm stats` does, `ratio`, `days_left`, `overdue`), `progress_of_sprint`.
- Events: `milestone_add`, `milestone_update`, `milestone_close`, `milestone_reopen`, `milestone_remove`, `milestone_move` (`{milestone, before|after|top|bottom, position}`), `sprint_milestone` (data names milestones and sprints by name).

### `kb_*`: `pmtool/kb.py` (v12)

`kb_entries` (`project` FK cascades; `slug` unique per project, the task
slug rules; `kind` `problem`/`page`; `title`, `summary`, `body`, `tags` a
JSON list; `removed` a timestamp or NULL), `kb_attempts` (`entry_id`,
`seq` 1..n per entry, `change`, `rationale`, `predicted`, `files` a JSON
list), `kb_outcomes` (`attempt_id`, `status`
`worked`/`failed`/`mixed`/`unknown`, `observed`, `corrects`: the outcome
it corrects; a partial unique index allows one uncorrected outcome per
attempt), `kb_links` (`entry_id`, `task` slug), `kb_history` (`entry_id`,
`action` add/edit/remove/restore/link/unlink, `before`, `after` JSON).
Attempts, outcomes and history rows carry provenance: `writer`, `author`,
`host`, `task`, `run`, `model`, `commit_sha`, `created`. Attempts and
outcomes are append-only: no function updates them.

- `add_entry(conn, project, slug, title, kind="problem", summary="", body="", tags=(), tasks=(), writer=None, prov=None)`, `edit_entry(conn, project, slug, title=None, summary=None, body=None, kind=None, add_tags=(), remove_tags=(), writer=None, prov=None)` (adds `changed`)
- `add_attempt(conn, project, slug, change, rationale="", predicted="", files=(), outcome=None, observed="", writer=None, prov=None)`, `record_outcome(conn, project, slug, attempt, status, observed="", correct=False, writer=None, prov=None)` (once; `correct` adds a correction)
- `link_task`, `unlink_task(conn, project, slug, task, writer=None, prov=None)`
- The user only (`kb.NotYours`, a ValueError, for an agent): `remove_entry`, `restore_entry`, `purge_entry` (a removed entry, for good)
- `provenance(conn, project, writer=None, author=None, task=None, run=None, model=None, commit=None)` builds `prov` from the arguments and the worker variables, validated; `enabled(conn, project)` / `off_reason(...)`: the built-in plugin `kb` is on for the project
- Reads: `get_entry(conn, project, slug, with_history=False)`, `list_entries(conn, project, kind=None, tag=None, task=None, removed=False)`, `search(conn, project, query, kind=None, limit=20)`, `history`, `entry_markdown(entry, history=False, brief=False)` (`brief`: a long page in its brief form, `brief_body(body)`), `export_markdown(conn, project, slugs=None, history=False)`
- Sizes: a body holds `MAX_TEXT` (16,384) characters, a page's `MAX_PAGE_BODY` (48,000; `max_body(kind)`)
- Spike results (`pmtool/kb_spike.py`, through `add_entry`/`edit_entry`/`link_task`): `save(conn, project, task, text, path, sha, decision_text=None, entry=None, writer=None, author=None, run=None, dry_run=False, force=False)`, `sync(conn, project, task, root, revs, ...)`, `after_finish(ctx, task, revs, data, lines)` (`pm merge`, `pm task move ... done`)
- Events: `kb_add`, `kb_edit`, `kb_attempt`, `kb_outcome`, `kb_link`, `kb_unlink`, `kb_remove`, `kb_restore`, `kb_purge` (no task id; data has `entry`, `author`, `writer`)

### Skill board saved jobs (v23)

`skill_jobs` stores one definition per project and slug. It holds a title,
description, instructions, JSON arrays of allowed commands and relative read
and write folders, optional registry model and spend limit in US cents, time
limit in minutes, revision and creation, update and deletion timestamps. A
soft deletion leaves the slug and definition reserved. Built-in definitions
also record the preset key, version and SHA-256 of the shipped recipe fields
(excluding slug and model). A packaged preset is read at revision 0 until its
first write. New packaged versions are applied on write for unchanged,
undeleted recipes, preserving model selection and run history.

`skill_runs` holds the saved job ID and revision, definition and model snapshot,
state and reason, start, update and end timestamps, segment, runtime state,
question, answer, result and usage. The composite foreign key ties a run to a
job in the same project. A partial unique index permits one starting, running,
waiting or stopping run per job. Project rename refuses while such a run
exists. Project deletion cascades through definitions and their runs. The
event index covers valid JSON events with integer `skill_run` attribution.
Its predicate is `CASE WHEN json_valid(data) THEN json_type(data,
'$.skill_run') = 'integer' END`, which leaves malformed legacy events out
of the index. The migration creates the tables and indexes without
backfilling rows.

Definition changes log quiet `skill_job_add`, `skill_job_edit`,
`skill_job_copy` and `skill_job_delete` events with `{slug, revision}`.

Runs (`pmtool/skill_runtime.py`, docs/skill-board.md) keep `runtime_json`
as `{nonce, token_hash, wrapper_pid, wrapper_start, elapsed_seconds,
commands, mutations, argument_bytes, finish, staged, root, diagnostic}`:
the token's SHA-256 only, never the token; `root` is the project folder
found at start (where `skill export` writes); `diagnostic` the masked last
error line of a failed runner. Run events are quiet `skill_run_start`,
`skill_run_running`, `skill_run_question`, `skill_run_answer`,
`skill_run_stopping` and `skill_run_end` with `{skill_run, skill_segment,
slug, state, reason}`, and `skill_export` with `{path}`. Every event a run's
pm commands log carries integer `skill_run` and `skill_segment`, set only
by `db.attributed`; a caller's own values for them are dropped.

### Saved job schedules (v25)

The migration seeds only the `skill_scheduler` singleton. It stores the
global pause, timer lifecycle fields, scan cursor, daily cap (500 US cents
initially) and UTC budget-day high-water mark. Public status derives its
effective day, charge total and outstanding reservations without writing.
The timer token digest, scan cursor and activation timestamp stay private.

`skill_schedules` holds one row per job ID. It stores a canonical JSON
rule, its revision and generation, the approved job revision, state,
a pending skip, failure count and timestamp, interval anchor, and clock
and event cursors. Time fields are UTC Unix seconds. A new rule starts
paused. Job reads expose `schedule` and `schedule_revision`, using null
and revision 0 for a job with no row. Removal clears the public schedule
and keeps its revision for recreation. An active rule whose approval lags
the effective job revision reads as `review`. Calendar due times are
derived from the cursor and current zone data. Intervals cache the next
due time and preserve their anchor when resumed. Resume moves clock
cursors forward and discards events already committed in the project.

`skill_schedule_attempts` stores the schedule revision and generation at
claim time, source, due time, event ID and captured trigger JSON, observed
time, outcome, reason, optional unique run ID, admission day, reserved
cents and nullable charged cents. History is newest first by attempt ID
and survives schedule removal. A run read projects
`schedule_trigger` from its snapshot as `{attempt, source, due_utc,
event_id, event}` or null. A project's jobs scope schedule and
history reads. Physical project, job and run deletion retain current-day
charges in `skill_schedule_deleted_spend`, keyed by UTC admission day.
SQLite refuses deletion of open runs or unsettled reservations and drops
older deleted spend when the stored budget day advances. Soft job
deletion disables its schedule in the same transaction and preserves
its attempts.

Schedule changes log quiet `skill_schedule_change` events with
`{job_id, revision, attempt, outcome}`, with null attempt and outcome.
Global edits log one change per project with a schedule, with null job_id.

### Saved job sources (v26)

`skill_sources` holds installation-wide names, kinds, content, validated
folder scope, proposed and approved digests, pause and check status.
Removal reserves the ID and clears scope configuration. Adding the source
again creates a new ID. `skill_source_approvals` records each digest,
approver, originating project and task, acknowledgements, check counts
and approval time. The global `skill_source_change` event has an empty
payload. Program versions live under `<PM_HOME>/sources` for the default
database and in `sources/` beside a non-default database. Source credential
values live in the named secret store. Program configuration can retain key
names for retrying removal.

`skill_job_sources` holds explicit grants in the same transaction as the
job revision. Copies start with no grants. Job deletion removes grants and
project rename updates their project key. A removed grant remains on
the job until edited so it stays unavailable to run. The migration also
creates `skill_source_outputs` for provenance receipts and
`skill_source_undos` for an undo receipt per run.

## Not here

- HTTP endpoints other than `/api/prefs`, and the feature CLI commands
  (`pm task comment`, `pm view`, `pm inbox`, `pm model`, `pm request`,
  `pm sprint update`): each feature adds its own.
- Export/import: `pm board export|import` was removed (see the
  CHANGELOG), and there is no other export, so the new tables have none.
