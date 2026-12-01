section: Fixed
- `pm update` run by hand now prunes its database backups too: it keeps the
  newest 5 `pm-before-update-*.db` files in `<home>/backups/`, says how many it
  removed, and never touches any other file there (only the automatic update
  pruned before, so manual updates kept every backup for ever).
