"""The ``pm`` command line. Standard library only.

Every command handler has the signature ``handler(ctx, args)`` and returns
``(data, text)``: ``data`` is what ``--json`` prints (one JSON document) and
``text`` is the human-readable output. User errors are raised as
ValueError, KeyError, GitError or PMError; ``main`` turns them into
``pm: error: ...`` on stderr and exit code 2.

Adding a command from another module
------------------------------------
Write ``register(subparsers)`` in the module, using :func:`add_command` to
create its parser (so it accepts the global options), and name the module
``pmtool/<something>_cli.py``: every such module is found by listing the
package (``plugins()``), so no shared list needs a new line. Example::

    from pmtool import cli

    def cmd_hello(ctx, args):
        return {"ok": True}, "ok"

    def register(subparsers):
        p = cli.add_command(subparsers, "hello", cmd_hello, "say hello")
        p.add_argument("--loud", action="store_true")

``pm`` builds real parsers only for the command being run
(``pmtool.lazy_parser``): during registration a parser records what is
added to it. Use :func:`add_command`, :func:`subcommands`, ``.choices``,
``add_argument`` (and its groups), ``add_subparsers``, ``set_defaults``
and ``get_default``; anything else (``parser._actions``, ``format_help``)
still works but makes every call build every parser.
"""

import argparse
import importlib
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone

# Only what most commands need is imported here: what one command needs
# (the secret masker: text_mask, usage_mask) is imported where it is used,
# so pm --version, --help and the reading commands stay cheap
# (tests/test_startup_imports.py).
from pmtool import archive, db, gitops, lazy_parser, ranking, relations, triage
from pmtool import sprint_text
from pmtool.gitops import GitError

# Modules with a register(subparsers) that predate the ``*_cli`` naming.
_LEGACY_PLUGINS = ("pmtool.gc", "pmtool.server")


def plugins():
    """Modules whose ``register(subparsers)`` adds commands: every
    ``pmtool/*_cli.py`` plus the legacy ones, sorted by name (the order of
    ``pm --help``)."""
    pkg = os.path.dirname(os.path.abspath(__file__))
    found = {"pmtool." + n[:-3] for n in os.listdir(pkg)
             if n.endswith("_cli.py") and not n.startswith(".")}
    return sorted(found | set(_LEGACY_PLUGINS))


PLUGINS = plugins()

# Columns in standup order.
STATUS_ORDER = ("blocked", "review", "in_progress", "backlog", "done")
STATUS_LABEL = {"blocked": "Blocked", "review": "Review",
                "in_progress": "In progress", "backlog": "Backlog",
                "done": "Done"}


class PMError(Exception):
    """A user error raised by the CLI itself (e.g. no project)."""


class _UsageError(Exception):
    pass


def _colour_possible():
    """False when argparse's colours (Python 3.14+) could not show: neither
    stdout nor stderr is a terminal and neither PYTHON_COLORS=1 nor
    FORCE_COLOR is set. Then ``color=False`` gives the same text without
    importing ``_colorize`` (about 15 ms; ``pm --version`` and ``--help``
    from an agent or a test). Otherwise argparse decides, as before."""
    env = os.environ
    if env.get("FORCE_COLOR") or (env.get("PYTHON_COLORS") == "1" and
                                  not sys.flags.ignore_environment):
        return True
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None and os.isatty(stream.fileno()):
                return True
        except (AttributeError, OSError, ValueError):
            pass
    return False


# ArgumentParser(color=...) exists from Python 3.14 (its default is on).
_HAS_COLOR = sys.version_info >= (3, 14)


def _columns():
    """``shutil.get_terminal_size().columns``, without importing shutil
    (on Python 3.14+ it loads bz2, lzma and zstd: about 8 ms of CPU)."""
    try:
        columns = int(os.environ["COLUMNS"])
    except (KeyError, ValueError):
        columns = 0
    if columns <= 0:
        try:
            columns = os.get_terminal_size(sys.__stdout__.fileno()).columns
        except (AttributeError, ValueError, OSError):
            columns = 0
    return columns or 80


class _Formatter(argparse.HelpFormatter):
    """argparse's help formatter, measuring the terminal as argparse does
    (:func:`_columns`). argparse makes one for every parser and checked
    argument, so every ``pm`` call makes some."""

    def __init__(self, prog, indent_increment=2, max_help_position=24,
                 width=None):
        if width is None:
            width = _columns() - 2
        super().__init__(prog, indent_increment, max_help_position, width)


class _Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        if _HAS_COLOR and kwargs.get("color") is None:
            kwargs["color"] = _colour_possible()
        if len(args) < 6:  # formatter_class is the sixth positional
            kwargs.setdefault("formatter_class", _Formatter)
        super().__init__(*args, **kwargs)

    def error(self, message):
        # argparse repeats what was typed; a secret under a mistyped flag
        # must not reach the terminal (see pmtool.usage_mask)
        from pmtool import usage_mask
        raise _UsageError(usage_mask.clean(message,
                                           getattr(self, "_pm_argv", None)),
                          self.format_usage().strip())

    def parse_known_args(self, args=None, namespace=None):
        # the arguments as typed, so a usage error finds a value whole
        self._pm_argv = list(sys.argv[1:] if args is None else args)
        # Before Python 3.12, argparse fills an optional positional
        # (nargs="?" or "*") with nothing when an option comes between it
        # and the positional before it, so `pm comment add SLUG --author
        # worker TEXT` left TEXT "unrecognized" (bpo-15112). Give such
        # leftovers to the positionals still at their default, in order;
        # newer Pythons leave none over, so this does nothing there.
        ns, extras = super().parse_known_args(args, namespace)
        for action in self._get_positional_actions():
            if not extras or action.nargs not in ("?", "*"):
                continue
            if getattr(ns, action.dest, None) != action.default:
                continue
            take = 0
            while take < len(extras) and (extras[take] == "-" or
                                          not extras[take].startswith("-")):
                take += 1
                if action.nargs == "?":
                    break
            if take:
                vals = extras[:take]
                setattr(ns, action.dest, self._get_values(action, vals))
                extras = extras[take:]
        return ns, extras


# ---------------------------------------------------------------- context

class Context:
    """Per-invocation state: parsed globals, lazy DB connection."""

    def __init__(self, args):
        self.args = args
        self.json = bool(getattr(args, "json", False))
        self.repo = getattr(args, "repo", None) or os.getcwd()
        self._conn = None
        self._project = None
        # True when the project is a plain folder's own name (no --project,
        # no repository): a write doesn't create it (ensure_project).
        self.project_from_folder = False
        # A handler may set this to exit non-zero after printing its output
        # (``pm test`` uses 1 for failing tests; 2 stays for pm's errors).
        self.exit_code = 0

    @property
    def conn(self):
        if self._conn is None:
            self._conn = db.connect()
        return self._conn

    def close(self):
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def repo_root(self):
        """The repository's top level; in a plain folder the one sentence
        that says what is missing and the command that makes it one
        (``pmtool.no_repo.NoRepository``, a GitError)."""
        root = gitops.repo_root(self.repo)
        if root is None:
            from pmtool import no_repo
            raise no_repo.error(self.repo)
        return root

    @property
    def project(self):
        """Project name from --project, else from the repo; raises PMError."""
        if self._project is None:
            name = getattr(self.args, "project", None)
            if name is not None:
                if not name.strip():
                    raise PMError("--project must not be empty")
                self._project = name.strip()
            else:
                self._project = detect_project(self.repo)
                if not self._project and gitops.repo_root(self.repo) is None:
                    # A plain folder: its own name (never the home folder
                    # or /), as a repository's folder gives its name.
                    from pmtool import no_repo
                    self._project = no_repo.folder_project(self.repo)
                    self.project_from_folder = bool(self._project)
                if not self._project:
                    raise PMError(
                        "no project: pass --project NAME or run inside a "
                        "git repository or your project's folder (looked "
                        "at %s)" % self.repo)
        return self._project

    def require_project(self):
        """The project row; raises PMError if it is not in the DB."""
        row = db.get_project(self.conn, self.project)
        if row is None:
            if self.project_from_folder:  # a write here won't start it
                raise PMError("unknown project %r (start it here with `pm "
                              "project set`)" % self.project)
            raise PMError("unknown project %r (create it with `pm project "
                          "set` or `pm task add`)" % self.project)
        return row

    def ensure_project(self):
        """A write's project: created when it doesn't exist yet, and its
        new row returned (None when it existed). In a plain folder the
        folder's own name is never created this way: the write is refused
        with ``no_repo.stray_sentence`` (``pm project set`` and
        ``--project`` still create it; docs/plain-folders.md)."""
        if db.get_project(self.conn, self.project) is not None:
            return None
        if self.project_from_folder:
            from pmtool import no_repo
            raise no_repo.stray_error(self.repo, self.project)
        return db.upsert_project(self.conn, self.project)


def clean_project_name(text):
    out = "".join(c for c in str(text).lower() if c in
                  "abcdefghijklmnopqrstuvwxyz0123456789-_.")
    return out.strip(".") or None


# Git config key naming a repo's project when it differs from the folder
# name (``pm project rename`` sets it; ``git config pm.project NAME`` does
# the same by hand). It lives in the repo's own config, which linked
# worktrees share.
PROJECT_CONFIG = "pm.project"


def detect_project(path):
    """Project name for the git repo containing ``path``, or None.

    The repo's ``pm.project`` git config value if set (see
    :data:`PROJECT_CONFIG`), else the main work tree's directory name, so
    linked worktrees (e.g. a worker's ``.pm-worktrees/<repo>/<task>``)
    resolve to the same project either way.
    """
    root = gitops.repo_root(path)
    if root is None:
        return None
    return configured_project(root) or folder_project(root)


# A repository config file that may hold ``pm.project`` has a ``[pm]``
# section (any case); without one, git isn't asked. (``git config --local``
# doesn't follow includes, so an include can't set it either.)
_MAY_SET_PROJECT = re.compile(r"(?im)^\s*\[\s*pm\b")


def configured_project(root):
    """The repo's ``pm.project`` git config value (cleaned), or None. The
    repository's config file is read first: when it has no ``[pm]``
    section, there is no value and git isn't run."""
    common = gitops.common_dir(root)
    if common:
        try:
            with open(os.path.join(common, "config"), errors="replace") as f:
                text = f.read()
        except OSError:
            text = None
        if text is not None and not _MAY_SET_PROJECT.search(text):
            return None
    try:
        value = gitops.run_git(root, "config", "--local", "--get",
                               PROJECT_CONFIG, check=False)
    except GitError:
        return None
    return clean_project_name(value) if value else None


def folder_project(root):
    """The project name the repo's folder gives (ignoring ``pm.project``)."""
    name = os.path.basename(root)
    try:
        common = gitops.common_dir(root)
    except GitError:
        common = ""
    if common:
        common = os.path.normpath(common)
        if os.path.basename(common) == ".git":
            name = os.path.basename(os.path.dirname(common))
        else:  # bare repo: foo.git
            base = os.path.basename(common)
            name = base[:-4] if base.endswith(".git") else base
    return clean_project_name(name)


def _slug(text):
    s = db.slugify(text)
    if not s:
        raise ValueError("invalid slug %r" % (text,))
    return s


def _get_task(ctx, slug):
    slug = _slug(slug)
    t = db.get_task(ctx.conn, ctx.project, slug)
    if t is None:
        raise KeyError("no task %r in project %r" % (slug, ctx.project))
    return t


def _check_deps_exist(ctx, deps):
    missing = [d for d in deps
               if db.get_task(ctx.conn, ctx.project, _slug(d)) is None]
    if missing:
        raise ValueError("unknown dependency task(s) in project %r: %s"
                         % (ctx.project, ", ".join(missing)))


def _label_args(values):
    """Repeatable ``--label``-style values (each may be ``a,b``) as clean
    label names; ValueError (exit 2) for an invalid one."""
    out = []
    for v in values or ():
        out.extend(db.clean_label(p) for p in v.split(",") if p.strip())
    return out


def _split_deps(values):
    out = []
    for v in values or ():
        out.extend(p.strip() for p in v.split(",") if p.strip())
    return out


def _project_out(row):
    if row is None:
        return None
    d = dict(row)
    for k in db.BOOL_PROJECT_FIELDS:
        d[k] = bool(d.get(k))
    return d


def _base_branch(ctx, root):
    proj = db.get_project(ctx.conn, ctx.project) or {}
    return proj.get("base") or gitops.default_branch(root)


# ---------------------------------------------------------------- text

def fmt_task(t, status=False, sprint=False, user=None):
    """One task on one line. ``user`` False (an agent reads it; None:
    :func:`pmtool.ref_fence.for_user` decides): the title and the names
    someone wrote are quoted (:mod:`pmtool.ref_fence`); slugs, labels and
    models are checked identifiers."""
    from pmtool import ref_fence
    if user is None:
        user = ref_fence.for_user()
    name = (lambda s: s) if user else (  # noqa: E731
        lambda s: ref_fence.ident(s, user=False))
    bits = [t["owner"]]
    if status:
        bits.append(t["status"])
    if t.get("branch"):
        bits.append(name(t["branch"]))
    if t.get("depends_on"):
        bits.append("deps: " + ",".join(t["depends_on"]))
    if sprint and t.get("sprint"):
        bits.append("sprint: " + sprint_text.named(t["sprint"], user=user,
                                                     quoted=False))
    if t.get("squad"):
        bits.append("squad: " + t["squad"])
    if t.get("labels"):
        bits.append("labels: " + ",".join(t["labels"]))
    if t.get("size"):
        bits.append("size: " + name(t["size"]))
    if t.get("model"):
        bits.append("model: " + t["model"])
    bits += relations.short_bits(t)
    title = t["title"] if user else ref_fence.quote(t["title"], user=False)
    return "[%s] %s  %s  (%s)" % (t["priority"], t["slug"], title,
                                  "; ".join(bits))


def fmt_task_full(t, user=None):
    """``pm task show``'s head. An agent reads the title quoted, the names
    as identifiers or quoted, and the detail and notes inside one
    reference-data fence (:mod:`pmtool.ref_fence`)."""
    from pmtool import ref_fence
    if user is None:
        user = ref_fence.for_user()
    name = (lambda s: s) if user else (  # noqa: E731
        lambda s: ref_fence.ident(s, user=False))
    lines = ["%s  %s" % (t["slug"], ref_fence.quote(t["title"], 200,
                                                    user=user)),
             "  status: %s  priority: %s  owner: %s"
             % (t["status"], t["priority"], t["owner"])]
    if t.get("sprint"):
        lines.append("  sprint: %s" % sprint_text.named(
            t["sprint"], user=user, quoted=False))
    if t.get("branch"):
        lines.append("  branch: %s" % name(t["branch"]))
    if t.get("depends_on"):
        lines.append("  depends on: %s" % ", ".join(t["depends_on"]))
    if t.get("squad"):
        lines.append("  squad: %s" % t["squad"])
    if t.get("labels"):
        lines.append("  labels: %s" % ", ".join(t["labels"]))
    if t.get("size"):
        lines.append("  size: %s" % name(t["size"]))
    if t.get("routed_model"):  # pmtool.routing (pm task show)
        lines.append("  model: %s (%s)" % (t["routed_model"],
                                           t.get("routed_why") or
                                           t.get("routed_by")))
    elif t.get("model"):
        lines.append("  model: %s (set on this task)" % t["model"])
    lines += relations.text_lines(t)
    long = ["  %s: %s" % (k, t[k]) for k in ("detail", "notes") if t.get(k)]
    if long:
        lines.append(ref_fence.block(
            "  The task's %s" % " and ".join(
                k for k in ("detail", "notes") if t.get(k)),
            "\n".join(long), "what the user, the PM or a worker wrote",
            user=user))
    lines.append("  created: %s  updated: %s" % (t["created"], t["updated"]))
    return "\n".join(lines)


def fmt_event(e, prefix_len=0, user=None):
    """One event on one line. An agent reads the data as valid JSON with
    every non-ASCII character escaped (:func:`ref_fence.event_json`)."""
    from pmtool import ref_fence
    tid = e.get("task_id") or ""
    if prefix_len and tid:
        tid = tid[prefix_len:]
    data = ref_fence.event_json(e.get("data"), user=user)
    return "%s  #%d %-11s %s %s" % (e["ts"], e["id"], e["kind"],
                                    tid, data)


def fmt_project(p, user=None):
    """The project brief. An agent reads the goal quoted and the
    conventions inside a reference-data fence (:mod:`pmtool.ref_fence`)."""
    from pmtool import ref_fence
    if user is None:
        user = ref_fence.for_user()
    lines = ["project: %s" % p["name"]]
    for k in ("goal", "base", "test_cmd", "conventions", "max_workers",
              "worker_model"):
        if not p.get(k):
            continue
        v = p[k]
        if not user and k == "goal":
            v = ref_fence.quote(v, 300, user=False)
        elif not user and k == "base":
            v = ref_fence.ident(v, user=False)
        if not user and k == "conventions":
            lines.append(ref_fence.wrap(
                "  conventions", v, "what the user or the PM wrote"))
        else:
            lines.append("  %s: %s" % (k, v))
    if p.get("archive_after_days") is not None:
        n = p["archive_after_days"]
        lines.append("  archive done tasks after: %s" % (
            "%d day%s" % (n, "" if n == 1 else "s") if n else "never"))
    for k in db.BOOL_PROJECT_FIELDS:
        lines.append("  %s: %s" % (k, "yes" if p.get(k) else "no"))
    if p.get("test_timeout") is not None:
        from pmtool import test_timeout
        lines.append("  " + test_timeout.fmt_line(p["test_timeout"]))
    if p.get("qa") is not None:
        from pmtool import qa
        lines.append("  " + qa.fmt_settings(p["qa"]))
        if p.get("qa_budget") is not None:
            lines.append("  " + qa.fmt_budget(p["qa_budget"]))
    lines.append("  updated: %s" % p["updated"])
    return "\n".join(lines)


# ---------------------------------------------------------------- project

def cmd_project_set(ctx, args):
    from pmtool import text_mask
    if args.qa_budget is not None:
        from pmtool import qa
        refused = qa.cap_refusal()  # the user's only; before any write
        if refused:
            raise PMError(refused)
    if args.hidden is not None:
        from pmtool import project_hidden
        refused = project_hidden.refusal()  # the user's only, too
        if refused:
            raise PMError(refused)
    fields = {}
    for k in db.PROJECT_FIELDS:
        v = getattr(args, k, None)
        if v is not None:
            fields[k] = v
    writer = text_mask.cli_writer()
    before = db.get_project(ctx.conn, ctx.project)
    row = _project_out(db.upsert_project(ctx.conn, ctx.project,
                                         writer=writer, **fields))
    text_mask.cli_warn(writer, *[v for v in fields.values()
                                 if isinstance(v, str)])
    kb_page = _kb_setup(ctx, before, row)
    from pmtool import qa
    if (args.qa, args.qa_squad, args.qa_scope) != (None, None, None):
        row["qa"] = qa.configure(ctx.conn, ctx.project, enabled=args.qa,
                                 squad=args.qa_squad, scope=args.qa_scope)
    else:
        row["qa"] = qa.settings(ctx.conn, ctx.project)
    if args.qa_budget is not None:
        qa.set_budget(ctx.conn, ctx.project, _qa_budget_arg(args.qa_budget))
    row["qa_budget"] = qa.budget(ctx.conn, ctx.project)
    from pmtool import test_timeout
    if args.test_timeout is not None:
        test_timeout.set_seconds(ctx.conn, ctx.project, args.test_timeout)
    row["test_timeout"] = test_timeout.payload(ctx.conn, ctx.project)
    text = fmt_project(row)
    if row["qa"].get("created_squad"):
        text += "\ncreated QA squad %s" % row["qa"]["squad"]
    if fields.get("auto_push"):
        paused = db.push_paused(ctx.conn, ctx.project)
        if paused is not None:
            db.log_event(ctx.conn, ctx.project, "push_resumed", None,
                         {"after_event": paused["id"]})
            text += ("\nauto-push resumed (paused since event #%d)"
                     % paused["id"])
    if kb_page:
        row["kb_setup"] = kb_page
        text += "\n" + kb_page["text"]
    return row, text


def _kb_setup(ctx, before, after):
    """The knowledge base's setup page after a project write: added for a
    new project (or an empty knowledge base), refreshed when the base
    branch, test command or conventions changed (pmtool/kb_setup.py)."""
    from pmtool import kb_setup
    changed = [k for k in kb_setup.FACT_FIELDS
               if before is None or before.get(k) != after.get(k)]
    return kb_setup.after_project_write(ctx.conn, ctx.project,
                                        created=before is None,
                                        changed=changed, repo=ctx.repo)


def _qa_budget_arg(v):
    """``--qa-budget``'s value: a positive USD amount, or ``-`` (None:
    clear the cap)."""
    if v.strip() == "-":
        return None
    try:
        return float(v)
    except ValueError:
        raise ValueError("--qa-budget must be an amount in USD, or - to "
                         "clear it")


def cmd_project_show(ctx, args):
    from pmtool import qa
    row = _project_out(ctx.require_project())
    row["qa"] = qa.settings(ctx.conn, ctx.project)
    row["qa_budget"] = qa.budget(ctx.conn, ctx.project)
    from pmtool import test_timeout
    row["test_timeout"] = test_timeout.payload(ctx.conn, ctx.project)
    return row, fmt_project(row)


def cmd_project_list(ctx, args):
    from pmtool import ref_fence
    user = ref_fence.for_user()
    rows = [_project_out(r) for r in db.list_projects(ctx.conn)]
    from pmtool.project_hidden import label
    text = "\n".join("%s  %s" % (label(r), ref_fence.quote(
        r["goal"], user=user) if r.get("goal") else "")
                     for r in rows) or "no projects"
    return {"projects": rows}, text


def register_project(sub):
    p = add_command(sub, "project", None, "project brief")
    psub = p.add_subparsers(dest="project_cmd", metavar="COMMAND",
                            required=True)
    s = add_command(psub, "set", cmd_project_set,
                    "create or update the project brief")
    s.add_argument("--goal")
    s.add_argument("--base", help="base branch")
    s.add_argument("--test-cmd", dest="test_cmd")
    s.add_argument("--conventions")
    s.add_argument("--prefers-pr", dest="prefers_pr",
                   action=argparse.BooleanOptionalAction, default=None)
    s.add_argument("--auto-merge", dest="auto_merge",
                   action=argparse.BooleanOptionalAction, default=None,
                   help="merge branches that pass review without asking "
                        "(default on)")
    s.add_argument("--auto-push", dest="auto_push",
                   action=argparse.BooleanOptionalAction, default=None,
                   help="push the base branch after each `pm merge` "
                        "(default off); --auto-push also resumes pushing "
                        "after a failed push")
    s.add_argument("--test-timeout", dest="test_timeout", metavar="SECONDS",
                   help="kill the tests of pm merge, pm review, pm test and "
                        "pm squad integrate after this many whole seconds "
                        "(default 900; - goes back to it); pm test "
                        "--timeout still wins for one run")
    s.add_argument("--max-workers", dest="max_workers", type=int,
                   metavar="N", help="workers to run at once (default 6)")
    s.add_argument("--worker-model", dest="worker_model", metavar="NAME",
                   help="model for worker agents (default opus)")
    s.add_argument("--archive-after", dest="archive_after_days", type=int,
                   metavar="DAYS",
                   help="hide done tasks this many days after they were "
                        "done from pm status, pm task list and the board "
                        "(default 14; 0 = never); nothing is deleted")
    s.add_argument("--hidden", dest="hidden",
                   action=argparse.BooleanOptionalAction, default=None,
                   help="leave the project out of the board's project "
                        "picker and All projects (display only: its tasks, "
                        "runs and pm commands are untouched); only the "
                        "user, in a terminal, may change it (default off)")
    s.add_argument("--qa", dest="qa", action=argparse.BooleanOptionalAction,
                   default=None,
                   help="QA at sprint end: `pm sprint close` adds a QA task "
                        "for the QA squad (created if missing); --no-qa "
                        "stops that and keeps the squad (default off)")
    s.add_argument("--qa-squad", dest="qa_squad", metavar="NAME",
                   help="the QA squad (default qa; an existing squad is "
                        "adopted)")
    s.add_argument("--qa-scope", dest="qa_scope", nargs="+", metavar="GLOB",
                   help="the QA squad's path globs (default tests/qa/** "
                        "docs/qa/** scripts/qa/**)")
    s.add_argument("--qa-budget", dest="qa_budget", metavar="USD",
                   help="cost cap of each launch and resume of the QA "
                        "squad's lead; only the user, in a terminal, may "
                        "change it or pass a budget flag past it (default "
                        "none; - clears it)")
    add_command(psub, "show", cmd_project_show, "show the project brief")
    add_command(psub, "list", cmd_project_list, "list all projects")


# ---------------------------------------------------------------- task

def cmd_task_add(ctx, args):
    from pmtool import text_mask
    created = ctx.ensure_project()
    if created is not None:
        _kb_setup(ctx, None, created)
    deps = _split_deps(args.dep)
    _check_deps_exist(ctx, deps)
    sprint = args.sprint
    if sprint is None:
        active = db.active_sprint(ctx.conn, ctx.project)
        sprint = active["name"] if active else None
    if args.parent:
        relations.check_parent(ctx.conn, ctx.project, None, args.parent)
    f = {"title": args.title, "detail": args.detail or "",
         "priority": args.priority or "P1", "owner": args.owner or "pm",
         "labels": _label_args(args.label)}
    if args.template:  # pmtool/task_templates.py: flags win over its defaults
        from pmtool import task_templates
        f = task_templates.apply(task_templates.get(args.template, ctx.repo),
                                 args.title, args.detail, args.priority,
                                 args.owner, f["labels"])
    # source "request:<id>": filed for a request (--request N, or by its
    # assistant); pm request close N --sprint links those (request_goal).
    # source "roadmap:<id>": filed for an approved roadmap goal
    # (--roadmap ID, pmtool.roadmap_handoff).
    from pmtool.request_goal import task_source
    if args.roadmap is not None:
        if args.request is not None:
            raise ValueError("give --request or --roadmap, not both")
        from pmtool import roadmap_handoff
        source = roadmap_handoff.task_source(ctx.conn, ctx.project,
                                             args.roadmap, sprint)
    else:
        source = task_source(ctx.conn, ctx.project, args.request)
    # "insight": filed from an Insights finding (--insight ID); its own
    # key, so the source above stays (pmtool/findings_followup.py).
    # With --insight-run RUN, --insight is the key of an analyst's insight
    # in that run: the task is recorded as acted on it, in the same
    # transaction (pmtool/insights_reactions.py; you or the PM only).
    extra = link = None
    if args.insight_run is not None:
        from pmtool import insights_reactions, insights_store
        link = insights_reactions.task_link(
            ctx.conn, ctx.project, args.insight_run, args.insight,
            insights_store.caller(ctx.conn, ctx.project))
        extra = link["extra"]
    elif args.insight is not None:
        from pmtool import findings_followup
        extra = {"insight": findings_followup.check_id(args.insight)}
    writer = text_mask.cli_writer()
    with db.write_tx(ctx.conn):
        t = db.add_task(ctx.conn, ctx.project, args.slug, f["title"],
                        detail=f["detail"], priority=f["priority"],
                        owner=f["owner"], depends_on=deps, sprint=sprint,
                        squad=_squad_opt(args.squad), labels=f["labels"],
                        source=source, writer=writer,
                        model=args.model or f.get("model"),
                        size=args.size or f.get("size"),
                        log_extra=extra)
        if link is not None:
            insights_reactions.record_task(ctx.conn, ctx.project, link,
                                           t["slug"], writer=writer)
    text_mask.cli_warn(writer, f["title"], f["detail"])
    if args.parent:
        t = relations.set_parent(ctx.conn, ctx.project, t["slug"],
                                 args.parent)
    return t, "added " + fmt_task(t, sprint=True)


def cmd_task_list(ctx, args):
    ctx.require_project()
    labels = _label_args(args.label)
    mode = args.archived_mode or "0"
    with db.read_tx(ctx.conn):  # one snapshot
        if mode == "0":  # the archived ones are only counted
            tasks, arch = archive.unarchived(ctx.conn, ctx.project,
                                             args.status, labels)
            n_arch = len(arch)
        else:
            tasks = db.list_tasks(ctx.conn, ctx.project, status=args.status,
                                  labels=labels)
        tasks = ranking.order_for(ctx.conn, ctx.project, tasks)  # Manual
        if mode != "0":
            tasks, n_arch = archive.select(ctx.conn, tasks, mode)
    text = "\n".join(fmt_task(t, status=True, sprint=True)
                     for t in tasks) or "no tasks"
    if mode == "0" and n_arch:
        text += "\n(%d archived done task%s left out; --archived lists "\
            "them, --all lists everything)" % (n_arch, "" if n_arch == 1
                                                else "s")
    return {"project": ctx.project, "status": args.status,
            "labels": labels, "archived": n_arch, "tasks": tasks}, text


def cmd_task_show(ctx, args):
    t = _get_task(ctx, args.slug)
    events = db.list_events(ctx.conn, ctx.project, task_id=t["id"],
                            limit=args.events)
    from pmtool import runs, runs_cli
    run_list = runs.list_runs(ctx.conn, ctx.project, t["slug"])
    run_summary = runs.summary(ctx.conn, ctx.project, t["slug"])
    from pmtool import routing
    r = routing.decide(routing.load(ctx.conn, ctx.project), t)
    t = dict(t, routed_model=r["model"], routed_by=r["by"],
             routed_rule=r["rule"], routed_why=r["why"],
             route_warnings=r["warnings"])
    out = dict(t)
    out["events"] = events
    out["runs"] = run_list
    out["run_summary"] = run_summary
    waiting = db.waiting_on_integration(ctx.conn, ctx.project, t)
    out["waiting_on_integration"] = waiting
    arch = archive.describe(
        t, db.get_project(ctx.conn, ctx.project),
        db.status_history(ctx.conn, task_ids=[t["id"]]).get(t["id"], []))
    out.update(arch)
    from pmtool import roadmap_handoff
    out["roadmap_item"] = roadmap_handoff.task_link(ctx.conn, ctx.project, t)
    text = fmt_task_full(t)
    if out["roadmap_item"]:
        text += "\n" + roadmap_handoff.fmt_link(out["roadmap_item"])
    if arch["archived"]:
        text += ("\n  archived: done %s, over %d days ago (hidden from pm "
                 "status and the board's Done lane; nothing is deleted)"
                 % (arch["done_at"], arch["archive_after_days"]))
    if waiting:
        text += "\n  waiting on integration: " + ", ".join(waiting)
    if run_list:
        text += "\n  " + runs_cli.fmt_summary(run_summary) + "\n" + \
            "\n".join("    " + runs_cli.fmt_run(r) for r in run_list)
    if events:
        pl = len(db.task_id(ctx.project, ""))
        text += "\n  events:\n" + "\n".join("    " + fmt_event(e, pl)
                                            for e in events)
    return out, text


def _note(ctx, t, note):
    """Log ``note`` as a ``note`` event (the task's notes are untouched)."""
    if note:
        db.log_event(ctx.conn, ctx.project, "note", t["id"],
                     {"text": note, "status": t["status"]})


def cmd_task_move(ctx, args):
    from pmtool import text_mask
    t = _get_task(ctx, args.slug)
    fields = {"status": args.status}
    if args.owner is not None:
        fields["owner"] = args.owner
    if args.branch is not None:
        fields["branch"] = args.branch
    if args.note is not None:
        fields["notes"] = args.note
    elif args.append_note is not None:
        fields["notes"] = _appended(t["notes"], args.append_note)
    writer = text_mask.cli_writer()
    was = t["status"]
    t = db.update_task(ctx.conn, ctx.project, t["slug"], writer=writer,
                       **fields)
    note = args.note if args.note is not None else args.append_note
    _note(ctx, t, note)
    text_mask.cli_warn(writer, note)
    lines = ["moved " + fmt_task(t, status=True)]
    if args.status in ("done", "review") and was not in ("done",
                                                         args.status):
        # A spike moved to done saves its write-up as its knowledge base
        # page; moved to review, from its branch, marked not merged yet
        # (pmtool.kb_spike; adds t["kb_spike"] for spikes only).
        from pmtool import kb_spike
        if kb_spike.is_spike(t):
            t = dict(t)
            kb_spike.after_finish(ctx, t, kb_spike.move_revs(ctx, t), t,
                                  lines)
    return t, "\n".join(lines)


def _appended(notes, text):
    """``text`` on a new line after ``notes`` (just ``text`` if empty)."""
    return notes + "\n" + text if notes else text


def cmd_task_update(ctx, args):
    from pmtool import text_mask
    t = _get_task(ctx, args.slug)
    fields = {}
    for k in ("title", "detail", "priority", "owner", "branch", "notes",
              "sprint"):
        v = getattr(args, k)
        if v is not None:
            fields[k] = v
    if args.append_notes is not None:
        fields["notes"] = _appended(t["notes"], args.append_notes)
    if args.squad is not None:
        fields["squad"] = _squad_opt(args.squad)
    for k in ("model", "size"):  # "" or "-" clears (pmtool.routing)
        if getattr(args, k) is not None:
            fields[k] = getattr(args, k)
    if args.deps is not None:
        deps = _split_deps([args.deps])
        _check_deps_exist(ctx, deps)
        fields["depends_on"] = deps
    if args.labels is not None or args.add_label or args.remove_label:
        labels = (_label_args([args.labels]) if args.labels is not None
                  else list(t["labels"]))
        drop = set(_label_args(args.remove_label))
        labels = [x for x in labels + _label_args(args.add_label)
                  if x not in drop]
        fields["labels"] = labels
    place = {k: getattr(args, k) for k in ("before", "after", "top", "bottom")
             if getattr(args, k)}
    if not fields and args.parent is None and not place:
        raise ValueError("nothing to update; pass at least one field option")
    if args.parent is not None:  # "-" or "": top level
        t = relations.set_parent(ctx.conn, ctx.project, t["slug"],
                                 _squad_opt(args.parent))
    if fields:
        writer = text_mask.cli_writer()
        t = db.update_task(ctx.conn, ctx.project, t["slug"], writer=writer,
                           **fields)
        text_mask.cli_warn(writer, args.title, args.detail, args.notes,
                           args.append_notes)
    text = "updated " + fmt_task(t, status=True, sprint=True)
    if place:  # the manual order (pmtool/ranking.py)
        t = ranking.move(ctx.conn, ctx.project, [t["slug"]],
                         **place)["tasks"][0]
        at, n = ranking.position(ctx.conn, ctx.project, t["slug"])
        text += "\n  position %d of %d in %s" % (
            at, n, STATUS_LABEL[t["status"]])
    return t, text


def _squad_opt(value):
    """--squad value: None if absent, "-" or "" means unassigned."""
    if value is None:
        return None
    return value.strip() if value.strip() not in ("", "-") else None


def cmd_task_drop(ctx, args):
    t = _get_task(ctx, args.slug)
    if not args.yes:
        raise PMError("refusing to drop task %r without --yes" % t["slug"])
    # A spike's page saved in review stays, marked as never merged
    # (pmtool.kb_spike.after_drop); before the delete, while the task is.
    from pmtool import kb_spike
    page = kb_spike.after_drop(ctx.conn, ctx.project, t)
    db.delete_task(ctx.conn, ctx.project, t["slug"])
    out = {"dropped": True, "task": t}
    text = "dropped %s (branch is left alone)" % t["slug"]
    if page:
        out["kb_spike"] = page
        text += "\n" + page["text"]
    return out, text


def register_task(sub):
    p = add_command(sub, "task", None, "manage tasks")
    tsub = p.add_subparsers(dest="task_cmd", metavar="COMMAND", required=True)

    a = add_command(tsub, "add", cmd_task_add, "add a task")
    a.add_argument("slug")
    a.add_argument("title")
    a.add_argument("--detail", default="")
    a.add_argument("--priority", choices=db.PRIORITIES,
                   help="default P1, or the template's")
    a.add_argument("--owner", choices=db.OWNERS,
                   help="default pm, or the template's")
    a.add_argument("--template", metavar="NAME",
                   help="start from a task template (pm template list)")
    a.add_argument("--dep", action="extend", nargs="+", default=[],
                   metavar="SLUG", help="dependency (repeatable, or a,b)")
    a.add_argument("--squad", metavar="NAME", help="owning squad")
    a.add_argument("--sprint", metavar="NAME",
                   help='sprint (default: the active sprint; "" for none)')
    a.add_argument("--label", action="append", default=[], metavar="NAME",
                   help="label (repeatable, or a,b)")
    a.add_argument("--parent", metavar="SLUG", help="make it a sub-task")
    a.add_argument("--request", metavar="N", help="filed for request N (a "
                   "goal the PM plans: pm request close N --sprint links it)")
    a.add_argument("--roadmap", metavar="ID", help="filed for approved "
                   "roadmap goal ID (pm roadmap planned ID --sprint NAME "
                   "then marks the goal planned)")
    a.add_argument("--insight", metavar="ID", help="filed from Insights "
                   "finding ID (as pm insights --json gives it); pm "
                   "insights then shows the task under that finding; with "
                   "--insight-run, the key of the analyst's insight")
    a.add_argument("--insight-run", dest="insight_run", type=int,
                   metavar="RUN", help="filed from the analyst's insight "
                   "--insight KEY of run RUN (you or the PM): pm insights "
                   "show then says \"Filed as SLUG\" under it")
    a.add_argument("--model", metavar="NAME",
                   help="run its worker on this registered model (overrides "
                        "the routing rules; see pm route)")
    a.add_argument("--size", metavar="S|M|L", help="task size, for routing "
                   "rules")

    l = add_command(tsub, "list", cmd_task_list, "list tasks")
    l.add_argument("--status", choices=db.STATUSES)
    la = l.add_mutually_exclusive_group()
    la.add_argument("--archived", dest="archived_mode", action="store_const",
                    const="only", help="only archived tasks (done more than "
                    "the project's archive period ago)")
    la.add_argument("--all", dest="archived_mode", action="store_const",
                    const="1", help="every task, archived ones too")
    l.add_argument("--label", action="append", default=[], metavar="NAME",
                   help="only tasks with this label (repeatable: all of "
                        "them)")

    s = add_command(tsub, "show", cmd_task_show, "show a task and its events")
    s.add_argument("slug")
    s.add_argument("--events", type=int, default=20, metavar="N",
                   help="number of recent events (default 20)")

    m = add_command(tsub, "move", cmd_task_move, "change a task's status")
    m.add_argument("slug")
    m.add_argument("status", choices=db.STATUSES)
    mn = m.add_mutually_exclusive_group()
    mn.add_argument("--note", metavar="TEXT",
                    help="set the task's notes to TEXT (also logged as a "
                         "'note' event)")
    mn.add_argument("--append-note", dest="append_note", metavar="TEXT",
                    help="append TEXT to the notes on a new line (also "
                         "logged as a 'note' event)")
    m.add_argument("--owner", choices=db.OWNERS)
    m.add_argument("--branch")

    u = add_command(tsub, "update", cmd_task_update, "edit task fields")
    u.add_argument("slug")
    u.add_argument("--title")
    u.add_argument("--detail")
    u.add_argument("--priority", choices=db.PRIORITIES)
    u.add_argument("--owner", choices=db.OWNERS)
    u.add_argument("--branch")
    un = u.add_mutually_exclusive_group()
    un.add_argument("--notes", help="replace the notes")
    un.add_argument("--append-notes", dest="append_notes", metavar="TEXT",
                    help="append TEXT to the notes on a new line")
    u.add_argument("--deps", metavar="SLUG,...",
                   help='replace dependencies; "" clears')
    u.add_argument("--squad", metavar="NAME|-",
                   help="move to a squad; - for supervisor-level")
    u.add_argument("--sprint", metavar="NAME",
                   help='move to a sprint; "" unschedules')
    u.add_argument("--labels", metavar="NAME,...",
                   help='replace the labels; "" clears')
    u.add_argument("--add-label", dest="add_label", action="append",
                   default=[], metavar="NAME", help="add a label (repeatable)")
    u.add_argument("--remove-label", dest="remove_label", action="append",
                   default=[], metavar="NAME",
                   help="remove a label (repeatable)")
    u.add_argument("--parent", metavar="SLUG|-",
                   help="make it a sub-task of SLUG; - for top level")
    u.add_argument("--model", metavar="NAME|-",
                   help="run its worker on this registered model (overrides "
                        "the routing rules); - or \"\" routes by the rules")
    u.add_argument("--size", metavar="S|M|L|-",
                   help="task size, for routing rules; - or \"\" clears it")
    up = u.add_mutually_exclusive_group()  # the manual order
    up.add_argument("--before", metavar="OTHER",
                    help="place it just before task OTHER (manual order)")
    up.add_argument("--after", metavar="OTHER",
                    help="place it just after task OTHER (manual order)")
    up.add_argument("--top", action="store_true",
                    help="place it at the top of its lane (manual order)")
    up.add_argument("--bottom", action="store_true",
                    help="place it at the bottom of its lane (manual order)")

    d = add_command(tsub, "drop", cmd_task_drop, "delete a task")
    d.add_argument("slug")
    d.add_argument("--yes", action="store_true", help="really delete")


# ---------------------------------------------------------------- sprint

def _sprint_counts(ctx, name):
    """``(counts by status, duplicates)``: tasks done as duplicates
    (:func:`db.done_duplicate`) are left out of the counts, as the sprint
    strip, ``pm stats``, the Roadmap and milestone progress leave them out
    (:func:`db.count_tasks`)."""
    c = db.count_tasks(t for t in db.list_tasks(ctx.conn, ctx.project)
                       if t["sprint"] == name)
    return {s: c[s] for s in STATUS_ORDER}, c["duplicates"]


def _dups_text(n):
    return ", %d duplicate%s left out" % (n, "" if n == 1 else "s") \
        if n else ""


def _pick_sprint(ctx, name):
    """The named sprint, or the active one when ``name`` is None."""
    if name is not None:
        s = db.get_sprint(ctx.conn, ctx.project, " ".join(name.split()))
        if s is None:
            raise KeyError("no sprint %s in project %r"
                           % (sprint_text.named(name), ctx.project))
        return s
    s = db.active_sprint(ctx.conn, ctx.project)
    if s is None:
        raise PMError("no active sprint in project %r; name one or start one "
                      "with `pm sprint start NAME`" % ctx.project)
    return s


def cmd_sprint_add(ctx, args):
    from pmtool import text_mask
    created = ctx.ensure_project()
    if created is not None:
        _kb_setup(ctx, None, created)
    writer = text_mask.cli_writer()
    s = db.add_sprint(ctx.conn, ctx.project, args.name, goal=args.goal or "",
                      writer=writer)
    text_mask.cli_warn(writer, args.goal)
    # "added Sprint 9", not "added sprint Sprint 9"; "added sprint S2".
    from pmtool.sprint_label import sprint_label
    from pmtool import ref_fence, sprint_text
    text = "added " + _fmt_sprint_head(s, sprint_label(
        ref_fence.name(s["name"]), lower=True))
    note = sprint_text.goal_note(args.goal)
    return s, text + ("\n" + note if note else "")


def cmd_sprint_list(ctx, args):
    ctx.require_project()
    from pmtool import sprint_rename
    rows = []
    for n, s in enumerate(db.list_sprints(ctx.conn, ctx.project), 1):
        d = dict(s)
        d["counts"], d["duplicates"] = _sprint_counts(ctx, s["name"])
        d["number"] = n  # pm sprint rename '#N' NEW takes it
        rows.append(d)
    lines = ["%s  %d task(s), %d done%s%s" % (
        _fmt_sprint_head(s), sum(s["counts"].values()), s["counts"]["done"],
        _dups_text(s["duplicates"]),
        # A name stored with characters no one can type (before the door
        # refused them): the number is how to name it.
        "  (#%d: its stored name holds characters you can't type; rename "
        "it with pm sprint rename '#%d' NEW)" % (s["number"], s["number"])
        if sprint_rename.hidden(s["name"]) else "") for s in rows]
    unscheduled = [t["slug"] for t in db.list_tasks(ctx.conn, ctx.project)
                   if not t["sprint"]]
    if unscheduled:
        lines.append("Unscheduled: " + ", ".join(unscheduled))
    # The list is the run order (docs/roadmap.md, section 15): say so when
    # it isn't the sprints' numbers.
    from pmtool import roadmap_order
    note = roadmap_order.out_of_number_text(rows)
    if note:
        lines.append(note)
    nxt = db.next_planned_sprint(ctx.conn, ctx.project)
    return ({"project": ctx.project, "sprints": rows,
             "unscheduled": unscheduled,
             "next_sprint": nxt["name"] if nxt else None,
             "run_order_note": note}, "\n".join(lines) or "no sprints")


def cmd_sprint_start(ctx, args):
    ctx.require_project()
    name = " ".join(args.name.split())
    # Sprints run in the roadmap's order (docs/roadmap.md, section 16).
    from pmtool import roadmap_order_pm
    extra = roadmap_order_pm.check_start(ctx.conn, ctx.project, name,
                                         out_of_order=args.out_of_order)
    s = db.start_sprint(ctx.conn, ctx.project, name, extra=extra)
    return s, "started " + _fmt_sprint_head(s) + (
        " (out of order: %s was next)" % extra["next_was"] if extra else "")


def fmt_retro(r, user=None):
    """The retro. An agent reads the sprint names as identifiers or
    quoted and the goal quoted (:mod:`pmtool.ref_fence`)."""
    from pmtool import ref_fence, sprint_text
    if user is None:
        user = ref_fence.for_user()
    # The user reads one line whatever is stored (pmtool.sprint_text).
    plain = sprint_text.one_line if user else (lambda x: x)
    lines = ["closed %s%s" % (ref_fence.name(plain(r["sprint"]), user=user),
                              (": " + ref_fence.quote(plain(r["goal"]), 200,
                                                      user=user))
                              if r.get("goal") else "")]
    for k, label in (("done", "Done"), ("carried", "Carried over"),
                     ("rework", "Rework"), ("blocked", "Blocked")):
        lines.append("  %s: %s" % (label, ", ".join(r[k]) or "none"))
    if r.get("duplicates"):
        lines.append("  Closed as duplicates: " + ", ".join(r["duplicates"]))
    if r["carried"]:
        lines.append("  carried to: %s" % (
            ref_fence.name(r["carried_to"], user=user) or "unscheduled"))
    from pmtool.stats import fmt_duration   # stats imports db, not cli
    avg = r.get("cycle_time_avg_s")
    lines.append("  avg cycle time: %s" % (
        "n/a" if avg is None else fmt_duration(avg)))
    return "\n".join(lines)


def cmd_sprint_close(ctx, args):
    ctx.require_project()
    s = _pick_sprint(ctx, args.name)
    retro = db.close_sprint(ctx.conn, ctx.project, s["name"],
                            carry_to=args.carry_to)
    from pmtool import qa
    q = qa.plan_after_close(ctx.conn, ctx.project, s["name"],
                            repo=gitops.repo_root(ctx.repo))
    text = fmt_retro(retro)
    if q is not None:
        retro["qa"] = q
        text = "\n".join([text] + qa.fmt_plan(q))
    # The sprint to start now: the next one in run order (section 16).
    nxt = db.next_planned_sprint(ctx.conn, ctx.project)
    retro["next_sprint"] = nxt["name"] if nxt else None
    if nxt:
        from pmtool import ref_fence
        text = ref_fence.framed(text + "\n  next sprint to start: %s"
                                % ref_fence.ident(nxt["name"]))
    return retro, text


def cmd_sprint_show(ctx, args):
    ctx.require_project()
    s = _pick_sprint(ctx, args.name)
    tasks = [t for t in db.list_tasks(ctx.conn, ctx.project)
             if t["sprint"] == s["name"]]
    out = dict(s)
    out["counts"], out["duplicates"] = _sprint_counts(ctx, s["name"])
    out["tasks"] = tasks
    lines = [_fmt_sprint_head(s),
             "  " + ", ".join("%d %s" % (out["counts"][k],
                                          STATUS_LABEL[k].lower())
                              for k in STATUS_ORDER)
             + _dups_text(out["duplicates"])]
    if s.get("started"):
        lines.append("  started: %s" % s["started"])
    if s.get("closed"):
        lines.append("  closed: %s" % s["closed"])
    lines += ["  " + fmt_task(t, status=True) for t in tasks]
    if s["status"] == "closed" and s.get("retro"):
        lines.append(fmt_retro(s["retro"]))
    return out, "\n".join(lines)


def register_sprint(sub):
    p = add_command(sub, "sprint", None, "plan and run sprints")
    ssub = p.add_subparsers(dest="sprint_cmd", metavar="COMMAND",
                            required=True)
    a = add_command(ssub, "add", cmd_sprint_add, "add a planned sprint")
    a.add_argument("name")
    a.add_argument("--goal", default="")
    add_command(ssub, "list", cmd_sprint_list, "list sprints by position")
    s = add_command(ssub, "start", cmd_sprint_start,
                    "make a planned sprint the active one (the next one "
                    "in run order, unless --out-of-order)")
    s.add_argument("name")
    s.add_argument("--out-of-order", dest="out_of_order",
                   action="store_true",
                   help="start it although another planned sprint is next "
                        "(logged; the run order adapts)")
    c = add_command(ssub, "close", cmd_sprint_close,
                    "close a sprint (default: the active one) and print "
                    "the retro")
    c.add_argument("name", nargs="?")
    c.add_argument("--carry-to", dest="carry_to", metavar="NAME",
                   help="sprint for unfinished tasks (default: the next "
                        'planned sprint; "" for unscheduled)')
    sh = add_command(ssub, "show", cmd_sprint_show,
                     "a sprint's goal, counts and tasks (default: active)")
    sh.add_argument("name", nargs="?")


# ---------------------------------------------------------------- views

def _sprint_selector(args):
    """``--sprint`` value for db: None (active/default), "*" (all), a name."""
    v = getattr(args, "sprint", None)
    if v is None:
        return None
    v = " ".join(v.split())
    if not v:
        raise ValueError('--sprint must not be empty (use "all" for all '
                         'tasks)')
    return "*" if v.lower() in db.RESERVED_SPRINT_NAMES else v


def _sprint_brief(s):
    if s is None:
        return None
    return {k: s[k] for k in ("name", "goal", "status", "position",
                              "started", "closed")}


def _scope(ctx, args):
    """(sprint name or None for all tasks, sprint row or None)."""
    name = db.sprint_scope(ctx.conn, ctx.project, _sprint_selector(args))
    return name, (db.get_sprint(ctx.conn, ctx.project, name)
                  if name is not None else None)


def _squad_filter(ctx, args):
    """``--squad NAME|-`` as a filter: None (absent), "" (supervisor-level
    tasks, no squad) or the squad's name. Unknown squad -> KeyError."""
    squad = getattr(args, "squad", None)
    if squad is not None:
        squad = _squad_opt(squad) or ""
        if squad:
            from pmtool import squads
            sq = squads.get_squad(ctx.conn, ctx.project, squad)
            if sq is None:
                raise KeyError("no squad %r in project %r"
                               % (squad, ctx.project))
            squad = sq["name"]
    return squad


def _in_squad_filter(t, squad):
    if squad is None:
        return True
    return (t.get("squad") or "") == squad


def cmd_next(ctx, args):
    ctx.require_project()
    squad = _squad_filter(ctx, args)
    name, sprint = _scope(ctx, args)
    sel = name if name is not None else "*"
    labels = _label_args(getattr(args, "label", None))
    with db.read_tx(ctx.conn):  # one snapshot for every list below
        # Archived tasks are done: never ready, held or ready to close.
        every, _ = archive.unarchived(ctx.conn, ctx.project)
        tasks = db.ready_tasks(ctx.conn, ctx.project, sprint=sel,
                               squad=squad, labels=labels, tasks=every)
        # Backlog tasks held back only because a dep is on another squad's
        # integration branch and not yet in the base.
        held = [t for t in every if t["status"] == "backlog"
                and (name is None or t["sprint"] == name)
                and _in_squad_filter(t, squad) and t["owner"] != "you"
                and db.has_labels(t, labels)]
        waits = db._integration_waits(ctx.conn, ctx.project, held)
        from pmtool import routing  # routed_model, routed_by: 4 statements
        routing.annotate(ctx.conn, ctx.project, tasks)
        from pmtool import model_slots  # per-model pools: slots, pool
        slots = model_slots.for_next(ctx.conn, ctx.project, tasks)
    waiting = {t["slug"]: waits[t["id"]] for t in held if waits[t["id"]]}
    from pmtool import ref_fence
    user = ref_fence.for_user()  # an agent reads titles quoted
    text = "\n".join(fmt_task(t, user=user) for t in tasks) \
        or "no ready tasks"
    if sprint is not None:
        text = "%s:\n%s" % (ref_fence.ident(sprint["name"], user=user),
                             text)
    if waiting:
        text += "\nwaiting on integration: " + ", ".join(
            "%s (%s)" % (k, ", ".join(v)) for k, v in waiting.items())
    # Parents whose sub-tasks are all done: close them, don't start them.
    to_close = relations.ready_to_close([
        t for t in every
        if (name is None or t["sprint"] == name)
        and _in_squad_filter(t, squad) and db.has_labels(t, labels)])
    if to_close:
        text += "\nready to close (all sub-tasks done): " + ", ".join(to_close)
    text = ref_fence.framed(text, user=user)
    return {"project": ctx.project, "sprint": _sprint_brief(sprint),
            "squad": squad, "labels": labels, "tasks": tasks,
            "waiting_on_integration": waiting,
            "ready_to_close": to_close,
            **({"slots": slots} if slots is not None else {})}, text


def _status_data(ctx, args=None):
    with db.read_tx(ctx.conn):  # one snapshot for the whole status
        return _status_data_tx(ctx, args)


def _status_data_tx(ctx, args):
    from pmtool import source_write_flow
    exists, proposals = source_write_flow.snapshot(ctx.conn, ctx.project)
    name, sprint = _scope(ctx, args) if exists else (None, None)
    show_archived = getattr(args, "archived", False)
    arch = None
    if not exists:
        every = []
    elif show_archived:
        every = db.list_tasks(ctx.conn, ctx.project)
    else:  # the archived ones are only counted
        every, arch = archive.unarchived(ctx.conn, ctx.project)
    # Ready before archive.select changes the dicts (it reuses them; a
    # ready task is never archived).
    ready = ([t["slug"] for t in db.ready_tasks(
        ctx.conn, ctx.project, sprint=name if name is not None else "*",
        tasks=every)] if exists else [])
    tasks = every
    if exists:  # Manual order: by rank within each status
        tasks = ranking.order_for(ctx.conn, ctx.project, tasks)
    if name is not None:
        tasks = [t for t in tasks if t["sprint"] == name]
    if arch is None:
        tasks, n_arch = archive.select(
            ctx.conn, tasks, "1" if show_archived else "0")
    else:
        n_arch = sum(1 for t in arch if name is None or t["sprint"] == name)
    columns = {s: [t for t in tasks if t["status"] == s] for s in STATUS_ORDER}
    # One rule for every count (db.count_tasks): a done duplicate is in
    # neither the total nor done, only in `duplicates`.
    counted = db.count_tasks(tasks)
    counts = {s: counted[s] for s in STATUS_ORDER}
    # One read for the active sprint and the next one (pm status's
    # statement budget, tests/test_batch_reads.py); active_sprint's rule.
    sprints = db.list_sprints(ctx.conn, ctx.project) if exists else []
    active = next((s for s in sprints if s["status"] == "active"), None)
    # The Done column still lists every done task (as the board's Done
    # lane); the counts leave the done duplicates out, as every other count.
    return {"project": ctx.project, "exists": exists, "order":
            list(STATUS_ORDER), "counts": counts, "total": counted["total"],
            "duplicates": counted["duplicates"],
            "columns": columns, "ready": ready,
            "needs_you": sorted((t for t in tasks if db.needs_you(t)),
                                key=_needs_rank),
            "escalations": sorted((t for t in tasks if db.is_escalation(t)),
                                  key=_needs_rank),
            "ready_to_close": relations.ready_to_close(tasks),
            "triage": {"new": triage.new_count(ctx.conn, ctx.project)},
            "archived": n_arch,
            "sprint": _sprint_brief(sprint),
            "active_sprint": _sprint_brief(active),
            "_sprints": sprints,
            **({"source_proposals": proposals} if proposals else {})}


# The shared rule (db.needs_you / db.is_escalation) under the old names.
_NEEDS_YOU_RANK = db.NEEDS_YOU_RANK
_needs_you = db.needs_you


def _needs_rank(t):
    return (_NEEDS_YOU_RANK.get(t["status"], 9), t["priority"],
            t["project"], t["slug"])


def _status_all_data(ctx, archived=False):
    with db.read_tx(ctx.conn):  # one snapshot for every project
        return _status_all_tx(ctx.conn, archived)


def _status_all_tx(conn, archived):
    totals = {s: 0 for s in STATUS_ORDER}
    needs_you, escalations, projects, quiet = [], [], [], []
    n_archived = n_dups = 0
    for proj in db.list_projects(conn):
        name = proj["name"]
        # Like pm status: archived done tasks are left out unless asked
        # for (and then only counted).
        if archived:
            every = db.list_tasks(conn, name)
            tasks, n_arch = archive.select(conn, every, "1")
        else:
            every, arch = archive.unarchived(conn, name)
            tasks, n_arch = every, len(arch)
        n_archived += n_arch
        counted = db.count_tasks(tasks)  # pm status's rule, as above
        counts = {s: counted[s] for s in STATUS_ORDER}
        for s in STATUS_ORDER:
            totals[s] += counts[s]
        dups = counted["duplicates"]
        n_dups += dups
        mine = [t for t in tasks if db.needs_you(t)]
        needs_you.extend(mine)
        escalations.extend(t for t in tasks if db.is_escalation(t))
        open_total = counted["total"] - counts["done"]
        if open_total == 0:
            quiet.append(name)
            continue
        projects.append({
            "name": name, "counts": counts, "open_total": open_total,
            "duplicates": dups, "needs_you": len(mine), "archived": n_arch,
            # Readiness is in SQL; the dicts are only reused (their
            # ``archived`` key doesn't matter here).
            "ready": [t["slug"] for t in db.ready_tasks(conn, name,
                                                         tasks=every)],
            "ready_to_close": relations.ready_to_close(tasks)})
    projects.sort(key=lambda p: (-p["needs_you"],
                                 -p["counts"]["in_progress"], p["name"]))
    needs_you.sort(key=_needs_rank)
    escalations.sort(key=_needs_rank)
    out = {"all": True, "order": list(STATUS_ORDER), "totals": totals,
           "duplicates": n_dups, "needs_you": needs_you, "escalations": escalations,
           "projects": projects, "quiet": quiet}
    if n_archived:
        out["archived"] = n_archived  # done tasks left out of the counts
    return out


def _fmt_counts(c, dups=0):
    """``N blocked, ..., N done``, counted by :func:`db.count_tasks`'s rule
    (``c`` leaves the done duplicates out); with ``dups`` of them, ", N
    duplicate(s) left out" after it, as ``pm sprint list`` / ``show``."""
    return ", ".join("%d %s" % (c[s], STATUS_LABEL[s].lower())
                     for s in STATUS_ORDER) + _dups_text(dups)


def _cmd_status_all(ctx, args):
    if getattr(args, "project", None) is not None:
        raise PMError("--all cannot be combined with --project")
    if getattr(args, "sprint", None) is not None:
        raise PMError("--all cannot be combined with --sprint")
    data = _status_all_data(ctx, getattr(args, "archived", False))
    nproj = len(data["projects"]) + len(data["quiet"])
    if nproj == 0:
        return data, "all projects: no projects in the DB"
    lines = ["all projects (%d): %s" % (nproj, _fmt_counts(
        data["totals"], data["duplicates"]))]
    from pmtool import ref_fence
    user = ref_fence.for_user()  # an agent reads titles and notes quoted
    if data["needs_you"]:
        lines.append("Needs you:")
        for t in data["needs_you"]:
            line = "  [%s] %s/%s  %s" % (t["priority"], t["project"],
                                         t["slug"], ref_fence.quote(
                                             t["title"], user=user))
            if t.get("notes"):
                line += "  \u2014 " + (
                    t["notes"].splitlines()[0][:100] if user else
                    ref_fence.quote(t["notes"].splitlines()[0], 100,
                                    user=False))
            lines.append(line)
    else:
        lines.append("Needs you: nothing")
    if data["escalations"]:
        lines.append("Escalations (waiting on the PM): " + ", ".join(
            "%s/%s" % (t["project"], t["slug"]) for t in data["escalations"]))
    for p in data["projects"]:
        line = "%s: %s; %d ready" % (p["name"], _fmt_counts(
            p["counts"], p["duplicates"]), len(p["ready"]))
        if p["ready_to_close"]:
            line += "; ready to close: " + ", ".join(p["ready_to_close"])
        lines.append(line)
    if data["quiet"]:
        lines.append("Quiet: " + ", ".join(data["quiet"]))
    if data.get("archived") and not getattr(args, "archived", False):
        n = data["archived"]
        lines.append("Archived: %d done task%s left out (pm status --all "
                     "--archived counts them)" % (n, "" if n == 1 else "s"))
    return data, ref_fence.framed("\n".join(lines), user=user)


def cmd_status(ctx, args):
    if getattr(args, "squads", False):
        from pmtool import squad_cli
        return squad_cli.status_squads(ctx, args)
    if getattr(args, "all", False):
        return _cmd_status_all(ctx, args)
    data = _status_data(ctx, args)
    sprints = data.pop("_sprints")
    _add_requests_waiting(ctx, data, data["exists"])
    from pmtool import ref_fence
    user = ref_fence.for_user()  # an agent reads others' text quoted
    head = "%s: " % data["project"] + _fmt_counts(data["counts"],
                                                  data["duplicates"])
    lines = []
    sp, active = data["sprint"], data["active_sprint"]
    if sp is not None:
        lines.append(_fmt_sprint_head(sp, user=user))
    elif active is not None:
        lines.append("All sprints (active: %s)" % _fmt_sprint_head(
            active, user=user))
    if data["exists"]:  # the next sprint in run order (docs/roadmap.md 15)
        from pmtool import roadmap_order
        nxt, note = roadmap_order.next_sprint_note(
            ctx.conn, ctx.project, lambda n: ref_fence.ident(n, user=user),
            sprints=sprints)
        data["next_sprint"] = _sprint_brief(nxt)
        if note:
            lines.append(note)
    lines.append(head)
    if not data["exists"]:
        lines.append("(project not in the DB yet)")
    for s in STATUS_ORDER:
        col = data["columns"][s]
        if not col:
            continue
        if s == "done":
            lines.append("Done: " + ", ".join(t["slug"] for t in col))
            continue
        lines.append("%s:" % STATUS_LABEL[s])
        for t in col:
            line = "  " + fmt_task(t, user=user)
            if s == "blocked" and t.get("notes"):
                line += "  -- " + (t["notes"].splitlines()[0][:100] if user
                                   else ref_fence.quote(
                                       t["notes"].splitlines()[0], 100,
                                       user=False))
            lines.append(line)
    if data["archived"] and not getattr(args, "archived", False):
        n = data["archived"]
        lines.append("Archived: %d done task%s left out (pm status "
                     "--archived shows them)" % (n, "" if n == 1 else "s"))
    if data["ready"]:
        lines.append("Ready: " + ", ".join(data["ready"]))
    if data["ready_to_close"]:
        lines.append("Ready to close (all sub-tasks done): "
                     + ", ".join(data["ready_to_close"]))
    if data["triage"]["new"]:
        lines.append("Triage: %d new (pm triage list)" % data["triage"]["new"])
    if data["needs_you"]:
        lines.append("Needs you: " + ", ".join(t["slug"]
                                               for t in data["needs_you"]))
    if data["escalations"]:
        lines.append("Escalations (waiting on the PM): " + ", ".join(
            t["slug"] for t in data["escalations"]))
    if data["requests_waiting"]["count"]:
        lines.append(_fmt_requests_waiting(data["requests_waiting"]))
    if data["goals_to_plan"]:
        lines.append(_fmt_goals(data["goals_to_plan"], user=user))
    if data["roadmap_to_plan"]:
        lines.append(_fmt_roadmap(data["roadmap_to_plan"], user=user))
    if data["from_user_unstarted"]:
        lines.append(_fmt_from_user(data["from_user_unstarted"], user=user))
    from pmtool import squad_reach  # the leads' questions: needs you
    squad_reach.add_questions(ctx, data, data["exists"], lines, user=user)
    from pmtool import squad_setup  # a type to accept, a tool to grant
    squad_setup.add_status(ctx, data, data["exists"], lines)
    if data.get("source_proposals"):
        lines.append("Source proposals (waiting on the PM): " + ", ".join(
            "%s (%s)" % (row["name"], row["digest"]) for row in data["source_proposals"]))
    _add_knowledge(ctx, data, data["exists"], lines)
    _add_pm_role(ctx, data, data["exists"], lines)
    return data, ref_fence.framed("\n".join(lines), user=user)


def _add_pm_role(ctx, data, exists, lines):
    """``pm_role`` (pmtool.hosts.status: who is the PM, the preferred
    host, the connected sessions) and its line (docs/hosts.md); left out
    when hosts are off (a test or temp database) or the project is new,
    so those outputs are as before."""
    from pmtool import hosts
    if exists and hosts.active():
        try:
            data["pm_role"] = hosts.status(ctx.conn, ctx.project)
        except sqlite3.Error:
            return
        lines.append(hosts.fmt_line(data["pm_role"]))


def _add_knowledge(ctx, data, exists, lines):
    """``knowledge`` (pmtool.kb_brief.summary: entries and attempts
    awaiting an outcome; None when the knowledge base is off) and its
    line."""
    from pmtool import kb_brief
    data["knowledge"] = (kb_brief.summary(ctx.conn, ctx.project)
                         if exists else None)
    line = kb_brief.summary_line(data["knowledge"])
    if line:
        lines.append(line)


def _add_requests_waiting(ctx, data, exists):
    """``requests_waiting`` (and its alias ``requests_waiting_on_pm``):
    requests from the board the PM hasn't replied to, whatever their
    status (pmtool.request_waiting); ``goals_to_plan``: goal requests not
    planned into a sprint yet, acknowledged or not (pmtool.request_goal);
    ``roadmap_to_plan``: roadmap goals the user approved that the PM has
    not planned yet, in order (pmtool.roadmap_handoff)."""
    w, fresh, goals = {"count": 0, "ids": [], "requests": []}, [], []
    if exists:
        from pmtool import assistant, request_waiting
        w = assistant.waiting_summary(ctx.conn, ctx.project, hint=ctx.repo)
        fresh = request_waiting.unstarted_from_user(ctx.conn, ctx.project)
        goals = assistant.goals_to_plan(ctx.conn, ctx.project, hint=ctx.repo)
    data["requests_waiting"] = data["requests_waiting_on_pm"] = w
    data["from_user_unstarted"] = fresh
    data["goals_to_plan"] = goals
    from pmtool import roadmap_handoff
    roadmap_handoff.add_status(ctx.conn, ctx.project, data, exists)


def _fmt_roadmap(items, user=True):
    from pmtool import roadmap_handoff
    return roadmap_handoff.fmt_line(items, user=user)


def _fmt_goals(goals, user=True):
    from pmtool import request_goal
    return request_goal.fmt_goals(goals, user=user)


def _fmt_from_user(tasks, user=True):
    from pmtool import ref_fence
    return ("Filed for the user, not started yet: " + ", ".join(
        "%s (%s)" % (t["slug"], ref_fence.ident(t["sprint"], user=user)
                     if t["sprint"] else "no sprint") for t in tasks))


def _fmt_requests_waiting(w):
    return ("Requests waiting on the PM: %s (pm request list --waiting; "
            "reply to each)" % "; ".join("#%d %s" % (r["id"], r["reason"])
                                        for r in w["requests"]))


def _fmt_sprint_head(s, name=None, user=None):
    """``NAME (status): goal``; ``user`` False (an agent reads it; None:
    :func:`pmtool.ref_fence.for_user` decides): the name and the goal
    quoted (:mod:`pmtool.ref_fence`)."""
    from pmtool import ref_fence, sprint_text
    if user is None:
        user = ref_fence.for_user()
    if user:  # one line, whatever is stored (pmtool.sprint_text)
        line = "%s (%s)" % (name or sprint_text.one_line(s["name"]),
                            s["status"])
        if s.get("goal"):
            line += ": " + sprint_text.one_line(s["goal"])
        return line
    line = "%s (%s)" % (name or ref_fence.ident(s["name"], user=False),
                        s["status"])
    if s.get("goal"):
        line += ": " + ref_fence.quote(s["goal"], 200, user=False)
    return line


def cmd_log(ctx, args):
    tid = None
    if args.task:
        tid = db.task_id(ctx.project, _slug(args.task))
    events = db.list_events(ctx.conn, ctx.project, task_id=tid,
                            limit=args.limit)
    pl = len(db.task_id(ctx.project, ""))
    text = "\n".join(fmt_event(e, pl) for e in events) or "no events"
    return {"project": ctx.project, "task": _slug(args.task) if args.task
            else None, "events": events}, text


def register_views(sub):
    sprint_help = ("sprint to show (default: the active sprint, if any); "
                   "'all' for every task")
    nx = add_command(sub, "next", cmd_next, "list ready tasks")
    nx.add_argument("--sprint", metavar="NAME|all", help=sprint_help)
    nx.add_argument("--squad", metavar="NAME|-",
                    help="only this squad's tasks; - for supervisor-level")
    nx.add_argument("--label", action="append", default=[], metavar="NAME",
                    help="only tasks with this label (repeatable: all of "
                         "them)")
    st = add_command(sub, "status", cmd_status, "standup summary by column")
    st.add_argument("--all", action="store_true",
                    help="one standup across every project in the DB")
    st.add_argument("--sprint", metavar="NAME|all", help=sprint_help)
    st.add_argument("--archived", action="store_true",
                    help="include archived tasks (done longer ago than the "
                         "project's archive period) in the Done column; "
                         "with --squads, archived squads")
    st.add_argument("--squads", action="store_true",
                    help="one line per squad, needs-you first")
    lg = add_command(sub, "log", cmd_log, "recent events")
    lg.add_argument("--task", metavar="SLUG")
    lg.add_argument("--limit", type=int, default=20)


# ---------------------------------------------------------------- git

def cmd_orient(ctx, args):
    # A plain folder: git is null, and what is missing is said once, with
    # the command that fixes it (pmtool/no_repo.py; docs/plain-folders.md).
    from pmtool import no_repo
    folder = os.path.abspath(ctx.repo)
    plain = gitops.repo_root(ctx.repo) is None
    g = None if plain else gitops.orient(ctx.repo)
    # A git folder this session can't write (a host sandbox): said before
    # any worker starts (pmtool/git_writable.py; docs/hosts.md).
    from pmtool import git_writable
    locked = None if plain else git_writable.check(g["root"])
    name = ctx.project
    proj = db.get_project(ctx.conn, name)
    open_counts = {s: 0 for s in STATUS_ORDER if s != "done"}
    if proj is not None:
        for t in db.list_tasks(ctx.conn, name):
            if t["status"] in open_counts:
                open_counts[t["status"]] += 1
    from pmtool import qa
    sync = no_repo.sync_warning(folder if plain else g["root"], name)
    data = {"git": g,
            "no_repository": ({"folder": folder,
                               "message": no_repo.sentence(folder),
                               "command": no_repo.COMMAND}
                              if plain else None),
            "git_not_writable": locked,
            "synced": sync,
            "project": {"name": name, "exists": proj is not None,
                        "brief": _project_out(proj),
                        "qa": (qa.settings(ctx.conn, name)
                               if proj is not None else None),
                        "open_counts": open_counts,
                        "open_total": sum(open_counts.values())}}
    _add_requests_waiting(ctx, data["project"], proj is not None)
    from pmtool import ref_fence
    user = ref_fence.for_user()  # an agent reads others' text quoted
    if plain:
        lines = ["folder: %s (no git repository)" % folder,
                 no_repo.sentence(folder),
                 "Planning and tracking work here without one: the task "
                 "store, the board and the knowledge base don't need it."]
    else:
        lines = ["repo: %s" % g["root"],
                 "base: %s  current: %s  commits: %s"
                 % (g["base"], g["current_branch"],
                    "yes" if g["has_commits"] else "no"),
                 "dirty: %d file(s)" % len(g["dirty"])]
        if locked:
            lines.append(locked["message"])
        for b in g["pm_branches"]:
            lines.append("  %s  ahead %s behind %s"
                         % (b["name"], b["ahead"], b["behind"]))
    if sync:
        lines.append(sync["warning"])
    if proj is None:
        lines.append("project %s: not in the DB" % name + (
            " (a write here won't start it from the folder's name; `%s` "
            "starts it on purpose)" % no_repo.START_COMMAND
            if plain and ctx.project_from_folder else ""))
    else:
        lines.append("project %s: %d open (%s)" % (
            name, data["project"]["open_total"],
            ", ".join("%s %d" % (k, v) for k, v in open_counts.items())))
        lines.append(qa.fmt_settings(data["project"]["qa"]))
        from pmtool import roadmap_order
        nxt, note = roadmap_order.next_sprint_note(
            ctx.conn, name, lambda n: ref_fence.ident(n, user=user))
        data["project"]["next_sprint"] = nxt["name"] if nxt else None
        if note:
            lines.append(note)
        if data["project"]["requests_waiting"]["count"]:
            lines.append(_fmt_requests_waiting(
                data["project"]["requests_waiting"]))
        if data["project"]["goals_to_plan"]:
            lines.append(_fmt_goals(data["project"]["goals_to_plan"],
                                    user=user))
        if data["project"]["roadmap_to_plan"]:
            lines.append(_fmt_roadmap(data["project"]["roadmap_to_plan"],
                                      user=user))
        if data["project"]["from_user_unstarted"]:
            lines.append(_fmt_from_user(
                data["project"]["from_user_unstarted"], user=user))
    from pmtool import squad_reach  # the leads' questions: needs you
    squad_reach.add_questions(ctx, data["project"], proj is not None, lines,
                              user=user)
    _add_knowledge(ctx, data["project"], proj is not None, lines)
    _add_pm_role(ctx, data["project"], proj is not None, lines)
    return data, ref_fence.framed("\n".join(lines), user=user)


def cmd_review(ctx, args):
    t = _get_task(ctx, args.slug)
    root = ctx.repo_root()
    base = _base_branch(ctx, root)
    branch = t["branch"] or "pm/" + t["slug"]
    if not gitops.branch_exists(root, branch):
        raise PMError("branch %r does not exist in %s" % (branch, root))
    target = _review_target(ctx, t, root, base, args.against)
    # The squad's type's check runs instead of test_cmd; a type pm can't
    # use is refused before anything runs (pmtool/squad_checks.py).
    from pmtool import squad_checks
    chk = squad_checks.for_task(ctx, t, "pm review", skip=args.no_tests,
                                repo=root)
    test_cmd = chk["cmd"]
    test_target = "branch" if args.test_branch_only else "merge"
    from pmtool import test_timeout
    r = gitops.review(root, target, branch, test_cmd=test_cmd,
                      test_target=test_target, upstream=base,
                      timeout=test_timeout.for_ctx(ctx))
    r["target"] = target
    r["base"] = base
    summary = {
        "branch": branch,
        "base": base,
        "target": target,
        "commits": r["commits"],
        "files": len(r["files"]),
        "merge_clean": r["merge"]["clean"],
        "conflicts": len(r["merge"]["conflicts"]),
        "test_cmd": test_cmd,
        "tests_returncode": (r["tests"]["returncode"] if r["tests"]
                             else None),
        "test_target": r["tests"]["target"] if r["tests"] else None,
    }
    if target != base:
        summary["base_commits"] = r["base_commits"]
    if r["sync_merges"]:
        summary["sync_merges"] = r["sync_merges"]
    if r["tests"] and r["tests"].get("note"):
        summary["test_note"] = r["tests"]["note"]
    if chk["shown"]:
        summary["check"] = squad_checks.public(chk)
    scope = _scope_check(ctx, t, r["files"])
    if scope is not None:
        summary["squad"] = scope["squad"]
        summary["out_of_scope"] = [x["path"] for x in scope["out_of_scope"]]
    event_id = db.log_event(ctx.conn, ctx.project, "review", t["id"], summary)
    data = {"project": ctx.project, "slug": t["slug"], "status": t["status"],
            "summary": summary, "review": r, "scope": scope,
            "event_id": event_id}
    checklist = squad_checks.checklist(chk, t["slug"])
    if chk["shown"]:
        data["check"] = squad_checks.public(chk)
    if checklist is not None:
        data["checklist"] = checklist

    word = squad_checks.verdict_word(chk)
    if r["tests"] is None:
        tests = squad_checks.none_text(chk, args.no_tests)
    else:
        rc = r["tests"]["returncode"]
        tests = "%s %s on %s (rc %s, %ss)" % (
            word, "passed" if rc == 0 else "FAILED",
            "merge" if r["tests"]["target"] == "merge" else "branch alone",
            rc, r["tests"]["seconds"])
    # An agent reads the branch's words quoted or fenced: commit subjects,
    # file names, the test output (pmtool/ref_fence.py).
    from pmtool import ref_fence
    user = ref_fence.for_user()
    name = (lambda x: x) if user else (  # noqa: E731
        lambda x: ref_fence.ident(x, user=False))
    lines = ["review %s vs %s: %d commit(s), %d file(s), merge %s, %s"
             % (name(branch), name(target), r["commits"], len(r["files"]),
                "clean" if r["merge"]["clean"] else "CONFLICTS", tests)]
    if chk["shown"]:
        lines.append(squad_checks.source_line(chk, user=user))
    lines += ["  " + (l if user else _quoted_commit(l)) for l in r["log"]]
    if r["sync_merges"]:
        lines.append("  (plus %d merge(s) of %s into the branch, not counted)"
                     % (r["sync_merges"], " or ".join(
                         [target] + ([base] if base != target else []))))
    if r["base_commits"]:
        lines.append("note: the merge also brings %d %s commit(s) into %s"
                     " (not the branch's own)"
                     % (r["base_commits"], base, target))
    if r["diff_stat"]:
        lines.append(ref_fence.block(
            "The diff stat", r["diff_stat"], "git's summary of the branch, "
            "whose file names its author chose", user=user))
    if r["merge"]["conflicts"]:
        lines.append("conflicts: " + ", ".join(
            name(x) for x in r["merge"]["conflicts"]))
    if scope is not None and scope.get("note"):
        lines.append("note: " + scope["note"])
    if scope is not None and scope["out_of_scope"]:
        lines.append("warning: %d file(s) outside the scope of squad %s:"
                     % (len(scope["out_of_scope"]), scope["squad"]))
        lines += ["  %s (%s)" % (name(x["path"]), x["owner"])
                  for x in scope["out_of_scope"]]
    if r["tests"] is not None and r["tests"].get("note"):
        lines.append("note: " + r["tests"]["note"])
    if r["tests"] is not None and r["tests"]["returncode"] != 0:
        tail = r["tests"]["output"].splitlines()[-40:]
        what = "check" if word == "check" else "test"
        if user:
            lines.append("%s output (last %d lines):" % (what, len(tail)))
            lines += ["  " + l for l in tail]
        else:
            lines.append(ref_fence.wrap(
                "%s output (last %d lines)" % (what, len(tail)),
                "\n".join(tail), "what the branch's %s printed"
                % ("check" if what == "check" else "tests")))
    if checklist is not None:
        lines += squad_checks.checklist_lines(checklist, t["slug"], chk,
                                              user=user)
    return data, "\n".join(lines)


def _quoted_commit(line):
    """``HASH subject`` with the subject quoted (an agent reads it)."""
    from pmtool import ref_fence
    sha, _, subject = line.partition(" ")
    return "%s %s" % (sha, ref_fence.quote(subject, 200, user=False))


def _review_target(ctx, t, root, base, against=None):
    """Branch ``pm review`` checks the merge against.

    ``--against`` wins; otherwise a squad task's integration branch
    ``squad/<name>`` once it exists (that is what ``pm merge --into`` will
    hit), else the base.
    """
    if against:
        if not gitops.branch_exists(root, against):
            raise PMError("--against branch %r does not exist in %s"
                          % (against, root))
        return against
    if t.get("squad"):
        sbranch = "squad/" + t["squad"]
        if gitops.branch_exists(root, sbranch):
            return sbranch
    return base


def _scope_check(ctx, t, files):
    """Changed ``files`` outside the scope of task ``t``'s squad.

    None when the task has no squad. Otherwise ``{squad, out_of_scope:
    [{path, owner}], note?}``; ``owner`` is the owning squad, "no squad",
    or "ambiguous: ..." when two squads tie on the path. If the squad no
    longer exists or has an empty scope, nothing is flagged and ``note``
    says so.
    """
    name = t.get("squad")
    if not name:
        return None
    from pmtool import squads
    sq = squads.get_squad(ctx.conn, ctx.project, name)
    if sq is None:
        return {"squad": name, "out_of_scope": [],
                "note": "squad %r no longer exists; scope not checked"
                        % name}
    if not sq["scope"]:
        return {"squad": name, "out_of_scope": [],
                "note": "squad %r has no scope; scope not checked" % name}
    if sq.get("archived"):
        return {"squad": name, "out_of_scope": [],
                "note": "squad %r is archived and owns no paths; scope not "
                        "checked" % name}
    out = []
    for path in files:
        try:
            owner = squads.squad_of_path(ctx.conn, ctx.project, path)
        except ValueError as e:
            out.append({"path": path, "owner": "ambiguous: %s" % e})
            continue
        if owner != name:
            out.append({"path": path,
                        "owner": "squad %s" % owner if owner else "no squad"})
    return {"squad": name, "out_of_scope": out}


RECOVER_DIRTY_CAP = 20
RECOVER_STARTING_S = 120    # an open run younger than this is "starting"


def _run_just_started(ctx, t):
    """True if the task's open run started under RECOVER_STARTING_S ago."""
    from pmtool import runs
    open_runs = [r for r in runs.list_runs(ctx.conn, ctx.project, t["slug"])
                 if r["finished"] is None]
    if not open_runs:
        return False
    started = runs._ts(open_runs[-1]["started"])
    if started is None:
        return False
    age = (datetime.now(timezone.utc) - started).total_seconds()
    return age < RECOVER_STARTING_S


def _recover_worktree(root, branch):
    """``(path, dirty_paths)`` for the worktree that has ``branch`` checked
    out; ``(None, [])`` when there is none or its directory is gone."""
    path = gitops.worktree_for_branch(root, branch)
    if not path or not os.path.isdir(path):
        return None, []
    try:
        if not gitops.worktree_dirty(path):
            return path, []
        return path, gitops.worktree_changes(path)
    except GitError:
        return path, []


def _recover_reset(ctx, t, branch, exists, why):
    """Apply a ``reset``: close the open run as abandoned, move the task to
    backlog with owner ``pm``, clear its branch if that branch is gone."""
    from pmtool import runs
    run_closed = None
    if runs.summary(ctx.conn, ctx.project, t["slug"])["open"]:
        run_closed = runs.finish_run(ctx.conn, ctx.project, t["slug"],
                                     "abandoned", "closed by pm recover")["run"]
    fields = {"status": "backlog", "owner": "pm"}
    branch_cleared = bool(t["branch"]) and not exists
    if branch_cleared:
        fields["branch"] = None
    moved = db.update_task(ctx.conn, ctx.project, t["slug"], **fields)
    _note(ctx, moved, "recover: reset to backlog (%s %s)" % (branch, why))
    return {"run_closed": run_closed, "owner": "pm",
            "branch_cleared": branch_cleared}


def cmd_recover(ctx, args):
    if db.get_project(ctx.conn, ctx.project) is None:
        # First run in this repo: nothing can be in progress yet.
        return ({"project": ctx.project, "base": None,
                 "apply": bool(args.apply), "tasks": []},
                "no in_progress tasks")
    squad = _squad_filter(ctx, args)
    tasks = [t for t in db.list_tasks(ctx.conn, ctx.project,
                                      status="in_progress")
             if _in_squad_filter(t, squad)]
    root = ctx.repo_root() if tasks else None
    base = _base_branch(ctx, root) if tasks else None
    results, lines = [], []
    for t in tasks:
        branch = t["branch"] or "pm/" + t["slug"]
        if t["owner"] == "you":
            # The user's task: report it, never change it.
            lines.append("held: %s (owner you)" % t["slug"])
            results.append({"slug": t["slug"], "branch": branch,
                            "action": "held", "applied": False})
            continue
        from pmtool import worker_runtime
        worker = worker_runtime.recover_info(ctx, t["slug"])
        if worker and worker["alive"]:
            # A `pm worker` process is still working on it: leave it be.
            lines.append("running: %s (pm worker pid %s, run #%s)"
                         % (t["slug"], worker["pid"], worker["run"]))
            results.append({"slug": t["slug"], "branch": branch,
                            "action": "running", "applied": False,
                            "worker": worker})
            continue
        exists = gitops.branch_exists(root, branch)
        ahead = gitops.branch_commits(root, base, branch) if exists else None
        worktree, dirty = _recover_worktree(root, branch)
        extra = {"worktree": worktree, "dirty": dirty[:RECOVER_DIRTY_CAP],
                 "dirty_count": len(dirty), "worker": worker}
        dirty_txt = "%s: %d uncommitted file(s)" % (worktree, len(dirty))
        applied = False
        if ahead:
            action = "needs_review"
            lines.append("needs review: %s (%s, %d commit(s) ahead of %s%s)"
                         % (t["slug"], branch, ahead, base,
                            "; " + dirty_txt if dirty else ""))
        elif dirty:
            # A dead worker left uncommitted work: never reset it.
            action = "needs_resume"
            lines.append("needs resume: %s (%s)" % (t["slug"], dirty_txt))
        elif not exists and _run_just_started(ctx, t):
            # A worker that just started and hasn't made its branch yet.
            action = "starting"
            lines.append("starting: %s (%s: no branch yet, run started "
                         "under %ds ago)" % (t["slug"], branch,
                                             RECOVER_STARTING_S))
        else:
            action = "reset"
            why = "no commits ahead of %s" % base if exists else "no branch"
            done = {"run_closed": None, "owner": t["owner"],
                    "branch_cleared": False}
            if args.apply:
                done = _recover_reset(ctx, t, branch, exists, why)
                applied = True
            extra.update(done)
            done_txt = ""
            if applied:
                done_txt = " -> moved to backlog, owner pm"
                if done["run_closed"] is not None:
                    done_txt += ", run #%d abandoned" % done["run_closed"]
                if done["branch_cleared"]:
                    done_txt += ", branch cleared"
            lines.append("reset: %s (%s: %s)%s"
                         % (t["slug"], branch, why, done_txt))
        if worker:
            lines[-1] += "; pm worker run #%s %s" % (
                worker["run"], worker_runtime.exit_text(worker))
        results.append(dict({"slug": t["slug"], "branch": branch,
                             "branch_exists": exists, "ahead": ahead,
                             "action": action, "applied": applied}, **extra))
    if not results:
        lines.append("no in_progress tasks")
    elif not args.apply and any(r["action"] == "reset" for r in results):
        lines.append("(dry run; pass --apply to move reset tasks to backlog)")
    stuck = _stuck_launches(ctx, squad)
    if stuck:
        from pmtool import launch_claim
        lines += launch_claim.stuck_lines(stuck)
    return ({"project": ctx.project, "base": base, "apply": bool(args.apply),
             "squad": squad, "tasks": results, "stuck_launches": stuck},
            "\n".join(lines))


def _stuck_launches(ctx, squad):
    """Launch claims held too long by a live pm process
    (:func:`pmtool.launch_claim.stuck_claims`), within ``--squad``'s
    filter: that squad's own claim and its tasks' workers'. Reads only;
    never changes them (the line says how to stop the process)."""
    from pmtool import launch_claim
    out = []
    for c in launch_claim.stuck_claims(ctx.conn, ctx.project):
        if squad is not None:
            if c["kind"] == "squad":
                if c["name"] != squad:
                    continue
            elif c["kind"] == "worker":
                t = db.get_task(ctx.conn, ctx.project, c["name"])
                if t is None or not _in_squad_filter(t, squad):
                    continue
            else:
                continue
        out.append(c)
    return out


HELD_STATUSES = ("backlog", "blocked")


_BLOCKED_ON = {"pm": "waiting on the PM (an escalation)",
               "worker": "waiting on a worker"}


def _merge_guard(t):
    """Raise PMError if ``t`` must not be merged, with the real reason:
    already ``done``; owned by ``you`` (the user is holding it); blocked
    (on whom, and its last note); or in ``backlog`` (nothing says its
    work is finished). ``pm merge --force`` skips this check (and only
    this one)."""
    from pmtool import ref_fence
    slug = t["slug"]
    if t["status"] == "done":
        raise PMError("task %s is already done; nothing to merge (move it "
                      "back to review first, or pass --force)" % slug)
    if t.get("owner") == "you":
        raise PMError("task %s is owned by you (the user is holding it); set "
                      "its owner back (e.g. `pm task move %s %s --owner pm`) "
                      "or pass --force" % (slug, slug, t["status"]))
    if t["status"] == "blocked":
        note = [ln for ln in (t.get("notes") or "").splitlines()
                if ln.strip()]
        raise PMError("task %s is blocked, %s%s; unblock it first (`pm task "
                      "move %s review` once its branch is reviewed) or pass "
                      "--force" % (
                          slug, _BLOCKED_ON.get(t.get("owner"),
                                                "owner %s" % t.get("owner")),
                          ("; its note: %s" % ref_fence.quote(note[-1],
                                                              cap=200))
                          if note else "", slug))
    if t["status"] == "backlog":
        raise PMError("task %s is in backlog: nothing says its work is "
                      "finished; once its branch is reviewed, move it to "
                      "review or in_progress (`pm task move %s review`), or "
                      "pass --force" % (slug, slug))


def _close_run_after_merge(ctx, t, data, lines, *, tested_sha=None):
    """Close the task's open worker run, if any, as ``ok`` after a merge.

    Sets ``data["run_closed"]`` (the ``run_finish`` data, or None) and
    appends a warning line when it closed one."""
    from pmtool import runs
    closed = None
    if runs.summary(ctx.conn, ctx.project, t["slug"])["open"]:
        closed = runs.finish_run(ctx.conn, ctx.project, t["slug"], "ok",
                                 verdict="closed by pm merge")
        lines.append("warning: closed open run #%d of %s (closed by pm merge)"
                     % (closed["run"], t["slug"]))
    data["run_closed"] = closed
    from pmtool import kb_run_records
    sha = data.get("merge_sha") or data.get("sha")
    checked_sha = tested_sha or (
        sha if (data.get("tests") or {}).get("returncode") == 0 else None)
    summary = kb_run_records.merge_pass(
        ctx.conn, ctx.project, t["slug"], checked_sha)
    if summary is not None and closed and closed.get("kb"):
        summary = dict(closed["kb"],
                       outcomes=closed["kb"]["outcomes"] + summary["outcomes"])
    data["kb_reminder"] = kb_run_records.reminder(summary)
    if data["kb_reminder"]:
        lines.append(data["kb_reminder"]["text"])
    # A finished spike's write-up becomes its knowledge base page, read
    # from the merged tree (pmtool.kb_spike; never refuses the merge).
    from pmtool import kb_spike
    kb_spike.after_finish(ctx, t, [data.get("merge_sha") or data.get("sha")],
                          data, lines)
    # A plugin built from a plugin suggestion: recorded as arrived, never
    # enabled (pmtool.plugin_suggest_arrive; never refuses the merge).
    from pmtool import plugin_suggest_arrive
    plugin_suggest_arrive.note(ctx, t, data, lines)


def cmd_merge(ctx, args):
    # Everything used after the merge is imported before it: once the merge
    # rewrites the checkout, a module imported here for the first time is
    # the new code over the old modules already loaded (that ended the
    # roadmap-store merge in an AttributeError; pmtool/board_refresh.py).
    from pmtool import (board_refresh, flaky, kb_run_records,  # noqa: F401
                        kb_spike, merge_train, plugin_suggest_arrive, runs,
                        squad_checks)
    args.wait_s, leftover = merge_train.parse_wait(getattr(args, "wait",
                                                           None))
    if leftover is not None:  # `pm merge --wait SLUG`
        args.slugs = list(args.slugs) + [leftover]
    if len(args.slugs) != 1 or args.ready or args.prepare:
        # Several slugs, --ready or --prepare: see pmtool.merge_train.
        return merge_train.cmd_merge_many(ctx, args)
    t = _get_task(ctx, args.slugs[0])
    if not getattr(args, "force", False):
        _merge_guard(t)
    into = (getattr(args, "into", None) or "").strip()
    # What checks the work instead of test_cmd, and the user's acceptance
    # when the squad's type asks for it; --force skips neither
    # (pmtool/squad_checks.py).
    args.squad_check = _squad_check(ctx, args, t, into)
    # Plugin vetoes (before_merge hooks); --force does not skip them.
    from pmtool.plugins import boot
    boot.before_merge(ctx, t, args)
    target = into or _base_branch(ctx, ctx.repo_root())
    branches = [t["branch"] or "pm/" + t["slug"]]
    if into and not into.startswith("squad/"):
        # merge_into_squad refuses it; don't leave a lock file named so.
        targets, branches = [], branches + [into]
    else:
        targets = [target]
    with merge_train.merge_lock(ctx.project, targets, wait=args.wait_s,
                                branches=branches):
        try:
            if getattr(args, "into", None):
                from pmtool import squad_merge
                data, text = squad_merge.merge_into_squad(ctx, args, t)
            else:
                data, text = _merge_into_base(ctx, args, t)
        except gitops.MergeError as e:
            if "tests" in e.info:
                failure = e.info["tests"].get("_failure", {"failed_tests": []})
                reminder = kb_run_records.merge_failure(
                    ctx, t, branches[0], target, failure)
                e.info["merge_failure"] = dict(failure, kb_reminder=reminder)
            raise
        lines = [text] if text else []
        _close_run_after_merge(ctx, t, data, lines)
    if not getattr(args, "into", None):
        board_refresh.after_merge(args, data, lines)
    return data, "\n".join(lines)


def _squad_check(ctx, args, t, into=""):
    """:func:`pmtool.squad_checks.plan` for merging task ``t`` (its squad,
    or the squad of ``--into squad/NAME``); PMError when the squad's type
    can't be used or the user hasn't accepted the branch its type asks
    them to accept."""
    from pmtool import squad_checks
    squad = t.get("squad") or (into[len("squad/"):]
                               if into.startswith("squad/") else None)
    p = squad_checks.for_task(ctx, t, "pm merge", skip=args.no_tests,
                              squad=squad, repo=ctx.repo_root())
    if p["user"]:  # git is asked only when the type needs it
        why = squad_checks.acceptance_problem(
            ctx.conn, ctx.project, t, gitops.main_worktree(ctx.repo_root()),
            p)
        if why:
            raise PMError(why)
    return p


def _check_text(args, chk, tests, lines=None):
    """``tests passed (Ns)`` / ``check passed (Ns)`` / what ran nothing
    (:func:`pmtool.squad_checks.none_text`); with ``lines``, appends the
    line naming a type's check."""
    from pmtool import squad_checks
    if lines is not None and chk["shown"]:
        lines.append(squad_checks.source_line(chk))
    if tests is None:
        return squad_checks.none_text(chk, args.no_tests)
    return "%s passed (%ss)" % (squad_checks.verdict_word(chk),
                                tests["seconds"])


def _merge_into_base(ctx, args, t):
    root = ctx.repo_root()
    base = _base_branch(ctx, root)
    branch = t["branch"] or "pm/" + t["slug"]
    proj = db.get_project(ctx.conn, ctx.project) or {}
    chk = getattr(args, "squad_check", None) or _squad_check(ctx, args, t)
    test_cmd = chk["cmd"]
    from pmtool import merge_train
    from pmtool import squad_checks
    from pmtool import test_timeout
    with squad_checks.failing(chk):
        r = gitops.merge_branch(
            root, base, branch, test_cmd=test_cmd,
            timeout=test_timeout.for_ctx(ctx),
            message="Merge %s: %s" % (branch, t["title"]),
            test_in_checkout=merge_train.test_in_checkout(ctx),
            regenerate_cmd=merge_train.regenerate_cmd(ctx))
    short = r["merge_sha"][:7]
    db.update_task(ctx.conn, ctx.project, t["slug"], status="done",
                   notes="Merged into %s (%s)" % (base, short))
    from pmtool import check_output
    tests = check_output.tests_brief(r["tests"])
    db.log_event(ctx.conn, ctx.project, "merge", t["id"], {
        "branch": branch, "base": base, "merge_sha": r["merge_sha"],
        "head_before": r["head_before"], "tests": tests, "repo": root,
        "worktree": r["worktree"], "worktree_removed": r["worktree_removed"],
        "branch_deleted": r["branch_deleted"], "warnings": r["warnings"],
        **squad_checks.event_field(chk)})
    push = None
    if proj.get("auto_push") and not args.no_push:
        push = _push_base(ctx, root, base, t, r)
    data = {"project": ctx.project, "slug": t["slug"], "branch": branch,
            "base": base, "merge_sha": r["merge_sha"], "tests": tests,
            "worktree_removed": r["worktree_removed"],
            "branch_deleted": r["branch_deleted"],
            "warnings": r["warnings"], "push": push}
    if r["regenerated"]:     # only with the pref merge.regenerate
        data["regenerated"] = r["regenerated"]
    if chk["shown"]:
        from pmtool import squad_checks
        data["check"] = squad_checks.public(chk)
    extra = []
    ttext = _check_text(args, chk, tests, extra)
    lines = ["merged %s into %s (%s), %s; %s done"
             % (branch, base, short, ttext, t["slug"])] + extra
    note = gitops.regenerate_note(r["regenerated"])
    if note:
        lines.append(note)
    if r["worktree_removed"]:
        lines.append("removed worktree %s" % r["worktree"])
    if push and push["pushed"]:
        lines.append("pushed %s to %s" % (base, push["remote"]))
    lines += ["warning: " + w for w in r["warnings"]]
    from pmtool import flaky
    flaky.report(ctx, args, data, lines,
                 r["tests"]["output"] if r["tests"] else "",
                 "pm merge %s (%s into %s, %s)" % (t["slug"], branch, base,
                                                   short),
                 from_task=t["slug"])
    return data, "\n".join(lines)


def _push_base(ctx, root, base, t, r):
    """Push ``base`` after a merge (auto_push); appends to r["warnings"].

    ``t`` is the merged task, or None for a merge with no task (e.g. a
    squad integration branch); its id goes on the push events.

    Returns ``{pushed, remote, error}``. A rejected or failed push keeps
    the merge, logs ``push_failed`` and pauses auto-push (see
    ``db.push_paused``) until ``pm project set --auto-push``.
    """
    paused = db.push_paused(ctx.conn, ctx.project)
    if paused is not None:
        err = ("auto-push paused since a push failed (event #%d); fix it, "
               "push %s yourself, then `pm project set --auto-push` to "
               "resume" % (paused["id"], base))
        r["warnings"].append(err)
        return {"pushed": False, "remote": None, "error": err}
    task_id = t["id"] if t else None
    p = gitops.push_branch(root, base)
    if p["pushed"]:
        db.log_event(ctx.conn, ctx.project, "push", task_id, {
            "branch": base, "remote": p["remote"],
            "merge_sha": r["merge_sha"]})
        return {"pushed": True, "remote": p["remote"], "error": None}
    if p["skipped"]:
        err = "not pushing %s: %s" % (base, p["output"])
        r["warnings"].append(err)
        return {"pushed": False, "remote": None, "error": err}
    err = "push of %s to %s failed: %s" % (base, p["remote"],
                                           p["output"] or "unknown error")
    db.log_event(ctx.conn, ctx.project, "push_failed", task_id, {
        "branch": base, "remote": p["remote"], "merge_sha": r["merge_sha"],
        "error": p["output"]})
    r["warnings"].append(err + "; the merge stays, auto-push is paused "
                         "until `pm project set --auto-push`")
    return {"pushed": False, "remote": p["remote"], "error": err}


def register_git(sub):
    add_command(sub, "orient", cmd_orient,
                "repo snapshot plus project open-task counts")
    r = add_command(sub, "review", cmd_review, "review a task's branch")
    r.add_argument("slug")
    r.add_argument("--no-tests", action="store_true",
                   help="skip the project's test command")
    r.add_argument("--test-branch-only", action="store_true",
                   help="test the branch alone instead of merged into "
                        "the target")
    r.add_argument("--against", metavar="BRANCH",
                   help="check the merge against BRANCH (default: the "
                        "task's squad/NAME branch if it exists, else the "
                        "base); own commits are those in neither BRANCH "
                        "nor the base")
    m = add_command(sub, "merge", cmd_merge,
                    "merge a reviewed task branch into the base (several "
                    "slugs or --ready: one tested batch)")
    m.add_argument("slugs", nargs="*", metavar="SLUG",
                   help="task to merge; two or more merge as one batch, "
                        "tested once (see pmtool/merge_train.py)")
    m.add_argument("--ready", action="store_true",
                   help="batch every ready task of the active sprint: "
                        "in_progress or review, owner not you, no squad, "
                        "latest run finished ok, branch has new commits")
    m.add_argument("--prepare", action="store_true",
                   help="instead of merging, merge the base into each "
                        "task's branch in its worktree and run test_cmd, "
                        "concurrently; commit that merge only when clean "
                        "and passing")
    m.add_argument("--jobs", type=int, metavar="N",
                   help="--prepare: tasks prepared at once (default: CPU "
                        "count)")
    m.add_argument("--max-test-runs", type=int, metavar="N",
                   help="batch: most test runs for the combined run plus "
                        "bisection (default grows with the batch size)")
    m.add_argument("--no-tests", action="store_true",
                   help="skip the project's test command after merging")
    m.add_argument("--no-push", action="store_true",
                   help="don't push the base this time (with auto_push on)")
    m.add_argument("--no-serve", action="store_true",
                   help="don't restart the board server when the merge "
                        "changed its code")
    m.add_argument("--force", action="store_true",
                   help="merge even if the user is holding the task (owner "
                        "you, backlog, blocked) or it is done; other checks "
                        "still apply")
    m.add_argument("--into", metavar="squad/NAME",
                   help="merge into a squad's integration branch (in its "
                        "own worktree) instead of the base; never pushed")
    from pmtool import flaky, merge_train
    merge_train.add_wait_arg(m)
    flaky.add_no_triage_arg(m)
    rc = add_command(sub, "recover", cmd_recover,
                     "check in_progress tasks after an interruption")
    rc.add_argument("--apply", action="store_true",
                    help="move tasks with no work to backlog")
    rc.add_argument("--squad", metavar="NAME|-",
                    help="only this squad's tasks; - for supervisor-level")


REGISTRARS = [register_project, register_task, register_sprint,
              register_views, register_git]


# ---------------------------------------------------------------- parser

def _add_globals(p, suppress):
    kw = {"default": argparse.SUPPRESS} if suppress else {}
    p.add_argument("-p", "--project", metavar="NAME",
                   help="project name (default: git repo directory name)",
                   **kw)
    p.add_argument("--repo", metavar="PATH",
                   help="repository path for git commands (default: cwd)",
                   **kw)
    p.add_argument("--json", action="store_true",
                   help="print one JSON document", **kw)
    p.add_argument("--no-plugins", action="store_true",
                   help="run with every plugin unmounted (as PM_NO_PLUGINS=1)",
                   **kw)


_COMMON_PARENT = []


def _common_parent():
    """The parent parser that gives every subcommand the global options.
    One per process: argparse only reads a parent (its actions are shared
    by the children, and no subcommand sets a default for them), and
    building one per subcommand was about 40% of a full build."""
    if not _COMMON_PARENT:
        p = _Parser(add_help=False)
        _add_globals(p, suppress=True)
        _COMMON_PARENT.append(p)
    return _COMMON_PARENT[0]


def add_command(subparsers, name, func, help=None):
    """Add a subcommand that also accepts the global options.

    ``func(ctx, args) -> (data, text)``; pass None for a command group that
    only has nested subcommands. Under a lazy build (``pmtool.lazy_parser``)
    the parser returned records what is added to it.
    """
    if isinstance(subparsers, lazy_parser.LazySubparsers):
        return subparsers.add(name, func, help)
    p = subparsers.add_parser(name, help=help, description=help,
                              parents=[_common_parent()])
    if func is not None:
        p.set_defaults(func=func)
    return p


def subcommands(subparsers, name):
    """The nested subparsers of command ``name`` (e.g. ``task``), so a
    plugin can add ``pm task <new>`` with :func:`add_command`."""
    if isinstance(subparsers, lazy_parser.LazySubparsers):
        found = subparsers.choices[name].subparsers()
        if found is None:
            raise KeyError("command %r has no subcommands" % name)
        return found
    for a in subparsers.choices[name]._actions:
        if isinstance(a, argparse._SubParsersAction):
            return a
    raise KeyError("command %r has no subcommands" % name)


def _argv_opt(argv, short, long):
    """The value of option ``short``/``long`` in ``argv`` (last one wins),
    or None; a pre-scan, before the parser exists."""
    value = None
    argv = list(argv or ())
    for i, a in enumerate(argv):
        if a in (short, long) and i + 1 < len(argv):
            value = argv[i + 1]
        elif a.startswith(long + "="):
            value = a.split("=", 1)[1]
    return value


def _plugin_scope(argv):
    """(project, repo root) for mounting plugins, from ``-p/--project`` and
    ``--repo`` in ``argv`` (else the cwd's repository). Never raises."""
    project = _argv_opt(argv, "-p", "--project")
    repo = _argv_opt(argv, None, "--repo") or os.getcwd()
    try:
        root = gitops.repo_root(repo)
    except Exception:
        root = None
    if not (project or "").strip():
        try:
            project = detect_project(repo)
        except Exception:
            project = None
    return (project or "").strip() or None, root


def _command_name(argv):
    """The subcommand ``argv`` names (its first positional argument)."""
    skip = False
    for a in argv or ():
        if skip:
            skip = False
        elif a in ("-p", "--project", "--repo"):
            skip = True
        elif not a.startswith("-"):
            return a
    return None


_HELP_FLAGS = ("-h", "--help")


# Built-in commands that only read. No plugin command, veto (before_merge,
# before_run_start) or runner can apply to them; only an event hook could,
# and only if the command logs an event. So pm main() reads no plugin state
# for them (about 30 ms: the kernel, its state read, install_guard): the
# events they log are kept, and plugins are mounted after the command only
# if there are any (_flush_deferred). Keyed by command path, with the
# handler argparse must pick (pm_gate.handler_name; status and task show
# are wrapped by milestone_cli and comment_cli): another handler (a new
# wrapper) mounts the plugins before the command, as before.
_READS = {("status",): "pmtool.milestone_cli.cmd_status",
          ("next",): "pmtool.cli.cmd_next",
          ("log",): "pmtool.cli.cmd_log",
          ("orient",): "pmtool.cli.cmd_orient",
          ("task", "show"): "pmtool.comment_cli.cmd_task_show",
          ("task", "list"): "pmtool.cli.cmd_task_list",
          ("request", "wait"): "pmtool.request_wait.cmd_wait"}
_DEFERRED_EVENTS = []   # (event id, kind) a read logged while it waited


def _read_command(argv):
    """The handler name of the :data:`_READS` command ``argv`` names, or
    None (a pre-scan, before the parser exists)."""
    tokens = list(argv)
    i, first = lazy_parser.next_command(tokens, _TOP_VALUE_OPTS)
    if first is None:
        return None
    if (first,) in _READS:
        return _READS[(first,)]
    _, second = lazy_parser.next_command(tokens[i + 1:], _TOP_VALUE_OPTS)
    return _READS.get((first, second))


def _note_deferred(event_id, kind=None):
    """``db._on_log`` while a read's plugin mount waits."""
    _DEFERRED_EVENTS.append((event_id, kind))


def _settle_plugins(deferred, args, argv, plugins):
    """After the parse: a deferred read (:data:`_READS`) keeps the events
    it logs for :func:`_flush_deferred`; a command line the pre-scan
    misread mounts the plugins now, as any other command does."""
    if not deferred:
        return
    if _handler(args) != deferred[0][0]:
        del deferred[:]
        build_parser(argv, plugins=plugins)
        return
    del _DEFERRED_EVENTS[:]
    if db._on_log is None:
        db._on_log = _note_deferred


def _handler(args):
    from pmtool import pm_gate  # (main imports it first)
    return pm_gate.handler_name(getattr(args, "func", None))


def _flush_deferred(deferred, argv):
    """After a read whose plugin mount waited: if it logged events, mount
    the enabled plugins as :func:`_mount_plugins` would have before it and
    hand them the events (``_flush_plugin_events`` dispatches them)."""
    if db._on_log is _note_deferred:
        db._on_log = None
    noted = list(_DEFERRED_EVENTS)
    del _DEFERRED_EVENTS[:]
    if not deferred or not noted:
        return
    from pmtool.plugins import boot
    if not boot.wanted():
        return
    project, root = _plugin_scope(argv)
    try:
        boot.mount_cli(deferred[0][1], project=project, repo_root=root)
    except lazy_parser.NeedFull:
        build_parser(argv)  # a plugin needs real parsers: mounts on them
    from pmtool.plugins import hooks
    for event_id, kind in noted:
        hooks.note_event(event_id, kind)


def _mount_plugins(sub, argv, defer=None):
    """Add the enabled plugins' commands (``pmtool.plugins.boot``). With
    no plugin enabled this costs one read-only pref read and imports no
    plugin code. ``pm plugin ...`` never mounts plugins, so a broken or
    hanging plugin can always be listed, disabled and removed.

    Plugin state is read only for a command line that runs a command
    (whose hooks may need the plugins) or names one that isn't built in
    (a plugin's own): a parser built with no command (``build_parser()``,
    ``build_parser([])``, ``pm``, ``pm --help``, ``pm --version``) and
    help for a built-in command open no database. With ``defer`` (a list,
    from :func:`main`) and no plugin kernel in this process yet, a
    :data:`_READS` command doesn't read it either: ``(handler, sub)`` is
    appended to ``defer`` instead (:func:`_settle_plugins`)."""
    command = _command_name(argv) if argv is not None else None
    if command is None or command == "plugin":
        return
    if command in sub.choices and any(a in _HELP_FLAGS for a in argv):
        return
    if (defer is not None and command in sub.choices and
            "pmtool.plugins.kernel" not in sys.modules):
        handler = _read_command(argv)
        if handler:
            defer.append((handler, sub))
            return
    from pmtool.plugins import boot
    if boot.wanted():
        project, root = _plugin_scope(argv)
        boot.mount_cli(sub, project=project, repo_root=root)


_PLUGIN_EPILOG = ("Commands added by enabled plugins aren't listed here (that "
                  "would open the database): pm plugin list shows the "
                  "plugins, and pm NAME --help works for their commands.")
_TOP_VALUE_OPTS = {"-p", "--project", "--repo"}
_SUBPARSERS = {"dest": "command", "metavar": "COMMAND", "required": True}


def build_parser(argv=None, plugins=True, lazy=False, defer=None):
    """The ``pm`` parser: the built-in commands, the ``*_cli`` modules'
    and, if ``plugins``, the enabled plugins' (``argv`` says which project
    and repo they mount for).

    ``lazy`` (what :func:`main` uses): real parsers only for the command
    ``argv`` names, stubs for the rest (``pmtool.lazy_parser``); a parse
    that lands on a stub sets ``lazy_parser.STUB`` and :func:`main`
    builds everything. Without it every parser is built. ``defer``: see
    :func:`_mount_plugins`."""
    import pmtool
    parser = _Parser(prog="pm", description="SkillPM project manager task store.",
                     epilog=_PLUGIN_EPILOG)
    _add_globals(parser, suppress=False)
    parser.add_argument("--version", action="version",
                        version="pm %s" % pmtool.__version__)
    if lazy and argv is not None:
        rec = lazy_parser.LazySubparsers(_SUBPARSERS)
        try:
            _register_all(rec, argv, plugins, defer)
        except lazy_parser.NeedFull:
            if defer is not None:
                del defer[:]
            return build_parser(argv, plugins=plugins, defer=defer)
        lazy_parser.build(rec, parser.add_subparsers(**_SUBPARSERS),
                          list(argv), add_command, _TOP_VALUE_OPTS)
        return parser
    _register_all(parser.add_subparsers(**_SUBPARSERS), argv, plugins, defer)
    return parser


def _register_all(sub, argv, plugins, defer=None):
    for register in REGISTRARS:
        register(sub)
    stubs = {}
    if isinstance(sub, lazy_parser.LazySubparsers) and argv is not None:
        # A lazy build imports only the modules of the command it runs;
        # the others' commands are stubs from the index (pmtool.cli_index).
        from pmtool import cli_index
        _, command = lazy_parser.next_command(list(argv), _TOP_VALUE_OPTS)
        stubs = cli_index.stubs_for(command, PLUGINS)
    for mod in PLUGINS:
        if mod in stubs:
            for name, help in stubs[mod]:
                sub.add_stub(name, help)
        else:
            importlib.import_module(mod).register(sub)
    if plugins and defer is None:
        _mount_plugins(sub, argv)
    elif plugins:
        _mount_plugins(sub, argv, defer)


# ---------------------------------------------------------------- main

def _emit_json(obj, stream=None):
    stream = stream or sys.stdout
    stream.write(json.dumps(obj, indent=2, sort_keys=True,
                            ensure_ascii=False, default=str) + "\n")


def _fail(msg, as_json, usage=None, merge_failure=None):
    # Secret- and generated-looking values never reach the terminal, logs
    # or transcripts, whatever raised the error (pmtool.usage_mask). Names
    # pm made itself (usage_mask.own) stay readable, except in a usage
    # error: that echoes what the caller typed.
    from pmtool import usage_mask
    keep = usage_mask.take_own()
    msg = usage_mask.elide(" ".join(str(msg).split()),
                           keep=() if usage else keep) or "error"
    # An agent reads it without bidi, zero-width or control characters
    # (names it echoes are quoted where it is built: pmtool/ref_fence.py).
    from pmtool import ref_fence
    msg = ref_fence.error_text(msg)
    sys.stderr.write("pm: error: %s\n" % msg)
    if usage:
        sys.stderr.write(usage + "\n")
    data = {"error": msg}
    if merge_failure is not None:
        from pmtool import merge_test_failures
        from pmtool import text_mask
        data.update(text_mask.mask_value(merge_failure))
        if not as_json:
            for line in merge_test_failures.text_lines(merge_failure):
                sys.stderr.write(ref_fence.error_text(usage_mask.elide(line))
                                 + "\n")
            if merge_failure.get("kb_reminder"):
                sys.stderr.write(merge_failure["kb_reminder"]["text"] + "\n")
    if as_json:
        _emit_json(data)
    return 2


def _unsettled_home(argv):
    """The refusal every command gets while pm's data is being moved (an
    unfinished ``pm home migrate``) or was moved from under ``PM_DB``, or
    None. Asked when a command fails before it opens the database, which
    would otherwise say something else first: argparse's usage error
    (``pm insights answer`` with no arguments: its one required argument
    is a group, which a filled-in command line missed) or the command's
    own checks (``pm merge`` with no slug). ``pm home`` keeps its own
    errors: it is how the move is finished."""
    _, command = lazy_parser.next_command(list(argv), _TOP_VALUE_OPTS)
    if command == "home":
        return None
    from pmtool import home
    try:
        home.check_db_file(db.db_path())
    except (home.MigrationInProgress, home.DatabaseMoved) as e:
        return str(e)
    except Exception:  # noqa: BLE001 - anything else: the usage error
        return None
    return None


def _err_text(e):
    if isinstance(e, KeyError) and e.args:
        return str(e.args[0])
    return str(e)


def _plugins_off(argv):
    """True when this run has plugins off (``--no-plugins`` or
    ``PM_NO_PLUGINS``); says so on stderr. ``--no-plugins`` unmounts a
    kernel this process already has (tests call ``main`` many times)."""
    flag = "--no-plugins" in argv
    from pmtool.plugins import boot
    env = boot.disabled()
    if not (flag or env):
        return False
    if flag and "pmtool.plugins.kernel" in sys.modules:
        boot.reset()
    sys.stderr.write("pm: plugins are off for this run (%s): no plugin "
                     "commands, hooks or vetoes\n"
                     % ("--no-plugins" if flag else "PM_NO_PLUGINS is set"))
    return True


def _flush_plugin_events(argv):
    """Hand this run's committed events to the plugins' event hooks
    (after the output is written). A no-op unless a hook was mounted."""
    if "pmtool.plugins.hooks" not in sys.modules:
        return
    from pmtool.plugins import boot
    boot.flush_events("cli", repo=_argv_opt(argv, None, "--repo")
                      or os.getcwd())


def main(argv=None):
    if "PM_SOURCE_RUN" in os.environ:
        args = sys.argv[1:] if argv is None else argv
        return _fail("A source program cannot run pm commands.", "--json" in args)
    if argv is None:
        argv = sys.argv[1:]
    argv = list(argv)
    from pmtool import hosts
    if hosts.is_skill():
        # A Skill board saved job run: its own gate and typed commands, in
        # this process, before the parser, plugins and global options, with
        # no way back to the general dispatcher (docs/skill-board.md, 4).
        from pmtool import skill_commands
        return skill_commands.main(argv)
    if argv == ["skill", "schedule", "tick"] and \
            os.environ.get("PM_SCHEDULER_TOKEN") is not None:
        # The scheduler's timer: its tick, before the parser and plugins
        # (pmtool/skill_schedule_install.py, timer_main).
        from pmtool import skill_schedule_install
        return skill_schedule_install.timer_main()
    off = _plugins_off(argv)
    deferred = []  # a read's plugin mount, waiting (_mount_plugins)
    # Git answers that can't change during this command are asked once
    # (gitops.invocation_cache lists them); the next command asks again.
    with gitops.invocation_cache():
        try:
            return _main(argv, plugins=not off, deferred=deferred)
        finally:
            _flush_deferred(deferred, argv)
            _flush_plugin_events(argv)
            # A --json run must not leave the next in-process caller (a
            # handler called directly, a test) rendering as for the user.
            fence = sys.modules.get("pmtool.ref_fence")
            if fence is not None:
                fence.json_run(False)


def _main(argv, plugins=True, deferred=None):
    from pmtool import pm_gate  # the PM-only commands (docs/hosts.md)
    from pmtool import ref_fence
    as_json = "--json" in argv
    # --json is data: nothing in it is quoted for an agent reader.
    ref_fence.json_run(as_json)
    argv, force_pm = pm_gate.take_force_flag(argv)
    try:
        parser = build_parser(argv, plugins=plugins, lazy=True,
                              defer=deferred)
        args = parser.parse_args(argv)
        if getattr(args, lazy_parser.STUB, False):
            # The pre-scan misread this command line: build every parser.
            if deferred is not None:
                del deferred[:]
            parser = build_parser(argv, plugins=plugins, defer=deferred)
            args = parser.parse_args(argv)
        _settle_plugins(deferred, args, argv, plugins)
    except _UsageError as e:
        # The home's refusal comes first, as for a line that parses.
        refused = _unsettled_home(argv)
        if refused:
            return _fail(refused, as_json)
        return _fail(e.args[0], as_json, usage=e.args[1])
    except SystemExit as e:  # --help
        return e.code if isinstance(e.code, int) else 0
    ctx = Context(args)
    try:
        pm_gate.check(ctx, args, force=force_pm)
        data, text = args.func(ctx, args)
        # What waits on the PM leads the commands it runs between steps.
        from pmtool import needs_pm
        data, text = needs_pm.decorate(ctx, args, data, text,
                                       pm_gate.handler_name(args.func))
        # A squad lead's unread messages lead the commands it runs
        # between tasks (docs/squad-messages.md, section 12.1).
        from pmtool import squad_reach
        data, text = squad_reach.decorate(ctx, args, data, text,
                                          pm_gate.handler_name(args.func))
        # An output with others' words quoted in it says once, last, that
        # quoted text is data (agent readers only; pmtool/ref_fence.py).
        if not ctx.json:
            from pmtool import ref_fence
            text = ref_fence.framed(ref_fence.once(text))
    except (ValueError, KeyError, GitError, PMError, sqlite3.Error,
            OSError) as e:
        # A command's own checks may fail before it opens the database:
        # the home's refusal still comes first.
        refused = _unsettled_home(argv)
        failure = (e.info.get("merge_failure")
                   if isinstance(e, gitops.MergeError) and not refused else None)
        return _fail(refused or _err_text(e), ctx.json, merge_failure=failure)
    finally:
        ctx.close()

    def emit():
        if ctx.json:
            _emit_json(data)
        elif text:
            sys.stdout.write(text + "\n")
    claim = getattr(ctx, "lead_claim", None)
    if claim:  # a lead's messages are read once this output is out (12.1)
        from pmtool import squad_claim
        return squad_claim.deliver(claim, emit, ctx.exit_code)
    emit()
    return ctx.exit_code


if __name__ == "__main__":
    # Run as `python3 -m pmtool.cli`, `python3 pmtool/cli.py` or through
    # runpy, this file is the module __main__, a second copy of pmtool.cli:
    # its handlers would be named __main__.cmd_* and miss every table keyed
    # on pmtool.cli.* (the PM-only gate first), and its PMError would not be
    # the one other modules raise. Hand over to the real module, as bin/pm
    # and `python3 -m pmtool` do (tests/test_gate_entry_points.py).
    from pmtool.cli import main as _main_of_pmtool_cli
    sys.exit(_main_of_pmtool_cli())
