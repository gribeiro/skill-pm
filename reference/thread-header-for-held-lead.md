## json-api.routes

253.6 | `GET /api/squads` / `GET /api/squads/<project>/<name>`: `held` | in each squad row: true while the lead was stopped on purpose (`pm squad stop`, the board's Stop) and not started or resumed since, so a message is stored and wakes nobody; null on the supervisor row |

280.5 | `GET /api/squads/<project>/<name>/messages`: `held` | while the lead, stopped or unreachable, was stopped on purpose: the line to show (`Stored. The lead was stopped by you ...`), under each message it hasn't read and, reworded, at the top; else null |

700.5 | `GET /api/needs` / `POST /api/needs/<project>/answer`: `held` | on each answer in `answered` its squad's lead hasn't read because you stopped it, and on an answer that went to such a lead: the thread's line (stored, not woken); else null or left out |
