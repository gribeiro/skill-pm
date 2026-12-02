"""Images on your answers to a squad lead's round of questions and to the
request assistant's questions (docs/spikes/needs-you-images.md, sections
2.3 and 10, task 5).

The images come two ways: ``ids``, the drafts the board made for the
Needs-you item (``squad:NAME`` or ``request:ID``, :func:`pmtool.images.
add_draft`), and ``files``, images the user attached at a terminal (``pm
squad answer --image PATH``, :func:`pmtool.image_delivery.store_user_files`).
:func:`attach` ties them to the answer's message in the caller's
transaction, as section 2.3 says:

* a squad round's answer: ``owner squad_answer``, ``squad_message_id`` =
  the answer message;
* a request's answer: ``owner request_answer``, ``request_message_id`` =
  the ``answers`` message.

A draft that isn't the item's (another key, another project, given twice,
gone) is refused with :data:`pmtool.images.NOT_A_DRAFT` and the whole
answer rolls back. These answers can't be taken back (no Undo), so the
images stay with the message; they go when the squad or the request is
deleted (``ON DELETE CASCADE``), their files with the orphan sweep.
Standard library only."""

from pmtool import images

SQUAD, REQUEST = "squad_answer", "request_answer"


NOT_IDS = "images must be a list of image ids"


def ids_of(value):
    """The ``images`` field of an answers route: a list of id strings
    (None for none), else ValueError(:data:`NOT_IDS`), the words of
    ``POST /api/needs/<p>/answer``."""
    if value is None:
        return None
    if not (isinstance(value, list) and all(isinstance(i, str)
                                            for i in value)):
        raise ValueError(NOT_IDS)
    return value or None


def check_count(ids, files):
    """:class:`pmtool.images.Refused` when the drafts and the files
    together are more than :data:`pmtool.images.MAX_COUNT`."""
    if len(list(ids or ())) + len(list(files or ())) > images.MAX_COUNT:
        raise images.Refused(images.TOO_MANY)


def attach(conn, project, key, ids, files, owner, squad_message_id=None,
           request_message_id=None, event=None):
    """Attach the drafts ``ids`` of Needs-you item ``key`` (in that order),
    then the stored ``files``, to the answer message, inside the caller's
    write transaction; ``event``: the id of the message's event, which
    gains ``images: [id]``. Returns the rows, in their order."""
    ids, files = list(ids or ()), list(files or ())
    if not ids and not files:
        return []
    check_count(ids, files)
    ties = {"squad_message_id": squad_message_id,
            "request_message_id": request_message_id}
    rows = images.attach_drafts(conn, project, key, ids, owner, **ties) \
        if ids else []
    for pos, f in enumerate(files, len(ids)):
        rows.append(images.add_attached(conn, project, f, "you", owner,
                                        position=pos, **ties))
    if event is not None:
        from pmtool import question_images
        question_images._tag_event(conn, event, [r["id"] for r in rows])
    return rows


def message_event(conn, project, kind, message_id):
    """The ``squad_message`` or ``request_message`` event that logged
    ``message_id`` (:func:`pmtool.question_images.message_event`)."""
    from pmtool import question_images
    return question_images.message_event(conn, project, kind, message_id)
