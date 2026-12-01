section: Fixed
- Release: after the version bump two tests failed on `main` because docs and tests named the new version number and a plugin test pinned pm below it. They no longer name a version: the QA release tests compute the next minor, the docs say X.Y.Z.
