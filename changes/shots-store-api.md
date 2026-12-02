section: Added
- Images on Needs-you questions and answers, the store and the API (the
  board and agent parts follow): a new `images` table (schema migration)
  and files in `<pm home>/images/`, named by a random id, folder 0700 and
  files 0600. PNG, JPEG, WebP and GIF are accepted by what is in the file,
  never its name (SVG is refused, as it can carry scripts), at most 8 MB,
  16384 pixels a side and 40 megapixels each, 6 per question or answer
  and 512 MB per project. `POST /api/images/<project>?key=KEY` takes a
  file as the raw body (with the page token), `GET /api/images/<project>`
  lists an item's drafts, `GET /api/images/<project>/<id>` serves one with
  no sniffing, a sandboxing CSP, same-origin only and an ETag, and
  `DELETE` removes a draft. The network listener's login covers them like
  every other route.
- `pm image list` and `pm image prune --older-than DAYS [--apply]` (the
  user's only); `pm gc` also reports images no question or answer needs
  and drafts older than 24 hours, and removes them with `--apply`.
- The route framework takes a raw request body with its own size cap
  (`route(..., raw_body=True, max_body=N)`), hands handlers the request's
  headers and can answer with something other than JSON (`routes.Raw`).
  JSON routes are unchanged, still capped at 64 KiB.
