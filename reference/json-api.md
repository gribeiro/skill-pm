## json-api.routes

10 | `GET /api/projects` | all projects (`hidden` 1: left out of the board's picker and All projects), plus `renamed`: `{old name: current name}` for projects `pm project rename` renamed |

20 | `GET /api/projects/<name>` | one project |

30 | `POST /api/projects/<name>` | `pm project set` from the board (Settings): one or more brief fields, or `hidden`; returns the project and `changed`; logged with source `local-board`. Bad values: 400 with `field` |

40 | `GET /api/projects/<name>/hosts` | `pm pm status`: `{project, preferred, connected_minutes, pm_stale_minutes, pm, stale, connected, active, choices}` |

50 | `PUT /api/projects/<name>/hosts` | `{preferred: "any"\|"claude-code"\|"codex"\|"antigravity"}`: `pm pm set --preferred` from the board (Settings; loopback clients only); returns the `GET` payload |

60 | `GET /api/projects/<name>/pm-check` | when the PM session last read the requests waiting on it and whether one is running: `{project, pm_checked, pm_session: {state: waiting\|running\|quiet\|gone, why, last_seen, host, wait_since}}` (`pmtool/pm_presence.py`) (`pm_session` null while hosts are off); the board's request wait lines poll it |

70 | `GET /api/projects/<name>/qa` | the QA option: `{enabled, squad, scope, squad_exists}` |

80 | `PUT /api/projects/<name>/qa` | `{enabled: bool}`: `pm project set --qa/--no-qa` from the board (Settings; loopback clients only); returns the `GET` payload plus `created_squad` |

90 | `GET /api/tasks?project=&status=&squad=&archived=&sig=` | tasks, each with `comment_count`; `squad` needs `project` and is a squad name or `(supervisor)` for tasks in no squad; `archived`: `0` (default, left out), `1` (included, each with `archived: true\|false`) or `only`; `archived_count` counts them in scope; `sig=1`: `archived_sig`, their fingerprint |

100 | `GET /api/tasks/<project>/<slug>?events=&skip=` | a task (with `archived`, so a link opens an archived task too), its newest events (default 20, max 200; `skip` leaves out the comma-separated kinds first: the task sheet skips quiet kinds), `events_more`, `runs` and `run_summary` |

110 | `GET /api/events?project=&since=&limit=&skip=&hidden=` | events with id > `since`; `skip` leaves out kinds before `limit` applies; `hidden=0` without `project` leaves out hidden projects; with `project`, global pref writes come too; for a renamed project, `renamed_to` names its new name |

120 | `DELETE /api/sprints/<project>/<sprint>?force=` | delete an empty planned sprint, as `pm sprint delete`: `{sprint, goal, plans, views: [{id, name}], snoozes: {moved, until, woke}, roadmap}`; 404 for an unknown sprint, 400 when it isn't planned or has tasks or updates, 409 when a goal request was planned into it (`force=1` deletes it anyway) |

130 | `GET /api/sprints?project=` | sprints: active, then planned by position, then closed (latest first); `retro` is an object. Without `project`, every project's, each with its `project` |

140 | `GET /api/milestones/<project>` / `POST ...` | the project's milestones with their progress (`{project, milestones}`, open first) / add one as you: `{name, goal?, target?}` (`target` `YYYY-MM-DD` or empty), 201 and the milestone; a bad value: 400 with `field` |

150 | `POST /api/milestones/<project>/<id>` / `.../close` / `.../reopen` | `{name?, goal?, target?}`: rename it or change its goal or target (the milestone and `changed`) / `{force?}`: close it (409 while a sprint of it is open, unless `force`) / `{}`: reopen it |

160 | `POST /api/milestones/<project>/<id>/move` | `{before: id}` \| `{after: id}` \| `{top: true}` \| `{bottom: true}`: change its place in the list (open ones stay first), as `pm milestone move`; `{project, moved, milestones}` (every milestone with its progress) |

170 | `POST /api/sprint-milestone/<project>` | `{sprint, milestone}`: put a sprint in a milestone (its name) or in none (`""` or `null`), as `pm sprint set NAME --milestone M`; `{sprint, milestone, milestones}`; 404 with `field` for an unknown sprint or milestone, 400 for a closed milestone |

180 | `GET /api/sprint-updates/<project>` / `GET .../<project>/<sprint>` | sprint updates, newest first: the project's (`{project, updates}`) / one sprint's (`{project, sprint, updates}`); each `{id, project, sprint, health, body, author, created}` |

190 | `POST /api/sprint-updates/<project>/<sprint>` / `DELETE .../<sprint>/<id>` | `{health, body}`: post as `you` (201 and the update; a bad health or empty body: 400 with `field`) / delete one of your own (the PM's or a worker's: 403) |

200 | `GET /api/stats?project=&sprint=` | the `pm stats --json` payload; `sprint` defaults to the active sprint (else all), `all` = every sprint |

210 | `GET /api/transcript/<project>/<slug>?run=&after=&limit=&tail=` | a run's agent transcript (default: the latest run with one): `{run, runs, state, message, source, items, next, more, counts, bytes}`; `state` is `live`, `archived` or `missing`; page with `after` = the last `next`. Only the recorded file is read; secrets are masked |

220 | `GET /api/themes` | `{default, attribute, themes: [{id, name, author, licence, credit, description, fonts, preview: {light, dark, style}}]}`: the board's themes, the default first (one per file in `pmtool/static/themes/`; one that breaks the contract is left out; [docs/design/themes.md](docs/design/themes.md)) |

230 | `GET /api/transcripts/<project>` | `{tasks: {slug: {run, open}}}`: tasks with a transcript recorded (the cards' Transcript button) |

240 | `GET /api/squads?project=&sprint=&archived=` | one row per squad plus the `(supervisor)` bucket: counts, needs-you, escalations, in-progress tasks; archived squads only with `archived=1` (each row has `archived`, `archived_at`); `archived: {count, shown, names}` either way |

250 | `GET /api/squads/<project>/<name>` | one such row (an archived squad's too) |

260 | `GET /api/squads/<project>/<name>/archive` | what archiving the squad would meet, without doing it: `{squad, archived, archived_at, refused: {reason, message}\|null, open: [{kind, text, ...}]}` ([Archiving a squad](#archiving-a-squad)) |

270 | `POST /api/squads/<project>/<name>/archive` / `POST /api/squads/<project>/<name>/restore` | `{confirm?}`: archive it as you; 409 `{error, reason: "open", open}` unless `confirm` (stops a running lead); 200 `{squad, archived_at, open, stopped}` / `{}`: restore it; 409 `{error, reason: "scope", conflicts}`; 200 `{squad, overlaps}`. Refusals: [Archiving a squad](#archiving-a-squad) |

280 | `GET /api/squads/<project>/<name>/messages?after=&limit=` | the squad's message thread as you (`pm squad thread NAME --json`; never marks it read): `{project, squad, messages: [{id, author, kind, body, data, created}], total, last_id, question, reads, unread, caller, lead, notices}` ([docs/squad-messages.md](docs/squad-messages.md)) |

290 | `POST /api/squads/<project>/<name>/messages` / `POST /api/squads/<project>/<name>/answers` | your message to the squad (`{body}`) / your answers to its lead's open question (`{answers: [{selected, other}]}`); 201 and `{message, thread, lead}`; a stopped lead is woken with it (`pm squad wake`, detached); `lead`: what that did for the lead (`waking`, `running`, `none`...) |

300 | `POST /api/squads/<project>/<name>/read` | `{upto?}`: you read the thread up to that message (default: the newest); `{reads, thread}` |

310 | `GET /api/squads/<project>/<name>/delivery` | whether your messages reached the squad's lead: `{project, squad, reads, read_at: {you, pm, lead}, lead: {state: running\|stopped\|idle, alive, status}}` (`read_at`: when each last read the thread, or null); never marks anything read |

320 | `GET /api/squad-messages/<project>` | every squad's thread in brief: `{project, squads: [{squad, total, last_id, unread: {you, pm, lead}, question}], questions}` |

330 | `GET /api/home` | `pm home status --json`: where the data is, why, and whether a migration is available or in progress |

340 | `GET /api/info` | `{pid, db, url, build, self_restart}` of this server |

350 | `GET /api/build` | `{build, disk, stale, self_restart, restarting, waiting, restart_error, failed_build, attempts}`: the code this server started with, the code on disk now, whether they differ, and how the server is moving to it by itself (see [Live updates](#live-updates-and-a-stale-server)) |

360 | `GET /api/plugins` | the installed [plugins](#plugins) (name, version, origin, enabled, status, error), the board modules and stylesheets of the mounted ones, and `reserved_keys` (`{keys, go_keys}`: the board's own keys) |

370 | `PUT /api/plugins/<name>` | `{enabled: bool}`: turn an installed plugin on or off (Settings > Plugins; loopback clients only; adding one is `pm plugin add`) |

380 | `GET /api/x/<plugin>/...` / `POST ...` / `PUT ...` | a mounted plugin's own routes, up to 6 segments after its name (the built-in `gitlinks`, `kb` and `burnup` routes have rows of their own); writes from loopback clients only |

390 | `GET /api/x/gitlinks/<project>` | (built-in plugin `gitlinks`) the cards' git chips: `tasks` maps a slug to `{merged, into}` or `{commits, branch}`; `available` and `reason` say whether the repository was found |

400 | `GET /api/x/gitlinks/<project>/<slug>` | (built-in plugin `gitlinks`) a task's `branch`, `state` (`branch`, `merged`, `none`), `ahead`/`behind`, `commits`, `diff`, `merge` and `diff_command` (read-only git) |

410 | `POST /api/tasks/batch` | `{project, slugs, changes}` (at most 200 slugs; `changes`: `status`, `priority`, `owner`, `sprint`, `model`, `size`, `labels_add`, `labels_remove`): each task as the single edit, not all-or-nothing; `{batch, updated, refused: [{slug, error}]}`; its `board_edit` events share the `batch` id |

420 | `POST /api/tasks/<project>/<slug>` | edit `status`, `priority`, `owner`, `notes`, `sprint` (`""` = no sprint; unknown or closed: 400), `labels` (a list), `model` (a registered, enabled model; `""` routes by the rules) or `size` (`S`, `M`, `L`, `""`) |

430 | `POST /api/tasks/<project>/<slug>/rank` | `{before\|after: SLUG, top\|bottom: true, status?, group?}`: place the task in the [manual order](#what-it-shows) (`status` moves it to that lane first; `group`: slugs that follow it, a multi-card drag); `{tasks, moved, rebalanced}`; a bad position: 400 with `field` |

440 | `GET /api/comments/<project>/<slug>` | a task's thread: `comments` (oldest first) and `runs` (with each review `verdict`) |

450 | `POST /api/comments/<project>/<slug>` | `{body}`: comment as `you` (the board can't pick another author); 201 and the comment. Empty or over 16 KiB: 400 |

460 | `PUT /api/comments/<project>/<slug>/<id>` / `DELETE ...` | edit (`{body}`) / delete one of your own comments; the PM's or a worker's: 403 |

470 | `GET /api/comments/<project>?author=&since=` | every comment of the project (`since`: an event id), with `latest_event_id` |

480 | `GET /api/x/kb` | (built-in plugin `kb`) `{projects: {name: true\|false}}`: whether the knowledge base is on for each project (the board shows its page, header link, `G` then `K` and the task sheet's Knowledge section only where it is) |

490 | `GET /api/x/kb/<project>?q=&kind=&tag=&task=&removed=&limit=` | (built-in plugin `kb`) the knowledge base's entries as `pm kb list --json` gives them (`{project, entries}`), or with `q=` as `pm kb search --json` (`{project, query, results}`); off for the project or unknown: 404 |

500 | `GET /api/x/kb/<project>/<slug>?history=&markdown=` | (built-in plugin `kb`) one entry as `pm kb show --json` gives it (`history=1` adds `history`, `markdown=1` adds `markdown`), plus `transcripts` (`{task: [run, ...]}`: the runs named in its provenance that have a transcript, which the board links to the viewer) |

510 | `POST /api/x/kb/<project>` | (built-in plugin `kb`; every write below is yours: author `you`, host `board`, text stored as typed, the page token needed; off for the project: 404) `{slug, title, kind?, summary?, body?, tags?, tasks?}`: add an entry as `pm kb add` does; 201 and the entry |

520 | `PUT /api/x/kb/<project>/<slug>` | (built-in plugin `kb`) `{title?, summary?, body?, kind?, tags?}` (`tags`: the whole new list): change an entry as `pm kb edit` does; the entry plus `changed` |

530 | `POST /api/x/kb/<project>/<slug>/attempts` | (built-in plugin `kb`) `{change, rationale?, predicted?, files?, outcome?, observed?, observer?, task?, run?, commit?}`: append an attempt as `pm kb attempt` does (`observer`: who will observe its outcome); 201 and the attempt. No route changes an attempt |

540 | `POST /api/x/kb/<project>/<slug>/attempts/<seq>/outcome` | (built-in plugin `kb`) `{status, observed?, correct?}`: record what attempt `seq` did, once; `correct: true` adds a correction that keeps the first (as `pm kb outcome --correct`); the attempt |

550 | `POST /api/x/kb/<project>/<slug>/remove` / `.../restore` | (built-in plugin `kb`) `{}`: hide an entry (a soft delete: it leaves lists, search and briefs) or bring it back; the entry |

560 | `POST /api/x/kb/<project>/<slug>/link` / `.../unlink` | (built-in plugin `kb`) `{task}`: link the entry to a task of the project, or remove the link; `{entry, task, linked}` |

570 | `GET /api/x/burnup?project=&sprint=` | (built-in plugin `burnup`) the `pm stats --burnup --json` payload for one sprint (default: the active one); `all` or no active sprint: 400 |

580 | `GET /api/views/<project>` / `POST ...` | the project's saved views (`{project, views, builtin}`) / save one: `{name, definition, position?}`, 201 and the view; a taken or built-in name: 400 with `field` |

590 | `PUT /api/views/<project>/<id>` / `DELETE ...` / `PUT /api/views/<project>/order` | change a view's `name`, `definition` or `position` / delete it / `{ids}`: reorder |

600 | `GET /api/favourites/<project>` / `POST ...` | the project's favourites by position (tasks with `title` and `status`, views with `name`) / star `{kind: task\|view, ref, position?}` (201) |

610 | `DELETE /api/favourites/<project>/<kind>/<ref>` / `PUT /api/favourites/<project>/order` | un-star / `{items: [{kind, ref}]}`: reorder; each returns `{project, favourites}` |

620 | `GET /api/insights/findings?project=&window=&all=` | as `pm insights --json`: `{project, generated, window: {kind, sprints, since, label, phrase}, questions: [{id, title, findings}], findings, more: {question: n}, notes}`; `window`: `sprint`, N (default `3`) or `all`; `all=1`: no cap of 5; bad window or all: 400; unknown project: 404 |

630 | `GET /api/insights/<project>/current` | the analyst's conclusions as `pm insights show --json`: `{project, run, latest, insights: [{id, key, rank, headline, facts, why, change, trend, actions, receipts, provenance, state, folded, acted, reactions, history}], counts}` ([docs/insights-store.md](docs/insights-store.md)) |

640 | `GET /api/insights/<project>/<insight>/actions/<n>` / `POST /api/insights/<project>/<insight>/actions/<n>` | what action N's dialog opens with (N: the action's 0-based `index`): `{insight, action, kind, label, fields}` / take it with the dialog's fields, or `{ref}` to link what exists: 201 + `{insight, made}` (`made`: the follow-up, as in the insight's `acted`) |

650 | `POST /api/insights/<project>/<insight>/ask` | `{text}`: ask the analyst about it, as you: 202 `{question, insight}`; the thread is in `current`; 400 empty or the sixth, 409 while one runs ([docs/insights-store.md](docs/insights-store.md), 14) |

660 | `POST /api/insights/<project>/<insight>/react` | `{kind: dismissed\|wrong\|undo, text}` (a reason for both folds): `{insight, corrections, kept}`; the board reacts as you ([docs/insights-store.md](docs/insights-store.md), section 12) |

670 | `GET /api/insights/<project>/history/<key>` | one conclusion across finished runs, as `pm insights history KEY --json`: `{project, key, insights: [{run, insight, at, rank, headline, state}]}` |

680 | `POST /api/insights/<project>/run` / `GET /api/insights/<project>/run` | `{}`: start the analyst as you: 202 + `{run, launch: {session, log, max_turns, budget_usd, model}}`; 409 while one runs, 400 when the assistant is off / the latest run, settled first: `{latest, launch}` ([docs/insights-store.md](docs/insights-store.md), 13) |

690 | `GET /api/insights/<project>/runs?limit=` / `GET /api/insights/<project>/runs/<run>` | the analyst's runs, newest first (`pm insights runs --json`) / one run's conclusions (the payload of `current`) |

700 | `GET /api/needs?project=` | Needs you as questions ([docs/needs-you.md](docs/needs-you.md), section 5): `{project, items, answered, kept, count}`; each item has `key` (`task:SLUG`, `squad:NAME`, `request:ID`), `kind`, `asker`, `question` and `questions` with their choices; no `project`: every project not hidden |

710 | `POST /api/needs/<project>/answer` / `.../undo` | `{key, answers: [{selected: [label], other}], confirm?, seen?}`: answer, as `pm task answer` (409 `{confirm}` for a choice that throws work away, `{stale: true}` when the question changed) / `{key: task:SLUG}`: take the last answer back while unread (also `squad`, `lead`); both return `needs` |

720 | `GET /api/inbox?project=&unread=&limit=&before=&snoozed=` | the Inbox, as `pm inbox --json`: `sections`, `summary`, `waiting` (the badge), `readable` (what Mark all read reads), `items` (each with `key`, `section`, `title`, `unread`, a roll-up's `members`...), `more`; `before`: the last item's `event_id`; the board asks `limit=1` unless the Inbox shows |

730 | `POST /api/inbox/read` / `.../snooze` / `.../seen` | `{project, key \| all: true, read?}` mark read or unread (`all` leaves what waits on you) / `{project, key, until \| until_change: true}` snooze (`until: null` un-snoozes) / `{project}` record "seen"; an unknown key: 404 |

740 | `GET /api/templates?project=` | the task templates (built-in, user and the project's repository's): `{templates: [{name, origin, description, title_prefix, priority, owner, labels, body, headings, blanks}], warnings}` |

750 | `POST /api/tasks` | add a task as `pm task add` does: `{project, title, slug?, detail?, priority?, owner?, sprint?, parent?, template?, insight?}` (as `--template`, `--insight`); 201 and the task, logged as `task_add` with source `local-board`. Bad values: 400, a taken slug: 409, both with `field` |

760 | `POST /api/relations/<project>/<slug>/parent` | `{parent}`: make the task a sub-task (`""` = top level); a bad parent: 400 with `field` |

770 | `POST /api/relations/<project>/<slug>`, `DELETE /api/relations/<project>/<slug>/<other>?kind=` | add `{kind: duplicate\|related, other, force?}` (a duplicate with unmerged commits or an unfinished run: 409 with `blockers` unless `force`) / remove the links (none: 404) |

780 | `GET /api/triage/<project>?status=` | the project's triage items (`status`: `new` by default, or `snoozed`, `accepted`, `declined`, `duplicate`, `all`): `{project, status, items, counts, next_sprint}` |

790 | `GET /api/triage/<project>/<id>`, `POST /api/triage/<project>` | one item / file one as `you` (`{title, detail, from?, labels?, priority?}`, 201) |

800 | `POST /api/triage/<project>/<id>/accept` | `{title?, detail?, slug?, priority?, sprint?, labels?, parent?}`: make a backlog task from it; `{item, task}`. Bad values: 400 with `field` |

810 | `POST /api/triage/<project>/<id>/decline` / `.../duplicate` / `.../snooze` / `.../reopen` | `{reason}` / `{task}` (`{item, task, comment}`) / `{until}` / `{}`; decided as `you` |

820 | `GET /api/requests?project=` | the project's requests (newest 50): `{project, requests: [{id, body, status, phase, label, cost_usd, tasks, understood, instructions, failure, ...}], settings, older: {count, need_you}}` (`older`: the requests past the 50, and how many of them wait on you or failed) |

830 | `POST /api/requests` | `{project, body, assistant?, insight?}`: file a request and start the PM assistant (`insight`: the Insights finding it asks about, as `pm request add --insight`; a bad one: 400 with `field`); 201 and its view |

840 | `GET /api/requests/<project>/<id>` | one request's view: `phase` (`running`, `waiting`, `done`, `failed`, `sent`, `closed`), `label`, `activity`, `questions`, `result`, `tasks`, `failure`, `next`, `cost_usd`, `turns` |

850 | `POST /api/requests/<project>/<id>/answers` / `.../retry` / `.../undo` | answer the pending questions (`{answers: [{selected: [label], other}]}`, resumes the session) / start a failed request's assistant again / drop its filed tasks still untouched in Backlog (`{undo: {removed, kept}, view}`) |

860 | `POST /api/secret-check` | `{text}`: `{kinds, warning}` when the text looks like it holds a secret (the board's warning under a text box; nothing is stored) |

870 | `GET /api/prefs?project=` | `{project, global, overrides, prefs}`: global prefs, the project's, and `prefs`, the project's merged over the global ones; never pm's internal keys (`launch.*`) |

880 | `GET /api/models`, `GET /api/models/<name>` | the model registry (`{models, key_backend}`) / one model, with `has_key`, `key_hint` and `users`; never a key |

890 | `POST /api/models` / `POST /api/models/<name>` / `DELETE /api/models/<name>` | add (`{name, provider?, preset?, model_id, base_url?, api_key_env?, runner?, options?, enabled?}`, 201) / edit / remove a model (and its key); a taken name or a model in use: 409 |

900 | `GET /api/roadmap/<project>` | `pm roadmap show --json`: `{project, vision, vision_updated, messages, questions, items: [{id, position, title, goal, rationale, proposed_by, state, sprint, tasks, task_count, progress, ...}], counts, pm_order, shared_sprints, updated}` (every field: [docs/roadmap.md](docs/roadmap.md)) |

910 | `PUT /api/roadmap/<project>/vision` | `{vision}`: set the vision as you (`""` clears it); the roadmap |

920 | `POST /api/roadmap/<project>/messages` / `POST /api/roadmap/<project>/answers` | your message in the dialogue (`{body}`) / your answers to the pending questions (`{answers: [{selected, other}]}`); 201 and `{message, roadmap}` |

930 | `POST /api/roadmap/<project>/items` | `{title, goal?, rationale?, at?}`: propose a goal as you; 201 and `{item, roadmap}` |

940 | `POST /api/roadmap/<project>/run` | `{}`, `{body}` or `{answers}`: start, resume (your message or answers first) or retry the product owner run; while it runs, a message queues its next turn and `{}` gets 409; 202 and `{run, roadmap}` (`run` is also in the `GET`; docs/roadmap.md section 13) |

950 | `POST /api/roadmap/<project>/items/<id>` / `DELETE /api/roadmap/<project>/items/<id>` | change a goal's `title`, `goal`, `rationale` / remove it (kept as removed); `{item, roadmap}` |

960 | `POST /api/roadmap/<project>/items/<id>/move` / `POST /api/roadmap/<project>/items/<id>/restore` | reorder a goal that has not started, its sprint with it (one of `{to: N}`, `{by: -1\|1}`, `{top: true}`, `{before: ID}`, `{after: ID}`; `{item, move, roadmap}`, `move` in docs/roadmap.md section 15) / bring a removed one back as proposed (`{item, roadmap}`) |

970 | `POST /api/roadmap/<project>/items/<id>/move/preview` | the move's body: what it would do, nothing written: `{move: {order_after, goals, sprints_after, next_sprint, pairs: [{first, then, text, dependencies, note}], warnings: [{sprint, builds_on, tasks, text}], ...}}` |

980 | `POST /api/roadmap/<project>/moves/undo` | `{event?}` (the move's `event`): put back the order from before the latest move; 400 with what changed when anything changed the order since; `{move, item, roadmap}` |

990 | `POST /api/roadmap/<project>/approve` / `POST /api/roadmap/<project>/unapprove` | `{ids: [N, ...]}`: approve goals / take approvals back (all or none); `{items, roadmap}` |

1000 | `GET /api/route/<project>/<slug>?host=` | `pm route SLUG --json`: `{slug, model, by, rule, why, warnings, checks, default, task_model, size, suggested_size, worker, hosts, host, launch}` (`launch`: how it starts from `host`, also under each host; the task sheet's Model row) |

1010 | `GET /api/route-rules/<project>` / `POST ...` | the project's routing rules in order (`{project, rules: [{id, rule, labels, priorities, sizes, squads, model, model_state, text}], default, max_rules}`) / add one (`{model, labels?, priorities?, sizes?, squads?, at?}`, 201 and the listing) |

1020 | `POST /api/route-rules/<project>/<n>` / `DELETE .../<n>` / `POST .../<n>/move` | change rule `n` (a condition sent as `[]` is dropped) / remove it / move it (`{to: N}` or `{by: -1\|1}`); each returns the listing |

1030 | `POST /api/models/<name>/test` | `pm model test`: `{ok, status, error, key_source, model_listed, url, note}`, plus `model_ids` (the ids the provider listed, sorted, at most 500); a codex-runner model: `{ok, codex, version, login, error, note, in_catalog, catalog}` |

1040 | `PUT /api/models/<name>/key` / `DELETE /api/models/<name>/key` | store `{"key": "..."}` / delete the model's API key; refused (403) unless the client is on this machine |

1050 | `PUT /api/prefs` | `{scope: "global"\|"project", project?, key, value}` sets one pref (`value: null` deletes it); returns the `GET` payload. Bad values: 400, unknown project: 404, a `plugins.*`, `squads.*`, `qa.budget` (the QA cap, the user's: Settings or `pm project set --qa-budget`) or internal `launch.*` key: 403 |
