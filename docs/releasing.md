# Releasing

SkillPM is versioned with git tags on GitHub: `vX.Y.Z`, one at each sprint
close. Tags only: there are no GitHub Release pages, no package and no CI
step. `scripts/release.py` does the whole thing in one command.

## Cutting a release

The PM does this after the sprint's last merge and before `pm sprint
close`, in the main checkout, on `main`:

```sh
scripts/release.py --suggest          # prints the next version, e.g. 0.4.0
scripts/release.py 0.4.0 --dry-run    # every check, then what would change
scripts/release.py 0.4.0              # for real
```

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

## The version number

`--suggest` reads what is pending (the fragments and anything already under
`[Unreleased]`): a **minor** when anything adds or changes behaviour
(Added, Changed, Removed, Deprecated, a fragment with no `section:` line),
a **patch** when everything is Fixed, Security or Docs.

Before 1.0 (now) the number promises little: a minor may change or remove
behaviour, and a `section: Breaking` fragment is still a minor, listed
first in its own `### Breaking` section so it can't be missed. From 1.0.0
on, Breaking makes it a major. 1.0.0 itself is the user's call.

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
