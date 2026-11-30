## project-and-tasks.commands

55 | `pm project init-repo [--dry-run] [--many-files] [--user-said TEXT]` | the user's command: make this plain folder a git repository (branch `main`, `git config pm.project`, a starter `.gitignore` if none) and one first commit, after showing what it will do; your files stay as they are. An agent asks first (docs/plain-folders.md) |

## project-and-tasks.notes

12 - A plain folder (no git repository): `pm orient` exits 0 with `git: null`, `no_repository: {folder, message, command}` and the project named after the folder (never the home folder or `/`); the task store, `pm kb` and the board work; commands that need a repository (`pm review`, `pm merge`, `pm test`, `pm gc`, `pm recover` with work in progress, `pm squad launch|integrate`, `pm worker launch`) refuse with one sentence naming `pm project init-repo`. `synced` (null, or `{service, root, warning}`) warns when iCloud Drive, Dropbox, OneDrive or Google Drive syncs the folder; it never blocks (docs/plain-folders.md).

## docs.list

246 - `docs/plain-folders.md`: a project folder with no git repository: what works without one, `pm project init-repo` (who may run it, what goes into the first commit and what is left out, its refusals) and the warning for a folder a sync service copies.
