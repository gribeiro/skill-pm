section: Fixed
- Knowledge page: Confirm, Refute and Correct outcome go through the same check as `pm kb confirm`,
  so the same observation sent twice (a retried request, a second tab) is stored once; the route
  answers `already_recorded: true` and the page says "Already recorded" under the attempt and
  announces it. The outcome form sends one request at a time, so a double click or a second
  Ctrl+Enter sends one (`plugins/builtin/kb/plugin.py`, `kb-forms.js`, `kb-entry.js`).
