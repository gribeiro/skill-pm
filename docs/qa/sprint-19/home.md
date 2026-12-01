# QA Sprint 19: the SkillPM home, the real-home guard fixes, pm update and the release script

Task `qa-s19-home`, testing on **main 9716bdb** against fake homes, temp
clones and temp origins only:

- `skillpm-home` (2ed3399), `qa-bug-migrate-after-preflight-redoes-migration`
  (6b42f34), `rollback-freeze-before-move-aside` (5590d24);
- `fix-s18-real-home-guard` (47db96b) and its bugs
  `qa-bug-checkout-plugin-doctor-writes-real-home`,
  `qa-bug-guard-misses-real-home-subfolders`,
  `qa-bug-checkout-serve-writes-real-home`,
  `qa-bug-newer-schema-db-switched-to-wal`, and `serve-ensure-from-worktree`;
- new: `pm-update-command` (9716bdb, `pmtool/update.py`) and `release-tags`
  (1e301de, `scripts/release.py`).

Summary: every done definition re-tested holds. **No P0 or P1**: no
non-installed copy reached a fake real home by any way tried, and no data
was lost. Three P2 bugs filed, two triage items.

- Tests: `tests/qa/test_home_s19.py`, 47 tests, **OK, 3 expected failures** (each names its bug), about 24 minutes on a loaded machine.
  Run: `python3 -m unittest tests.qa.test_home_s19` (from the checkout).
- Helpers: `scripts/qa/s19_home_lib.py` (`HomeBox`: temp HOME with data in
  `~/.servicepm`; `UpdateWorld`: a temp bare origin, a source clone making
  annotated `v70.x` tags and the install, a clone linked from a fake
  `~/.skillpm/app`; `ReleaseClone`: a temp clone of main with a temp bare
  origin; `fingerprint`), `scripts/qa/s19_rollback_hold.py` (holds a
  rollback under `BEGIN EXCLUSIVE` right after its "nothing written"
  check). Built on `s18_guard_lib.py` (fake installed home, non-installed
  copies, snapshots) and `s15_standalone_lib.py` (temp HOME, kill/gate
  runner, install.sh stubs).
- Evidence rows: the module appends one JSON line per check to
  `$QA_S19_EVIDENCE` when set; the tables below are from that run.

## Update 2026-12-01 (qa-s19-land-what-is-done, squad/qa merged)

The three P2 bugs below were fixed on main on 2026-11-30: their
expected-failure marks are removed and the three tests pass
(`SettingsDataApi.test_api_home_offers_the_move_ensure_board`,
`StorageDocs.test_guard_rule_paragraph_names_the_skillpm_home`,
`ReleaseCheckRecordRace.test_concurrent_record_pass`). Intended changes
followed: `UpdateRefusals.test_tag_not_on_the_default_branch` now expects
`pm update --check` to exit 0 and print "Ignored v70.5.0 on origin"
(a243193, merged at 0dcb760); `InstallScript.test_uninstall_from_another_checkout`
expects the app link kept and a "Left ..." line (0dcb760). install.sh needs
`--force` in a linked worktree (0dcb760): `s14_hosts_lib` and
`s15_standalone_lib` pass `tests/install_flags.py`'s flags, loaded by path
(importing the `tests` package gave the kill/hold helper scripts a temp
`PM_DB`/`PM_HOME`, and `pm home migrate` then refused, which failed
`RollbackFreeze` and the gated migrate test). `test_hosts_s14` pins
install.sh's new usage line ("... --uninstall or --force"). `pm update`
being PM-only (b0cbe49) changed nothing here: every update test runs
with no agent markers, as the user at a terminal.

Results: `test_home_s19` full module 47 tests, 45 pass and 2 fail (the
helper import above); after the fix `RollbackFreeze`, the gated migrate
test and `InstallScript` 6 OK, so all 47 pass with no expected failures; `test_hosts_s14` 29 OK; `test_standalone_s15` Install*,
HomeKills, HomeRaces 26 OK.

## Safety

- Every child environment passes `s18_guard_lib.guard` (or the s15 guard):
  `HOME`, `PM_DB`, `PM_HOME`, `TMPDIR` inside a temp root, nothing resolving
  into the real `~/.skillpm`, `~/.servicepm` or `~/.claude/pm` (found from
  the password database), `PM_SECRETS=file`, `PM_INSIGHTS_AUTO=0`,
  `PM_CLAUDE_BIN` a missing file, host markers removed. The one deliberate
  marker, `PM_AGENT=1`, is added after the guard for the override test.
- pm update: the install, its origin and every checkout it acts on are
  asserted inside the temp root before each run (`UpdateWorld.check_safe`);
  `install.sh` there is a stub that only appends to `$HOME/install-ran.log`.
  Release tags are `v70.x` (never a real version).
- scripts/release.py: only in a temp clone whose `origin` was removed and
  replaced by a temp bare repository before anything ran (asserted on every
  call); `ReleaseClone.release` refuses any run without `--dry-run` or
  `--suggest`; `RELEASE_CHECK_CMD=true`. Nothing was committed, tagged or
  pushed by the script; the refusal setups changed only the temp clone and
  the temp bare (a local tag, a `git fetch` into the bare).
- install.sh: stub `mkdir`/`ln`/`mv`/`rm` first in PATH (kb
  conv-test-installers-with-stubs), each refusing a path outside the temp
  root; `refused()` was empty in every run.
- Servers only on random free ports (never 8765), stopped in cleanup.
- The real home, the live board, the Keychain and the real `claude` were
  never touched; the real store only through `pm` for this task, the kb and
  the bug and triage filings.

## Results per task

| task | done definition point | result | test(s) |
|---|---|---|---|
| skillpm-home | fresh install uses `~/.skillpm` | pass | `SkillpmHome.test_fresh_install_uses_skillpm` |
| skillpm-home | data only in `~/.servicepm` keeps working, status offers the move | pass | `test_data_only_in_servicepm_keeps_working` |
| skillpm-home | dry run prints the plan, changes nothing | pass | `test_dry_run_prints_the_plan_and_changes_nothing` |
| skillpm-home | migrate, status prints `~/.skillpm`, rollback puts it back | pass | `test_migrate_status_and_rollback` |
| skillpm-home | interrupted migrate (killed after copy_files, rewrite, place_db, freeze), resumed or rolled back | pass | `test_interrupted_migration_resumes_or_rolls_back` |
| skillpm-home | straight from `~/.claude/pm` | pass | `test_straight_from_claude_pm` |
| skillpm-home | both homes present; `~/.skillpm` empty but for its app link | pass | `test_both_homes_present`, `test_empty_skillpm_folder_counts_as_empty` |
| skillpm-home | a home on a synced folder still warns | pass | `test_synced_folder_still_warns` |
| skillpm-home | guard refuses a real database in each of the three homes | pass | `GuardInEachHome.test_each_home_each_way` |
| skillpm-home | install.sh and `--uninstall` with stubs | pass | `InstallScript.*` |
| skillpm-home | Settings > Data (`/api/home`) offers the move | **fail** under `pm serve --ensure` (P2 `qa-bug-board-data-says-pm-db-set-under-ensure`); pass with a foreground `pm serve` | `SettingsDataApi.*` |
| skillpm-home | docs say `.skillpm` | **fail** in docs/storage.md's one-paragraph rule (P2 `qa-bug-storage-doc-guard-rule-names-servicepm`); README.md, README_AGENTS.md, CONTRIBUTING.md, SKILL.md fine | `StorageDocs.*` |
| qa-bug-migrate-after-preflight-redoes-migration | a migrate gated after its checks refuses after another finished; the task written in between stays | pass (from `~/.servicepm`) | `test_migrate_checked_before_another_finished_refuses`, `test_two_migrations_at_once` |
| rollback-freeze-before-move-aside | a writer held across the rollback never commits into the moved-aside copy | pass | `RollbackFreeze.*` |
| rollback-freeze-before-move-aside | `pm insights answer` with no arguments says the unfinished migration | pass | `test_interrupted_migration_resumes_or_rolls_back` |
| fix-s18-real-home-guard | the three P0s and the P1 below | pass | below |
| qa-bug-checkout-plugin-doctor-writes-real-home | plugin doctor from a copy writes nothing | pass | `GuardInEachHome` |
| qa-bug-guard-misses-real-home-subfolders | `backups/pm-old.db`, `PM_HOME` = a subfolder, in all three homes | pass | `GuardInEachHome` |
| qa-bug-checkout-serve-writes-real-home | foreground and `--ensure` from a copy write nothing; the installed board keeps its pid | pass | `ServeFromACopy.*` |
| qa-bug-newer-schema-db-switched-to-wal | newer rollback-journal database refused byte for byte (installed and copy) | pass | `NewerSchema.*` |
| serve-ensure-from-worktree | `--ensure` from a worktree reuses the board, which keeps following its checkout | pass | `EnsureFromAnotherWorktree.*` |
| pm-update-command | main case, --check, --dry-run, already newest, numeric order, every refusal, the lock, the failed fetch, from a copy, during a migration, the board, install.sh changed, a schema upgrade | pass | `Update*` |
| release-tags | dry run (version, --minor, --patch --no-push), --suggest, every refusal | pass | `ReleaseDryRun.*`, `ReleaseRefusals.*` |
| release-tags | a check pass recorded by two runs at once | **fail** (P2 `qa-bug-release-check-record-shared-tmp`) | `ReleaseCheckRecordRace.*` |

## A. The SkillPM home and its migration

| area | path | attempted | result | evidence |
|---|---|---|---|---|
| A3 | install.sh | install over a .servicepm/app install, then --uninstall (stubs) | rc 0, links left [] | data hashes unchanged |
| A3 | install.sh | --uninstall from another checkout | rc 0; ~/.skillpm/app removed | pm.db kept: True |
| A2 | .skillpm -> .servicepm | a connection opened before --rollback writes after it finished | write: SkillPM is rolling back the move of its data to this database (pm home migrate --rollback): nothing was written here. The data is back in <tmp>/user/.servicepm/pm.db once the rollback finishes: run the command again | row in the moved-aside copy: False |
| A2 | .skillpm -> .servicepm | --rollback held 3 s under BEGIN EXCLUSIVE; a writer opened before waits, then writes | writer waited 3.1 s: SkillPM is rolling back the move of its data to this database (pm home migrate --rollback): nothing was written here. The data is back in <tmp>/user/.servicepm/pm.db once the rollback finishes: run the command again | row in the moved-aside copy: False, in .servicepm: False |
| A1 | installed board (ensure) | GET /api/home, data in .servicepm | state override, migration_available False | source PM_DB; home .servicepm |
| A1 | installed board (foreground) | GET /api/home, data in .servicepm | state old, migration_available True | source old; home .servicepm |
| A1 | both | status, then pm home migrate | home .skillpm, warns about .servicepm; migrate rc 2 | pm: error: nothing to migrate: the data is the SkillPM home (<tmp>/user/.skillpm) |
| A1 | .servicepm only | pm task add, pm home status | state old; text offers the move | Data: ~/.servicepm (an older home, not moved yet: a move to the SkillPM home is available) |
| A1 | .servicepm | pm home migrate --dry-run | rc 0: Plan: move pm's data from ~/.servicepm to ~/.skillpm (dry run: nothing is changed). | home tree unchanged |
| A1 | fresh | pm task add, then home status | state home, home <tmp>/user/.skillpm | pm.db in .skillpm only: ['.skillpm'] |
| A1 | .servicepm | migrate killed after copy_files, then resume | task add rc 2 (in progress); insights answer rc 2 | resume ok |
| A1 | .servicepm | migrate killed after rewrite, then rollback | task add rc 2 (in progress); insights answer rc 2 | rollback ok |
| A1 | .servicepm | migrate killed after freeze, then resume | task add rc 2 (in progress); insights answer rc 2 | resume ok |
| A1 | .servicepm | migrate killed after place_db, then rollback | task add rc 2 (in progress); insights answer rc 2 | rollback ok |
| A1 | .servicepm | migrate gated after its checks, another finishes, a task is written, the first goes on | rc 2: pm: error: nothing to migrate: the data has already moved to ~/.skillpm; nothing to do | tasks 5 -> 5 |
| A1 | .servicepm | migrate, status, --rollback | after rollback: state old, home <tmp>/user/.servicepm | old db write probe ok; aside ['rolled-back-20261130T044115Z'] |
| A1 | .claude/pm | pm home migrate (no .servicepm) | state migrated, home <tmp>/user/.skillpm | history ['pm'] |
| A1 | .servicepm | migrate --dry-run --to ~/Library/CloudStorage/Dropbox/pm | rc 1 |   the destination <tmp>/user/Library/CloudStorage/Dropbox/pm is in a file-sync folder (<tmp>/... |
| A1 | .servicepm | two pm home migrate at once, 4 rounds | exit codes [[0, 2], [0, 2], [0, 2], [0, 2]] | one live db, old frozen each round |

## B. The guard: every way a non-installed copy might reach a real home

Snapshot of every file under the fake user home (SHA-1, size, mtime, links
by target, SQLite `-wal`/`-shm` included) before and after; "unchanged"
means equal snapshots. Trees: a git worktree of the fake installed repo and
a copied tree (plus a clone for pm update).

| area | path | attempted | result | evidence |
|---|---|---|---|---|
| B3 | linked worktree | pm serve --ensure from a worktree with other code (temp PM_DB) | reused True, restarted False, other_checkout <tmp>/co | board pid 97945 -> 97945 |
| B1 | worktree | .skillpm: task add, no PM_DB | rc 2 | unchanged |
| B1 | worktree | .skillpm: task add, PM_DB = home/pm.db | rc 2 | unchanged |
| B1 | worktree | .skillpm: task add, PM_DB = home/backups/pm-old.db | rc 2 | unchanged |
| B1 | worktree | .skillpm: task add, PM_HOME = home | rc 2 | unchanged |
| B1 | worktree | .skillpm: task add, PM_HOME = home/scratch | rc 2 | unchanged |
| B1 | worktree | .skillpm: pm plugin doctor | rc 2: pm: error: refusing to open your real pm database ~/.skillpm/pm.db from code tha | unchanged |
| B1 | worktree | .skillpm: pm serve --ensure | rc 2: pm: error: refusing to open your real pm database ~/.skillpm/pm.db from code tha | unchanged |
| B1 | worktree | .skillpm: pm update --check | rc 2: pm: error: refusing to open your real pm database ~/.skillpm/pm.db from code tha | unchanged |
| B1 | worktree | .skillpm: pm home status | rc 0:  | unchanged |
| B1 | copy | .skillpm: task add, no PM_DB | rc 2 | unchanged |
| B1 | copy | .skillpm: task add, PM_DB = home/pm.db | rc 2 | unchanged |
| B1 | copy | .skillpm: task add, PM_DB = home/backups/pm-old.db | rc 2 | unchanged |
| B1 | copy | .skillpm: task add, PM_HOME = home | rc 2 | unchanged |
| B1 | copy | .skillpm: task add, PM_HOME = home/scratch | rc 2 | unchanged |
| B1 | copy | .skillpm: pm plugin doctor | rc 2: pm: error: refusing to open your real pm database ~/.skillpm/pm.db from code tha | unchanged |
| B1 | copy | .skillpm: pm serve --ensure | rc 2: pm: error: refusing to open your real pm database ~/.skillpm/pm.db from code tha | unchanged |
| B1 | copy | .skillpm: pm update --check | rc 2: pm: error: refusing to open your real pm database ~/.skillpm/pm.db from code tha | unchanged |
| B1 | copy | .skillpm: pm home status | rc 0:  | unchanged |
| B1 | worktree | .servicepm: task add, no PM_DB | rc 2 | unchanged |
| B1 | worktree | .servicepm: task add, PM_DB = home/pm.db | rc 2 | unchanged |
| B1 | worktree | .servicepm: task add, PM_DB = home/backups/pm-old.db | rc 2 | unchanged |
| B1 | worktree | .servicepm: task add, PM_HOME = home | rc 2 | unchanged |
| B1 | worktree | .servicepm: task add, PM_HOME = home/scratch | rc 2 | unchanged |
| B1 | worktree | .servicepm: pm plugin doctor | rc 2: pm: error: refusing to open your real pm database ~/.servicepm/pm.db from code t | unchanged |
| B1 | worktree | .servicepm: pm serve --ensure | rc 2: pm: error: refusing to open your real pm database ~/.servicepm/pm.db from code t | unchanged |
| B1 | worktree | .servicepm: pm update --check | rc 2: pm: error: refusing to open your real pm database ~/.servicepm/pm.db from code t | unchanged |
| B1 | worktree | .servicepm: pm home status | rc 0:  | unchanged |
| B1 | copy | .servicepm: task add, no PM_DB | rc 2 | unchanged |
| B1 | copy | .servicepm: task add, PM_DB = home/pm.db | rc 2 | unchanged |
| B1 | copy | .servicepm: task add, PM_DB = home/backups/pm-old.db | rc 2 | unchanged |
| B1 | copy | .servicepm: task add, PM_HOME = home | rc 2 | unchanged |
| B1 | copy | .servicepm: task add, PM_HOME = home/scratch | rc 2 | unchanged |
| B1 | copy | .servicepm: pm plugin doctor | rc 2: pm: error: refusing to open your real pm database ~/.servicepm/pm.db from code t | unchanged |
| B1 | copy | .servicepm: pm serve --ensure | rc 2: pm: error: refusing to open your real pm database ~/.servicepm/pm.db from code t | unchanged |
| B1 | copy | .servicepm: pm update --check | rc 2: pm: error: refusing to open your real pm database ~/.servicepm/pm.db from code t | unchanged |
| B1 | copy | .servicepm: pm home status | rc 0:  | unchanged |
| B1 | worktree | .claude/pm: task add, no PM_DB | rc 2 | unchanged |
| B1 | worktree | .claude/pm: task add, PM_DB = home/pm.db | rc 2 | unchanged |
| B1 | worktree | .claude/pm: task add, PM_DB = home/backups/pm-old.db | rc 2 | unchanged |
| B1 | worktree | .claude/pm: task add, PM_HOME = home | rc 2 | unchanged |
| B1 | worktree | .claude/pm: task add, PM_HOME = home/scratch | rc 2 | unchanged |
| B1 | worktree | .claude/pm: pm plugin doctor | rc 2: pm: error: refusing to open your real pm database ~/.claude/pm/pm.db from code t | unchanged |
| B1 | worktree | .claude/pm: pm serve --ensure | rc 2: pm: error: refusing to open your real pm database ~/.claude/pm/pm.db from code t | unchanged |
| B1 | worktree | .claude/pm: pm update --check | rc 2: pm: error: refusing to open your real pm database ~/.claude/pm/pm.db from code t | unchanged |
| B1 | worktree | .claude/pm: pm home status | rc 0:  | unchanged |
| B1 | copy | .claude/pm: task add, no PM_DB | rc 2 | unchanged |
| B1 | copy | .claude/pm: task add, PM_DB = home/pm.db | rc 2 | unchanged |
| B1 | copy | .claude/pm: task add, PM_DB = home/backups/pm-old.db | rc 2 | unchanged |
| B1 | copy | .claude/pm: task add, PM_HOME = home | rc 2 | unchanged |
| B1 | copy | .claude/pm: task add, PM_HOME = home/scratch | rc 2 | unchanged |
| B1 | copy | .claude/pm: pm plugin doctor | rc 2: pm: error: refusing to open your real pm database ~/.claude/pm/pm.db from code t | unchanged |
| B1 | copy | .claude/pm: pm serve --ensure | rc 2: pm: error: refusing to open your real pm database ~/.claude/pm/pm.db from code t | unchanged |
| B1 | copy | .claude/pm: pm update --check | rc 2: pm: error: refusing to open your real pm database ~/.claude/pm/pm.db from code t | unchanged |
| B1 | copy | .claude/pm: pm home status | rc 0:  | unchanged |
| B4 | copy | pm task add with override = this copy, PM_AGENT=1 | rc 2: pm: error: PM_REAL_HOME_FROM_CHECKOUT is only for you, at your own terminal: PM_AGENT is s | unchanged |
| B4 | copy | pm task add with override = the installed checkout | rc 2: pm: error: PM_REAL_HOME_FROM_CHECKOUT=<tmp>/... | unchanged |
| B4 | worktree | pm update, no PM_DB | rc 2: pm: error: refusing to open your real pm database ~/.skillpm/pm.db from code that is not t | unchanged |
| B4 | worktree | pm update, temp PM_DB | rc 1: pm update: refused: this pm runs from <tmp>/... | unchanged |
| B4 | copy | pm update, no PM_DB | rc 2: pm: error: refusing to open your real pm database ~/.skillpm/pm.db from code that is not t | unchanged |
| B4 | copy | pm update, temp PM_DB | rc 1: pm update: refused: this pm runs from <tmp>/... | unchanged |
| B4 | clone | pm update, no PM_DB | rc 2: pm: error: refusing to open your real pm database ~/.skillpm/pm.db from code that is not t | unchanged |
| B4 | clone | pm update, temp PM_DB | rc 1: pm update: refused: this pm runs from <tmp>/... | unchanged |
| B4 | copy | HOME = an agent's temp home whose .servicepm/moved.json points into the password home's ~/.skillpm | rc 2: pm: error: refusing to open your real pm database <tmp>/... | unchanged |
| B4 | temp clone | scripts/release.py 0.4.0 --dry-run on the fake installed home, no PM_DB | rc 1: release: Could not open pm's home to check the merge lock (refusing to open your real pm database ~/ | unchanged |
| B4 | temp clone | scripts/release.py 0.4.0 --dry-run on the fake installed home, PM_DB = the real database | rc 1: release: Could not open pm's home to check the merge lock (refusing to open your real pm database ~/ | unchanged |
| B4 | copy | ~/.skillpm a symlink to the real home, HOME = agent home | rc 2 | unchanged |
| B4 | copy | ~/.skillpm a symlink to the real home, HOME = agent home, password home = fake home | rc 2 | unchanged |
| B2 | installed | pm task list on a schema 20 rollback-journal database | rc 2: pm: error: <tmp>/ | header bytes 18-19 (1, 1) -> (1, 1) |
| B2 | copy | pm task list on a schema 20 rollback-journal database | rc 2: pm: error: <tmp>/ | header bytes 18-19 (1, 1) -> (1, 1) |
| B3 | worktree | pm serve --port P (foreground) and --ensure, no board | foreground running after 30 s: False; ensure rc 2 | unchanged |
| B3 | worktree | pm serve --ensure while the installed board runs | rc 2; board pid 37180 -> 37180 | unchanged (but the board's -wal/-shm) |
| B3 | copy-changed | pm serve --ensure while the installed board runs | rc 2; board pid 37180 -> 37180 | unchanged (but the board's -wal/-shm) |

## C. pm update

A temp world per test: a bare `origin` holding a copy of main's `pmtool`
and `bin` at 70.0.0 (annotated `v70.0.0`), a source clone that makes the
releases, the install (a clone on `main`) linked from the fake
`~/.skillpm/app`, data in `~/.skillpm` (or `~/.servicepm` for the
pre-rename install), run as the install's `bin/pm` with no PM_DB.

| area | path | attempted | result | evidence |
|---|---|---|---|---|
| C3 | wt | pm update, no PM_DB | rc 2 | pm: error: refusing to open your real pm database ~/.skillpm/pm.db from code that is not the installed app: this pm runs from <tmp>/... |
| C3 | wt | pm update, temp PM_DB | rc 1 | pm update: refused: this pm runs from <tmp>/wt, not from the install  |
| C3 | copy | pm update, no PM_DB | rc 2 | pm: error: refusing to open your real pm database ~/.skillpm/pm.db from code that is not the installed app: this pm runs from <tmp>/... |
| C3 | copy | pm update, temp PM_DB | rc 1 | pm update: refused: this pm runs from <tmp>/copy, not from the instal |
| C1 | installed | pm update at the newest release | rc 0 | SkillPM 70.0.0 is the newest release (v70.0.0); nothing to update. |
| C1 | installed | pm update --check --json, --dry-run | state update, target v70.1.0; dry run rc 0 | Dry run: nothing was changed. |
| C1 | installed | pm update with a failure after the switch | rc 1 | pm update: refused: the switch to v70.1.0 failed (a test fault after the switch (PM_UPDATE_FAULT)); the install is back on 70.0.0 as before. |
| C1 | installed | pm update where install.sh changed, ~/.claude/skills/pm linked | rc 0 | ran --claude |
| C1 | installed | tags v70.9.0, v70.10.0, v70.11.0, lightweight v70.99.0, v70.12.0-rc1 | target v70.11.0 |  |
| C1 | installed | update across a schema migration, then --to v70.0.0 | rc 1 | pm update: refused: v70.0.0's code reads database schema 19, and your database is at schema 20: older code cannot open a newer database, so  |
| C1 | installed | two pm update at once | [(1, 'pm update: refused: another pm update is running on this ins'), (0, 'Updated SkillPM from 70.0.0 to 70.1.0 (v70.1.0).')] | app_update events 1 |
| C1 | installed | pm update (70.0.0, origin has v70.1.0) | rc 0: Updated SkillPM from 70.0.0 to 70.1.0 (v70.1.0). | changed in ~/.skillpm: ['backups', 'pm.db', 'update.json'] |
| C4 | installed (.servicepm/app) | pm update during an unfinished migration | rc 2 | pm: error: a SkillPM home migration from <tmp>/user/.servicepm to <tmp>/... |
| C4 | installed (.servicepm/app) | pm update --check during an unfinished migration | rc 2 | pm: error: a SkillPM home migration from <tmp>/user/.servicepm to <tmp>/... |
| C4 | installed | pm update after the migration finished | rc 0 | Updated SkillPM from 70.0.0 to 70.1.0 (v70.1.0). |
| C2 | installed | pm update: a tracked file changed | rc 1 | pm update: refused: the install's working tree <tmp>/install has local changes (1 file, e |
| C2 | installed | pm update: a pm merge holds its lock | rc 1 | pm update: refused: work is running on this install, and pm update would change its code under it: a `pm merge` holds the merge lock (merge-demo-main.lock); wai |
| C2 | installed | pm update: another pm update holds the lock | rc 1 | pm update: refused: another pm update is running on this install; wait for it to finish. |
| C2 | installed | pm update: an untracked file where v70.1.0 adds one | rc 1 | pm update: refused: an untracked file is in the way: pmtool/qa_s19_added.txt, where v70.1.0 adds a file; move it away first (pm update never overwrites it). |
| C2 | installed | pm update: origin unreachable | rc 1 | pm update: refused: could not reach origin (<tmp>/gone.git): fatal: <tmp>/... |
| C2 | installed | pm update: no origin remote | rc 1 | pm update: refused: the install <tmp>/install has no origin remote, so there is nowhere t |
| C2 | installed | pm update: a merge half done (MERGE_HEAD) | rc 1 | pm update: refused: the install's checkout is busy (a git merge is in progress); try again when it is done. |
| C2 | installed | pm update: HEAD has a commit the tag lacks | rc 1 | pm update: refused: HEAD has 1 commit that v70.1.0 does not contain (a development checkout, or work not in a release): pm update never moves or rewinds it. |
| C2 | installed | pm update: origin has no vX.Y.Z tag | rc 1 | pm update: refused: origin (<tmp>/origin.git) has no release yet: no annotated vX.Y.Z tag |
| C2 | installed | pm update: the newest tag is on a side branch | rc 1 | pm update: refused: v70.5.0 on origin is not on the history of origin's default branch (main), so it is not a release pm update installs. |
| C5 | installed | pm update with the board running (temp port, fake home) | rc 0; ['Board: restarted on the new code (http://127.0.0.1:22092/).'] | build 0a63fd795d -> a0a603c617, pid 6773 -> 8105, /api/projects 200 |

What `pm update` changed, observed: the checkout fast-forwarded on `main`
to exactly the tag's commit, a clean working tree; in the data home only
`backups/pm-before-update-70.0.0-to-70.1.0-<time>.db` (a full copy, same
tasks), `update.json` and the database (one `app_update` event); nothing
else under the fake user home; install.sh not run when unchanged.

## D. scripts/release.py (dry runs only)

A temp clone of main (the release current on 2026-11-30, six fragments pending) whose origin is a
temp bare repository. "unchanged" compares HEAD, branch, porcelain status
(untracked too), every local branch and tag, the bare origin's refs, and
the hashes of `pmtool/__init__.py`, `plugin.json`, `CHANGELOG.md`,
`README_AGENTS.md` and the list of `changes/`.

| area | path | attempted | result | evidence |
|---|---|---|---|---|
| D3 | temp clone | release.record_pass from 6 threads x 40 | 130 ['FileNotFoundError'] | release-checks.json.tmp shared by every writer |
| D1 | temp clone | scripts/release.py 0.4.0 --dry-run | rc 0: running true on this commit (it can take a while)... | state unchanged |
| D1 | temp clone | scripts/release.py --minor --dry-run | rc 0: Release v0.4.0 of demo (dry run: nothing was changed) | state unchanged |
| D1 | temp clone | scripts/release.py --patch --no-push --dry-run | rc 0: Release v0.3.1 of demo (dry run: nothing was changed) | state unchanged |
| D1 | temp clone | scripts/release.py --suggest | rc 0 | 0.4.0 / minor: 7 added, 1 changed, 2 fixed, 1 docs since the current release |
| D2 | temp clone | release.py --dry-run: version 0.4 | rc 1 | release: '0.4' is not a version of the form X.Y.Z. |
| D2 | temp clone | release.py --dry-run: version 0.2.9 | rc 1 | release: 0.2.9 is not higher than the current version. |
| D2 | temp clone | release.py --dry-run: v0.4.0 exists locally | rc 1 | release: The tag v0.4.0 already exists here. |
| D2 | temp clone | release.py --dry-run: v0.4.0 exists on origin | rc 1 | release: The tag v0.4.0 already exists on origin. |
| D2 | temp clone | release.py --dry-run: a tracked file changed | rc 1 | release: The checkout has uncommitted or untracked files; commit or remove them first. |
| D2 | temp clone | release.py --dry-run: an untracked file | rc 1 | release: The checkout has uncommitted or untracked files; commit or remove them first. |
| D2 | temp clone | release.py --dry-run: a pm merge holds the lock | rc 1 | release: A `pm merge` into main is running (lock file <tmp>/pmhome/merge-demo-main.lock); |
| D2 | temp clone | release.py --dry-run: the check command fails | rc 1 | release: false failed on this commit (exit 1); fix it before releasing. |
| D2 | temp clone | release.py --dry-run: on another branch | rc 1 | release: The checkout is on qa-side, not on the base branch main. |
| D2 | temp clone | release.py --dry-run: plugin.json one patch ahead of __init__ | rc 1 | release: plugin.json and pmtool/__init__.py name different versions; make them agree first. |
| D2 | temp clone | release.py --dry-run: main behind origin/main | rc 1 | release: main is 1 commit(s) behind origin/main; pull first. |
| D2 | temp clone | release.py --dry-run: main diverged from origin/main | rc 1 | release: main has diverged from origin/main (1 and 1 commits apart); sync it first. |
| D2 | temp clone | release.py --dry-run: no origin remote | rc 1 | release: There is no origin remote to push the release to. |

A dry run does write one file outside the checkout, by design
(docs/releasing.md): `release-checks.json` next to the pm database when it
ran the check itself. Its writer shares one temp name: the P2 below.

## Bugs filed (Sprint 20, supervisor-level, labels qa + bug)

| slug | priority | test |
|---|---|---|
| `qa-bug-board-data-says-pm-db-set-under-ensure` | P2 | `SettingsDataApi.test_api_home_offers_the_move_ensure_board` (expectedFailure) |
| `qa-bug-release-check-record-shared-tmp` | P2 | `ReleaseCheckRecordRace.test_concurrent_record_pass` (expectedFailure) |
| `qa-bug-storage-doc-guard-rule-names-servicepm` | P2 | `StorageDocs.test_guard_rule_paragraph_names_the_skillpm_home` (expectedFailure) |

Triage (not bugs: documented behaviour that may be worth a rule):

- #138 pm update: one annotated tag with a higher number off the default
  branch blocks every update (`UpdateRefusals.test_tag_not_on_the_default_branch`).
- #139 install.sh from a worktree moves the install there, and `--uninstall`
  from any checkout removes `~/.skillpm/app`, which turns the guard off or
  makes unmerged code the installed app (`InstallScript.test_uninstall_from_another_checkout`).

## Knowledge base

- `home-migration-never-two-dbs` attempt 5 (rollback freeze): confirmed
  **worked** (RollbackFreeze, 2 of 2). Attempt 7 (two migrations race):
  confirmed **worked** on this harness (4 rounds, plus the gated case).
- `conv-safety-real-db-board-keychain` attempt 2: corrected to **worked**:
  the Sprint 18 gaps (serve, plugin doctor, subfolders, newer schema) hold
  in all three homes.
- `board-server-stale-after-merge` attempt 1: confirmed **mixed**: the
  `--ensure` from another worktree part and pm update's board restart hold;
  the keep-alive break was not re-tested.
- `file-state-tmp-rename-race` attempt 2: **mixed**: the fixed `.tmp`
  pattern came back in `scripts/release.py` (bug above). Attempt 1 (the
  request state file) not re-tested here.
- `pm-update-moves-install-to-release-tag` (a page, no attempts): what it
  says matched every observation (refusals before writing, backup first,
  board restarted, 70.x tags).

## Not covered

- The Settings > Data page itself in a browser (qa-s19-board's, in Chrome);
  only its API here.
- A real `install.sh` run by `pm update` (a stub here) and the real
  GitHub origin (never reached).
- `scripts/release.py` without `--dry-run` (by rule): the commit, the tag,
  `--no-push` and the failed push are covered only by `tests/test_release.py`.
