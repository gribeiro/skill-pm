section: Added
- Images on questions: `pm task ask`, `pm squad ask` and `pm request ask`
  take `--image PATH` (repeat for up to 6) to show screenshots with the
  question. Each file goes through the image checks (PNG, JPEG, WebP or
  GIF by content, 8 MB at most) and is copied into the store with the
  question, in one step: if anything is refused, nothing is asked and
  nothing is kept. An agent attaches only files in the project's
  repository, one of its worktrees or the temp folder; nothing under a pm
  home (`~/.skillpm`, `~/.servicepm`, `~/.claude/pm`) is ever attached, by
  anyone. Links are followed before the check, and folders, FIFOs and
  devices are refused without being opened. The command's text says how
  many images went with the question and its `--json` lists them
  (`images`: id, path, type, width, height, bytes, missing, removed).
- Needs you on the board shows a question's images: "2 images" on its row,
  and thumbnails under the question when you open it, each a link that
  opens the full image in a new tab. `GET /api/needs` items gain `images`.
