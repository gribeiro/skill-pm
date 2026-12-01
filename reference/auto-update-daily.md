## settings.list

65 - **Updates:** the automatic update ([Updating an install](docs/releasing.md#updating-an-install)): the switch "Update automatically" (the global pref `update.auto`, on by default), the installed version, and when known the newest release, the time of the last check, the next check and the last automatic update; one line says why the last check did not update, in plain words ("This install has local changes (2 files), so pm does not update it.", "This install is a development checkout ahead of the newest release ...", "Couldn't reach the repository ..."), or why this board never checks (a checkout that is not the installed app, a test or temporary home, a board started in a terminal). "Check now" checks at once and, with the switch on and nothing running, updates; the board then moves to the new code and the page offers its reload. "Recent updates" lists the last five, automatic or by `pm update`; each is also an `app_update` event in Activity.

## json-api.routes

341 | `GET /api/auto-update` | `{enabled, source, key, installed, runs_here, why_not, can_check, checking, applying, last_check {at, kind, reason, detail?, ignored?, installed, newest, by}, next_check, last_auto {from, to, at}, history}`: the automatic update's switch and state (Settings > Updates) |

342 | `POST /api/auto-update/check` | Check now: starts one check in the background (with `update.auto` on and nothing running, also the update) and answers 202 `{started, status}` at once; 409 when one runs already or this board never checks (it says why); loopback clients only |

## preferences.notes

30 - `update.auto` (global only, `true`/`false`; `pm prefs set update.auto false --global`): the automatic update, on unless `false`. On, the board server `pm serve --ensure` started checks about once a day (with jitter; the time is kept in `<home>/auto-update.json`, so a restart does not check again) and, when a newer release exists and no worker, squad lead, merge or request assistant runs, does what `pm update` does; busy, it tries again about every hour. Every refusal of `pm update` (local changes, a development checkout ahead of the release, no origin, no tags, a failed fetch) is a quiet skip until the next day, shown on Settings > Updates. `pm update` keeps the last 5 `pm-before-update-*` backups, and the last 5 taken before a schema migration. Off: no check and no fetch at all. A project value is refused. It installs whatever is tagged on the repository's default branch (docs/releasing.md, "What it trusts").
