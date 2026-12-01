"""Built-in plugin ``hooks-bridge``: run Claude-Code-style ``hooks.json``
command hooks (design section 12). Not enabled by default.

Event names: ``PostEvent`` (each committed event), ``PreMerge`` (``pm
merge`` / ``pm squad integrate``) and ``PreRunStart`` (``pm run start``).
Other names (``PreToolUse``, ``Stop``, ...) are ignored with one log line,
so a file can be shared with Claude Code. A group's ``matcher`` is a
regular expression ``re.fullmatch``-ed against the event kind (``merge``,
``status``, ...; ``merge``/``integrate`` for PreMerge, ``run_start`` for
PreRunStart); missing, ``""`` or ``"*"`` matches everything. Only
``"type": "command"`` entries run.

Each command runs with ``shell=True`` in its own process group, in the repo
root (or the hooks file's directory), with JSON on stdin
(``{"hook_event_name", "project", "cwd", "event"}`` or ``..., "request"}``)
and ``PM_PROJECT``, ``PM_EVENT_KIND``, ``PM_PLUGIN_ROOT`` (the hooks file's
directory) and ``CLAUDE_PROJECT_DIR`` in the environment. Timeout: the
entry's ``timeout`` seconds (default 30 for PostEvent, 10 for Pre*, at most
120), killed when exceeded.

Exit codes as in Claude Code: 0 ok (for Pre*, stdout JSON
``{"decision": "block", "reason": ...}`` blocks); 2 blocks a Pre* with
stderr as the reason (for PostEvent it is only logged); anything else, a
timeout or a failure to start is logged and allows, unless the entry sets
``"on_error": "deny"`` (a pm extension).

Which files: only those in the ``files`` setting, each pinned by digest
(``pm hooks add PATH``); a file changed since it was added is skipped until
it is added again. A repository's hooks file is never picked up just by
existing.
"""

import hashlib
import json
import os
import re
import subprocess
import time

from pmtool.plugins import Veto

EVENT_NAMES = ("PostEvent", "PreMerge", "PreRunStart")
DEFAULT_TIMEOUT = {"PostEvent": 30.0, "PreMerge": 10.0, "PreRunStart": 10.0}
MAX_TIMEOUT = 120.0
BLOCK_EXIT = 2
MAX_FILE_BYTES = 256 * 1024
MAX_REASON = 2000
# ``pm hooks add`` refuses unless the user runs it at a terminal
# (``plugin_trust.trust_problem``: design 5, trust rule 4); tests may turn
# the whole check off. The ``files`` setting is trust-gated (stored as
# ``plugins.hooks-bridge.files``, refused by ``pm prefs``/``PUT /api/prefs``).
TRUST_CHECK = True


def file_digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _output_limit():
    try:
        from pmtool import gitops
        return gitops.OUTPUT_LIMIT
    except Exception:
        return 20000


def _kill(proc):
    try:
        from pmtool import gitops
        gitops._kill_group(proc)
    except Exception:
        try:
            proc.kill()
        except OSError:
            pass


def _text(raw):
    out = (raw or b"").decode("utf-8", errors="replace")
    limit = _output_limit()
    return out[-limit:] if len(out) > limit else out


def run_command(command, payload, cwd, env, timeout):
    """Run shell ``command`` with ``payload`` as JSON on stdin. Returns
    ``{"returncode", "stdout", "stderr", "timed_out", "error", "seconds"}``
    (``returncode`` None when it timed out or could not start)."""
    start = time.monotonic()
    out = {"returncode": None, "stdout": "", "stderr": "", "timed_out": False,
           "error": None, "seconds": 0.0}
    kw = {"start_new_session": True} if os.name == "posix" else {}
    try:
        proc = subprocess.Popen(command, shell=True, cwd=cwd, env=env,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, **kw)
    except OSError as e:
        out["error"] = "could not start: %s" % e
        return out
    data = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    try:
        so, se = proc.communicate(data, timeout=timeout)
        out["returncode"] = proc.returncode
    except subprocess.TimeoutExpired:
        _kill(proc)
        try:
            so, se = proc.communicate(timeout=5)
        except (subprocess.TimeoutExpired, ValueError, OSError):
            so, se = b"", b""
        out["timed_out"] = True
        out["error"] = "timed out after %gs and was killed" % timeout
    except BaseException:
        _kill(proc)
        proc.wait()
        raise
    out["stdout"], out["stderr"] = _text(so), _text(se)
    out["seconds"] = round(time.monotonic() - start, 3)
    return out


def matches(matcher, kind):
    """True if ``matcher`` (a regex, or None/""/"*") fullmatches ``kind``.
    ValueError for a bad regex."""
    if matcher in (None, "", "*"):
        return True
    if not isinstance(matcher, str):
        raise ValueError("matcher must be a string, got %r" % (matcher,))
    try:
        return re.fullmatch(matcher, kind) is not None
    except re.error as e:
        raise ValueError("invalid matcher %r: %s" % (matcher, e))


def _block_decision(stdout):
    """``(True, reason)`` when stdout is JSON ``{"decision": "block"}``."""
    text = stdout.strip()
    if not text.startswith("{"):
        return False, None
    try:
        obj = json.loads(text)
    except ValueError:
        return False, None
    if isinstance(obj, dict) and obj.get("decision") == "block":
        return True, str(obj.get("reason") or "")
    return False, None


def _reason(text, fallback):
    text = " ".join(str(text or "").split())
    if len(text) > MAX_REASON:
        text = text[:MAX_REASON] + "..."
    return text or fallback


class Bridge:
    def __init__(self, api):
        self.api = api
        self._warned = set()

    def log(self, message):
        self.api.log(message)

    def warn_once(self, key, message):
        if key not in self._warned:
            self._warned.add(key)
            self.log(message)

    # ------------------------------------------------------------ files

    def files(self, conn):
        """``[{"path", "digest"}]`` from the ``files`` setting (strings and
        malformed items come back with ``digest`` None)."""
        out = []
        for item in self.api.settings(conn).get("files") or []:
            if isinstance(item, str):
                out.append({"path": item, "digest": None})
            elif isinstance(item, dict) and isinstance(item.get("path"), str):
                d = item.get("digest")
                out.append({"path": item["path"],
                            "digest": d if isinstance(d, str) else None})
        return out

    def check_file(self, entry):
        """``(state, config)``: state ``ok``, ``unpinned``, ``missing``,
        ``changed`` or ``invalid: ...``; config the parsed file when ok."""
        path = entry["path"]
        if not os.path.isabs(path):
            return "invalid: not an absolute path", None
        if not entry.get("digest"):
            return "unpinned", None
        try:
            with open(path, "rb") as f:
                data = f.read(MAX_FILE_BYTES + 1)
        except OSError:
            return "missing", None
        if len(data) > MAX_FILE_BYTES:
            return "invalid: larger than %d bytes" % MAX_FILE_BYTES, None
        if file_digest(data) != entry["digest"]:
            return "changed", None
        try:
            config = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as e:
            return "invalid: not JSON: %s" % e, None
        if not isinstance(config, dict) or not isinstance(
                config.get("hooks"), dict):
            return "invalid: no \"hooks\" object", None
        return "ok", config

    def commands(self, conn, event_name, kind):
        """``[(hooks file path, entry)]`` of the command hooks for
        ``event_name`` whose matcher matches ``kind``, in file order."""
        out = []
        for entry in self.files(conn):
            path = entry["path"]
            state, config = self.check_file(entry)
            if state != "ok":
                hint = ("; run `pm hooks add %s` to trust it" % path
                        if state in ("unpinned", "changed") else "")
                self.warn_once(("file", path, state),
                               "hooks file %s skipped: %s%s"
                               % (path, state, hint))
                continue
            for name in config["hooks"]:
                if name not in EVENT_NAMES:
                    self.warn_once(("name", path, name),
                                   "hooks file %s: event %r is not used by "
                                   "pm (only %s)" % (path, name,
                                                     ", ".join(EVENT_NAMES)))
            groups = config["hooks"].get(event_name) or []
            if not isinstance(groups, list):
                self.warn_once(("groups", path, event_name),
                               "hooks file %s: %s must be a list"
                               % (path, event_name))
                continue
            for i, group in enumerate(groups):
                if not isinstance(group, dict):
                    continue
                try:
                    if not matches(group.get("matcher"), kind):
                        continue
                except ValueError as e:
                    self.warn_once(("matcher", path, event_name, i),
                                   "hooks file %s: %s: %s"
                                   % (path, event_name, e))
                    continue
                for h in group.get("hooks") or []:
                    if not isinstance(h, dict):
                        continue
                    if h.get("type") != "command" or not isinstance(
                            h.get("command"), str) or not h["command"].strip():
                        self.warn_once(("type", path, event_name, i,
                                        str(h.get("type"))),
                                       "hooks file %s: %s: only type "
                                       "\"command\" hooks with a command "
                                       "run; skipped %r"
                                       % (path, event_name, h.get("type")))
                        continue
                    out.append((path, h))
        return out

    # ------------------------------------------------------------ running

    def _cwd(self, hctx, path):
        repo = getattr(hctx, "repo", None)
        if repo is None and getattr(hctx, "context", None) == "cli":
            repo = os.getcwd()
        if repo:
            try:
                from pmtool import gitops
                root = gitops.repo_root(repo)
            except Exception:
                root = None
            if root:
                return root
            if os.path.isdir(repo):
                return repo
        return os.path.dirname(path)

    def _timeout(self, entry, event_name):
        t = entry.get("timeout")
        if isinstance(t, bool) or not isinstance(t, (int, float)) or t <= 0:
            return DEFAULT_TIMEOUT[event_name]
        return float(min(t, MAX_TIMEOUT))

    def run(self, hctx, event_name, kind, project, key, value):
        """Run every matching command; for Pre* return the first Veto."""
        for path, entry in self.commands(hctx.conn, event_name, kind):
            cwd = self._cwd(hctx, path)
            payload = {"hook_event_name": event_name, "project": project,
                       "cwd": cwd, key: value}
            env = dict(os.environ)
            env.update({"PM_PROJECT": project or "", "PM_EVENT_KIND": kind,
                        "PM_PLUGIN_ROOT": os.path.dirname(path),
                        "CLAUDE_PROJECT_DIR": cwd})
            cmd = entry["command"]
            r = run_command(cmd, payload, cwd, env,
                            self._timeout(entry, event_name))
            label = "hooks file %s: %s command %r" % (path, event_name, cmd)
            pre = event_name != "PostEvent"
            if r["error"] is not None or (r["returncode"] not in (0, BLOCK_EXIT)):
                why = r["error"] or "exited %s" % r["returncode"]
                self.log("%s failed: %s%s" % (label, why,
                                              (": " + _reason(r["stderr"], ""))
                                              if r["stderr"].strip() else ""))
                if pre and entry.get("on_error") == "deny":
                    return Veto("hooks.json command %r failed: %s" % (cmd, why))
                continue
            if r["returncode"] == BLOCK_EXIT:
                if pre:
                    return Veto(_reason(r["stderr"],
                                        "blocked by hooks.json command %r"
                                        % cmd))
                self.log("%s exited 2 (only blocks Pre* hooks)" % label)
                continue
            if pre:
                block, reason = _block_decision(r["stdout"])
                if block:
                    return Veto(_reason(reason, "blocked by hooks.json "
                                                "command %r" % cmd))
        return None

    def on_event(self, hctx, event):
        self.run(hctx, "PostEvent", event["kind"], event.get("project"),
                 "event", event)

    def before_merge(self, hctx, req):
        return self.run(hctx, "PreMerge", req.get("kind") or "merge",
                        req.get("project"), "request", req)

    def before_run_start(self, hctx, req):
        return self.run(hctx, "PreRunStart", "run_start", req.get("project"),
                        "request", req)

    # ------------------------------------------------------------ pm hooks

    def add_file(self, conn, path):
        """Pin hooks file ``path`` (made absolute) at its current digest in
        the ``files`` setting. Returns the entry. ValueError if unusable."""
        path = os.path.realpath(os.path.abspath(os.path.expanduser(path)))
        try:
            with open(path, "rb") as f:
                data = f.read(MAX_FILE_BYTES + 1)
        except OSError as e:
            raise ValueError("can't read %s: %s" % (path, e))
        if len(data) > MAX_FILE_BYTES:
            raise ValueError("%s is larger than %d bytes"
                             % (path, MAX_FILE_BYTES))
        entry = {"path": path, "digest": file_digest(data)}
        state, _ = self.check_file(entry)
        if state != "ok":
            raise ValueError("%s: %s" % (path, state))
        files = [f for f in self.files(conn) if f["path"] != path]
        files.append(entry)
        self.api.set_setting(conn, "files", files)
        return entry

    def remove_file(self, conn, path):
        """Drop ``path`` from the ``files`` setting. True if it was there."""
        full = os.path.realpath(os.path.abspath(os.path.expanduser(path)))
        files = self.files(conn)
        keep = [f for f in files if f["path"] not in (path, full)]
        if len(keep) == len(files):
            return False
        self.api.set_setting(conn, "files", keep)
        return True

    def listing(self, conn):
        return [dict(f, state=self.check_file(f)[0]) for f in self.files(conn)]

    def cmd_hooks(self, ctx, args):
        action = args.action
        if action in ("add", "remove") and not args.path:
            raise ValueError("pm hooks %s needs a PATH" % action)
        if action == "add":
            from pmtool import plugin_trust
            why = plugin_trust.trust_problem() if TRUST_CHECK else None
            if why:
                raise ValueError(
                    "pm hooks add runs the file's commands as you on every "
                    "event, so only you can do it (%s); run it yourself in "
                    "a terminal" % why)
            entry = self.add_file(ctx.conn, args.path)
            return entry, "added %s (%s)" % (entry["path"], entry["digest"])
        if action == "remove":
            from pmtool import plugin_trust
            why = plugin_trust.agent_problem() if TRUST_CHECK else None
            if why:
                # Like `pm plugin disable|remove`: turning hooks off changes
                # what runs for everyone, so it is the user's choice.
                raise ValueError(
                    "pm hooks remove stops the file's commands from running "
                    "on events, merges and run starts, so only you can do it "
                    "(%s); run it yourself in a terminal" % why)
            if not self.remove_file(ctx.conn, args.path):
                raise KeyError("%s is not in the hooks-bridge files"
                               % args.path)
            return {"removed": args.path}, "removed %s" % args.path
        files = self.listing(ctx.conn)
        text = "\n".join("%s  %s" % (f["state"], f["path"]) for f in files)
        return {"files": files}, text or "no hooks files (pm hooks add PATH)"


def setup(api):
    bridge = Bridge(api)

    def configure(p):
        p.add_argument("action", nargs="?", default="list",
                       choices=("list", "add", "remove"))
        p.add_argument("path", nargs="?", help="a hooks.json file")

    api.on_event("*", bridge.on_event, timeout=60.0)
    api.before_merge(bridge.before_merge, timeout=MAX_TIMEOUT)
    api.before_run_start(bridge.before_run_start, timeout=MAX_TIMEOUT)
    api.command("hooks", bridge.cmd_hooks,
                "list, add or remove hooks.json files run by hooks-bridge",
                configure=configure)
