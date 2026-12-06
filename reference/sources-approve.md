## project-and-tasks.commands

55.1 | `pm source propose NAME --from FOLDER` | check a protocol, ingest and synthetic sample, then propose the digest for review. The request assistant files a writer task. Optional `sample.json` with `{items}` must match the protocol sample |

55.2 | `pm source approve NAME DIGEST [--ack FLAG ...]` | rerun the checks and pin the reviewed version as the proposal project's PM or user. Repeat `--ack` for each required flag. The writer cannot approve |

55.3 | `pm source try NAME` | read a folder or approved program source twice in one window and show the first records. Only the user, at a terminal |
