## project-and-tasks.commands

53.1 | `pm skill run SLUG --revision N` / `pm skill stop RUN` | start a saved job run in the background on its model (your login, full file and network access; limits, one open run per job, a worker slot) or stop its whole process group. The user only |

53.2 | `pm skill history [SLUG] [--before RUN] [--limit N]` / `pm skill result RUN` | saved job runs newest first, or one run: state, model, limits, usage and cost label, result, question and answer, and links to what its tagged events changed |

53.3 | `pm skill answer RUN --file PATH` | answer a waiting run's one question with `{ask_id,text}`. See [Needs you](docs/skill-board.md#needs-you) for the byte limit. The same run continues. The user only |

## json-api.routes

1816 | `POST /api/skills/<project>/jobs/<slug>/run` | start a run with `{revision}` (202, `{run}`); 409 for a stale revision, an open run or a full worker pool. Loopback only |

1817 | `GET /api/skills/<project>/runs` | run history `{project,runs,next_before}`, newest first; `slug=`, `before=`, `limit=` (1 to 100) |

1818 | `GET /api/skills/<project>/runs/<id>` | one run (`{run}`), settled first if its runner ended |

1819 | `POST /api/skills/<project>/runs/<id>/stop` | stop with `{}`: `{run}`, possibly still stopping. Loopback only |

1820 | `POST /api/skills/<project>/runs/<id>/answer` | answer with `{ask_id,text}` (202, `{run}`); 409 `{error,stale}` when the question changed. Loopback only |

## docs.list

247 - `docs/skill-board.md`: running Skill board saved jobs: who may start one, what pm checks (the command allow-list, tagged writes), the limits, Stop, Needs you and what a run records.
