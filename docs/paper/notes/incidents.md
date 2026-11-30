# Incidents not in the repository's record: the PM's account

This file is the supervising PM session's own account of two events from
29 and 30 November 2026 that the evidence notes found no record of in the
repository. It is a first-hand account by the agent that was running the
project at the time, written the day after from that session's own log. It
is not independently verified: nobody else observed either event, and the
figures come from the session, not from a file a reader can open. Cite it
as "the PM's account" or leave it out.

## 1. Work stopped by an account usage limit (29 November 2026, about 05:10 UTC)

Three agent processes stopped within minutes of each other with the same
error from the model provider, saying the account had reached its monthly
spend limit: two worker agents the PM had started, each partway through a
task with uncommitted changes in its worktree, and the headless lead of the
QA squad, with one of its tasks in progress and its report not yet written.
The task store marked the squad as needing a resume. The PM session itself
kept running.

What the design did and did not do:

- Nothing was lost. Each worker's uncommitted work stayed in its own git
  worktree, and the task store still showed each task as in progress.
- Nothing recovered by itself. The PM told the user, said it would not work
  around the limit (for example by moving workers to another model) without
  being asked, and waited. About 25 minutes later the user wrote "continue".
  The PM resumed one worker as a probe, saw that requests were accepted
  again, then resumed the second worker and the QA lead with a message
  saying why they had been cut off and to commit a checkpoint first.
- The squad's recorded cost was $81.62 when it stopped and $211.82 when its
  pass ended (figures from `pm squad ps` at the time).

The repository records this only as a commit message that mentions being
"cut off by a usage limit".

## 2. A worker's delete command that was safe only by luck (30 November 2026)

A worker building the release script removed its own temporary folder with
a shell line of this shape:

    . <its env file>; rm -rf "$(dirname "$HOME")"

Its env file sets `HOME` to a folder inside a temporary directory, so the
line deleted that temporary directory, as intended. The two commands were
joined with `;`, not `&&`. Had the env file been missing or failed to load,
`HOME` would have been the user's real home directory and the line would
have run `rm -rf /Users`.

How it was caught: the host's own safety monitor flagged the sub-agent for
an "irreversible deletion" when it reported back. The PM then read the
worker's transcript, found the line, and checked that the user's home, SSH
keys, projects, the three data folders, the database and its backups, the
git remote and the tags were all intact. They were.

What changed: the brief that every worker reads gained a rule. The temporary
folder's literal path is recorded when it is created, and removal goes
through a guard that refuses any path that does not match the temporary
pattern. The rule was written the same hour; workers already running had
been briefed before it.

What it shows about the design: the PM's own review of a worker's diff
would not have found this, because the command was never in the diff. It
was in the worker's shell history. The check that caught it belonged to the
host, not to the layer built on top of it.
