## hosts-and-the-pm-role.commands

10 | `pm host list [--all]` | host sessions that ran pm in this project in the connected window (`--all`: also older ones, kept 24 h), the PM marked |

20 | `pm pm claim [--force]` | make this host session the PM (the skill's first step); exit 1 with who holds it and since when. Rules: [`docs/hosts.md`](docs/hosts.md). `--force` takes it anyway (only on the user's word; logged). A lead gets `acts_for_pm: true`; no project yet: `won: null`, `how: "no-project"` |

30 | `pm pm release [--force]` | give up the role (your own; you at a terminal: whoever holds it; `--force`: another host session, on the user's word, never a sub-agent or pm's own agents) |

40 | `pm pm set [--preferred any\|claude-code\|codex\|antigravity] [--connected-minutes N] [--stale-minutes N]` | the user's settings for the project (refused for agents); no option shows them |

50 | `pm pm status` | who is the PM (since, last seen, stale), the preferred host, the windows, this session's place and the connected sessions (a session that isn't the PM sees other sessions' ids cut to 8 characters and no pid, `ids: "short"`); `pm status` and `pm orient` carry it as `pm_role` and a "PM:" line |
