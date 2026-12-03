"""Agent transcripts of worker runs: where they are, how to read them.

A run records the path of its agent's transcript (``pm run start --transcript``
or ``pm run attach``, a ``run_transcript`` event, see :mod:`pmtool.runs`).
Four shapes of JSONL are read, line by line:

* Claude Code session transcripts (``~/.claude/projects/.../*.jsonl``, and
  the Agent tool's ``output_file``, a symlink to one): lines with ``type``
  ``user`` / ``assistant`` whose ``message.content`` holds ``text``,
  ``tool_use``, ``tool_result`` and ``thinking`` blocks, ``isSidechain``
  and ``timestamp``;
* ``claude -p --output-format stream-json`` logs (squad leads, ``pm worker
  launch``): the same messages plus ``system`` and ``result`` lines;
* Antigravity session transcripts
  (``~/.gemini/antigravity/brain/<id>/.system_generated/logs/transcript.jsonl``):
  lines with ``step_index`` and uppercase ``type`` (``USER_INPUT``,
  ``SYSTEM_MESSAGE``, ``PLANNER_RESPONSE`` with ``thinking``/``content``/
  ``tool_calls``, and ``GENERIC`` tool results);
* Codex session transcripts (``~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl``):
  ``{timestamp, type, payload}`` lines, read by :mod:`pmtool.transcript_codex`
  (built from Codex's published format), and ``codex exec --json`` logs'
  ``turn.completed`` lines: their token counts become an item whose cost
  :func:`get` adds from the model registry (:mod:`pmtool.run_usage`);
* the compacted copy written by :func:`archive_run` (a ``pm-transcript``
  header, then ``pm-item`` lines).

Each becomes items ``{i, ts, kind, role, text, tool, ref, size, truncated,
sub}`` with ``kind`` one of :data:`KINDS`. Any other line - plain text (the
``codex`` and ``command`` runners' logs, a banner before stream-json) or
JSON of no known shape - is ``output``, consecutive lines grouped into
blocks (:mod:`pmtool.transcript_plain`); Claude Code's bookkeeping lines
give nothing; lines that aren't text (or are over :data:`MAX_LINE`) are
skipped and counted. A partly written last line waits until it is complete.
When the run's exit record is found (:func:`transcript_plain.exit_file_for`)
it is the last item, ``kind`` ``exit`` (``error`` true unless it exited 0).
Every text is masked (:mod:`pmtool.transcript_mask`) and long ones are cut,
always in that order (:func:`transcript_mask.mask_cut`). An output block is
masked with what it inherits from the lines before it (it may start inside
a private key block another block began), which the index records by
offset (:class:`transcript_mask.LineState`), so every block, page, tail and
live read masks it the same.

Path safety: only the path recorded for a run (or its archive) is opened,
after resolving symlinks, and only when it lies inside one of
:func:`allowed_roots` and is a regular file. Reads go by byte offset with a
budget per call, so a large file is never read whole. Standard library only.
"""

import bisect
import collections
import json
import os
import re
import stat
import threading
import time

from pmtool import db, run_model, run_usage, runs, transcript_codex, \
    transcript_mask, transcript_plain

KINDS = ("text", "tool_call", "tool_result", "error", "system", "final",
         "output", "exit")
TEXT_CAP = 20000        # characters kept of a message
RESULT_CAP = 4000       # ... of a tool result or a tool call's input
SYSTEM_CAP = 2000
SUMMARY_CAP = 120
READ_BUDGET = 4 << 20   # bytes read per page
SCAN_BUDGET = 64 << 20  # bytes indexed per call
MAX_LINE = 8 << 20      # longer lines are skipped
ARCHIVE_CAP = 2 << 20   # bytes of a compacted copy
CHECK_EVERY = 100       # items between index checkpoints
MARK_BYTES = 1 << 20    # ... or bytes
PAGE = 500
PAGE_MAX = 2000
FINAL_TOOLS = ("SubagentHandback",)
# Line types that carry no conversation (Claude Code bookkeeping).
IGNORED = frozenset((
    "attachment", "api-request", "api-request-blob", "api-request-shape",
    "data-flow-records", "summary", "file-history-snapshot",
    "queue-operation", "progress", "stream_event", "custom-title",
    "tag", "last-prompt", "permission-mode", "rate_limit_event",
    "file-history-delta"))
BLOCK_AGE = 10.0        # seconds a live output block waits for more lines
HEADER = "pm-transcript"
ITEM = "pm-item"


# ---------------------------------------------------------------- paths

def _db_dir(conn=None):
    """The folder of ``conn``'s database (else of ``db.db_path()``)."""
    path = None
    if conn is not None:
        from pmtool import model_registry
        try:
            path = model_registry.db_file(conn)
        except Exception:  # noqa: BLE001 - e.g. a closed connection
            path = None
    return os.path.dirname(os.path.abspath(str(path or db.db_path())))


def allowed_roots(conn=None):
    """Folders a transcript may live in (resolved): the DB's folder, the
    squad logs' folder, Claude Code's ``~/.claude/projects``, Antigravity's
    ``~/.gemini/antigravity*/brain`` (plus ``$ANTIGRAVITY_APP_DATA_DIR/brain``),
    Codex's ``~/.codex/sessions`` (``$CODEX_HOME/sessions``) and the system temp folders, plus any in ``PM_TRANSCRIPT_ROOTS``
    (``os.pathsep``-separated)."""
    import tempfile  # here: it loads shutil (bz2, lzma, zstd)
    from pmtool import squad_runtime
    home = os.path.expanduser("~")
    cands = [_db_dir(conn), _db_dir(),
             squad_runtime.state_dir(),
             os.path.join(home, ".claude", "projects"),
             os.path.join(home, ".gemini", "antigravity", "brain"),
             os.path.join(home, ".gemini", "antigravity-cli", "brain"),
             os.path.join(home, ".gemini", "antigravity-ide", "brain"),
             transcript_codex.sessions_dir(),
             tempfile.gettempdir(), "/tmp", "/private/tmp", "/var/tmp"]
    agy_dir = os.environ.get("ANTIGRAVITY_APP_DATA_DIR") or ""
    if agy_dir.strip():
        cands.append(os.path.join(agy_dir, "brain"))
    extra = os.environ.get("PM_TRANSCRIPT_ROOTS") or ""
    cands += [p for p in extra.split(os.pathsep) if p.strip()]
    out = []
    for c in cands:
        r = os.path.realpath(os.path.expanduser(c))
        if os.path.isdir(r) and r not in out and r != os.path.sep:
            out.append(r)
    return out


def _inside(real, roots):
    return any(real == r or real.startswith(r.rstrip(os.sep) + os.sep)
               for r in roots)


def resolve(path, roots=None):
    """``path`` (``~`` expanded, symlinks resolved), or ValueError when it
    is outside :func:`allowed_roots`. The file need not exist yet."""
    if not isinstance(path, str) or not path.strip() or "\0" in path:
        raise ValueError("no transcript path given")
    real = os.path.realpath(os.path.abspath(os.path.expanduser(path)))
    roots = allowed_roots() if roots is None else roots
    if not _inside(real, roots):
        raise ValueError("transcript %s is outside the folders pm reads "
                         "transcripts from (%s)" % (path, ", ".join(roots)))
    return real


def open_checked(path, roots=None):
    """``(file, stat)`` for the recorded ``path``, opened read-only, or
    ``(None, reason)``. Refuses a path outside the roots (after resolving
    every symlink), a final symlink swapped in after resolving, and
    anything but a regular file."""
    try:
        real = resolve(path, roots)
    except ValueError:
        return None, "outside"
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | \
        getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(real, flags)
    except FileNotFoundError:
        return None, "gone"
    except OSError:
        return None, "unreadable"
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode):
        os.close(fd)
        return None, "not_file"
    return os.fdopen(fd, "rb"), st


# ---------------------------------------------------------------- items

def _mask_cut(text, cap, keys, inside=False, before=""):
    """Masked, then cut (see :func:`transcript_mask.mask_cut`)."""
    return transcript_mask.mask_cut(text, cap, keys, inside, before)


def _content_text(content):
    """The text of a message or tool result content (a string or blocks)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for c in content:
            if isinstance(c, str):
                parts.append(c)
            elif isinstance(c, dict):
                if c.get("type") == "text" or "text" in c:
                    parts.append(str(c.get("text") or ""))
                elif c.get("type") == "image":
                    parts.append("[image]")
        return "\n".join(p for p in parts if p)
    if content is None:
        return ""
    return str(content)


_HOME = os.path.expanduser("~")


def _short_path(s, cwd):
    if cwd and s.startswith(cwd.rstrip("/") + "/"):
        return s[len(cwd.rstrip("/")) + 1:]
    if _HOME and s.startswith(_HOME + "/"):
        return "~" + s[len(_HOME):]
    return s


SUMMARY_KEYS = ("command", "CommandLine", "file_path", "notebook_path",
                "path", "Path", "pattern", "url", "query", "Query",
                "description", "toolSummary", "skill", "prompt", "Prompt",
                "message", "Message", "subject", "focus")


def tool_summary(name, inp, cwd=None, keys=()):
    """A one-line summary of a tool call's input, masked before it is cut
    (a token cut first may no longer look like one)."""
    s = ""
    if isinstance(inp, dict):
        for k in SUMMARY_KEYS:
            v = inp.get(k)
            if isinstance(v, str) and v.strip():
                s = v
                break
        else:
            for v in inp.values():
                if isinstance(v, str) and v.strip():
                    s = v
                    break
    elif inp is not None:
        s = str(inp)
    s = s.strip().splitlines()[0] if s.strip() else ""
    s = transcript_mask.mask(s, keys)
    s = " ".join(_short_path(w, cwd) if w.startswith("/") else w
                 for w in s.split())
    return s if len(s) <= SUMMARY_CAP else s[:SUMMARY_CAP - 1] + "…"


_NOT_JSON = object()


class Normaliser:
    """Turns transcript lines into items. ``light`` skips masking and
    keeps no text (for counting). ``tools`` maps tool_use ids to names, so
    a result shows the tool it answers. ``breaks``: offsets where an output
    block ends (the index's time gaps); ``ts_at(offset)``: when pm first saw
    that byte, for output blocks (None: unknown). ``carry``: the file's
    :class:`transcript_mask.LineState` (what each plain line inherits);
    ``track``: record into it while feeding (the index does; a read of
    indexed lines only looks it up). Without one, the normaliser keeps and
    records its own, from ``start``."""

    def __init__(self, keys=(), light=False, tools=None, main_side=None,
                 breaks=(), ts_at=None, carry=None, track=None, start=0):
        self.keys = keys
        self.light = light
        self.tools = {} if tools is None else tools
        self.main_side = main_side  # isSidechain of the first message
        self.skipped = 0
        self.breaks = breaks
        self.ts_at = ts_at
        self.block = None   # the output block being gathered
        self.safe = None    # offset with no block pending (items before it)
        self.codex_tokens = None   # a Codex thread's running token total
        self.codex_model = None    # ... and the model of its last turn
        if carry is None:
            carry, track = transcript_mask.LineState(), True
        self.carry = carry
        self.track = carry.tracker(start) if track else None

    def feed(self, start, end, raw):
        """The items completed by the line ``raw`` (bytes, or None for one
        over MAX_LINE) at ``start``..``end``. Afterwards :attr:`safe` is the
        last offset where no output block was pending."""
        if raw is None:
            return self._gap(start, end, skip=True)
        s = raw.strip()
        if not s:
            return self._gap(start, end)
        obj = _NOT_JSON
        if s[:1] == b"{":
            try:
                obj = json.loads(s.decode("utf-8", "replace"))
            except ValueError:
                obj = _NOT_JSON
        if obj is not _NOT_JSON:
            items = self.line(obj)
            if items is not None:
                out = self.flush()
                if self.track:
                    self.track.other(start, end)
                self.safe = end
                return out + items
        text = transcript_plain.plain_line(raw)
        if text is None:
            return self._gap(start, end, skip=True)
        text = text.rstrip()
        if not text:
            return self._gap(start, end)
        out, b = [], self.block
        if b is not None and (
                len(b["lines"]) >= transcript_plain.BLOCK_LINES or
                b["chars"] + len(text) > transcript_plain.BLOCK_CHARS):
            out, b = self.flush(), None
        if b is None:
            b = self.block = {"start": start, "lines": [], "chars": 0}
            self.safe = start
        if self.track:
            self.track.line(start, end, text)
        b["lines"].append(text)
        b["chars"] += len(text) + 1
        if end in self.breaks:
            out += self.flush()
            self.safe = end
        return out

    def _gap(self, start, end, skip=False):
        out = self.flush()
        if self.track:
            self.track.other(start, end)
        if skip:
            self.skipped += 1
        self.safe = end
        return out

    def flush(self):
        """The pending output block as an item (a list of 0 or 1)."""
        b, self.block = self.block, None
        if not b:
            return []
        ts = self.ts_at(b["start"]) if self.ts_at else None
        # The block is one cut of a longer stream: masked with what its
        # first line inherits (inside a key block another block began, a
        # header name ending the line before it).
        inside, before = self.carry.at(b["start"])
        return [self._item("output", "output", "\n".join(b["lines"]),
                           RESULT_CAP, ts, inside=inside, before=before)]

    def _item(self, kind, role, text, cap, ts, inside=False, before="",
              **extra):
        text = text if isinstance(text, str) else _content_text(text)
        it = {"kind": kind, "role": role, "ts": ts if isinstance(ts, str)
              else None, "size": len(text), "truncated": False,
              "tool": None, "ref": None, "sub": False}
        it.update(extra)
        if self.light:
            it["text"] = ""
        else:
            it["text"], it["truncated"] = transcript_mask.mask_cut(
                text, cap, self.keys, inside, before)
            if it["tool"]:
                it["tool"] = {"name": it["tool"]["name"],
                              "summary": transcript_mask.mask(
                                  it["tool"]["summary"], self.keys)}
        return it

    def line(self, obj):
        """The items of one parsed line (maybe none); None when it has no
        known shape (it is shown as output)."""
        if not isinstance(obj, dict):
            return None
        t = obj.get("type")
        if t == ITEM:
            return self._archived(obj.get("item"))
        if t == HEADER:
            return []
        if t in ("user", "assistant"):
            return self._message(obj, t)
        if t == "system":
            return self._system(obj)
        if t == "result":
            return self._result(obj)
        if "step_index" in obj and isinstance(t, str) and t.isupper():
            return self._antigravity(obj, t)
        if transcript_codex.is_line(obj):
            return transcript_codex.items(self, obj)
        if t == "turn.completed":   # codex exec --json: a turn's tokens
            c = run_usage.counts(obj.get("usage"))
            if c:
                return [transcript_codex.usage_item(
                    self, dict(c, model=None), None)]
        if t in IGNORED or (isinstance(t, str) and (
                "sessionId" in obj or "session_id" in obj)):
            return []   # Claude Code's bookkeeping
        return None

    def _archived(self, it):
        if not isinstance(it, dict) or it.get("kind") not in KINDS:
            self.skipped += 1
            return []
        if it["kind"] == "exit":
            return [self.exit_item(str(it.get("text") or ""),
                                   bool(it.get("error")), it.get("ts"))]
        tool = it.get("tool") if isinstance(it.get("tool"), dict) else None
        out = self._item(it["kind"], str(it.get("role") or ""),
                         str(it.get("text") or ""), TEXT_CAP, it.get("ts"),
                         tool={"name": str(tool.get("name") or ""),
                               "summary": str(tool.get("summary") or "")}
                         if tool else None,
                         ref=it.get("ref") if isinstance(it.get("ref"), str)
                         else None, sub=bool(it.get("sub")))
        usage = run_usage.counts(it.get("usage"))
        if usage:
            model = it["usage"].get("model")
            out["usage"] = dict(usage, model=model if isinstance(model, str)
                                else None)
        out["size"] = it.get("size") if isinstance(it.get("size"), int) \
            else out["size"]
        out["truncated"] = bool(it.get("truncated")) or out["truncated"]
        return [out]

    def exit_item(self, text, failed, ts):
        """The last item: how the runner's process ended."""
        it = self._item("exit", "runner", text, SYSTEM_CAP, ts)
        it["error"] = bool(failed)
        return it

    def _sub(self, obj):
        if obj.get("parent_tool_use_id"):
            return True
        side = obj.get("isSidechain")
        if not isinstance(side, bool):
            return False
        if self.main_side is None:
            self.main_side = side
        return side != self.main_side

    def _message(self, obj, t):
        msg = obj.get("message")
        if not isinstance(msg, dict):
            return None
        ts, sub, cwd = obj.get("timestamp"), self._sub(obj), obj.get("cwd")
        content = msg.get("content")
        if t == "assistant" and (obj.get("isApiErrorMessage")
                                 or obj.get("error")):
            return [self._item("error", "assistant",
                               _content_text(content) or str(obj.get("error")),
                               TEXT_CAP, ts, sub=sub)]
        if t == "user" and obj.get("isMeta"):
            return [self._item("system", "user", _content_text(content),
                               SYSTEM_CAP, ts, sub=sub)]
        if isinstance(content, str):
            return [self._item("text", t, content, TEXT_CAP, ts, sub=sub)] \
                if content.strip() else []
        if not isinstance(content, list):
            return None
        out = []
        for b in content:
            if not isinstance(b, dict):
                continue
            bt = b.get("type")
            if bt == "text" and str(b.get("text") or "").strip():
                out.append(self._item("text", t, b["text"], TEXT_CAP, ts,
                                      sub=sub))
            elif bt == "thinking" and str(b.get("thinking") or "").strip():
                out.append(self._item("text", "thinking", b["thinking"],
                                      TEXT_CAP, ts, sub=sub))
            elif bt == "tool_use":
                out.append(self._tool_use(b, ts, sub, cwd))
            elif bt == "tool_result":
                ref = b.get("tool_use_id")
                ref = ref if isinstance(ref, str) else None
                name = self.tools.get(ref) if ref else None
                if name in FINAL_TOOLS:
                    continue  # "Report delivered": the final item says it
                out.append(self._item(
                    "error" if b.get("is_error") else "tool_result", "tool",
                    _content_text(b.get("content")), RESULT_CAP, ts, ref=ref,
                    sub=sub, tool={"name": name, "summary": ""}
                    if name else None))
        return out

    def _tool_use(self, b, ts, sub, cwd):
        name = str(b.get("name") or "tool")
        ref = b.get("id") if isinstance(b.get("id"), str) else None
        if ref:
            self.tools[ref] = name
        inp = b.get("input")
        if name in FINAL_TOOLS and isinstance(inp, dict) and \
                isinstance(inp.get("message"), str):
            return self._item("final", "assistant", inp["message"], TEXT_CAP,
                              ts, ref=ref, sub=sub)
        try:
            text = json.dumps(inp, indent=2, ensure_ascii=False,
                              sort_keys=True)
        except (TypeError, ValueError):
            text = str(inp)
        if isinstance(inp, dict) and len(inp) == 1 and \
                isinstance(next(iter(inp.values())), str):
            text = next(iter(inp.values()))  # e.g. a command: as is
        return self._item("tool_call", "assistant", text, RESULT_CAP, ts,
                          ref=ref, sub=sub, tool={
                              "name": name,
                              "summary": tool_summary(
                                  name, inp, cwd, keys=self.keys)})

    def _system(self, obj):
        st = obj.get("subtype")
        ts = obj.get("timestamp")
        if st == "init":
            bits = ["Session started"]
            if obj.get("model"):
                bits.append("model " + str(obj["model"]))
            if obj.get("permissionMode"):
                bits.append("mode " + str(obj["permissionMode"]))
            return [self._item("system", "system", ", ".join(bits),
                               SYSTEM_CAP, ts)]
        text = obj.get("content") or obj.get("description") or \
            obj.get("status") or st or ""
        text = _content_text(text)
        if not text.strip():
            return []
        return [self._item("system", "system", text, SYSTEM_CAP, ts,
                           sub=self._sub(obj))]

    def _result(self, obj):
        bits = []
        if obj.get("num_turns") is not None:
            bits.append("%s turns" % obj["num_turns"])
        if obj.get("total_cost_usd") is not None:
            bits.append("$%s" % obj["total_cost_usd"])
        text = str(obj.get("result") or obj.get("subtype") or "")
        err = bool(obj.get("is_error")) or str(
            obj.get("subtype") or "").startswith("error")
        return [self._item("error" if err else "final", "result", text,
                           TEXT_CAP, obj.get("timestamp"),
                           tool={"name": "Result", "summary": ", ".join(bits)}
                           if bits else None)]

    def _antigravity(self, obj, t):
        """Parse an Antigravity ``transcript.jsonl`` step."""
        ts = obj.get("created_at")
        if t == "USER_INPUT":
            text = _content_text(obj.get("content"))
            return [self._item("text", "user", text, TEXT_CAP, ts)] \
                if text.strip() else []
        if t == "SYSTEM_MESSAGE":
            text = _content_text(obj.get("content"))
            return [self._item("system", "system", text, SYSTEM_CAP, ts)] \
                if text.strip() else []
        if t == "PLANNER_RESPONSE":
            out = []
            thinking = obj.get("thinking")
            if isinstance(thinking, str) and thinking.strip():
                out.append(self._item("text", "thinking", thinking,
                                      TEXT_CAP, ts))
            resp = obj.get("content")
            if not (isinstance(resp, str) and resp.strip()):
                resp = obj.get("response")
            if isinstance(resp, str) and resp.strip():
                out.append(self._item("text", "assistant", resp, TEXT_CAP, ts))
            for tc in obj.get("tool_calls") or ():
                if not isinstance(tc, dict):
                    continue
                args = tc.get("args")
                if isinstance(args, dict):
                    clean = {}
                    for k, v in args.items():
                        if isinstance(v, str) and len(v) >= 2 and \
                                v[0] == '"' and v[-1] == '"':
                            try:
                                v = json.loads(v)
                            except ValueError:
                                pass
                        clean[k] = v
                    args = clean
                out.append(self._tool_use(
                    {"name": tc.get("name"), "id": tc.get("id"),
                     "input": args}, ts, False, None))
            return out
        text = _content_text(obj.get("content"))
        if not text.strip():
            return []
        err = str(obj.get("status") or "").upper() in ("ERROR", "FAILED")
        return [self._item("error" if err else "tool_result", "tool",
                           text, RESULT_CAP, ts)]


def _counts_add(counts, it):
    k = it["kind"]
    if k == "text" and it["role"] in ("assistant", "user"):
        counts["messages"] += 1
    elif k == "tool_call":
        counts["tool_calls"] += 1
    elif k == "error":
        counts["errors"] += 1
    elif k == "output":
        counts["output"] += 1


def _lines(f, start, budget, final):
    """``(offset, end, raw)`` for each complete line (bytes, newline
    included; blank ones too) from ``start`` while fewer than ``budget``
    bytes were read. A last line with no newline is left for later
    (``final``: taken as it is). A line over :data:`MAX_LINE` comes back
    with ``raw`` None."""
    f.seek(start)
    pos, used = start, 0
    while used < budget:
        raw = f.readline(MAX_LINE + 1)
        if not raw:
            return
        if not raw.endswith(b"\n"):
            if len(raw) > MAX_LINE:       # too long: skip to its end
                n = len(raw)
                while True:
                    more = f.readline(1 << 20)
                    n += len(more)
                    if not more or more.endswith(b"\n"):
                        break
                if not more:
                    return                # still being written
                yield pos, pos + n, None
                pos += n
                used += n
                continue
            if final:
                yield pos, pos + len(raw), raw
            return
        end = pos + len(raw)
        yield pos, end, raw
        pos = end
        used += len(raw)


# ---------------------------------------------------------------- index

class _Index:
    """What is known about a file so far: indexed up to ``offset`` (never
    inside an output block); ``n`` items, ``counts``, ``skipped`` lines;
    ``marks`` [(offset, i)] at such offsets every :data:`CHECK_EVERY`
    items; tool ids -> names; ``breaks``, the offsets where a time gap
    ended an output block; ``seen`` [(offset, epoch)]: the bytes from
    ``offset`` on were first seen then; ``carry``: what each plain line
    inherits from the ones before it, for masking."""

    def __init__(self, ident):
        self.ident = ident
        self.offset = 0
        self.n = 0
        self.counts = {"messages": 0, "tool_calls": 0, "errors": 0,
                       "output": 0}
        self.skipped = 0
        self.marks = [(0, 0)]
        self.tools = {}
        self.main_side = None
        self.breaks = set()
        self.carry = transcript_mask.LineState()
        self.seen = []
        self.size_seen = 0
        self.scans = 0
        self.lock = threading.Lock()

    def seen_at(self, offset):
        """When pm first saw byte ``offset`` (epoch), or None (it was there
        at the first look)."""
        k = bisect.bisect_right(self.seen, (offset, float("inf")))
        return self.seen[k - 1][1] if k else None

    def ts_at(self, offset):
        t = self.seen_at(offset)
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)) \
            if t is not None else None


_INDEX = collections.OrderedDict()
_INDEX_LOCK = threading.Lock()
_INDEX_MAX = 32
SEEN_MAX = 4096


def _index_for(real, st):
    ident = (st.st_dev, st.st_ino)
    with _INDEX_LOCK:
        idx = _INDEX.get(real)
        if idx is None or idx.ident != ident or st.st_size < idx.offset:
            idx = _INDEX[real] = _Index(ident)
        _INDEX.move_to_end(real)
        while len(_INDEX) > _INDEX_MAX:
            _INDEX.popitem(last=False)
    return idx


def _scan(idx, f, st, final, now=None):
    """Index ``f`` from where the last scan stopped (at most SCAN_BUDGET).
    An output block still open at the end is closed (a break) when the run
    ended (``final``), the file stopped growing :data:`transcript_plain.GAP`
    seconds ago, or its first line came :data:`BLOCK_AGE` seconds ago."""
    now = time.time() if now is None else now
    if st.st_size > idx.size_seen:
        if idx.scans:
            idx.seen.append((idx.size_seen, now))
            if len(idx.seen) > SEEN_MAX:
                del idx.seen[1::2]
        idx.size_seen = st.st_size
    idx.scans += 1
    norm = Normaliser(light=True, tools=idx.tools, main_side=idx.main_side,
                      breaks=idx.breaks, carry=idx.carry, track=True,
                      start=idx.offset)
    norm.safe = first = last = idx.offset
    for start, end, raw in _lines(f, idx.offset, SCAN_BUDGET, final):
        for it in norm.feed(start, end, raw):
            idx.n += 1
            _counts_add(idx.counts, it)
        last = end
        if norm.safe != idx.offset:
            idx.offset = norm.safe
            m = idx.marks[-1]
            if idx.n - m[1] >= CHECK_EVERY or (
                    idx.offset - m[0] >= MARK_BYTES and idx.n > m[1]):
                idx.marks.append((idx.offset, idx.n))
    b = norm.block
    if b is not None and last - first < SCAN_BUDGET:
        born = idx.seen_at(b["start"])
        if final or now - st.st_mtime >= transcript_plain.GAP or (
                born is not None and now - born >= BLOCK_AGE):
            idx.breaks.add(last)
            for it in norm.flush():
                idx.n += 1
                _counts_add(idx.counts, it)
            idx.offset = last
    idx.skipped += norm.skipped
    idx.main_side = norm.main_side


# ---------------------------------------------------------------- reading

def parse_cursor(text):
    """``"offset:i"`` -> (offset, i); ValueError on anything else."""
    m = re.fullmatch(r"(\d{1,15}):(\d{1,9})", str(text or ""))
    if not m:
        raise ValueError("invalid cursor %r (expected the `next` value of "
                         "an earlier answer)" % (text,))
    return int(m.group(1)), int(m.group(2))


def _line_start(f, offset):
    """``offset``, or the start of the next line when it isn't one (a
    cursor pm didn't give out: a read from the middle of a line would show
    half of a token, which no pattern recognises)."""
    if offset <= 0:
        return 0
    f.seek(offset - 1)
    if f.read(1) == b"\n":
        return offset
    f.seek(offset)
    while True:
        more = f.readline(1 << 20)
        if not more or more.endswith(b"\n"):
            return f.tell()


def read(path, after=None, limit=PAGE, tail=None, final=False, keys=(),
         roots=None, exit=None):
    """A page of items from the transcript at ``path``.

    ``after``: a cursor from an earlier page (``next``); else from the
    start, or the last ``tail`` items. ``exit``: ``(text, failed, ts)``,
    how the run's process ended: the file is complete (as ``final``) and
    that is its last item. Returns ``{ok, reason, items, next, more,
    counts, bytes, skipped, total}``; ``ok`` False (with ``reason`` gone,
    outside, not_file or unreadable) when the file can't be read."""
    f, st = open_checked(path, roots)
    if f is None:
        return {"ok": False, "reason": st, "items": [], "next": after,
                "more": False, "counts": None, "bytes": None, "skipped": 0}
    limit = max(1, min(int(limit or PAGE), PAGE_MAX))
    final = final or exit is not None
    with f:
        real = os.path.realpath(path)
        idx = _index_for(real, st)
        with idx.lock:
            _scan(idx, f, st, final)
            # The exit item comes once the whole file is indexed.
            ex = exit if exit is not None and idx.offset >= st.st_size \
                else None
            total = idx.n + (1 if ex else 0)
            want = 0
            if after:
                offset, i = parse_cursor(after)
                if offset > idx.offset:
                    offset, i = idx.offset, idx.n
                offset = _line_start(f, offset)
            elif tail:
                want = max(0, total - max(1, min(int(tail), PAGE_MAX)))
                offset, i = [m for m in idx.marks if m[1] <= want][-1]
            else:
                offset, i = 0, 0
            norm = Normaliser(keys=keys, tools=dict(idx.tools),
                              main_side=idx.main_side, breaks=idx.breaks,
                              ts_at=idx.ts_at, carry=idx.carry, track=False)
            norm.safe = offset
            items, pos, at = [], offset, i
            for start, end, raw in _lines(f, offset, READ_BUDGET, final):
                if end > idx.offset or len(items) >= limit:
                    break
                for it in norm.feed(start, end, raw):
                    if i >= want:
                        it["i"] = i
                        items.append(it)
                    i += 1
                pos, at = norm.safe, i   # items so far all lie before it
            i = at
            if ex and pos >= idx.offset and i == idx.n and len(items) < limit:
                it = norm.exit_item(*ex)
                it["i"] = i
                items.append(it)
                i += 1
            more = pos < idx.offset or bool(ex and i <= idx.n)
            return {"ok": True, "reason": None, "items": items,
                    "next": "%d:%d" % (pos, i), "more": more,
                    "counts": dict(idx.counts), "bytes": st.st_size,
                    "skipped": idx.skipped, "total": total}


def read_all(path, final=True, keys=(), roots=None, exit=None):
    """Every item of ``path`` (for the archive and the CLI), or None."""
    out, cursor = [], None
    while True:
        page = read(path, after=cursor, limit=PAGE_MAX, final=final,
                    keys=keys, roots=roots, exit=exit)
        if not page["ok"]:
            return None if not out else out
        out += page["items"]
        if not page["more"] or page["next"] == cursor:
            return out
        cursor = page["next"]


# ---------------------------------------------------------------- runs

def _pick(run_list, run=None):
    """The run numbered ``run``; else the latest with a transcript; else
    the latest. KeyError when there is none."""
    if run is not None:
        for r in run_list:
            if r["run"] == run:
                return r
        raise KeyError("no run #%s on this task" % run)
    with_t = [r for r in run_list if r.get("transcript") or r.get("archive")]
    if with_t:
        return with_t[-1]
    if run_list:
        return run_list[-1]
    raise KeyError("this task has no runs")


def record(conn, project, slug, path, run=None):
    """Record ``path`` as the transcript of run ``run`` of the task (default:
    the open run, else the latest finished one). Stores the resolved path
    (an Agent tool ``output_file`` is a symlink into ``~/.claude/projects``,
    which outlives the temp folder). Returns ``{run, transcript, exists,
    model_used}``: ``model_used`` is the model the file names (recorded on
    the run, :mod:`pmtool.run_model`), else None."""
    t = runs._task(conn, project, slug)
    run_list = runs.list_runs(conn, project, t["slug"])
    if not run_list:
        raise ValueError("task %r has no runs; start one with `pm run "
                         "start %s`" % (t["slug"], t["slug"]))
    if run is None:
        open_runs = [r for r in run_list if r["finished"] is None]
        r = (open_runs or run_list)[-1]
    else:
        r = _pick(run_list, run)
    roots = allowed_roots(conn)
    real = resolve(path, roots)
    if os.path.lexists(real) and not os.path.isfile(real):
        raise ValueError("transcript %s is not a regular file" % path)
    data = {"run": r["run"], "transcript": real}
    used = run_model.used_model(real, roots)
    if used:
        data["model_used"] = used
    db.log_event(conn, project, "run_transcript", t["id"], data)
    return dict(data, exists=os.path.isfile(real), model_used=used)


def _archive_dir(project, conn=None):
    return os.path.join(_db_dir(conn), "transcripts",
                        re.sub(r"[^A-Za-z0-9._-]", "_", project) or "_")


def archive_path(project, slug, run, conn=None):
    return os.path.join(_archive_dir(project, conn), "%s-run%d.jsonl" % (
        re.sub(r"[^A-Za-z0-9._-]", "_", slug), int(run)))


def compact(items, header, cap=ARCHIVE_CAP):
    """The archive's lines: ``header``, then the items, oldest dropped (with
    a marker item) until it fits in ``cap`` bytes."""
    lines = [json.dumps({"type": ITEM, "item": it}, ensure_ascii=False,
                        sort_keys=True) + "\n" for it in items]
    sizes = [len(x.encode("utf-8")) for x in lines]
    total = sum(sizes) + 1024
    drop = 0
    while drop < len(lines) and total > cap:
        total -= sizes[drop]
        drop += 1
    head = dict(header, items=len(items), dropped=drop)
    out = [json.dumps(dict(head, type=HEADER), sort_keys=True) + "\n"]
    if drop:
        first = items[drop]["i"] if drop < len(items) else len(items)
        out.append(json.dumps({"type": ITEM, "item": {
            "kind": "system", "role": "pm", "ts": None, "i": 0,
            "text": "%d earlier items were dropped to keep this copy under "
                    "%d MB" % (drop, max(1, cap >> 20)),
            "size": 0, "truncated": True, "tool": None, "ref": None,
            "sub": False, "first": first}}) + "\n")
    return out + lines[drop:], drop


def archive_run(conn, project, task, run_row, cap=ARCHIVE_CAP):
    """Copy run ``run_row``'s transcript, compacted (masked, long texts cut,
    at most ``cap`` bytes), to ``<db dir>/transcripts/<project>/
    <slug>-run<N>.jsonl`` and log it. Never raises: returns ``{path, items,
    dropped, bytes, model_used}`` (``model_used``: the model the source
    names, also logged; :mod:`pmtool.run_model`), or ``{error}`` (e.g.
    the file is gone)."""
    src = run_row.get("transcript")
    if not src:
        return {"error": "no transcript recorded"}
    try:
        roots = allowed_roots(conn)
        items = read_all(src, final=True, roots=roots,
                         keys=transcript_mask.model_keys(conn),
                         exit=run_exit(src, run_row.get("started"), roots))
        if items is None:
            f, why = open_checked(src, roots)
            if f is not None:
                f.close()
            return {"error": "transcript can't be read (%s): %s"
                    % (why, src)}
        dest = archive_path(project, task["slug"], run_row["run"], conn)
        os.makedirs(os.path.dirname(dest), mode=0o700, exist_ok=True)
        lines, drop = compact(items, {"v": 1, "project": project,
                                      "slug": task["slug"],
                                      "run": run_row["run"], "source": src,
                                      "created": db.now()}, cap)
        import tempfile
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dest),
                                   prefix=".tmp-", suffix=".jsonl")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.writelines(lines)
            os.chmod(tmp, 0o600)
            os.replace(tmp, dest)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        size = os.path.getsize(dest)
        data = {"run": run_row["run"], "archive": dest,
                "items": len(items), "dropped": drop, "bytes": size}
        used = run_model.used_model(src, roots)
        if used:
            data["model_used"] = used
        db.log_event(conn, project, "run_transcript", task["id"], data)
        return {"path": dest, "items": len(items), "dropped": drop,
                "bytes": size, "model_used": used}
    except Exception as e:  # noqa: BLE001 - finishing a run must not fail
        return {"error": "couldn't archive the transcript: %s" % e}


def run_exit(transcript, started=None, roots=None):
    """``(text, failed, ended)`` from the exit record of the run that wrote
    ``transcript`` (a ``pm worker launch`` run, a request assistant run or a
    squad lead; see :mod:`pmtool.transcript_plain`), or None."""
    roots = allowed_roots() if roots is None else roots
    ex = transcript_plain.read_exit(
        transcript_plain.exit_file_for(transcript),
        inside=lambda real: _inside(real, roots))
    try:
        mtime = os.stat(transcript).st_mtime
    except OSError:
        mtime = None
    if transcript_plain.stale(ex, mtime):
        return None   # an earlier run of a resumed session: this one runs
    text, failed = transcript_plain.exit_text(ex, started)
    return (text, failed, ex.get("ended")) if text else None


def _run_view(r):
    return {"run": r["run"], "model": r.get("model"),
            "model_used": r.get("model_used"),
            "started": r.get("started"), "finished": r.get("finished"),
            "outcome": r.get("outcome"), "open": r.get("finished") is None,
            "seconds": r.get("seconds"),
            "has_transcript": bool(r.get("transcript") or r.get("archive"))}


MISSING_TEXT = {
    "none": "No transcript was recorded for this run",
    "gone": "The transcript file no longer exists (temporary folders are "
            "cleaned up) and no copy was kept",
    "outside": "The recorded transcript is outside the folders pm reads",
    "not_file": "The recorded transcript is not a regular file",
    "unreadable": "The transcript file can't be read",
}


def _add_costs(conn, items, run_model, keys):
    """Each item holding a Codex run's token counts (``usage``) says its
    cost from the model registry's price for the model used (the
    transcript's, else the run's), or "cost not known"; read now, so a
    price set later applies to old runs too."""
    for it in items:
        if isinstance(it.get("usage"), dict):
            d = run_usage.describe(conn, it["usage"], run_model)
            it["usage"] = {k: d[k] for k in run_usage.KEYS + (
                "model", "cost_usd")}
            it["text"] = transcript_mask.mask(d["text"], keys)
            it["size"] = len(it["text"])


def get(conn, project, slug, run=None, after=None, limit=PAGE, tail=None):
    """The board's and ``pm run transcript``'s view of one run's transcript:
    ``{run, runs, state, reason, message, source, items, next, more,
    counts, bytes, skipped, total}``. ``state``: ``live`` (reading the
    recorded file), ``archived`` (reading the compacted copy) or
    ``missing``. A finished run reads its copy when there is one."""
    t = runs._task(conn, project, slug)
    run_list = runs.list_runs(conn, project, t["slug"])
    r = _pick(run_list, run)
    base = {"project": project, "slug": t["slug"], "title": t["title"],
            "run": _run_view(r), "runs": [_run_view(x) for x in run_list]}
    keys = transcript_mask.model_keys(conn)
    roots = allowed_roots(conn)
    open_ = r.get("finished") is None
    order = [("live", r.get("transcript")), ("archived", r.get("archive"))]
    if not open_:
        order.reverse()
    reason = "none"
    for state, path in order:
        if not path:
            continue
        page = read(path, after=after, limit=limit, tail=tail,
                    final=not open_ or state == "archived", keys=keys,
                    roots=roots, exit=run_exit(path, r.get("started"), roots)
                    if state == "live" else None)
        if page["ok"]:
            _add_costs(conn, page["items"], r.get("model"), keys)
            base.update(page, state=state, source=path, reason=None,
                        message=None)
            base.pop("ok")
            return base
        if reason in ("none", "gone"):
            reason = page["reason"]
    base.update(state="missing", reason=reason, message=MISSING_TEXT.get(
        reason, MISSING_TEXT["unreadable"]),
        source=r.get("transcript") or r.get("archive"), items=[],
        next=None, more=False, counts=None, bytes=None, skipped=0, total=0)
    return base


def project_index(conn, project):
    """``{slug: {run, open, transcript}}`` for the tasks of ``project``
    whose latest run (or an earlier one) has a transcript recorded: the
    latest such run. For the board's cards."""
    rows = conn.execute(
        "SELECT e.ts, e.kind, e.data, t.slug FROM events e JOIN tasks t ON "
        "t.id = e.task_id WHERE e.project = ? AND e.kind IN (?, ?, ?) "
        "ORDER BY e.id", (project, runs.START, runs.FINISH,
                          runs.TRANSCRIPT)).fetchall()
    by_slug = collections.OrderedDict()
    for ts, kind, data, slug in rows:
        try:
            d = json.loads(data) if data else {}
        except ValueError:
            d = {}
        by_slug.setdefault(slug, []).append({"ts": ts, "kind": kind,
                                             "data": d})
    out = {}
    for slug, evs in by_slug.items():
        rs = [r for r in runs._pair(evs)
              if r.get("transcript") or r.get("archive")]
        if rs:
            r = rs[-1]
            out[slug] = {"run": r["run"], "open": r["finished"] is None}
    return out
