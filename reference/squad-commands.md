## squad-commands.commands

10 | `pm squad add NAME [--goal G] [--scope GLOB ...] [--max-workers N] [--worker-model M] [--type TYPE]` | add a squad; `--type`: one of pm's built-in [squad types](docs/squad-types.md) or one you accepted (default `build`) |

20 | `pm squad list [--archived]` | list squads (archived ones only with `--archived`, marked; otherwise a line says how many were left out) |

30 | `pm squad show NAME` | a squad, its type, its tasks and counts (`--json`: `type`, as in `pm squad list --json` and `pm squad ps --json`) |

40 | `pm squad update NAME [--type TYPE] [--lead-model NAME\|-]` | edit a squad's fields; `--type` changes its type (a built-in one or one you accepted; the lead gets it at its next launch or resume); `--lead-model` is the model its next launch runs the lead on (a model on the `codex` runner: a headless `codex exec` lead, [Squad leads on Codex](docs/hosts.md#squad-leads-on-codex)), `-` clears it (the worker model) |

50 | `pm squad remove NAME [--force]` | delete a squad |

60 | `pm squad archive NAME [--yes]` / `pm squad restore NAME` | hide a squad from the lists, history kept (refused with what is still open unless `--yes`, which stops a running lead first) / bring it back. You or the PM only ([Archiving a squad](#archiving-a-squad)) |

70 | `pm squad assign SLUG NAME\|-` | put a task in a squad (`-`: supervisor-level) |

80 | `pm squad which PATH` | which squad owns a path |

90 | `pm squad thread NAME [--unread] [--after ID] [--limit N] [--no-mark]` | the squad's message thread (marks what it shows read for you, the PM or the lead; fenced as reference data for agents); a message's images as `image: PATH (...)` lines, then a sentence that they are the user's data (`--json`: `images`) |

100 | `pm squad say NAME TEXT\|-` | a message in the squad's thread (you, the PM, the squad's own lead) |

110 | `pm squad ask NAME --file F\|--data JSON [--image PATH]...` | the squad's lead only: multiple-choice questions for the user (one round open at a time), with up to 6 images |

120 | `pm squad answer NAME --file F\|--data JSON [--image PATH ...]` | you: answer the lead's open questions (`--image`: up to 6 PNG, JPEG, WebP or GIF files, none in a pm home, as `pm task answer --image`; the lead reads their paths in its thread) |

130 | `pm squad read NAME [--upto ID]` | mark the thread read (you, the PM, the squad's own lead) |

140 | `pm squad threads` | every squad's thread in brief: messages, unread for you, open questions |

150 | `pm squad wake NAME [--after-run EXIT_FILE]` | resume a stopped lead with the messages it hasn't read, under the launch claim (you, the PM, the squad's own lead; `pm squad say`/`answer` and the board start it detached, the lead's wrapper with `--after-run`) ([docs/squad-messages.md](docs/squad-messages.md), section 12) |

160 | `pm squad launch NAME [--goal G] [--model M] [--max-turns N] [--max-minutes N] [--budget USD\|--no-budget] [--trust tight\|broad] [--allow PATTERN ...] [--dry-run]` | start the squad's lead as a detached headless Claude Code session, or a `codex exec` one when its model (`--model`, else the lead model, else the worker model) is on the `codex` runner; `--max-minutes` is a Codex lead's time limit (default 90) |

170 | `pm squad ps [--archived]` | each lead's status, pid (alive, dead or unknown), budget, exit record, session totals and last result |

180 | `pm squad stop NAME` | stop a lead (SIGINT, then SIGTERM, then SIGKILL) |

190 | `pm squad logs NAME [--lines N] [--raw]` | a readable summary of a lead's stream, or the raw jsonl tail |

200 | `pm squad resume NAME [--message TEXT] [--budget USD\|--no-budget] [--max-minutes N]` | relaunch a stopped lead with `--resume <session>` (a Codex lead: `codex exec ... resume <thread>`, on the host it started on) |

210 | `pm squad integrate NAME [--no-tests] [--no-push] [--no-serve] [--no-triage] [--wait [SECONDS]]` | review a squad's integration branch and merge it into the base (holds the squad's and the base's merge locks; `--wait` as for `pm merge`) |
