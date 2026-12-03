"""Codex session transcripts ("rollout" files): where they are, how to read
their lines (task codex-transcripts-and-host-on-events; docs/hosts.md,
"Transcripts").

Where: Codex keeps one JSONL file per thread under ``$CODEX_HOME/sessions``
(``~/.codex/sessions`` by default), in dated folders, named
``rollout-<time>-<thread id>.jsonl``. :func:`sessions_dir` is that folder
(:func:`pmtool.transcripts.allowed_roots` lists it) and :func:`find` the
file of one thread id (``pm run attach SLUG --codex-thread ID``).

The shape: each line is ``{"timestamp", "type", "payload"}`` with ``type``
one of ``session_meta``, ``response_item``, ``event_msg``,
``turn_context``, ``compacted`` or ``token_usage_record``.
``response_item`` payloads are the
model's items: ``message`` (``role``, ``content`` blocks of
``input_text``/``output_text``), ``reasoning`` (``summary`` blocks),
``function_call`` (``name``, ``arguments`` as a JSON string, ``call_id``),
``function_call_output`` (``call_id``, ``output``), ``custom_tool_call`` /
``custom_tool_call_output`` and ``local_shell_call``. ``event_msg`` lines
mostly repeat those for the UI, so only their ``error`` is shown, and
their ``token_count`` (the thread's running token total) and
``task_complete`` give one item with the counts (:func:`usage_item`,
:mod:`pmtool.run_usage`); ``turn_context`` names the turn's ``model``.

The line shapes follow Codex's open source rollout format; the token
lines were checked against the shape (not the content) of a real Codex
trial's files, and everything is tested with fixture files only. A line of another shape is shown as plain output (as for any
unknown JSON), never dropped, so a format change degrades to raw lines.
Whether a Codex sub-agent's thread id (what Codex's spawn tool returns as
its agent id) names its rollout file is also unconfirmed: if
``--codex-thread`` finds no file, the worker can attach its own with
``--codex-thread "$CODEX_THREAD_ID"``. Standard library only.
"""

import glob
import json
import os

from pmtool import run_usage

ENV_HOME = "CODEX_HOME"
TYPES = frozenset(("session_meta", "response_item", "event_msg",
                   "turn_context", "compacted", "token_usage_record"))
# User messages Codex writes for the model, not typed by anyone.
_CONTEXT_TAGS = ("<environment_context>", "<user_instructions>",
                 "<permissions instructions>", "# AGENTS.md instructions")


def sessions_dir(environ=None):
    """``$CODEX_HOME/sessions``, else ``~/.codex/sessions`` (not resolved,
    may not exist)."""
    env = os.environ if environ is None else environ
    base = (env.get(ENV_HOME) or "").strip()
    if not base:
        home = env.get("HOME") or os.path.expanduser("~")
        base = os.path.join(home, ".codex")
    return os.path.join(os.path.expanduser(base), "sessions")


def find(thread_id, environ=None):
    """The rollout file of Codex thread ``thread_id`` (the newest when
    several match), or ValueError saying where pm looked. The id must be
    shaped like a session id (no ``/``, no glob characters)."""
    from pmtool import text_mask
    tid = text_mask.check_session_id("Codex thread id", thread_id)
    if not tid:
        raise ValueError("no Codex thread id given")
    root = sessions_dir(environ)
    pats = [os.path.join(root, "*", "*", "*", "rollout-*-%s.jsonl" % tid),
            os.path.join(root, "rollout-*-%s.jsonl" % tid)]
    hits = []
    for p in pats:
        hits += [h for h in glob.glob(p) if os.path.isfile(h)]
    if not hits:
        raise ValueError(
            "no Codex session file for thread %s under %s (expected "
            "YYYY/MM/DD/rollout-...-%s.jsonl). If this is a sub-agent's id, "
            "the sub-agent can attach its own: pm run attach SLUG "
            "--codex-thread \"$CODEX_THREAD_ID\"" % (tid, root, tid))
    return max(hits, key=lambda h: (os.path.getmtime(h), h))


def is_line(obj):
    """Is ``obj`` (a parsed line) a Codex rollout line?"""
    return isinstance(obj, dict) and obj.get("type") in TYPES and \
        isinstance(obj.get("payload"), dict)


def _text(content):
    if isinstance(content, str):
        return content
    parts = []
    for c in content or ():
        if isinstance(c, dict) and isinstance(c.get("text"), str):
            parts.append(c["text"])
        elif isinstance(c, dict) and c.get("type") == "input_image":
            parts.append("[image]")
    return "\n".join(p for p in parts if p)


def _args(raw):
    """A function call's ``arguments`` (a JSON string) as a dict when it
    is one; a command list becomes one string."""
    val = raw
    if isinstance(raw, str):
        try:
            val = json.loads(raw)
        except ValueError:
            return {"input": raw}
    if isinstance(val, dict):
        cmd = val.get("command")
        if isinstance(cmd, list) and all(isinstance(c, str) for c in cmd):
            val = dict(val, command=" ".join(cmd))
        return val
    return {"input": val}


def _output(raw):
    """A tool output: a string, or JSON holding ``output``/``content``."""
    val = raw
    if isinstance(raw, str):
        try:
            val = json.loads(raw)
        except ValueError:
            return raw
    if isinstance(val, dict):
        for k in ("output", "content"):
            if isinstance(val.get(k), (str, list)):
                return _text(val[k]) if isinstance(val[k], list) else val[k]
    if isinstance(val, str):
        return val
    return json.dumps(val, ensure_ascii=False) if val is not None else ""


def usage_item(norm, usage, ts):
    """A ``system`` item saying what the run used so far: its token counts
    (``usage``, kept on the item for :func:`pmtool.transcripts.get` to add
    the cost from the model registry) and, here, "cost not known"."""
    from pmtool import transcripts as tr
    it = norm._item("system", "result",
                    run_usage.describe(None, usage)["text"], tr.SYSTEM_CAP,
                    ts)
    it["usage"] = usage
    return it


def items(norm, obj):
    """The items of Codex rollout line ``obj`` for normaliser ``norm``
    (:class:`pmtool.transcripts.Normaliser`); maybe none."""
    from pmtool import transcripts as tr
    t, p, ts = obj["type"], obj["payload"], obj.get("timestamp")
    pt = p.get("type")
    if t == "session_meta":
        bits = ["Codex session started"]
        for key, word in (("model_provider", "provider"),
                          ("cli_version", "version")):
            if isinstance(p.get(key), str) and p[key]:
                bits.append("%s %s" % (word, p[key]))
        return [norm._item("system", "system", ", ".join(bits),
                           tr.SYSTEM_CAP, ts)]
    if t == "compacted":
        return [norm._item("system", "system", "Context compacted",
                           tr.SYSTEM_CAP, ts)]
    if t == "event_msg":
        if pt == "error" and isinstance(p.get("message"), str):
            return [norm._item("error", "system", p["message"], tr.TEXT_CAP,
                               ts)]
        if pt == "token_count":
            norm.codex_tokens = run_usage.thread_total(p) or \
                norm.codex_tokens
        if pt == "task_complete" and norm.codex_tokens:
            return [usage_item(norm, dict(norm.codex_tokens,
                                          model=norm.codex_model), ts)]
        return []
    if t == "turn_context":
        if isinstance(p.get("model"), str) and p["model"].strip():
            norm.codex_model = p["model"].strip()
        return []
    if t != "response_item":
        return []   # token_usage_record: the counts token_count totals
    if pt == "message":
        role = p.get("role")
        text = _text(p.get("content"))
        if not text.strip():
            return []
        if role in ("developer", "system") or (
                role == "user" and text.lstrip().startswith(_CONTEXT_TAGS)):
            return [norm._item("system", "user", text, tr.SYSTEM_CAP, ts)]
        return [norm._item("text", "assistant" if role == "assistant"
                           else "user", text, tr.TEXT_CAP, ts)]
    if pt == "reasoning":
        text = _text(p.get("summary"))
        return [norm._item("text", "thinking", text, tr.TEXT_CAP, ts)] \
            if text.strip() else []
    if pt in ("function_call", "custom_tool_call", "local_shell_call"):
        if pt == "local_shell_call":
            act = p.get("action") if isinstance(p.get("action"), dict) else {}
            inp, name = _args({"command": act.get("command")}), "shell"
        else:
            inp = _args(p.get("arguments") if pt == "function_call"
                        else p.get("input"))
            name = p.get("name")
        return [norm._tool_use({"name": name or "tool",
                                "id": p.get("call_id"), "input": inp},
                               ts, False, None)]
    if pt in ("function_call_output", "custom_tool_call_output"):
        ref = p.get("call_id") if isinstance(p.get("call_id"), str) else None
        name = norm.tools.get(ref) if ref else None
        return [norm._item("tool_result", "tool", _output(p.get("output")),
                           tr.RESULT_CAP, ts, ref=ref,
                           tool={"name": name, "summary": ""}
                           if name else None)]
    return []   # web_search_call, ghost snapshots, ...: nothing to read
