## settings.list

15 - **Projects on the board:** every project, hidden ones too, each with a switch "Show NAME on the board" that saves on its own (`POST /api/projects/<name>` `{hidden}`; Saved or the error). A hidden project is left out of the picker and All projects only: nothing else changes.

## project-and-tasks.notes

15 - `pm project set --hidden/--no-hidden`: hide a project from the board's picker and All projects, or show it again; display only (its tasks, runs and every `pm` command are untouched). The user's only: refused to agents and without a terminal. `pm project list` marks it `(hidden)`.
