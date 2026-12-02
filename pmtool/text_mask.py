"""Mask secrets in the text agents write to the task store (task titles,
details and notes, comments, sprint updates, triage items, requests and
their messages, the roadmap (vision, dialogue, goals), run notes and verdicts, sprint and squad goals, milestone
names and goals, knowledge base entries and attempts, project settings) before it is stored, and in every
event's data.

Why at write time: a secret an agent pasted (it read a ``.env`` or a key
file while working) never reaches the DB, the events, the board, the Inbox
or ``pm`` output, and no reader has to remember to mask. What was masked
can't be recovered, which is the point.

Who is masked (the ``writer`` argument of every function in
:data:`WRITERS`):

* :data:`AGENT` (the default, also for ``None``): always masked. The
  request assistant, workers, squads, QA and the PM write this way, as
  does any caller that doesn't say otherwise.
* :data:`USER`: text the user typed on the board (or ``pm`` run by hand in
  a terminal, see :func:`cli_writer`) is stored as typed: masking it
  silently would be surprising. The board warns before saving instead
  (``POST /api/secret-check``, ``secret-warning.js``) and the CLI prints a
  warning (:func:`warning`). Event data is masked for both: events are
  history, copied to the Activity feed and kept.

Which patterns (:func:`findings`) are tuned for task text, where false
positives cost more than in transcripts: private-key blocks and key
material with no BEGIN line, provider keys (``sk-``, ``ghp_``,
``github_pat_``, AWS key ids, Slack, Google), JWTs, the credentials of
``Authorization``/``x-api-key``-style headers and ``Bearer`` (16+
characters with a digit, not a date; for a header not code or a path),
runs of 16+ characters of the models'
stored keys, and the shared rules of :mod:`pmtool.mask_rules` (more
provider keys, AWS secret keys, URL passwords and ``?token=`` values,
``password=``-style assignments whose value looks random, two lone
private-key lines; also seen through invisible characters and escapes).
Not the transcripts' generic ``KEY=VALUE``/JSON/YAML rules: a task that
documents ``PM_DB=/tmp/x`` or ``CHECK_JOBS=4`` keeps it. Git SHAs, UUIDs,
dates and file hashes are not matched on their own, nor after a name
that describes a secret (``secret_id: <uuid>``); only after a name that
holds one (``token: <40 hex>``).

Identifiers (slugs, labels, names, branches, globs, model fields) are
not masked but refused (:func:`check_identifier`; an AWS key id is
found in them joined to other characters too); every DB column is
classified in :mod:`pmtool.secret_columns`.

``pm doctor secrets [--fix]`` (:mod:`pmtool.doctor_cli`) finds what was
stored before this. Standard library only.
"""

import json
import os
import sys

from pmtool import lazy_re as re  # re.compile compiles on first use
from pmtool import mask_rules
from pmtool import transcript_mask as tm

MASK = tm.MASK
AGENT = "agent"
USER = "user"
KEY_RUN = 16  # characters of a stored model key that count as the key

# Every public function of these modules that writes rows or events, and
# how it masks (tests/test_text_mask.py fails when a new writer is added
# without an entry). "events" means only event data, which db._log masks.
WRITERS = {
    "pmtool.db.add_task": "title, detail (writer)",
    "pmtool.db.update_task": "title, detail, notes (writer)",
    "pmtool.db.add_sprint": "goal (writer)",
    "pmtool.db.upsert_project": "goal, conventions, test_cmd (writer)",
    "pmtool.db.log_event": "event data (always)",
    "pmtool.db.migrate": "no free text",
    "pmtool.db.rename_project": "no free text",
    "pmtool.db.delete_task": "no free text",
    "pmtool.db.start_sprint": "no free text",
    "pmtool.db.close_sprint": "no free text (the retro is made of slugs)",
    "pmtool.comments.add_comment": "body (writer)",
    "pmtool.comments.edit_comment": "body (writer)",
    "pmtool.comments.delete_comment": "no free text",
    "pmtool.sprint_updates.add_sprint_update": "body (writer)",
    "pmtool.sprint_updates.delete_sprint_update": "no free text",
    "pmtool.triage.add_item": "title, detail (writer)",
    "pmtool.triage.accept": "title, detail (writer, via db.add_task)",
    "pmtool.triage.decline": "reason (writer)",
    "pmtool.triage.duplicate": "comment (writer, via add_comment)",
    "pmtool.triage.snooze": "no free text (a parsed time)",
    "pmtool.triage.reopen": "no free text",
    "pmtool.triage.forget": "no free text",
    "pmtool.requests_store.add_request": "body (writer)",
    "pmtool.requests_store.update_request": "reply (writer); extra event "
                                            "data (always, by db._log)",
    "pmtool.requests_store.add_message": "body (writer; JSON bodies by "
                                         "value)",
    "pmtool.requests_store.delete_request": "no free text",
    "pmtool.request_waiting.note_pm_check": "no free text (a timestamp in "
                                            "a prefs row)",
    "pmtool.pm_presence.wait_started": "no free text (pids, a session id "
                                       "and times in a prefs row)",
    "pmtool.pm_presence.wait_ended": "no free text (via hosts.touch)",
    "pmtool.runs.start_run": "note (always: agents only)",
    "pmtool.runs.finish_run": "verdict (always: agents only)",
    "pmtool.sprint_delete.delete_sprint": "no free text (the event repeats "
                                          "the goal as stored, masked)",
    "pmtool.squads.add_squad": "goal (writer)",
    "pmtool.squads.update_squad": "goal (writer)",
    "pmtool.squads.remove_squad": "no free text",
    "pmtool.squads.assign": "no free text",
    "pmtool.kb.add_entry": "title, summary, body (writer); slug, tags, "
                           "task links refused (identifiers)",
    "pmtool.kb.edit_entry": "title, summary, body (writer); tags refused "
                            "(identifiers)",
    "pmtool.kb.add_attempt": "change, rationale, predicted, observed "
                             "(writer); files refused (identifiers)",
    "pmtool.kb.record_outcome": "observed (writer)",
    "pmtool.kb.link_task": "no free text (a task slug)",
    "pmtool.kb.unlink_task": "no free text (a task slug)",
    "pmtool.kb.remove_entry": "no free text (the user only)",
    "pmtool.kb.restore_entry": "no free text (the user only)",
    "pmtool.kb.purge_entry": "no free text (the user only)",
    "pmtool.kb_import.apply": "title, summary, body, change, rationale, "
                              "predicted, observed always masked (written "
                              "as an agent's through kb.add_entry, "
                              "add_attempt, record_outcome); slugs, tags, "
                              "keys, files, task claims and the model "
                              "refused (identifiers)",
    "pmtool.kb_setup.ensure": "the setup page's body always masked (pm "
                              "writes it as an agent's through "
                              "kb.add_entry and kb.edit_entry, from the "
                              "project's stored settings)",
    "pmtool.kb_setup.after_project_write": "as kb_setup.ensure",
    "pmtool.kb_setup.record_version": "as kb_setup.ensure",
    "pmtool.kb_setup.notice": "as kb_setup.ensure",
    "pmtool.kb_brief.log_brief": "event data only (slugs and counts; "
                                 "masked by db._log)",
    "pmtool.kb_brief.log_read": "event data only (a slug and provenance; "
                                "masked by db._log)",
    "pmtool.hosts.touch": "no free text (a checked session id, a pid, "
                          "timestamps)",
    "pmtool.hosts.claim": "no free text (session id refused unless "
                          "shaped like one: check_session_id; event data "
                          "masked by db._log)",
    "pmtool.hosts.release": "no free text (event data masked by db._log)",
    "pmtool.hosts.log_forced": "event data only (masked by db._log)",
    "pmtool.hosts.set_settings": "no free text (an enum and numbers, "
                                 "through prefs.set_pref)",
    "pmtool.milestones.add_milestone": "name, goal (writer)",
    "pmtool.milestones.update_milestone": "name, goal (writer)",
    "pmtool.milestones.close_milestone": "no free text",
    "pmtool.milestones.reopen_milestone": "no free text",
    "pmtool.milestones.remove_milestone": "no free text",
    "pmtool.milestones.move_milestone": "no free text (positions)",
    "pmtool.milestones.set_sprint_milestone": "no free text",
    # Identifiers: a secret is refused (check_identifier), for every
    # writer; see pmtool/secret_columns.py for every column.
    "pmtool.views.add_view": "name, definition refused (identifiers)",
    "pmtool.views.update_view": "name, definition refused (identifiers)",
    "pmtool.views.delete_view": "no free text",
    "pmtool.views.add_favourite": "no free text (a slug or view id)",
    "pmtool.views.remove_favourite": "no free text",
    "pmtool.prefs.set_pref": "key refused (identifier); value always "
                             "masked",
    "pmtool.prefs.unset_pref": "no free text",
    "pmtool.models.add_model": "name, model id, base URL, key variable, "
                               "runner, options refused (identifiers)",
    "pmtool.models.update_model": "the same fields refused (identifiers)",
    "pmtool.models.set_key_state": "no free text (a 4-character hint)",
    "pmtool.models.delete_model": "no free text",
    "pmtool.roadmap.set_vision": "vision (writer; the owner's and the "
                                 "PM's always)",
    "pmtool.roadmap.say": "body (writer; the owner's always)",
    "pmtool.roadmap.ask": "questions (always: the owner run's, JSON by "
                          "value)",
    "pmtool.roadmap.answer": "answers (writer, JSON by value)",
    "pmtool.roadmap.add_item": "title, goal, rationale (writer; the "
                               "owner's always)",
    "pmtool.roadmap.update_item": "title, goal, rationale (writer; the "
                                  "owner's always)",
    "pmtool.roadmap.move_item": "no free text (positions)",
    "pmtool.roadmap.remove_item": "no free text",
    "pmtool.roadmap.restore_item": "no free text",
    "pmtool.roadmap.approve": "no free text",
    "pmtool.roadmap.unapprove": "no free text",
    "pmtool.roadmap.mark_planned": "no free text (a sprint that exists)",
    "pmtool.roadmap.unplan_sprint": "no free text (a sprint being deleted)",
    "pmtool.squad_messages.say": "body (writer; the PM's and a lead's "
                                 "always)",
    "pmtool.squad_messages.ask": "questions (always: the lead's, JSON by "
                                 "value)",
    "pmtool.squad_messages.answer": "answers (writer, JSON by value)",
    "pmtool.squad_messages.mark_read": "no free text (a message id)",
    "pmtool.insights_store.start_run": "no free text (identifiers, "
                                         "refused; counts)",
    "pmtool.insights_store.update_run": "no free text (identifiers, "
                                          "refused; numbers)",
    "pmtool.insights_store.set_activity": "activity (always: the "
                                            "analyst's)",
    "pmtool.insights_store.finish_run": "no free text",
    "pmtool.insights_store.fail_run": "reason (always)",
    "pmtool.insights_store.add_insight": "headline, facts, why, change, "
                                           "trend, actions, receipts "
                                           "(always: the analyst's; JSON "
                                           "by value)",
    "pmtool.insights_store.refuse_insight": "events only (the check's "
                                              "reasons)",
    "pmtool.insights_store.add_reaction": "text (writer; an agent's "
                                            "always)",
    "pmtool.insights_reactions.act": "the task's title and detail, the "
                                     "page's or goal's text (writer; the "
                                     "PM's always)",
    "pmtool.insights_reactions.react": "reason, also in the "
                                       "analyst-corrections page (writer; "
                                       "an agent's always)",
    "pmtool.insights_ask.add_question": "text (writer: the user's question "
                                        "as typed)",
    "pmtool.insights_ask.set_session": "no free text (a session id, "
                                       "refused when secret-like)",
    "pmtool.insights_ask.record": "no free text (numbers)",
    "pmtool.insights_ask.fail_question": "reason, problems (always)",
    "pmtool.insights_ask.refuse_answer": "events only (the check's "
                                         "reasons); fail_question",
    "pmtool.insights_ask.store_answer": "answer, receipts (always: the "
                                        "analyst's; JSON by value)",
    "pmtool.insights_reactions.record_task": "no free text (writer: the "
                                             "acted reaction has none)",
    "pmtool.routing.add_rule": "no free text (labels, priorities, sizes, "
                               "squads and a model name: identifiers, "
                               "refused)",
    "pmtool.routing.update_rule": "the same fields refused (identifiers)",
    "pmtool.routing.remove_rule": "no free text",
    "pmtool.routing.move_rule": "no free text (positions)",
    "pmtool.images.add_draft": "no free text",
    "pmtool.images.add_attached": "no free text",
    "pmtool.images.attach_drafts": "no free text",
    "pmtool.images.to_drafts": "no free text",
    "pmtool.images.remove_draft": "no free text",
    "pmtool.images.sweep": "no free text",
    "pmtool.images.prune": "no free text",
}
MODULES = sorted({k.rsplit(".", 1)[0] for k in WRITERS})


def check_writer(writer):
    """``writer`` as :data:`AGENT` or :data:`USER` (None: AGENT)."""
    if writer is None:
        return AGENT
    if writer not in (AGENT, USER):
        raise ValueError("writer must be %r or %r, got %r"
                         % (AGENT, USER, writer))
    return writer


# ---------------------------------------------------------------- finding

_HEADER = re.compile(
    r"(?i)\b(?:authorization|proxy-authorization|x-api-key|api-key|"
    r"x-auth-token|x-goog-api-key)\"?\s*[:=]\s*\"?"
    r"(?:(?:bearer|basic|token|digest)\s+)?([^\s\"',;]+)")
_BEARER = re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._~+/=\-]{16,})")
_DIGIT = re.compile(r"[0-9]")
_ALPHA = re.compile(r"[A-Za-z]")
_TOKEN_RES = [(k, re.compile(p, re.S)) for k, p in tm.TOKEN_KINDS]


def _credential(v):
    """Does ``v`` (a header's or ``Bearer``'s value, read as the second
    look reads it) look like a credential: 16+ characters with letters
    and digits, not a placeholder or a date?"""
    w = mask_rules.normalised_text(v).strip("`")
    return (len(w) >= 16 and _DIGIT.search(w) is not None
            and _ALPHA.search(w) is not None and not tm._safe(w)
            and not mask_rules.is_time(w))


def _header_credential(v):
    """A header's value is a credential (:func:`_credential`) unless it
    is code or a path (``api_key = secrets.token_hex(16)``,
    ``API-KEY: projects/1/secrets/db/versions/latest``)."""
    w = mask_rules.normalised_text(v).strip("`")
    return _credential(v) and "(" not in w and not mask_rules.is_path(w)


def findings(text, keys=()):
    """``[(start, end, kind)]`` of the secrets in ``text``, sorted (may
    overlap). ``keys``: the models' stored keys (:func:`model_keys`)."""
    if not text or not isinstance(text, str):
        return []
    keys = [k for k in keys if k and len(k) >= KEY_RUN]
    found = mask_rules.through(text, lambda t: _findings(t, keys))
    if found and "\n" in text:
        found += mask_rules.continued(text, found)
    return sorted(found)


def _findings(text, keys):
    out = []
    for kind, rx in _TOKEN_RES:
        out += [m.span() + (kind,) for m in rx.finditer(text)]
    out += [m.span() + ("private key",) for m in tm.KEY_BLOCK.finditer(text)
            if tm.key_block(m)]
    out += [m.span(1) + ("authorization header",)
            for m in _HEADER.finditer(text)
            if _header_credential(m.group(1))]
    out += [m.span(1) + ("bearer token",) for m in _BEARER.finditer(text)
            if _credential(m.group(1))]
    out += mask_rules.extra(text)
    if keys:
        out += [s + ("stored model key",)
                for s in tm._key_spans(text, keys, KEY_RUN)]
    return mask_rules.with_standing(text, out)


def kinds(text, keys=()):
    """The kinds of secret in ``text`` (sorted, no repeats)."""
    return sorted({f[2] for f in findings(text, keys)})


def mask_text(text, keys=()):
    """``text`` with its secrets (:func:`findings`) replaced by
    ``[masked]``; the same object when there are none."""
    found = findings(text, keys)
    if not found:
        return text
    merged = []
    for s, e, _ in found:
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return str(tm.apply(text, [tuple(x) for x in merged]))


def mask_value(value, keys=()):
    """``value`` (a str, or a dict/list/tuple of them, nested) with every
    string masked, dict keys included (an event can carry a dict whose
    keys were written by an agent); a masked key that clashes with
    another gets a number (``[masked]2``)."""
    if isinstance(value, str):
        return mask_text(value, keys)
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if isinstance(k, str):
                m = mask_text(k, keys)
                if m != k:
                    base, n = m, 2
                    while m in out or m in value:
                        m, n = "%s%d" % (base, n), n + 1
                k = m
            out[k] = mask_value(v, keys)
        return out
    if isinstance(value, (list, tuple)):
        return [mask_value(v, keys) for v in value]
    return value


def model_keys(conn):
    """The models' keys that can be read without a prompt (see
    :func:`pmtool.transcript_mask.model_keys`); () if that fails."""
    if conn is None:
        return ()
    try:
        return tm.model_keys(conn)
    except Exception:  # noqa: BLE001 - masking must not fail a write
        return ()


# ------------------------------------------------------------ identifiers

IDENT_REFUSAL = ("this %s looks like it contains a secret (%s), so it was "
                 "not saved: choose one without it")


class SecretLike(ValueError):
    """An identifier that looks like it holds a secret (refused)."""


# An AWS key id inside an identifier, whatever is next to it (team_akia...,
# xakia..., akia...2: a slug joins words with '_' or nothing). Without a
# word boundary to go by, the 16 characters after the prefix must hold a
# digit, so a word such as ASIAPACIFICROLLOUT is not one.
_AWS_ID_JOINED = re.compile(r"(?:AKIA|ASIA)(?=[0-9A-Z]{0,15}[0-9])"
                            r"[0-9A-Z]{16}")


def identifier_kinds(value):
    """The kinds of secret in an identifier (a slug, label, name, branch,
    glob...): :func:`kinds`, plus an AWS key id that was lowercased (a slug
    or label is lowercase; uppercasing gives the id back) or joined to
    other characters (:data:`_AWS_ID_JOINED`)."""
    if not isinstance(value, str) or not value:
        return []
    found = set(kinds(value))
    up = value.upper()
    if up != value:
        found |= {k for k in kinds(up) if k == "AWS key id"}
    if "AWS key id" not in found and _AWS_ID_JOINED.search(
            mask_rules.normalised_text(up)):
        found.add("AWS key id")
    return sorted(found)


def check_identifier(what, value):
    """``value`` if it holds no secret, else :class:`SecretLike` (for
    every writer: an identifier is not silently changed). ``value`` may be
    a str, or a dict/list of them (keys checked too). The message never
    shows the value."""
    found = set()
    for s in _all_strings(value):
        found.update(identifier_kinds(s))
    if found:
        raise SecretLike(IDENT_REFUSAL % (what, ", ".join(sorted(found))))
    return value


_SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-]{0,127}")


def check_session_id(what, value):
    """``value`` (stripped; None when empty) if it is shaped like a session
    id (a Claude session UUID, or any short id of letters, digits, ``-``,
    ``_`` and ``.``) and holds no secret, else ValueError
    (:class:`SecretLike` for a secret). It is used in file names (squad
    logs), so nothing else fits. The message never shows the value."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str) or \
            not _SESSION_ID.fullmatch(value.strip()):
        raise ValueError("%s must be a session id: letters, digits, '-', "
                         "'_' and '.', at most 128 characters" % what)
    return check_identifier(what, value.strip())


def _all_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _all_strings(k)
            yield from _all_strings(v)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for v in value:
            yield from _all_strings(v)


# ---------------------------------------------------------------- writing

def prepare(conn, writer, value):
    """``value`` as it is stored for ``writer``: masked for an agent, as
    given for the user. Strings, None and nested dicts/lists."""
    if check_writer(writer) == USER or value is None:
        return value
    return mask_value(value, model_keys(conn))


def prepare_fields(conn, writer, fields, names):
    """``fields`` (a dict, changed in place and returned) with the ones in
    ``names`` prepared for ``writer``."""
    if check_writer(writer) == USER:
        return fields
    keys = None
    for k in names:
        v = fields.get(k)
        if isinstance(v, str) and v:
            if keys is None:
                keys = model_keys(conn)
            fields[k] = mask_text(v, keys)
    return fields


def prepare_json(conn, writer, body):
    """A message body for ``writer``: a JSON object or list is masked
    value by value and dumped again (so it stays valid JSON); other text
    is masked as text."""
    if check_writer(writer) == USER or not body:
        return body
    keys = model_keys(conn)
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if isinstance(data, (dict, list)):
        masked = mask_value(data, keys)
        return body if masked == data else json.dumps(masked,
                                                      ensure_ascii=False)
    return mask_text(body, keys)


def event_data(conn, data):
    """An event's data as stored: every string masked (whoever wrote it)."""
    if not data:
        return data
    return mask_value(data, model_keys(conn))


# ---------------------------------------------------------------- the CLI

AGENT_AUTHORS = ("pm", "worker", "assistant", "qa")


def agent_env():
    """Is an agent running this process (one of
    :data:`pmtool.plugin_trust.AGENT_ENVS` set: ``PM_AGENT``,
    ``CLAUDECODE``, ``ANTIGRAVITY_AGENT`` or ``CODEX_THREAD_ID``)?"""
    from pmtool.plugin_trust import AGENT_ENVS
    return any(os.environ.get(name) for name in AGENT_ENVS)


def cli_writer(author=None, stdin=None):
    """Who is writing through ``pm``: :data:`USER` only for a person at a
    terminal (stdin is a TTY, no agent marker: :func:`agent_env`)
    writing as themselves (no author, or ``you``);
    :data:`AGENT` otherwise (an agent's tool calls have no TTY)."""
    if author in AGENT_AUTHORS or agent_env():
        return AGENT
    stdin = sys.stdin if stdin is None else stdin
    try:
        tty = bool(stdin) and stdin.isatty()
    except (AttributeError, ValueError):
        tty = False
    return USER if tty else AGENT


WARNING = ("This looks like it contains a secret (%s). It is saved as you "
           "typed it; remove it unless you mean to keep it here.")


def warning(*texts):
    """The warning for user text that looks like it holds a secret, or
    None."""
    found = sorted({k for t in texts if isinstance(t, str) for k in kinds(t)})
    if not found:
        return None
    return WARNING % ", ".join(found)


def cli_warn(writer, *texts):
    """Print :func:`warning` to stderr for user text (agent text was
    masked, nothing to warn about)."""
    if check_writer(writer) != USER:
        return
    msg = warning(*texts)
    if msg:
        print("warning: " + msg, file=sys.stderr)
