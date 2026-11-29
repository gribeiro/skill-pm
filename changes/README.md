# Changelog fragments

Don't edit `CHANGELOG.md` on a feature branch. Add one file here instead,
`changes/<task-slug>.md`, holding your entry as Markdown bullets:

```
- Board widget: what it does, in a sentence or two (`static/widget.js`).
```

Continuation lines are indented by two spaces. A first line
`section: Removed` files the bullets under `### Removed` instead.
`section: Fixed`, `section: Security` or `section: Docs` marks a fix-only
change (a sprint of only those is a patch release), `section: Breaking` a
change that breaks existing use; without a line the bullets count as Added.
`scripts/check.sh` validates the fragments (`scripts/changelog.py check`);
`scripts/release.py` moves them into a dated `CHANGELOG.md` section when a
version is cut (docs/releasing.md), in file-name order, and
`scripts/changelog.py preview` shows `[Unreleased]` with them in. A test
that checks a fragment's text reads it with `tests/changelog_entry.py`'s
`entry(SLUG)`, which still works once the fragment is released.
