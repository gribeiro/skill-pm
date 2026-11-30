"""Small JSON state files that several processes write and read.

A writer that goes through a fixed temp name (``path + ".tmp"``, then
rename) races every other writer of the same file: one renames the
other's half-written temp file away, and the other's rename fails with
"No such file or directory" (QA Sprint 14, the request state file;
knowledge base ``file-state-tmp-rename-race``). Here each write gets a temp
file of its own in the same folder (``mkstemp``), ``os.replace`` puts it in
place atomically, and the temp file is removed when the write fails.
Readers read only the final file and try once more on a miss or a torn
read before giving up.

Used by the squad and worker state (``squad_runtime``), the request state
(``assistant``), the board server's ``serve.json`` (``server``) and the
runner's exit file (``worker_wrap``). Standard library only: worker_wrap
runs with ``python3 -I`` and loads this file by path, not the package.
"""

import json
import os
import time

RETRY_DELAY = 0.01  # seconds before a reader's second try


def write_json(path, data, indent=2, newline=False):
    """Write ``data`` as JSON (sorted keys) to ``path`` through a temp file
    of this write's own, then ``os.replace``. Creates the folder. On any
    failure the temp file is removed and the old ``path`` is untouched."""
    import tempfile
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".",
                               suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=indent, sort_keys=True)
            if newline:
                f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_json(path):
    """The JSON value in ``path``. A miss or a torn read is tried once
    more (a writer on a filesystem without an atomic rename may be mid-way)
    when the folder exists. Raises ``FileNotFoundError`` when the file is
    missing, another ``OSError`` or ``ValueError`` when it can't be read."""
    for attempt in (0, 1):
        try:
            with open(path) as f:
                return json.load(f)
        except (OSError, ValueError):
            if attempt or not os.path.isdir(os.path.dirname(
                    os.path.abspath(path))):
                raise
            time.sleep(RETRY_DELAY)
    raise AssertionError("unreachable")  # pragma: no cover


def read_json(path):
    """The JSON object in ``path``, or ``{}`` (missing, unreadable, not an
    object)."""
    try:
        data = load_json(path)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}
