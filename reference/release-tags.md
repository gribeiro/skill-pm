## development.list

32 - **`scripts/release.py X.Y.Z|--major|--minor|--patch [--dry-run] [--no-push] [--skip-check REASON] [--trailer LINE]`** cuts a release on an up-to-date base branch: bumps the version (`pmtool/__init__.py`, `plugin.json`), moves `changes/` and `[Unreleased]` into a dated `CHANGELOG.md` section (`scripts/changelog.py collect --version`), commits "Release vX.Y.Z" (trailers from `--trailer` and `$RELEASE_TRAILERS`), makes the annotated tag `vX.Y.Z` with that section as its message and runs `git push --atomic origin BASE vX.Y.Z`, holding the base's merge lock throughout. It refuses, changing nothing, when the checkout is dirty, off the base, behind or diverged from origin, the tag exists, the version is not higher, a fragment is invalid, there is nothing to release, a `pm merge` is running or `scripts/check.sh` has not passed on this tree (known from a `pm merge` whose tests passed on it, a pass it recorded, or by running it); a rejected push removes the commit and tag again. `--dry-run` prints the version diff, the section, the tag and the push command; `--suggest` prints the next version (minor for new or changed behaviour, patch for Fixed/Security/Docs only). `docs/releasing.md` has the rest.

## docs.list

135 - `docs/releasing.md`: how a release is cut at each sprint close (`scripts/release.py`), what the version means before 1.0, and how to undo a tag.
