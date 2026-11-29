## qa.commands

10 | `pm qa checklist` | print the built-in QA checklist template (to copy to `docs/qa/checklist.md`) |

20 | `pm qa status` | QA on or off, each sprint's QA task and its state, and the `qa` + `bug` tasks, open and closed |

30 | `pm qa report SPRINT` | the path of the sprint's report, `docs/qa/<sprint-slug>.md`, if it exists |

40 | `pm qa plan [SPRINT]` | add the QA task for a closed sprint (default: the last closed), as `pm sprint close` does; idempotent |
