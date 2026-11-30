- Knowledge base: setting pm up on a project gives it a first page. When a
  project is created (`pm project set`, or `pm task add` / `pm sprint add`
  on a new project) with the knowledge base on, pm adds the page `setup`,
  "How pm is set up on this project", tagged `setup`, written only from
  what pm has stored or sees: the repository, base branch, test command and
  conventions (quoted), how workers work (own worktree and `pm/<slug>`
  branch, never the main checkout), where pm runs from and keeps its data,
  the board, and pm's version, with what is not set yet and the command
  that sets it. Its author is "pm itself, from stored facts", which nobody
  else can write as. pm keeps the facts between two marker lines and
  rewrites only that block when the base branch, test command or
  conventions change (also from the board's Settings) or pm's version
  changes ("0.3.0 to 0.4.0, seen DATE", the last three); notes written
  around it are never touched, and an edit inside it is left alone until
  `pm kb setup --force`. A project whose knowledge base is empty gets it on
  its next `pm project set`; any project with `pm kb setup` (idempotent).
  `./install.sh` is global and makes no page: the page is made per project
  (`pmtool/kb_setup.py`; kb-starter-entry-on-setup).
- PM skill: its first lines say which pm version the text was written for,
  and a release bumps that line with the others (`scripts/release.py`), so
  an agent whose `pm --version` is newer knows to re-read the skill from
  the install.
