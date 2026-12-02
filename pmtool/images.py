"""Images on Needs-you questions and answers: the store
(docs/spikes/needs-you-images.md, sections 2 and 3; docs/storage.md).

Each image is one file ``<pm home>/images/<id>.<ext>`` (folder 0700,
files 0600), named by a random 128-bit id (:func:`secrets.token_hex`) and
the type found in its bytes, never by an uploaded name, plus one row in
the ``images`` table that ties it to a question or an answer, or holds it
as a draft of one Needs-you item (``draft_key``: ``task:SLUG``,
``squad:NAME``, ``request:ID``) until the answer is sent.

What is accepted is decided by :func:`check` from the bytes alone: PNG,
JPEG, WebP and GIF by their first bytes, their size read from the header
(nothing is decoded), within :data:`MAX_BYTES`, :data:`MAX_SIDE` and
:data:`MAX_PIXELS`. Every refusal is a :class:`Refused` (a ValueError
with the HTTP status the board's route answers with).

Files are never unlinked inside a transaction (it may roll back): a row
is deleted or marked first, committed, and the file goes after. A file
left with no row (a crash between the two, a dropped task, a deleted
project) is removed by :func:`sweep`, which never touches an image that
has a row, or any other name. Standard library only; no image library.
"""

import hashlib
import json
import os
import re
import secrets
import stat
import struct
import time
import urllib.parse

from pmtool import db, paths

# Limits (section 3.2); the board's JS has the same numbers.
MAX_BYTES = 8 * 1024 * 1024            # 8,388,608 per image
MAX_SIDE = 16384                       # pixels on a side
MAX_PIXELS = 40000000                  # pixels in all
MAX_COUNT = 6                          # per question or answer
PROJECT_MAX_BYTES = 512 * 1024 * 1024  # 536,870,912 per project
DRAFT_HOURS = 24                       # a draft expires after this
ORPHAN_MINUTES = 10                    # a file with no row, before sweeping
TMP_HOURS = 1                          # a .tmp- file, before sweeping

TYPES = ("png", "jpeg", "webp", "gif")
EXT = {"png": "png", "jpeg": "jpg", "webp": "webp", "gif": "gif"}
CONTENT_TYPE = {"png": "image/png", "jpeg": "image/jpeg",
                "webp": "image/webp", "gif": "image/gif"}
LABEL = {"png": "PNG", "jpeg": "JPEG", "webp": "WebP", "gif": "GIF"}
AUTHORS = ("you", "pm", "lead", "assistant")
OWNERS = ("task_ask", "task_answer", "squad_question", "squad_answer",
          "request_question", "request_answer")

ID_RE = re.compile(r"^[0-9a-f]{32}$")
FILE_RE = re.compile(r"^([0-9a-f]{32})\.(png|jpg|webp|gif)$")
TMP_RE = re.compile(r"^\.tmp-[0-9a-f]{32}$")
KEY_RE = re.compile(r"^(task|squad|request|setup):([^\s:/]{1,128})$")

BOARD_NAME = "This file"

# The words of each refusal (section 3 and 5.1).
SETUP_KEY = ("Nothing to attach to: this item is done in a terminal, not "
             "answered.")
DUPLICATE = "This image is already in your answer."
TOO_MANY = ("An answer can carry at most 6 images: remove one to add "
            "another.")
NOT_A_DRAFT = ("An image in this answer isn't one of its drafts any more: "
               "add it again.")
ATTACHED_STAYS = "This image was sent with an answer and stays with it."
GONE = "this image is no longer on this computer"
PRUNE_AGENT = ("pm image prune deletes the user's images, so it is theirs "
               "to run")


class Refused(ValueError):
    """An image refused, with the words to show and the HTTP status the
    board's route answers with."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- sizes

def fmt_size(n):
    """``12.4 MB`` (bytes / 1,048,576, one decimal) from 1 MB up, else
    ``402.7 KB`` (bytes / 1024, one decimal)."""
    if n >= 1024 * 1024:
        return "%.1f MB" % (n / 1048576.0)
    return "%.1f KB" % (n / 1024.0)


def too_large(name, size):
    """The words for an image of ``size`` bytes over :data:`MAX_BYTES`."""
    return ("%s is %s; an image can be at most 8 MB. Crop it or save it as "
            "JPEG, then add it again." % (name, fmt_size(size)))


def too_large_upload(length):
    """The board route's 413 for a ``Content-Length`` over the cap."""
    return too_large(BOARD_NAME, length)


# ---------------------------------------------------------------- check

PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _damaged(name, kind):
    return Refused("%s looks like a %s image but is cut short or damaged, "
                   "so it wasn't added." % (name, LABEL[kind]))


def _is_svg(data):
    head = data[:512]
    text = None
    for bom, enc in ((b"\xef\xbb\xbf", "utf-8"), (b"\xff\xfe", "utf-16-le"),
                     (b"\xfe\xff", "utf-16-be")):
        if head.startswith(bom):
            text = head[len(bom):].decode(enc, "ignore")
            break
    if text is None:
        text = head.decode("utf-8", "ignore")
    text = text.lstrip(" \t\r\n\f\v").lower()
    if text.startswith("<svg"):
        return True
    return text.startswith("<?xml") and "<svg" in text[:256]


def _png(data, name):
    if len(data) < 24 or data[12:16] != b"IHDR":
        raise _damaged(name, "png")
    return struct.unpack(">II", data[16:24])


def _gif(data, name):
    if len(data) < 10:
        raise _damaged(name, "gif")
    return struct.unpack("<HH", data[6:10])


def _webp(data, name):
    chunk = data[12:16]
    if chunk == b"VP8X" and len(data) >= 30:
        return (1 + int.from_bytes(data[24:27], "little"),
                1 + int.from_bytes(data[27:30], "little"))
    if chunk == b"VP8L" and len(data) >= 25 and data[20] == 0x2F:
        bits = int.from_bytes(data[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b"VP8 " and len(data) >= 30 and \
            data[23:26] == b"\x9d\x01\x2a":
        w, h = struct.unpack("<HH", data[26:30])
        return w & 0x3FFF, h & 0x3FFF
    raise _damaged(name, "webp")


# SOFn markers: C0-CF but DHT (C4), JPG (C8) and DAC (CC).
_SOF = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}


def _jpeg(data, name):
    i, n = 2, len(data)
    while True:
        if i >= n or data[i] != 0xFF:
            raise _damaged(name, "jpeg")
        while i < n and data[i] == 0xFF:  # fill bytes
            i += 1
        if i >= n:
            raise _damaged(name, "jpeg")
        m = data[i]
        i += 1
        if m == 0x01 or 0xD0 <= m <= 0xD8:  # no length
            continue
        if m in (0xD9, 0xDA):  # end of image, or scan data with no frame
            raise _damaged(name, "jpeg")
        if i + 2 > n:
            raise _damaged(name, "jpeg")
        length = struct.unpack(">H", data[i:i + 2])[0]
        if length < 2:
            raise _damaged(name, "jpeg")
        if m in _SOF:
            if length < 7 or i + 7 > n:
                raise _damaged(name, "jpeg")
            h, w = struct.unpack(">HH", data[i + 3:i + 7])
            return w, h
        i += length


def check(data, name=BOARD_NAME):
    """``(type, width, height)`` of the image in ``data`` (bytes), found
    in its first bytes and header only, or :class:`Refused` with the
    words of section 3. ``name``: the path (CLI) or "This file" (board).
    The file name, a browser's type and any Content-Type are never
    asked."""
    if not data:
        raise Refused("%s is empty." % name)
    if len(data) > MAX_BYTES:
        raise Refused(too_large(name, len(data)), 413)
    if data.startswith(PNG_SIG):
        kind, (w, h) = "png", _png(data, name)
    elif data[:6] in (b"GIF87a", b"GIF89a"):
        kind, (w, h) = "gif", _gif(data, name)
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        kind, (w, h) = "webp", _webp(data, name)
    elif data[:3] == b"\xff\xd8\xff":
        kind, (w, h) = "jpeg", _jpeg(data, name)
    elif _is_svg(data):
        raise Refused("%s is an SVG image, and SVG isn't accepted because "
                      "it can carry scripts. Export it as PNG and add that."
                      % name)
    else:
        raise Refused("%s isn't a PNG, JPEG, WebP or GIF image (pm looks at "
                      "what is in the file, not its name), so it wasn't "
                      "added." % name)
    if not w or not h:
        raise _damaged(name, kind)
    if w > MAX_SIDE or h > MAX_SIDE or w * h > MAX_PIXELS:
        raise Refused("%s is %d x %d pixels; an image can be at most 16384 "
                      "pixels on a side and 40 megapixels." % (name, w, h))
    return kind, w, h


# ---------------------------------------------------------------- files

def folder():
    """``<pm home>/images``: every project's images, flat."""
    return os.path.join(paths.pm_home(), "images")


def ensure_folder():
    """The images folder, made 0700 if missing (and set to 0700 if not);
    a symlink or anything not a folder there is refused."""
    f = folder()
    os.makedirs(os.path.dirname(f), exist_ok=True)
    try:
        os.mkdir(f, 0o700)
    except FileExistsError:
        pass
    st = os.lstat(f)
    if not stat.S_ISDIR(st.st_mode):
        raise OSError("%s is not a folder, so no image can be stored" % f)
    if stat.S_IMODE(st.st_mode) != 0o700:
        os.chmod(f, 0o700)
    return f


def check_id(image_id):
    """True for a well-formed image id (32 lowercase hex characters)."""
    return isinstance(image_id, str) and bool(ID_RE.match(image_id))


def path_of(row):
    """The absolute path of a row's file (made when read; never stored)."""
    if not check_id(row["id"]) or row["type"] not in EXT:
        raise ValueError("not an image row")
    return os.path.join(folder(), "%s.%s" % (row["id"], EXT[row["type"]]))


def db_file(conn):
    """The real path of ``conn``'s main database file ("" in memory)."""
    for row in conn.execute("PRAGMA database_list"):
        if row[1] == "main":
            return os.path.realpath(row[2]) if row[2] else ""
    return ""


def home_matches(conn):
    """True when ``conn``'s database is the one in the same home as
    :func:`folder` (its folder is :func:`pmtool.paths.pm_home`). Only then
    can a file in the folder be judged by this database's rows: with
    ``PM_HOME`` at one home and ``PM_DB`` at another database (a test, a
    copy, a restored backup), every image there would look like it had no
    row."""
    f = db_file(conn)
    return bool(f) and os.path.dirname(f) == os.path.realpath(
        paths.pm_home())


def not_here_words(conn):
    return ("this database is not the one in %s"
            % os.path.realpath(paths.pm_home()))


def check_home(conn):
    """:class:`Refused` (409) unless :func:`home_matches`: no file is
    written to, or deleted from, another database's images folder."""
    if not home_matches(conn):
        raise Refused("Images can't be stored or removed here: %s, so its "
                      "images folder isn't this database's."
                      % not_here_words(conn), 409)


def write_file(data, name=BOARD_NAME, conn=None):
    """Check ``data`` (:func:`check`) and write it to the store: a
    ``.tmp-<id>`` file (``O_CREAT|O_EXCL``, 0600), fsync, renamed to
    ``<id>.<ext>``. Returns ``{id, type, width, height, bytes, sha256}``.
    The file has no row yet: insert one (:func:`add_attached`) or
    :func:`discard` it; else the sweep removes it after
    :data:`ORPHAN_MINUTES`. With ``conn``: :func:`check_home` first."""
    kind, w, h = check(data, name)
    if conn is not None:
        check_home(conn)
    f = ensure_folder()
    image_id = secrets.token_hex(16)
    tmp = os.path.join(f, ".tmp-" + image_id)
    final = os.path.join(f, "%s.%s" % (image_id, EXT[kind]))
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(tmp, flags, 0o600)
    try:
        view = memoryview(data)
        while view:
            n = os.write(fd, view)
            view = view[n:]
        os.fsync(fd)
    except BaseException:
        os.close(fd)
        _unlink(tmp)
        raise
    os.close(fd)
    try:
        os.rename(tmp, final)
    except BaseException:
        _unlink(tmp)
        raise
    return {"id": image_id, "type": kind, "width": w, "height": h,
            "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def discard(info):
    """Remove the file :func:`write_file` wrote, when its row wasn't
    inserted (never inside a transaction)."""
    _unlink(path_of(info))


def _unlink(p):
    try:
        os.unlink(p)
        return True
    except FileNotFoundError:
        return False


def read_file(row):
    """The bytes of a row's file, or None when it is missing (removed,
    deleted by hand, not a regular file). Never follows a symlink."""
    if row["removed"]:
        return None
    try:
        fd = os.open(path_of(row), os.O_RDONLY | getattr(os, "O_NOFOLLOW",
                                                         0))
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        chunks, left = [], MAX_BYTES + 1
        while left > 0:
            b = os.read(fd, min(left, 1 << 20))
            if not b:
                break
            chunks.append(b)
            left -= len(b)
        return b"".join(chunks)
    finally:
        os.close(fd)


def is_missing(row):
    if row["removed"]:
        return True
    try:
        return not stat.S_ISREG(os.lstat(path_of(row)).st_mode)
    except OSError:
        return True


# ---------------------------------------------------------------- shapes

def board_shape(row):
    """What the board gets: ``{id, url, type, width, height, bytes,
    missing, state, key}``; never a path."""
    return {"id": row["id"],
            "url": "/api/images/%s/%s" % (
                urllib.parse.quote(row["project"], safe=""), row["id"]),
            "type": row["type"], "width": row["width"],
            "height": row["height"], "bytes": row["bytes"],
            "missing": is_missing(row), "state": row["state"],
            "key": row["draft_key"]}


def agent_shape(row):
    """What an agent gets: ``{id, path, type, width, height, bytes,
    missing, removed}``; never a URL."""
    return {"id": row["id"], "path": path_of(row), "type": row["type"],
            "width": row["width"], "height": row["height"],
            "bytes": row["bytes"], "missing": is_missing(row),
            "removed": row["removed"]}


def _rows(cur):
    return [dict(r) for r in cur.fetchall()]


# ---------------------------------------------------------------- reads

def get(conn, project, image_id):
    """The row of image ``image_id`` in ``project``, or None (a malformed
    id is None too)."""
    if not check_id(image_id):
        return None
    row = conn.execute("SELECT * FROM images WHERE id = ? AND project = ?",
                       (image_id, project)).fetchone()
    return dict(row) if row is not None else None


def drafts(conn, project, key):
    """The drafts made for Needs-you item ``key``, in ``position`` order."""
    return _rows(conn.execute(
        "SELECT * FROM images WHERE project = ? AND draft_key = ? AND"
        " state = 'draft' ORDER BY position, created, id", (project, key)))


def of_event(conn, event_id):
    """The images attached to a ``task_ask`` or ``task_answer`` event."""
    return _rows(conn.execute(
        "SELECT * FROM images WHERE event_id = ? AND state = 'attached'"
        " ORDER BY position, id", (event_id,)))


def of_squad_message(conn, message_id):
    return _rows(conn.execute(
        "SELECT * FROM images WHERE squad_message_id = ? AND"
        " state = 'attached' ORDER BY position, id", (message_id,)))


def of_request_message(conn, message_id):
    return _rows(conn.execute(
        "SELECT * FROM images WHERE request_message_id = ? AND"
        " state = 'attached' ORDER BY position, id", (message_id,)))


def project_bytes(conn, project):
    """Bytes the project's images hold (attached and drafts, not
    removed): what :data:`PROJECT_MAX_BYTES` caps."""
    return conn.execute(
        "SELECT COALESCE(SUM(bytes), 0) FROM images WHERE project = ? AND"
        " removed IS NULL", (project,)).fetchone()[0]


def where(conn, row):
    """Where an image is, in words: ``task SLUG question|answer``,
    ``squad NAME round N``, ``request #ID``, ``draft for KEY``."""
    if row["state"] == "draft":
        return "draft for %s" % row["draft_key"]
    owner = row["owner"] or ""
    if owner.startswith("task_") and row["task_id"]:
        slug = row["task_id"].split("--", 1)[-1]
        return "task %s %s" % (slug, "question" if owner == "task_ask"
                               else "answer")
    if row["squad_message_id"] is not None:
        m = conn.execute(
            "SELECT s.name, m.body FROM squad_messages m JOIN squads s ON"
            " s.id = m.squad_id WHERE m.id = ?",
            (row["squad_message_id"],)).fetchone()
        if m is not None:
            try:
                rnd = json.loads(m["body"]).get("round")
            except (ValueError, AttributeError):
                rnd = None
            return "squad %s round %s" % (m["name"], rnd if rnd else "?")
    if row["request_message_id"] is not None:
        m = conn.execute("SELECT request_id FROM request_messages WHERE"
                         " id = ?", (row["request_message_id"],)).fetchone()
        if m is not None:
            return "request #%d" % m["request_id"]
    return owner.replace("_", " ") or "attached"


def list_images(conn, project):
    """The project's images, newest first, each the agent shape plus
    ``where``, ``state``, ``created``."""
    out = []
    for r in _rows(conn.execute(
            "SELECT * FROM images WHERE project = ? ORDER BY created DESC,"
            " rowid DESC", (project,))):
        d = agent_shape(r)
        d.update(where=where(conn, r), state=r["state"], created=r["created"],
                 owner=r["owner"], key=r["draft_key"])
        out.append(d)
    return out


# ---------------------------------------------------------------- keys

def parse_key(key):
    """``(kind, value)`` of a Needs-you key, or None when malformed."""
    m = KEY_RE.match(key or "") if isinstance(key, str) else None
    return (m.group(1), m.group(2)) if m else None


def check_key(conn, project, key):
    """The task id a draft for ``key`` belongs to (None for a squad or a
    request), when something waits on the user as ``key`` in ``project``;
    else :class:`Refused`. Cheap on purpose: a task that
    :func:`pmtool.db.needs_you`, a squad with an open round, a request
    ``working``; never ``needs_ask.items`` (that read settles runs and can
    start an agent, which an upload must not do)."""
    nothing = Refused("nothing waits on you as %s in %s"
                      % (str(key)[:160], project), 404)
    parsed = parse_key(key)
    if parsed is None:
        raise nothing
    kind, value = parsed
    if kind == "setup":
        raise Refused(SETUP_KEY)
    if kind == "task":
        t = db.get_task(conn, project, value)
        if t is None or not db.needs_you(t):
            raise nothing
        return t["id"]
    if kind == "squad":
        from pmtool import squad_messages
        if not any(q["squad"] == value
                   for q in squad_messages.needs_you(conn, project)):
            raise nothing
        return None
    from pmtool import requests_store
    if not (value.isascii() and value.isdigit()):
        raise nothing
    try:
        r = requests_store.get_request(conn, project, int(value))
    except (KeyError, ValueError):
        raise nothing from None
    if r["status"] != "working":
        raise nothing
    return None


# ---------------------------------------------------------------- writes

def _check_room(conn, project, size):
    used = project_bytes(conn, project)
    if used + size > PROJECT_MAX_BYTES:
        raise Refused(
            "Project %s already holds %s of images; adding this one would "
            "pass 512 MB. Remove old ones with pm image prune --older-than "
            "DAYS, then add it again." % (project, fmt_size(used)), 409)


def _insert(conn, project, info, author, state, draft_key=None, owner=None,
            task_id=None, event_id=None, squad_message_id=None,
            request_message_id=None, position=0):
    if author not in AUTHORS:
        raise ValueError("unknown image author %r" % (author,))
    if owner is not None and owner not in OWNERS:
        raise ValueError("unknown image owner %r" % (owner,))
    ts = db.now()
    conn.execute(
        "INSERT INTO images (id, project, type, bytes, width, height,"
        " sha256, author, state, draft_key, owner, task_id, event_id,"
        " squad_message_id, request_message_id, position, created,"
        " attached) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,"
        " ?, ?)",
        (info["id"], project, info["type"], info["bytes"], info["width"],
         info["height"], info["sha256"], author, state, draft_key, owner,
         task_id, event_id, squad_message_id, request_message_id, position,
         ts, ts if state == "attached" else None))
    return get(conn, project, info["id"])


def add_draft(conn, project, key, data, author="you", name=BOARD_NAME):
    """Store ``data`` as a draft of Needs-you item ``key``: the board's
    upload. Checks the key (:func:`check_key`), the bytes (:func:`check`),
    then, under the write lock, the count (:data:`MAX_COUNT`), the same
    bytes twice and the project's room; writes the file first and removes
    it again if the row isn't inserted. Logs ``image_add`` ``{id, type,
    bytes, key}``. Returns the row. Not inside a transaction: a refused
    file is removed after the rollback."""
    if conn.in_transaction:
        raise RuntimeError("images.add_draft runs outside a transaction")
    if db.get_project(conn, project) is None:
        raise Refused("unknown project %r" % (project,), 404)
    check_home(conn)
    task_id = check_key(conn, project, key)
    info = write_file(data, name, conn)
    try:
        with db.write_tx(conn):
            have = drafts(conn, project, key)
            if len(have) >= MAX_COUNT:
                raise Refused(TOO_MANY, 409)
            if any(r["sha256"] == info["sha256"] for r in have):
                raise Refused(DUPLICATE)
            _check_room(conn, project, info["bytes"])
            pos = max([r["position"] for r in have] or [-1]) + 1
            row = _insert(conn, project, info, author, "draft",
                          draft_key=key, task_id=task_id, position=pos)
            db._log(conn, project, "image_add", task_id, {
                "id": info["id"], "type": info["type"],
                "bytes": info["bytes"], "key": key})
    except BaseException:
        discard(info)  # the transaction is over: rolled back
        raise
    return row


def add_attached(conn, project, info, author, owner, position=0,
                 task_id=None, event_id=None, squad_message_id=None,
                 request_message_id=None):
    """Insert the row of a file :func:`write_file` wrote, attached to a
    question or an answer (``owner`` in :data:`OWNERS`) in the caller's
    transaction. Checks the project's room (:class:`Refused`, 409). On a
    rollback the caller :func:`discard`\\ s the file (or the sweep does).
    Returns the row. :class:`Refused` unless :func:`home_matches`."""
    check_home(conn)
    with db.write_tx(conn):
        _check_room(conn, project, info["bytes"])
        return _insert(conn, project, info, author, "attached", owner=owner,
                       task_id=task_id, event_id=event_id,
                       squad_message_id=squad_message_id,
                       request_message_id=request_message_id,
                       position=position)


def attach_drafts(conn, project, key, ids, owner, task_id=None,
                  event_id=None, squad_message_id=None,
                  request_message_id=None):
    """Attach the drafts ``ids`` of ``key`` (in that order) to an answer,
    in the caller's transaction: ``state 'attached'``, ``owner``, the
    event or message they belong to, ``position`` = their index,
    ``draft_key`` NULL. :class:`Refused` (400) when an id isn't a draft of
    ``key`` in ``project`` (or is given twice), or more than
    :data:`MAX_COUNT` are given. Returns the rows."""
    ids = list(ids or ())
    if len(ids) > MAX_COUNT:
        raise Refused(TOO_MANY)
    if len(set(ids)) != len(ids):
        raise Refused(NOT_A_DRAFT)
    out = []
    with db.write_tx(conn):
        ts = db.now()
        for pos, image_id in enumerate(ids):
            r = get(conn, project, image_id) if check_id(image_id) else None
            if r is None or r["state"] != "draft" or r["draft_key"] != key:
                raise Refused(NOT_A_DRAFT)
            conn.execute(
                "UPDATE images SET state = 'attached', draft_key = NULL,"
                " owner = ?, task_id = COALESCE(?, task_id), event_id = ?,"
                " squad_message_id = ?, request_message_id = ?,"
                " position = ?, attached = ? WHERE id = ?",
                (owner, task_id, event_id, squad_message_id,
                 request_message_id, pos, ts, image_id))
            out.append(get(conn, project, image_id))
    return out


def to_drafts(conn, project, event_id, key):
    """Undo of a task answer, in the caller's transaction: the images
    attached to ``event_id`` become drafts of ``key`` again
    (``owner``, ``event_id``, ``squad_message_id``, ``attached`` NULL).
    Returns the rows, in their order."""
    with db.write_tx(conn):
        rows = [r for r in of_event(conn, event_id)
                if r["project"] == project]
        for r in rows:
            conn.execute(
                "UPDATE images SET state = 'draft', draft_key = ?,"
                " owner = NULL, event_id = NULL, squad_message_id = NULL,"
                " attached = NULL WHERE id = ?", (key, r["id"]))
        return [get(conn, project, r["id"]) for r in rows]


def remove_draft(conn, project, image_id):
    """Delete a draft's row (committed), then its file. KeyError for an
    unknown id; :class:`Refused` (409) for an attached image. Logs
    ``image_remove`` ``{id, key}``. Returns the id."""
    row = get(conn, project, image_id)
    if row is None:
        raise Refused("no image %s in project %s"
                      % (str(image_id)[:64], project), 404)
    if row["state"] != "draft":
        raise Refused(ATTACHED_STAYS, 409)
    check_home(conn)
    with db.write_tx(conn):
        n = conn.execute("DELETE FROM images WHERE id = ? AND state ="
                         " 'draft'", (image_id,)).rowcount
        if not n:
            raise Refused(ATTACHED_STAYS, 409)
        db._log(conn, project, "image_remove", row["task_id"],
                {"id": image_id, "key": row["draft_key"]})
    _unlink(path_of(row))
    return image_id


# ---------------------------------------------------------------- sweep

def _cutoff(seconds, now=None):
    t = time.time() if now is None else now
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t - seconds))


def sweep(conn, apply=True, now=None):
    """Remove what no row needs: a ``<32 hex>.<png|jpg|webp|gif>`` file
    older than :data:`ORPHAN_MINUTES` with no row, a ``.tmp-<id>`` file
    older than :data:`TMP_HOURS`, and every draft past
    :data:`DRAFT_HOURS` (row, then file). Never another name, never a
    file with a row, never a symlink or a folder. ``apply=False`` only
    counts. Returns ``{orphans, drafts, bytes, removed, checked}``
    (``removed``: files deleted). Must not run inside a transaction.

    Unless the open database is the one in the folder's home
    (:func:`home_matches`), no file is counted or deleted (``checked``
    False): expired draft rows of this database still go, their files
    stay."""
    if conn.in_transaction:
        raise RuntimeError("images.sweep runs outside a transaction")
    t = time.time() if now is None else now
    here = home_matches(conn)
    out = {"orphans": 0, "drafts": 0, "bytes": 0, "removed": 0,
           "checked": here}
    old = [dict(r) for r in conn.execute(
        "SELECT * FROM images WHERE state = 'draft' AND created < ?",
        (_cutoff(DRAFT_HOURS * 3600, t),))]
    out["drafts"] = len(old)
    out["bytes"] += sum(r["bytes"] for r in old)
    if apply and old:
        gone = []
        with db.write_tx(conn):
            for r in old:
                if conn.execute("DELETE FROM images WHERE id = ? AND state"
                                " = 'draft'", (r["id"],)).rowcount:
                    gone.append(r)
        for r in gone:  # committed: the files can go
            if here and _unlink(path_of(r)):
                out["removed"] += 1
    if not here:
        return out
    try:
        names = os.listdir(folder())
    except OSError:
        return out
    f = folder()
    for n in sorted(names):
        m, tmp = FILE_RE.match(n), TMP_RE.match(n)
        if not m and not tmp:
            continue
        p = os.path.join(f, n)
        try:
            st = os.lstat(p)
        except OSError:
            continue
        if not stat.S_ISREG(st.st_mode):
            continue
        age = t - st.st_mtime
        if tmp:
            if age < TMP_HOURS * 3600:
                continue
        else:
            if age < ORPHAN_MINUTES * 60 or conn.execute(
                    "SELECT 1 FROM images WHERE id = ?",
                    (m.group(1),)).fetchone() is not None:
                continue
            out["orphans"] += 1
        out["bytes"] += st.st_size
        if apply and _unlink(p):
            out["removed"] += 1
    return out


def sweep_line(s):
    """``pm gc``'s line for a :func:`sweep` count, or None when there is
    nothing to remove. ``home``: what to name when it wasn't checked."""
    if s.get("checked") is False:
        return "images: not checked, this database is not the one in %s" % (
            os.path.realpath(paths.pm_home()))
    n = s["orphans"]
    if not n and not s["drafts"]:
        return None
    return ("images: %d unused file%s (%s) and %d draft%s older than %d "
            "hours %s" % (n, "" if n == 1 else "s", fmt_size(s["bytes"]),
                          s["drafts"], "" if s["drafts"] == 1 else "s",
                          DRAFT_HOURS,
                          "removed" if s.get("applied") else
                          "would be removed (pm gc --apply)"))


# ---------------------------------------------------------------- prune

def prune(conn, project, older_than, apply=False):
    """Attached images of ``project`` created more than ``older_than``
    days ago and not yet removed (drafts are the sweep's). With ``apply``:
    set ``removed`` (committed, with an ``image_prune`` event ``{count,
    bytes, older_than}``), then delete the files. Returns ``{project,
    older_than, apply, images: [agent shape + where], count, bytes}``."""
    if isinstance(older_than, bool) or not isinstance(older_than, int) or \
            older_than < 0:
        raise ValueError("--older-than takes a number of days (0 or more)")
    rows = _rows(conn.execute(
        "SELECT * FROM images WHERE project = ? AND state = 'attached' AND"
        " removed IS NULL AND created < ? ORDER BY created, rowid",
        (project, _cutoff(older_than * 86400))))
    listed = []
    for r in rows:
        d = agent_shape(r)
        d.update(where=where(conn, r), created=r["created"])
        listed.append(d)
    total = sum(r["bytes"] for r in rows)
    if apply and rows:
        check_home(conn)
        ts = db.now()
        done = []
        with db.write_tx(conn):
            for r in rows:
                if conn.execute("UPDATE images SET removed = ? WHERE id = ?"
                                " AND removed IS NULL",
                                (ts, r["id"])).rowcount:
                    done.append(r)
            db._log(conn, project, "image_prune", None, {
                "count": len(done), "bytes": sum(r["bytes"] for r in done),
                "older_than": older_than})
        for r in done:
            _unlink(path_of(r))
        for d in listed:
            d["removed"], d["missing"] = ts, True
    return {"project": project, "older_than": older_than,
            "apply": bool(apply), "images": listed, "count": len(rows),
            "bytes": total}
