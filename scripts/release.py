#!/usr/bin/env python3
"""Cut a release: bump the version, fold changes/ into CHANGELOG.md, commit,
tag vX.Y.Z and push the base branch and the tag together.

Usage:
    scripts/release.py X.Y.Z | --major | --minor | --patch
                       [--dry-run] [--no-push] [--skip-check REASON]
                       [--trailer LINE ...] [--base BRANCH] [--project NAME]
    scripts/release.py --suggest

It checks everything first and refuses, changing nothing, with one plain
sentence (exit 1) when: there is no origin remote; the checkout is not on
the base branch or has uncommitted or untracked files; the base is behind
or has diverged from origin after a fetch (ahead is expected); the version
is not X.Y.Z or not higher than the current one; the version files
disagree; the tag exists locally or on origin; a fragment is invalid; there
is nothing to release; a ``pm merge`` into the base holds the merge lock;
a file names the new version where this script does not bump it (it would
be the current version after the bump, which tests/test_release.py
forbids); ``scripts/check.sh`` has not passed on this tree.

How "the check passed on this tree" is known, in order: ``--skip-check
REASON`` (the reason goes into the commit message); a ``merge`` or
``merge_batch`` event of the project whose tests passed on a commit with
this tree, when the project's ``test_cmd`` is the check command; a pass
this script recorded for this tree (``release-checks.json`` next to the
pm database). Otherwise it runs the check command itself (``scripts/
check.sh``, or ``$RELEASE_CHECK_CMD``) and records a pass.

Then, holding the merge lock of the base branch so no merge can land in
between, it writes (each step undone if a later one fails): the version in
:data:`VERSION_FILES`; CHANGELOG.md, with everything under [Unreleased]
(fragments included) in a new ``## [X.Y.Z] - DATE`` section, and the
fragments removed (``scripts/changelog.py``); README_AGENTS.md again if
the old version appears in it or in reference/. Then it checks the
bumped tree (:func:`check_bumped_tree`): the version scan again, and the
test modules that read the running version (:data:`VERSION_TEST_RE`; or
``$RELEASE_BUMPED_CHECK_CMD``; not with ``--skip-check``); a failure
undoes the writes and refuses, naming the failed tests. Then the commit
"Release vX.Y.Z" (trailers from ``--trailer`` and ``$RELEASE_TRAILERS``, one per
line); the annotated tag ``vX.Y.Z`` with the changelog section as its
message; and ``git push --atomic origin BASE vX.Y.Z`` (never forced)
unless ``--no-push``. A rejected push removes the local commit and tag
again. ``--dry-run`` runs every check and prints what would change.

``--suggest`` prints the next version from what is pending: minor when
anything adds or changes behaviour, patch when everything is Fixed,
Security or Docs; a ``section: Breaking`` fragment makes it major from
1.0.0 on, minor before (0.x: anything may change in a minor). docs/
releasing.md has the rest. Standard library only.
"""

import argparse
import contextlib
import datetime
import difflib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
import changelog  # noqa: E402

# Every place the version lives: (file, pattern whose group 2 is it).
VERSION_FILES = (
    ("pmtool/__init__.py", re.compile(r'^(__version__ = ")([^"]*)(")', re.M)),
    ("plugin.json", re.compile(r'^(\s*"version":\s*")([^"]*)(")', re.M)),
    # The skill says which pm it was written for, so an agent can tell an
    # old copy it loaded from the pm it runs (pm --version).
    ("skills/pm/SKILL.md", re.compile(r"^(This text is written for pm )"
                                      r"([0-9][^\s]*?)(\. )", re.M)),
)
VERSION_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
PATCH_SECTIONS = ("Fixed", "Security", "Docs")
CHECK_CMD = "scripts/check.sh"
CHECK_RECORD = "release-checks.json"
REMOTE = "origin"

# Where the version may be named besides VERSION_FILES: history and
# compatibility ranges keep numbers on purpose (tests/test_release.py's
# RealTreeTest holds the real tree to the same rule).
VERSION_ALLOWED_FILES = ("CHANGELOG.md", "tests/test_release.py")
VERSION_ALLOWED_LINE = (r"[<>=!]=?\s*{v}"   # a version range
                        r'|pm_version="|in_range\("|this is pm ')
# A test module whose text matches this reads the running version, so its
# result can change with the number alone: these run again on the bumped
# tree before the release commits (or $RELEASE_BUMPED_CHECK_CMD instead).
VERSION_TEST_RE = re.compile(r"__version__|read_versions|pm_version")


class Refusal(Exception):
    """A check failed: one plain sentence, nothing changed."""


# ---------------------------------------------------------------- git

def git(repo, *args, check=True, input=None):
    p = subprocess.run(["git", "-C", repo] + list(args), input=input,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True)
    if check and p.returncode != 0:
        raise Refusal("git %s failed: %s" % (" ".join(args),
                                              (p.stderr or p.stdout).strip()))
    return p


def out(repo, *args):
    return git(repo, *args).stdout.strip()


def tree_of(repo, rev):
    p = git(repo, "rev-parse", "-q", "--verify", rev + "^{tree}", check=False)
    return p.stdout.strip() if p.returncode == 0 else None


def github_url(remote_url, tag):
    """The tag's page on GitHub, or None when origin is not GitHub."""
    m = re.match(r"^(?:https?://(?:[^@/]+@)?github\.com/|git@github\.com:|"
                 r"ssh://git@github\.com/)([^/]+)/(.+?)(?:\.git)?/?$",
                 remote_url.strip())
    if not m:
        return None
    return "https://github.com/%s/%s/tree/%s" % (m.group(1), m.group(2), tag)


# ---------------------------------------------------------------- versions

def parse_version(text):
    m = VERSION_RE.match(text or "")
    return tuple(int(x) for x in m.groups()) if m else None


def bump(current, kind):
    major, minor, patch = current
    if kind == "major":
        return (major + 1, 0, 0)
    if kind == "minor":
        return (major, minor + 1, 0)
    return (major, minor, patch + 1)


def vstr(v):
    return "%d.%d.%d" % v


def read_versions(repo):
    """{file: version} for each version file that exists."""
    found = {}
    for rel, rx in VERSION_FILES:
        path = os.path.join(repo, rel)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as f:
            m = rx.search(f.read())
        found[rel] = m.group(2) if m else None
    return found


def bumped_files(repo, new):
    """[(file, old text, new text)] with the version set to ``new``."""
    res = []
    for rel, rx in VERSION_FILES:
        path = os.path.join(repo, rel)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as f:
            old = f.read()
        res.append((rel, old, rx.sub(lambda m: m.group(1) + new + m.group(3),
                                     old, count=1)))
    return res


def tracked_files(repo):
    """Tracked and untracked-not-ignored files that exist, relative."""
    res = out(repo, "ls-files", "-co", "--exclude-standard", "-z")
    return sorted(p for p in set(res.split("\0"))
                  if p and os.path.isfile(os.path.join(repo, p)))


def stray_version_lines(repo, version):
    """["file:line: text"] where ``version`` is named outside
    VERSION_FILES, the allowed files and changes/, other than in a
    version range: after a release those lines name the current version,
    which tests/test_release.py forbids."""
    bumped = {rel for rel, _ in VERSION_FILES}
    allowed_line = re.compile(VERSION_ALLOWED_LINE.format(
        v=re.escape(version)))
    word = re.compile(r"(?<![\d.])" + re.escape(version) + r"(?![\d])")
    stray = []
    for rel in tracked_files(repo):
        if rel in bumped or rel in VERSION_ALLOWED_FILES \
                or rel.startswith("changes/"):
            continue
        try:
            with open(os.path.join(repo, rel), encoding="utf-8") as f:
                lines = f.read().splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        for n, ln in enumerate(lines, 1):
            if word.search(ln) and not allowed_line.search(ln):
                stray.append("%s:%d: %s" % (rel, n, ln.strip()[:100]))
    return stray


def stray_refusal(version, stray, undone=False):
    where = ", ".join(s.split(": ", 1)[0] for s in stray[:3])
    if len(stray) > 3:
        where += " and %d more" % (len(stray) - 3)
    return ("The new version %s is named where this script does not bump it "
            "(%s), so the tests would fail once it is current; stop naming "
            "it there%s." % (version, where,
                             ", and run the release again (its writes were "
                             "undone: nothing was committed, tagged or "
                             "pushed)" if undone else ""))


def version_tests(repo):
    """The test modules (tests/test_*.py, not tests/qa) that read the
    running version, by name."""
    tests = os.path.join(repo, "tests")
    if not os.path.isdir(tests):
        return []
    names = []
    for n in sorted(os.listdir(tests)):
        if n.startswith("test_") and n.endswith(".py"):
            with open(os.path.join(tests, n), encoding="utf-8") as f:
                if VERSION_TEST_RE.search(f.read()):
                    names.append(n[:-3])
    return names


def version_test_classes(repo, names):
    """The test classes ("module.Class") of the modules ``names``, from
    ``scripts/run_tests.py --list`` (its own discovery); the modules
    themselves when that fails."""
    p = subprocess.run([sys.executable, "scripts/run_tests.py", "--list"],
                       cwd=repo, stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL, text=True)
    classes = []
    for ln in p.stdout.splitlines() if p.returncode == 0 else []:
        parts = ln.strip().split(".")
        if len(parts) >= 3 and parts[0] in names:
            cls = ".".join(parts[:2])
            if cls not in classes:
                classes.append(cls)
    found = {c.split(".")[0] for c in classes}
    return sorted(classes + [n for n in names if n not in found])


def bumped_check_cmds(repo, resolve=True):
    """([commands], how to show them), or ([], None) when there is
    nothing to run: $RELEASE_BUMPED_CHECK_CMD (one shell command), else
    one scripts/run_tests.py per test class of :func:`version_tests`, run
    side by side (run_tests.py runs what it is named one after another in
    one process: the ten modules in one took longer than the whole
    check, which spreads classes over every core). ``resolve=False``
    skips listing the classes (the dry run only shows the modules)."""
    env = os.environ.get("RELEASE_BUMPED_CHECK_CMD")
    if env:
        return [env], env
    names = version_tests(repo)
    if not names or not os.path.isfile(os.path.join(repo, "scripts",
                                                    "run_tests.py")):
        return [], None
    shown = ("scripts/run_tests.py --retry-failed 1 on each test class of "
             + " ".join(names))
    units = version_test_classes(repo, names) if resolve else names
    return ([[sys.executable, "scripts/run_tests.py", "--retry-failed", "1",
              u] for u in units], shown)


def run_side_by_side(repo, cmds):
    """Run ``cmds`` in the checkout, a few at a time; (worst return code,
    the outputs of the failed ones, joined)."""
    import concurrent.futures

    def one(cmd):
        with tempfile.TemporaryFile("w+", encoding="utf-8") as log:
            rc = subprocess.run(cmd, shell=isinstance(cmd, str), cwd=repo,
                                stdout=log, stderr=subprocess.STDOUT
                                ).returncode
            log.seek(0)
            return rc, log.read()
    jobs = max(1, min(len(cmds), (os.cpu_count() or 2) // 2))
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(one, cmds))
    rc = next((r for r, _ in results if r != 0), 0)
    return rc, "\n".join(o for r, o in results if r != 0)


def failed_tests(output):
    """The test ids a unittest or scripts/run_tests.py run names as
    failed, in order, each once."""
    ids = []
    for m in re.finditer(r"^(?:FAIL|ERROR): (\S+)(?: \(([^)\s]+)\))?",
                         output, re.M):
        tid = m.group(2) or m.group(1)
        if tid not in ids:
            ids.append(tid)
    return ids


def check_bumped_tree(repo, r, args):
    """After the bump and the changelog are written, before the commit:
    the version scan again (the regenerated README_AGENTS.md included),
    then the version-dependent tests unless ``--skip-check``. Refusal on
    failure; the caller undoes the writes."""
    stray = stray_version_lines(repo, r["version"])
    if stray:
        raise Refusal(stray_refusal(r["version"], stray, undone=True))
    if args.skip_check:
        return
    cmds, shown = bumped_check_cmds(repo)
    if not cmds:
        return
    status = out(repo, "status", "--porcelain", "--untracked-files=all")
    print("running the version-dependent tests on the bumped tree (%s)..."
          % shown, flush=True)
    rc, output = run_side_by_side(repo, cmds)
    if rc != 0:
        print("\n".join(output.splitlines()[-30:]))
        ids = failed_tests(output)
        what = (", ".join(ids[:3]) + (" and %d more" % (len(ids) - 3)
                                      if len(ids) > 3 else "")) if ids \
            else "%s exited %d" % (shown, rc)
        raise Refusal("The tests failed on the bumped tree (%s), so the "
                      "release's writes were undone and nothing was "
                      "committed, tagged or pushed; fix them and run the "
                      "release again." % what)
    if out(repo, "status", "--porcelain", "--untracked-files=all") != status:
        raise Refusal("The tests on the bumped tree changed the checkout, so "
                      "the release's writes were undone and nothing was "
                      "committed, tagged or pushed; remove what they left "
                      "and run the release again.")


def pending(repo):
    """(changelog text with the fragments merged in, fragment names,
    released sections [(name, items)])."""
    changes = os.path.join(repo, "changes")
    with open(os.path.join(repo, "CHANGELOG.md"), encoding="utf-8") as f:
        text = changelog.merged(f.read(), changelog.load(changes))
    _, sections = changelog.unreleased(text)
    return text, changelog.fragment_files(changes), \
        changelog.released_sections(sections)


def suggest(current, sections):
    """(kind, next version) or (None, None) when nothing is pending."""
    names = [n for n, items in sections if items]
    if not names:
        return None, None
    if "Breaking" in names:
        kind = "major" if current[0] >= 1 else "minor"
    elif all(n in PATCH_SECTIONS for n in names):
        kind = "patch"
    else:
        kind = "minor"
    return kind, bump(current, kind)


# ---------------------------------------------------------------- pm state

def pm_modules():
    try:
        from pmtool import cli, db, merge_train
        db.db_path()
    except Exception as e:  # noqa: BLE001 - say why, refuse
        raise Refusal("Could not open pm's home to check the merge lock "
                      "(%s)." % (str(e).splitlines() or [type(e).__name__])[0])
    return cli, db, merge_train


def project_of(repo, given):
    cli, _, _ = pm_modules()
    name = given or cli.detect_project(repo)
    if not name:
        raise Refusal("Could not tell which pm project this repository is; "
                      "pass --project.")
    return name


def read_db(db, project):
    """(test_cmd, base, recent merge events) from pm's database, read-only;
    empty when there is none."""
    path = str(db.db_path())
    if not os.path.isfile(path):
        return None, None, []
    conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    try:
        row = conn.execute("SELECT test_cmd, base FROM projects WHERE name=?",
                           (project,)).fetchone()
        evs = conn.execute(
            "SELECT kind, data FROM events WHERE project=? AND kind IN "
            "('merge', 'merge_batch') ORDER BY id DESC LIMIT 200",
            (project,)).fetchall()
    except sqlite3.Error:
        return None, None, []
    finally:
        conn.close()
    test_cmd, base = (row or (None, None))
    return test_cmd, base, [(k, json.loads(d or "{}")) for k, d in evs]


def tested_merge(repo, events, base, tree):
    """The merge sha whose tests passed on ``tree``, or None."""
    for kind, d in events:
        if d.get("base") not in (None, base):
            continue
        tests = d.get("tests") or {}
        if kind == "merge":
            ok = tests.get("returncode") == 0 or "runs" in tests
            sha = d.get("merge_sha")
        else:
            ok = bool(d.get("merged"))
            sha = d.get("head_after")
        if ok and sha and tree_of(repo, sha) == tree:
            return sha
    return None


def record_path(db):
    return os.path.join(os.path.dirname(os.path.abspath(str(db.db_path()))),
                        CHECK_RECORD)


def recorded_pass(db, project, tree):
    try:
        with open(record_path(db), encoding="utf-8") as f:
            rec = json.load(f).get(project) or {}
    except (OSError, ValueError, AttributeError):
        return None
    return rec if rec.get("tree") == tree else None


@contextlib.contextmanager
def _record_lock(path):
    """Hold an exclusive lock on ``path + ".lock"`` while the record is
    read, changed and written, so two release checks recording at once
    (two dry runs, or a dry run and the real run) never drop each other's
    pass. Without fcntl (not POSIX) the write is still atomic."""
    try:
        import fcntl
    except ImportError:  # pragma: no cover - not POSIX
        yield
        return
    with open(path + ".lock", "a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def record_pass(db, project, tree, cmd):
    """Record that the check passed on ``tree`` for ``project``. Each
    write goes through a temp file of its own in the same folder and a
    rename (``pmtool.state_file``): a shared ``.tmp`` name let one writer
    rename another's file away (FileNotFoundError)."""
    from pmtool import state_file
    path = record_path(db)
    with _record_lock(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        data[project] = {"tree": tree, "cmd": cmd,
                         "at": datetime.datetime.now(datetime.timezone.utc)
                         .strftime("%Y-%m-%dT%H:%M:%SZ")}
        state_file.write_json(path, data, indent=1)


def run_check(repo, cmd):
    """Run the check command in the checkout; (returncode, output tail)."""
    print("running %s on this commit (it can take a while)..." % cmd,
          flush=True)
    with tempfile.TemporaryFile("w+", encoding="utf-8") as log:
        rc = subprocess.run(cmd, shell=True, cwd=repo, stdout=log,
                            stderr=subprocess.STDOUT).returncode
        log.seek(0)
        tail = log.read().splitlines()[-30:]
    return rc, "\n".join(tail)


# ---------------------------------------------------------------- checks

def checks(args, repo):
    """Run every check; a dict describing the release, or Refusal."""
    if args.version and parse_version(args.version) is None:
        raise Refusal("%r is not a version of the form X.Y.Z."
                      % args.version)
    if git(repo, "remote", "get-url", REMOTE, check=False).returncode != 0:
        raise Refusal("There is no %s remote to push the release to."
                      % REMOTE)
    remote_url = out(repo, "remote", "get-url", REMOTE)
    _, db, merge_train = pm_modules()
    project = project_of(repo, args.project)
    test_cmd, db_base, events = read_db(db, project)
    base = args.base or db_base or "main"
    branch = git(repo, "symbolic-ref", "-q", "--short", "HEAD",
                 check=False).stdout.strip()
    if branch != base:
        raise Refusal("The checkout is on %s, not on the base branch %s."
                      % (branch or "a detached HEAD", base))
    if out(repo, "status", "--porcelain", "--untracked-files=all"):
        raise Refusal("The checkout has uncommitted or untracked files; "
                      "commit or remove them first.")
    f = git(repo, "fetch", "-q", "--no-tags", REMOTE,
            "+refs/heads/%s:refs/remotes/%s/%s" % (base, REMOTE, base),
            check=False)
    if f.returncode != 0:
        raise Refusal("Could not fetch %s from %s: %s"
                      % (base, REMOTE, (f.stderr.strip().splitlines()
                                        or ["no output"])[-1]))
    counts = out(repo, "rev-list", "--left-right", "--count",
                 "%s...%s/%s" % (base, REMOTE, base)).split()
    ahead, behind = int(counts[0]), int(counts[1])
    if behind and ahead:
        raise Refusal("%s has diverged from %s/%s (%d and %d commits apart); "
                      "sync it first." % (base, REMOTE, base, ahead, behind))
    if behind:
        raise Refusal("%s is %d commit(s) behind %s/%s; pull first."
                      % (base, behind, REMOTE, base))

    versions = read_versions(repo)
    cur_text = versions.get(VERSION_FILES[0][0])
    current = parse_version(cur_text)
    if current is None:
        raise Refusal("%s has no X.Y.Z __version__." % VERSION_FILES[0][0])
    odd = sorted(k for k, v in versions.items() if v != cur_text)
    if odd:
        raise Refusal("%s says %s but %s says %s; make them agree first."
                      % (odd[0], versions[odd[0]], VERSION_FILES[0][0],
                         cur_text))
    problems = changelog.check(os.path.join(repo, "changes"))
    if problems:
        raise Refusal("The changelog check fails (%s); fix the fragment "
                      "first." % problems[0])
    text, frags, sections = pending(repo)  # SystemExit: no [Unreleased]
    new = parse_version(args.version) if args.version else \
        bump(current, args.kind)
    version, tag = vstr(new), "v" + vstr(new)
    if git(repo, "rev-parse", "-q", "--verify", "refs/tags/" + tag,
           check=False).returncode == 0:
        raise Refusal("The tag %s already exists here." % tag)
    ls = git(repo, "ls-remote", "--tags", REMOTE, "refs/tags/" + tag,
             check=False)
    if ls.returncode != 0:
        raise Refusal("Could not list %s's tags: %s"
                      % (REMOTE, ls.stderr.strip()))
    if ls.stdout.strip():
        raise Refusal("The tag %s already exists on %s." % (tag, REMOTE))
    if new <= current:
        raise Refusal("%s is not higher than the current version %s."
                      % (version, cur_text))
    if not any(items for _, items in sections):
        raise Refusal("There is nothing to release: no fragments in changes/ "
                      "and nothing under [Unreleased].")
    lock = merge_train.lock_path(project, base)
    if merge_train.lock_held(lock):
        raise Refusal("A `pm merge` into %s is running (lock file %s); wait "
                      "for it to finish." % (base, lock))
    # Cheap and before the long check: a file naming the new version
    # already (an example command, a test pinned to it) fails the tests
    # once the bump makes it current.
    stray = stray_version_lines(repo, version)
    if stray:
        raise Refusal(stray_refusal(version, stray))

    head = out(repo, "rev-parse", "HEAD")
    tree = tree_of(repo, "HEAD")
    check_cmd = os.environ.get("RELEASE_CHECK_CMD") or CHECK_CMD
    if args.skip_check:
        how = "not run: %s" % args.skip_check
    else:
        sha = None
        if test_cmd and check_cmd in test_cmd:
            sha = tested_merge(repo, events, base, tree)
        rec = None if sha else recorded_pass(db, project, tree)
        if sha:
            how = "passed in `pm merge` of %s (same tree)" % sha[:7]
        elif rec:
            how = "passed when this script ran it at %s (same tree)" % rec["at"]
        else:
            rc, tail = run_check(repo, check_cmd)
            if rc != 0:
                raise Refusal("%s failed on this commit (exit %d); fix it "
                              "before releasing.\n%s" % (check_cmd, rc, tail))
            if out(repo, "status", "--porcelain", "--untracked-files=all") \
                    or out(repo, "rev-parse", "HEAD") != head:
                raise Refusal("%s changed the checkout; commit or remove "
                              "what it left first." % check_cmd)
            record_pass(db, project, tree, check_cmd)
            how = "passed just now"
    return {"project": project, "base": base, "current": cur_text,
            "version": version, "tag": tag, "head": head, "text": text,
            "fragments": frags, "sections": sections, "check": how,
            "check_cmd": check_cmd, "remote_url": remote_url, "lock": lock,
            "merge_train": merge_train}


# ---------------------------------------------------------------- release

def trailers(args):
    lines = list(args.trailer or [])
    env = os.environ.get("RELEASE_TRAILERS", "")
    lines += [ln.strip() for ln in env.splitlines() if ln.strip()]
    return lines


def commit_message(r, args):
    msg = "Release %s" % r["tag"]
    if args.skip_check:
        msg += ("\n\nReleased without running %s or the tests on the bumped "
                "tree: %s" % (r["check_cmd"], args.skip_check))
    t = trailers(args)
    if t:
        msg += "\n\n" + "\n".join(t)
    return msg + "\n"


def plan(repo, r, args):
    """What the release writes: (bumps, changelog text, section, regen)."""
    date = args.date or datetime.date.today().isoformat()
    new_log, section = changelog.release(r["text"], r["version"], date)
    bumps = bumped_files(repo, r["version"])
    return bumps, new_log, section, needs_regen(repo, r["current"])


def needs_regen(repo, current):
    """Whether README_AGENTS.md (generated from reference/) mentions the
    old version, so scripts/reference.py --write must run."""
    if not os.path.isfile(os.path.join(repo, "scripts", "reference.py")):
        return False
    ref = os.path.join(repo, "reference")
    paths = [os.path.join(repo, "README_AGENTS.md")]
    if os.path.isdir(ref):
        paths += [os.path.join(ref, n) for n in sorted(os.listdir(ref))
                  if n.endswith(".md")]
    for p in paths:
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as f:
                if re.search(r"(?<![\d.])%s(?![\d])" % re.escape(current),
                             f.read()):
                    return True
    return False


def push_cmd(r):
    return ["git", "push", "--atomic", REMOTE,
            "refs/heads/%s:refs/heads/%s" % (r["base"], r["base"]),
            "refs/tags/%s:refs/tags/%s" % (r["tag"], r["tag"])]


def print_plan(repo, r, args, bumps, section, regen):
    print("Release %s of %s (dry run: nothing was changed)"
          % (r["tag"], r["project"]))
    print("version: %s -> %s" % (r["current"], r["version"]))
    print("check: %s" % r["check"])
    print("new version named elsewhere: nowhere")
    _, shown = bumped_check_cmds(repo, resolve=False)
    if args.skip_check:
        shown = "not run: --skip-check"
    print("after the bump, before the commit: the version scan again, then "
          "%s" % (shown or "no version-dependent tests (none found)"))
    print()
    print("version bumps:")
    for rel, old, new in bumps:
        sys.stdout.writelines(difflib.unified_diff(
            old.splitlines(True), new.splitlines(True), "a/" + rel,
            "b/" + rel, n=0))
    print()
    print("CHANGELOG.md: %d fragment(s) from changes/ removed and, with "
          "what was already under [Unreleased], filed under this new "
          "section:" % len(r["fragments"]))
    print()
    print(section)
    if regen:
        print("README_AGENTS.md: regenerated (scripts/reference.py --write)")
    print("commit:")
    for ln in commit_message(r, args).strip().split("\n"):
        print("  " + ln if ln else "")
    print("tag: %s (annotated; its message is the section above)" % r["tag"])
    print("commands:")
    print("  git add -A")
    print("  git commit -F <message>")
    print("  git tag -a %s --cleanup=verbatim -F <section>" % r["tag"])
    if args.no_push:
        print("  (not pushed: --no-push)")
    else:
        print("  " + " ".join(push_cmd(r)))


def write(repo, r, args, bumps, new_log, section, regen):
    """Write, commit and tag; undo everything on failure. The commit sha."""
    head, tag = r["head"], r["tag"]
    tagged = False
    try:
        for rel, _, new in bumps:
            with open(os.path.join(repo, rel), "w", encoding="utf-8") as f:
                f.write(new)
        with open(os.path.join(repo, "CHANGELOG.md"), "w",
                  encoding="utf-8") as f:
            f.write(new_log)
        for name in r["fragments"]:
            os.remove(os.path.join(repo, "changes", name))
        if regen:
            subprocess.run([sys.executable, "scripts/reference.py",
                            "--write"], cwd=repo, check=True,
                           stdout=subprocess.DEVNULL)
        check_bumped_tree(repo, r, args)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-F", "-",
            input=commit_message(r, args))
        git(repo, "tag", "-a", tag, "--cleanup=verbatim", "-F", "-",
            input=section)
        tagged = True
        return out(repo, "rev-parse", "HEAD")
    except BaseException:
        undo(repo, head, tag if tagged else None)
        raise


def undo(repo, head, tag):
    if tag:
        git(repo, "tag", "-d", tag, check=False)
    git(repo, "reset", "-q", "--hard", head, check=False)


def run(args, repo):
    r = checks(args, repo)
    bumps, new_log, section, regen = plan(repo, r, args)
    if args.dry_run:
        print_plan(repo, r, args, bumps, section, regen)
        return 0
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(r["merge_train"].merge_lock(
                r["project"], [r["base"]], wait=0))
        except Exception as e:  # noqa: BLE001 - a merge got there first
            raise Refusal("A `pm merge` into %s started meanwhile (%s); run "
                          "the release again when it is done."
                          % (r["base"], e))
        if out(repo, "rev-parse", "HEAD") != r["head"]:
            raise Refusal("%s moved while checking; run the release again."
                          % r["base"])
        sha = write(repo, r, args, bumps, new_log, section, regen)
        print("released %s: version %s, commit %s, tag %s (%d fragment(s) "
              "into CHANGELOG.md)" % (r["tag"], r["version"], sha[:7],
                                      r["tag"], len(r["fragments"])))
        if args.no_push:
            print("not pushed (--no-push); push both later with:")
            print("  " + " ".join(push_cmd(r)))
            return 0
        p = subprocess.run(["git", "-C", repo] + push_cmd(r)[1:],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True)
        if p.returncode != 0:
            undo(repo, r["head"], r["tag"])
            why = (p.stdout.strip().splitlines() or ["no output"])[-1]
            print("release: the push to %s was refused (%s), so the release "
                  "commit and the tag %s were removed again; sync %s with "
                  "%s (git pull --ff-only) and run the release again."
                  % (REMOTE, why, r["tag"], r["base"], REMOTE),
                  file=sys.stderr)
            return 1
    print("pushed %s and %s to %s" % (r["base"], r["tag"], REMOTE))
    url = github_url(r["remote_url"], r["tag"])
    print("on GitHub: %s" % url if url else
          "origin is not on GitHub: no tag page to show")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__.split("\n")[0],
        epilog="See docs/releasing.md.")
    ap.add_argument("version", nargs="?", help="the new version, X.Y.Z")
    g = ap.add_mutually_exclusive_group()
    for k in ("major", "minor", "patch"):
        g.add_argument("--" + k, dest="kind", action="store_const", const=k,
                       help="the next %s version" % k)
    g.add_argument("--suggest", action="store_true",
                   help="print the next version from the pending changes")
    ap.add_argument("--dry-run", action="store_true",
                    help="run every check, print what would change, "
                         "change nothing")
    ap.add_argument("--no-push", action="store_true",
                    help="commit and tag locally; print the push command")
    ap.add_argument("--skip-check", metavar="REASON",
                    help="don't require a passing scripts/check.sh on this "
                         "tree; REASON goes into the commit message")
    ap.add_argument("--trailer", action="append", metavar="LINE",
                    help="a line at the end of the commit message (also "
                         "$RELEASE_TRAILERS, one per line)")
    ap.add_argument("--base", help="the base branch (default: the "
                    "project's, else main)")
    ap.add_argument("--project", help="the pm project (default: the "
                    "repository's)")
    ap.add_argument("--date", help=argparse.SUPPRESS)
    ap.add_argument("--repo", default=ROOT, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    repo = args.repo
    try:
        if args.suggest:
            if args.version:
                ap.error("--suggest takes no version")
            cur = read_versions(repo).get(VERSION_FILES[0][0])
            current = parse_version(cur)
            if current is None:
                raise Refusal("%s has no X.Y.Z __version__."
                              % VERSION_FILES[0][0])
            _, _, sections = pending(repo)
            kind, nxt = suggest(current, sections)
            if kind is None:
                print("nothing to release since %s" % cur)
                return 1
            counts = ", ".join("%d %s" % (len(i), n.lower())
                               for n, i in sections)
            print(vstr(nxt))
            print("%s: %s since %s%s" % (
                kind, counts, cur, " (Breaking before 1.0: a minor)"
                if kind == "minor" and any(n == "Breaking" for n, _ in
                                           sections) else ""))
            return 0
        if bool(args.version) == bool(args.kind):
            ap.error("give a version X.Y.Z or one of --major, --minor, "
                     "--patch")
        if args.skip_check is not None and not args.skip_check.strip():
            raise Refusal("--skip-check needs a reason.")
        return run(args, repo)
    except Refusal as e:
        print("release: %s" % e, file=sys.stderr)
        return 1
    except SystemExit as e:  # changelog.py's refusals (no [Unreleased]...)
        if not isinstance(e.code, str):
            raise
        print("release: %s." % e.code.rstrip("."), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
