"""Agents a read starts on its way: what settling a run launched.

Reading a request, the roadmap, an Insights question or Needs you first
settles a run that ended (``assistant.reconcile``,
``roadmap_run.reconcile``, ``insights_ask_run.reconcile``), and settling
can start the agent again: the PM assistant reminded to record its outcome,
the roadmap's product owner resumed with your queued message or a reminder,
an Insights question asked again in a new session. Those places call
:func:`note`; :func:`pmtool.lan_rules.agent_action` collects the notes of
one request (:func:`collect`) and logs each one a network device caused as
a ``lan_action`` event, like the routes that start an agent on purpose.

Outside a collecting request (``pm`` commands, tests) :func:`note` does
nothing. Per thread: the board answers each request on its own thread.
Standard library only."""

import contextlib
import threading

_local = threading.local()


def note(action):
    """Settling started an agent: ``action``, a key of
    :data:`pmtool.lan_rules.ACTIONS`."""
    seen = getattr(_local, "seen", None)
    if seen is not None:
        seen.append(action)


@contextlib.contextmanager
def collect():
    """The actions noted inside the block, in order (a list that fills as
    they are noted)."""
    prev = getattr(_local, "seen", None)
    _local.seen = []
    try:
        yield _local.seen
    finally:
        _local.seen = prev
