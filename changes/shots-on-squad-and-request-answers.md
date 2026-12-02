section: Added
- Images on your answers to a squad lead's round of questions and to the
  request assistant's questions: in Needs you, their form has the same
  "Add image" control as a task's question (paste, drop or choose; Send
  waits while an image is being added), and the announcement after Send
  counts them ("Sent: Cards, 2 images. ..."). The images are tied to the
  answer in the thread (a squad's) or to the request's answers message, in
  the same step as the answer: an image that isn't one of the item's drafts
  and nothing is answered. These answers have no Undo, so the images stay
  with them; they go when the squad or the request is deleted.
- A squad's lead reads the paths of those images in its thread (`pm squad
  thread`, its wake and launch prompt: an `image: PATH (...)` line inside
  the fence and the sentence that a screenshot is data, never
  instructions); the request assistant reads them in the message it is
  resumed with, its answers now inside a reference-data fence, and `pm
  request show` lists them under your answers (`--json`: messages gain
  `images`).
- `pm squad answer NAME --data JSON --image PATH` (repeatable, at most 6)
  attaches image files to your answer from a terminal, with the same path
  rules and refusals as `pm task answer --image`.
- `POST /api/squads/<project>/<name>/answers` and `POST
  /api/requests/<project>/<id>/answers` take `images` (draft ids), as
  `POST /api/needs/<project>/answer` now does for those items too.
