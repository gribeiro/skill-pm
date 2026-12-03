"""Before and after a ``pm worker launch``: the ``codex`` runner's login
check, every runner's time limit, and the runner's own error in a failed
run's verdict (docs/spikes/mixed-model-routing.md, sections 5, 6.2 and
6.5; build task 2). Standard library only.

* **Login** (:func:`check_login`): before the claim, ``codex login
  status`` (the binary :func:`pmtool.agent_guard.which` approved, a
  20-second timeout, stdin and output on /dev/null, in an empty temp
  folder, its own session so a timeout ends all of it). It starts no
  Codex session and needs no network: it reads the saved login. Codex's
  docs say only that it exits 0 when credentials are present, so any other
  end is "not logged in" and the launch is refused before any claim,
  worktree, branch or run exists. Skipped when a key is stored for the
  model (it reaches the worker as ``CODEX_API_KEY``) or ``options.command``
  replaces the template. ``pm model test`` reports the same
  (:func:`test_codex`).
* **Time limit** (:func:`max_minutes`): ``--max-minutes N``, else the
  model's ``options.max_minutes``, else :data:`DEFAULT_MAX_MINUTES`; a
  whole number from 1 to :data:`MAX_MINUTES`. ``pmtool/worker_wrap.py
  --deadline`` enforces it on the monotonic clock (a machine asleep is
  not the worker's time).
* **The runner's own words** (:func:`last_error`): the last error line of
  the transcript, as one masked line of at most :data:`ERROR_CAP`
  characters, which the verdict quotes; for a ``codex`` run whose message
  names the run's model id the verdict ends with :data:`DISCOVER_HINT`.
* :func:`_run` is also how pmtool/codex_models.py runs ``codex debug
  models`` (the same guard, timeout, session and empty folder).
* :func:`summarize`: readable lines of a ``codex exec --json`` transcript
  (format ``codex-json``) for ``pm worker logs``.
"""

import json
import os
import re
import signal
import subprocess
import tempfile

LOGIN_TIMEOUT = 20      # seconds `codex login status` may take
VERSION_TIMEOUT = 20    # seconds `codex --version` may take
DEFAULT_MAX_MINUTES = 90
MAX_MINUTES = 1440
SECONDS_PER_MINUTE = 60  # the wrapper's --deadline (a test shortens it)
ERROR_CAP = 200         # characters of the quoted error, the ellipsis included
DISCOVER_HINT = ("run `pm model discover codex` to see the models your "
                 "Codex can use")
NOT_LOGGED_IN = ("codex is not logged in (`codex login status` %s): run "
                 "`codex login` at your terminal, or store a key with `pm "
                 "model set-key %s`")
# A plain transcript line worth quoting when no structured error is found.
_ERRORISH = re.compile(r"error|fatal|failed|denied|refused|not found|"
                       r"exception|traceback|panic", re.I)


# ---------------------------------------------------------------- login

def needs_login_check(m, kind, has_key):
    """Does a launch of model ``m`` on runner ``kind`` check the codex
    login first? Only the ``codex`` template's, and not with a stored key
    (the worker gets it as ``CODEX_API_KEY``)."""
    return kind == "codex" and not has_key and \
        (m.get("options") or {}).get("command") is None


def _run(argv, env, timeout, keep_output=False, whole=False):
    """``(returncode, first stdout line)`` of ``argv`` (an approved
    binary first), or ``(None, why)`` when it could not start or did not
    end within ``timeout`` seconds (its whole session is then killed).
    ``whole``: all of stdout instead of its first line (``codex debug
    models``, pmtool/codex_models.py)."""
    with tempfile.TemporaryDirectory(prefix="pm-codex-check-") as cwd:
        try:
            proc = subprocess.Popen(
                list(argv), cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE if keep_output else subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True,
                close_fds=True)
        except OSError as e:
            return None, "could not start: %s" % (e.strerror or e)
        try:
            out, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            proc.communicate()
            return None, "did not end within %d seconds" % timeout
        finally:
            # Anything it left behind in its session goes with it.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
    if whole:
        return proc.returncode, (out or b"").decode("utf-8", "replace")
    first = ""
    if out:
        lines = out.decode("utf-8", "replace").strip().splitlines()
        first = lines[0].strip() if lines else ""
    return proc.returncode, first


def login_status(exe, env, timeout=None):
    """``{logged_in, how}`` from ``<exe> login status``: ``how`` is
    "exited N" or why it gave no answer."""
    rc, why = _run([exe, "login", "status"], env,
                   LOGIN_TIMEOUT if timeout is None else timeout)
    if rc is None:
        return {"logged_in": False, "how": why}
    return {"logged_in": rc == 0, "how": "exited %d" % rc}


def check_login(m, exe, env):
    """Refuse (``cli.PMError``) when the codex at ``exe`` is not logged
    in; for :func:`pmtool.worker_runtime.cmd_launch`, after the agent
    guard and before the claim."""
    st = login_status(exe, env)
    if not st["logged_in"]:
        from pmtool import cli, usage_mask
        # pm's error masker reads a name like gpt-6.2-sol as generated; it
        # is a registered name, kept readable. The masker's token is the
        # name with the closing backtick (usage_mask._TOKEN keeps it).
        usage_mask.own(m["name"] + "`")
        raise cli.PMError(NOT_LOGGED_IN % (st["how"], m["name"]))


def test_codex(conn, m):
    """``pm model test`` for a model on the ``codex`` template: the
    program (path and the first line of ``codex --version``) and the
    login. Starts no session. ``{model, provider, runner, ok, codex,
    version, login, error, note}``; ``login`` is ``logged in``, ``not
    logged in`` or ``not checked``."""
    from pmtool import agent_guard, model_registry, worker_runtime
    out = {"model": m["name"], "provider": m["provider"], "runner": "codex",
           "ok": False, "codex": None, "version": None, "login": None,
           "error": None, "note": None}
    if not m["enabled"]:
        out["note"] = "model is disabled"
    name = worker_runtime.codex_bin()
    exe = agent_guard.which(name, "PM_CODEX_BIN")
    if exe is None:
        out["error"] = "the codex program is not on PATH (%s)" % name
        return out
    out["codex"] = str(exe)
    rc, first = _run([exe, "--version"], None, VERSION_TIMEOUT, True)
    out["version"] = first if rc == 0 and first else None
    if model_registry.resolve_key(conn, m["name"]):
        out.update(ok=True, login="not checked",
                   note="a key is stored for %s: pm passes it to the "
                        "worker as CODEX_API_KEY" % m["name"])
        return out
    st = login_status(exe, None)
    out["login"] = "logged in" if st["logged_in"] else "not logged in"
    out["ok"] = st["logged_in"]
    if not st["logged_in"]:
        out["error"] = NOT_LOGGED_IN % (st["how"], m["name"])
    return out


def test_lines(r):
    """``pm model test``'s text for :func:`test_codex`'s result."""
    lines = ["%s: %s" % (r["model"], "ok" if r["ok"] else "FAILED")]
    if r["codex"]:
        lines.append("  codex: %s (%s)" % (
            r["codex"], r["version"] or "codex --version gave no version"))
    if r["login"]:
        lines.append("  login: %s" % r["login"])
    if r.get("error"):
        lines.append("  error: %s" % r["error"])
    if r.get("note"):
        lines.append("  %s" % r["note"])
    return lines


# ---------------------------------------------------------------- time limit

def _whole(value):
    return isinstance(value, int) and not isinstance(value, bool) and \
        1 <= value <= MAX_MINUTES


def max_minutes(m, flag=None):
    """The run's time limit in minutes: ``flag`` (``--max-minutes``),
    else ``options.max_minutes``, else 90. ValueError when out of range."""
    if flag is not None:
        if not _whole(flag):
            raise ValueError("--max-minutes must be a whole number from 1 "
                             "to %d" % MAX_MINUTES)
        return flag
    value = (m.get("options") or {}).get("max_minutes")
    if value is None:
        return DEFAULT_MAX_MINUTES
    if not _whole(value):
        raise ValueError("model %s options.max_minutes must be a whole "
                         "number from 1 to %d" % (m["name"], MAX_MINUTES))
    return value


def deadline_seconds(minutes):
    """``worker_wrap.py --deadline`` for a limit of ``minutes``."""
    return minutes * SECONDS_PER_MINUTE


def minutes_text(minutes):
    """"90 minutes", "1 minute"."""
    return "%s minute%s" % (minutes, "" if minutes == 1 else "s")


# ---------------------------------------------------------------- the error

def _events(lines):
    for line in lines:
        s = line.strip()
        if not s.startswith("{"):
            yield None, s
            continue
        try:
            ev = json.loads(s)
        except ValueError:
            yield None, s
            continue
        yield (ev if isinstance(ev, dict) else None), s


def _message(ev, fmt):
    """The error message a parsed line carries, or None."""
    t = ev.get("type")
    if fmt == "codex-json":
        if t == "error" and isinstance(ev.get("message"), str):
            return ev["message"]
        if t == "turn.failed":
            err = ev.get("error")
            if isinstance(err, dict) and isinstance(err.get("message"), str):
                return err["message"]
            if isinstance(err, str):
                return err
    elif fmt == "stream-json":
        if t == "result" and ev.get("is_error") and \
                isinstance(ev.get("result"), str):
            return ev["result"]
    return None


def last_error(path, fmt, keys=()):
    """The last error line of transcript ``path`` (its tail), as one
    masked line of at most :data:`ERROR_CAP` characters, or None.

    ``codex-json``: the last ``error`` / ``turn.failed`` event's message;
    ``stream-json``: the last error ``result``. When there is none (or the
    format is ``text``), the last plain line that reads like an error,
    else for ``text`` the last plain line."""
    from pmtool import ref_fence, transcript_mask
    from pmtool import squad_runtime as sr
    if not path:
        return None
    found = plain = loose = None
    for ev, raw in _events(sr._tail_lines(path)):
        if ev is not None:
            msg = _message(ev, fmt)
            if msg and msg.strip():
                found = msg
        elif raw:
            loose = raw
            if _ERRORISH.search(raw):
                plain = raw
    text = found or plain or (loose if fmt == "text" else None)
    if not text:
        return None
    text = transcript_mask.mask(" ".join(text.split()), keys)
    return ref_fence.one_line(text, ERROR_CAP) or None


def names_model(message, model_id):
    """Does the quoted ``message`` name the run's ``model_id``?"""
    return bool(message and model_id and model_id in message)


# ---------------------------------------------------------------- logs

def summarize(lines):
    """Readable lines for a ``codex exec --json`` transcript; a plain line
    (Codex's own stderr) is kept as it is."""
    from pmtool import run_usage
    from pmtool import squad_runtime as sr
    out = []
    for ev, raw in _events(lines):
        if ev is None:
            if raw:
                out.append(raw)
            continue
        t = ev.get("type")
        if t == "thread.started":
            out.append("thread %s" % ev.get("thread_id"))
        elif t == "turn.started":
            out.append("turn started")
        elif t == "turn.completed":
            c = run_usage.counts(ev.get("usage"))
            out.append("turn done" + (
                ": " + run_usage.tokens_text(c) if c else ""))
        elif t in ("turn.failed", "error"):
            out.append("%s %s" % ("TURN FAILED" if t == "turn.failed"
                                  else "ERROR",
                                  sr._snip(_message(ev, "codex-json") or "")))
        elif t == "item.completed":
            line = _item(ev.get("item"))
            if line:
                out.append(line)
        elif t not in ("item.started", "item.updated"):
            out.append(sr._snip(raw))
    return out


def _item(it):
    from pmtool import squad_runtime as sr
    if not isinstance(it, dict):
        return None
    kind = it.get("type")
    if kind == "agent_message":
        return "SAY %s" % sr._snip(it.get("text") or "")
    if kind == "reasoning":
        return "THINK %s" % sr._snip(it.get("text") or "", 80)
    if kind == "command_execution":
        return "RUN %s  exit %s" % (sr._snip(it.get("command") or "", 120),
                                    it.get("exit_code"))
    if kind == "file_change":
        paths = [c.get("path") for c in it.get("changes") or ()
                 if isinstance(c, dict) and c.get("path")]
        return "EDIT %s" % sr._snip(", ".join(paths) or "files", 120)
    if kind == "error":
        return "NOTE %s" % sr._snip(it.get("message") or "")
    return "ITEM %s" % kind
