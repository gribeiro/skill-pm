## inbox.commands

10 | `pm inbox [--unread] [--snoozed] [--tasks] [--limit N]` | the board's Inbox: "Waiting on you", "Failures and QA bugs", "Results" (a roll-up per sprint; `--tasks` lists its merges), then a summary line; marks nothing read |

20 | `pm inbox read KEY\|--all [--unread]` | mark an item (or every item that isn't snoozed or waiting on you) read, or unread |

30 | `pm inbox seen` | record that you looked (items after it are marked New on the board); nothing becomes read |

40 | `pm inbox snooze KEY --until TIME\|--until-change\|--clear` | hide an item until a UTC time (or `1h`, `30m`, `2d`), until its task gets a new event, or show it again |

## inbox.notes

10 - Items are computed from the event log of the last 30 days (`pmtool/inbox_feed.py`, the same function as `GET /api/inbox`), in three sections, newest first in each; a section with nothing in it is left out. **Waiting on you**: one item per task that needs you now (ready for your review, blocked, sent to you; key `task:<slug>`), with why and since when, gone by itself once the task no longer needs you; the assistant's questions or failure on a request you haven't answered (`request:<id>`); auto-push paused (`push`). These can't be marked read away, only snoozed. **Failures and QA bugs**, until resolved: a failed or abandoned run (until a later run went fine or the task merged), a QA bug (until it is done), a plugin refusal (until the merge or run went through), a squad lead that needs a resume (`squad:<name>`, until it is resumed), a failed push (until a push succeeds). **Results**: one roll-up per sprint of merged tasks (`sprint:<name>:merged`, whitespace as `_`; `nosprint:merged`), naming merges whose tests failed or that had warnings and the sprint's close; read again unread when a newer merge joins it ("2 new"); closed sprints beyond the last two share one "Earlier sprints" row (`sprints:earlier:merged`, never unread); QA reports, and the PM's answers to your requests. Everything else (comments from the PM or workers, tasks sent back after review, sprints started, renames, problems resolved, tasks with routine updates) is one summary line with counts for the last 7 days. What you did on the board (events with source `local-board`), your own comments and requests are not items. An item is unread until you read it, and again when a newer event joins it; read and snooze state is stored in the database (`inbox_state`), so every browser and the CLI agree; a merged task read under its old `task:<slug>` key stays read in its roll-up.
