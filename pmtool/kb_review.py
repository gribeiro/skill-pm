"""Who may write to the knowledge base as a reviewer (``--author pm``,
``lead`` or ``qa``).

The review roles and the user are ``kb.CHECKED_BY``; whether an outcome
was observed or only claimed is ``kb.outcome_basis`` (QA's outcome is an
observation, the PM's or a lead's at review a claim unless it names
another task or follows someone else's outcome). ``you`` is
already the user's alone (an agent is refused it, ``kb.clean_provenance``).
This module makes the other three come from who the caller is, not from
the ``--author`` flag it typed: ``pm kb`` calls :func:`check` before any
write whose ``--author`` is one of :data:`REVIEWERS` (design:
``docs/kb/design.md`` section 7, "Who checked it").

Who the caller is comes from :func:`pmtool.hosts.detect` (read only; this
module writes nothing about hosts):

- ``user`` (no agent marker: the user at a terminal, or their script):
  any author.
- a host session (Claude Code, Codex, Antigravity): ``pm``, ``lead`` and
  ``qa`` when it holds the PM role of the project (``pm pm status``). With
  hosts off (:func:`pmtool.hosts.active`: a test or temp database without
  ``PM_HOSTS=1``) no role is kept, so every host session counts as the PM,
  as for the PM-only commands (``pmtool/pm_gate.py``). A host's sub-agent
  (``PM_PARENT_SESSION``, or a host's marker such as Claude Code's
  ``AI_AGENT``: ``hosts.SUBAGENT_MARKERS``) runs what a worker may: none.
- a squad lead pm started (``PM_AGENT``, no worker task): ``lead``; the QA
  squad's lead also ``qa``.
- a ``pm worker`` run (``PM_WORKER_TASK``): none, except ``qa`` for the run
  of a QA task (label ``qa``, in the QA squad: ``pmtool/qa.py``). A worker
  never reviews its own work.
- the request assistant (``PM_REQUEST``): none.
- the roadmap's product owner run (``PM_ROADMAP``): none.
- the Insights analyst run (``PM_INSIGHTS``): none.

The board and ``pm kb import`` don't take ``--author``: the board writes as
you, an import's rows carry what its file claims and are labelled so.
These checks close the cheap cases; like the rest of the provenance they
are not a guarantee against a process that sets the PM's own variables.
Standard library only.
"""

import os

from pmtool import db, hosts

REVIEWERS = ("pm", "lead", "qa")
_NAMES = {"pm": "the PM", "lead": "a squad lead", "qa": "QA"}


def _qa_task(conn, project, slug):
    from pmtool import qa
    t = db.get_task(conn, project, slug) if slug else None
    if not t or qa.LABEL not in (t.get("labels") or []):
        return False
    return t.get("squad") == qa.settings(conn, project)["squad"]


def _qa_squad(conn, project, squad):
    from pmtool import qa
    return bool(squad) and squad == qa.settings(conn, project)["squad"]


def problem(conn, project, author, environ=None):
    """Why this process may not write as ``author``, or None when it may
    (or ``author`` isn't a reviewer's)."""
    if author not in REVIEWERS:
        return None
    actor = hosts.detect(environ)
    role = actor["role"]
    if role == "user":
        return None
    if role == "worker":
        env = os.environ if environ is None else environ
        if author == "qa" and _qa_task(conn, project,
                                       env.get("PM_WORKER_TASK")):
            return None
        return "this is a pm worker run, and a worker never reviews work"
    if role == "assistant":
        return "this is the request assistant, which reviews no work"
    if role == "owner":
        return "this is the product owner run, which reviews no work"
    if role == "analyst":
        return "this is the Insights analyst run, which reviews no work"
    if role == "lead":
        if author == "lead" or (author == "qa" and _qa_squad(
                conn, project, actor.get("squad"))):
            return None
        return "this is a squad lead, which records as --author lead"
    # A host session (Claude Code, Codex, Antigravity).
    actor = hosts.resolve(conn, project, actor)
    if actor["role"] == "subagent":
        return ("this is a sub-agent of %s (%s), which runs what a worker "
                "may" % (hosts.label(actor["parent"]["host"],
                                     actor["parent"]["session"]),
                         hosts.why_sub(actor["parent"])))
    if not hosts.active(environ):
        return None
    me = hosts.whoami(hosts.get_role(conn, project), actor)
    if me["is_pm"]:
        return None
    return ("this session doesn't hold the PM role of %s (`pm pm status` "
            "shows who does)" % project)


def check(conn, project, author, environ=None):
    """Raise ValueError (exit 2) unless this process may write as
    ``author`` (:func:`problem`)."""
    why = problem(conn, project, author, environ)
    if why:
        raise ValueError(
            "--author %s means %s recorded it, and %s. Leave out "
            "--author: what you record is your own claim until QA, the user "
            "or a later run observes it" % (author, _NAMES[author], why))
