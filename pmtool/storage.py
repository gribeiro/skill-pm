"""Validation helpers shared by the v7 storage modules (comments, views,
prefs, inbox, models, requests_store, sprint_updates).

Each raises ValueError for a bad value, so the CLI exits 2 and the board
server answers 400. A missing row is a KeyError (404). Standard library only.
See docs/storage.md for the tables and which module owns each.
"""

import json
import re

from pmtool import db

# Size caps. Bodies are counted in characters, JSON in UTF-8 bytes.
MAX_BODY = 16 * 1024          # comment, sprint update, request, message
MAX_REPLY = 32 * 1024         # a request's reply
MAX_JSON = 16 * 1024          # a pref value, a view definition, options
MAX_NAME = 64                 # view and model names
# Global rows (global prefs, models) log their events under this project.
GLOBAL_PROJECT = ""

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_body(field, value, max_len=MAX_BODY, allow_empty=False):
    """``value`` stripped, as text of at most ``max_len`` characters.

    Newlines and tabs are kept; other control characters are refused.
    ValueError if it isn't a string, is empty (unless ``allow_empty``) or
    is too long."""
    if not isinstance(value, str):
        raise ValueError("%s must be a string, got %r" % (field, value))
    v = value.strip()
    if not v and not allow_empty:
        raise ValueError("%s must not be empty" % field)
    if len(v) > max_len:
        raise ValueError("%s is too long (%d characters; max %d)"
                         % (field, len(v), max_len))
    if _CONTROL_RE.search(v):
        raise ValueError("%s contains control characters" % field)
    return v


def clean_name(field, value, max_len=MAX_NAME):
    """A one-line name: whitespace collapsed, 1..``max_len`` characters, no
    control characters. ValueError otherwise."""
    if not isinstance(value, str):
        raise ValueError("%s must be a string, got %r" % (field, value))
    if _CONTROL_RE.search(value):
        raise ValueError("%s contains control characters" % field)
    v = " ".join(value.split())
    if not v:
        raise ValueError("%s must not be empty" % field)
    if len(v) > max_len:
        raise ValueError("%s is longer than %d characters" % (field, max_len))
    return v


def check_choice(field, value, allowed):
    """``value`` if it is one of ``allowed``, else ValueError."""
    if value not in allowed:
        raise ValueError("invalid %s %r; expected one of: %s"
                         % (field, value, ", ".join(allowed)))
    return value


def dump_json(field, value, max_bytes=MAX_JSON):
    """``value`` as compact, key-sorted JSON text of at most ``max_bytes``
    UTF-8 bytes. ValueError if it can't be encoded (NaN, sets, ...) or is
    too large."""
    try:
        text = json.dumps(value, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as e:
        raise ValueError("%s is not JSON-serialisable: %s" % (field, e)) \
            from None
    size = len(text.encode("utf-8"))
    if size > max_bytes:
        raise ValueError("%s is too large (%d bytes of JSON; max %d)"
                         % (field, size, max_bytes))
    return text


def load_json(raw, default):
    """Stored JSON text as a value, ``default`` if empty or invalid."""
    if not raw:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


def check_timestamp(field, value):
    """``value`` as a ``YYYY-MM-DDTHH:MM:SSZ`` UTC timestamp (the format of
    :func:`pmtool.db.now`), or ValueError."""
    from datetime import datetime
    if isinstance(value, str):
        try:
            datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
            return value
        except ValueError:
            pass
    raise ValueError("%s must be a UTC timestamp like 2026-01-31T09:00:00Z,"
                     " got %r" % (field, value))


def check_id(field, value):
    """A positive int id (digit strings accepted), or ValueError."""
    if isinstance(value, bool):
        value = None
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value)
    if not isinstance(value, int) or value < 1:
        raise ValueError("%s must be a positive integer, got %r"
                         % (field, value))
    return value


def require_project(conn, project):
    """``project`` if it exists, else KeyError."""
    if not project or db.get_project(conn, project) is None:
        raise KeyError("unknown project %r" % (project,))
    return project


def require_task(conn, project, slug):
    """The task dict for ``project``/``slug``, else KeyError."""
    require_project(conn, project)
    t = db.get_task(conn, project, slug)
    if t is None:
        raise KeyError("no task %r in project %r" % (slug, project))
    return t


def preview(text, n=120):
    """The first ``n`` characters of ``text`` on one line, for event data."""
    s = " ".join(str(text).split())
    return s if len(s) <= n else s[:n - 1] + "…"
