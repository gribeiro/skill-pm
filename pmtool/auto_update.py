"""The automatic update: the board server keeps the install on the newest
release, about once a day, when nothing is running.

What runs it: the board server ``pm serve --ensure`` starts (the detached
one that restarts itself when its code changes, :mod:`pmtool.serve_handover`)
calls :func:`start`. A :class:`Scheduler` thread wakes every
:data:`TICK_S` seconds and, when a check is due, does what ``pm update``
does (:mod:`pmtool.update`): :func:`pmtool.update.check` in this process
(it changes nothing in the working tree), then, when a newer release
exists, :func:`pmtool.update.apply_in_new_process` (``pm update --json`` in
a new process: this process still runs the old code and must never import
a module of the new version). ``pm update`` restarts the board on the new
code through its own refresh path; open pages show their new-version
reload notice (``static/stale.js``).

The switch: the global pref ``update.auto`` (:data:`AUTO_KEY`, declared in
:data:`pmtool.prefs.GLOBAL_KEYS`), on unless it is ``false``: ``pm prefs set
update.auto false --global`` or Settings > Updates. Off means no check and
no fetch at all: the thread reads the pref and does nothing else.

When (:func:`next_after`), kept in ``<home>/auto-update.json``
(:data:`STATE_FILE`) so a restart of the server never checks again at once:

* the first check of an install comes :data:`FIRST_S` plus up to
  :data:`FIRST_JITTER_S` seconds after the switch is first seen on;
* after a check, the next one is :data:`DAY_S` later plus up to
  :data:`DAY_JITTER_S` (jitter, so many installs don't fetch in the same
  minute), whatever the result: the newest already, a development checkout
  ahead of the release (the maintainer's: never touched), local changes,
  no origin, no tags, a failed fetch or no network (git never prompts:
  ``GIT_TERMINAL_PROMPT=0``). Each is one quiet line on Settings, never an
  error and never a retry loop;
* busy (a worker, squad lead, merge or request assistant is running, git
  is half done in the checkout, or another ``pm update`` holds its lock):
  no update, and the next try is :data:`RETRY_S` plus up to
  :data:`RETRY_JITTER_S` later, until pm is idle. ``pm update``'s own busy
  refusal decides this; there is no way round it.

Two servers on one home, or a server and a person's ``pm update``, never
both update: a tick holds ``<home>/auto-update.lock`` (:data:`LOCK_FILE`,
``flock``, not waited for) and ``pm update`` holds its own lock in the
checkout's git dir. The apply runs in a non-daemon thread, so the old
server process (which hands over to the new code while ``pm update``
runs) stays until the child has finished and its result is recorded.

Not started (:func:`not_here`, said on Settings): in tests or with a
temporary ``HOME``, ``PM_HOME`` or ``PM_DB`` (unless :data:`TEMP_OK_ENV`
is ``1``, which only this feature's tests set), with
``PM_AUTO_UPDATE=0``, and when this server's code is not the installed
app (a worktree's or a clone's board never updates anything).

What it writes: the state file only. The update itself writes what ``pm
update`` writes, including its one ``app_update`` event (with ``"by":
"auto"``, from the environment :data:`BY_ENV`). A skipped check logs
nothing. After an automatic update it keeps the newest :data:`KEEP_BACKUPS`
``pm-before-update-*.db`` backups in ``<home>/backups/`` and removes older
ones of that exact name form; no other file there is ever touched.

``GET /api/auto-update`` and ``POST /api/auto-update/check`` (Check now)
are in ``pmtool/routes/auto_update.py``; the page is
``static/auto-update.js``. Standard library only.
"""

import contextlib
import datetime
import json
import os
import random
import re
import tempfile
import threading
import time

import pmtool
from pmtool import home, install_guard, prefs, update

AUTO_KEY = "update.auto"
STATE_FILE = "auto-update.json"
LOCK_FILE = "auto-update.lock"
BY_ENV = update.BY_ENV           # "auto": pm update records who ran it
OFF_ENV = "PM_AUTO_UPDATE"       # "0": never start (any environment)
TEMP_OK_ENV = "PM_AUTO_UPDATE_IN_TEMP"   # "1": tests of this feature only
KEEP_BACKUPS = 5
BACKUP_RE = re.compile(r"^pm-before-update-.+-(\d{8}T\d{6}Z)\.db$")


def _env_s(name, default):
    try:
        v = float(os.environ.get(name, ""))
    except ValueError:
        return default
    return v if v >= 0 else default


DAY_S = 24 * 3600.0
DAY_JITTER_S = 3600.0
RETRY_S = 3600.0
RETRY_JITTER_S = 600.0
FIRST_S = _env_s("PM_AUTO_UPDATE_FIRST_S", 600.0)
FIRST_JITTER_S = _env_s("PM_AUTO_UPDATE_FIRST_JITTER_S", 3000.0)
TICK_S = _env_s("PM_AUTO_UPDATE_TICK_S", 60.0) or 60.0
APPLY_TIMEOUT_S = 900

BUSY = "busy"
DAILY_KINDS = ("current", "ahead", "updated", "offline", "local_changes",
               "local_commits", "no_origin", "no_release", "not_install",
               "in_the_way", "schema", "refused", "failed", "update")


# ---------------------------------------------------------------- state

def _iso(t):
    return datetime.datetime.fromtimestamp(
        t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def state_path(home_dir):
    return os.path.join(home_dir, STATE_FILE)


def read_state(home_dir):
    """The state file as a dict ({} when missing or unreadable)."""
    try:
        with open(state_path(home_dir), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_state(home_dir, data):
    path = state_path(home_dir)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    os.makedirs(home_dir, exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def _update_state(home_dir, **changes):
    data = read_state(home_dir)
    for k, v in changes.items():
        if v is None:
            data.pop(k, None)
        else:
            data[k] = v
    write_state(home_dir, data)
    return data


@contextlib.contextmanager
def tick_lock(home_dir):
    """Yields True while this process holds the home's tick lock, False
    when another process (a second board server) holds it."""
    import fcntl
    os.makedirs(home_dir, exist_ok=True)
    f = open(os.path.join(home_dir, LOCK_FILE), "a+", encoding="utf-8")
    try:
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True
    finally:
        f.close()


# ---------------------------------------------------------------- when

def next_after(kind, now, rng=random):
    """When the next check is due after a check that ended in ``kind``:
    an hour or so when busy, else a day or so (with jitter)."""
    if kind == BUSY:
        return now + RETRY_S + rng.uniform(0, RETRY_JITTER_S)
    return now + DAY_S + rng.uniform(0, DAY_JITTER_S)


def first_due(now, rng=random):
    return now + FIRST_S + rng.uniform(0, FIRST_JITTER_S)


# ---------------------------------------------------------------- the pref

def enabled(conn):
    """Whether the switch is on: the global ``update.auto``, on unless it
    is ``false``."""
    return prefs.list_prefs(conn, "global").get(AUTO_KEY) is not False


# ---------------------------------------------------------------- where

_TEMP_ROOTS = None


def _temp_roots():
    global _TEMP_ROOTS
    if _TEMP_ROOTS is None:
        roots = {tempfile.gettempdir(), "/tmp", "/private/tmp", "/var/tmp",
                 "/var/folders", "/private/var/folders"}
        if os.environ.get("TMPDIR"):
            roots.add(os.environ["TMPDIR"])
        _TEMP_ROOTS = sorted({os.path.realpath(r).rstrip(os.sep) for r in
                              roots if r} | {r.rstrip(os.sep) for r in roots
                                             if r})
    return _TEMP_ROOTS


def _in_temp(path):
    if not path:
        return False
    real = os.path.realpath(os.path.expanduser(path))
    return any(real == r or real.startswith(r + os.sep)
               for r in _temp_roots())


def not_here(env=None):
    """Why automatic updates do not run in this process (a sentence), or
    None when they can."""
    env = os.environ if env is None else env
    if env.get(OFF_ENV, "").strip() in ("0", "no", "false", "off"):
        return ("PM_AUTO_UPDATE=0 is set in the board server's "
                "environment, so it never checks")
    if env.get(TEMP_OK_ENV) != "1" and any(
            _in_temp(env.get(k)) for k in ("HOME", "PM_HOME", "PM_DB")):
        return ("this board server runs in a test or temporary environment "
                "(a temporary HOME or data folder), so it never checks")
    app = home.app_link(env)
    if app is None:
        return ("this install has no ~/.skillpm/app link to a checkout "
                "(install.sh makes it), so there is nothing to update")
    if not install_guard._same(install_guard.running_checkout(),
                               os.path.realpath(app)):
        return ("this board runs from %s, which is not the installed app "
                "(%s), so it never updates anything; only the installed "
                "board does" % (install_guard.running_checkout(),
                                os.path.realpath(app)))
    return None


# ---------------------------------------------------------------- results

def classify(r):
    """``(kind, reason)`` for a :func:`pmtool.update.run` result: a kind
    from :data:`DAILY_KINDS` or :data:`BUSY`, and one plain sentence (then
    one more per higher release tag pm update ignored because it is not on
    origin's default branch, so Settings says why it was not installed)."""
    kind, reason = _classify(r)
    return kind, reason + ignored_note(r)


def ignored_note(r):
    """`` Ignored vX.Y.Z: not on origin's default branch (main).`` for the
    higher tags a non-refused result ignored, else ``""``."""
    ignored = [i for i in r.get("ignored") or () if isinstance(i, dict)]
    if not ignored or r.get("state") == "refused":
        return ""
    return " Ignored %s: not on origin's default branch%s." % (
        ", ".join(str(i.get("tag")) for i in ignored),
        " (%s)" % r["default_branch"] if r.get("default_branch") else "")


def _classify(r):
    st = r.get("state")
    if st == "current":
        return "current", "SkillPM %s is the newest release." % (
            r.get("installed") or "?")
    if st == "ahead":
        return "ahead", (
            "This install is a development checkout ahead of the newest "
            "release (%s), so nothing is updated: pm never moves a checkout "
            "that has work not in a release." % (r.get("target") or "?"))
    if st == "update":
        return "update", "%s is available." % (r.get("newest") or "?")
    if st == "updated":
        return "updated", "Updated from %s to %s." % (
            (r.get("record") or {}).get("from") or r.get("installed"),
            r.get("target_version"))
    text = r.get("refused") or ""
    if r.get("running") or "checkout is busy" in text or \
            "another pm update is running" in text:
        what = "; ".join(r.get("running") or ()) or text
        return BUSY, ("Work is running (%s), so pm waits and tries again in "
                      "about an hour." % what.rstrip("."))
    if r.get("fetch"):
        return "offline", (
            "Couldn't reach the repository (no network, or it needs "
            "credentials git can't use without asking). pm tries again at "
            "the next daily check.")
    if r.get("files"):
        n = len(r["files"])
        return "local_changes", (
            "This install has local changes (%d file%s), so pm does not "
            "update it." % (n, "" if n == 1 else "s"))
    if r.get("why_state") == "diverged":
        return "local_commits", ("This install has commits that are not in "
                                 "a release, so pm does not move it.")
    if r.get("path"):
        return "in_the_way", ("An untracked file is where the new version "
                              "adds one (%s), so pm does not update."
                              % r["path"])
    if r.get("schema"):
        return "schema", ("The newest release can't open this database "
                          "(it is at a newer schema), so pm does not "
                          "update.")
    if "no origin remote" in text:
        return "no_origin", ("This install has no origin remote, so there "
                             "is nowhere to get a release from.")
    if "has no release yet" in text:
        return "no_release", "The repository has no release yet."
    if "has no release on its default" in text:
        return "no_release", (
            "The repository has no release on its default branch: its "
            "release tags (%s) are not on that branch, so pm ignores them."
            % ", ".join(str(i.get("tag")) for i in r.get("ignored") or ()
                        if isinstance(i, dict)))
    if "not from the install" in text or "not a link to a source" in text \
            or "not the top of a git checkout" in text:
        return "not_install", ("This board does not run the installed app, "
                               "so it never updates anything.")
    return "refused", "pm update refused: %s." % text.rstrip(".")


# ---------------------------------------------------------------- backups

def prune_backups(home_dir, keep=KEEP_BACKUPS):
    """Keep the newest ``keep`` backups ``pm update`` made in
    ``<home>/backups/`` (``pm-before-update-<from>-to-<to>-<time>.db``, by
    the time in the name); remove the older ones. Any other file, link or
    folder there is left alone. The removed names."""
    folder = os.path.join(home_dir, "backups")
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    ours = []
    for n in names:
        m = BACKUP_RE.match(n)
        p = os.path.join(folder, n)
        if m and os.path.isfile(p) and not os.path.islink(p):
            ours.append((m.group(1), n))
    ours.sort(reverse=True)
    gone = []
    for _, n in ours[keep:]:
        with contextlib.suppress(OSError):
            os.remove(os.path.join(folder, n))
            gone.append(n)
    return gone


# ---------------------------------------------------------------- the ticks

def apply_env(environ=None):
    """The environment of the automatic ``pm update``: this server's,
    with :data:`BY_ENV` set to ``auto`` and no agent markers. The board
    server acts for the user (the switch on Settings > Updates is theirs),
    but it inherits the environment of whatever started it, often an agent
    session's (``pm serve --ensure``), and ``pm update`` is PM-only
    (:data:`pmtool.pm_gate.PM_ONLY`): with the markers left in, the update
    would be refused, or count as that session claiming the PM role."""
    from pmtool import hosts, plugin_trust
    env = dict(os.environ if environ is None else environ)
    for name in plugin_trust.AGENT_ENVS + (hosts.PARENT_ENV,):
        env.pop(name, None)
    env[BY_ENV] = "auto"
    return env


def _default_apply():
    return update.apply_in_new_process(timeout=APPLY_TIMEOUT_S,
                                       env=apply_env())


class Scheduler:
    """The timer and one check. ``clock`` (wall time, seconds), ``check``,
    ``apply`` (returns ``(rc, dict, stderr)``) and ``pref`` (returns bool)
    can be replaced by tests."""

    def __init__(self, home_dir, pref, clock=time.time, check=None,
                 apply=None, rng=None, why_not=None, blocked=False):
        self.home = home_dir
        self.pref = pref
        self.clock = clock
        self.check = check or update.check
        self.apply = apply or _default_apply
        self.rng = rng or random.Random()
        self.why_not = why_not        # set: never ticks on its own
        self.blocked = blocked        # and Check now is refused too
        self.running = False          # a check or an update is under way
        self.loop_started = False
        self.stopping = False
        self.wake = threading.Event()
        self.forced = None            # "button" when Check now asked
        self.gone = lambda: False     # the server handed over: stop
        self._lock = threading.Lock()

    # -- the loop

    def start(self):
        if self.why_not or self.loop_started:
            return
        self.loop_started = True
        threading.Thread(target=self._loop, name="pm-auto-update",
                         daemon=True).start()

    def _loop(self):
        while not self.stopping:
            self.wake.wait(TICK_S)
            self.wake.clear()
            if self.stopping or self.gone():
                return
            forced, self.forced = self.forced, None
            try:
                self.tick(forced=forced)
            except Exception as e:  # never take the server down
                with contextlib.suppress(Exception):
                    _update_state(self.home, last_error="%s: %s" % (
                        type(e).__name__, e))

    def check_now(self):
        """Check now (the Settings button): False when one runs already."""
        with self._lock:
            if self.running:
                return False
        if self.loop_started:
            self.forced = "button"
            self.wake.set()
        else:
            threading.Thread(target=self.tick, kwargs={"forced": "button"},
                             name="pm-auto-update-now",
                             daemon=True).start()
        return True

    # -- one tick

    def tick(self, forced=None, now=None):
        """One look: what it did ("off", "not due", "locked", "running",
        "applying" (another process updates), "updating" (an update was
        started) or the check's kind)."""
        with self._lock:
            if self.running:
                return "running"
            self.running = True
        out = None
        try:
            out = self._tick(forced, now)
            return out
        finally:
            if out != "updating":  # else the apply thread clears it
                with self._lock:
                    self.running = False

    def _tick(self, forced, now):
        on = bool(self.pref())
        if not forced and not on:
            return "off"            # no check, no fetch, no git at all
        now = self.clock() if now is None else now
        with tick_lock(self.home) as mine:
            if not mine:
                return "locked"
            st = self._reconcile(read_state(self.home), now)
            if st.get("applying"):
                return "applying"
            if not forced and not self._due(now, st):
                return "not due"
            try:
                r = self.check()
            except Exception as e:  # noqa: BLE001 - a skip, not a loop
                r = {"state": "refused", "refused": " ".join(
                    str(e).split()) or type(e).__name__}
            kind, reason = classify(r)
            if kind == "update" and on:
                return self._apply(r, now, forced)
            if kind == "update":
                reason += " The automatic update is off: run pm update."
            self._record(now, kind, reason, r, forced)
            return kind

    def _due(self, now, st):
        """Whether a check is due; the first time, schedules the first
        check instead (not due yet)."""
        nxt = st.get("next_check")
        if not isinstance(nxt, (int, float)):
            t = first_due(now, self.rng)
            _update_state(self.home, next_check=t, next_check_at=_iso(t))
            return False
        return now >= nxt

    def _record(self, now, kind, reason, r, forced, extra=None):
        t = next_after(kind, now, self.rng)
        last = {"t": now, "at": _iso(now), "kind": kind, "reason": reason,
                "installed": r.get("installed") or pmtool.__version__,
                "newest": r.get("newest"), "by": forced or "timer"}
        if r.get("refused"):
            last["detail"] = r["refused"]
        if r.get("ignored"):
            last["ignored"] = r["ignored"]
        if extra:
            last.update(extra)
        _update_state(self.home, last_check=last, next_check=t,
                      next_check_at=_iso(t), last_error=None)

    # -- the update

    def _apply(self, r, now, forced):
        target = r.get("target_version")
        applying = {"pid": os.getpid(), "t": now, "at": _iso(now),
                    "from": r.get("installed"), "to": target,
                    "by": forced or "timer"}
        _update_state(self.home, applying=applying)
        # Not a daemon: the server hands over to the new code while pm
        # update runs, and this process stays until the result is kept.
        th = threading.Thread(target=self._apply_run, args=(r, applying),
                              name="pm-auto-update-apply", daemon=False)
        th.start()
        return "updating"

    def _apply_run(self, r, applying):
        try:
            try:
                rc, data, err = self.apply()
            except Exception as e:  # noqa: BLE001 - kept as the result
                rc, data, err = 1, None, "%s: %s" % (type(e).__name__, e)
            self._finish(applying, rc, data, err)
        finally:
            with self._lock:
                self.running = False

    def _finish(self, applying, rc, data, err):
        now = self.clock()
        if isinstance(data, dict) and data.get("state") == "updated":
            rec = data.get("record") or {}
            done = {"from": rec.get("from"), "to": rec.get("to"),
                    "at": rec.get("at") or _iso(now),
                    "by": applying.get("by")}
            kind, reason = "updated", "Updated from %s to %s.%s" % (
                done["from"], done["to"], ignored_note(data))
            prune_backups(self.home)
            self._record(now, kind, reason, data, applying.get("by"))
            _update_state(self.home, applying=None, last_auto=done)
            return
        if isinstance(data, dict):
            kind, reason = classify(data)
        else:
            kind = "failed"
            lines = [x for x in (err or "").splitlines() if x.strip()]
            reason = "The update did not finish (%s); pm tries again at the " \
                "next daily check." % (lines[-1].strip() if lines
                                       else "exit status %s" % rc)
        self._record(now, kind, reason, data or {}, applying.get("by"))
        _update_state(self.home, applying=None)

    def _reconcile(self, st, now):
        """An ``applying`` record whose process is gone: what happened,
        from pm update's own record."""
        a = st.get("applying")
        if not isinstance(a, dict):
            return st
        pid = a.get("pid")
        if isinstance(pid, int) and pid != os.getpid() and _alive(pid):
            return st
        last = update.last_update(self.home) or {}
        if last.get("at") and last.get("at") >= a.get("at", "") and \
                last.get("to") == a.get("to"):
            done = {"from": last.get("from"), "to": last.get("to"),
                    "at": last.get("at"), "by": a.get("by")}
            prune_backups(self.home)
            self._record(now, "updated", "Updated from %s to %s." % (
                done["from"], done["to"]), {"installed": last.get("to")},
                a.get("by"))
            return _update_state(self.home, applying=None, last_auto=done)
        self._record(now, "failed", "The last update did not finish; pm "
                     "tries again at the next daily check.", {}, a.get("by"))
        return _update_state(self.home, applying=None)


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# ---------------------------------------------------------------- the server

def _server_pref(srv):
    def pref():
        conn = srv.connect()
        try:
            return enabled(conn)
        finally:
            conn.close()
    return pref


def scheduler(srv):
    """The server's :class:`Scheduler` (made on first use: a foreground
    server has one for Check now, without the timer)."""
    s = getattr(srv, "auto_update", None)
    if s is None:
        from pmtool import paths
        blocked = not_here()
        why = blocked
        if why is None and getattr(srv, "watcher", None) is None:
            why = ("this board server was started in a terminal, so it "
                   "does not check by itself; the one pm serve --ensure "
                   "starts does")
        s = Scheduler(paths.state_dir(), _server_pref(srv), why_not=why,
                      blocked=bool(blocked))
        s.gone = lambda: bool(getattr(srv, "handing_over", False))
        srv.auto_update = s
    return s


def start(srv):
    """Start the daily timer for a detached board server (``pm serve``
    calls it). Does nothing in tests, a temporary home, a checkout that is
    not the installed app, or with ``PM_AUTO_UPDATE=0``."""
    s = scheduler(srv)
    s.start()
    return s


def status(srv):
    """``GET /api/auto-update``: the switch, the installed version, the
    last check and its reason, the next check, an update under way, the
    last automatic update and the recent updates."""
    s = scheduler(srv)
    conn = srv.connect()
    try:
        on = enabled(conn)
        source = "global" if AUTO_KEY in prefs.list_prefs(
            conn, "global") else "default"
    finally:
        conn.close()
    st = read_state(s.home)
    hist = []
    for e in list(reversed(update._history(s.home)))[:5]:
        if isinstance(e, dict):
            hist.append({"from": e.get("from"), "to": e.get("to"),
                         "at": e.get("at"), "by": e.get("by") or "command"})
    applying = st.get("applying")
    if isinstance(applying, dict) and not (
            applying.get("pid") == os.getpid() or _alive(applying.get("pid"))):
        applying = None  # reconciled at the next tick
    return {"enabled": on, "source": source, "key": AUTO_KEY,
            "installed": pmtool.__version__,
            "runs_here": s.why_not is None and s.loop_started,
            "why_not": s.why_not, "can_check": not s.blocked,
            "checking": s.running,
            "applying": applying,
            "last_check": st.get("last_check"),
            "next_check": st.get("next_check_at") if on else None,
            "last_auto": st.get("last_auto"), "history": hist}
