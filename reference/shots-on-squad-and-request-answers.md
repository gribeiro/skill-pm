## json-api.routes

290.5 | `POST /api/squads/<project>/<name>/answers`: `images` | ids of the round's drafts (key `squad:NAME`), at most 6, in order, tied to your answer message; 400 for one that isn't a draft of the round, and nothing is answered; the 201 body gains `images`, how many went |

710.6 | `POST /api/needs/<project>/answer`: `images` | ids of the item's drafts, at most 6, in order: a task's, a squad round's (`squad:NAME`) or a request's (`request:ID`), never a setup item's; tied to the answer in the same step (400 and nothing answered otherwise); `answer.images`: how many went |

850.5 | `POST /api/requests/<project>/<id>/answers`: `images` | ids of the request's drafts (key `request:ID`), at most 6, in order, tied to your answers message and named, as paths, in the assistant's resume message; 400 for one that isn't a draft of the request, and nothing is answered |
