## sprints.commands

10 | `pm sprint add NAME [--goal G] [--milestone M]` | add a planned sprint (in milestone `M`) |

20 | `pm sprint list` | sprints in run order (by position: the roadmap's order for sprints planned from a goal, which can differ from their names; a line says when it does) with task counts, plus unscheduled tasks; grouped by milestone when the project has any; `--json` adds `next_sprint` and `run_order_note` |

30 | `pm sprint start NAME [--out-of-order]` | make a planned sprint active (at most one per project); refused, naming the next one, when another planned sprint is next in run order and a roadmap goal's order is at stake (the sprint, or one before it, was planned from a goal; sprints with no goal start in any order); `--out-of-order` starts it anyway (logged on `sprint_start`; docs/roadmap.md, section 16) |

40 | `pm sprint close [NAME] [--carry-to NAME]` | close the active (or named) sprint and print its retro; `next_sprint` in `--json`: the sprint to start now |

50 | `pm sprint delete NAME [--force]` | delete a planned sprint with no tasks (archived ones count) and no updates; `--force` when a goal request was planned into it (its plan shows it as deleted). Lists the saved views that pick it (left as they are); snoozes waiting on it move to the next planned sprint. Also the strip's "Delete sprint" |

60 | `pm sprint set NAME --milestone M\|-` | put a sprint in milestone `M`, or in none (`-`) |

70 | `pm sprint show [NAME]` | a sprint's goal, milestone, counts, latest update and tasks (default: active) |

80 | `pm sprint update [NAME] --health H --text T [--author pm\|you]` | post a status update on the active (or named) sprint: `H` is `on-track`, `at-risk` or `off-track`; the text comes from `--text` or stdin |

90 | `pm sprint updates [NAME]` | the sprint's updates, newest first; `--json`: `{project, sprint, updates}` |
