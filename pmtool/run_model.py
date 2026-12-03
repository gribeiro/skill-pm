"""The model a run actually ran on, read from its transcript (task
hosts-codex-subagents-inherit-model; docs/hosts.md, "Which model a
sub-agent runs on").

A Codex or Antigravity sub-agent whose routed model has no name in that
host runs on the session's own model: its run is recorded as ``inherit``,
which says nothing about what ran. The transcript says it:

* a Codex session file's ``turn_context`` lines name each turn's
  ``model`` (read by :class:`pmtool.run_usage.Tally`, the same reader the
  token counts use). A sub-agent's file starts with its parent's history,
  so the last one is taken: the sub-agent's own latest turn;
* a Claude Code transcript's ``assistant`` lines carry ``message.model``
  (``<synthetic>`` is Claude Code's own, not a model);
* pm's archived copy keeps a Codex run's model on its token count item.

:func:`used_model` is called when a transcript is attached
(:func:`pmtool.transcripts.record`) and when it is archived at ``pm run
finish``; the ``run_transcript`` event then carries ``model_used``, and
:func:`pmtool.runs.list_runs` gives each run its latest. A file that names
no model (``codex exec --json`` logs, Antigravity) records nothing.
Standard library only.
"""

import json
import re

from pmtool import run_usage

SCAN_BYTES = run_usage.SCAN_BYTES
MAX_LINE = run_usage.MAX_LINE
# A model name: Codex's "gpt-5-codex", Claude Code's
# "claude-opus-4-5-20251101" or "claude-opus-4-6[1m]", a provider path.
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@\[\]-]{0,127}$")
_MARKS = (b'"turn_context"', b'"model"', b'"usage"')


def _name(value):
    """``value`` when it is shaped like a model name and holds nothing
    that looks like a secret, else None (``<synthetic>`` included)."""
    from pmtool import text_mask
    if not isinstance(value, str) or not _NAME_RE.match(value.strip()):
        return None
    try:
        return text_mask.check_identifier("model", value.strip())
    except ValueError:
        return None


def from_lines(lines):
    """The last model named in the JSONL ``lines`` (bytes), or None."""
    tally, model = run_usage.Tally(), None
    for line in lines:
        if len(line) > MAX_LINE or not any(m in line for m in _MARKS):
            continue
        try:
            obj = json.loads(line.decode("utf-8", "replace"))
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        if obj.get("type") == "assistant" and \
                isinstance(obj.get("message"), dict):
            model = _name(obj["message"].get("model")) or model
            continue
        before = tally.model
        tally.feed(obj)
        if tally.model != before:
            model = _name(tally.model) or model
    return model


def used_model(path, roots=None):
    """The model the run file ``path`` names last, or None (none named,
    or the file can't be read from the folders pm reads). Never raises."""
    from pmtool import transcripts
    if not path:
        return None
    try:
        f, _why = transcripts.open_checked(path, roots)
        if f is None:
            return None
        with f:
            def lines():
                left = SCAN_BYTES
                for line in f:
                    left -= len(line)
                    if left < 0:
                        return
                    yield line
            return from_lines(lines())
    except (OSError, ValueError):
        return None
