# Releasing

SkillPM is versioned with git tags on GitHub: `vX.Y.Z`, one at each sprint
close. Tags only: there are no GitHub Release pages, no package and no CI
step. `scripts/release.py` does the whole thing in one command.

## Cutting a release

The PM does this after the sprint's last merge and before `pm sprint
close`, in the main checkout, on `main`:

```sh
scripts/release.py --suggest          # prints the next version, e.g. X.Y.Z
scripts/release.py X.Y.Z --dry-run    # every check, then what would change
scripts/release.py X.Y.Z              # for real
```

QA (with `pm project set --qa`): `pm sprint close` files only the
sprint's targeted QA task (the suites that cover what the sprint changed).
For a release that is to get QA's full regression of every suite, run
`pm qa plan --full` right after `pm sprint close`: it files
`qa-full-<sprint-slug>` for the QA squad in the next sprint. Releases are
cut at every sprint close here, so which of them get the full run is the
user's call, not every one by default.

`--minor`, `--patch` or `--major` can stand in for the number. The commit's
trailer lines (co-author, session) come from `--trailer LINE` (repeatable)
or `$RELEASE_TRAILERS` (one per line); nothing is hard-coded.

It checks first and refuses with one sentence, changing nothing, when:
there is no `origin`; the checkout is not on the base branch or has
uncommitted or untracked files; the base is behind or has diverged from
`origin` after a fetch (ahead is normal: merges are not always pushed); the
version is not `X.Y.Z` or not higher than the current one; the version
files disagree; the tag exists here or on `origin`; a fragment is invalid
(`scripts/changelog.py check`); there is nothing to release; a `pm merge`
into the base is running (it holds the merge lock, `merge-<project>-
<branch>.lock` next to the pm database); `scripts/check.sh` has not passed
on this tree.

Then, holding the base's merge lock so no merge lands in between, it:

1. sets the version in `pmtool/__init__.py` and `plugin.json` (the only
   places it lives; `tests/test_release.py` fails if another file names
   it, history such as CHANGELOG.md and plugin version ranges aside);
2. moves everything under `[Unreleased]`, the `changes/` fragments
   included, into a new `## [X.Y.Z] - YYYY-MM-DD` section of
   `CHANGELOG.md` (`scripts/changelog.py collect --version`): a line
   counting the changes, then `### Breaking`, `### Added` (fragments with
   no `section:` line), `### Changed`, `### Deprecated`, `### Removed`,
   `### Fixed`, `### Security`, `### Docs`; it removes the fragments and
   leaves `changes/README.md` and an empty `[Unreleased]`;
3. regenerates README_AGENTS.md (`scripts/reference.py --write`) if the old
   version appears in it or in `reference/`;
4. commits "Release vX.Y.Z";
5. makes the annotated tag `vX.Y.Z` on it, whose message is the changelog
   section;
6. pushes both at once, `git push --atomic origin main vX.Y.Z`, never
   forced, and prints the tag's page on GitHub.

A step that fails undoes the earlier ones. If the push is refused (origin
moved since the fetch), the local commit and tag are removed again, so a
tag never exists on one side only, and it says to sync `main` and run the
release again. `--no-push` stops after the tag and prints the push command
to run later. `--dry-run` runs every check and prints the version diff,
the changelog section (which is also the tag message), the tag and the
commands, and writes nothing in the working tree, the index or the
branches (its fetch does update `origin/main`).

### How it knows the check passed

A release must not be the first time the suite runs on that commit, but a
20-minute `scripts/check.sh` again right after a merge that ran it is
waste. So, in order:

1. A `merge` (or `merge_batch`) event of the project in the pm database
   whose tests passed (`tests.returncode` 0) on a commit with exactly this
   tree, when the project's `test_cmd` is `scripts/check.sh`. After the
   sprint's last `pm merge`, `main` is that merge commit, so this is the
   usual case and nothing runs again.
2. A pass this script recorded for this tree (`release-checks.json` next
   to the pm database), so a `--dry-run` that had to run the check spares
   the real run.
3. Otherwise it runs `scripts/check.sh` itself and refuses if it fails.

`--skip-check REASON` skips it; the reason goes into the commit message.

### The checks on the bumped tree

A pass before the bump does not cover what only fails once the number
changes: a doc or test that names the next version (it becomes the current
one, which `tests/test_release.py` forbids), or a test pinned below the new
minor. So the script checks for both:

1. Before anything else is written or the long check runs, it looks for
   the new version in every tracked file other than the version files,
   `CHANGELOG.md`, `changes/` and `tests/test_release.py`, version ranges
   such as `>=X.Y.Z` aside (the same rule as that test). A hit is refused
   with the file and line, changing nothing; `--dry-run` refuses the same
   way.
2. After it writes the bump, the changelog and README_AGENTS.md, and
   before it commits, it looks again (a generated file may name the new
   version), then runs the test modules that read the running version
   (`tests/test_*.py` whose text names `__version__`, `read_versions` or
   `pm_version`, about ten of them) on the bumped tree, each test class
   in its own `scripts/run_tests.py`, side by side on half the cores,
   while still holding the merge lock. `$RELEASE_BUMPED_CHECK_CMD`
   runs a shell command instead (`scripts/check.sh` for the whole check a
   second time). `--dry-run` prints what would run.

If either fails, it puts the files back (the same undo as a failed
commit), refuses with one sentence naming the failed tests or the file
and line, and exits 1: nothing is committed, tagged or pushed. Fix the
cause on `main` (the fix's `pm merge` then counts as the check before the
bump) and run the release again. The tests on
the bumped tree are not run with `--skip-check`; the search for the new
version always is. Running the whole `scripts/check.sh` again was the
other choice: it would catch anything else a version change breaks, but
it doubles a long wait for what has so far been these two kinds of
failure.

## The version number

`--suggest` reads what is pending (the fragments and anything already under
`[Unreleased]`): a **minor** when anything adds or changes behaviour
(Added, Changed, Removed, Deprecated, a fragment with no `section:` line),
a **patch** when everything is Fixed, Security or Docs.

Before 1.0 (now) the number promises little: a minor may change or remove
behaviour, and a `section: Breaking` fragment is still a minor, listed
first in its own `### Breaking` section so it can't be missed. From 1.0.0
on, Breaking makes it a major. 1.0.0 itself is the user's call.

## Updating an install

An install is a clone with `~/.skillpm/app` linking to it (`install.sh`).
`pm update` moves that clone to the newest release:

```sh
pm update --check     # installed version, newest release, what it would do
pm update --dry-run   # every check, then the plan; changes nothing
pm update             # for real
pm update --to vX.Y.Z # a named release instead of the newest
```

**What it does.** It asks `origin` for its tags (`git ls-remote`), then
fetches origin's default branch into `refs/skillpm-update/`, so local tags
and branches are never overwritten. Only annotated `vX.Y.Z` tags count,
compared as numbers (`v0.10.0` is newer than `v0.9.0`); lightweight tags,
pre-releases (`v1.0.0-rc1`) and other forms are ignored. The newest
release is the highest of those tags whose commit is on the default
branch's history. A higher tag that is not (one pushed from a side branch,
by mistake or not) is ignored, not a reason to refuse: `pm update --check`
says so on its own line ("Ignored vX.Y.Z on origin: it is not on the
history of origin's default branch (main), so it is not a release pm
update installs."), `--json` lists it under `ignored`, and the automatic
update's line on Settings names it, so one stray tag never stops anyone's
updates. Deciding this fetches nothing more: the default branch's history
is already fetched, a tag whose commit isn't in it is not on it, and git
runs a fixed number of times however many tags origin has (300 tags cost
about as much as one). Then the chosen tag is fetched into the same place
and checked: an annotated tag object of that name, pointing where
`ls-remote` said, on the default branch. When HEAD is behind the newest
release:

1. it backs up the database with SQLite's backup API to
   `<home>/backups/pm-before-update-<from>-to-<to>-<time>.db` (always: a
   new version may migrate the database, and older code cannot open a
   migrated one). It keeps the newest 5 of its own backups there, and
   the newest 5 that `update.json` says were taken right before a schema
   migration (the restore point a `--to` past that migration names), and
   removes older ones of exactly that name, and says how many it removed;
   any other file in `backups/` (`pm project rename`'s, a copy you made)
   is never touched;
2. on the default branch (`main`) it fast-forwards to exactly the tag's
   commit (`git merge --ff-only`); on any other branch, or a detached HEAD,
   it checks the tag out detached and says how to go back (`git -C
   <checkout> switch <branch>`). Never a merge commit, a rebase or a forced
   checkout; a switch that fails midway is put back on the old commit
   (`git reset --keep`, which refuses to lose a file) and says so;
3. it records the update (`<home>/update.json`: from, to, when, the
   backup; `pm update --check` and `pm home status` show it) and logs an
   `app_update` event;
4. when `install.sh` differs between the two versions it runs the new
   `./install.sh` with the host flags (`--claude`, `--codex`,
   `--antigravity`) of the host links that point at the install now; when
   it is the same, the links are already right and nothing runs;
5. a running board server moves to the new code (`pm serve --refresh` in a
   new process, the hand-over `pm merge` uses; the server's own watcher
   would do it within seconds anyway);
6. it prints the old and new version and the tag's message (the release's
   changelog section), cut to 40 lines with a pointer to `CHANGELOG.md`.

The database migrates itself the next time a `pm` command opens it (as on
any upgrade, `docs/storage.md`); the output says when that will happen.

**When it does nothing.** Already at the newest release, or a development
checkout ahead of it (HEAD contains the tag's commit, as the maintainer's
`main` usually does): "nothing to update", exit 0.

**When it refuses** (exit 1, one sentence, nothing changed): this pm is
not the installed one (a worktree or another clone never moves the
install); `~/.skillpm/app` is not a link to the top of a git checkout (no
other install layout is supported, Windows included); no `origin`; local
changes to tracked files; HEAD has commits the tag does not contain; an
untracked file is where the new version adds one; a squad lead, a `pm
worker` run, a request assistant or a `pm merge` is running (listed; there
is no override); git has a merge or rebase half done; another `pm update`
is running; origin can't be reached or the fetch takes more than 120
seconds (`PM_UPDATE_FETCH_TIMEOUT_S`; git's own last line is quoted;
`GIT_TERMINAL_PROMPT=0` and ssh's `BatchMode` keep it from waiting for a
password, so check your credentials with `git fetch origin` in the
checkout); origin has no release tag, or none on the history of its
default branch (it names the tags it ignored); the tag is not on origin
or is not an annotated tag object of that name; `--to` names a tag that
is not on the history of origin's default branch; `--to` goes back past a database migration (the
older code cannot open the newer database: it names the backup `pm update`
took before leaving that release, or, when that one is gone, the newest
one taken before a migration at a schema that release opens; when neither
is left it says the backup was removed). `--to` may go back only from a released
commit, and always detaches.

Exit codes: 0 updated, nothing to update, or (`--check`, `--dry-run`) it
would update; 1 refused; 2 pm's own errors (a usage error, an unfinished
`pm home migrate`).

**What it trusts.** `pm update` runs whatever code the newest tag points
at, on your machine, with your permissions, the next time `pm` (or a host
session's `/pm`) starts. It trusts the repository, not the tag: there is
no signature check, because releases are not signed. Anyone who can push
a tag and a commit to the repository's default branch (a collaborator, or
someone with a stolen token) can make your next `pm update` run their code;
the checks above only stop a stray tag (lightweight, renamed, or on a side
branch), not an attacker with push access. Keep push access to the
repository as tight as access to your machine, use `pm update --check` and
read the changelog it prints before updating, and turn the automatic
update off (below) and run it yourself if that matters to you.

**The automatic update.** The board server that `pm serve --ensure`
starts (the one that restarts itself on new code) runs `pm update` for
you, about once a day, when nothing is running. It runs whatever is tagged
on the repository's default branch, exactly as `pm update` would. Turning
it off stops every check: no fetch, no git command, nothing.

- **The switch:** Settings > Updates, "Update automatically", or the
  global pref `update.auto` (`pm prefs set update.auto false --global`;
  `true` or unset is on, the default). It is one setting for the install,
  never per project.
- **When:** the first check comes 10 to 60 minutes after the board server
  first sees the switch on; after that, every 24 hours plus up to an hour
  of jitter, so installs don't all fetch at the same minute. The time is
  kept in `<home>/auto-update.json`, so restarting the board never checks
  again at once.
- **Busy:** while a worker, squad lead, merge or request assistant runs
  (`pm update`'s own refusal, with no way round it), git is half done in
  the checkout, or another `pm update` holds its lock, nothing is updated
  and the next try is about an hour later, until pm is idle.
- **Every other refusal is a quiet skip** until the next daily check: local
  changes, local commits, a development checkout ahead of the release (the
  maintainer's checkout: never moved), no origin, no release tag, an
  untracked file in the way, or a failed fetch (offline, or a private
  repository git can't read without asking for a password: it never
  prompts). Settings > Updates shows the reason in plain words; nothing
  else on the board does, and nothing is retried before the next day.
- **Never here:** a board that runs from a checkout that is not the
  installed app (a worktree, another clone), a board started in a
  terminal (`pm serve`: Check now still works there), a test or a
  temporary `HOME` or data folder, or `PM_AUTO_UPDATE=0` in the server's
  environment. Settings says which.
- **The update** is `pm update --json` in a new process (the server still
  runs the old code), so it is exactly the manual one: a database backup,
  the switch, the record, one `app_update` event (with `"by": "auto"`;
  Activity shows "Updated SkillPM from 1.2.0 to 1.3.0 automatically"), and
  the board moved to the new code. Open pages show their new-version
  reload notice. Two board servers on one home, or a board and a `pm
  update` you run, never both update: each check holds
  `<home>/auto-update.lock`, and `pm update` holds its own lock.
- **Backups:** as after any `pm update`, pm keeps the newest 5
  `pm-before-update-<from>-to-<to>-<time>.db` files in `<home>/backups/`,
  and the newest 5 taken before a schema migration, and removes older
  ones of that name. Nothing else in that folder is ever
  removed.
- **Check now** (Settings > Updates) checks at once; with the switch on
  and nothing running it also updates. With the switch off it only
  checks.

**For code that updates by itself** (the automatic update): call
`pmtool.update.check()` for the data `pm update --check --json` prints (it
changes nothing in the working tree, so it is safe in any process), and
`pmtool.update.apply_in_new_process()` to update: it runs `pm update
--json` in a new process, because the process that switches the checkout
must end right after it (it still runs the old code, and importing a
module of the new version into it mixes the two).

## Undoing a tag

Only the user decides to delete a tag that has been pushed: someone may
already have fetched it. The PM reports a wrong tag under Needs you and
does nothing else.

A tag that was not pushed yet (`--no-push`), and its commit:

```sh
git tag -d vX.Y.Z
git reset --hard HEAD~1      # only if the release commit is the last one
```

A pushed tag, when the user says so:

```sh
git push origin :refs/tags/vX.Y.Z    # delete it on GitHub
git tag -d vX.Y.Z                    # and here
```

The release commit on `main` stays (it was pushed with the tag; never
rewrite pushed `main`). To fix a bad release, cut the next patch version
instead.
