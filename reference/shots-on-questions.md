## project-and-tasks.notes

105 - Images on questions: `pm task ask`, `pm squad ask` and `pm request ask` take `--image PATH` (repeatable, up to 6; PNG, JPEG, WebP or GIF by content, 8 MB each). The files are copied into the store with the question in one step: any refusal and nothing is asked or kept. The text says "with 2 images"; `--json` gains `images: [{id, path, type, width, height, bytes, missing, removed}]`.
    Which files: the real path (links followed) of a regular file. Never one under a pm home (`~/.skillpm`, `~/.servicepm`, `~/.claude/pm`, `PM_HOME`), for anyone. An agent only from the project's repository, one of its worktrees or the temp folder; the user at a terminal any other file. Folders, FIFOs and devices are refused without being opened ("--image PATH isn't a file."), and a file is read up to 8 MB + 1 byte, never more. Code: `pmtool/question_images.py`; design: docs/spikes/needs-you-images.md, section 6.

## json-api.routes

700.8 | `GET /api/needs`: `images` | each item's question images, asked with `--image` (`[]` if none, as on pm's own questions; read-only `setup` items have no `images`): `[{id, url, type, width, height, bytes, missing, state, key}]`; the board shows them as thumbnails that open full size in a new tab |
