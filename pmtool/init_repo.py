"""``pm project init-repo``: make a plain folder a git repository, with
the user's consent (docs/plain-folders.md).

:func:`refusal` says why a folder can't be made one (already a repository
or a worktree, inside another repository, the home folder, ``/`` or a
folder holding the home folder). :func:`plan` says what would happen and
writes nothing in the folder: how many files and their size, what goes
into the first commit, what is left out and why, what git ignores, the
starter ``.gitignore`` (only when the folder has none). :func:`make` does
it: ``git init`` with base branch ``main``, ``git config pm.project``, the
starter ``.gitignore``, the left-out paths in ``.git/info/exclude`` (so
git leaves them alone and no file of the user's is changed), and one
first commit. No remote, nothing pushed. Every file the folder had keeps
its bytes, place and times: :func:`make` checks each one's size and
modification time before and after, and says so.

Left out of the first commit (listed with the reason): files over
:data:`LARGE_FILE` bytes, text files the existing secret check finds a
secret in (``text_mask.kinds``: masking itself is unchanged), files pm
can't read, and folders that are git repositories of their own.

Every git call runs with ``core.hooksPath`` pointed at nothing (:func:`_git`),
so no hook the user's global or system config names (pre-commit,
prepare-commit-msg, commit-msg, post-commit, post-index-change,
reference-transaction, ...) runs while pm makes the repository:
``commit --no-verify`` alone skips only pre-commit and commit-msg. The
first commit needs the user's name and email set in git's config (or git's
author and committer variables), not git's guess from the computer's name
(:func:`identity_problem`): the first commit keeps them for good.

A file's size is read from the file itself, not looked up by the name git
lists: git on macOS lists a name in composed form (NFC) while the folder
may hold it decomposed (NFD), and a lookup by name would skip the size
limit for that file.

Who may run it: the user (``plugin_trust.trust_problem``, as ``pm plugin
enable``); an agent only with ``--user-said`` quoting the user's own
words, which go into the first commit's message; an agent pm started (a
squad lead or worker) never. ``--dry-run`` works for anyone.
"""

import os
import shutil
import subprocess
import tempfile
import unicodedata

from pmtool import no_repo

BASE = "main"
LARGE_FILE = 50 * 1024 * 1024
# A folder with more files than this needs --many-files.
MAX_FILES = 10000
# Text files up to this size are read for secrets; larger ones are not.
SCAN_LIMIT = 2 * 1024 * 1024
# How many paths a list in the text shows before "and N more".
SHOW = 20

# The starter .gitignore: operating system and editor litter only.
STARTER_IGNORE = (
    ("macOS", (".DS_Store", "._*", ".Spotlight-V100", ".Trashes",
               ".*.icloud")),
    ("Windows", ("Thumbs.db", "ehthumbs.db", "desktop.ini")),
    ("Office and LibreOffice lock files", ("~$*", ".~lock.*#")),
    ("editors' swap and backup files", ("*.swp", "*.swo", "*~", ".#*")),
)


def starter_patterns():
    return [p for _, pats in STARTER_IGNORE for p in pats]


def starter_text():
    out = ["# Made by pm project init-repo: operating system and editor "
           "litter.", "# Edit it as you like."]
    for title, pats in STARTER_IGNORE:
        out.append("# " + title)
        out += list(pats)
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- git

def _env():
    env = dict(os.environ)
    for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
              "GIT_OBJECT_DIRECTORY", "GIT_CEILING_DIRECTORIES"):
        env.pop(k, None)
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


# No hook runs while pm makes the repository: a hooks folder that doesn't
# exist (git looks for each hook in it and finds none).
NO_HOOKS = ["-c", "core.hooksPath=" + os.devnull]


def _git(args, cwd=None, check=True):
    from pmtool.gitops import GitError
    try:
        proc = subprocess.run(["git"] + NO_HOOKS + list(args), cwd=cwd,
                              env=_env(),
                              stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=600)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GitError(args, -1, str(e))
    if check and proc.returncode != 0:
        raise GitError(args, proc.returncode,
                       proc.stderr.decode("utf-8", "replace"))
    return proc


# ---------------------------------------------------------------- refusal

def _git_entry(folder):
    """What ``git rev-parse`` finds for ``folder``: ``(top level, git dir,
    common dir)`` (absolute), or None outside a repository."""
    proc = _git(["-C", folder, "rev-parse", "--path-format=absolute",
                 "--show-toplevel", "--git-dir", "--git-common-dir"],
                check=False)
    lines = proc.stdout.decode("utf-8", "replace").splitlines()
    if proc.returncode != 0 or len(lines) < 3:
        return None
    return tuple(os.path.normpath(x) for x in lines[:3])


def refusal(folder, home=None):
    """Why ``folder`` can't be made a repository, or None."""
    full = os.path.realpath(folder)
    if not os.path.isdir(full):
        return "%s is not a folder" % folder
    if full == os.path.dirname(full):
        return ("pm won't make %s a repository: it is the top of the disk. "
                "Run it in your project's own folder" % folder)
    h = os.path.realpath(home or os.path.expanduser("~"))
    if full == h:
        return ("pm won't make your home folder (%s) a repository: it would "
                "hold everything you keep there. Run it in your project's "
                "own folder" % folder)
    if h.startswith(full.rstrip(os.sep) + os.sep):
        return ("pm won't make %s a repository: your home folder is inside "
                "it. Run it in your project's own folder" % folder)
    found = _git_entry(full)
    if found:
        top, git_dir, common = found
        if os.path.realpath(top) == full:
            if git_dir != common:
                return ("%s is already a worktree of the repository at %s: "
                        "there is nothing to make (`pm orient` describes it)"
                        % (folder, os.path.dirname(common)))
            return ("%s is already a git repository: there is nothing to "
                    "make (`pm orient` describes it)" % folder)
        return ("%s is inside the git repository at %s, so pm won't make "
                "another one in it: run pm in %s, or move the folder out of "
                "it first" % (folder, top, top))
    if os.path.lexists(os.path.join(full, ".git")):
        return ("%s has a .git entry that git can't read as a repository: "
                "look at it (or move it away) first; pm leaves it alone"
                % folder)
    return None


# ---------------------------------------------------------------- plan

def _walk(folder, limit=None):
    """``{relpath: (size, mtime_ns)}`` of every file and link in
    ``folder`` (not following links, skipping ``.git`` folders), and
    whether ``limit`` stopped the count."""
    out = {}
    for top, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        for d in list(dirs):
            p = os.path.join(top, d)
            if os.path.islink(p):  # a link to a folder: one entry
                files.append(d)
                dirs.remove(d)
        for name in sorted(files):
            p = os.path.join(top, name)
            try:
                st = os.lstat(p)
            except OSError:
                st = None
            out[os.path.relpath(p, folder)] = (
                (st.st_size, st.st_mtime_ns) if st else None)
            if limit is not None and len(out) > limit:
                return out, True
    return out, False


def _ls(folder, git_dir, extra, *args):
    proc = _git(["--git-dir=" + git_dir, "--work-tree=" + folder,
                 "-C", folder, "ls-files", "-z", "--others",
                 "--exclude-standard"] + ["--exclude=" + p for p in extra]
                + list(args))
    return [x for x in proc.stdout.decode("utf-8", "surrogateescape")
            .split("\0") if x]


def _secret_kinds(path):
    """The existing secret check's kinds for a text file, or []."""
    try:
        if os.path.islink(path) or os.path.getsize(path) > SCAN_LIMIT:
            return []
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return []
    if b"\0" in data[:8000]:
        return []
    from pmtool import text_mask
    return text_mask.kinds(data.decode("utf-8", "replace"))


def _readable(path):
    if os.path.islink(path):
        return True
    try:
        with open(path, "rb") as f:
            f.read(1)
        return True
    except OSError:
        return False


def _size(folder, rel, files):
    """``rel``'s size in bytes: from the file itself (``lstat``), so a
    name git lists composed (NFC) finds a file the folder holds decomposed
    (NFD); else from the walk, by the name or its other forms; else 0."""
    try:
        return os.lstat(os.path.join(folder, rel)).st_size
    except OSError:
        pass
    for form in (rel, unicodedata.normalize("NFD", rel),
                 unicodedata.normalize("NFC", rel)):
        if files.get(form):
            return files[form][0]
    return 0


def plan(folder, project, many_files=False, home=None):
    """What :func:`make` would do in ``folder``; writes nothing there.
    ``{"folder", "project", "base", "files", "bytes", "too_many",
    "commit": {"files", "bytes", "paths"}, "left_out": [{"path",
    "reason"}], "ignored": [...], "gitignore": "keep"|"create",
    "starter_gitignore", "synced", "refused"}``."""
    folder = os.path.abspath(folder)
    files, over = _walk(folder, None if many_files else MAX_FILES)
    out = {"folder": folder, "project": project, "base": BASE,
           "files": len(files), "more": over,
           "bytes": sum(v[0] for v in files.values() if v),
           "too_many": over, "refused": None,
           "synced": no_repo.sync_warning(folder, project, home)}
    has_ignore = os.path.lexists(os.path.join(folder, ".gitignore"))
    out["gitignore"] = "keep" if has_ignore else "create"
    out["starter_gitignore"] = None if has_ignore else starter_text()
    if over:
        out["refused"] = (
            "%s holds more than %d files: is it really one project? If it "
            "is, run `%s --many-files`" % (folder, MAX_FILES, no_repo.COMMAND))
        out.update(commit={"files": 0, "bytes": 0, "paths": []},
                   left_out=[], ignored=[])
        return out
    extra = [] if has_ignore else starter_patterns()
    tmp = tempfile.mkdtemp(prefix="pm-init-repo-")
    try:
        git_dir = os.path.join(tmp, "git")
        _git(["init", "-q", "--bare", git_dir])
        listed = _ls(folder, git_dir, extra)
        ignored = _ls(folder, git_dir, extra, "--ignored", "--directory")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    paths, left, sizes = [], [], {}
    for rel in sorted(listed):
        full = os.path.join(folder, rel)
        if rel.endswith("/"):  # a folder git won't go into: a repository
            left.append({"path": rel, "reason": "a git repository of its "
                         "own (it keeps its own history)"})
            continue
        size = sizes[rel] = _size(folder, rel, files)
        if size > LARGE_FILE:
            left.append({"path": rel, "reason": "%s, over the %s limit"
                         % (human(size), human(LARGE_FILE))})
        elif not _readable(full):
            left.append({"path": rel, "reason": "pm can't read it"})
        else:
            kinds = _secret_kinds(full)
            if kinds:
                left.append({"path": rel, "reason": "it looks like it holds "
                             "a secret (%s)" % ", ".join(kinds)})
            else:
                paths.append(rel)
    out["commit"] = {"files": len(paths) + (0 if has_ignore else 1),
                     "bytes": sum(sizes[p] for p in paths),
                     "paths": paths}
    out["left_out"] = left
    out["ignored"] = sorted(ignored)
    return out


def human(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit) if unit == "bytes"
                    else "%.1f %s" % (n, unit))
        n /= 1024.0


def _listed(paths, indent="  "):
    shown = ["%s%s" % (indent, p) for p in paths[:SHOW]]
    if len(paths) > SHOW:
        shown.append("%sand %d more (--json lists them all)"
                     % (indent, len(paths) - SHOW))
    return shown


def plan_text(p, dry_run):
    lines = []
    if p.get("synced"):
        lines.append(p["synced"]["warning"])
    lines.append("%s %s a git repository:" % (
        "pm project init-repo --dry-run: would make" if dry_run
        else "pm project init-repo: making", p["folder"]))
    lines.append("  files in the folder: %s%d, %s" % (
        "more than " if p["more"] else "", p["files"], human(p["bytes"])))
    if p["refused"]:
        return lines
    c = p["commit"]
    lines.append("  first commit on branch %s: %d file(s), %s%s" % (
        p["base"], c["files"], human(c["bytes"]),
        "" if p["gitignore"] == "keep" else " (with the new .gitignore)"))
    if p["left_out"]:
        lines.append("  left out of the commit (listed in .git/info/exclude,"
                     " so git leaves them alone; the files stay as they "
                     "are):")
        lines += _listed(["%s: %s" % (x["path"], x["reason"])
                          for x in p["left_out"]], "    ")
    else:
        lines.append("  left out of the commit: nothing")
    if p["gitignore"] == "keep":
        lines.append("  .gitignore: yours, kept as it is")
    else:
        lines.append("  .gitignore: none yet, so a starter one is added "
                     "(operating system and editor litter: %s)"
                     % " ".join(starter_patterns()))
    if p["ignored"]:
        lines.append("  ignored by git:")
        lines += _listed(p["ignored"], "    ")
    lines.append("  git config pm.project %s; no remote, nothing pushed; "
                 "your files are not changed, moved or deleted"
                 % p["project"])
    return lines


# ---------------------------------------------------------------- make

def _exclude_line(path):
    """``path`` as an exact, anchored ignore pattern."""
    out = []
    for ch in path:
        if ch in "*?[]\\!#":
            out.append("\\" + ch)
        else:
            out.append(ch)
    s = "".join(out)
    if s.endswith(" "):
        s = s[:-1] + "\\ "
    return "/" + s


def _configured(tmp, key):
    proc = _git(["config", "--get", key], cwd=tmp, check=False)
    return proc.stdout.decode("utf-8", "replace").strip()


def identity_problem():
    """Why git can't make the first commit as the user, or None. The name
    and email must be the user's own (git's config, or its author and
    committer variables), never git's guess from the login and the
    computer's name: the first commit keeps them for good, and git only
    warns when it guesses. Asked outside any repository."""
    tmp = tempfile.mkdtemp(prefix="pm-init-repo-")
    try:
        proc = _git(["var", "GIT_COMMITTER_IDENT"], cwd=tmp, check=False)
        name = _configured(tmp, "user.name")
        email = _configured(tmp, "user.email") or \
            os.environ.get("EMAIL", "").strip()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    env = os.environ
    set_by_user = all(
        (env.get("GIT_%s_NAME" % who, "").strip() or name) and
        (env.get("GIT_%s_EMAIL" % who, "").strip() or email)
        for who in ("AUTHOR", "COMMITTER"))
    if proc.returncode == 0 and set_by_user:
        return None
    return ("git doesn't know your name and email for the first commit (it "
            "would only guess them from your login and this computer's "
            "name, and the first commit keeps them for good): set them with `git config --global user.name \"Your Name\"` and "
            "`git config --global user.email you@example.com`, then run `%s` "
            "again; nothing was made" % no_repo.COMMAND)


def make(p, user_said=None):
    """Do what plan ``p`` says. Returns ``{"commit", "branch",
    "committed", "unchanged", "changed"}``; on a failure the ``.git``
    folder (and the starter ``.gitignore``) it made are removed and the
    GitError or OSError is raised."""
    folder = p["folder"]
    before, _ = _walk(folder)
    git_path = os.path.join(folder, ".git")
    made_ignore = None
    try:
        _git(["init", "-q", folder])
        _git(["-C", folder, "symbolic-ref", "HEAD", "refs/heads/" + BASE])
        _git(["-C", folder, "config", "pm.project", p["project"]])
        if p["gitignore"] == "create":
            made_ignore = os.path.join(folder, ".gitignore")
            with open(made_ignore, "x") as f:
                f.write(p["starter_gitignore"])
        if p["left_out"]:
            exclude = os.path.join(git_path, "info", "exclude")
            os.makedirs(os.path.dirname(exclude), exist_ok=True)
            with open(exclude, "a") as f:
                f.write("\n# Left out of the first commit by pm project "
                        "init-repo (the files are untouched; delete a line "
                        "to let git see that file):\n")
                for x in p["left_out"]:
                    f.write("# %s\n%s\n" % (x["reason"].replace("\n", " "),
                                            _exclude_line(x["path"].rstrip("/"))))
        _git(["-C", folder, "add", "-A"])
        msg = ["First commit, made by pm project init-repo",
               "",
               "%d of the folder's files as they were%s; %d left out "
               "(listed in .git/info/exclude)."
               % (len(p["commit"]["paths"]),
                  "" if p["gitignore"] == "keep"
                  else ", and a starter .gitignore", len(p["left_out"]))]
        if user_said:
            msg += ["", "Made by an agent at the user's word: \"%s\""
                    % " ".join(user_said.split())]
        _git(["-C", folder, "commit", "-q", "--no-verify", "--allow-empty",
              "-m", "\n".join(msg)])
    except BaseException:
        if os.path.isdir(git_path) and not os.path.islink(git_path):
            shutil.rmtree(git_path, ignore_errors=True)
        if made_ignore and os.path.isfile(made_ignore):
            os.remove(made_ignore)
        raise
    sha = _git(["-C", folder, "rev-parse", "HEAD"]).stdout.decode().strip()
    committed = [x for x in _git(["-C", folder, "ls-files", "-z"]).stdout
                 .decode("utf-8", "surrogateescape").split("\0") if x]
    after, _ = _walk(folder)
    changed = sorted(k for k, v in before.items() if after.get(k) != v)
    return {"commit": sha, "branch": BASE, "committed": len(committed),
            "unchanged": len(before) - len(changed), "changed": changed}
