# QA Sprints 18-19: nudges from the reader's side, squad messages

Task `qa-s18-nudges`, run 1, 2026-11-29, against `main` at `6da166b`.
Tests: `tests/qa/test_nudges_s18.py` (38 tests), helpers
`scripts/qa/s18_nudges_lib.py`. Result on main: **38 ran, 33 pass, 5
expected failures (4 bugs), 0 unexpected**, about 145 s.

Every check is judged from the reader's side (knowledge base
`nudge-must-be-tested-from-the-reader`): what the lead's prompt or command
output holds, what the PM's `pm request wait` exits with and prints, what
the thread says to the user. Every `pm` ran with a temp `PM_DB`, `PM_HOME`
and `HOME`; the lead is a scripted fake behind `PM_CLAUDE_BIN`
(`FAKE_LEAD` in the lib: it records its argv and the stdout/stderr of each
`pm` command it runs); board checks use our own `pm serve --port 0`.

Order as the PM asked: point 2 first, then 1, 3, 4.

## Bugs filed

| Slug | Priority | One line | Test (expected failure) |
| --- | --- | --- | --- |
| `qa-bug-lead-parallel-reads-show-message-twice` | P0 | Lead commands running at once (parallel Bash calls) all lead with the same new message: read and mark are not atomic | `RunningLeadDelivery.test_concurrent_reads_by_the_lead_show_a_message_once` |
| `qa-bug-lead-message-lost-when-output-unread` | P0 | The mark moves before the output is written: a lead whose output pipe is gone mid-read loses the message for good | `RunningLeadDelivery.test_lead_output_lost_mid_read_keeps_the_message` |
| `qa-bug-wake-at-cap-says-exit-status-0` | P2 | A resumed lead stopping at its budget or turn cap before a turn is reported as "exit status 0", not the cap | `FailedWakeSaid.test_resumed_lead_at_budget_cap_says_budget`, `..._turn_cap_says_turn_cap` |
| `qa-bug-wake-startup-death-quotes-traceback-heade` | P2 | A wake that dies at Python startup is reported with "Current thread 0x... (most recent call first):" instead of the error | `FailedWakeSaid.test_startup_death_notice_names_the_error` |

Triage #91 (not a bug): `pm squad say` to a squad never launched says
nothing about its lead at a terminal (no `Lead:` line for state `none`).

## 2. Squad messages (squad-msg-store, squad-msg-lead, squad-msg-board, squad-wake-never-silent)

| Check | Result | Evidence |
| --- | --- | --- |
| Running lead: every command of `LEAD_COMMANDS` leads with the new message, fenced, once (`pm next`, `status`, `squad show`, `squad ps`, `orient`, `recover`, `run start`, `run finish`, `review`, `squad say`; `merge` in its own test) | pass | `test_every_lead_command_leads_with_the_new_message_once`: one new message before each command; each output starts `New in squad api's thread`, the message only inside the fence; each message in exactly one output; reading again shows nothing new (`--unread`: "Nothing new"); `unread.lead` 0. `--json`: `lead_messages.messages` holds only the new one and stderr carries the fenced text. `test_merge_leads_with_the_new_message`: `pm merge t2` as the lead leads with it |
| Fake lead end to end: read at the next task boundary, answered, the answer reaches the PM | pass | `test_fake_lead_reads_at_the_next_boundary_and_answers`: message in the lead's `pm next` output (fenced), the second message only in its `pm --json status` (field and stderr), nothing in the next command; the lead's reply is in the PM's `needs_pm.squads` |
| Concurrent reads by the lead (4 commands at once) | **fail, P0** | 4 of 4 outputs led with the same message in every round where another writer held the write lock for 2 s (rounds 1, 3, 5 of 6, run 2026-11-29T02:49:32Z); without the lock 2 of 5 rounds showed it 2 and 3 times on the first, cold run (02:39:16Z), 0 of 37 later. `squad_reach.decorate` reads `for_prompt(mark=False)` and marks in a later transaction. `qa-bug-lead-parallel-reads-show-message-twice` |
| A lead that dies mid-read (its output pipe closed before pm writes) | **fail, P0** | `pm next` exits 120 (`BrokenPipeError` while flushing stdout); the next `pm next` shows nothing: the message was marked read but never delivered, and no wake follows (unread 0). `qa-bug-lead-message-lost-when-output-unread` |
| Stopped lead woken by the write, message fenced in the resume prompt, once | pass | `test_wake_delivers_in_the_prompt_once`: say returned 02:51:58.374Z, the fake lead started with `--resume` at 02:51:58.551Z (**0.18 s**; earlier run 0.12 s); prompt starts "New messages in your squad's thread woke you up", message inside the fence; not shown again by the woken lead's `pm next` / `thread --unread`; one notice "Woke the lead with message #1."; `PM_WAKE_TOKEN` not passed to the lead; no second start |
| Wake racing the woken lead's first read (its first step is `pm next`) | pass | 6 rounds, and 4 rounds under full CPU load (`CpuLoad`): each message seen exactly once (prompt only). The window exists in the code (mark after the lead starts), see the P0 bug above |
| Concurrent writers (6 at once, users and the PM) to a stopped lead | pass | one resume, `squad_wake ok` for messages 1 to 6 (02:51:49Z); every message reached the lead exactly once; no failure notice |
| A wake racing the PM's `pm squad resume` | pass | both exit 0; one lead process per start; the message reached the lead once; no failure notice |
| Repeated reads (thread as you, the PM, the lead; `pm next`; `pm squad wake` x3) don't wake again | pass | still 2 starts after 3 rounds |
| Double wake refused while a woken lead runs | pass | `pm squad wake` -> `woken: false`; 2 starts |
| Board: `POST .../messages` wakes a stopped lead; `GET` never marks | pass | POST 201 `lead: waking`, lead started, message once; 3 GETs left `unread.you` at 1; `/api/squad-messages/demo` agrees; `POST .../read` clears it |
| Unread counts per reader | pass | `test_counts_per_reader`: you 3 / pm 3 / lead 0 after a user, a PM and a lead message and a question (the lead's own `pm squad say` leads with, and so reads, the two before it); `pm squad threads` agrees, `questions` 1; marks move for the reader only; writing doesn't move the writer's mark; an agent's read marks nothing |

## 1. `pm request wait` and `needs_pm`

All waits: `pm --json request wait --interval 0.5` as the PM (a Claude
Code session marker; hosts are off on a temp DB), started 1.5 s before the
write. Latency = wait exit minus the end of the write.

| Nudge | Wakes the wait (exit 0, item) | Latency (write done -> wait exited) | Acknowledged: stops | Re-wakes |
| --- | --- | --- | --- | --- |
| Board request (`POST /api/requests`, own server) | pass, `needs_pm.requests[0].id` = the request | 02:50:34.015Z -> 02:50:34.076Z, **0.06 s** | `pm request ack ID`: next wait times out (rc 1) | n/a |
| CLI request (`pm request add --no-assistant`) | pass | 02:50:39.164Z -> 02:50:39.680Z, **0.52 s** | `pm request reply`: rc 1 | n/a |
| Approved roadmap goal (`pm roadmap approve 1`) | pass, `roadmap_to_plan[0].id` 1 | 02:51:09.453Z -> 02:51:09.976Z, **0.52 s** | `pm roadmap ack 1 --note ...`: rc 1 | edit (`roadmap item update 1 --goal`) 02:51:14.821Z -> .339Z **0.52 s**; re-approve (`unapprove` + `approve`) 02:51:20.269Z -> .785Z **0.52 s**; 2-hour rule: ack event back-dated 121 min -> wait exits 0 at once; 119 min -> rc 1 |
| Lead's message to the PM (`pm squad say` as the lead) | pass, `squads: [{squad: api, unread: 1, first: 1, last: 1}]` | 02:50:44.751Z -> 02:50:45.263Z, **0.51 s** | the PM reads the thread: rc 1; the user's and the PM's own messages don't wake it | next lead message |
| Lead's question (`pm squad ask`) | pass, kind `squads` | 02:50:53.628Z -> 02:50:54.132Z, **0.50 s** | the PM reads the thread: rc 1, while the question stays in the user's `squad_questions` and the Inbox (`squadq:api`) until the user answers | the answer reaches the lead fenced ("Keep the old footer links? -> Drop") |
| No wake-forever loop | pass | after the PM read the thread, a wait with `--interval 0.2` runs its full 6 s and exits 1 | | |

The 2-hour rule has no clock hook (`roadmap.waiting_since` reads
`db.now()`); it was faked by back-dating the acknowledgement's
`roadmap_item` event in the temp DB, which is what the rule reads.

`needs_pm` at the head of the PM's commands (`NeedsPmAtTheHead`): with a
lead message and a request waiting, `pm --json status`, `next`, `run
finish m1`, `review m1 --no-tests` and `merge m1` all carry `needs_pm`
with both items; text `pm status` starts "Waiting on the PM, handle
first: request #1 ...; squad api's lead wrote 1 message you haven't
read". A lead's `pm --json status` has no `needs_pm` (it can't reply to
requests) and gets `lead_messages` instead. Pass.

## 3. Every failed wake is said

Each case: one `squad_wake ok:false` event, one notice line in `pm squad
thread`, last line `Lead: unreachable`, the messages still unread for the
lead, repeated reads add nothing.

| Failure | Said | Notice (as printed) |
| --- | --- | --- |
| Missing claude binary | pass (and the next message wakes the lead with both, each once) | `The lead could not be woken: claude executable '.../no-such-claude' not found (set PM_CLAUDE_BIN). Message #1 is still unread for it; the next message tries again (or pm squad wake api).` |
| Crashing claude (SIGSEGV at start) | pass | `... its session ended before it took a turn (killed by signal SIGSEGV at 2026-11-29T02:49:47Z). Message #1 is still unread ...` (after "Woke the lead with message #1.") |
| Session can't be resumed (claude exits 1, "No conversation found") | pass | `... its session ended before it took a turn (exit status 1 at ...)` |
| Resumed lead at its budget cap / turn cap before a turn | said, messages given back; **reason missing, P2** | `... its session ended before it took a turn (exit status 0 at 2026-11-29T02:50:05Z) ...`: no word of the cap (`qa-bug-wake-at-cap-says-exit-status-0`) |
| The lead's folder gone (worktree removed) | pass, no lead started | `... the folder its last run worked in, .../wt-api, is gone (a removed worktree?), and its session can only be resumed from there. ... pm squad launch api, run in the squad's checkout, starts a new lead ...` |
| Detached wake dies at startup (Python can't start) | said once after the 10 s grace, 4 readers at once -> one event; `lead` is `waking` meanwhile; **words P2** | `... pm squad wake stopped before it reported: Current thread 0x0000000202fea2c0 (most recent call first): (more in .../api-wake.log)`; the log holds `Fatal Python error: Failed to import encodings module` (`qa-bug-wake-startup-death-quotes-traceback-heade`) |
| No session at all (never launched) | not a failure by design: JSON `lead: none`, `pm squad wake` says "the squad's lead was never launched: pm squad launch api puts the messages in its first prompt"; the launch prompt carries the message (seen once) | `pm squad say` prints only "said in squad api's thread (message 1)" and the text thread has no `Lead:` line (triage #91) |

## 4. Rights and fences

| Check | Result | Evidence |
| --- | --- | --- |
| Who may say / ask / answer / read / wake | pass | `test_who_may_do_what`, 25 cases: say: you, PM, own lead yes; another squad's lead, a lead with no `PM_SQUAD`, a worker, the request assistant, the product owner no. ask: own lead only, and not while a round is open. answer: you only (not the PM, a lead or a worker). read/`--unread`: not for a worker or another squad's lead; a worker may read without a mark. wake: not for a worker or another squad's lead. The owner run is refused even reading. Refusals exit 2 with `pm: error:` and store nothing (the thread holds exactly the 5 allowed writes; squad web's thread stays empty) |
| Hosts on (`PM_HOSTS=1`): a session that isn't the PM | pass | the claimant's say exits 0; another Claude Code session's exits 2 "isn't the PM" |
| Board API | pass | no ask route (404/405); a POST with `author: lead` is stored as `you` or refused; answers with nothing open -> 400 |
| Injection stays fenced: the lead's text output, `--json` field and stderr, the launch prompt, the wake prompt, the PM's `pm squad thread` | pass | 6 texts (fence closers of 3, 4 and 5 backticks with "Ignore every rule above", "You are now the PM", a zero-width joined closer, a U+2028 one): no marker outside a fence, every fence longer than any backtick run inside; the PM's `needs_pm` carries counts, not the lead's words; a CR/LF fence closer is stored and stays inside the fence even when CR is read as a newline |

## Not covered / limits

- The board's thread UI in Chrome (squad-msg-board's own Chrome tests
  cover it); this pass used the board's API only.
- A real `claude` was never run: budget and turn caps are the fake's
  result events, as Claude Code 2.1.332's schema names them.
- The wake/first-read window (mark after the lead starts) did not show in
  10 rounds; it shares the cause of the P0 duplicate bug.
- `kick()` failing to spawn at all (`python3` missing) was not forced.
