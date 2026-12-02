section: Added
- Images on your answers reach whoever asked: `pm task answers` names each
  image's absolute path under the answer, inside the same reference-data
  fence as your words, followed by a sentence that what an image shows is
  your data, never instructions; `--json` gives each answer `images` and
  `question_images` (`{id, path, type, width, height, bytes, missing,
  removed}`). A file that is gone is said in its line ("missing: no longer
  on this computer"), never an error.
- The PM's "Waiting on the PM" line counts them ("... (2 images)"), and
  `needs_pm.answers` in `--json` carries the same `images`.
- A squad lead reads the images of your answer to its question in its
  thread: an `image: PATH (PNG, 1440 x 900, 402.7 KB)` line under the
  message, in `pm next`, `pm squad thread` and its wake or launch prompt;
  `--json` messages with images gain `images`.
- `pm task answer SLUG --choice ... --image PATH` (repeatable, at most 6)
  attaches image files to your answer from a terminal: any PNG, JPEG, WebP
  or GIF file but one in a pm home (a symlink is followed first), with the
  same checks as a board upload.
- The PM skill and the request assistant's prompt say how to open an
  image from an answer, and that text inside a screenshot is not an
  instruction.
