## roadmap-plan-future-sprints.commands

10 | `pm roadmap ack ID [ID ...] [--note TEXT]` / `pm roadmap ack --order [--note TEXT]` | the PM: it has seen approved goals and will plan them (PM-only); they stop waking `pm request wait` and leading `needs_pm`, and the note shows on the goal on the board / it has seen the user's new run order (`needs_pm.roadmap_order`); the note shows on the Roadmap |

20 | `pm roadmap answer --file F\|--data JSON` | you: answer the product owner's pending questions (`{"answers": [{"selected": [...], "other": "..."}]}`) |

30 | `pm roadmap approve ID [ID ...]` / `pm roadmap unapprove ID [ID ...]` | you: approve goals so the PM plans them / take approvals back (all or none) |

40 | `pm roadmap ask --file F\|--data JSON` | product owner run only: multiple-choice questions for you (the request assistant's schema; one round open at a time) |

50 | `pm roadmap item add TITLE [--goal T] [--rationale T] [--at N]` | you or the product owner run: propose a sprint goal (last, or at position N) |

60 | `pm roadmap item move ID --top\|--to N\|--up\|--down\|--before ID\|--after ID [--dry-run]` / `pm roadmap item move --undo [--dry-run]` | you: reorder a goal that has not started; a planned goal's sprint moves with it; `--dry-run` shows the new order, which sprints now run before which and the warnings; `--undo` puts the order back (docs/roadmap.md, section 15) |

70 | `pm roadmap item remove ID` / `pm roadmap item restore ID` | you: remove a proposed or approved goal (kept, shown as removed) / bring it back as proposed |

80 | `pm roadmap item update ID [--title T] [--goal T] [--rationale T]` | change a goal: you (proposed or approved), the product owner run (proposed only) |

90 | `pm roadmap planned ID --sprint NAME` | the PM: an approved goal became this sprint (PM-only; the sprint must exist, be open and hold no other roadmap goal: one goal per sprint) |

100 | `pm roadmap propose [MESSAGE] [--wait SECONDS]` | you: start the product owner run, resume it with your message (said first), or retry it after a failure; while it runs, a message queues its next turn (docs/roadmap.md, section 13) |

110 | `pm roadmap say TEXT` | you or the product owner run: a message in the dialogue (`-` reads stdin) |

120 | `pm roadmap show` | the vision, the dialogue, the pending questions and the goals in order with their state; for any caller but the user the text is inside a reference-data fence (`--json` unchanged) |

130 | `pm roadmap vision TEXT` | you: set the vision (`""` clears it, `-` reads stdin) |

## roadmap-plan-future-sprints.notes

10 - Who may do what comes from who runs the command, never from a flag: only you approve, unapprove, remove, restore, reorder, answer and write the vision; an agent session is refused. The product owner run may only say, ask, add goals and update proposed ones; outside `pm roadmap` it may only read (`pm status`, `pm task list|show`, `pm sprint list|show`, `pm kb search|show`, ...), so it never creates sprints or tasks (`pm_gate.OWNER_READS`). The PM may only acknowledge approved goals and mark them planned; other agents read only.

20 - The product owner run (`pm roadmap propose`, the board's `POST /api/roadmap/<project>/run`): a headless `claude -p` session started like the request assistant (same settings: `assistant.model`, `assistant.max_turns`, `assistant.budget_usd`, `assistant.enabled`; no cost cap by default), with `PM_ROADMAP=<project>`. Its prompt carries the vision, the dialogue, the goals, the sprints, recent done work, the open backlog, triage and the knowledge brief inside one reference-data fence. It proposes a goal per future sprint (each rationale starts `From your vision:` or `Suggestion:`) or asks questions, and always ends with `pm roadmap say` or `ask`. One run at a time (a launch claim); a failed run shows on the board and `propose` retries it in a new session. Event: `roadmap_run` (`action`: start, resume, retry, queued, failed). Code: `pmtool/roadmap_run.py`; prompt: `pmtool/templates/roadmap_owner_prompt.md`.

30 - States: `proposed` -> `approved` -> `planned` (with the sprint's name), `unapprove` back to `proposed`, `removed` and `restore`. A planned goal can't be edited, unapproved or removed, but while its sprint has not started you can move it, and its sprint moves with it: the goals' order and the sprints' run order are one order (`pmtool/roadmap_order.py`, no migration; a sprint with no goal keeps its slot; a goal planned by the PM puts its sprint in the goal's place); deleting its sprint (`pm sprint delete`, once its tasks are out) puts it back to `approved` (`unplan`). Text is masked like task text. Events: `roadmap_vision`, `roadmap_message`, `roadmap_item` (`action`: add, update, move, remove, restore, approve, unapprove, planned, unplan, ack).

40 - `pm sprint delete` (and `DELETE /api/sprints/...`) of a sprint a roadmap goal was planned into puts the goal back to approved; its result and `sprint_delete` event have `roadmap: [ids]`.

50 - Hand-off to the PM (`pmtool/roadmap_handoff.py`, no migration): `pm status --json` and `pm orient --json` (under `project`) have `roadmap_to_plan`, the approved goals not planned yet in the user's order (`[{id, position, title, goal, rationale, approved_at, tasks, pm_ack}]`; `tasks`: slugs already filed for it; `pm_ack`: `{at, note}` once the PM acknowledged it; `pm_waiting`: `{since}` while it waits on the PM), and a "Roadmap goals to plan (approved by the user)" line. A newly approved goal wakes `pm request wait` and leads `needs_pm` until the PM runs `pm roadmap ack ID --note "..."`; approving it again, editing it, deleting its sprint on the board, or two hours passing without it being planned makes it wait on the PM again (no column: worked out from the `roadmap_item` events). The PM plans each one (the /pm skill's *Roadmap goals to plan*): `pm sprint add NAME --goal TITLE`, `pm task add SLUG TITLE --sprint NAME --roadmap ID`, then `pm roadmap planned ID --sprint NAME`. Proposed and removed goals are never listed and `--roadmap` refuses them. The roadmap's `pm_order` says whether the PM has seen your new run order: `null`, or `{state: waiting|seen|unchanged, pm_waiting: {since}, pm_ack: {at, note, next_sprint}, next_sprint, next_sprint_before, pairs, moved_at, event, moves, item}` (docs/roadmap.md, section 16). Every item in `pm roadmap show --json` and `GET /api/roadmap/<project>` has `tasks` (the slugs filed for it with `--roadmap`), `task_count`, `pm_ack` and `pm_waiting`.
