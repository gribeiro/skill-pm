## project-and-tasks.commands

53.91 | `pm skill draft start TEXT\|--file PATH` / `pm skill draft answer ID [--round N] --data JSON\|--file PATH` | describe a saved job in your words; an assistant asks up to 2 rounds of questions and writes a draft of every field. The user only |

53.92 | `pm skill draft list` / `pm skill draft show ID [--wait S]` | a project's drafts, or one: its state, questions, the drafted job, assumptions or why it failed |

53.93 | `pm skill draft save ID [--file PATH]` / `pm skill draft cancel ID` / `pm skill draft retry ID` / `pm skill draft discard ID` | save a ready draft through the same checks as `pm skill add`, stop its assistant, try again, or throw it away. The user only |

53.94 | `pm skill draft ask ID` / `pm skill draft propose ID` (`--data JSON\|--file PATH`) | the drafting assistant only: record its questions or its draft |

## json-api.routes

1839.1 | `GET /api/skills/<project>/drafts` | the project's saved job drafts, newest first: `{project,drafts,limits}` |

1839.2 | `POST /api/skills/<project>/drafts` | start a draft from `{description}` (201, `{draft}`). Loopback only |

1839.3 | `GET /api/skills/<project>/drafts/<id>` | one draft (`{draft}`): status, label, questions, job, assumptions, failure, `can_*` |

1839.4 | `POST /api/skills/<project>/drafts/<id>/answers` | answer with `{round,answers}` (`{draft}`); 409 `{error,stale}` when that round is no longer open. Loopback only |

1839.5 | `POST /api/skills/<project>/drafts/<id>/save` | save with `{job?}` through the form's checks (201, `{job,draft}`); 400 `{error,field}`. Loopback only |

1839.6 | `POST /api/skills/<project>/drafts/<id>/cancel` | stop the assistant of a draft being written or waiting (`{draft}`, status `cancelled`); 409 when there is nothing to stop. Loopback only |

1839.7 | `POST /api/skills/<project>/drafts/<id>/retry` | start the assistant again on a failed or cancelled draft with its description and answers (`{draft}`); 409 otherwise. Loopback only |

1839.8 | `DELETE /api/skills/<project>/drafts/<id>` | discard a draft, stopping its assistant first: `{project,discarded}`. Loopback only |
