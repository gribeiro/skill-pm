section: Fixed
- `pm update` keeps each backup taken right before a schema migration:
  on top of its newest 5 backups it keeps the newest 5 that
  `update.json` says came before a migration (`KEEP_MIGRATION_BACKUPS`),
  so a `--to` refused past that migration still names a file that
  exists. When the release's own backup is gone the refusal names the
  newest pre-migration backup at a schema that release opens, and when
  none is left it says the backup was removed instead of saying nothing
  (`backup_gone` in `--json`). Only pm update's own backup names are ever
  removed, as before.
