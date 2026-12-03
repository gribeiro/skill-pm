## model-routing.notes

43 - **A mixed sprint.** The PM reads `pm route --sprint --json` and starts each task as its `launch.how` says: its own sub-agent, `pm worker launch` (then `pm request wait` until `workers_ended`), or not at all, telling the user why. A Codex PM session runs with full access. See [docs/hosts.md](docs/hosts.md), "Codex: launched workers".
