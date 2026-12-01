"""The knowledge base's first page: how pm is set up on this project
(task kb-starter-entry-on-setup; docs/kb/design.md, "pm's own page").

When a project is created while the knowledge base is on (``pm project
set``, ``pm task add`` or ``pm sprint add`` on a new project), pm adds one
page, slug :data:`SLUG` (:data:`ALT_SLUG` when that is taken), tag
:data:`TAG`, so a new project's knowledge base is never empty and its
first worker's brief has something true in it. The page is written only
from what pm has stored or can see (:func:`facts`): the repository, the
base branch, the test command, the conventions (quoted), how workers work,
where pm runs from and keeps its data, the board, and pm's version. Nothing
is invented and no model is asked.

**pm's own.** Its author is :data:`pmtool.kb.FACTS_AUTHOR` (shown as "pm
itself, from stored facts"), never an agent's or the user's, and every
write pm makes to it carries :data:`OWNER_KEY` in its ``kb_add``/
``kb_edit`` event: ``{"setup": {"block", "version", "versions", "root",
"host"}}``. That is how pm finds its page and tells its own last text from
a person's edit.

**It stays true.** The facts live between two marker lines (:data:`START`,
:data:`END`); pm rewrites only that block, when a fact changes (``pm
project set``, the board's Settings, a new pm version), and keeps the old
text in the page's history. Everything outside the block is the project's
own and is never changed. When someone edited inside the block since pm
last wrote it, or removed the markers, pm leaves the page as it is and
says so; ``pm kb setup --force`` rewrites the block anyway (a page without
markers gets the block on top, the rest kept below).

**The repository.** pm knows it only from a command run inside it. A
project set up from the board alone has a page that says "not known
yet"; the first ``pm kb brief`` run inside the repository records it
(:func:`record_root`), as ``pm project set`` and ``pm kb setup`` there
do, and Settings > Project says which one the page names or that it is
not known yet (:func:`root_info`, ``GET /api/projects/<name>/kb-setup``).

**Existing projects.** ``pm project set`` adds the page to a project whose
knowledge base has no live entries; ``pm kb setup`` adds or refreshes it
for any project (idempotent). A page the user removed is left removed; one
purged is added again only by ``pm kb setup``. With the knowledge base off
nothing is written: the page comes with the next ``pm project set`` (or
``pm kb setup``) after it is turned on.

**Versions.** The block ends with a short "pm on this machine" record: the
version, when the page was first written, and one line per version change
pm saw since (the last :data:`VERSIONS_KEPT`). :func:`notice` compares the
version where the knowledge base is read anyway (a brief), never in ``pm
status``, ``pm next`` or ``pm --version``. ``pm update`` doesn't call it:
its process must import nothing of the new version after the switch
(pmtool/update.py), so the first brief after an update, in a process
running the new code, writes the line; :func:`record_version` is for a
caller that runs the new code. Standard library only.
"""

import hashlib
import json
import os
import re
import sys

from pmtool import db, kb, text_mask

SLUG = "setup"
ALT_SLUG = "pm-setup"
SLUGS = (SLUG, ALT_SLUG)
TAG = "setup"
TITLE = "How pm is set up on this project"
SUMMARY = ("Written by pm from its stored settings and what it sees on "
           "this machine, not a lesson learned: the repository, branch, "
           "tests, conventions, how workers work, where pm and its data "
           "are.")
OWNER_KEY = "setup"
START = "<!-- pm facts: start (pm rewrites this block when they change) -->"
END = "<!-- pm facts: end (write your notes below; pm never changes them) -->"
NOTES = ("## Notes from this project\n\n"
         "(Add what pm can't know here: how to run the app, who to ask, "
         "what to avoid.)")
VERSIONS_KEPT = 3
BOARD_PORT = 8765  # server.py's default (pm serve --port)
# The facts a project change can alter (the board's Settings, pm project
# set): any other field changing leaves the page alone.
FACT_FIELDS = ("base", "test_cmd", "conventions")
_VERSION_RE = re.compile(r"^- pm on this machine: ([^\s,;]+)", re.M)


def _version():
    from pmtool import __version__
    return __version__


# ---------------------------------------------------------------- facts

def _main_root(repo, project):
    """The main checkout of the repository at ``repo`` when it is this
    project's (``git config pm.project`` or the folder name), else None."""
    if not repo:
        return None
    from pmtool import cli, gitops
    try:
        root = gitops.repo_root(repo)
        if not root or cli.detect_project(root) != project:
            return None
        return gitops.main_worktree(root)
    except Exception:  # noqa: BLE001 - not a repository we can read
        return None


def _default_branch(root):
    if not root or not os.path.isdir(root):
        return None
    from pmtool import gitops
    try:
        return gitops.default_branch(root)
    except Exception:  # noqa: BLE001
        return None


def _runs_from(environ=None):
    """``{"kind": "installed"|"checkout", "path", "link"}``: the installed
    app (``~/.skillpm/app`` points at the running checkout) or a checkout
    that is not it."""
    from pmtool import home, install_guard
    path = install_guard.running_checkout()
    link = home.app_link(environ)
    if link and os.path.realpath(link) == path:
        return {"kind": "installed", "path": path, "link": link}
    return {"kind": "checkout", "path": path, "link": link}


def _guide(runs):
    """The knowledge base guide next to the running pm (through the
    install link when pm runs as the installed app), or None."""
    p = os.path.join(runs["path"], "docs", "kb", "guide.md")
    if not os.path.isfile(p):
        return None
    if runs["kind"] == "installed":
        return os.path.join(runs["link"], "docs", "kb", "guide.md")
    return p


def facts(conn, project, repo=None, state=None, host=None, environ=None):
    """Everything the page says, each from where pm has it: ``{root,
    base, default_branch, test_cmd, conventions, version, runs_from, home,
    db, worktrees, board_port, guide, host}``. ``root``: the main checkout
    seen from ``repo`` (the command's folder) when it is this project's,
    else the one pm recorded on its page before (``state``), else None.
    ``host``: who set the project up (kept from the first write)."""
    from pmtool import paths, worker_runtime
    p = db.get_project(conn, project) or {}
    st = state or {}
    root = _main_root(repo, project) or st.get("root")
    runs = _runs_from(environ)
    try:
        home = str(paths.pm_home())
        dbf = str(db.db_path())
    except Exception:  # noqa: BLE001 - shown as not known
        home = dbf = None
    return {
        "root": root,
        "base": p.get("base") or None,
        "default_branch": None if p.get("base") else _default_branch(root),
        "test_cmd": p.get("test_cmd") or None,
        "conventions": p.get("conventions") or None,
        "version": _version(),
        "runs_from": runs,
        "home": home,
        "db": dbf,
        "worktrees": worker_runtime.worktree_path(project, "<slug>"),
        "board_port": BOARD_PORT,
        "guide": _guide(runs),
        "host": st.get("host") or host,
    }


# ---------------------------------------------------------------- text

def _tilde(path):
    from pmtool import install_guard
    return install_guard._tilde(str(path)) if path else path


def code(value):
    """A one-line value as a code span, or None when it can't be one (it
    has a backtick or a line break, or is empty): :func:`quoted` then."""
    v = str(value or "")
    if not v.strip() or "`" in v or "\n" in v or "\r" in v:
        return None
    return "`%s`" % v


def quoted(value, indent="  "):
    """``value`` as quoted lines (``  > ...``): no line of it can start a
    heading, a fence, a list item or a marker of the page."""
    lines = str(value).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "\n".join((indent + "> " + ln).rstrip() for ln in lines)


def _value(label, value, sep=": "):
    """``label: `value``` or, when the value can't be a code span, the
    label and the value as quoted lines."""
    c = code(value)
    if c:
        return "%s%s%s" % (label, sep, c)
    return "%s (quoted as stored):\n%s" % (label, quoted(value))


def _host_words(host):
    from pmtool import hosts
    return {"terminal": "a terminal", "board": "the board",
            "script": "a script", "pm-agent": "an agent pm started"}.get(
        host, hosts.LABELS.get(host, host))


def lines(f, first=None, versions=()):
    """The block's lines as ``[(source, text)]``: ``source`` names the
    fact (a key of :func:`facts`, or ``versions``) each line says, so a
    test can check that every line has one."""
    out = []
    if f["root"]:
        out.append(("root", _value("- Repository", _tilde(f["root"]))))
    else:
        out.append(("root", "- Repository: not known yet (run `pm project "
                            "set` inside the repository)."))
    if f["base"]:
        out.append(("base", _value("- Base branch", f["base"])))
    else:
        out.append(("base", "- Base branch: not set%s; set it with `pm "
                            "project set --base BRANCH`." % (
                                " (pm uses the repository's default, %s)"
                                % code(f["default_branch"])
                                if code(f["default_branch"]) else "")))
    if f["test_cmd"]:
        out.append(("test_cmd", _value("- Test command", f["test_cmd"])))
    else:
        out.append(("test_cmd", "- Test command: not set; set it with `pm "
                                "project set --test-cmd \"...\"`."))
    if f["conventions"]:
        out.append(("conventions", "- Conventions (quoted as stored):\n"
                    + quoted(f["conventions"])))
    else:
        out.append(("conventions", "- Conventions: not set; set them with "
                                   "`pm project set --conventions \"...\"`."))
    out.append(("worktrees", _value(
        "- Workers: each task in its own worktree", _tilde(f["worktrees"]),
        " ") + " on branch `pm/<slug>`, never in the main checkout."))
    r = f["runs_from"]
    where = ("the installed app, %s" % code(_tilde(r["link"])) if
             r["kind"] == "installed" else "a checkout that is not the "
             "installed app")
    out.append(("runs_from", "- pm runs from %s: %s." % (
        where, code(_tilde(r["path"])) or "(a path with a backtick)")))
    if f["home"]:
        out.append(("home", _value("- pm's data", _tilde(f["home"])) + (
            " (database %s)" % code(_tilde(f["db"])) if code(f["db"])
            else "")))
    if f["host"]:
        out.append(("host", "- Set up from: %s." % _host_words(f["host"])))
    out.append(("board_port", "- Board: `pm serve`, then "
                              "http://127.0.0.1:%d/ (another port: `pm "
                              "serve --port N`)." % f["board_port"]))
    kb_line = ("- Worth a page or entry here: a cause that will come back, "
               "or how this project works (`pm kb add`).")
    if f["guide"] and code(_tilde(f["guide"])):
        kb_line += " The guide: %s." % code(_tilde(f["guide"]))
    out.append(("guide", kb_line))
    v = "- pm on this machine: %s" % f["version"]
    if first:
        v += ", page first written %s" % first[:10]
    out.append(("version", v + "."))
    for a, b, seen in list(versions)[-VERSIONS_KEPT:]:
        out.append(("versions", "  - %s to %s, seen %s" % (a, b, seen[:10])))
    return out


def block(f, first=None, versions=()):
    """The marked block: :data:`START`, the facts, :data:`END`."""
    return "\n".join([START] + [t for _, t in lines(f, first, versions)]
                     + [END])


def split(body):
    """``(before, block, after)`` of a page body, or None when its markers
    are missing or out of order. Markers count only as whole lines; quoted
    text (``  > ...``) can't be one."""
    ls = (body or "").split("\n")
    try:
        i = ls.index(START)
        j = ls.index(END, i + 1)
    except ValueError:
        return None
    # before + block + after == body, exactly.
    return ("".join(x + "\n" for x in ls[:i]), "\n".join(ls[i:j + 1]),
            "".join("\n" + x for x in ls[j + 1:]))


def _within(part, whole):
    """Are the lines ``part`` a run of the lines ``whole``?"""
    n = len(part)
    return any(whole[i:i + n] == part for i in range(len(whole) - n + 1))


def _hash(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- finding

def own_state(conn, project):
    """``(slug, state)`` of pm's page from the newest event of a write pm
    made to it (``state``: what :data:`OWNER_KEY` held), else ``(None,
    None)``."""
    r = conn.execute(
        "SELECT data FROM events WHERE project = ? AND kind IN ('kb_add',"
        " 'kb_edit') AND json_valid(data) AND json_extract(data, '$.%s') IS"
        " NOT NULL ORDER BY id DESC LIMIT 1" % OWNER_KEY,
        (project,)).fetchone()
    if r is None:
        return None, None
    d = json.loads(r[0])
    st = d.get(OWNER_KEY)
    return d.get("entry"), st if isinstance(st, dict) else {}


def is_setup_page(conn, project, entry):
    """Is ``entry`` (:func:`kb.get_entry`) pm's own setup page: the page
    pm's own writes name, a page pm itself created (author
    :data:`kb.FACTS_AUTHOR`), or any page holding pm's facts block? Its
    facts are this project's and this machine's, so ``pm kb export
    --format import`` leaves it out and ``pm kb import`` skips one."""
    own, _ = own_state(conn, project)
    creator = (entry.get("created_by") or {}).get("author")
    return entry.get("slug") == own or creator == kb.FACTS_AUTHOR or \
        holds_block(entry.get("body"))


def holds_block(body):
    """Does ``body`` hold pm's facts block (both markers, in order)?"""
    return split(body) is not None


def _live_count(conn, project):
    return conn.execute("SELECT COUNT(*) FROM kb_entries WHERE project = ?"
                        " AND removed IS NULL", (project,)).fetchone()[0]


def _free_slug(conn, project):
    for s in SLUGS:
        if conn.execute("SELECT 1 FROM kb_entries WHERE project = ? AND slug"
                        " = ?", (project, s)).fetchone() is None:
            return s
    return None


def _prov(conn, project, environ=None, host=None):
    """pm's own provenance: author :data:`kb.FACTS_AUTHOR`, written as an
    agent's (masked), in the host this process runs in (``board`` for the
    board's Settings)."""
    env = os.environ if environ is None else environ
    return kb.clean_provenance(conn, project, {
        "writer": text_mask.AGENT, "author": kb.FACTS_AUTHOR,
        "host": host if host == "board" else
        kb.detect_host(text_mask.AGENT, env)})


# ---------------------------------------------------------------- writing

def ensure(conn, project, repo=None, on_demand=False, force=False,
           host=None, environ=None):
    """Add pm's page, or rewrite its facts block when a fact changed.
    Returns ``{project, entry, action, text, changed}``; ``action``:

    - ``add``: the page was added (``on_demand`` or no live entries yet);
    - ``update``: the block was rewritten (``changed``: what differs);
    - ``unchanged``: every fact is as written;
    - ``left``: someone edited inside the block, or removed its markers,
      since pm last wrote it: nothing written (``force`` rewrites it);
    - ``skipped``: the knowledge base has entries and this was not asked
      for, or the page was removed (or purged, unless ``on_demand``), or
      both slugs are taken by other entries;
    - ``off``: the knowledge base is off; nothing written.

    ``host``: who sets the project up (default: this process's host)."""
    out = {"project": project, "entry": None, "action": "skipped",
           "changed": [], "text": ""}
    why = kb.off_reason(conn, project)
    if why:
        out.update(action="off", text="knowledge base: off (%s); pm's setup "
                   "page is not written" % why)
        return out
    env = os.environ if environ is None else environ
    given = host
    if host is None:
        host = kb.detect_host(text_mask.cli_writer(), env)
    slug, state = own_state(conn, project)
    entry = None
    if slug:
        try:
            entry = kb.get_entry(conn, project, slug)
        except KeyError:
            entry = None  # purged
    if entry is not None and entry["removed"]:
        out.update(entry=slug, text="knowledge base: pm's page %s was removed "
                   "(%s); it is left as it is (`pm kb restore %s`, then `pm "
                   "kb setup`)" % (slug, entry["removed"], slug))
        return out
    if entry is None:
        if slug and not on_demand:
            out.update(entry=slug, text="knowledge base: pm's page %s was "
                       "deleted for good; `pm kb setup` adds it again" % slug)
            return out
        if not on_demand and _live_count(conn, project):
            out["text"] = ("knowledge base: has entries already; pm's setup "
                           "page is added only when asked: `pm kb setup`")
            return out
        return _add(conn, project, repo, host, env, out)
    return _refresh(conn, project, slug, entry, state or {}, repo, force,
                    env, given, out)


def _add(conn, project, repo, host, env, out):
    slug = _free_slug(conn, project)
    if slug is None:
        out["text"] = ("knowledge base: entries %s are taken by other pages; "
                       "pm's setup page is not added" % " and ".join(SLUGS))
        return out
    f = facts(conn, project, repo=repo, host=host, environ=env)
    first = db.now()
    # As it will be stored: masked like any agent's text (a secret in a
    # convention), so the hash is of what the page holds.
    text = _masked(conn, block(f, first))
    state = _state(f, text, [])
    kb.add_entry(conn, project, slug, TITLE, kind="page", summary=SUMMARY,
                 body=text + "\n\n" + NOTES, tags=[TAG],
                 writer=text_mask.AGENT, prov=_prov(conn, project, env, host),
                 event={OWNER_KEY: state})
    out.update(entry=slug, action="add",
               text="knowledge base: added pm's page %s (how pm is set up on "
                    "this project, from its settings): pm kb show %s"
                    % (slug, slug))
    return out


def _masked(conn, text):
    return text_mask.prepare(conn, text_mask.AGENT, text)


def _state(f, text, versions):
    return {"block": _hash(text), "version": f["version"],
            "versions": [list(v) for v in versions][-VERSIONS_KEPT:],
            "root": f["root"], "host": f["host"]}


def _refresh(conn, project, slug, entry, state, repo, force, env, host,
             out):
    out["entry"] = slug
    parts = split(entry["body"])
    edited = parts is None or (state.get("block") and
                               _hash(parts[1]) != state["block"])
    if edited and not force:
        out.update(action="left", text=(
            "knowledge base: pm's page %s was %s since pm last wrote it; "
            "pm left it as it is (`pm kb setup --force` rewrites only its "
            "facts block; the old text stays in `pm kb show %s --history`)"
            % (slug, "edited without its facts markers" if parts is None
               else "edited inside its facts block", slug)))
        return out
    versions = [tuple(v) for v in state.get("versions") or ()
                if isinstance(v, (list, tuple)) and len(v) == 3]
    f = facts(conn, project, repo=repo, state=state, environ=env)
    if state.get("version") and state["version"] != f["version"]:
        versions.append((state["version"], f["version"], db.now()))
    versions = versions[-VERSIONS_KEPT:]
    new = _masked(conn, block(f, entry["created"], versions))
    if parts is None:
        before, after = "", "\n\n" + entry["body"].strip()
    else:
        before, _, after = parts
    body = before + new + after
    old_block = parts[1].split("\n") if parts else []
    changed = [src for src, t in lines(f, entry["created"], versions)
               if not _within(_masked(conn, t).split("\n"), old_block)]
    st = _state(f, new, versions)
    if body == entry["body"] and st.get("version") == state.get("version"):
        out.update(action="unchanged", text="knowledge base: pm's page %s is "
                   "up to date" % slug)
        return out
    kb.edit_entry(conn, project, slug, body=body, writer=text_mask.AGENT,
                  prov=_prov(conn, project, env, host), event={OWNER_KEY: st})
    out.update(action="update", changed=sorted(set(changed)), text=(
        "knowledge base: updated pm's page %s (%s; the old text is in `pm kb "
        "show %s --history`)" % (slug, ", ".join(sorted(set(changed)))
                                 or "its facts block", slug)))
    return out


# ---------------------------------------------------------------- hooks

def after_project_write(conn, project, created=False, changed=(), repo=None,
                        host=None):
    """For ``pm project set``, the board's Settings and the commands that
    create a project: add the page to a new (or empty) knowledge base, or
    refresh it when a fact changed. Returns the :func:`ensure` result when
    something was written or left, else None. Never raises: a problem is a
    warning on stderr, the project write stands."""
    try:
        if not created and not (set(changed) & set(FACT_FIELDS)):
            slug, _ = own_state(conn, project)
            if slug or _live_count(conn, project):
                return None
        res = ensure(conn, project, repo=repo, host=host)
    except Exception as e:  # noqa: BLE001 - reported, never fatal
        print("pm: warning: knowledge base setup page not written: %s" % e,
              file=sys.stderr)
        return None
    return res if res["action"] in ("add", "update", "left") else None


def notice(conn, project):
    """Where the knowledge base is read anyway (a brief): when pm's page
    names another pm version than this one, record the change on it. One
    indexed read when nothing changed. Never raises."""
    try:
        rows = conn.execute(
            "SELECT body FROM kb_entries WHERE project = ? AND slug IN (?, ?)"
            " AND removed IS NULL", (project,) + SLUGS).fetchall()
        seen = [m.group(1) for (b,) in rows if START in (b or "")
                for m in [_VERSION_RE.search(b)] if m]
        if not seen or _version() in seen:
            return None
        return record_version(conn, project)
    except Exception:  # noqa: BLE001 - a brief never fails for this
        return None


def record_root(conn, project, repo):
    """Where the knowledge base is read anyway from a folder (``pm kb
    brief``): when pm's page doesn't know the repository yet (a project
    set up from the board alone) and ``repo`` is inside this project's,
    record it now. One indexed read when there is nothing to do. Returns
    the :func:`ensure` result when the page was rewritten, else None.
    Never raises."""
    try:
        slug, st = own_state(conn, project)
        if not slug or (st or {}).get("root") or \
                not _main_root(repo, project):
            return None
        res = ensure(conn, project, repo=repo)
        return res if res["action"] == "update" else None
    except Exception:  # noqa: BLE001 - a brief never fails for this
        return None


def root_info(conn, project):
    """What the board's Settings say about the repository pm's page names:
    ``{project, page, state, root, shown}``. ``state``: ``known`` (pm
    recorded ``root``), ``unknown`` (the page says "not known yet": the
    project was set up where pm could not see its repository), ``none``
    (no page), ``removed`` or ``off`` (the knowledge base is off).
    ``shown``: ``root`` with the home folder as ``~``."""
    out = {"project": project, "page": None, "state": "none", "root": None,
           "shown": None}
    if kb.off_reason(conn, project):
        out["state"] = "off"
        return out
    slug, st = own_state(conn, project)
    if not slug:
        return out
    try:
        entry = kb.get_entry(conn, project, slug)
    except KeyError:
        return out  # purged
    out["page"] = slug
    if entry["removed"]:
        out["state"] = "removed"
        return out
    root = (st or {}).get("root")
    out.update(state="known" if root else "unknown", root=root or None,
               shown=_tilde(root) if root else None)
    return out


def record_version(conn, project):
    """For :func:`notice` (and any caller running the new code after an
    update, once per project): write the
    version change on pm's page (nothing when there is no page, it was
    edited by hand, or the knowledge base is off). Returns the
    :func:`ensure` result or None."""
    slug, _ = own_state(conn, project)
    if not slug:
        return None
    return ensure(conn, project)


# ---------------------------------------------------------------- pm kb setup

def cmd_setup(ctx, args):
    """``pm kb setup [--force]``: add pm's page or bring its facts up to
    date, for any project (idempotent)."""
    from pmtool import kb_cli
    kb_cli._require_on(ctx)
    ctx.require_project()
    res = ensure(ctx.conn, ctx.project, repo=ctx.repo, on_demand=True,
                 force=bool(getattr(args, "force", False)))
    return res, res["text"]


def register(sub):
    from pmtool import cli
    s = cli.add_command(sub, "setup", cmd_setup,
                        "add pm's own page (how pm is set up on this "
                        "project, from its settings) or bring it up to "
                        "date")
    s.add_argument("--force", action="store_true",
                   help="rewrite the facts block even when someone edited "
                        "it (the old text stays in the history)")
