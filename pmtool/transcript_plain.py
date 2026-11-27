"""Plain-text lines and exit records in agent transcripts.

``pm worker launch`` with the ``codex`` and ``command`` runners writes the
runner's stdout and stderr as plain text (``format`` ``text`` in the run
data), and any runner may print a banner before its stream-json. Lines
that aren't a known JSON shape become ``output`` items in
:mod:`pmtool.transcripts`: consecutive lines grouped into one block, split
on a blank line, after :data:`BLOCK_LINES` lines or :data:`BLOCK_CHARS`
characters, and (while a live file is watched) when the file stopped
growing for :data:`GAP` seconds. ANSI escape sequences are stripped here;
masking and cutting are the parser's, as for every other item.

Every runner pm starts runs under :mod:`pmtool.worker_wrap`, which writes an
exit record ``{returncode, signal, signals_received, ended, error}``:

* ``pm worker launch``: ``exit.json`` next to the run's ``transcript.log``;
* the request assistant: ``<rid>-<session>-<n>.exit.json`` next to its
  ``<rid>-<session>.jsonl`` log (``n`` counts the session's runs);
* squad leads: ``<name>-<session>-<n>.exit.json`` next to
  ``<name>-<session>.jsonl``, the same way.

:func:`exit_file_for` finds the record of a transcript path by those rules,
and :func:`exit_text` says how the process ended, for the transcript's last
item (``kind`` ``exit``). Standard library only.
"""

import json
import os
import re
from datetime import datetime, timezone

BLOCK_LINES = 100      # lines in one output block at most
BLOCK_CHARS = 4000     # ... characters (the parser cuts at RESULT_CAP too)
GAP = 3.0              # seconds without growth that end a block (live tail)
EXIT_MAX = 64 << 10    # bytes of an exit record read at most
STALE_SLACK = 2.0      # seconds a log may be written after its run ended
# CSI (colours, cursor moves), OSC (titles, links; BEL or ST ends it), other
# two-character escapes, then C0 controls but tab.
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]"
                   r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\|$)"
                   r"|\x1b[@-Z\\-_]|\x9b[0-?]*[ -/]*[@-~]")
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def strip_ansi(text):
    """``text`` without terminal escapes. A carriage return inside a line
    (a progress bar redrawing itself) keeps what was drawn last."""
    text = _ANSI.sub("", text)
    if "\r" in text:
        text = text.rstrip("\r")
        if "\r" in text:
            text = text.rsplit("\r", 1)[1]
    return _CTRL.sub("", text)


def plain_line(raw):
    """The text of one log line (bytes, newline included), escapes
    stripped; None when the bytes aren't text (a NUL, or mostly invalid
    UTF-8), which the parser counts as skipped."""
    if b"\0" in raw:
        return None
    text = raw.decode("utf-8", "replace").rstrip("\n")
    bad = text.count("�")
    if bad and bad * 4 > len(text):
        return None
    return strip_ansi(text)


# ---------------------------------------------------------------- exit

def exit_file_for(transcript):
    """The exit record path of the run that wrote ``transcript`` (it may
    not exist), or None when none is expected there."""
    if not transcript:
        return None
    d, base = os.path.split(transcript)
    if base == "transcript.log":
        return os.path.join(d, "exit.json")
    stem, ext = os.path.splitext(base)
    if ext != ".jsonl" or not stem:
        return None
    # The highest n: the session's latest run (n counts all the request's
    # or squad's runs, so it needn't start at 1).
    names = _names(d)
    pat = re.compile(re.escape(stem) + r"-(\d{1,9})\.exit\.json\Z")
    got = [(int(m.group(1)), n) for n in names for m in [pat.match(n)] if m]
    return os.path.join(d, max(got)[1]) if got else None


_NAMES = {}


def _names(d):
    """The names in folder ``d``, cached while its mtime stays (the board
    asks on every poll, and the folder may hold thousands of sessions)."""
    try:
        key = os.stat(d).st_mtime_ns
    except OSError:
        return []
    hit = _NAMES.get(d)
    if hit and hit[0] == key:
        return hit[1]
    try:
        names = [n for n in os.listdir(d) if n.endswith(".exit.json")]
    except OSError:
        return []
    if len(_NAMES) > 64:
        _NAMES.clear()
    _NAMES[d] = (key, names)
    return names


def read_exit(path, inside=None):
    """The record at ``path`` as a dict, or None (missing, unreadable, not
    a record). ``inside(real_path)`` may refuse a path (the parser's
    allowed folders)."""
    if not path:
        return None
    real = os.path.realpath(path)
    if inside is not None and not inside(real):
        return None
    try:
        if not os.path.isfile(real):
            return None
        with open(real, "rb") as f:
            ex = json.loads(f.read(EXIT_MAX).decode("utf-8", "replace"))
    except (OSError, ValueError):
        return None
    if not isinstance(ex, dict) or ("returncode" not in ex
                                    and "signal" not in ex):
        return None
    return ex


def stale(ex, mtime):
    """Was the log written after the record's end (a later run of the same
    session is writing it)? The wrapper notes the end after the runner
    exited, to the second."""
    end = _ts((ex or {}).get("ended"))
    return end is not None and mtime is not None and \
        mtime > end.timestamp() + STALE_SLACK


def _ts(text):
    try:
        return datetime.strptime(str(text), "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def duration(seconds):
    """``45s``, ``4m 12s``, ``2h 10m``, ``1d 4h`` (as the board shows)."""
    s = max(0, int(seconds))
    if s < 60:
        return "%ds" % s
    m, s = divmod(s, 60)
    if m < 60:
        return "%dm %ds" % (m, s) if s else "%dm" % m
    h, m = divmod(m, 60)
    if h < 24:
        return "%dh %dm" % (h, m)
    return "%dd %dh" % divmod(h, 24)


def exit_text(ex, started=None):
    """``(text, failed)`` for an exit record: ``Exited with status 0 after
    4m 12s``, ``Killed by SIGTERM``, or the wrapper's error; ``(None,
    False)`` for no record. ``started``: the run's start time (ISO)."""
    if not isinstance(ex, dict):
        return None, False
    rc, sig = ex.get("returncode"), ex.get("signal")
    if rc is None and not sig and not ex.get("error"):
        return None, False
    if ex.get("error"):
        text = str(ex["error"])
        text = text[:1].upper() + text[1:]
        if rc is not None:
            text += " (status %s)" % rc
    elif sig:
        text = "Killed by %s" % sig
    else:
        text = "Exited with status %s" % rc
    a, b = _ts(started), _ts(ex.get("ended"))
    if a is not None and b is not None and b > a:
        text += " after %s" % duration((b - a).total_seconds())
    got = [str(s) for s in ex.get("signals_received") or [] if s]
    if got:
        text += " (received %s)" % ", ".join(got)
    failed = bool(ex.get("error") or sig or rc != 0)
    return text, failed
