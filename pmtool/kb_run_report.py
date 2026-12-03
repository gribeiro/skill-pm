"""The literal report carried in a worker's final message (docs/kb/design.md)."""

import json
import os
import re

START = "<<<PM-KB-REPORT:1>>>"
END = "<<<END-PM-KB-REPORT>>>"
SLUG = re.compile(r"[a-z0-9][a-z0-9-]*")
RESULTS = ("held", "did not hold", "unchecked")
FIELDS = ("Diagnosis: ", "Change: ", "Result: ")
MAX_FILE = 256 * 1024
TRANSCRIPT_TAIL = 8 * 1024 * 1024

INSTRUCTIONS = """End your final message with this fenced knowledge base report.
Use one four-line group per entry you used or recurring problem you found.
Use ENTRY SLUG or NEW TITLE, and one nonempty line each for the diagnosis
and what you did. Result is held, did not hold, or unchecked. For nothing
to report, write only the two markers inside the fence. pm records it.

```text
<<<PM-KB-REPORT:1>>>
ENTRY example-slug
Diagnosis: The recurring cause.
Change: What you did or how you applied the entry.
Result: held
NEW A searchable title for a recurring problem
Diagnosis: The recurring cause.
Change: What you tried.
Result: unchecked
<<<END-PM-KB-REPORT>>>
```"""


def parse(text):
    """Return valid groups and the number of nonblank lines skipped."""
    lines = [line.strip() for line in (text or "").splitlines()]
    starts = [i for i, line in enumerate(lines) if line == START]
    if not starts:
        return [], 0
    start = starts[-1]
    try:
        end = lines.index(END, start + 1)
    except ValueError:
        return [], 1 + sum(bool(line) for line in lines[start + 1:])

    groups, malformed = [], 0
    i = start + 1
    while i < end:
        item = _item(lines[i:min(i + 4, end)])
        if item is not None:
            groups.append(item)
            i += 4
        else:
            malformed += bool(lines[i])
            i += 1
    return groups, malformed


def _item(lines):
    if len(lines) != 4:
        return None
    kind, _, name = lines[0].partition(" ")
    if not (kind == "NEW" and name.strip() or
            kind == "ENTRY" and SLUG.fullmatch(name)):
        return None
    values = []
    for line, prefix in zip(lines[1:], FIELDS):
        if not line.startswith(prefix) or not line[len(prefix):].strip():
            return None
        values.append(line[len(prefix):].strip())
    if values[-1] not in RESULTS:
        return None
    return kind, name.strip(), *values


def read_file(path):
    """Read a bounded UTF-8 file. A bad path leaves the run open."""
    from pmtool import transcripts

    # An explicitly supplied file can be in the checkout or a scratchpad.
    stream, _ = transcripts.open_checked(path, roots=(os.path.sep,))
    if stream is None:
        raise ValueError("--report needs a readable regular file")
    with stream:
        data = stream.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise ValueError("--report exceeds %d bytes" % MAX_FILE)
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("--report needs a UTF-8 text file") from None


def from_transcript(conn, run):
    """Read the last runner message, excluding tool and user output in JSON."""
    from pmtool import transcripts, transcript_plain

    stream, stat = transcripts.open_checked(
        run["transcript"], transcripts.allowed_roots(conn))
    if stream is None:
        return ""
    with stream:
        if stat.st_size > TRANSCRIPT_TAIL:
            stream.seek(stat.st_size - TRANSCRIPT_TAIL)
        raw = stream.read(TRANSCRIPT_TAIL)
    text = raw.decode("utf-8", "replace")
    fmt = run.get("format") or {"claude": "stream-json",
                                "codex": "codex-json"}.get(run["runner"])
    if fmt not in ("stream-json", "codex-json"):
        return transcript_plain.strip_ansi(text)

    latest = ""
    for line in text.splitlines():
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            candidate = _message(fmt, obj, transcripts)
            if candidate is not None:
                latest = candidate
    return latest


def _message(fmt, obj, transcripts):
    if fmt == "codex-json":
        item = obj.get("item")
        if obj.get("type") == "item.completed" and isinstance(item, dict) \
                and item.get("type") == "agent_message" \
                and isinstance(item.get("text"), str):
            return item["text"]
    elif obj.get("type") == "result" and not obj.get("is_error") \
            and isinstance(obj.get("result"), str) and obj["result"]:
        return obj["result"]
    elif obj.get("type") == "assistant" and not obj.get("parent_tool_use_id") \
            and not obj.get("isSidechain"):
        msg = obj.get("message")
        if isinstance(msg, dict):
            content = msg.get("content")
            if isinstance(content, list):
                content = [part for part in content if isinstance(part, dict)
                           and part.get("type") == "text"]
            return transcripts._content_text(content) or None
    return None
