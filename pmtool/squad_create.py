"""Creating a squad: the one function ``pm squad add`` and the board's
New squad dialog (``POST /api/squads/<project>``,
:mod:`pmtool.routes.squad_create`) both use, so both check the same
things in the same order and store the same rows.

Creating is all it does: no lead is launched, nothing is claimed. The
type is checked before the squad is added (a type pm may not use, one
that isn't built in and not accepted, is refused with the sentence that
names ``pm squad type accept``), then the squad is added
(:func:`pmtool.squads.add_squad`), then its type is stored
(:func:`pmtool.squad_type_use.set_type`).

A refusal is :class:`Refused`, a ``ValueError`` (so ``pm`` prints it as
before) that also names the field it is about (``name``, ``type``,
``scope``; None for anything else), for the board to show it next to
that field.
Standard library only."""

from pmtool import squads


class Refused(ValueError):
    """Why a squad wasn't created; ``field``: the input it is about."""

    def __init__(self, message, field):
        super().__init__(message)
        self.field = field


def taken(conn, project, name):
    """The squad already called ``name`` (an archived one too), or None."""
    return squads.get_squad(conn, project, name)


def create(conn, project, name, goal="", scope=(), type_name=None,
           writer=None, repo=None, max_workers=None, worker_model=None):
    """Add squad ``name`` with ``goal``, ``scope`` (path globs) and
    ``type_name`` (None: no type stored, so ``build``); the squad's row.
    ``repo``: the checkout whose ``.pm/templates/squads/`` counts (None
    for the board, which reads pm's built-ins and your pm home's types).
    :class:`Refused` naming the field when anything is refused."""
    from pmtool import squad_type_use
    if type_name is not None:  # refused before the squad is added
        try:
            squad_type_use.check_settable(type_name, repo, conn, project)
        except ValueError as e:
            raise Refused(str(e), "type") from None
    try:
        clean = squads._clean_name(name)
    except ValueError as e:
        raise Refused(str(e), "name") from None
    try:
        scope = squads._check_scope(list(scope) if isinstance(
            scope, tuple) else scope)
    except ValueError as e:
        raise Refused(str(e), "scope") from None
    kw = {"goal": goal or "", "scope": scope}
    if max_workers is not None:
        kw["max_workers"] = max_workers
    if worker_model is not None:
        kw["worker_model"] = worker_model
    if taken(conn, project, clean) is not None:
        raise Refused("squad %r already exists in project %r"
                      % (clean, project), "name")
    try:
        sq = squads.add_squad(conn, project, clean, writer=writer, **kw)
    except ValueError as e:  # the workers' cap or model, or a race
        raise Refused(str(e), "name" if "already exists" in str(e)
                      else None) from None
    if type_name is not None:
        squad_type_use.set_type(conn, project, sq["name"], type_name)
    return sq
