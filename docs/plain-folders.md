# A project folder with no git repository

Someone who writes or researches may run pm in a plain folder of documents.
pm's task store, board and knowledge base work there; its work path does
not: each worker gets its own copy of the project (a git worktree) on its
own branch, and its work is reviewed and merged with git. So in a plain
folder pm says what is missing and offers the one command that makes the
folder a repository, and only the user decides (docs/spikes/squad-types.md,
section 5 and follow-up 5; the user's answer: pm offers, after asking; an
agent never makes a repository unasked).

Code: `pmtool/no_repo.py` (the sentence, the project's name, synced
folders), `pmtool/init_repo.py` and `pmtool/init_repo_cli.py` (the
command). Tests: `tests/test_folder_init_repo.py`.

## What pm says

`pm orient` in a plain folder exits 0. In `--json`, `git` is `null` (in a
repository it is the same object as before), `no_repository` is
`{folder, message, command}` (`null` in a repository), `synced` is the
warning below or `null`, and `project` keeps every field and type it has
in a repository. The text:

```
folder: /Users/me/grant (no git repository)
/Users/me/grant is not a git repository, so pm can't give workers their own copies of it, branches or merges there. One command makes it one, with the user's consent (an agent asks the user first and never runs it unasked): `pm project init-repo` (it shows what it will do before doing it; `--dry-run` only shows).
Planning and tracking work here without one: the task store, the board and the knowledge base don't need it.
project grant: not in the DB (a write here won't start it from the folder's name; `pm project set --goal "..."` starts it on purpose)
```

The project is the folder's name (cleaned as a repository's folder name
is), so once it exists `pm task add` and the rest work without `-p`. The
home folder, a folder holding it, and `/` give no name: pm asks for
`--project` there.

## A write doesn't start a project

Any folder has a name, so pm run in the wrong folder (a temp folder,
Downloads, a subfolder of the project) would otherwise make a new project
named after it on its first write and put the tasks there. So the
folder's name is the project for reads (`pm orient`, `pm status`: "not in
the DB"), and a write that would create a project that doesn't exist yet
from a plain folder is refused, exit 2, nothing written:

```
pm: error: /Users/me/Downloads is not a git repository and pm has no project downloads yet, so pm won't start one from the folder's name on a write (pm run in the wrong folder would make a stray project): to start project downloads here on purpose, run `pm project set --goal "..."` in this folder; to write to a project that exists, pass `-p NAME` or run pm in that project's folder.
```

The writes that used to create the project, and now refuse there: `pm
task add`, `pm sprint add`, `pm milestone add`, `pm request add`, `pm
squad add`, `pm kb add`, `pm kb import` (its `--dry-run` reads and
works). Every other write already needed the project to exist ("unknown
project 'downloads' (start it here with `pm project set`)").

Still working: `pm project set` (any field, or none) starts the project
on purpose; once it exists every write works without `-p`; `-p NAME`
names a project, which a write creates as before; a project created
elsewhere with `-p grant` is found by the folder named `grant`.

Inside a repository nothing changed: the repository's project (its
`pm.project` setting or its folder's name) is created by the first write,
as before. One code path does both (`cli.Context.ensure_project`; a test
lists every caller of `db.upsert_project`, so a new implicit creator is
caught).

Every command that needs a repository refuses with the same sentence (one
helper, `no_repo.error`, raised by `Context.repo_root` and `pm test`; a
`GitError`, so the code that falls back on one still does).

| Needs a repository (refuses with the sentence) | Works without one |
| --- | --- |
| `pm review`, `pm merge` (also `--into squad/NAME`), `pm test`, `pm gc`, `pm recover` with tasks in progress, `pm squad launch` (also `--dry-run`), `pm squad integrate`, `pm worker launch` | `pm orient`, `pm project set\|show`, `pm pm claim`, `pm task ...`, `pm comment ...`, `pm sprint ...`, `pm status`, `pm next`, `pm log`, `pm squad add\|list\|show\|archive`, `pm kb ...`, `pm triage ...`, `pm recover` with nothing in progress, `pm serve` and the board |

`pm squad archive` in the project's own plain folder has no squad branch
to check (there is no repository), so it archives without `--yes`; run
with `-p NAME` from another folder, pm can't tell, says the branch
couldn't be checked and offers `--yes`. `pm kb spike` works with `--from
FILE` (and a `Decision:` line or `--decision`); without it, it says there
is no repository to read the deliverable from.

## `pm project init-repo`

```
pm project init-repo [--dry-run] [--many-files] [--user-said TEXT]
```

It shows what it will do first, then does it. `--dry-run` shows the same
and writes nothing anywhere in the folder (git lists the files from a
throwaway repository in the temp folder):

```
pm project init-repo --dry-run: would make /Users/me/grant a git repository:
  files in the folder: 6, 51.0 MB
  first commit on branch main: 2 file(s), 3 bytes (with the new .gitignore)
  left out of the commit (listed in .git/info/exclude, so git leaves them alone; the files stay as they are):
    big.bin: 51.0 MB, over the 50.0 MB limit
    docs/env.txt: it looks like it holds a secret (API key, password)
    sub/: a git repository of its own (it keeps its own history)
  .gitignore: none yet, so a starter one is added (operating system and editor litter: .DS_Store ._* .Spotlight-V100 .Trashes .*.icloud Thumbs.db ehthumbs.db desktop.ini ~$* .~lock.*# *.swp *.swo *~ .#*)
  ignored by git:
    .DS_Store
    ~$draft.docx
  git config pm.project grant; no remote, nothing pushed; your files are not changed, moved or deleted
Nothing was written. To make it, run `pm project init-repo` (the user's command).
```

Without `--dry-run` the same lines say "making", followed by:

```
made: commit ef7b7aca77dd on main, 2 file(s) in it
your files: all 6 unchanged (size and time checked before and after)
Next: `pm orient` describes the repository; workers can now get their own copies and branches.
```

What it does:

- `git init`, base branch `main`, `git config pm.project <project>` (so pm
  finds the project however the folder is renamed). No remote; nothing is
  pushed.
- A starter `.gitignore` only when the folder has none, with operating
  system and editor litter only (the list above). A `.gitignore` the folder
  already has is kept byte for byte and decides alone.
- The first commit holds every file git doesn't ignore, except these,
  which are left out and listed with the reason in `.git/info/exclude`
  (git's own, uncommitted ignore list; delete a line to let git see that
  file):
  - files over 50 MB (scans, videos, archives grow a repository for good);
  - text files of 2 MB or less in which the existing secret check
    (`text_mask.kinds`, unchanged) finds a secret; larger and binary files
    are not read;
  - files pm can't read;
  - folders that are git repositories of their own.
- No git hook runs while it works: every git call passes `-c
  core.hooksPath=/dev/null`, so a hook the user's global config names
  (pre-commit, prepare-commit-msg, commit-msg, post-commit,
  post-index-change, reference-transaction, ...) doesn't run. `commit
  --no-verify` alone skips only pre-commit and commit-msg.
- A file's size for the 50 MB limit is read from the file itself: git on
  macOS lists a name composed (NFC) while the folder may hold it
  decomposed (NFD), and a lookup by git's name would miss it and skip the
  limit.
- It changes, moves and deletes none of the user's files: it records every
  file's size and modification time before and after and prints the
  result (the tests compare a SHA-256 of every file). The only new files
  are `.gitignore` (when there was none) and the `.git` folder. If a step
  fails, it removes the `.git` folder and the `.gitignore` it made.

Refused (exit 2, nothing written):

- a folder that is already a repository, or a worktree of one: "... is
  already a git repository: there is nothing to make (`pm orient`
  describes it)";
- a folder inside another repository: "... is inside the git repository
  at R, so pm won't make another one in it: run pm in R, or move the
  folder out of it first";
- the home folder, a folder holding it, and `/` (no flag allows these);
- a folder with a `.git` entry git can't read;
- more than 10,000 files, unless `--many-files`;
- git doesn't know the user's name and email (it says the two `git config
  --global` commands to run). They must be set by the user (`user.name`
  and `user.email` in git's config, or git's author and committer
  variables): git would otherwise guess them from the login and the
  computer's name (`Ada <ada@Adas-MacBook.local>`) and only warn, and the
  first commit keeps them for good.

### Who may run it

The user, checked as `pm plugin enable` is (`plugin_trust.trust_problem`:
no agent marker, and a terminal; `PM_PLUGIN_TRUST=1` only on a database
that isn't the real one). An agent is refused, with what to do:

- In a host session (`CLAUDECODE`, `CODEX_THREAD_ID`, `ANTIGRAVITY_AGENT`):
  "`pm project init-repo` is the user's decision: it makes the folder a git
  repository and commits its files, and pm never does that unasked
  (CLAUDECODE is set, so an agent is running this). Ask the user whether to
  make F a repository: they run `pm project init-repo` themselves in a
  terminal, or tell you to in so many words, and then you run it with
  --user-said "their words". `pm project init-repo --dry-run` shows what it
  would do and writes nothing". With `--user-said` it runs, and the words
  go into the first commit's message.
- An agent pm started (`PM_AGENT`: a squad lead or a worker run) is
  refused even with `--user-said`: it doesn't talk to the user.
- `--dry-run` works for anyone.

Where this differs from the plugin trust rule: the spike's step 5 lets the
PM run it "after the user's answer", and the user's decision allows it when
they tell the PM to in so many words, so a host agent may run it with the
user's words quoted. The skill tells the PM never to run it unasked.

## A folder a sync service copies

`no_repo.synced(path, home)` recognises these folders under the home folder
(by path; links are followed):

| Service | Paths |
| --- | --- |
| iCloud Drive | `~/Library/Mobile Documents/...`, `~/Library/CloudStorage/iCloud*`, and `~/Desktop` or `~/Documents` when iCloud Drive keeps them (it has `com~apple~CloudDocs/Desktop` or `Documents`) |
| Dropbox | `~/Dropbox`, `~/Dropbox (*)`, `~/Library/CloudStorage/Dropbox*` |
| OneDrive | `~/OneDrive`, `~/OneDrive - *`, `~/Library/CloudStorage/OneDrive*` |
| Google Drive | `~/Google Drive`, `~/GoogleDrive*`, `~/Library/CloudStorage/GoogleDrive*` |

`pm orient` (in a plain folder or a repository) and `pm project init-repo`
(first, before anything else) print the warning; it never blocks:

```
warning: /Users/me/Dropbox/grant is in Dropbox, which copies it to your other computers and the cloud. A repository's own files (the hidden .git folder) change many at a time, and Dropbox copying them while they change, or two computers changing the same repository, can corrupt it. pm's worker copies go to /Users/me/projects/.pm-worktrees/grant, outside it, but they record their work in this folder's .git. What to do: keep the project in a folder no sync service copies (move it, then run pm there), or pause Dropbox while pm works and use this project from one computer only. This is a warning: nothing is stopped.
```

When the worker copies' folder is synced too, the middle sentence says so
instead.
