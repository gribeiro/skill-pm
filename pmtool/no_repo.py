"""A project folder that is not a git repository, and folders a sync
service copies (docs/plain-folders.md).

pm keeps its task store, board and knowledge base for any folder, but its
work path (worker copies, branches, review, merge) needs a repository. In
a plain folder ``pm orient`` says so and names the one command that makes
it one; every command that needs a repository refuses with the same
sentence: :func:`sentence`, raised as :class:`NoRepository` by
``cli.Context.repo_root`` and ``pm test``. The command is the user's
(``pm project init-repo``, :mod:`pmtool.init_repo`): an agent asks the
user first and never runs it unasked.

:func:`synced` recognises a folder that iCloud Drive, Dropbox, OneDrive or
Google Drive keeps in sync, by path under the home folder (the home is a
parameter, so tests never look at the real folders); :func:`sync_warning`
is the warning ``pm orient`` and ``pm project init-repo`` print. A warning
never blocks anything.

Cheap to import (``pm orient`` in a plain folder: tests/
test_startup_imports.py): the standard library and :mod:`pmtool.gitops`.
"""

import fnmatch
import os

from pmtool.gitops import GitError

COMMAND = "pm project init-repo"


def sentence(path):
    """What is missing in ``path`` and the one command that fixes it."""
    return ("%s is not a git repository, so pm can't give workers their own "
            "copies of it, branches or merges there. One command makes it "
            "one, with the user's consent (an agent asks the user first and "
            "never runs it unasked): `%s` (it shows what it will do before "
            "doing it; `--dry-run` only shows)." % (path, COMMAND))


class NoRepository(GitError):
    """A command that needs a repository ran in a folder with none. A
    :class:`~pmtool.gitops.GitError` (the callers that fall back on one
    keep doing so) whose text is :func:`sentence`."""

    def __init__(self, path):
        GitError.__init__(self, ["rev-parse", "--show-toplevel"], 128,
                          "not a git repository: %s" % path)
        self.path = path
        self.args = (sentence(path),)

    def __str__(self):
        return self.args[0]


def error(path):
    """:class:`NoRepository` for ``path``; the path is pm's own value, kept
    readable in the error (``usage_mask.own``)."""
    from pmtool import usage_mask
    path = os.path.abspath(str(path))
    usage_mask.own(path)
    return NoRepository(path)


# ---------------------------------------------------------------- project

def folder_project(path, home=None):
    """The project name a plain folder gives (its own name, cleaned), or
    None for the home folder, a folder holding it, and ``/``: those are
    nobody's project."""
    from pmtool import cli
    full = os.path.realpath(os.path.abspath(str(path)))
    if _is_home_or_above(full, home):
        return None
    return cli.clean_project_name(os.path.basename(full))


START_COMMAND = 'pm project set --goal "..."'


def stray_sentence(path, project):
    """Why a write in plain folder ``path`` does not start project
    ``project`` (its name), and the two ways forward. Reads still resolve
    the folder's name; only the first write that would create the project
    is refused, so pm run in the wrong folder (a temp or downloads folder)
    can't make a stray project."""
    return ("%s is not a git repository and pm has no project %s yet, so "
            "pm won't start one from the folder's name on a write (pm run in "
            "the wrong folder would make a stray project): to start project "
            "%s here on purpose, run `%s` in this folder; to write to a "
            "project that exists, pass `-p NAME` or run pm in that "
            "project's folder." % (path, project, project, START_COMMAND))


def stray_error(path, project):
    """``cli.PMError`` with :func:`stray_sentence`; the path and the name
    are pm's own values, kept readable (``usage_mask.own``)."""
    from pmtool import cli, usage_mask
    path = os.path.abspath(str(path))
    usage_mask.own(path)
    usage_mask.own(project)
    return cli.PMError(stray_sentence(path, project))


def _is_home_or_above(full, home=None):
    if full == os.path.dirname(full):  # / (or a drive's root)
        return True
    home = os.path.realpath(home or os.path.expanduser("~"))
    return home == full or home.startswith(full.rstrip(os.sep) + os.sep)


# ---------------------------------------------------------------- sync

# Folders a sync service keeps in step with other computers, as paths
# under the home folder (first part matched without case, then fnmatch).
SYNCED = (
    (("Library", "Mobile Documents"), "iCloud Drive"),
    (("Library", "CloudStorage", "iCloud*"), "iCloud Drive"),
    (("Library", "CloudStorage", "Dropbox*"), "Dropbox"),
    (("Library", "CloudStorage", "OneDrive*"), "OneDrive"),
    (("Library", "CloudStorage", "GoogleDrive*"), "Google Drive"),
    (("Dropbox",), "Dropbox"),
    (("Dropbox (*)",), "Dropbox"),
    (("OneDrive",), "OneDrive"),
    (("OneDrive - *",), "OneDrive"),
    (("Google Drive",), "Google Drive"),
    (("GoogleDrive*",), "Google Drive"),
)
# Desktop and Documents are iCloud Drive's when "Desktop & Documents
# Folders" is on: iCloud Drive then has folders of those names.
ICLOUD_DOCS = os.path.join("Library", "Mobile Documents", "com~apple~CloudDocs")


def _parts(path, home):
    rel = os.path.relpath(path, home)
    if rel == os.curdir or rel.startswith(os.pardir):
        return None
    return rel.split(os.sep)


def synced(path, home=None):
    """``{"service", "root"}`` when a sync service keeps ``path`` in step
    (``root``: the synced folder it is in), else None. ``home``: the home
    folder (default ``~``). Looks at the path as given and with links
    resolved; never raises."""
    try:
        home = os.path.abspath(home or os.path.expanduser("~"))
        path = os.path.abspath(str(path))
        homes = [home, os.path.realpath(home)]
        paths = [path, os.path.realpath(path)]
    except (OSError, ValueError, TypeError):
        return None
    for h in homes:
        for p in paths:
            found = _synced_under(p, h)
            if found:
                return found
    return None


def _synced_under(path, home):
    parts = _parts(path, home)
    if not parts:
        return None
    low = [x.lower() for x in parts]
    for pattern, service in SYNCED:
        n = len(pattern)
        if len(low) >= n and all(fnmatch.fnmatchcase(low[i], pattern[i].lower())
                                 for i in range(n)):
            return {"service": service,
                    "root": os.path.join(home, *parts[:n])}
    if low[0] in ("desktop", "documents") and os.path.isdir(
            os.path.join(home, ICLOUD_DOCS, parts[0])):
        return {"service": "iCloud Drive",
                "root": os.path.join(home, parts[0])}
    return None


def worktrees_root(project):
    """Where pm makes the project's worker copies (``pmtool.gc``)."""
    return os.path.join(os.path.expanduser("~"), "projects", ".pm-worktrees",
                        project or "")


def sync_warning(path, project=None, home=None):
    """``{"service", "root", "warning"}`` for a synced ``path``, else
    None. The warning says what can go wrong and what to do."""
    found = synced(path, home)
    if not found:
        return None
    service = found["service"]
    text = ("warning: %s is in %s, which copies it to your other computers "
            "and the cloud. A repository's own files (the hidden .git "
            "folder) change many at a time, and %s copying them while they "
            "change, or two computers changing the same repository, can "
            "corrupt it." % (path, service, service))
    wt = worktrees_root(project) if project else None
    wt_sync = synced(wt, home) if wt else None
    if wt and wt_sync:
        text += (" pm's worker copies (%s) are in %s too, and they change "
                 "all the time while workers run." % (wt, wt_sync["service"]))
    elif wt:
        text += (" pm's worker copies go to %s, outside it, but they record "
                 "their work in this folder's .git." % wt)
    text += (" What to do: keep the project in a folder no sync service "
             "copies (move it, then run pm there), or pause %s while pm "
             "works and use this project from one computer only. This is a "
             "warning: nothing is stopped." % service)
    return dict(found, warning=text)
