"""Spike results in the knowledge base: when a spike task finishes, its
write-up becomes a page of the project's knowledge base, linked to the
task, so the user reads it on the board's Knowledge page (and with
``pm kb show``) instead of hunting for a doc on a branch. Design:
``docs/kb/design.md`` section 12.

**What a spike is.** A task with the label ``spike`` (the ``spike``
template sets it). Its detail names its deliverable with a line
``Deliverable: docs/spikes/NAME.md`` (:func:`deliverable`; ``pm task
lint`` says when a spike has none, :func:`lint`), and the doc has a
``Decision:`` (or ``Recommendation:``) line: the answer in one paragraph
(:func:`decision`).

**When.** ``pm merge`` (one task or a train) and ``pm task move SLUG
done`` call :func:`after_finish`: it reads the doc from the merged tree
(the merge commit; for a move, the base branch, then the task's branch,
then the checkout) and creates or updates the page (:func:`save`). It
never blocks the merge or the move: when the doc or its decision line is
missing it says so, with the command that adds the page by hand
(``pm kb spike SLUG --from FILE``, :func:`cmd_spike`, also the backfill).
A spike in review can have its page saved before the merge (by hand, or
by ``pm task move SLUG review`` while ``auto_merge`` is off), read from
its branch and marked :data:`REVIEW_MARK`; the merge's save replaces it
and drops the mark, and ``pm task drop`` keeps it marked
:data:`DROPPED_MARK` (:func:`after_drop`; docs/kb/design.md section 12,
"In review").

**The page.** Kind ``page``, tag ``spike``, linked to the task, slug the
page holding this task's write-up (:func:`owner`: each save records its
task in its event; a link to a task is related reading and never makes a
page its result), else the task's slug, title the task's title, summary the decision paragraph, body the whole write-up (up to
``kb.MAX_PAGE_BODY``) and a closing ``Source:`` line with the file and
commit. Provenance: author ``pm`` (``you`` at a terminal, ``agent`` for a
caller that may not write as the PM: :func:`_author`), the task, its
last run, the commit. A second finish edits the page (``kb_history`` keeps
the old text) and writes nothing when nothing changed; a page the user
removed is left alone, and one deleted for good is not added again
without ``--force``. An existing entry that isn't this task's page (not
a page, not a spike page, another task's write-up: :func:`conflict`) is
never overwritten: refused with the command to save a new page, unless
``--replace`` (pages only). The file's text is masked when read, as git data is
(``text_mask.mask_text``). Standard library only.
"""

import json
import os
import re

from pmtool import db, gitops, kb  # text_mask: where it is used

LABEL = "spike"
TAG = "spike"
DELIVERABLE_RE = re.compile(
    r"(?im)^[ \t>*_-]*deliverable[*_]*[ \t]*:[ \t*_`]*"
    r"([A-Za-z0-9._][A-Za-z0-9._/-]*\.md)\b")
_SECTION_HEAD_RE = re.compile(r"(?im)^#{1,6}[ \t]+deliverables?\b.*$")
# In a "Deliverable" section, a path that starts its line (after list
# markers, numbering, quote marks, emphasis or backticks): "- docs/x.md",
# "`docs/x.md`". A path mentioned in passing in a sentence ("like the
# attachments spike at docs/spikes/attachments.md") is not the deliverable.
_LINE_PATH_RE = re.compile(r"(?m)^[ \t>*_+-]*(?:\d+[.)][ \t]+)?[`*_]*"
                           r"([A-Za-z0-9_][A-Za-z0-9._/-]*\.md)\b")
DECISION_RE = re.compile(r"(?i)^[ \t>*_-]*(decision|recommendation)[*_]*"
                         r"[ \t]*:")
_DECISION_HEAD_RE = re.compile(r"(?i)^#{1,6}[ \t]+(decision)"
                               r"[ \t#]*$")
SOURCE_PREFIX = "Source: "
# A page saved while its spike is in review (not merged yet) says so at the
# start of its summary and of its body, so a worker reading it in a brief
# knows the decision may still change; the merge's save drops it. A dropped
# spike's page keeps its text with the second mark (kb-starts-from-empty).
REVIEW_MARK = "In review, not merged yet"
DROPPED_MARK = "From a spike that was not merged"
_MARK_RE = re.compile(r"\A> \*\*(%s|%s)\.\*\*[^\n]*\n\n" % (
    re.escape(REVIEW_MARK), re.escape(DROPPED_MARK)))


# ---------------------------------------------------------------- the task

def is_spike(task):
    """Is ``task`` a spike (it has the ``spike`` label)?"""
    return LABEL in ((task or {}).get("labels") or [])


def _safe_path(path):
    p = (path or "").strip().strip("`")
    if not p or p.startswith(("/", "~")) or ".." in p.split("/"):
        return None
    return os.path.normpath(p)


def deliverable(detail):
    """The repo path of the spike's write-up from its detail: the path on
    a ``Deliverable: PATH.md`` line, else the first ``.md`` path that
    starts a line of a "Deliverable" section (not one in the middle of a
    sentence). None when there is none (or it isn't a relative path
    inside the repo)."""
    text = detail or ""
    m = DELIVERABLE_RE.search(text)
    if m:
        return _safe_path(m.group(1))
    h = _SECTION_HEAD_RE.search(text)
    if h:
        rest = text[h.end():]
        nxt = re.search(r"(?m)^#{1,6}[ \t]", rest)
        m = _LINE_PATH_RE.search(rest[:nxt.start()] if nxt else rest)
        if m:
            return _safe_path(m.group(1))
    return None


def lint(task):
    """What keeps a spike task from saving its result (``pm task lint``):
    sentences, empty for a task that isn't a spike or is fine."""
    if not is_spike(task):
        return []
    if deliverable(task.get("detail")):
        return []
    return ["a spike needs a 'Deliverable: path/to/doc.md' line saying "
            "where its write-up goes (pm merge saves that doc as the task's "
            "knowledge base page)"]


# ---------------------------------------------------------------- the doc

def _clean_line(s):
    s = s.replace("**", "").replace("__", "")
    return " ".join(s.split())


def decision(text):
    """The decision paragraph of a write-up: from its first ``Decision:``
    or ``Recommendation:`` line (or the paragraph under a "Decision"
    heading) to the next blank line, on one line with the bold marks
    dropped, at most ``kb.MAX_SUMMARY`` characters. None when there is
    none."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    fence = False
    for i, line in enumerate(lines):
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
            continue
        if fence:
            continue
        start = None
        if DECISION_RE.match(line):
            start = i
        elif _DECISION_HEAD_RE.match(line):
            start = next((j for j in range(i + 1, len(lines))
                          if lines[j].strip()), None)
            if start is not None and lines[start].lstrip().startswith("#"):
                start = None
        if start is None:
            continue
        para = []
        for nxt in lines[start:]:
            if not nxt.strip() or (para and nxt.lstrip().startswith("#")):
                break
            para.append(nxt.strip())
        s = _clean_line(" ".join(para).lstrip(">-* \t"))
        if not s:
            continue
        if len(s) > kb.MAX_SUMMARY:
            s = s[:kb.MAX_SUMMARY - 1].rstrip() + "…"
        return s
    return None


def _git_text(root, *args):
    try:
        p = gitops._git(root, list(args), check=False, timeout=30)
    except gitops.GitError:
        return None
    return p.stdout if p.returncode == 0 else None


def _sha(root, rev):
    out = _git_text(root, "rev-parse", "--verify", "--quiet",
                    rev + "^{commit}")
    return out.strip() if out and out.strip() else None


def read_at(root, rev, path):
    """``(text, sha)`` of ``path`` in commit ``rev``, or None."""
    sha = _sha(root, rev)
    if sha is None:
        return None
    text = _git_text(root, "show", "%s:%s" % (sha, path))
    return (text, sha) if text is not None else None


def read_file(path):
    """``(text, repo_path, sha)`` of a file on disk: ``repo_path`` is its
    path in its repository (its base name outside one: never a
    home-directory path, as ``pm kb import`` records), ``sha`` the last commit
    that changed it when it has no uncommitted changes, else None.
    ValueError when it can't be read."""
    full = os.path.realpath(os.path.abspath(os.path.expanduser(path)))
    try:
        with open(full, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError("--from: cannot read %s: %s"
                         % (path, getattr(e, "strerror", None) or e))
    top = gitops.repo_root(os.path.dirname(full))
    if not top:
        return text, os.path.basename(full), None
    top = os.path.realpath(top)
    rel = os.path.relpath(full, top)
    sha = None
    dirty = _git_text(top, "status", "--porcelain", "--", rel)
    if dirty is not None and not dirty.strip():
        out = (_git_text(top, "log", "-1", "--format=%H", "--", rel)
               or "").strip()
        sha = out or None
    return text, rel, sha


# ---------------------------------------------------------------- the page

# Whose write-up a page holds is data, not a link: every save writes its
# task into the page's kb_add/kb_edit event (``spike``). A link from a task
# to a page is related reading (a brief, the request assistant) and never
# makes the page that task's result (kb-spike-overwrites-linked-page).
OWNER_KEY = "spike"


def _entry_events(conn, project, slug):
    """The entry's add, edit and purge events, newest first."""
    return conn.execute(
        "SELECT kind, data FROM events WHERE project = ? AND kind IN"
        " ('kb_add', 'kb_edit', 'kb_purge') AND json_valid(data) AND"
        " json_extract(data, '$.entry') = ? ORDER BY id DESC",
        (project, slug)).fetchall()


def owner(conn, project, slug):
    """The spike task whose write-up the page ``slug`` holds: the task of
    the last :func:`save` to it (its ``spike`` event data), else (a page
    saved before that was recorded) the task its creator named. None when
    neither says (a page added by hand, or not a spike's)."""
    for kind, data in _entry_events(conn, project, slug):
        d = json.loads(data)
        if d.get(OWNER_KEY):
            return d[OWNER_KEY]
        # Created, deleted, or its body rewritten by something other than
        # a save (a restore by hand): the last save no longer speaks.
        if kind in ("kb_add", "kb_purge") or "body" in (d.get("fields")
                                                        or ()):
            break
    row = conn.execute(
        "SELECT h.task FROM kb_history h JOIN kb_entries e ON e.id ="
        " h.entry_id WHERE e.project = ? AND e.slug = ? AND h.action ="
        " 'add' ORDER BY h.id LIMIT 1", (project, slug)).fetchone()
    return row[0] if row and row[0] else None


def _owned(conn, project, task_slug):
    """Slugs of the pages holding spike ``task_slug``'s write-up (newest
    save first)."""
    seen = []
    for (s,) in conn.execute(
            "SELECT json_extract(data, '$.entry') FROM events WHERE project"
            " = ? AND kind IN ('kb_add', 'kb_edit') AND json_valid(data) AND"
            " json_extract(data, '$.%s') = ? ORDER BY id DESC" % OWNER_KEY,
            (project, task_slug)).fetchall() + conn.execute(
            "SELECT e.slug FROM kb_entries e JOIN kb_history h ON h.entry_id"
            " = e.id WHERE e.project = ? AND h.action = 'add' AND h.task = ?"
            " ORDER BY e.id DESC", (project, task_slug)).fetchall():
        if s and s not in seen:
            seen.append(s)
    out = []
    for s in seen:
        try:
            e = kb.get_entry(conn, project, s)
        except KeyError:
            continue
        if e["kind"] == "page" and TAG in e["tags"] and \
                owner(conn, project, s) == task_slug:
            out.append(s)
    return out


def find_page(conn, project, task_slug, entry=None):
    """The spike's page (removed ones too): ``entry`` when given, else the
    page holding this task's write-up (:func:`owner`), else the entry whose
    slug is the task's. A page merely linked to the task is never it.
    ``(slug, entry or None)``."""
    if entry:
        slug = db._clean_slug(entry)
    else:
        owned = _owned(conn, project, task_slug)
        slug = owned[0] if owned else task_slug
    try:
        return slug, kb.get_entry(conn, project, slug)
    except KeyError:
        return slug, None


def conflict(conn, project, task_slug, eslug, e):
    """Why spike ``task_slug``'s write-up must not go to the existing entry
    ``e`` (slug ``eslug``), or None when it is this task's page: one that
    holds its write-up, or a spike page with the task's slug that no
    other task's save wrote. ``(reason, other_task)``."""
    if e["kind"] != "page":
        return "is a %s, not a page" % e["kind"], None
    own = owner(conn, project, eslug)
    if own == task_slug:
        return None
    if own:
        return "holds spike %s's write-up" % own, own
    if TAG not in e["tags"]:
        return "is not a spike page", None
    if eslug != task_slug:
        return ("is a spike page that no save of %s wrote" % task_slug,
                None)
    return None


def new_slug(conn, project, task_slug):
    """A free slug for the task's own page: ``SLUG-result`` (then
    ``SLUG-result-2`` ...)."""
    base = "%s-result" % task_slug
    cand, n = base, 2
    while conn.execute("SELECT 1 FROM kb_entries WHERE project = ? AND slug"
                       " = ?", (project, cand)).fetchone():
        cand, n = "%s-%d" % (base, n), n + 1
    return cand


def _purged(conn, project, slug):
    for (ts, data) in conn.execute(
            "SELECT ts, data FROM events WHERE project = ? AND kind ="
            " 'kb_purge' ORDER BY id DESC", (project,)):
        try:
            if json.loads(data).get("entry") == slug:
                return ts
        except ValueError:
            continue
    return None


def source_line(path, sha, task_slug):
    return "%s`%s`%s, from spike task %s." % (
        SOURCE_PREFIX, path, " at commit %s" % sha[:12] if sha else "",
        task_slug)


def page_body(text, path, sha, task_slug):
    """The page's body: the write-up as written, then a rule and the
    ``Source:`` line."""
    return "%s\n\n---\n%s" % (text.strip(),
                              source_line(path, sha, task_slug))


def mark_of(entry):
    """:data:`REVIEW_MARK` or :data:`DROPPED_MARK` when the page ``entry``
    carries one, else None."""
    m = _MARK_RE.match((entry or {}).get("body") or "")
    return m.group(1) if m else None


def bare_summary(summary):
    """A page's summary without the mark :func:`save` puts before it."""
    s = summary or ""
    for mark in (REVIEW_MARK, DROPPED_MARK):
        if s.startswith(mark + " (") and "): " in s:
            return s.split("): ", 1)[1]
    return s


def _marked(mark, why, summary, text):
    """``(summary, body)`` with ``mark`` and its ``why`` in front."""
    note = "%s (%s)" % (mark, why)
    summary = (note + ": " + bare_summary(summary))
    if len(summary) > kb.MAX_SUMMARY:
        summary = summary[:kb.MAX_SUMMARY - 1].rstrip() + "…"
    return summary, "> **%s.** %s.\n\n%s" % (
        mark, why[0].upper() + why[1:], _MARK_RE.sub("", text, count=1))


def write_up(body):
    """A page body without the closing ``Source:`` line :func:`page_body`
    adds, nor the mark of a spike in review (what is compared to tell
    whether the write-up changed)."""
    body = _MARK_RE.sub("", body or "", count=1)
    head, sep, tail = (body or "").rpartition("\n\n---\n" + SOURCE_PREFIX)
    if sep and "\n" not in tail.strip():
        return head.strip()
    return (body or "").strip()


def hand_command(task_slug, path=None, project=None):
    p = "pm -p %s" % project if project else "pm"
    return ("%s kb spike %s --from %s" % (p, task_slug, path or "FILE")
            + ' --decision "<the decision in one paragraph>"')


def _author(writer, conn=None, project=None):
    """The default author of a spike's page: ``you`` at a terminal,
    ``worker`` for a pm worker run, ``pm`` for a caller that may write as
    the PM (:func:`pmtool.kb_review.problem`), ``lead`` for a squad lead,
    else ``agent`` (a sub-agent, a session that isn't the PM)."""
    from pmtool import text_mask
    if writer == text_mask.USER:
        return "you"
    if os.environ.get("PM_WORKER_TASK"):
        return "worker"
    if conn is not None and project:
        from pmtool import kb_review
        if kb_review.problem(conn, project, "pm"):
            return "agent" if kb_review.problem(conn, project, "lead") \
                else "lead"
    return "pm"


def save(conn, project, task, text, path, sha, decision_text=None,
         entry=None, writer=None, author=None, run=None, dry_run=False,
         force=False, replace=False, review=None):
    """Create or update the spike's page from write-up ``text`` (read from
    ``path`` at commit ``sha``). Returns ``{task, entry, action, path,
    commit, title, summary, chars, changed, warn, text}``: ``action`` is
    ``add``, ``update``, ``unchanged``, ``skipped`` (``warn`` True and
    ``text`` says why: no decision line, too long, the page was removed or
    deleted for good) or ``refused``: the target exists and isn't this
    task's page (:func:`conflict`; ``reason`` and ``suggest``, the command
    that saves it as a new page). ``replace`` overwrites such a page
    anyway (never an entry that isn't a page); ``replaced`` then says what
    it held. ``dry_run`` writes nothing and says what it would do.
    ``review`` (``{source}``: where the text was read, e.g. "branch
    `pm/x` at abc1234"): the spike is in review, not merged, so the page
    is marked :data:`REVIEW_MARK` with who saved it and when
    (``in_review`` in the result); a later save without it (the merge)
    drops the mark."""
    from pmtool import text_mask
    slug = task["slug"]
    writer = text_mask.check_writer(writer or text_mask.cli_writer())
    if author is None:
        author = _author(writer, conn, project)
    text = text_mask.mask_text(text or "")
    summary = text_mask.mask_text(decision_text) if decision_text else \
        decision(text)
    out = {"task": slug, "entry": None, "action": "skipped", "path": path,
           "commit": sha, "title": None, "summary": summary, "chars": 0,
           "changed": [], "warn": True, "dry_run": bool(dry_run)}

    def skip(msg):
        out["text"] = "knowledge base: spike %s has no page yet: %s" % (
            slug, msg)
        return out

    eslug, e = find_page(conn, project, slug, entry)
    why = conflict(conn, project, slug, eslug, e) \
        if e is not None and not e["removed"] else None
    if why and (not replace or e["kind"] != "page"):
        out["entry"] = eslug
        out["action"] = "refused"
        out["reason"] = why[0]
        out["suggest"] = "pm kb spike %s --entry %s" % (
            slug, new_slug(conn, project, slug))
        out["text"] = (
            "knowledge base: spike %s's write-up was not saved: the entry %s "
            "%s, and a spike's write-up never overwrites another page. Save "
            "it as a new page: `%s`%s" % (
                slug, eslug, why[0], out["suggest"],
                " (or replace it: add --replace)" if e["kind"] == "page"
                else ""))
        return out
    if not text.strip():
        return skip("%s is empty. Add it by hand: %s"
                    % (path, hand_command(slug, path)))
    if not summary:
        # No Decision: line, but the page exists (saved by hand with
        # --decision): keep its decision and update the rest, so the
        # backfill can be rerun without a warning for it.
        if e is not None and not e["removed"] and not why and \
                e["summary"]:
            summary = bare_summary(e["summary"])
    if not summary:
        return skip("%s has no 'Decision:' line (the answer in one "
                    "paragraph). Add one to the doc, or add the page by "
                    "hand: %s" % (path, hand_command(slug, path)))
    summary = " ".join(summary.split())[:kb.MAX_SUMMARY]
    body = page_body(text, path, sha, slug)
    new_mark = None
    if review:
        new_mark = REVIEW_MARK
        summary, body = _marked(REVIEW_MARK, "saved %s by %s from %s, "
                                "before the merge; the decision may still "
                                "change, and the merge replaces this page"
                                % (db.now()[:16].replace("T", " "), author,
                                   review.get("source") or path),
                                summary, body)
    out["summary"] = summary
    out["in_review"] = bool(review)
    out["chars"] = len(body)
    if len(body) > kb.MAX_PAGE_BODY:
        return skip("%s is %d characters and a page holds at most %d. "
                    "Shorten or split the doc, then run `pm kb spike %s`"
                    % (path, len(body), kb.MAX_PAGE_BODY, slug))
    title = " ".join((task.get("title") or slug).split())
    if len(title) > kb.MAX_TITLE:
        title = title[:kb.MAX_TITLE - 1].rstrip() + "…"
    out["title"] = title
    out["entry"] = eslug
    if e is not None and e["removed"]:
        out["text"] = ("knowledge base: the page %s of spike %s was removed "
                       "(%s); it is left as it is. Restore it with `pm kb "
                       "restore %s`, then run `pm kb spike %s`"
                       % (eslug, slug, e["removed"], eslug, slug))
        return out
    if why:
        out["replaced"] = {"reason": why[0], "task": why[1]}
    if e is None and not force:
        gone = _purged(conn, project, eslug)
        if gone:
            out["text"] = ("knowledge base: the page %s of spike %s was "
                           "deleted for good (%s); it is not added again. "
                           "To add it anyway: `pm kb spike %s --force`"
                           % (eslug, slug, gone, slug))
            return out
    if e is None:
        changed = ["kind", "title", "summary", "body", "tags", "tasks"]
    else:
        # The write-up itself decides: the same text read at another
        # commit (only the Source line differs) is no change.
        # The mark's own date is no change either: only whether there is
        # one (in review, merged).
        same_mark = mark_of(e) == new_mark
        changed = ["title"] if e["title"] != title else []
        if bare_summary(e["summary"]) != bare_summary(summary) or \
                not same_mark:
            changed.append("summary")
        if write_up(e["body"]) != write_up(body) or not same_mark:
            changed.append("body")
        if TAG not in e["tags"]:
            changed.append("tags")
        if slug not in e["tasks"]:
            changed.append("tasks")
    out["changed"] = changed
    out["action"] = "add" if e is None else ("update" if changed
                                             else "unchanged")
    out["warn"] = False
    where = "%s%s" % (path, " at %s" % sha[:7] if sha else "")
    gone_hint = ("; the old text is in `pm kb show %s --history`: put it "
                 "back with `pm kb edit %s --title ... --summary ... --body "
                 "@FILE`" % (eslug, eslug))
    if dry_run:
        verb = {"add": "would add", "update": "would %s" % (
            "replace" if why else "update"),
            "unchanged": "would leave unchanged"}[out["action"]]
        out["text"] = ("knowledge base: %s page %s for spike %s from %s "
                       "(%d characters%s): %s" % (
                           verb, eslug, slug, where, len(body),
                           "; changes " + ", ".join(changed)
                           if e is not None and changed else "", summary))
        return out
    if out["action"] == "unchanged":
        out["text"] = ("knowledge base: page %s of spike %s is up to date "
                       "(%s)" % (eslug, slug, where))
        return out
    if run is None:
        from pmtool import runs
        rs = runs.list_runs(conn, project, slug)
        run = rs[-1]["run"] if rs else None
    prov = kb.provenance(conn, project, writer=writer, author=author,
                         task=slug, run=run, commit=sha)
    mark = {OWNER_KEY: slug}
    if review:
        mark["in_review"] = True
    marked = (" (marked \"%s\": the spike is not merged)" % REVIEW_MARK
              if review else "")
    if e is None:
        kb.add_entry(conn, project, eslug, title, kind="page",
                     summary=summary, body=body, tags=[TAG], tasks=[slug],
                     writer=writer, prov=prov, event=mark)
        out["text"] = ("knowledge base: saved spike %s's write-up (%s) as "
                       "page %s%s: pm kb show %s" % (slug, where, eslug,
                                                     marked, eslug))
    else:
        kb.edit_entry(conn, project, eslug,
                      title=title if "title" in changed else None,
                      summary=summary if "summary" in changed else None,
                      body=body if "body" in changed else None,
                      add_tags=[TAG], writer=writer, prov=prov, event=mark)
        if slug not in e["tasks"]:
            kb.link_task(conn, project, eslug, slug, writer=writer,
                         prov=prov)
        if why:
            out["text"] = ("knowledge base: replaced page %s (it %s) with "
                           "spike %s's write-up (%s; changed %s)%s" % (
                               eslug, why[0], slug, where,
                               ", ".join(changed) or "nothing", gone_hint))
        else:
            out["text"] = ("knowledge base: updated page %s from spike %s's "
                           "write-up (%s; changed %s; the old text is in `pm "
                           "kb show %s --history`)%s" % (
                               eslug, slug, where, ", ".join(changed), eslug,
                               marked or (" (no longer marked \"%s\")"
                                          % REVIEW_MARK
                                          if mark_of(e) else "")))
    return out


# ---------------------------------------------------------------- finding it

def locate(root, task, revs):
    """``(text, path, sha, tried)`` for the task's deliverable, read from
    the first of ``revs`` (commits or branches) that has it; ``text`` None
    when none has it (``tried`` names where pm looked)."""
    path = deliverable(task.get("detail"))
    if path is None:
        return None, None, None, []
    tried = []
    for rev in revs:
        if not rev:
            continue
        got = read_at(root, rev, path) if root else None
        tried.append(rev[:12] if re.match(r"^[0-9a-f]{40}$", rev) else rev)
        if got:
            return got[0], path, got[1], tried
    return None, path, None, tried


def missing(task, path, tried, dry_run=False, no_repository=False):
    """The result for a spike whose doc can't be found (no deliverable
    line, or not in any of the commits ``tried``; ``no_repository``: there
    is no repository to read it from, a plain folder)."""
    slug = task["slug"]
    if path is None:
        why = ("its detail names no deliverable (a 'Deliverable: "
               "path/to/doc.md' line)")
    elif no_repository:
        why = ("there is no git repository to read its deliverable %s from "
               "(pass the file with --from)" % path)
    else:
        why = "its deliverable %s isn't in %s" % (
            path, " or ".join(tried) or "the repository")
    return {"task": slug, "entry": None, "action": "skipped", "path": path,
            "commit": None, "warn": True, "dry_run": bool(dry_run),
            "text": "knowledge base: spike %s has no page yet: %s. Add it "
                    "by hand: %s" % (slug, why, hand_command(slug, path))}


def sync(conn, project, task, root, revs, dry_run=False, writer=None,
         review=False):
    """Find the deliverable in ``revs`` and :func:`save` it, or say
    plainly that there is none (:func:`missing`). ``review``: the spike is
    in review and ``revs`` is its branch (the page is marked)."""
    text, path, sha, tried = locate(root, task, revs)
    if text is None:
        return missing(task, path, tried, dry_run)
    return save(conn, project, task, text, path, sha, dry_run=dry_run,
                writer=writer, review=_review_info(revs, sha)
                if review else None)


def waits_in_review(conn, project):
    """Does a spike moved to review wait there (``auto_merge`` off)? Then
    the move saves its page from its branch: nothing else would until the
    user merges it. With ``auto_merge`` on the merge follows and saves it
    (``pm kb spike SLUG`` saves it in review either way)."""
    p = db.get_project(conn, project) or {}
    return not p.get("auto_merge", True)


def branch_of(task):
    return task.get("branch") or "pm/" + task["slug"]


def _review_info(revs, sha):
    return {"source": "branch `%s`%s" % (
        revs[0], " at %s" % sha[:7] if sha else "")}


def after_finish(ctx, task, revs, data, lines):
    """For ``pm merge``, ``pm task move ... done`` and ``pm task move ...
    review``: save a finished spike's page, or a spike's in review from
    its branch, marked :data:`REVIEW_MARK` (``revs`` is then ignored).
    Sets ``data["kb_spike"]`` (only for a spike, while the knowledge base
    is on) and appends a line (``warning:`` when there is no page). Never
    raises: a merge or a move must not fail for this."""
    try:
        t = db.get_task(ctx.conn, ctx.project, task["slug"]) or task
        status = t.get("status")
        if not is_spike(t) or status not in ("done", "review") or \
                not kb.enabled(ctx.conn, ctx.project):
            return None
        if status == "review" and not waits_in_review(ctx.conn, ctx.project):
            return None
        try:
            root = ctx.repo_root()
        except Exception:  # noqa: BLE001 - no repo: say so below
            root = None
        if status == "review":
            revs = [branch_of(t)]
        res = sync(ctx.conn, ctx.project, t, root, revs,
                   review=status == "review")
    except Exception as e:  # noqa: BLE001 - reported, never fatal
        res = {"task": task["slug"], "action": "error", "warn": True,
               "text": "knowledge base: couldn't save spike %s's page: %s. "
                       "Add it by hand: %s" % (task["slug"], e,
                                               hand_command(task["slug"]))}
    data["kb_spike"] = res
    lines.append(("warning: " if res.get("warn") else "") + res["text"])
    return res


def after_drop(conn, project, task, writer=None):
    """For ``pm task drop``, before the task is deleted: a spike's page
    saved while it was in review is kept (never deleted with the task),
    its mark changed to :data:`DROPPED_MARK` so no reader takes its
    decision for the project's. Returns ``{entry, text}`` or None (not a
    spike, no marked page, the knowledge base off). Never raises."""
    from pmtool import text_mask
    try:
        if not is_spike(task) or not kb.enabled(conn, project):
            return None
        eslug, e = find_page(conn, project, task["slug"])
        if e is None or e["removed"] or mark_of(e) != REVIEW_MARK:
            return None
        writer = text_mask.check_writer(writer or text_mask.cli_writer())
        summary, body = _marked(
            DROPPED_MARK, "task %s was dropped on %s, before it was merged; "
            "its decision was never adopted" % (task["slug"], db.now()[:10]),
            e["summary"], e["body"])
        prov = kb.provenance(conn, project, writer=writer,
                             author=_author(writer, conn, project),
                             task=task["slug"])
        kb.edit_entry(conn, project, eslug, summary=summary, body=body,
                      writer=writer, prov=prov,
                      event={OWNER_KEY: task["slug"]})
        return {"entry": eslug, "text": "knowledge base: kept page %s of "
                "the dropped spike %s, marked \"%s\" (`pm kb remove %s` "
                "is the user's)" % (eslug, task["slug"], DROPPED_MARK, eslug)}
    except Exception as e:  # noqa: BLE001 - never stops a drop
        return {"entry": None, "text": "warning: knowledge base: couldn't "
                "mark spike %s's page as not merged: %s" % (task["slug"], e)}


class _BoardCtx:
    """What :func:`after_finish` needs of a CLI context, for the board."""

    def __init__(self, conn, project, root):
        self.conn, self.project, self._root = conn, project, root

    def repo_root(self):
        if not self._root:
            raise ValueError("no repository found for project %r"
                             % self.project)
        return self._root


def after_board_move(conn, project, task, was, repo_hint=None):
    """For a board move (the task route, a drag to Done or Review): when
    ``task`` (the moved task) is a spike that just became done or review
    (``was`` its status before; not from done; review only while
    ``auto_merge`` is off, :func:`waits_in_review`), save its page as ``pm
    task move SLUG done|review`` does and return
    the result (what ``kb_spike`` holds in the answer), else None. Never
    raises: the move has already succeeded."""
    status = (task or {}).get("status")
    if was == "done" or was == status or status not in ("done", "review") \
            or not is_spike(task):
        return None
    try:
        from pmtool import gitlinks
        try:
            root = gitlinks.repo_for(conn, project, repo_hint)
        except Exception:  # noqa: BLE001 - no repo: missing() says so
            root = None
        ctx = _BoardCtx(conn, project, root)
        data = {}
        after_finish(ctx, task, move_revs(ctx, task), data, [])
        return data.get("kb_spike")
    except Exception as e:  # noqa: BLE001 - reported, never fatal
        return {"task": task["slug"], "action": "error", "warn": True,
                "text": "knowledge base: couldn't save spike %s's page: %s. "
                        "Add it by hand: %s" % (task["slug"], e,
                                                hand_command(task["slug"]))}


def move_revs(ctx, task):
    """Where ``pm task move SLUG done`` looks for the doc: the base branch,
    then the task's branch."""
    from pmtool import cli
    revs = []
    try:
        revs.append(cli._base_branch(ctx, ctx.repo_root()))
    except Exception:  # noqa: BLE001 - no repo or no base: skip it
        pass
    revs.append(task.get("branch") or "pm/" + task["slug"])
    return revs


# ---------------------------------------------------------------- pm kb spike

def cmd_spike(ctx, args):
    """``pm kb spike [SLUG] [--from FILE] [--decision TEXT] [--entry E]
    [--replace] [--all] [--dry-run] [--force]``."""
    from pmtool import cli, kb_cli
    kb_cli._require_on(ctx)
    ctx.require_project()
    if bool(args.slug) == bool(args.all):
        raise ValueError("pass a spike task's slug or --all (not both)")
    if args.all and (args.from_file or args.decision or args.entry or
                     args.replace):
        raise ValueError("--from, --decision, --entry and --replace go with "
                         "one SLUG")
    if args.author:
        from pmtool import kb_review
        kb_review.check(ctx.conn, ctx.project, args.author)
    if args.all:
        tasks = [t for t in db.list_tasks(ctx.conn, ctx.project)
                 if is_spike(t) and t["status"] == "done"]
    else:
        t = cli._get_task(ctx, args.slug)
        if not is_spike(t):
            raise ValueError(
                "%s is not a spike task (it has no %s label): pm kb spike "
                "saves a finished spike's write-up as its page. Label it "
                "first (`pm task update %s --add-label %s`), or add a page "
                "with `pm kb add SLUG TITLE --kind page`"
                % (t["slug"], LABEL, t["slug"], LABEL))
        if t["status"] not in ("done", "review"):
            raise ValueError(
                "spike %s isn't finished (status %s): its page can be saved "
                "once it is in review (marked \"%s\") and is saved when it "
                "is merged or moved to done. When its write-up is committed "
                "on %s, move it to review (`pm task move %s review`), then "
                "run this again" % (t["slug"], t["status"], REVIEW_MARK,
                                    branch_of(t), t["slug"]))
        tasks = [t]
    try:
        root = ctx.repo_root()
    except Exception:  # noqa: BLE001 - --from works outside a repo
        root = None
    decision_text = kb_cli._read(args.decision, "decision") \
        if args.decision else None
    results = []
    for t in tasks:
        review = None
        if args.from_file:
            text, path, sha = read_file(args.from_file)
            if t["status"] == "review":
                review = {"source": "`%s`%s, given by hand" % (
                    path, " at %s" % sha[:7] if sha else "")}
        elif t["status"] == "review":
            # Not merged: its write-up is on its branch, not on the base
            # (read at the branch head, never from a checkout).
            revs = [branch_of(t)]
            text, path, sha, tried = locate(root, t, revs) if root else \
                (None, deliverable(t.get("detail")), None, [])
            if text is None:
                raise ValueError(
                    "spike %s is in review, but %s: commit it on %s, or pass "
                    "the file: `%s`" % (
                        t["slug"], "its detail names no deliverable (a "
                        "'Deliverable: path/to/doc.md' line)" if path is None
                        else "its deliverable %s isn't on %s" % (
                            path, revs[0]) if root else
                        "there is no repository to read %s from" % revs[0],
                        revs[0], hand_command(t["slug"], path)))
            review = _review_info(revs, sha)
        else:
            revs = move_revs(ctx, t) if root else []
            text, path, sha, tried = locate(root, t, revs)
            if text is None:
                eslug, e = (find_page(ctx.conn, ctx.project, t["slug"])
                            if args.all else (None, None))
                if e is not None and not e["removed"]:
                    # It has its page (saved before, or by hand), with
                    # nothing to update it from: not a warning.
                    why = ("its detail names no deliverable to update it "
                           "from" if path is None else
                           "its deliverable %s isn't in %s, so it was left "
                           "as it is" % (path, " or ".join(tried)
                                         or "the repository"))
                    results.append({
                        "task": t["slug"], "entry": eslug,
                        "action": "unchanged", "path": path, "commit": None,
                        "warn": False, "dry_run": bool(args.dry_run),
                        "text": "knowledge base: spike %s has its page %s "
                                "(%s)" % (t["slug"], eslug, why)})
                    continue
                results.append(missing(t, path, tried, args.dry_run,
                                       no_repository=root is None))
                continue
        results.append(save(ctx.conn, ctx.project, t, text, path, sha,
                            decision_text=decision_text, entry=args.entry,
                            writer=kb_cli._writer(args), author=args.author,
                            dry_run=args.dry_run, force=args.force,
                            replace=args.replace, review=review))
        r = results[-1]
        if r["action"] == "refused" and not args.all:
            # By hand, a refusal is an error (pm merge only warns).
            msg = r["text"][len("knowledge base: "):]
            if args.from_file:
                msg = msg.replace("`%s`" % r["suggest"], "`%s --from %s`" % (
                    r["suggest"], args.from_file))
            raise ValueError(msg)
    data = {"project": ctx.project, "dry_run": bool(args.dry_run),
            "results": results}
    if not results:
        return data, "no finished spike tasks (label spike, status done)"
    if any(r.get("warn") for r in results):
        ctx.exit_code = 1
    return data, "\n".join(("warning: " if r.get("warn") else "") +
                           r["text"] for r in results)


def register(sub):
    """``pm kb spike`` (called by :func:`pmtool.kb_cli.register`)."""
    from pmtool import cli
    s = cli.add_command(sub, "spike", cmd_spike,
                        "save a spike's write-up as its knowledge base page "
                        "(pm merge does it; in review the page is marked "
                        "not merged yet; this is by hand and the backfill)")
    s.add_argument("slug", nargs="?", metavar="SLUG",
                   help="the spike task")
    s.add_argument("--from", dest="from_file", metavar="FILE",
                   help="the write-up to save (default: the task's "
                        "'Deliverable:' file on the base branch, then on "
                        "its branch; for a spike in review, on its branch)")
    s.add_argument("--decision", metavar="TEXT",
                   help="the decision in one paragraph, when the doc has no "
                        "'Decision:' line (@PATH reads a file)")
    s.add_argument("--entry", metavar="SLUG",
                   help="the page's slug (default: the page holding this "
                        "task's write-up, else the task's slug; a page "
                        "linked to the task is never the default)")
    s.add_argument("--replace", action="store_true",
                   help="overwrite the page although it holds another "
                        "task's write-up or isn't a spike page (its old "
                        "text stays in its history)")
    s.add_argument("--all", action="store_true",
                   help="every finished spike task (label spike, done)")
    s.add_argument("--dry-run", action="store_true",
                   help="say what it would add or change; write nothing")
    s.add_argument("--force", action="store_true",
                   help="add the page again although you deleted it for "
                        "good")
    s.add_argument("--author", choices=kb.CLI_AUTHORS,
                   help="who is writing (default: you at a terminal, else "
                        "pm)")
    return s
