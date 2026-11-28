# QA Sprint 15: standalone home, install.sh, PM role and model routing

Task `qa-s15-standalone` (parent `qa-sprint-15`), testing Sprint 17's
standalone ServicePM on **main 72e1335**, adversarially and CLI only.
Delivered tasks: `standalone-home` (b068eda), `host-presence-pm-role`
(4479b91), `task-model-routing` (edac0a6), `standalone-docs` (d70603b),
`leftovers-s17-product` (d6ec700), `leftovers-s17-tests` (af98ded) and its
`leftovers-s17-5`.

- Tests: `tests/qa/test_standalone_s15.py`, 85 tests, **OK, 7 expected
  failures** (each names its bug), about 4 minutes.
  Run: `python3 -m unittest discover -s tests/qa -t . -p test_standalone_s15.py`
- Helpers: `scripts/qa/s15_standalone_lib.py` (the guard, the temp-home
  `Box`, the stubbed `InstallBox`), `scripts/qa/s15_migrate_kill.py`
  (runs `pm` in-process and SIGKILLs itself, or holds, at a chosen point of
  `pm home migrate`), `scripts/qa/s15_standalone_probe.py` (the probes
  behind each finding; their output is in `standalone-logs/`).

## Safety

Every `pm` and `install.sh` run goes through `s15_standalone_lib.guard`: it
refuses unless HOME is an absolute folder inside the box's temp root (never
the real home: that comes from the password database, not `$HOME`), PM_DB
and PM_HOME are unset or inside the temp root, nothing reaches the real
`~/.servicepm` or `~/.claude/pm`, and `PM_SECRETS=file` (so the Keychain is
never used, even when `pm home` needs PM_DB unset). Every host variable and
every `PM_*` variable is removed from the base environment first.
`install.sh` runs with stub `mkdir`/`ln`/`mv`/`rm` first in PATH that
refuse (exit 97) any path outside the temp root; none ever refused. The
real home's install folders (`.servicepm/app`, `.claude/skills/pm`,
`.agents/skills/pm`, `.gemini/config/plugins/servicepm`, `.local/bin/pm`
and their parents) are only `lstat`-ed, before and after every install
test: unchanged. Servers use `--port 0` (never 8765) and are killed or
stopped by the test. The live board and its API were never called.

## Results per delivered task and point

| task | point | result | evidence |
|---|---|---|---|
| standalone-home | `pm home status`: fresh, override (PM_DB), old (migration available), migrated, migrating | pass | `HomeStatusDryRun.test_status_states`, `HomeKills` (migrating) |
| standalone-home | `--dry-run` changes nothing (whole user home tree and every table's rows); exit 1 with problems, still nothing written | pass | `test_dry_run_changes_nothing`, `test_dry_run_with_problems_exits_1_and_writes_nothing` |
| standalone-home | refusals: PM_DB or PM_HOME set, `--to` inside/at/around the old home, in Dropbox or iCloud Drive, a non-empty destination, nothing to migrate, rollback with nothing to roll back | pass | `test_migrate_refuses_pm_db_or_pm_home`, `test_bad_destinations_refused`, `test_nothing_to_migrate` |
| standalone-home | real migration: rows equal (+1 `home_migrate` event), old frozen (a direct write aborts), old home keeps every file plus `moved.json`, state-file paths rewritten, `PM_DB=<old>` refused, `--to PATH` works through the pointer | pass | `HomeMigrateReal.test_full_migration`, `test_dest_override_to` |
| standalone-home | rollback before writes (then migrate again over `rolled-back-*`); refused after a `pm task add` | pass | `test_rollback_then_migrate_again`, `test_rollback_refused_after_a_write` |
| standalone-home | rollback after a write that logs no event (a host heartbeat): goes ahead, the row is lost | **fail** | `test_rollback_keeps_writes_without_events` (xfail), `qa-bug-rollback-drops-non-event-writes`, log `rollback_loses.txt` |
| standalone-home | SIGKILL after each of the 10 steps, then resume and (separately) rollback: never two writable databases, no lost row, others refuse while unfinished | pass | `HomeKills.test_kill_after_each_step_then_resume`, `..._then_rollback` (20 runs) |
| standalone-home | SIGKILL inside the atomic writes of `moved.json` (1st, 2nd), `migrated.json`, the 3rd journal write; mid file copy (25th of 60 files); during rollback (after moving aside, after unfreezing; finished and interrupted migrations); 6 external SIGKILLs at 15-90% of a 400-file migration | pass | `test_kill_inside_atomic_writes`, `test_kill_mid_file_copy`, `test_kill_during_rollback`, `test_random_external_sigkill` |
| standalone-home | SIGKILL inside the **first** journal write: data safe (pm keeps the old home), but `migration.json.tmp-PID` blocks every later migrate, and the refusal masks its name | **fail** | `test_kill_inside_first_journal_write_then_rerun` (xfail), `qa-bug-killed-migrate-journal-tmp-blocks-rerun`, log `journal_tmp.txt` |
| standalone-home | 3 `pm task add` loops racing a real migration (200 files): every write reported done is in the new database, none only in the old one, failures are exit 2 with the migration/moved message | pass | `HomeRaces.test_writers_race_a_real_migration` |
| standalone-home | migration held after `copy_db`: `task add`, `status`, a second `migrate`, `--rollback` and `pm serve` all refuse; it then finishes with every row | pass | `test_held_migration_refuses_everyone` |
| standalone-home | two `pm home migrate` at once (3 rounds): one exit 0, one exit 2, result consistent | pass | `test_two_migrations_at_once` |
| standalone-home | every other pm command refuses while a migration is unfinished: all 144 leaf commands of the parser (lines filled in to get past their own checks), exit 2 with the migration message; old and new home trees and the old database unchanged (`pm home *` and the static `pm qa checklist` excepted) | pass | `EveryCommandRefuses.test_every_command` |
| standalone-home | `pm serve --ensure` running blocks the migration; a dead server's `serve.json` doesn't | pass | `test_detached_serve_blocks_migration` |
| standalone-home | a foreground `pm serve` (no `serve.json`) is not seen: the migration runs under it and the board keeps the frozen old database open (README_AGENTS.md says it refuses) | **fail** | `test_foreground_serve_blocks_migration` (xfail), `qa-bug-migrate-misses-foreground-pm-serve`, log `serve_then_migrate.txt` |
| standalone-home (install.sh) | no flag, each host flag, every pair, all three, repeated and reordered flags: exactly the expected links, each through `~/.servicepm/app`, everything under the temp HOME, re-run identical; flags added on top of each other | pass | `InstallFlags.test_every_flag_set`, `test_flags_on_top_of_each_other` |
| standalone-home (install.sh) | unknown flags (`--gemini`, `--Claude`, `claude`, `--claude=1`, empty) and `-h`/`--help`: nothing written, no stub ran | pass | `test_unknown_flag_writes_nothing`, `test_help_writes_nothing` |
| standalone-home (install.sh) | HOME empty, missing, a file, `/`, `//`, `///`: exit 2 before any mkdir/ln/mv | pass | `test_bad_homes_refused_before_any_write`, `test_home_slash_refused_with_stubs` |
| standalone-home (install.sh) | HOME with a blank, HOME through a symlink; existing real folders backed up inside HOME; `--uninstall` (all, one host, a foreign link left, data never touched); the old-data note; the installed `~/.local/bin/pm` runs and `pm home status` names the app link | pass | `test_home_with_spaces_and_symlink`, `test_existing_real_folder_is_backed_up_inside_home`, `test_uninstall`, `test_uninstall_never_touches_data`, `test_old_data_note`, `test_installed_pm_runs_from_the_app_link` |
| standalone-home (install.sh) | a relative HOME: exit 0 with every host link dangling | **fail** | `test_relative_home` (xfail), `qa-bug-install-relative-home-dangling-links`, log `install_relative_home.txt` |
| standalone-home (install.sh) | real home's install folders unchanged (lstat before and after every test) | pass | `InstallCase.tearDown` |
| host-presence-pm-role | `pm pm claim`: user refused (exit 2) and never recorded; first claim wins, second exit 1 with holder and since; `held`; status JSON | pass | `PmRoleBasics.test_user_cannot_claim_and_nothing_recorded`, `test_first_claim_wins_second_refused` |
| host-presence-pm-role | `pm pm release`: another session refused, the holder and the user release | pass | `test_release_rules` |
| host-presence-pm-role | `pm pm set` refused for every agent kind, the user's values and range checks | pass | `test_set_is_the_users` |
| host-presence-pm-role | 6 claimants of 3 host kinds at once, 4 rounds: one winner, one role row | pass | `test_two_claim_race_one_winner` |
| host-presence-pm-role | preferred host: fallback first, preferred takes it, the fallback's next command says so once and its PM-only commands are refused; a connected preferred host blocks others until it is past the connected window | pass | `PreferredAndIdle.test_fallback_then_preferred_arrives`, `test_preferred_connected_blocks_others` |
| host-presence-pm-role | the one-hour rule (59 min refused, 61 min `stale`), a custom 5-min window, a stale PM kept until someone claims, an ended pid replaced, any command keeps the PM fresh | pass | `test_one_hour_idle_rule`, `test_custom_stale_window`, `test_stale_pm_kept_until_someone_claims`, `test_ended_pid_replaced_at_once`, `test_heartbeat_keeps_pm_fresh` (silence simulated by back-dating `last_seen` in the temp DB) |
| host-presence-pm-role | the 19 PM-only command lines (`pm_gate.PM_ONLY`) refused for another Claude Code, Antigravity, Codex and an anonymous session; never refused for the user and the PM; `--force-pm` runs and logs `pm_force` | pass | `PmOnlyGate.test_other_sessions_refused_every_pm_only_command`, `test_user_and_pm_never_refused`, `test_force_pm_for_other_is_logged` |
| host-presence-pm-role | forged ids of each host, malformed/too long ids, markers without ids, `CODEX_THREAD_ID=0`, two markers at once: refused while a PM holds the role | pass | `test_forged_and_other_host_ids` |
| host-presence-pm-role | `PM_HOSTS=0` on the default home (as on the real database): the gate is off for any agent | **fail** | `test_pm_hosts_0_does_not_open_the_gate_on_the_default_home` (xfail), `qa-bug-pm-hosts-0-turns-off-pm-gate-real-db` (P1, security), log `default_home_hosts.txt` |
| host-presence-pm-role | a reclaim after a release prints "no longer the PM ... nobody took the role ... act as a worker" while it wins | **fail** | `test_reclaim_after_release_prints_no_demotion` (xfail), `qa-bug-claim-after-release-prints-demotion`, log `roles.txt` |
| host-presence-pm-role | documented limits (docs/hosts.md: a session *is* its id): the PM's full id and pid are in `pm pm status --json`, so setting the PM's id, copying its pid (`successor`, no `--force`) or `PM_AGENT=1` (lead rights: `run start`, never `sprint start`/`merge` base/`squad launch`/`request close`/rule writes) work as designed | limit (triaged #79) | `test_impersonation_is_the_documented_limit`, `test_successor_by_copied_pid_is_the_documented_limit`, `test_pm_agent_marker_gives_lead_rights_not_pm` |
| host-presence-pm-role | `pm prefs set/unset` of `hosts.*` and `launch.*` (6 keys, project and `--global`) refused for 3 hosts, an anonymous session, a lead and a worker, the PM included; key variants don't change the preferred PM; the user may | pass | `PrefsAsAgent` |
| leftovers-s17-product | Codex sub-agent parent: `PM_PARENT_SESSION` makes a sub-agent (claim answers `acts_for_pm`, every PM-only line refused with and without `--force-pm`, worker commands run, listed under the PM, refreshes its heartbeat); bad parents (other kind, unrecorded, itself, no host, bad host, `/`, empty) ignored with a warning | pass | `test_subagent_worker_rights_only`, `test_subagent_refreshes_parent_heartbeat`, `test_parent_variable_cannot_grant` |
| leftovers-s17-product | a sub-agent (and a pm worker run) drops the PM's role with `pm pm release --force` (docs: "can't release the parent's role") | **fail** | `test_subagent_and_worker_cannot_release_with_force` (xfail), `qa-bug-subagent-worker-release-force-drops-pm` (P1, security), log `roles.txt` |
| leftovers-s17-product | claim before the project exists: `won: null`, `how: no-project`, exit 0, for all 3 hosts; no project created | pass | `test_claim_before_project` |
| leftovers-s17-product | host alias form and bulk model buttons (board) | not tested | board only; this task is CLI only. `--host-alias` is covered through `pm model add` in point 4 |
| task-model-routing | `tasks.model`/`size`: set, normalised (`l` -> `L`), cleared with `""`/`-`, bad model/size/name refused, a turned-off model refused; `task show --json` and `pm next --json` carry `routed_model`/`routed_by` | pass | `TaskModelAndSize` |
| task-model-routing | rules: order and first match, `move --up`, task model overrides every rule, each condition kind (label, priority, size, squad; two conditions must both hold), update/remove, bad rules refused, `route_rule` events | pass | `RouteRules.test_order_first_match_and_override`, `test_each_condition_kind`, `test_update_remove_and_bad_rules` |
| task-model-routing | a turned-off rule model and a removed task model are skipped with a warning; `rule list` says skipped; `pm run start` still starts with a warning | pass | `test_removed_and_disabled_models_skipped_with_warning` |
| task-model-routing | `pm route` for every host: `hosts` has all three with their aliases, `--host` for each, the host detected from its marker, a model with no alias is "not available" with `pm worker launch` as fallback, a bad `--host` refused | pass | `test_route_for_every_host` |
| task-model-routing | rule writes refused for another session, a sub-agent, a lead, a worker and the assistant (reads open); refused or failing for odd argument orders; allowed for the PM and the user | pass | `RouteWritesGate` |
| task-model-routing | `pm run start` defaults to the routed model and records `routed_model`/`routed_by` (`rule N`, `task`, `squad`, `project`), also when `--model` differs; `pm worker launch --dry-run` picks the routed model | pass | `RunStartRecordsRoute` (the `--model` help of `pm worker launch` is stale: triage #80) |
| standalone-docs | README.md, README_AGENTS.md and skills/pm/SKILL.md describe the home and migration, the install flags, the PM role and sub-agents, routing; two of their claims are contradicted by the bugs above | pass (with the bugs above) | `StandaloneDocs` |
| leftovers-s17-tests / -5 | (1) host alias form: see leftovers-s17-product; (2) Codex sub-agent parent: pass except the release bug; (3) claim before project: pass; (4) QA docstrings naming `~/.claude/pm/pm.db` as the real database | (4) **fail** (QA files) | `tests/qa/test_cli_sprint9.py`..`test_cli_sprint14.py` and `scripts/qa/board_pages_qa.py` docstrings still say so; QA-owned, left to `qa-s15-tidy` (comment on this task), not a product bug |

## Bugs filed (Sprint 16, labels qa, bug)

| slug | priority | task |
|---|---|---|
| `qa-bug-subagent-worker-release-force-drops-pm` | P1, security | leftovers-s17-product, host-presence-pm-role |
| `qa-bug-pm-hosts-0-turns-off-pm-gate-real-db` | P1, security | host-presence-pm-role |
| `qa-bug-migrate-misses-foreground-pm-serve` | P2 | standalone-home |
| `qa-bug-rollback-drops-non-event-writes` | P2 | standalone-home |
| `qa-bug-killed-migrate-journal-tmp-blocks-rerun` | P2 | standalone-home |
| `qa-bug-claim-after-release-prints-demotion` | P2 | host-presence-pm-role |
| `qa-bug-install-relative-home-dangling-links` | P2 | standalone-home (install.sh) |

Triage: #79 (the PM's identity is environment-only and `pm pm status
--json` hands out the full id and pid), #80 (`pm worker launch --help`
default model).

## Knowledge base

The KB flags `home-migration-never-two-dbs`, `pm-role-claims` and
`hosts-subagent-identity` for this sprint's changes; each was tested harder
and an outcome recorded (`--author qa`): `home-migration-never-two-dbs` 1
mixed (the guarantees hold under every kill and race tried; three gaps
filed), `pm-role-claims` 1 and 2 worked (with the caveats filed),
`hosts-subagent-identity` 1 mixed (the release bug).
`conv-test-installers-with-stubs` was followed (its page has no attempt to
record against).

## Not covered

- Real Codex and Antigravity sessions (simulated hosts only, as in the
  delivered tests); the board's host and model parts (CLI-only task).
- The one-hour rule is tested by back-dating timestamps in the temp
  database, not by waiting an hour.
- `pm home migrate` with backups, `secrets.json` and plugin folders in the
  old home: the copy plan lists them, only `squads/` and `workers/` files
  were copied under kill.

## README rows to add (for the report worker)

For `tests/qa/README.md`:

| module | covers | run |
|---|---|---|
| `test_standalone_s15.py` | Sprint 17 standalone: `pm home status/migrate/--rollback` under SIGKILL and races, every command refusing mid-migration, install.sh with stubs, the PM role and sub-agents, prefs as an agent, model routing (helpers `scripts/qa/s15_standalone_lib.py`, `s15_migrate_kill.py`; probes `s15_standalone_probe.py`; report `docs/qa/sprint-15/standalone.md`) | `python3 -m unittest discover -s tests/qa -t . -p test_standalone_s15.py` (about 4 min, CLI only) |
