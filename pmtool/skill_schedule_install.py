"""The scheduler's timer: ``pm skill schedule install``, ``stop``,
``start`` and ``uninstall``, and the timer's own tick
(docs/spikes/skill-schedules.md, section 1; docs/skill-board.md, "The
scheduler's timer").

What is installed, for the user's login only (no root service, no wake
alarm):

- macOS: ``~/Library/LaunchAgents/com.skillpm.scheduler.plist``, a
  LaunchAgent labelled ``com.skillpm.scheduler`` that runs ``PM skill
  schedule tick`` at login and at every minute (60 calendar entries, so a
  minute missed during sleep runs once on wake), loaded with ``launchctl
  enable`` and ``launchctl bootstrap`` in ``gui/UID``.
- Linux: ``~/.config/systemd/user/skillpm-scheduler.timer`` and
  ``skillpm-scheduler.service`` (a oneshot), started with ``systemctl
  --user daemon-reload`` and ``systemctl --user enable --now``.

``PM`` is the installed link ``~/.local/bin/pm``. The files are 0600 and
carry ``HOME``, ``PM_HOME``, ``PM_DB``, the installing shell's absolute
``PATH`` entries and :data:`TOKEN_ENV`, a random per-install token whose
SHA-256 digest is ``skill_scheduler.tick_token_hash``. A tick started
with that variable set is the timer's: :func:`timer_main` (reached from
``cli.main`` before the parser and plugins) dispatches only when the
token matches the stored digest, the data is the default home's and no
agent marker is set; anything else does nothing at all. ``uninstall``
clears the digest, so a timer left behind does nothing.

Who may: only the user at a terminal (``pm_gate.USER_ONLY`` refuses every
agent role; :func:`_human` refuses a process with an agent marker and one
whose input is not a terminal). ``install`` asks
:data:`QUESTION` after the access disclosure; blank declines. No flag
skips the question. These checks govern pm's own commands; a process
with the user's access can still use launchctl or systemctl directly.

Where it may: only the supported default install (the installed app's
``~/.local/bin/pm``, pm's default home ``~/.skillpm`` and its
``pm.db``). And never a real launchctl or systemctl unless that holds for
the account's own home (the password database's, not a temporary
``HOME``): tests point :data:`FAKE_BIN_ENV` at fake programs, which pm
uses only with a temporary ``HOME`` that is not the account's
(:func:`_tool`). So a test can't register anything with the real service
manager or write the real user's LaunchAgents or systemd folders.

Lifecycle order (the stopped gate is ``timer_state``: only ``active``
dispatches timer ticks; ``starting``, ``stopped`` and ``error`` do
nothing):

- install: refuse what isn't supported or isn't ours; ask; take the lock;
  persist ``starting`` with the new digest; write the files atomically
  (an already matching install is left as it is); activate; persist
  ``active`` (``last_tick`` cleared, ``activated_at`` set). A failure
  rolls back the activation and the files this run wrote and leaves
  ``error`` with a fixed ``timer_error``.
- stop: persist ``stopped``, then disable and unload the timer.
- start: check the files are ours, persist ``starting``, activate,
  persist ``active``.
- uninstall: persist ``stopped``, stop the timer, (Linux: clean its
  state), remove exactly the files install wrote, reload, then persist
  ``absent`` with no digest. Schedules, cursors, budget and history stay.
"""

import hashlib
import hmac
import os
import sys

LABEL = "com.skillpm.scheduler"
PLIST_NAME = LABEL + ".plist"
TIMER_UNIT = "skillpm-scheduler.timer"
SERVICE_UNIT = "skillpm-scheduler.service"
TOKEN_ENV = "PM_SCHEDULER_TOKEN"
TICK_ARGV = ["skill", "schedule", "tick"]
# Tests only: a folder of fake launchctl / systemctl programs, and the
# platform to act as. Honoured only with a temporary HOME that is not the
# account's own (_test_seam).
FAKE_BIN_ENV = "PM_SCHEDULER_FAKE_BIN"
FAKE_PLATFORM_ENV = "PM_SCHEDULER_FAKE_PLATFORM"
REAL_TOOLS = {"launchctl": ("/bin/launchctl",),
              "systemctl": ("/usr/bin/systemctl", "/bin/systemctl")}
TOOL_SECONDS = 30
LOCK_NAME = "scheduler-install.lock"
FILE_MAX = 65536
TEMPLATES = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "templates", "scheduler")
HEADER = ("# Written by pm skill schedule install (install %s); "
          "pm skill schedule uninstall removes it.")
_SAFE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
            "0123456789/._+-")

QUESTION = "Install the scheduler for this login? [y/N] "
CANCELED = "Scheduler installation canceled"
INSTALLED = "Scheduler installed"
STOPPED = "Scheduler stopped"
STARTED = "Scheduler started"
REMOVED = "Scheduler removed"
UNSUPPORTED = "Automatic schedules need launchd or a systemd user manager."
NOT_INSTALLED = ("The scheduler is not installed. Install it with "
                 "pm skill schedule install.")
NOTHING_TO_REMOVE = "The scheduler is not installed. Nothing was removed."
BUSY = "Another scheduler change is running. Try again when it ends."
CHECKOUT = ("Install the scheduler with the installed pm (~/.local/bin/pm, "
            "set up by install.sh), not from a checkout.")
NO_EXECUTABLE = ("pm is not installed at ~/.local/bin/pm. Run install.sh "
                 "from your pm checkout first.")
OTHER_DATA = ("The scheduler runs only for pm's default data in ~/.skillpm. "
              "Unset PM_HOME and PM_DB (or point them there) and try again.")
XDG = ("The scheduler needs the default configuration folder ~/.config. "
       "Unset XDG_CONFIG_HOME (or point it there) and try again.")
ODD_PATH = ("The scheduler can't be installed for a path with control "
            "characters: %s")
NOT_HERE = ("pm runs launchctl and systemctl only as the installed pm, "
            "for your own login and pm's default data.")
FAKE_REFUSED = ("%s is for tests with a temporary HOME; it is ignored for "
                "your own login." % FAKE_BIN_ENV)
TTY = ("Run pm skill schedule %s yourself in a terminal: only you can "
       "change the scheduler.")
ERROR_TEXT = {
    "manager_unavailable": "the service manager for this login could not "
                           "be reached",
    "config_conflict": "a scheduler file is missing or was not written by "
                       "pm skill schedule install",
    "activation_failed": "the timer could not be started",
    "removal_failed": "the timer could not be stopped or removed",
}
SEE = {"launchd": "launchctl print gui/%(uid)d/" + LABEL,
       "systemd": "systemctl --user list-timers " + TIMER_UNIT}


class Refused(Exception):
    """A refusal or failure the CLI prints (exit 2)."""


# ---------------------------------------------------------------- who

def _human(env, command, stdin=None):
    """Only the user at a terminal: an agent marker (any role, also a host
    session's, whatever the PM gate says) or input that is not a terminal
    is refused."""
    from pmtool import hosts, plugin_trust, pm_gate
    if hosts.role_of(env) != "user" or \
            any(env.get(name) for name in plugin_trust.AGENT_ENVS):
        raise Refused(pm_gate.USER_ONLY_TEXT)
    stdin = sys.stdin if stdin is None else stdin
    try:
        tty = stdin.isatty()
    except (AttributeError, ValueError):
        tty = False
    if not tty:
        raise Refused(TTY % command)


# ---------------------------------------------------------------- where

def _account_home():
    import pwd
    return pwd.getpwuid(os.getuid()).pw_dir


def _own_login(env):
    """True when HOME is the account's own home (the password database's)."""
    from pmtool import home
    return os.path.realpath(home.user_home(env)) == \
        os.path.realpath(_account_home())


def _test_seam(env):
    """The fake tools folder (tests), or None. Refused with the account's
    own home or a HOME outside the temporary folders: fakes never write
    the real user's files."""
    fake = env.get(FAKE_BIN_ENV)
    if not fake:
        return None
    from pmtool import agent_guard, home
    if _own_login(env) or not agent_guard._inside(
            home.user_home(env), agent_guard.temp_roots(env)):
        raise Refused(FAKE_REFUSED)
    return os.path.abspath(fake)


def _installed_app(env):
    """True when pm runs from the installed app (``~/.skillpm/app``'s
    checkout), not from another checkout."""
    from pmtool import home, install_guard
    app = home.app_link(env)
    return app is not None and install_guard._app_package(app) is not None \
        and install_guard.runs_installed_app(app)


def _real_tools_allowed(env):
    from pmtool import agent_guard
    return _own_login(env) and _installed_app(env) and \
        agent_guard.temp_home(env) is None


def _tool(name, env):
    """The launchctl or systemctl to run: the fake one (tests, temporary
    HOME only) or the real one, only as the installed pm for the
    account's own home."""
    fake = _test_seam(env)
    if fake:
        return os.path.join(fake, name)
    if not _real_tools_allowed(env):
        raise Refused(NOT_HERE)
    for path in REAL_TOOLS[name]:
        if os.access(path, os.X_OK):
            return path
    raise Refused(UNSUPPORTED)


def backend_of(env):
    """``launchd``, ``systemd`` or None (unsupported)."""
    plat = sys.platform
    if _test_seam(env) and env.get(FAKE_PLATFORM_ENV):
        plat = env[FAKE_PLATFORM_ENV]
    if plat == "darwin":
        return "launchd"
    if plat.startswith("linux"):
        return "systemd"
    return None


def _odd(text):
    return any(ord(c) < 32 or ord(c) == 127 for c in text)


class Target:
    """The supported default install: who, where and which files."""

    def __init__(self, env, backend, home_dir, pm_home, db, pm, uid, files):
        self.env, self.backend, self.home, self.pm_home = env, backend, home_dir, pm_home
        self.db, self.pm, self.uid, self.files = db, pm, uid, files

    @property
    def domain(self):
        return "gui/%d" % self.uid

    @property
    def service(self):
        return "%s/%s" % (self.domain, LABEL)

    def see(self):
        return SEE[self.backend] % {"uid": self.uid}


def target(conn, env, *, need_pm=True):
    """The :class:`Target`, or :class:`Refused` for anything but the
    supported default install (section 1)."""
    from pmtool import home, images, install_guard
    backend = backend_of(env)
    if backend is None:
        raise Refused(UNSUPPORTED)
    if not _installed_app(env):
        raise Refused(CHECKOUT)
    home_dir = home.user_home(env)
    pm = os.path.join(home_dir, ".local", "bin", "pm")
    app = home.app_link(env)
    if need_pm:
        try:
            st = os.lstat(pm)
        except OSError:
            raise Refused(NO_EXECUTABLE) from None
        if st.st_uid != os.getuid() or not os.access(pm, os.X_OK) or \
                not install_guard._same(os.path.realpath(pm), os.path.join(
                    os.path.realpath(app), "bin", "pm")):
            raise Refused(NO_EXECUTABLE)
    res = install_guard.resolve(env)
    new = home.new_home(env)
    default_db = os.path.join(new, home.DB_NAME)
    if not install_guard._same(res.home, new) or \
            not install_guard._same(res.db, default_db) or \
            not os.path.isfile(default_db) or \
            not install_guard._same(images.db_file(conn), default_db):
        raise Refused(OTHER_DATA)
    for value in (home_dir, pm, new):
        if _odd(value):
            raise Refused(ODD_PATH % value.encode("unicode_escape").decode())
    if backend == "launchd":
        files = [os.path.join(home_dir, "Library", "LaunchAgents", PLIST_NAME)]
    else:
        config = os.path.join(home_dir, ".config")
        xdg = env.get("XDG_CONFIG_HOME")
        if xdg and not install_guard._same(xdg, config):
            raise Refused(XDG)
        folder = os.path.join(config, "systemd", "user")
        files = [os.path.join(folder, SERVICE_UNIT), os.path.join(folder, TIMER_UNIT)]
    t = Target(env, backend, home_dir, new, default_db, pm, os.getuid(), files)
    _tool("launchctl" if backend == "launchd" else "systemctl", env)
    return t


# ---------------------------------------------------------------- files

def digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _path_entries(env):
    out = []
    for entry in (env.get("PATH") or "").split(os.pathsep):
        if entry and os.path.isabs(entry) and not _odd(entry) and entry not in out:
            out.append(entry)
    return os.pathsep.join(out)


def service_env(t, token):
    return {"HOME": t.home, "PM_HOME": t.pm_home, "PM_DB": t.db,
            "PATH": _path_entries(t.env), TOKEN_ENV: token}


def render_plist(t, token):
    import plistlib
    return plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": [t.pm] + TICK_ARGV,
        "RunAtLoad": True,
        "StartCalendarInterval": [{"Minute": m} for m in range(60)],
        "EnvironmentVariables": service_env(t, token),
        "WorkingDirectory": t.home,
        "StandardOutPath": "/dev/null",
        "StandardErrorPath": "/dev/null",
    }, sort_keys=True)


def _unit_quote(text, dollar):
    """A double-quoted systemd value: no shell, no ``$VAR`` (ExecStart's
    ``$$``) and no ``%`` specifier (``%%``) expansion."""
    text = text.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    if dollar:
        text = text.replace("$", "$$")
    return '"%s"' % text


def _template(name, **values):
    from string import Template
    with open(os.path.join(TEMPLATES, name), encoding="utf-8") as f:
        return Template(f.read()).substitute(values)


def render_units(t, token):
    """``{service path: text, timer path: text}``."""
    header = HEADER % digest(token)
    exe = t.pm if set(t.pm) <= _SAFE else _unit_quote(t.pm, True)
    environment = "\n".join(
        "Environment=" + _unit_quote("%s=%s" % (k, v), False)
        for k, v in sorted(service_env(t, token).items()))
    service = _template(SERVICE_UNIT, header=header,
                        exec_start=" ".join([exe] + TICK_ARGV),
                        environment=environment)
    timer = _template(TIMER_UNIT, header=header)
    return {t.files[0]: service.encode("utf-8"), t.files[1]: timer.encode("utf-8")}


def render(t, token):
    """``{path: bytes}`` for every file install writes."""
    if t.backend == "launchd":
        return {t.files[0]: render_plist(t, token)}
    return render_units(t, token)


def _identity(path, data):
    """``("token", TOKEN)`` for a plist or service unit of ours in shape,
    ``("digest", DIGEST)`` for a timer unit (its header names the
    install), or None."""
    if path.endswith(".plist"):
        import plistlib
        try:
            plist = plistlib.loads(data)
        except Exception:  # noqa: BLE001 - any unreadable plist is foreign
            return None
        token = plist.get("EnvironmentVariables", {}).get(TOKEN_ENV) \
            if isinstance(plist, dict) and plist.get("Label") == LABEL and \
            isinstance(plist.get("EnvironmentVariables"), dict) else None
        return ("token", token) if isinstance(token, str) else None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    first = text.split("\n", 1)[0]
    import re
    m = re.fullmatch(re.escape(HEADER).replace(r"%s", "([0-9a-f]{64})"), first)
    if m is None:
        return None
    if path.endswith(".timer"):
        return "digest", m.group(1)
    for line in text.split("\n"):
        t = re.fullmatch(r'Environment="%s=([0-9a-f]{64})"' % TOKEN_ENV, line)
        if t and digest(t.group(1)) == m.group(1):
            return "token", t.group(1)
    return None


def classify(path, stored):
    """``("absent", None, None)``, ``("ours", token, data)`` or
    ``("foreign", why, None)`` for one destination. Ours: a regular file
    owned by this user whose token (or, for the timer unit, header) matches
    the stored digest. Links, other owners' files and anything else are
    foreign and never replaced or removed."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return "absent", None, None
    import stat
    if stat.S_ISLNK(st.st_mode):
        return "foreign", "%s is a link" % path, None
    if not stat.S_ISREG(st.st_mode):
        return "foreign", "%s is not a regular file" % path, None
    if st.st_uid != os.getuid():
        return "foreign", "%s belongs to another user" % path, None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            data = f.read(FILE_MAX + 1)
    except OSError:
        return "foreign", "%s can't be read" % path, None
    ident = _identity(path, data) if len(data) <= FILE_MAX else None
    if ident is None or stored is None:
        return "foreign", ("%s was not written by pm skill schedule install"
                           % path), None
    kind, value = ident
    have = digest(value) if kind == "token" else value
    if not hmac.compare_digest(have, stored):
        return "foreign", ("%s was not written by this install of the "
                           "scheduler" % path), None
    return "ours", value if kind == "token" else None, data


def _plan(t, stored):
    """``{path: (kind, token-or-why, data)}``; :class:`Refused` naming the
    first foreign file."""
    plan = {path: classify(path, stored) for path in t.files}
    for path, (kind, why, _) in plan.items():
        if kind == "foreign":
            raise Refused("%s. pm left it alone: move it away or remove it "
                          "yourself if it is not needed, then try again." % why)
    return plan


def _write(path, data):
    """Write ``data`` to ``path`` atomically, 0600. A new file is linked in
    (never replacing one that appeared meanwhile); a file of ours is
    replaced."""
    folder = os.path.dirname(path)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    tmp = os.path.join(folder, ".%s.tmp-%d" % (os.path.basename(path), os.getpid()))
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        if os.path.lexists(path):
            os.replace(tmp, path)
        else:
            os.link(tmp, path)  # FileExistsError: something appeared meanwhile
            os.unlink(tmp)
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)
    try:
        dfd = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


# ---------------------------------------------------------------- the manager

def _run(t, name, *args):
    """``(ok, last error line)`` of one launchctl / systemctl call."""
    import subprocess
    try:
        r = subprocess.run([_tool(name, t.env)] + list(args), env=dict(t.env),
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.PIPE, timeout=TOOL_SECONDS,
                           cwd=t.home if os.path.isdir(t.home) else None)
    except (OSError, subprocess.SubprocessError) as e:
        return False, type(e).__name__
    err = r.stderr.decode("utf-8", "replace").strip().splitlines()
    return r.returncode == 0, (err[-1][:200] if err else "exit status %d" % r.returncode)


def _launchctl(t, *args):
    return _run(t, "launchctl", *args)


def _systemctl(t, *args):
    return _run(t, "systemctl", "--user", *args)


def _manager(t):
    """Whether this login's service manager answers (macOS: the GUI
    domain)."""
    if t.backend == "launchd":
        return _launchctl(t, "print", t.domain)
    return _systemctl(t, "show-environment")


def _activate(t, reload_loaded=False):
    if t.backend == "launchd":
        ok, why = _launchctl(t, "enable", t.service)
        if not ok:
            return ok, why
        if reload_loaded:
            _launchctl(t, "bootout", t.service)  # not loaded: harmless
        ok, why = _launchctl(t, "bootstrap", t.domain, t.files[0])
        if not ok and _launchctl(t, "print", t.service)[0]:
            return True, ""  # already loaded with this file
        return ok, why
    ok, why = _systemctl(t, "daemon-reload")
    if not ok:
        return ok, why
    return _systemctl(t, "enable", "--now", TIMER_UNIT)


def _deactivate(t, units_present=True):
    """Disable and unload the timer. Already unloaded or disabled is
    harmless."""
    if t.backend == "launchd":
        ok, why = _launchctl(t, "disable", t.service)
        if not ok:
            return ok, why
        ok, why = _launchctl(t, "bootout", t.service)
        if not ok and not _launchctl(t, "print", t.service)[0]:
            return True, ""  # it was not loaded
        return ok, why
    if units_present:
        ok, why = _systemctl(t, "disable", "--now", TIMER_UNIT)
        if not ok:
            return ok, why
    return _systemctl(t, "stop", SERVICE_UNIT)


# ---------------------------------------------------------------- the row

def _row(conn):
    return conn.execute("SELECT * FROM skill_scheduler WHERE id = 1").fetchone()


def _set(conn, **fields):
    """One lifecycle update: the fields, the revision bumped, one quiet
    change per project with schedules (the board's status refreshes)."""
    from pmtool import db, skill_schedules as schedules
    with db.write_tx(conn):
        row = _row(conn)
        revision = row["revision"] + 1
        conn.execute("UPDATE skill_scheduler SET %s, revision = ? WHERE id = 1"
                     % ", ".join(k + " = ?" for k in fields),
                     (*fields.values(), revision))
        for (project,) in conn.execute(
                "SELECT DISTINCT j.project FROM skill_schedules s JOIN skill_jobs j"
                " ON j.id = s.job_id WHERE s.state <> 'removed' ORDER BY j.project"
        ).fetchall():
            schedules.log_change(conn, project, None, revision)


def _fail(conn, code, why, command, retry=None):
    """Leave the timer disarmed (``error`` with a fixed code) and say
    which lifecycle command retries."""
    _set(conn, timer_state="error", timer_error=code)
    raise Refused("Scheduler could not %s: %s (%s). Run pm skill schedule %s "
                  "to retry." % (
                      {"install": "be installed", "start": "start",
                       "stop": "stop", "uninstall": "be removed"}[command],
                      ERROR_TEXT[code], why or code, retry or command))


class _Lock:
    """The user-private advisory lock that serializes lifecycle changes."""

    def __init__(self, t):
        self.path = os.path.join(t.pm_home, LOCK_NAME)
        self.fd = None

    def __enter__(self):
        import fcntl
        os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(self.fd)
            raise Refused(BUSY) from None
        return self

    def __exit__(self, *exc):
        os.close(self.fd)


# ---------------------------------------------------------------- lifecycle

def disclosure(t):
    from pmtool import skill_schedules as schedules
    lines = ["This installs a timer for this login that runs "
             "\"%s skill schedule tick\" once a minute and once after a sleep:"
             % t.pm]
    lines += ["  " + path for path in t.files]
    lines += ["Saved jobs with an active schedule can start with the board closed.",
              schedules.ACCESS]
    return "\n".join(lines) + "\n"


def ask(t, stdin=None, out=None):
    """The disclosure, then :data:`QUESTION`; True only for y or yes."""
    stdin = sys.stdin if stdin is None else stdin
    out = sys.stderr if out is None else out
    out.write(disclosure(t))
    out.write(QUESTION)
    out.flush()
    line = stdin.readline()
    return line.strip().lower() in ("y", "yes")


def _result(conn, t, **extra):
    from pmtool import skill_schedules as schedules
    out = schedules.scheduler_status(conn)
    out.update(extra)
    return out


def install(conn, env, confirm):
    """Install and start the timer (module docstring). ``confirm(target)``
    asks the user. Returns ``(data, text)``."""
    t = target(conn, env)
    _plan(t, _row(conn)["tick_token_hash"])
    if not confirm(t):
        return {"canceled": True}, CANCELED
    with _Lock(t):
        t = target(conn, env)
        row = _row(conn)
        plan = _plan(t, row["tick_token_hash"])
        tokens = {token for kind, token, _ in plan.values()
                  if kind == "ours" and token}
        import secrets
        token = tokens.pop() if len(tokens) == 1 else secrets.token_hex(32)
        wanted = render(t, token)
        same = all(plan[p][0] == "ours" and plan[p][2] == data
                   for p, data in wanted.items())
        see = "See it with: " + t.see()
        if same and row["timer_state"] == "active" and row["backend"] == t.backend:
            return _result(conn, t, files=t.files, changed=False), \
                "\n".join([INSTALLED, "Already installed; nothing changed."] +
                          t.files + [see])
        _set(conn, timer_state="starting", backend=t.backend,
             tick_token_hash=digest(token), timer_error=None)
        written = []
        try:
            for path, data in wanted.items():
                if plan[path][0] == "ours" and plan[path][2] == data:
                    continue
                _write(path, data)
                written.append(path)
        except OSError as e:
            _remove(written)
            _fail(conn, "config_conflict", type(e).__name__, "install")
        ok, why = _manager(t)
        if not ok:
            _remove(written)
            _fail(conn, "manager_unavailable", why, "install")
        ok, why = _activate(t, reload_loaded=any(plan[p][0] == "ours" for p in written))
        if not ok:
            _deactivate(t)
            _remove(written)
            _fail(conn, "activation_failed", why, "install")
        from pmtool import skill_schedules as schedules
        _set(conn, timer_state="active", last_tick=None,
             activated_at=schedules.now(), timer_error=None)
        lines = [INSTALLED] + t.files + [see]
        if _row(conn)["paused"]:
            lines.append("All schedules are paused: resume them with "
                         "pm skill schedule resume-all.")
        return _result(conn, t, files=t.files, changed=True), "\n".join(lines)


def _remove(paths):
    for path in paths:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        except OSError:
            pass


def _installed_row(conn, t):
    row = _row(conn)
    if row["timer_state"] == "absent" or row["backend"] is None:
        raise Refused(NOT_INSTALLED)
    if row["backend"] != t.backend:
        raise Refused(UNSUPPORTED)
    return row


def stop(conn, env):
    """Persist the stopped gate, then disable and unload the timer."""
    t = target(conn, env, need_pm=False)
    _installed_row(conn, t)
    with _Lock(t):
        _installed_row(conn, t)
        _set(conn, timer_state="stopped", timer_error=None)
        ok, why = _manager(t)
        if not ok:
            _fail(conn, "manager_unavailable", why, "stop")
        ok, why = _deactivate(t)
        if not ok:
            _fail(conn, "removal_failed", why, "stop")
        return _result(conn, t), STOPPED


def start(conn, env):
    """Check the files are ours, persist starting, activate, then clear
    the gate (active, last_tick reset, activated_at set)."""
    t = target(conn, env)
    _installed_row(conn, t)
    with _Lock(t):
        row = _installed_row(conn, t)
        try:
            plan = _plan(t, row["tick_token_hash"])
        except Refused as e:
            _fail(conn, "config_conflict", str(e).split(". pm left")[0], "start",
                  "install")
        missing = [p for p, (kind, _, _) in plan.items() if kind != "ours"]
        if missing:
            _fail(conn, "config_conflict", "%s is missing" % missing[0], "start",
                  "install")
        _set(conn, timer_state="starting", timer_error=None)
        ok, why = _manager(t)
        if not ok:
            _fail(conn, "manager_unavailable", why, "start")
        ok, why = _activate(t)
        if not ok:
            _deactivate(t)
            _fail(conn, "activation_failed", why, "start")
        from pmtool import skill_schedules as schedules
        _set(conn, timer_state="active", last_tick=None,
             activated_at=schedules.now(), timer_error=None)
        lines = [STARTED, "See it with: " + t.see()]
        if _row(conn)["paused"]:
            lines.append("All schedules are paused: resume them with "
                         "pm skill schedule resume-all.")
        return _result(conn, t), "\n".join(lines)


def uninstall(conn, env):
    """Stop the timer and remove exactly the files install wrote; the
    digest is cleared, so a timer left behind does nothing. Schedules,
    cursors, budget and history stay."""
    t = target(conn, env, need_pm=False)
    row = _row(conn)
    plan = _plan(t, row["tick_token_hash"])
    present = [p for p, (kind, _, _) in plan.items() if kind == "ours"]
    if row["timer_state"] == "absent" and not present:
        return _result(conn, t, removed=[]), NOTHING_TO_REMOVE
    with _Lock(t):
        row = _row(conn)
        plan = _plan(t, row["tick_token_hash"])
        present = [p for p, (kind, _, _) in plan.items() if kind == "ours"]
        _set(conn, timer_state="stopped", timer_error=None)
        ok, why = _manager(t)
        if not ok:
            _fail(conn, "manager_unavailable", why, "uninstall")
        ok, why = _deactivate(t, units_present=bool(present))
        if not ok:
            _fail(conn, "removal_failed", why, "uninstall")
        if t.backend == "systemd":
            _systemctl(t, "clean", "--what=state", TIMER_UNIT)  # no state: harmless
        removed = []
        for path in reversed(t.files):
            if path not in present:
                continue
            try:
                os.unlink(path)
            except FileNotFoundError:
                continue
            except OSError as e:
                _fail(conn, "removal_failed", "%s: %s" % (path, type(e).__name__),
                      "uninstall")
            removed.append(path)
        if t.backend == "systemd":
            _systemctl(t, "daemon-reload")
        _set(conn, timer_state="absent", backend=None, tick_token_hash=None,
             timer_error=None, activated_at=None)
        lines = [REMOVED] + ["Removed " + p for p in removed]
        if not removed:
            lines.append("No scheduler file was left to remove.")
        lines.append("Schedules, their history and the daily allowance are kept.")
        return _result(conn, t, removed=removed), "\n".join(lines)


# ---------------------------------------------------------------- the tick

def token_matches(conn, token):
    """Whether ``token`` is the installed timer's (its digest is stored)."""
    row = conn.execute("SELECT tick_token_hash FROM skill_scheduler WHERE id = 1"
                       ).fetchone()
    stored = row[0] if row is not None else None
    return bool(token) and stored is not None and \
        hmac.compare_digest(digest(token), stored)


def timer_main(env=None):
    """The timer's tick (``cli.main``'s early hook for exactly ``skill
    schedule tick`` with :data:`TOKEN_ENV` set, before the parser and
    plugins). Dispatches only for the default home's database whose stored
    digest matches the token, with no agent marker; anything else does
    nothing, not even a heartbeat. Always exits 0 (its output goes
    nowhere)."""
    env = os.environ if env is None else env
    # Never passed on to a run the tick starts.
    token = env.pop(TOKEN_ENV, "") or ""
    try:
        from pmtool import hosts, plugin_trust
        if hosts.role_of(env) != "user" or \
                any(env.get(name) for name in plugin_trust.AGENT_ENVS):
            return 0
        if len(token) != 64:
            return 0
        from pmtool import db, home, install_guard
        res = install_guard.resolve(env)
        new = home.new_home(env)
        default_db = os.path.join(new, home.DB_NAME)
        if not install_guard._same(res.home, new) or \
                not install_guard._same(res.db, default_db) or \
                not os.path.isfile(default_db):
            return 0
        conn = db.connect(default_db)
        try:
            if not token_matches(conn, token):
                return 0
            from pmtool import skill_schedule_tick
            skill_schedule_tick.tick(conn)
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - the timer's tick never fails loudly
        return 0
    return 0
