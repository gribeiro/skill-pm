## project-and-tasks.commands

53.4 | `pm skill schedule show SLUG` / `pm skill schedule history SLUG [--before ID] [--limit N]` | read a schedule and its attempts. History keeps attempts from removed rules |

53.5 | `pm skill schedule set SLUG --revision N --job-revision J --file PATH` | save a paused rule from UTF-8 JSON (2 KiB, or - for stdin). Use revision 0 for the first rule. The user only |

53.6 | `pm skill schedule pause SLUG --revision N` / `pm skill schedule resume SLUG --revision N --job-revision J` | pause or approve a rule. Resume requires a spend limit and a model with a known cost. The user only |

53.7 | `pm skill schedule skip-next SLUG --revision N` / `pm skill schedule remove SLUG --revision N` | skip the next automatic opportunity or remove the rule while retaining history. The user only |

53.8 | `pm skill schedule run-now SLUG --revision N --job-revision J` | start a scheduled run of the acknowledged job revision now, inside the daily allowance and worker slots, keeping the cadence, skip and failure count. The user only |

53.81 | `pm skill schedule status` / `pm skill schedule limit CENTS --revision N` | show the shared scheduler and UTC allowance, or change the allowance (1–10,000 US cents, the user only) |

53.82 | `pm skill schedule pause-all --revision N` / `pm skill schedule resume-all --revision N` | pause or resume automatic starts across projects. The user only |

## json-api.routes

1821 | `GET /api/skills/<project>/jobs/<slug>/schedule` | schedule definition and last attempt ({schedule}, nullable) |

1822 | `PUT /api/skills/<project>/jobs/<slug>/schedule` | save a rule with {revision,job_revision,rule} and return {schedule}. Loopback only |

1823 | `POST /api/skills/<project>/jobs/<slug>/schedule/pause` | pause with {revision} and return {schedule}. Loopback only |

1824 | `POST /api/skills/<project>/jobs/<slug>/schedule/resume` | resume with {revision,job_revision} and return {schedule}. Loopback only |

1825 | `POST /api/skills/<project>/jobs/<slug>/schedule/skip-next` | arm a skip with {revision} and return {schedule}. Loopback only |

1826 | `POST /api/skills/<project>/jobs/<slug>/schedule/run-now` | start a scheduled run now with {revision,job_revision} and return 202 {run}; busy, slot, allowance and pause refusals change nothing. Loopback only |

1827 | `DELETE /api/skills/<project>/jobs/<slug>/schedule` | remove the rule with revision=N and return {schedule:null}. Loopback only |

1828 | `GET /api/skills/<project>/jobs/<slug>/schedule/history` | newest attempts first with before= and limit=, returning {attempts,next_before} |

1829 | `GET /api/skill-scheduler` | global status and UTC allowance ({scheduler}) |

1830 | `POST /api/skill-scheduler/pause` | pause the scheduler with {revision} and return {scheduler}. Loopback only |

1831 | `POST /api/skill-scheduler/resume` | resume the scheduler with {revision} and return {scheduler}. Loopback only |

## docs.list

99.1 - `docs/spikes/skill-schedules.md`: saved-job schedule rules, missed runs, spend reservations, the CLI and HTTP contract, and timer design.
