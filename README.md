# claude-pm

A project-manager skill for Claude Code. Run `/pm <goal>` in any git repo and it:

1. reads the repo and splits the goal into prioritized tasks with checkable done definitions,
2. tracks them on a shared kanban board (a claude.ai artifact),
3. hands ready tasks to up to 4 worker agents, each in its own git worktree on a `pm/<task>` branch,
4. reviews each branch itself (diff, tests, merge check) and moves it to Review or Blocked,
5. merges or opens a PR only when you approve that task.

## Commands

| command | does |
|---|---|
| `/pm <goal>` | plan the goal onto the board |
| `/pm` | status and the proposed next step |
| `/pm status` | summary by column, no work started |
| `/pm next` | start the ready tasks |
| `/pm review <task>` | review a task's branch now |
| `/pm merge <task>` | approve and merge a task |
| `/pm drop <task>` | delete a task and its branch |

## Install

```sh
./install.sh
```

This links `skills/pm` into `~/.claude/skills/pm`, so editing the skill here changes the installed one. Start a new Claude Code session to pick it up.

## The board

`board/pm-board.html` is the source of the board page. It's published as a claude.ai artifact with the `db` and `user` capabilities, and keeps two collections:

- `tasks`: one document per task, id `<project>--<slug>`
- `projects`: one brief per project (goal, base branch, test command, conventions)

The board URL is set in `skills/pm/SKILL.md`. It's private to its owner. To use your own board, publish `board/pm-board.html` as an artifact with `db` and `user` capabilities and put its URL in the skill.
