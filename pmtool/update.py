"""``pm update``: move the install to the newest released version.

The install is ``~/.skillpm/app``, a link to a git checkout
(``install.sh``). A release is an annotated ``vX.Y.Z`` tag on ``origin``
(``scripts/release.py``, docs/releasing.md). :func:`run` finds the newest
one and switches the checkout to it; docs/releasing.md, "Updating an
install", says it for people.

How it decides, in order (each refusal before anything is written):

1. The home resolves (an unfinished ``pm home migrate`` refuses, as for
   every command) and its app link (:func:`pmtool.home.app_link`) is a
   link to the top of a git checkout.
2. The running ``pmtool`` is that checkout's (:mod:`pmtool.install_guard`
   asks the same question for the real home): a worktree, a copy or a
   test's code never moves an install it is not. A test's temp ``HOME``
   with a link to a temp clone runs that clone's ``bin/pm``.
3. The checkout has an ``origin``; no ``pm merge``, squad lead, ``pm
   worker`` run or request assistant is running on the home
   (:func:`pmtool.home_migrate.running_work`); git has nothing half done
   in it (:mod:`pmtool.checkout_lock`); no tracked file is changed.
4. ``git ls-remote origin`` (no terminal prompt, a timeout) lists the
   tags: only annotated ``vX.Y.Z`` tags count, compared as numbers. Then
   origin's default branch is fetched into ``refs/skillpm-update/``
   (never over local tags or branches, whole history: a shallow clone is
   unshallowed), and the newest release is the highest of those tags whose
   commit is on that branch's history (:func:`_pick`: highest first,
   stopping at the first on the branch; a commit the fetch did not bring
   is not on it, so no other tag's history is ever fetched). A higher tag
   off the branch is ignored, not refused, and the result names it
   (``ignored``: ``--check`` and the automatic update's Settings line say
   so). Then the chosen tag is fetched the same way; it must be an
   annotated tag object named as its ref, peeling to the commit
   ``ls-remote`` said, on the default branch's history (``--to`` naming a
   tag off the branch is refused here).
5. HEAD against the tag's commit: the same commit (current); HEAD
   contains it (a development checkout ahead of the release: nothing to
   update, exit 0); HEAD has commits the tag does not contain and the tag
   has commits HEAD lacks (refused: never moved or rewound); HEAD is
   behind (the update). ``--to`` may name an older release only when HEAD
   is exactly a released commit, and never past a schema migration.
6. No untracked file is where the new version adds one.

The switch, holding a lock (``<git dir>/pm-update.lock``: a second ``pm
update`` says one is running) and the checkout's busy lock (so the board
server's self-restart waits for it): a backup of the database (SQLite's
backup API, ``<home>/backups/pm-before-update-<from>-to-<to>-<time>.db``;
the newest :data:`KEEP_BACKUPS` of those are kept, and the newest
:data:`KEEP_MIGRATION_BACKUPS` taken before a schema migration, which a
``--to`` refusal names: :func:`prune_backups`),
then ``git merge --ff-only`` to exactly the tag's commit when HEAD is on
the default branch, else ``git checkout --detach``. Never a merge commit,
a rebase, a forced checkout or a reset, except to put back a switch that
failed midway (``git reset --keep`` to the old commit, which keeps any
file it would lose). Then: the record (``<home>/update.json``), the event
(:data:`EVENT_KIND`, logged last, after every check and the switch), the
host links when ``install.sh`` changed (``./install.sh`` with the hosts
that are linked now), and the board server moved to the new code in a
fresh process (:mod:`pmtool.board_refresh`, as after ``pm merge``).

The process that switched still runs the old code: it imports nothing
from ``pmtool`` after the switch (what it needs is imported first), and
``pm update`` ends that process as soon as it has printed
(``update_cli``). Code that wants an update from a long-running process
(the automatic update, task auto-update-daily) runs ``pm update --json``
in a new process: :func:`apply_in_new_process`. :func:`check` is safe in
any process: it changes nothing in the working tree.

Standard library and the ``git`` program only.
"""

import ast
import contextlib
import datetime
import json
import os
import re
import signal
import subprocess
import sys

EVENT_KIND = "app_update"
RECORD = "update.json"
LOCK = "pm-update.lock"
NS = "refs/skillpm-update/"
TAG_RE = re.compile(r"^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
VERSION_RE = re.compile(r'^__version__ = "([^"]*)"', re.M)
HOST_LINKS = ((".claude", "skills", "pm"), (".agents", "skills", "pm"),
              (".gemini", "config", "plugins", "skillpm"))
HOST_FLAGS = ("--claude", "--codex", "--antigravity")
CHANGELOG_LINES = 40
HISTORY = 20
ANCESTRY_CHECKS = 3   # then one rev-list of the default branch (_pick)
FAULT_ENV = "PM_UPDATE_FAULT"   # tests: "after_move" fails the switch
BY_ENV = "PM_UPDATE_BY"   # "auto": the automatic update ran it (the record)
KEEP_BACKUPS = 5          # pm update's own backups kept in <home>/backups
# ... and, on top of those, the newest backups taken right before a schema
# migration (update.json says which): the restore point a --to past that
# migration names. At most KEEP_BACKUPS + KEEP_MIGRATION_BACKUPS in all.
KEEP_MIGRATION_BACKUPS = 5
# Exactly the name backup_db() gives; nothing else is ever pruned.
BACKUP_RE = re.compile(r"^pm-before-update-.+-to-.+-(\d{8}T\d{6}Z)\.db$")


def _env_s(name, default):
    try:
        v = float(os.environ.get(name, ""))
    except ValueError:
        return default
    return v if v > 0 else default


FETCH_TIMEOUT_S = _env_s("PM_UPDATE_FETCH_TIMEOUT_S", 120.0)
GIT_TIMEOUT_S = 60.0


class Refused(Exception):
    """A check failed: one plain sentence; nothing was changed."""

    def __init__(self, text, **extra):
        super().__init__(text)
        self.extra = extra


# ---------------------------------------------------------------- git

def _git_env(net):
    env = dict(os.environ)
    for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
              "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR"):
        env.pop(k, None)
    # Never wait for a person: no username/password prompt, no ssh
    # passphrase or host-key question (credential helpers still work).
    env["GIT_TERMINAL_PROMPT"] = "0"
    if net:
        env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"
    return env


def _run(repo, args, timeout=GIT_TIMEOUT_S, net=False, stdin=None):
    """``(returncode, stdout, stderr)`` of ``git -C repo ARGS`` (``stdin``:
    text for its input); a timeout kills git and whatever it started (its
    own process group)."""
    cmd = ["git", "-C", repo] + list(args)
    env = _git_env(net and not _ssh_configured(repo))
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL if stdin is None
                             else subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, env=env, start_new_session=True)
    except OSError as e:
        return 127, "", "could not run git: %s" % e
    try:
        out, err = p.communicate(input=stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            os.killpg(p.pid, signal.SIGKILL)
        with contextlib.suppress(Exception):
            p.communicate(timeout=10)
        raise
    return p.returncode, out, err


def _ssh_configured(repo):
    """Whether the user set their own ssh command (kept as it is)."""
    if os.environ.get("GIT_SSH_COMMAND") or os.environ.get("GIT_SSH"):
        return True
    r = subprocess.run(["git", "-C", repo, "config", "core.sshCommand"],
                       stdin=subprocess.DEVNULL, capture_output=True,
                       text=True, timeout=GIT_TIMEOUT_S, env=_git_env(False))
    return bool(r.stdout.strip())


def _git(repo, *args):
    rc, out, err = _run(repo, args)
    if rc != 0:
        raise Refused("git %s failed in %s: %s" % (
            args[0], repo, _last_line(err or out)))
    return out.strip()


def _ok(repo, *args):
    return _run(repo, args)[0] == 0


def _last_line(text):
    """git's own words: its first ``fatal:``/``error:`` line (what went
    wrong; advice follows it), else its last line."""
    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
    for x in lines:
        if x.startswith(("fatal:", "error:")):
            return x.rstrip(".")
    return lines[-1].rstrip(".") if lines else "no message"


def _ancestor(repo, a, b):
    """Whether commit ``a`` is in ``b``'s history (``a == b`` included)."""
    return _ok(repo, "merge-base", "--is-ancestor", a, b)


def _count(repo, spec):
    return int(_git(repo, "rev-list", "--count", spec) or 0)


# ---------------------------------------------------------------- versions

def parse_tag(name):
    """``(major, minor, patch)`` of a ``vX.Y.Z`` tag, else None (another
    form, a pre-release or a leading zero)."""
    m = TAG_RE.match(name or "")
    return tuple(int(x) for x in m.groups()) if m else None


def _vstr(v):
    return "%d.%d.%d" % v if v else "?"


def _norm_tag(text):
    t = (text or "").strip()
    if t and not t.startswith("v"):
        t = "v" + t
    return t


def version_in(checkout):
    """``__version__`` from the checkout's ``pmtool/__init__.py`` on disk
    (the running code's, since :func:`run` only runs from the install)."""
    try:
        with open(os.path.join(checkout, "pmtool", "__init__.py"),
                  encoding="utf-8") as f:
            m = VERSION_RE.search(f.read())
    except OSError:
        return None
    return m.group(1) if m else None


def schema_at(repo, rev):
    """How many database migrations the code at ``rev`` has (its schema
    version), read from ``pmtool/db.py`` without running it; None when it
    can't be told."""
    rc, out, _ = _run(repo, ["show", "%s:pmtool/db.py" % rev])
    if rc != 0:
        return None
    try:
        tree = ast.parse(out)
    except (SyntaxError, ValueError):
        return None
    n = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "MIGRATIONS"
                for t in node.targets):
            n = len(node.value.elts) if isinstance(
                node.value, (ast.List, ast.Tuple)) else None
        elif isinstance(node, ast.AugAssign) and isinstance(
                node.target, ast.Name) and node.target.id == "MIGRATIONS":
            if n is None or not isinstance(node.value, (ast.List, ast.Tuple)):
                return None
            n += len(node.value.elts)
    return n


def db_schema(db_file):
    """The database's schema version (``PRAGMA user_version``, read-only),
    or None when there is no database."""
    import sqlite3
    if not os.path.exists(db_file):
        return None
    conn = sqlite3.connect("file:%s?mode=ro" % db_file, uri=True)
    try:
        return conn.execute("PRAGMA user_version").fetchone()[0]
    except sqlite3.Error:
        return None
    finally:
        conn.close()


# ---------------------------------------------------------------- the record

def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def last_update(home_dir):
    """The last update this home recorded (``{from, to, at, backup, ...}``),
    or None. For ``pm update --check`` and ``pm home status``."""
    try:
        with open(os.path.join(home_dir, RECORD), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    last = data.get("last") if isinstance(data, dict) else None
    return last if isinstance(last, dict) else None


def _history(home_dir):
    try:
        with open(os.path.join(home_dir, RECORD), encoding="utf-8") as f:
            data = json.load(f)
        hist = data.get("history")
        return hist if isinstance(hist, list) else []
    except (OSError, ValueError, AttributeError):
        return []


def _write_record(home_dir, entry):
    hist = (_history(home_dir) + [entry])[-HISTORY:]
    path = os.path.join(home_dir, RECORD)
    tmp = path + ".tmp"
    os.makedirs(home_dir, exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"last": entry, "history": hist}, f, indent=2,
                  sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def _entries(home_dir):
    """The recorded updates that took a backup, newest first."""
    return [e for e in reversed(_history(home_dir)) if isinstance(e, dict)
            and isinstance(e.get("backup"), str) and e["backup"]]


def _before_migration(entry):
    """True when ``entry``'s backup was taken right before a schema
    migration (the database's last state at the old schema)."""
    m = entry.get("migration")
    return isinstance(m, dict) and isinstance(m.get("from"), int) and \
        isinstance(m.get("to"), int) and m["to"] > m["from"]


def backup_for(home_dir, version, schema=None):
    """The backup a ``--to version`` refused past a migration can restore:
    the newest backup pm update took before leaving ``version``; else,
    with ``schema`` (the target code's), the newest one taken before a
    migration away from a schema that code opens (``migration.from <=
    schema``; prune_backups keeps those). None when neither exists."""
    entries = _entries(home_dir)
    for e in entries:
        if e.get("from") == version and os.path.isfile(e["backup"]):
            return e["backup"]
    if schema is not None:
        for e in entries:
            if _before_migration(e) and e["migration"]["from"] <= schema \
                    and os.path.isfile(e["backup"]):
                return e["backup"]
    return None


def backup_gone(home_dir, version):
    """The path of the newest backup pm update recorded taking before
    leaving ``version`` when that file is gone (pruned or removed), else
    None."""
    for e in _entries(home_dir):
        if e.get("from") == version:
            return None if os.path.isfile(e["backup"]) else e["backup"]
    return None


def backup_db(db_file, home_dir, old, new):
    """Copy the database with SQLite's backup API into ``<home>/backups/``;
    the copy's path, or None when there is no database yet."""
    import sqlite3
    if not os.path.exists(db_file):
        return None
    folder = os.path.join(home_dir, "backups")
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ")
    path = os.path.join(folder, "pm-before-update-%s-to-%s-%s.db"
                        % (old, new, stamp))
    src = sqlite3.connect("file:%s?mode=ro" % db_file, uri=True)
    try:
        dst = sqlite3.connect(path)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return path


def migration_backups(home_dir, keep=KEEP_MIGRATION_BACKUPS):
    """The file names (in ``<home>/backups/``) of the newest ``keep``
    backups update.json says were taken right before a schema migration."""
    folder = os.path.realpath(os.path.join(home_dir, "backups"))
    names = []
    for e in _entries(home_dir):
        if len(names) >= keep:
            break
        path = e["backup"]
        if _before_migration(e) and os.path.realpath(
                os.path.dirname(path)) == folder:
            n = os.path.basename(path)
            if n not in names:
                names.append(n)
    return names


def prune_backups(home_dir, keep=KEEP_BACKUPS,
                  keep_migrations=KEEP_MIGRATION_BACKUPS):
    """Keep the newest ``keep`` backups ``pm update`` made in
    ``<home>/backups/`` (``pm-before-update-<from>-to-<to>-<time>.db``,
    :data:`BACKUP_RE`, by the time in the name), and the newest
    ``keep_migrations`` of them taken right before a schema migration
    (:func:`migration_backups`: what a ``--to`` past that migration names);
    remove the other ones. Any other file (``pm project rename``'s
    ``pm-before-rename-*``, a copy you made), link or folder there is left
    alone. The removed names, oldest first."""
    folder = os.path.join(home_dir, "backups")
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    kept = set(migration_backups(home_dir, keep_migrations))
    ours = []
    for n in names:
        m = BACKUP_RE.match(n)
        p = os.path.join(folder, n)
        if m and os.path.isfile(p) and not os.path.islink(p):
            ours.append((m.group(1), n))
    ours.sort(reverse=True)
    gone = []
    for _, n in reversed(ours[max(keep, 1):]):
        if n in kept:
            continue
        with contextlib.suppress(OSError):
            os.remove(os.path.join(folder, n))
            gone.append(n)
    return gone


# ---------------------------------------------------------------- the install

def _tilde(path):
    h = os.path.expanduser("~")
    if path and h and (path == h or path.startswith(h + os.sep)):
        return "~" + path[len(h):]
    return path


def _install(env):
    """``(home resolution, app link, checkout)``; Refused when the install
    is not a link to a git checkout or this pm is not that checkout's."""
    from pmtool import home, install_guard
    res = install_guard.resolve(env)  # a migration in progress: ValueError
    app = home.app_link(env)
    if app is None:
        raise Refused(
            "%s is not a link to a source checkout, so this is not an "
            "install pm update can move: install with ./install.sh in a "
            "clone of the repository" % _tilde(os.path.join(
                home.new_home(env), home.APP_LINK)))
    checkout = os.path.realpath(app)
    if not os.path.isdir(checkout):
        raise Refused("%s points at %s, which does not exist: run "
                      "./install.sh in the checkout you use"
                      % (_tilde(app), checkout))
    rc, top, _ = _run(checkout, ["rev-parse", "--show-toplevel"])
    if rc != 0 or not top.strip() or not install_guard._same(
            top.strip(), checkout):
        raise Refused("%s points at %s, which is not the top of a git "
                      "checkout: pm update only moves an install made by "
                      "./install.sh in a clone" % (_tilde(app), checkout))
    if not install_guard._same(install_guard.running_checkout(), checkout):
        raise Refused(
            "this pm runs from %s, not from the install %s points at (%s): "
            "only the installed pm updates the install (run %s update)"
            % (install_guard.running_checkout(), _tilde(app), checkout,
               os.path.join(checkout, "bin", "pm")))
    return res, app, checkout


def _origin(checkout):
    rc, url, _ = _run(checkout, ["remote", "get-url", "origin"])
    if rc != 0 or not url.strip():
        raise Refused("the install %s has no origin remote, so there is "
                      "nowhere to get a release from" % checkout)
    return url.strip()


def _busy(res, checkout, gd):
    from pmtool import checkout_lock, home_migrate
    work = home_migrate.running_work(res.home, res.db)
    if work:
        raise Refused("work is running on this install, and pm update would "
                      "change its code under it: %s; wait for it to finish "
                      "or stop it, then run pm update again" % "; ".join(work),
                      running=work)
    why = checkout_lock.unsettled(gd)
    if why:
        raise Refused("the install's checkout is busy (%s); try again when "
                      "it is done" % why)


def _local_changes(checkout):
    rc, out, err = _run(checkout, ["status", "--porcelain=v1",
                                   "--untracked-files=no"])
    if rc != 0:
        raise Refused("git status failed in %s: %s" % (checkout,
                                                      _last_line(err)))
    files = [x[3:] for x in out.splitlines() if x.strip()]
    if files:
        raise Refused(
            "the install's working tree %s has local changes (%d file%s, "
            "e.g. %s): commit or stash them first; pm update never discards "
            "work" % (checkout, len(files), "" if len(files) == 1 else "s",
                      files[0]), files=files)


def _remote_tags(checkout, url):
    """``(tags, default branch)`` from ``git ls-remote``: tags is
    ``{name: (version, tag object, commit)}``, annotated ``vX.Y.Z``
    only."""
    try:
        rc, out, err = _run(checkout, ["ls-remote", "--symref", "origin",
                                       "HEAD", "refs/tags/v*"],
                            timeout=FETCH_TIMEOUT_S, net=True)
    except subprocess.TimeoutExpired:
        raise Refused("asking origin (%s) for its releases took more than "
                      "%ds; check your network and try again; nothing was "
                      "changed" % (url, FETCH_TIMEOUT_S), fetch="timeout")
    if rc != 0:
        raise Refused(
            "could not reach origin (%s): %s. Check your network and that "
            "git can read the repository with your credentials (git -C %s "
            "fetch origin); nothing was changed"
            % (url, _last_line(err or out), checkout), fetch="failed")
    objs, peeled, default = {}, {}, None
    for line in out.splitlines():
        if line.startswith("ref: ") and line.endswith("\tHEAD"):
            ref = line[5:].split("\t")[0]
            if ref.startswith("refs/heads/"):
                default = ref[len("refs/heads/"):]
            continue
        sha, _, ref = line.partition("\t")
        if not ref.startswith("refs/tags/"):
            continue
        name = ref[len("refs/tags/"):]
        if name.endswith("^{}"):
            peeled[name[:-3]] = sha
        else:
            objs[name] = sha
    tags = {}
    for name, sha in objs.items():
        v = parse_tag(name)
        if v is not None and name in peeled:  # annotated only
            tags[name] = (v, sha, peeled[name])
    return tags, default


def _fetch(checkout, url, what, refspecs, shallow=False):
    """Fetch ``refspecs`` (into :data:`NS` only, never local tags or
    branches) from origin; ``what`` names them in a refusal."""
    args = ["fetch", "--quiet", "--no-tags", "--no-write-fetch-head"]
    if shallow:
        args.append("--unshallow")
    try:
        rc, out, err = _run(checkout, args + ["origin"] + list(refspecs),
                            timeout=FETCH_TIMEOUT_S, net=True)
    except subprocess.TimeoutExpired:
        raise Refused("fetching %s from origin (%s) took more than %ds; "
                      "check your network and try again; nothing was "
                      "changed" % (what, url, FETCH_TIMEOUT_S),
                      fetch="timeout")
    if rc != 0:
        raise Refused("could not fetch %s from origin (%s): %s; nothing "
                      "was changed" % (what, url, _last_line(err or out)),
                      fetch="failed")


def _fetch_default(checkout, url, default):
    """Origin's default branch, whole history, as ``NS + "default"``."""
    if not default:
        raise Refused("origin (%s) does not say which branch is its default "
                      "(its HEAD), so pm update can't tell which tags are "
                      "releases; nothing was changed" % url)
    shallow = _git(checkout, "rev-parse", "--is-shallow-repository") == "true"
    _fetch(checkout, url, "the branch %s" % default,
           ["+refs/heads/%s:%sdefault" % (default, NS)], shallow)


def _fetch_tag(checkout, url, name):
    _fetch(checkout, url, name, ["+refs/tags/%s:%stags/%s" % (name, NS, name)])


def off_branch_why(default):
    """Why a tag off the default branch is not a release (one clause)."""
    return ("it is not on the history of origin's default branch (%s), so it "
            "is not a release pm update installs" % default)


def _pick(checkout, tags, default):
    """``(newest, ignored)``: the highest tag whose commit is on the history
    of the fetched default branch (None when none is), and the higher ones
    that are not (``[{tag, version, why}]``, highest first). Highest first,
    stopping at the first on the branch: one ``cat-file --batch-check`` for
    which commits are here at all (the default branch's whole history was
    just fetched, so a commit that isn't here is not on it), then one
    ``merge-base --is-ancestor`` per tag that is here, until one is on the
    branch; after :data:`ANCESTRY_CHECKS` of those, one ``rev-list`` of
    the branch instead (many stray tags whose commits are here, from a
    side branch fetched into the clone, cost one call, not one each).
    Nothing more is fetched."""
    order = sorted(tags, key=lambda n: tags[n][0], reverse=True)
    rc, out, _ = _run(checkout, ["cat-file", "--batch-check"],
                      stdin="".join("%s^{commit}\n" % tags[n][2]
                                    for n in order))
    lines = out.splitlines() if rc == 0 else []
    here = set()
    if len(lines) == len(order):
        here = {tags[n][2] for n, line in zip(order, lines)
                if not line.endswith(" missing")}
    else:  # never expected: ask git one tag at a time
        here = {tags[n][2] for n in order if _ok(
            checkout, "cat-file", "-e", tags[n][2] + "^{commit}")}
    ignored, checks, history = [], 0, None
    for n in order:
        commit = tags[n][2]
        if commit in here:
            if history is None and checks >= ANCESTRY_CHECKS:
                history = set(_git(checkout, "rev-list",
                                   NS + "default").split())
            if history is not None:
                if commit in history:
                    return n, ignored
            else:
                checks += 1
                if _ancestor(checkout, commit, NS + "default"):
                    return n, ignored
        ignored.append({"tag": n, "version": _vstr(tags[n][0]),
                        "why": off_branch_why(default)})
    return None, ignored


def _verify_tag(checkout, name, obj, commit, default, newest=None):
    ref = NS + "tags/" + name
    if _git(checkout, "cat-file", "-t", ref) != "tag" or \
            _git(checkout, "rev-parse", ref) != obj:
        raise Refused("%s on origin is not the annotated release tag it "
                      "was a moment ago; nothing was changed" % name)
    head = _git(checkout, "cat-file", "tag", ref).split("\n\n", 1)[0]
    if ("\ntag %s\n" % name) not in ("\n" + head + "\n"):
        raise Refused("the tag object of %s on origin names another tag; "
                      "pm update does not install it" % name)
    if _git(checkout, "rev-parse", ref + "^{commit}") != commit:
        raise Refused("%s on origin changed while pm update read it; try "
                      "again" % name)
    if not default or not _ancestor(checkout, commit, NS + "default"):
        raise Refused("%s on origin is not on the history of origin's "
                      "default branch (%s), so it is not a release pm "
                      "update installs" % (name, default or "unknown"),
                      newest=newest)


def _message(checkout, name):
    """The tag's message (the changelog section), signature lines left
    out."""
    text = _git(checkout, "for-each-ref", "--format=%(contents)",
                NS + "tags/" + name)
    return text.split("-----BEGIN PGP SIGNATURE-----")[0].rstrip()


def _untracked_in_the_way(checkout, head, commit):
    added = _git(checkout, "diff", "--name-only", "--no-renames",
                 "--diff-filter=A", head, commit).splitlines()
    if not added:
        return None
    for path in added:
        parts = path.split("/")
        for i in range(1, len(parts) + 1):
            p = os.path.join(checkout, *parts[:i])
            if not os.path.lexists(p):
                break
            if i < len(parts) and os.path.isdir(p) and \
                    not os.path.islink(p):
                continue
            # A file (or a link) where the new version needs a file or a
            # folder: untracked, since HEAD doesn't have the path.
            if _ok(checkout, "ls-files", "--error-unmatch", "--",
                   "/".join(parts[:i])):
                break
            return "/".join(parts[:i])
    return None


def _host_flags(env, app, checkout):
    """The install.sh flags for the host links that point at this install
    now."""
    from pmtool import home
    user = home.user_home(env)
    flags = []
    for parts, flag in zip(HOST_LINKS, HOST_FLAGS):
        p = os.path.join(user, *parts)
        if not os.path.islink(p):
            continue
        dest = os.readlink(p)
        real = os.path.realpath(p)
        if dest == app or dest.startswith(app + os.sep) or \
                real == checkout or real.startswith(checkout + os.sep):
            flags.append(flag)
    return flags


# ---------------------------------------------------------------- the plan

def plan(env=None, to=None):
    """Every check, and what an update would do: a dict (see
    :func:`_result`). Raises :class:`Refused`; changes nothing in the
    working tree (the fetch writes ``refs/skillpm-update/`` and objects)."""
    env = os.environ if env is None else env
    res, app, checkout = _install(env)
    url = _origin(checkout)
    gd = _git(checkout, "rev-parse", "--absolute-git-dir")
    _busy(res, checkout, gd)
    _local_changes(checkout)
    tags, default = _remote_tags(checkout, url)
    if not tags:
        raise Refused("origin (%s) has no release yet: no annotated vX.Y.Z "
                      "tag; nothing to update to" % url, newest=None)
    _fetch_default(checkout, url, default)
    newest, ignored = _pick(checkout, tags, default)
    if newest is None:
        raise Refused("origin (%s) has no release on its default branch "
                      "(%s): its release tags (%s) are not on that branch's "
                      "history; nothing to update to" % (
                          url, default, ", ".join(i["tag"] for i in ignored)),
                      newest=None, ignored=ignored)
    if to:
        name = _norm_tag(to)
        if parse_tag(name) is None:
            raise Refused("%s is not a release name: use vX.Y.Z, e.g. %s"
                          % (to, newest))
        if name not in tags:
            raise Refused("%s is not a release tag on origin (its releases: "
                          "%s)" % (name, ", ".join(sorted(
                              tags, key=lambda n: tags[n][0]))))
    else:
        name = newest
    version, obj, commit = tags[name]
    _fetch_tag(checkout, url, name)
    _verify_tag(checkout, name, obj, commit, default, newest)
    head = _git(checkout, "rev-parse", "HEAD")
    rc, branch, _ = _run(checkout, ["symbolic-ref", "-q", "--short",
                                    "HEAD"])
    branch = branch.strip() if rc == 0 else None
    installed = version_in(checkout)
    p = {"checkout": checkout, "app": app, "origin": url,
         "home": res.home, "db": res.db, "installed": installed,
         "newest": newest, "target": name, "target_version": _vstr(version),
         "head": head, "commit": commit, "branch": branch,
         "default_branch": default, "ignored": ignored, "_gd": gd}
    released = {c for (_, _, c) in tags.values()}
    if head == commit:
        return dict(p, state="current")
    behind = _ancestor(checkout, head, commit)
    if not behind and _ancestor(checkout, commit, head):
        if not to or head not in released:
            if to:
                raise Refused(
                    "HEAD has %d commit%s that %s does not contain: this is "
                    "a development checkout; pm update never moves it back "
                    "past work that is not in a release" % _n(
                        _count(checkout, "%s..%s" % (commit, head)), name),
                    state="ahead")
            return dict(p, state="ahead", ahead=_count(
                checkout, "%s..%s" % (commit, head)))
        # --to an older release from a released commit: detached.
    elif not behind:
        raise Refused(
            "HEAD has %d commit%s that %s does not contain (a development "
            "checkout, or work not in a release): pm update never moves or "
            "rewinds it" % _n(_count(checkout, "%s..%s" % (commit, head)),
                              name), state="diverged")
    cur = parse_tag(_norm_tag(installed or ""))
    if behind and not to and cur and version < cur:
        return dict(p, state="ahead", ahead=0)
    way = _untracked_in_the_way(checkout, head, commit)
    if way:
        raise Refused("an untracked file is in the way: %s, where %s adds "
                      "a file; move it away first (pm update never "
                      "overwrites it)" % (way, name), path=way)
    new_schema = schema_at(checkout, commit)
    have = db_schema(res.db)
    migration = None
    if have is not None and new_schema is not None:
        if new_schema < have:
            backup = backup_for(res.home, _vstr(version), new_schema)
            gone = None if backup else backup_gone(res.home, _vstr(version))
            raise Refused(
                "%s's code reads database schema %d, and your database is "
                "at schema %d: older code cannot open a newer database, so "
                "pm update does not go back past that migration%s"
                % (name, new_schema, have, _backup_note(
                    _vstr(version), backup, gone)),
                schema={"database": have, "target": new_schema},
                backup=backup, backup_gone=gone)
        if new_schema > have:
            migration = {"from": have, "to": new_schema}
    how = "fast-forward" if (behind and branch and branch == default) \
        else "detach"
    changed = _blob(checkout, head, "install.sh") != \
        _blob(checkout, commit, "install.sh")
    flags = _host_flags(env, app, checkout)
    return dict(p, state="update", how=how,
                direction="forward" if behind else "back",
                migration=migration, links={"changed": changed,
                                            "flags": flags},
                changelog=_message(checkout, name))


def _backup_note(version, backup, gone):
    """The refusal's words about the backup to restore, if any."""
    if backup and "-before-update-%s-to-" % version in \
            os.path.basename(backup):
        return (" (the backup pm update took before leaving %s is %s; "
                "restoring it loses what was written since)"
                % (version, backup))
    if backup:
        return (" (%s has no backup of its own left; the newest one pm "
                "update took at a schema it opens is %s, from before a "
                "migration; restoring it loses what was written since)"
                % (version, backup))
    if gone:
        return (" (the backup pm update took before leaving %s, %s, is "
                "gone: pm keeps only its newest %d update backups and the "
                "newest %d taken before a schema migration)"
                % (version, gone, KEEP_BACKUPS, KEEP_MIGRATION_BACKUPS))
    return ""


def _blob(repo, rev, path):
    rc, out, _ = _run(repo, ["rev-parse", "-q", "--verify",
                             "%s:%s" % (rev, path)])
    return out.strip() if rc == 0 else None


def _n(count, name):
    return count, "" if count == 1 else "s", name


# ---------------------------------------------------------------- the switch

@contextlib.contextmanager
def _update_lock(gd):
    import fcntl
    path = os.path.join(gd, LOCK)
    f = open(path, "a+", encoding="utf-8")
    try:
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Refused("another pm update is running on this install; "
                          "wait for it to finish") from None
        yield
    finally:
        f.close()


def _switch(p):
    """Move the checkout; on any failure put it back and raise Refused
    saying where it is."""
    co, head, commit = p["checkout"], p["head"], p["commit"]
    if p["how"] == "fast-forward":
        args = ["merge", "--ff-only", "--quiet", "--no-stat", commit]
    else:
        args = ["checkout", "--quiet", "--detach", commit]
    rc, out, err = _run(co, args, timeout=300)
    why = None if rc == 0 else _last_line(err or out)
    if why is None and os.environ.get(FAULT_ENV) == "after_move":
        why = "a test fault after the switch (%s)" % FAULT_ENV
    if why is None:
        if _git(co, "rev-parse", "HEAD") == commit:
            drop_stale_bytecode(co, head, commit)
            return
        why = "HEAD is not at %s after the switch" % p["target"]
    back = _put_back(p)
    drop_stale_bytecode(co, head, commit)
    raise Refused("the switch to %s failed (%s); %s" % (
        p["target"], why,
        "the install is back on %s as before" % (p["installed"] or head[:12])
        if back else "the install could not be put back to %s: look at git "
        "-C %s status" % (head[:12], co)), switch="failed", restored=back)


def drop_stale_bytecode(co, old, new):
    """Remove the cached bytecode (``__pycache__/NAME.*.pyc``) of each
    ``.py`` file that differs between commits ``old`` and ``new`` in the
    checkout ``co``. Python takes a ``.pyc`` as current when its source
    has the size and the whole-second mtime it was compiled from, so a
    file switched twice within one second to a text of the same size
    (``__version__`` of two releases: ``pm update``, then ``pm update
    --to`` the one before) ran the first version's code. Never raises."""
    with contextlib.suppress(Exception):
        rc, out, _ = _run(co, ["diff", "--name-only", "-z", old, new,
                               "--", "*.py"])
        if rc != 0:
            return
        for rel in out.split("\0"):
            if not rel.endswith(".py"):
                continue
            folder, name = os.path.split(os.path.join(co, rel))
            cache = os.path.join(folder, "__pycache__")
            prefix = name[:-len(".py")] + "."
            with contextlib.suppress(OSError):
                for entry in os.listdir(cache):
                    if entry.startswith(prefix) and entry.endswith(".pyc"):
                        with contextlib.suppress(OSError):
                            os.unlink(os.path.join(cache, entry))


def _put_back(p):
    co, head, branch = p["checkout"], p["head"], p["branch"]
    now = _run(co, ["rev-parse", "HEAD"])[1].strip()
    if now != head:
        if branch:
            rc, cur, _ = _run(co, ["symbolic-ref", "-q", "--short", "HEAD"])
            if rc == 0 and cur.strip() == branch:
                _run(co, ["reset", "--quiet", "--keep", head])
            else:
                _run(co, ["checkout", "--quiet", branch])
        else:
            _run(co, ["checkout", "--quiet", "--detach", head])
    rc, cur, _ = _run(co, ["symbolic-ref", "-q", "--short", "HEAD"])
    on = cur.strip() if rc == 0 else None
    return _run(co, ["rev-parse", "HEAD"])[1].strip() == head and \
        on == branch


def _relink(p, env):
    links = p["links"]
    if not links["changed"]:
        return {"ran": False, "why": "install.sh is the same in both "
                "versions, so the host links are as they should be"}
    if not links["flags"]:
        return {"ran": False, "why": "install.sh changed, but no host link "
                "points at this install; run ./install.sh in %s to add "
                "them" % p["checkout"]}
    cmd = [os.path.join(p["checkout"], "install.sh")] + links["flags"]
    try:
        r = subprocess.run(cmd, cwd=p["checkout"], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=120,
                           env=dict(env))
    except (OSError, subprocess.SubprocessError) as e:
        return {"ran": True, "ok": False, "command": cmd, "error": str(e)}
    return {"ran": True, "ok": r.returncode == 0, "command": cmd,
            "output": (r.stdout + r.stderr).strip(),
            "error": None if r.returncode == 0 else _last_line(
                r.stderr or r.stdout)}


def _board():
    from pmtool import board_refresh
    board, err = board_refresh.refresh_fresh()
    if err:
        return {"restarted": False, "error": err}
    if board is None:
        return {"restarted": False, "running": False}
    return dict(board, running=True)


def _log(p, entry):
    from pmtool import db
    try:
        conn = db.connect(p["db"])
        try:
            db.log_event(conn, "", EVENT_KIND, None, entry)
        finally:
            conn.close()
        return None
    except Exception as e:  # noqa: BLE001 - the update is done; say it
        return str(e)


def _preload():
    """What runs after the switch, imported before it: modules imported
    later would come from the new version on disk and mix with the old
    ones in memory (kb board-server-stale-after-merge)."""
    from pmtool import board_refresh, db, text_mask  # noqa: F401
    import sqlite3  # noqa: F401
    text_mask.event_data  # noqa: B018 - loaded, not called


def apply(p, env=None):
    """Make the update ``plan`` described (state "update"). Returns the
    result dict; raises Refused (nothing changed, or put back)."""
    from pmtool import checkout_lock
    env = os.environ if env is None else env
    _preload()
    old = p["installed"] or p["head"][:12]
    with checkout_lock.busy(p["checkout"], "pm update"):
        backup = backup_db(p["db"], p["home"], old, p["target_version"])
        _switch(p)
    entry = {"from": old, "to": p["target_version"], "tag": p["target"],
             "from_commit": p["head"], "to_commit": p["commit"],
             "at": _now(), "backup": backup, "how": p["how"],
             "branch": p["branch"], "checkout": p["checkout"],
             "migration": p["migration"],
             "by": "auto" if os.environ.get(BY_ENV) == "auto" else "command"}
    _write_record(p["home"], entry)
    # After the record, so this update's own backup counts as taken before
    # a migration. Defined in this module: nothing new is imported.
    pruned = prune_backups(p["home"]) if backup else []
    links = _relink(p, env)
    board = _board()
    err = _log(p, dict(entry, links=links.get("ran", False),
                       board=board.get("restarted", False)))
    return dict(p, state="updated", backup=backup, links_result=links,
                board=board, record=entry, event_error=err,
                backups_pruned=pruned, backups_kept=KEEP_BACKUPS,
                migration_backups_kept=KEEP_MIGRATION_BACKUPS)


# ---------------------------------------------------------------- the one call

def run(env=None, to=None, check=False, dry_run=False):
    """``pm update``: the result dict (``state``: updated, update (for
    --check and --dry-run: would update), current, ahead or refused, with
    ``refused`` the sentence). Exit code: :func:`exit_code`."""
    env = os.environ if env is None else env
    try:
        if check or dry_run:
            p = plan(env, to)
        else:
            from pmtool import install_guard  # noqa: F401
            _, _, checkout = _install(env)
            gd = _git(checkout, "rev-parse", "--absolute-git-dir")
            with _update_lock(gd):
                p = plan(env, to)
                if p["state"] == "update":
                    p = apply(p, env)
    except Refused as e:
        out = {"state": "refused", "refused": str(e)}
        out.update(e.extra)
        if out.get("state") != "refused":
            out["why_state"] = out["state"]
            out["state"] = "refused"
        return _result(out, env, check, dry_run)
    return _result(p, env, check, dry_run)


def _result(p, env, check, dry_run):
    out = {k: v for k, v in p.items() if not k.startswith("_")}
    out["check"], out["dry_run"] = bool(check), bool(dry_run)
    home_dir = out.get("home")
    if home_dir is None:
        with contextlib.suppress(Exception):
            from pmtool import home
            home_dir = home.resolve(env, strict=False).home
    out["last_update"] = last_update(home_dir) if home_dir else None
    return out


def exit_code(r):
    """0: updated, would update, current or ahead; 1: refused."""
    return 1 if r.get("state") == "refused" else 0


def check(env=None, to=None):
    """``pm update --check`` as data: safe in any process (nothing in the
    working tree changes). For the automatic update."""
    return run(env, to=to, check=True)


def apply_in_new_process(timeout=900, to=None, env=None):
    """``pm update --json`` in a new process running the installed code
    (the process that switches must end right after): ``(exit code,
    result dict or None, stderr)``. For the automatic update, which passes
    ``env`` with :data:`BY_ENV` set to ``auto``."""
    from pmtool import home
    app = home.app_link()
    pm = os.path.join(os.path.realpath(app) if app else "", "bin", "pm")
    cmd = [sys.executable, pm, "--json", "update"] + (
        ["--to", to] if to else [])
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True,
                       text=True, timeout=timeout, env=env)
    try:
        data = json.loads(r.stdout)
    except ValueError:
        data = None
    return r.returncode, data, r.stderr


# ---------------------------------------------------------------- the text

def _clip(text):
    lines = (text or "").splitlines()
    if len(lines) <= CHANGELOG_LINES:
        return lines
    return lines[:CHANGELOG_LINES] + [
        "... (%d more lines: see CHANGELOG.md)" % (
            len(lines) - CHANGELOG_LINES)]


def _last_text(last):
    if not last:
        return None
    return "Last update: %s to %s, %s%s." % (
        last.get("from"), last.get("to"),
        (last.get("at") or "?").replace("T", " ").replace("Z", " UTC"),
        "; backup %s" % _tilde(last["backup"]) if last.get("backup") else "")


def text(r):
    """The human output of a :func:`run` result."""
    st = r["state"]
    lines = []
    if st == "refused":
        lines.append("pm update: refused: %s." % r["refused"].rstrip("."))
        for w in r.get("running") or ():
            lines.append("  running: %s" % w)
    elif st == "current":
        lines.append("SkillPM %s is the newest release (%s); nothing to "
                     "update." % (r["installed"], r["target"]))
    elif st == "ahead":
        lines.append("This is a development checkout ahead of %s; nothing "
                     "to update." % r["target"])
    elif st == "update":
        what = ("fast-forward %s in %s to %s" % (
            r["branch"], _tilde(r["checkout"]), r["target"])
            if r["how"] == "fast-forward" else
            "check out %s in %s, detached (HEAD is %s)" % (
                r["target"], _tilde(r["checkout"]),
                "on " + r["branch"] if r["branch"] else "detached now"))
        lines.append("Installed: %s. Newest release: %s." % (
            r["installed"], r["newest"]))
        lines.append("pm update would %s: %s to %s, %s." % (
            what, r["installed"], r["target_version"],
            "an upgrade" if r["direction"] == "forward" else
            "back to an older release"))
        lines.append("It would back up the database to %s first, and keep "
                     "the newest %d of its update backups there, and the "
                     "newest %d taken before a schema migration." % (_tilde(
                         os.path.join(r["home"], "backups",
                                      "pm-before-update-%s-to-%s-<time>.db"
                                      % (r["installed"],
                                         r["target_version"]))),
                         KEEP_BACKUPS, KEEP_MIGRATION_BACKUPS))
        lines += _after_lines(r, would=True)
        if r["dry_run"]:
            lines.append("Dry run: nothing was changed.")
    elif st == "updated":
        lines.append("Updated SkillPM from %s to %s (%s)." % (
            r["record"]["from"], r["target_version"], r["target"]))
        if r["how"] == "fast-forward":
            lines.append("%s in %s was fast-forwarded to %s." % (
                r["branch"], _tilde(r["checkout"]), r["target"]))
        else:
            lines.append(
                "The checkout %s is now detached at %s. To go back: git -C "
                "%s switch %s" % (_tilde(r["checkout"]), r["target"],
                                  r["checkout"], r["branch"] or
                                  r["default_branch"] or "main"))
        if r["backup"]:
            lines.append("Database backup: %s" % _tilde(r["backup"]))
            lines.append(_pruned_text(r.get("backups_pruned") or [],
                                      r.get("backups_kept", KEEP_BACKUPS)))
        lines += _after_lines(r, would=False)
        lr = r["links_result"]
        if lr.get("ran"):
            lines.append("Host links: install.sh changed; ran %s: %s." % (
                " ".join(["./install.sh"] + lr["command"][1:]),
                "done" if lr.get("ok") else "it failed: %s" % lr.get(
                    "error")))
        b = r["board"]
        if b.get("error"):
            lines.append("Board: %s; restart it with pm serve --ensure."
                         % b["error"])
        elif b.get("running"):
            lines.append("Board: %s (%s)." % (
                "restarted on the new code" if b.get("restarted") else
                "already on the new code", b.get("url")))
        if r.get("event_error"):
            lines.append("Note: the update was not logged: %s"
                         % r["event_error"])
        lines.append("")
        lines.append("What is new in %s:" % r["target"])
        lines += ["  " + x if x else "" for x in _clip(r["changelog"])]
    lines += ignored_lines(r)
    last = _last_text(r.get("last_update")) if st != "updated" else None
    if last and r.get("check"):
        lines.append(last)
    return "\n".join(lines)


def _pruned_text(pruned, kept):
    """The line about pm update's backups after an update (the folder is
    on the line before it)."""
    keeps = "pm keeps the newest %d and the newest %d taken before a " \
        "schema migration" % (kept, KEEP_MIGRATION_BACKUPS)
    if not pruned:
        return "Update backups: %s; none removed." % keeps
    return "Update backups: %s; removed %d older: %s." % (
        keeps, len(pruned), ", ".join(pruned))


def ignored_lines(r):
    """One line per higher tag :func:`_pick` ignored (none when a refusal
    already names them)."""
    if r.get("state") == "refused":
        return []
    return ["Ignored %s on origin: %s." % (i["tag"], i["why"])
            for i in r.get("ignored") or ()]


def _after_lines(r, would):
    out = []
    m = r.get("migration")
    if m:
        out.append("The next pm command %s the database from schema %d to "
                   "%d (it upgrades itself when it is opened; the backup is "
                   "the copy from before)." % (
                       "would upgrade" if would else "upgrades",
                       m["from"], m["to"]))
    if would:
        links = r["links"]
        if links["changed"] and links["flags"]:
            out.append("install.sh changed: it would run ./install.sh %s."
                       % " ".join(links["flags"]))
        out.append("A running board server moves to the new code.")
    return out
