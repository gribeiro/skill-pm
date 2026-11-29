## triage.commands

10 | `pm triage add TITLE --detail D [--from SLUG] [--label L ...] [--priority P] [--source worker\|pm\|qa]` | file a finding (`--from`: the task it was found during; `--priority`: a suggestion; source `pm` by default) |

20 | `pm triage list [--status S]` | the queue (default: `new`, oldest first; `snoozed`, `accepted`, `declined`, `duplicate` or `all`), plus `counts` |

30 | `pm triage show ID` | one item |

40 | `pm triage accept ID [--slug S] [--title T] [--priority P] [--sprint NAME] [--label L ...] [--parent SLUG]` | make a backlog task from it |

50 | `pm triage decline ID --reason R` | decline it (a reason is required) |

60 | `pm triage duplicate ID SLUG` | mark it a duplicate of a task |

70 | `pm triage snooze ID --until TIME` | hide it until a time, or until the next sprint starts |

80 | `pm triage reopen ID` | put a declined, duplicate or snoozed item back to `new` |

## triage.notes

10 - Accepting makes the task with the item's title and detail, priority the suggested one (else `P2`), no sprint unless `--sprint` (the PM plans it), the item's labels plus `triaged` (and any `--label`), owner `pm`, and the note "From triage #N (found during SLUG)"; the item keeps the task as `task`. `--parent` makes it a sub-task.

20 - Marking a duplicate adds the item's detail to the task as a comment while the task is open, so nothing is lost.

30 - Flaky tests file themselves: `pm merge` and `pm squad integrate` add an item `Flaky test: <id>` (labels `flaky`, `test`) for each `FLAKY:` line of a passing test run, once; a repeat bumps its "Seen N times" line (event `triage_seen`). See [`pm merge`](#git-review-test-merge-recover-gc).

40 - `--until` takes a UTC time (`2026-12-01T09:00:00Z`), a date (`2026-12-01`: 09:00 local), `tomorrow` (09:00 local), a duration (`90m`, `4h`, `2d`, `1w`) or `next-sprint` (until the first planned sprint starts). A snoozed item whose time has come reads as `new` again; nothing runs in the background.

50 - An accepted item can't be reopened while its task exists. Dropping a task clears the items' links to it. Every item in `--json` output has `id`, `title`, `detail`, `source` (`worker`, `pm`, `you`, `qa`, `assistant`), `from_task`, `labels`, `suggested_priority`, `status`, `task`, `reason`, `snoozed_until`, `created` and `updated`. `pm status --json` has `triage: {new: N}`, and `pm status` says "Triage: N new" when there are any.
