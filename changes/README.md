# Changelog fragments

Don't edit `CHANGELOG.md` on a feature branch. Add one file here instead,
`changes/<task-slug>.md`, holding your entry as Markdown bullets:

```
- Board widget: what it does, in a sentence or two (`static/widget.js`).
```

Continuation lines are indented by two spaces. A first line
`section: Removed` files the bullets under `### Removed` instead.
`scripts/check.sh` validates the fragments (`scripts/changelog.py check`);
`scripts/changelog.py collect` moves them into `CHANGELOG.md` at release
time, in file-name order, and `preview` shows the result without writing.
