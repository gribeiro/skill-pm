---
description: Upkeep that changes no behaviour: a refactor, a dependency bump, a cleanup, docs or CI.
priority: P2
labels: chore
---
## What to change

[[The cleanup, e.g. "move the task commands out of cli.py into task_cli.py"]]

## Why

[[What gets easier or safer afterwards]]

## Must not change

- Behaviour anyone can see: outputs, file formats and API responses stay the same.
- [[Anything else that must stay put, e.g. public function names]]

## Done when

- The project's test command passes, with tests changed only to follow moved code.
- [[A check for the change itself, e.g. "cli.py is under 1500 lines" or "`npm outdated` lists nothing"]]
