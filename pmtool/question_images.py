"""Images on questions: ``--image PATH`` on ``pm task ask``, ``pm squad
ask`` and ``pm request ask``, and the question's images on each Needs-you
item (docs/spikes/needs-you-images.md, sections 2.3, 5.4 and 6).

Which files may be attached is a security boundary: this is how an agent
puts a file in front of the user. The rules (section 6), on the real path
of the file (symlinks resolved):

1. never under a pm home (:func:`homes`: this process's home, the
   ``~/.skillpm``, ``~/.servicepm`` and ``~/.claude/pm`` of ``$HOME`` and of
   the password database, and any home a migration pointer names),
   checked first and on the path as given too, for anyone;
2. an agent (any caller :func:`pmtool.hosts.role_of` doesn't call the
   user) only inside the project's repository, one of its worktrees or a
   temp folder (:func:`pmtool.agent_guard.temp_roots`);
3. the user at a terminal: any other file;
4. only a regular file, checked before it is opened (a FIFO or a device
   is never opened, so nothing blocks), opened without following a link
   and without blocking, and read up to :data:`pmtool.images.MAX_BYTES`
   + 1 bytes, never more.

Then each file goes through :func:`pmtool.images.check` (type and size by
content) and is written to the store; the rows are inserted in the same
transaction as the question (:func:`ask_with`). If anything fails, the
question isn't asked and the written files are removed again. Standard
library only.
"""

import errno
import os
import stat

from pmtool import db, images

FLAG = "--image"
OWNER_OF = {"task": "task_ask", "squad": "squad_question",
            "request": "request_question"}


def too_many(n):
    return ("--image given %d times: a question carries at most %d images."
            % (n, images.MAX_COUNT))


def in_home(path, home):
    return ("--image %s: that file is in pm's data home (%s), and nothing "
            "there is attached. Save the image in your repository, a "
            "worktree or the temp folder and attach that." % (path, home))


def outside(path, root, tmp):
    return ("--image %s: an agent attaches only files in this project's "
            "repository (%s), one of its worktrees or the temp folder (%s). "
            "Save your screenshot there and attach that."
            % (path, root or "none found", tmp or "none found"))


def not_a_file(path):
    return "--image %s isn't a file." % path


def unreadable(path, reason):
    return "--image %s can't be read: %s" % (path, reason)


# ---------------------------------------------------------------- where

def _forms(p):
    """``p`` as written (absolute, normalised) and as it really is."""
    a = os.path.normpath(os.path.abspath(os.path.expanduser(p)))
    out = [a]
    try:
        r = os.path.realpath(a)
    except (OSError, ValueError):
        r = a
    if r not in out:
        out.append(r)
    return out


def _under(path, root):
    root = root.rstrip(os.sep) or os.sep
    return path == root or path.startswith(root + os.sep)


def homes(env=None):
    """``[shown]``: every pm home a file must never be attached from."""
    from pmtool import home, paths
    env = os.environ if env is None else env
    out = []

    def add(h):
        if h and h not in out:
            out.append(h)
    try:
        add(os.path.abspath(paths.pm_home()))
    except Exception:  # noqa: BLE001 - the guard refused: the homes below
        pass
    for h in home.homes(env):
        add(h)
    try:
        import pwd
        real = pwd.getpwuid(os.getuid()).pw_dir
        for h in home.homes(dict(env, HOME=real)):
            add(h)
    except (ImportError, KeyError, OSError):
        pass
    try:
        for d in home.default_db_paths(env):
            add(os.path.dirname(d))
    except Exception:  # noqa: BLE001 - a broken pointer: the homes above
        pass
    return out


def _fold(p):
    """``p`` compared without case (macOS folders usually ignore it)."""
    return os.path.normcase(p).casefold()


def _home_of(forms, hs):
    forms = [_fold(f) for f in forms]
    for h in hs:
        for root in _forms(h):
            if any(_under(f, _fold(root)) for f in forms):
                return h
    return None


def home_of(path, hs):
    """The home of ``hs`` that ``path`` (as written or as it really is) is
    in, or None."""
    return _home_of(_forms(path), hs)


def is_user(environ=None):
    """True when the user runs this command at a terminal (no agent
    marker); everyone else is an agent here."""
    from pmtool import hosts
    return hosts.role_of(environ) == "user"


def agent_roots(conn, project, hint):
    """``(repository, [real paths of it and its worktrees])``: where an
    agent may attach from, besides the temp folders. ``(None, [])`` when
    the project's repository isn't found."""
    from pmtool import gitlinks, gitops
    try:
        root = gitlinks.repo_for(conn, project, hint)
    except Exception:  # noqa: BLE001 - no repository: temp folders only
        root = None
    if not root:
        return None, []
    out = [os.path.realpath(root)]
    try:
        for w in gitops.list_worktrees(root):
            p = os.path.realpath(w["path"])
            if p not in out:
                out.append(p)
    except Exception:  # noqa: BLE001 - the main checkout still counts
        pass
    return root, out


def temp_roots(env=None):
    from pmtool import agent_guard
    return agent_guard.temp_roots(env)


# ---------------------------------------------------------------- reading

def read_checked(path, real):
    """The bytes of regular file ``real`` (the path :func:`check_path`
    judged), at most :data:`pmtool.images.MAX_BYTES` + 1 of them."""
    try:
        st = os.stat(real)
    except OSError as e:
        raise ValueError(unreadable(path, e.strerror or str(e))) from None
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(not_a_file(path))
    if st.st_size > images.MAX_BYTES:
        raise images.Refused(images.too_large(path, st.st_size), 413)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | \
        getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(real, flags)
    except OSError as e:
        if e.errno == errno.ELOOP:  # it became a link since: judged again
            raise ValueError(not_a_file(path)) from None
        raise ValueError(unreadable(path, e.strerror or str(e))) from None
    try:
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode) or (fst.st_dev, fst.st_ino) != \
                (st.st_dev, st.st_ino):
            raise ValueError(not_a_file(path))
        chunks, left = [], images.MAX_BYTES + 1
        while left > 0:
            try:
                b = os.read(fd, min(left, 1 << 20))
            except OSError as e:
                raise ValueError(unreadable(path, e.strerror or str(e))) \
                    from None
            if not b:
                break
            chunks.append(b)
            left -= len(b)
    finally:
        os.close(fd)
    data = b"".join(chunks)
    if len(data) > images.MAX_BYTES:  # it grew since: never more than this
        raise images.Refused(images.too_large(path, len(data)), 413)
    return data


_read = read_checked  # the name it had first


def check_path(path, user, hs, roots, temps, repo=None):
    """The real path of ``path`` when section 6's rules accept it, else
    ValueError with the words. ``user``: the user at a terminal; ``hs``:
    :func:`homes`; ``roots``: the repository and its worktrees (real
    paths); ``temps``: the temp folders (real paths)."""
    if not isinstance(path, str) or not path or "\0" in path:
        raise ValueError(unreadable(path, "no such file"))
    forms = _forms(path)
    h = _home_of(forms, hs)
    if h is not None:
        raise ValueError(in_home(path, h))
    real = forms[-1]
    if not user and not any(_under(real, r) for r in list(roots) +
                            list(temps)):
        raise ValueError(outside(path, repo, temps[0] if temps else None))
    return real


def load(conn, project, paths_, hint=None, environ=None):
    """``[(path, bytes)]`` for the ``--image`` paths, each checked by
    :func:`check_path` and :func:`pmtool.images.check`; the first refusal
    raises (ValueError, or :class:`pmtool.images.Refused`)."""
    paths_ = list(paths_ or ())
    if len(paths_) > images.MAX_COUNT:
        raise ValueError(too_many(len(paths_)))
    if not paths_:
        return []
    user = is_user(environ)
    hs = homes(environ)
    repo, roots = (None, []) if user else agent_roots(conn, project, hint)
    temps = [] if user else temp_roots(environ)
    out = []
    for p in paths_:
        real = check_path(p, user, hs, roots, temps, repo)
        data = read_checked(p, real)
        images.check(data, p)
        out.append((p, data))
    return out


# ---------------------------------------------------------------- asking

def _tag_event(conn, event_id, ids):
    """Add ``images: [id]`` to the question's event, already written."""
    import json
    conn.execute("UPDATE events SET data = json_set(data, '$.images',"
                 " json(?)) WHERE id = ?", (json.dumps(ids), event_id))


def message_event(conn, project, kind, message_id):
    """The id of the ``squad_message`` or ``request_message`` event that
    logged message ``message_id``."""
    row = conn.execute(
        "SELECT id FROM events WHERE project = ? AND kind = ? AND"
        " json_extract(data, '$.message') = ? ORDER BY id DESC LIMIT 1",
        (project, kind, message_id)).fetchone()
    return row[0] if row else None


def ask_with(conn, project, paths_, author, owner, ask, tie, hint=None,
             environ=None):
    """Ask a question with images: check and read every path
    (:func:`load`), write the files, then in one transaction run
    ``ask()`` and insert a row per image tied to it (``tie(out)`` gives
    ``task_id``, ``event_id``, ``squad_message_id`` or
    ``request_message_id`` and ``event``, the event to tag). Any refusal
    or failure and nothing is asked, no row stays and the files are
    removed. Returns ``(ask()'s result, [agent shape])``."""
    loaded = load(conn, project, paths_, hint, environ)
    if not loaded:
        return ask(), []
    if conn.in_transaction:
        raise RuntimeError("question_images.ask_with runs outside a "
                           "transaction")
    infos = []
    try:
        for name, data in loaded:
            infos.append(images.write_file(data, name, conn=conn))
        with db.write_tx(conn):
            out = ask()
            ties = dict(tie(out))
            ev = ties.pop("event", None)
            rows = [images.add_attached(conn, project, info, author, owner,
                                        position=i, **ties)
                    for i, info in enumerate(infos)]
            if ev is not None:
                _tag_event(conn, ev, [r["id"] for r in rows])
    except BaseException:
        for info in infos:  # the transaction is over: rolled back
            try:
                images.discard(info)
            except OSError:
                pass  # the sweep removes it
        raise
    return out, [images.agent_shape(r) for r in rows]


def with_words(n):
    """`` with 2 images`` for the command's sentence ("" for none)."""
    if not n:
        return ""
    return " with %d image%s" % (n, "" if n == 1 else "s")


# ---------------------------------------------------------------- Needs you

def _by(conn, column, ids, owner):
    if not ids:
        return {}
    out = {}
    for r in conn.execute(
            "SELECT * FROM images WHERE %s IN (%s) AND state = 'attached'"
            " AND owner = ? ORDER BY position, id"
            % (column, ",".join("?" * len(ids))), list(ids) + [owner]):
        out.setdefault(r[column], []).append(dict(r))
    return out


def _request_questions(conn, rids):
    """``{request id: id of its latest questions message}``."""
    if not rids:
        return {}
    return {r[0]: r[1] for r in conn.execute(
        "SELECT request_id, MAX(id) FROM request_messages WHERE"
        " request_id IN (%s) AND author = 'assistant' AND"
        " json_valid(body) AND json_extract(body, '$.kind') = 'questions'"
        " GROUP BY request_id" % ",".join("?" * len(rids)), list(rids))}


def decorate(conn, items):
    """Give each Needs-you item ``images``: the question's, in the board's
    shape (:func:`pmtool.images.board_shape`), ``[]`` for none (pm's own
    questions never have any); a read-only ``setup`` item keeps its shape
    (no ``images``: nothing attaches to it). Four statements at most."""
    asks = [i["ask_id"] for i in items
            if i.get("kind") == "ask" and i.get("ask_id") is not None]
    msgs = [i["message"] for i in items
            if i.get("kind") == "squad" and i.get("message") is not None]
    reqs = _request_questions(conn, [i["request"] for i in items
                                     if i.get("kind") == "request" and
                                     i.get("request") is not None])
    try:
        by_ask = _by(conn, "event_id", asks, "task_ask")
        by_msg = _by(conn, "squad_message_id", msgs, "squad_question")
        by_req = _by(conn, "request_message_id", list(reqs.values()),
                     "request_question")
    except Exception:  # noqa: BLE001 - a database before the images table
        by_ask = by_msg = by_req = {}
    for i in items:
        if i.get("read_only"):
            continue  # setup: not a question, nothing attaches to it
        rows = []
        if i.get("kind") == "ask":
            rows = by_ask.get(i.get("ask_id"), [])
        elif i.get("kind") == "squad":
            rows = by_msg.get(i.get("message"), [])
        elif i.get("kind") == "request":
            rows = by_req.get(reqs.get(i.get("request")), [])
        i["images"] = [images.board_shape(r) for r in rows
                       if r["project"] == i.get("project")]
    return items
