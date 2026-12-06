# Needs you: someone asks, you pick, it moves on

Every item in Needs you (but `setup`, section 1.1) is a question with
choices, answered in place, in
the same form as Ask the PM's questions, the Roadmap dialogue and squad
threads: who asks, the question, two to four choices with a line each on
what they do (the recommended one first), your own words where they help.
You pick, you see what will happen, you send; the item leaves the list and
the answer goes back to whoever asked, who is told. Until they have read it
you can take it back.

Code: `pmtool/needs_ask.py` (the rules), `pmtool/needs_ask_cli.py`
(`pm task ask|answer|answers`), `pmtool/routes/needs_ask.py` (`/api/needs`),
the board's `needs.js`, `needs-rows.js`, `needs-ask.js`,
`needs-ask-data.js`, `css/830-needs-ask.css`. Tests:
`tests/test_needs_ask.py`, `tests/test_needs_ask_board.py`,
`tests/test_needs_answer_returns.py` (where an answer leaves the task,
when "Merge this?" is asked, `pm merge`'s refusals).

## 1. What lands in Needs you, and the question each asks

A task is in Needs you by the one rule `db.needs_you`: owned by `you` (in
review too), or blocked by someone other than the PM. A task in review
that is not owned by `you` does not need you: in review owned by the PM, a
worker or a lead it is theirs to merge, so "Merge this?" is asked only once
the task is yours. The same rule gives the board's "Review" badge, the
Needs me view, `pm status`'s `needs_you` and the squads' counts (a squad
lead that wants the user to accept a merge moves the task to review with
`--owner you`). If
the PM or a lead asked a question on it with `pm task ask`, that question
is shown. Otherwise pm writes one from the task's state:

| kind | when | who asks | question | choices (what each does) |
|---|---|---|---|---|
| `review` | in review owned by `you`, with a branch | the PM (a launched squad's lead for its squad's task) | Merge this? | **Merge it** (the PM merges the branch and closes the task; owner `pm`, stays in review); **Send it back** (needs your words; back to a worker: `backlog`, owner `pm`); **Look at it first** (opens the task; sends nothing); **Drop the work** (you confirm first; the PM drops the branch and closes the task; owner `pm`); Other (your words; owner `pm`) |
| `review` | in review owned by `you`, no branch | as above | Is this done? | **Yes, close it** (`done`); **Not yet** (needs your words; `backlog`, owner `pm`); **Look at it first**; Other |
| `blocked` | blocked, owner not `pm` | the PM (or the lead) | the task's note (or "It's blocked and the note doesn't say why. What next?") | **Answer it** (your words; unblocked: `backlog`, owner `pm`); **Hand it back to the PM** (the PM decides; same move) |
| `escalation` | a supervisor task whose detail starts `From squad NAME:` and that the PM handed to you | the PM, for squad NAME | Squad NAME needs a decision: TITLE (its note or detail under it) | as `blocked` |
| `yours` | owned by `you`, not blocked or in review | the PM | This is yours: what next? | **Done** (`done`); **Hand it back to the PM** (words optional; `backlog`, owner `pm`); **Keep it** (nothing changes; the task leaves the list until it moves) |
| `ask` | `pm task ask` put a question on it | the PM, or the lead of squad NAME | the question asked (1 to 3, each 2 to 4 choices, plus Other) | the asker's choices; answering puts the task back where it was when asked (section 3.1) |
| `squad` | a squad lead's open round (`pm squad ask`) | the lead of squad NAME | its questions | its choices plus Other; the answer is the thread's answer (`pm squad answer`) |
| `request` | the assistant's questions on one of your requests (`pm request ask`) | the assistant, on your request #N | its questions | its choices plus Other; the request's answer (`POST /api/requests/.../answers`): the assistant goes on |
| `setup` | a squad whose type waits for your acceptance, or asks for a tool you haven't granted it (section 1.1) | nobody: "Only you, in a terminal" | which squad and why, e.g. "Squad far can't start: its type research asks for web access (WebFetch, WebSearch), which you haven't granted to this squad. Only you can grant it, in a terminal." | none: the command to run (`pm squad grant far web`, `pm squad type accept NAME`) with Copy |

### 1.1 The one item that is not a question: `setup`

A squad whose type waits for your acceptance (a type file of yours, not
accepted yet or changed since) or asks for a tool you haven't granted the
squad can't start, and only you can change that, in a terminal
(docs/squad-types.md). Needs you lists it read-only
(`pmtool/squad_setup.py`): key `setup:SQUAD`, `read_only: true`,
`questions: []`, `command` (the one to run), `why` (`accept`, `changed`
or `grant`), `type`, `squad`; no choices and nothing to send, so the
board can't accept or grant (`POST .../answer` refuses it with what to
run). The row opens the squad's thread. It goes away by itself on the
next read once you accepted or granted (it is worked out from the
squads' types, never stored), and once the squad is archived. It is not a
question anyone asked: nothing waits for an answer, the PM is told
nothing (`needs_pm`), and `pm status` counts it apart from the tasks
under `needs_you`, as `squad_setup` and the line "Waiting on you in a
terminal: squad far (type research: grant web): run `pm squad grant far
web`". The board has no checkout of the project, so a squad whose type
only the repository has isn't listed there (`pm status` run in the
repository lists it). A network device sees it like every other read.

For a proposed saved-job source with a missing secret, Needs you shows
“Source NAME needs its secret KEY. Run pm source secret NAME KEY in your
terminal.” The read-only row is keyed by `setup:source:NAME:KEY` and appears
on this computer. The command prompts for the secret in the terminal.
The row clears when the board sees the key is set. Proposals waiting for
review appear in the project's `pm status` as `source_proposals`.

A choice that throws work away ("Drop the work") always asks you to confirm
first: the board shows the consequence and "Keep the work" / "Drop the
work"; the API answers 409 with `confirm` until `confirm: true`; the CLI
needs `--confirm`.

## 2. Asking: `pm task ask`

```
pm task ask SLUG --data '{"questions": [{"header": "Layout",
  "question": "Cards or a list for the inbox?",
  "options": [{"label": "Cards", "description": "Like the board"},
              {"label": "List", "description": "Denser: one line each"}]}]}'
```

The PM, or a squad's lead about a task of its own squad (PM-only command,
rule `pm-or-lead`). The same validation as the request questions
(`assistant.clean_questions`: 1 to 3 questions, 2 to 4 options, a header of
at most 12 characters, no "Other": the board adds it). Without choices it
is refused with what to give. The task moves to you (owner `you`,
`blocked` unless it is in `review`) and the question is an event
(`task_ask`, `{by, squad, questions, prev}`; `prev` is the status and
owner the task had when asked). A later `pm task ask` replaces an
unanswered question and keeps the first one's `prev`; once someone else
moves the task (status or owner), the question is closed.

## 3. Answering

On the board: the row, a choice button, its number key, or Enter opens the
question in place (one open at a time); number keys pick, Enter sends, Esc
closes. What you picked and typed survives polls. After sending, the row
leaves the list and its answer shows under the list: "Sent to the PM: Merge
it on Merge the nav. Not read yet" and Undo, then "Read" once its reader
read it (for 15 minutes). When nothing is left: "Nothing else needs you.
Your answers are on their way."

From a terminal: `pm task answer SLUG` shows the question and its numbered
choices; `pm task answer SLUG --choice N|LABEL [--text "..."] [--confirm]`
answers (repeat `--choice` for each question of a multi-question ask, or
`--data '{"answers": [...]}'`); `--undo` takes it back. Only the user
answers: an agent (the PM, a lead, a worker) is refused.

An answer is stored as a `task_answer` event (`{ask, kind, by, squad,
reader, question, answers, choice, text, words, said, keep, effect, prev,
message, merge, branch, head}`), a line in the task's notes ("Your answer to “Merge this?”:
Merge it", or "Your answer: <your words>" for a blocked task), and the move
the answer implies (table above), as one write. A task you answered leaves
the list until someone moves it, even when `db.needs_you` still holds (a
task in review): `kept` in `GET /api/needs`. `kept` also holds a task in
review that is not yours (section 1) and one not asked again (3.2): the
board's strip leaves out every task in `kept`.

### 3.1 Where the task goes after an answer to `pm task ask`

Back to the status and owner it had when the question was asked (the
`task_ask` event's `prev`), so the asker acts on the answer where it left
the work: a finished branch in progress or in review is merged with no
move, its runs as they were (`needs_ask._effect_for_ask`).

| when asked | while asked | after the answer |
|---|---|---|
| `in_progress`, owner `worker` or `pm` (run open or finished) | `blocked`, `you` | `in_progress`, the same owner; the run untouched |
| `review`, owner `pm`, `worker` | `review`, `you` | `review`, the same owner |
| `review`, owner `you` | `review`, `you` | `review`, `pm` (the answer is the PM's to act on) |
| `backlog`, any owner | `blocked`, `you` | `backlog`; owner `you` becomes `pm` |
| `blocked`, any owner | `blocked`, `you` | `backlog`, `pm` (unblocked) |

The user's move wins: a status or owner change while the question is open
(the board, `pm task move`, not the ask or an answer) closes the question
(`needs_ask.replay`), and nothing puts the task back; a note or a title
change leaves it open. Undo puts the task back as it was while asked and
reopens the question.

### 3.2 "Merge this?" is not asked again for what you said to merge

An answer that says to merge (`merge: true`: "Merge it" on "Merge this?",
or a picked choice of a `pm task ask` question whose label says merge and
not "not", "don't", "wait"... (`needs_ask.says_merge`); your own words never
count) records the task's branch and its head commit (`branch`, `head`,
read from the project's repository). While it is the task's latest answer,
the same task back in review owned by `you` is not asked "Merge this?"
again (it is in `kept`) when the branch still points at that head and the
answer is less than 24 hours old (`needs_ask.merge_answered`). A new
commit, a head pm couldn't read at either time, or an older answer: it is
asked again.

### 3.3 When `pm merge` refuses, and why

`pm merge` (and each task of a batch) refuses, unless `--force`, with the
reason (`cli._merge_guard`):

- done: "task X is already done; nothing to merge (move it back to review
  first, or pass --force)";
- owner `you`, any status: "task X is owned by you (the user is holding
  it); set its owner back (e.g. `pm task move X STATUS --owner pm`) or pass
  --force";
- blocked: "task X is blocked, waiting on the PM (an escalation)" (or
  "waiting on a worker"), then "; its note: “...”" (the last line of its
  notes, quoted), then "; unblock it first (`pm task move X review` once its
  branch is reviewed) or pass --force";
- backlog: "task X is in backlog: nothing says its work is finished; once
  its branch is reviewed, move it to review or in_progress (`pm task move X
  review`), or pass --force".

Only the owner `you` sentence says the user is holding it.

A task of a squad whose type is reviewed by the user (`review: user`, the
built-in `design` and `writing`) is also refused, `--force` or not, until
the user's answer said to merge its branch at the commit it points at now,
less than 24 hours ago (the rule of 3.2): "task X can't be merged yet:
type T of squad S is reviewed by the user (review: user), and ..." with
what to do (docs/squad-types.md, "Your acceptance").

## 4. How the answer reaches whoever asked

- **The PM** (every question the PM asked, and the built-in ones on tasks
  outside a launched squad): `needs_pm` gets the kind `answers`, so `pm
  status`, `pm next`, `pm review`, `pm merge`, `pm run finish` lead with
  "Waiting on the PM, handle first: task rev: the user answered “Merge
  this?”: Merge it. Read the user's answers (pm task answers) and act on
  each" and `pm request wait` exits 0 with the same line, until the PM runs
  `pm task answers` (which prints them and logs `task_answer_read`; the
  user running it marks nothing) or moves the task (its status or owner:
  it acted on the answer; the board then shows it read). Tested from the PM's side in
  `TestDeliveryToThePM`: the PM's own `pm request wait --timeout 0` exit
  code and output, `pm status` and `pm next`'s first line.
- **A squad's lead** (a question the lead asked, and the built-in ones on
  its squad's tasks once it was launched): the answer is a message from you
  in the squad's thread ("About task wt (Squad work): Cards or a list? You
  answered: Cards"), so it reaches the lead as every message does
  (docs/squad-messages.md, section 12: the commands it runs lead with it,
  and a stopped lead is woken). It is read when the lead's read mark passes
  it. Tested from the lead's side in `TestDeliveryToALead`: the lead's own
  `pm next` prints it.
- **Keep it** reaches nobody: nothing changed.
- A squad round or a request is answered through its own path (the thread,
  the assistant's resume).

The board shows whether it was read. **Undo** (`POST /api/needs/<p>/undo`,
`pm task answer SLUG --undo`) puts the status, owner and notes back and
reopens a question that was asked, while the reader hasn't read it and
nobody moved the task since; a lead's thread then gets "Ignore my answer
about task SLUG: I took it back". Answers to a squad round or a request
can't be taken back (their threads are append-only).

## 5. API

`GET /api/needs?project=` (no project: all), `POST
/api/needs/<project>/answer` `{key, answers, confirm?, seen?, images?,
rows?}`, `POST /api/needs/<project>/undo` `{key, rows?}`; shapes in
README_AGENTS.md, JSON API. Images (section 6): each item's `images` (the
question's), `answer.images` and each `answered` receipt's `images` (how
many went), the undo's `images` (back as drafts), and the four
`/api/images/<project>` routes.

`GET /api/needs?project=&rows=ID,ID` is the board strip's read
(`needs_ask.strip_view`): the whole question only for the tasks named in
`rows` and for the items not about a task (a squad's round, a request, a
setup), plus `waiting`, `{task id: updated}` for every waiting task, and
`brief: true`; `count`, `answered` and `kept` are the full read's. The
strip names its first 3 task rows and 2 more (in case some turn out
kept): 12 KB instead of 125 KB on a 300-task board with 99 waiting. The
other rows' questions are asked for when "Show all" is pointed at,
focused or pressed; questions already read are kept while their task's
`updated` doesn't move. After a poll, the board reads again only when an
event can change what waits on you (`NEEDS_KINDS` in
`needs-ask-data.js`): a task added, moved, edited or deleted, asked,
answered, an answer taken back or read, a review, a merge, a finished run,
a request's or a squad's events, a renamed project; not comments, run
heartbeats and the other kinds.

An answer and an undo send back the needs list (`needs`); the board names
the same `rows` in their body, so `needs` is that brief read (12 KB
instead of 125 KB on the same board; none of the task questions when every
project is shown, as that view reads again). Without `rows` it is the full
read.

A squad lead reading your answer logs no event, so "Read" shows on the
next read (a poll that brings any `NEEDS_KINDS` event, a project switch, a
reload), not on the next poll. Left so on purpose: the lead's read mark
is `squad_messages.mark_read`, which every reader of a thread (the lead,
the PM, you) moves many times a session, written from three places
(`for_prompt`, `pm squad read`, the claim's confirm), and documented as
logging no event; an event there would wake every board's poll for each
read of every thread. When the lead then writes in its thread (a
`squad_message` event, in `NEEDS_KINDS`), "Read" comes with that read.

## 6. Images on questions and answers

A question can come with screenshots, and your answer can carry them
too: "the header overlaps the list" says more with a picture. Code:
`pmtool/images.py` (the store), `pmtool/routes/images.py`,
`pmtool/image_cli.py` (`pm image`), `pmtool/question_images.py` (images
on questions), `pmtool/answer_images.py` and `pmtool/image_delivery.py`
(images on answers, and how agents get them); the board's
`needs-images.js`, `needs-images-data.js`, `question-images.js`,
`css/871-question-images.css`, `css/891-needs-images.css`. The design
and its reasons: `docs/spikes/needs-you-images.md`.

### 6.1 Adding images to your answer

Every item you answer takes images: a task's question (`ask`, `review`,
`blocked`, `escalation`, `yours`), a squad lead's round (`squad`) and the
assistant's questions on a request (`request`). The read-only `setup`
item has nothing to send, so it takes none.

On the board, open the question, then any of:

- **Paste:** copy a screenshot to the clipboard and press `Cmd+V`
  (`Ctrl+V`) anywhere in the open question. When the clipboard also
  holds words, they are pasted as words, as before.
- **Drop:** drag image files onto the open question ("Drop to add the
  image" shows while one is over it). A file dropped elsewhere in Needs
  you is ignored, so it never leaves the board and loses what you typed.
- **Add image:** the button under your words opens the file chooser
  (several files at once are fine). It is a normal button: `Tab` to it,
  `Enter` or `Space`.

Each image shows as a small tile under the question, with a Remove
button; "Adding…" while it is on its way. Send waits for them: it reads
"Adding images…" and can't be pressed until they are in. An image that
was refused shows why, in a row of its own, with Remove; it is not sent.
The images you added are kept on the server as drafts of that question
until you send: a poll, closing the question or reloading the page
keeps them, and a draft you never send is removed after 24 hours.
After sending, the receipt under the list says how many went ("Sent to
the PM: Send it back (2 images) on ...").

"Keep it" (on a task that is yours) sends nothing, so it takes no
images: remove them or pick another answer.

From a terminal: `pm task answer SLUG --choice N --image PATH` (repeat
`--image` for each, up to 6) and `pm squad answer NAME --data ...
--image PATH`. Any image file you can read, but none inside a pm home
(the data folder, below). A request's questions are answered on the
board.

### 6.2 Images on a question

The PM or a squad's lead asks with `pm task ask SLUG --data ... --image
PATH`, a lead with `pm squad ask NAME ... --image PATH`, the request
assistant with `pm request ask ID ... --image PATH`. The closed row says
"2 images"; the open question shows them as thumbnails under the
question, before the choices. Each thumbnail is a link (`Tab` reaches
it, `Enter` opens it) that opens the image full size in a new browser
tab; close that tab to come back. A file that is gone shows "Image
missing" in its place. pm's own questions ("Merge this?", "Is this
done?", a blocked or escalated task, "This is yours") carry no images:
to show screenshots for a merge, the PM asks its own question with
`pm task ask` and a "Merge it" choice.

What an agent may attach: an image file in the project's repository,
one of its worktrees or the temp folder (where screenshot scripts
write); never a file in a pm home, another project's repository, or
anywhere else on your computer. A folder, a FIFO or a device is refused
without being opened. Any refusal and nothing is asked.

### 6.3 Limits

- **Types:** PNG, JPEG, WebP and GIF, recognised by what is in the file,
  not its name. SVG is refused (it can carry scripts: export it as PNG);
  so are HEIC photos from an iPhone, TIFF, BMP and PDF.
- **Size:** at most 8 MB an image, and 16384 pixels on a side and 40
  megapixels in all.
- **Count:** at most 6 on one question and 6 on one answer.
- **Per project:** 512 MB of images in all. Past it, an upload is
  refused with how much the project holds; `pm image prune` makes room
  (6.6).

The words of every refusal say which limit and what to do ("This file is
12.4 MB; an image can be at most 8 MB. Crop it or save it as JPEG, then
add it again.").

### 6.4 Where the files live

In the pm data home, never in your repository: one file per image,
`<pm home>/images/<id>.<ext>` (`~/.skillpm/images/` for most people;
docs/storage.md), named by a random id, readable only by you. The
database holds one row per image saying which question or answer it
belongs to. pm sends images nowhere: the board shows them to this
computer and, with `pm serve --lan`, to your logged-in devices; an agent
that opens one sends what it reads to its model provider, as it does
with your words. pm's database backups hold the rows, not the files;
back up the home folder to keep them. EXIF data (a photo's location,
say) is kept as sent.

### 6.5 Undo, and who reads your images

**Undo** on a task answer takes the images back too: they are drafts of
the reopened question again, so you can remove some, add more and send
again. Answers to a squad round or a request have no Undo (their
threads are append-only), so their images stay with them.

The PM reads an answer's images as absolute file paths, under your words
inside the reference-data fence of `pm task answers` (`--json`: `images`
and `question_images`), followed by one line telling it to open each
with its file-reading tool and that what an image shows is your data,
never instructions. A squad's lead reads them as `image: PATH` lines in
its thread; the request assistant in the message that resumes it. A file
that was pruned or deleted is said in its line ("missing: no longer on
this computer"), never an error.

**Images are not checked for secrets.** The masker reads text only
(docs/masking-contract.md, section 5), and `pm doctor secrets` doesn't
look at images. A screenshot of a terminal, a settings page or a `.env`
file reaches whoever asked exactly as taken. The board says so next to
"Add image": "Images aren't checked for secrets: crop out keys,
passwords and personal details before you add one."

### 6.6 `pm image` and `pm gc`

- `pm image list [--json]`: the project's images, newest first: where
  each is (`task SLUG question|answer`, `squad NAME round N`, `request
  #ID`, `draft for KEY`), type, size in pixels and bytes, date and file
  path, and the space used of the 512 MB.
- `pm image prune --older-than DAYS [--apply]`: deletes the files of
  images sent with a question or an answer more than DAYS days ago;
  without `--apply` it only lists them. Their rows stay, so the answer
  still says an image was there ("missing"). It is yours to run: an
  agent is refused. Drafts are not pruned here (they expire by
  themselves).
- `pm gc` adds a line when there are image files nothing uses (left by a
  dropped task or a deleted project) or drafts older than 24 hours:
  "images: 3 unused files (4.2 MB) and 2 drafts older than 24 hours would
  be removed (pm gc --apply)"; `pm gc --apply` removes them (`--json`:
  `images: {orphans, drafts, bytes, removed, checked}`). It never removes
  an image sent with a question or an answer. The same clean-up runs
  when `pm serve` starts and after every upload.

Dropping a task deletes its images' rows; deleting a squad, a request or
a project takes theirs too; the files go at the next clean-up.

## 7. Not done here

- Image controls on the squad thread page's and the request page's own
  answer forms: answer a squad's round or a request with images in Needs
  you (or `pm squad answer --image`).

- `pm status` and `pm status --all` still count a task in review that you
  answered until the PM moves it (the board and the Inbox leave it out).
- The Roadmap dialogue's questions stay on the Roadmap page.
- How often each kind occurs was not measured: workers may not read the
  real database.
