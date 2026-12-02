## json-api.routes

700.9 | `GET /api/needs`: `answered[].images` | how many images went with each answer listed in `answered` (the receipt's "(2 images)") |

710.7 | `POST /api/needs/<project>/undo`: `images` | the taken-back task answer's images, drafts of the reopened question again (`[image]`, as `GET /api/images/<project>?key=KEY` lists them; `[]` if none); answers to a squad round or a request have no Undo |

## project-and-tasks.notes

106 - Images on your answers ([docs/needs-you.md](docs/needs-you.md), section 6): on the board paste, drop or "Add image" in an open Needs-you question (any kind but `setup`); each file is a draft on the server (`POST /api/images/<project>?key=KEY`) until Send, which waits for uploads; at a terminal `pm task answer` and `pm squad answer` take `--image PATH`. Undo on a task answer turns its images back into drafts; squad and request answers have no Undo. Files live in `<pm home>/images/`, never the repository; images are not masked or scanned by `pm doctor secrets`. `pm image list` / `pm image prune` (the user's) and `pm gc` manage them.
