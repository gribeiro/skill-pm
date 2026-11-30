# Spike: why do board requests wait so long for the PM?

Deliverable: this file. Task `request-wait-causes` (user request 19), measured by the PM on 2026-11-28.

Decision: wake the PM when a request arrives (`pm request wait` run in the background by the PM session) and lead the PM's usual commands with what is waiting; show the wait and "no PM session is running" on the board. Starting a PM session from the board is not needed yet.

## What was measured

For every board request in the real history (19 requests, read only through `pm request list` and `pm request show`): the time from the request assistant's result to the first message from the PM.

| | |
| --- | --- |
| Requests with a PM reply | 18 |
| Median wait | 17 min |
| Longest wait | 63 min |
| Waits over 10 min | 14 of 18 |
| Waits under 5 min | 2 of 18 |

The target in the task (median under 2 min, worst under 10 min while a PM session runs) is missed by a wide margin.

## Causes

1. **The PM looks only when a worker lands** (the skill's rule). A PM session that waits on background workers is not running at all; it is woken only when one finishes. Every wait over 10 minutes fits this: requests 16 and 17 (56 and 58 min) arrived while eight workers ran, 14 (63 min) during a long test-speed task, 19 (33 min) while two workers ran.
2. **A check that does not show the request.** On 2026-11-28 the PM ran `pm status --json` after three merges and printed only the counts; `requests_waiting` was in the output and was not read. Nothing in the output put it first.
3. **No PM session running:** not seen in this history (a session was running for all 19), so it is not the cause of the reported waits. It will be the cause the first time the user files a request with no session open, and the board says nothing about it today.
4. **The PM ranked other work first:** not seen. Once read, every request got its first reply in the same turn.

## Fixes compared

| Fix | Effect on cause | Cost |
| --- | --- | --- |
| A timer rule in the skill | none on 1: a waiting session cannot run a timer | none |
| A background wait command that ends when a request arrives, waking the session | closes 1: reply within the poll interval (tried by hand on 2026-11-28 with a 90 s shell loop) | one cheap read per interval |
| Waiting requests lead the output of `pm status`, `pm merge`, `pm review`, `pm next` | closes 2 | negligible |
| Show the wait, the PM's last check and "no PM session" on the board | makes 3 visible; fixes nothing by itself | one small write per PM check |
| Start a PM session from the board | closes 3 | high: launching a host session from a web page, per host |

## Follow-up

- `pm-reads-requests-sooner` and `request-wait-on-board` (running) cover the first three fixes.
- After they merge, measure again over the next ten requests; expected: median under 2 min while a PM session runs.
- Starting a PM from the board: only if "no PM session" turns out to be common once it is visible.

## What the board says while the PM is between waits

Added by task `no-pm-session-alert-while-pm-runs` (2026-11-29). The PM's `pm request wait` exits to wake it and is started again only after the PM has handled what woke it (seconds to minutes), so for part of every cycle no wait runs while the PM is plainly there. The board decides from data at read time (`pmtool/pm_presence.py`): **waiting** while a wait of the PM session is alive (its own row, checked by pid, host pid and deadline), **running** ("A PM session is running (it last ran a pm command 40 s ago) and reads this at its next check") when no wait runs but the PM ran a `pm` command in the last 10 minutes, **quiet** up to 60 minutes, and **nobody** only when no session holds the role, the process of its last command ended, or it ran nothing for 60 minutes (the age at which the role can be taken over) and no wait is alive. The "nobody" alert the user saw on requests #24 to #27 was not the gap, though: the role kept the pid of the process that claimed it, and a resumed session (`claude --resume`, same session id, new process) read as ended until `pmtool/hosts.get_role` took the pid from the latest heartbeat.
