"""Flaky tests reported by a passing test run, shown and filed in triage.

The convention (any project's ``test_cmd`` can follow it): a test that
failed and then passed when retried, so the run still passed, is reported
on a line of the command's output (stdout or stderr) of its own::

    FLAKY: <test id> :: <one-line error>

The line starts at column 0 with ``FLAKY: ``; the test id runs to the
first `` :: ``; the error is the rest of the line (may be empty). Other
lines are ignored, so a human-readable banner can sit next to these
(``scripts/run_tests.py --retry-failed`` prints both).

After a merge whose tests passed (``pm merge``, a batch, ``--into
squad/NAME``, ``pm squad integrate``) these lines come back as ``flaky:
[{test, error}]`` in the JSON and a ``warning: flaky test ...`` line each
in the text (both left out when there are none), and each is filed in
triage (source ``pm``, labels ``flaky`` and ``test``, title ``Flaky
test: <id>``) unless an open triage item (new or snoozed) or an open task
(not done) already has that title; then its "Seen N times, last at
<time>" line is bumped instead (in the item's detail, or in a ``pm``
comment on the task; a task found first counts as the second sighting,
since it was filed from one). ``--no-triage`` skips the
filing. ``pm test`` shows them too but files nothing (it is read-only).

None of this can fail a merge: errors become a warning. Events:
``triage_add`` for a new item, ``triage_seen`` (``item``, ``title``,
``seen``, ``by``) for a bumped item, ``comment_add``/``comment_edit`` on a
task. Standard library only.
"""

import re
import sys

from pmtool import comments, db, triage

PREFIX = "FLAKY: "
SEP = " :: "
LABELS = ("flaky", "test")
TITLE_PREFIX = "Flaky test: "
MAX_REPORTS = 50
MAX_ERROR = 300
SEEN_RE = re.compile(r"^Seen (\d+) times?, last at .*$", re.M)


def parse(output):
    """``[{test, error}]`` from ``FLAKY: <id> :: <error>`` lines of
    ``output``, in order, one per test id (the first), at most 50."""
    out, seen = [], set()
    for line in (output or "").splitlines():
        if not line.startswith(PREFIX) or SEP not in line:
            continue
        test, _, error = line[len(PREFIX):].partition(SEP)
        test = " ".join(test.split())
        if not test or test in seen:
            continue
        seen.add(test)
        out.append({"test": test, "error": " ".join(error.split())[:MAX_ERROR]})
        if len(out) >= MAX_REPORTS:
            break
    return out


def merge_lists(*lists):
    """Concatenate ``[{test, error}]`` lists, first report of a test wins."""
    out, seen = [], set()
    for lst in lists:
        for f in lst or ():
            if f["test"] not in seen:
                seen.add(f["test"])
                out.append(f)
    return out


def text_lines(flaky):
    """One ``warning:`` line per flaky test; an agent reads the test's id
    and error (the branch's tests printed them) quoted."""
    from pmtool import ref_fence
    q = ref_fence.quote
    return ["warning: flaky test %s (failed, then passed on a retry)%s"
            % (q(f["test"], 200), ": " + q(f["error"], 200)
               if f["error"] else "")
            for f in flaky]


def title_for(test):
    return triage.clean_title(TITLE_PREFIX + test[:triage.MAX_TITLE
                                                  - len(TITLE_PREFIX)])


def _seen_line(n, ts, where):
    return "Seen %d time%s, last at %s (%s)." % (n, "" if n == 1 else "s",
                                                 ts, where)


def _bump(text, ts, where):
    """``(new text, count)``: ``text`` with its Seen line counted up (one
    appended, counting this as the second time, when it has none)."""
    m = SEEN_RE.search(text or "")
    if m is None:
        n = 2
        new = (text or "").rstrip() + "\n" + _seen_line(n, ts, where)
    else:
        n = int(m.group(1)) + 1
        new = text[:m.start()] + _seen_line(n, ts, where) + text[m.end():]
    return new.strip(), n


def _open_item(conn, project, title):
    for d in triage.list_items(conn, project, None):
        if d["status"] in triage.OPEN and d["title"] == title:
            return d
    return None


def _open_task(conn, project, title):
    return conn.execute(
        "SELECT slug FROM tasks WHERE project = ? AND title = ? AND "
        "status != 'done' ORDER BY created LIMIT 1",
        (project, title)).fetchone()


def _task_comment(conn, project, slug):
    for c in reversed(comments.list_comments(conn, project, slug)):
        if c["author"] == "pm" and c["body"].startswith(TITLE_PREFIX):
            return c
    return None


def file_one(conn, project, f, where, from_task=None):
    """File flaky report ``f`` (``{test, error}``) from merge ``where`` (a
    short phrase like ``pm merge x (pm/x into main, abc1234)``). Returns
    ``{test, action, item?, task?, seen}``; action ``created``,
    ``bumped`` (an open item) or ``commented`` (an open task)."""
    title = title_for(f["test"])
    ts = db.now()
    item = _open_item(conn, project, title)
    if item is not None:
        detail, n = _bump(item["detail"], ts, where)
        detail = detail[:triage.MAX_BODY]
        with conn:
            triage._set(conn, item["id"], detail=detail)
            db._log(conn, project, "triage_seen", None,
                    triage._data(item, "pm", seen=n))
        return {"test": f["test"], "action": "bumped", "item": item["id"],
                "seen": n}
    task = _open_task(conn, project, title)
    if task is not None:
        c = _task_comment(conn, project, task["slug"])
        if c is None:
            body = "%s%s\n%s" % (TITLE_PREFIX, f["test"],
                                 _seen_line(2, ts, where))
            n = 2
            comments.add_comment(conn, project, task["slug"], body,
                                 author="pm")
        else:
            body, n = _bump(c["body"], ts, where)
            comments.edit_comment(conn, project, c["id"], body)
        return {"test": f["test"], "action": "commented",
                "task": task["slug"], "seen": n}
    detail = ("Failed, then passed when retried, in the passing test run "
              "of %s.\nError: %s\n%s"
              % (where, f["error"] or "(none reported)",
                 _seen_line(1, ts, where)))
    if from_task and db.get_task(conn, project, from_task) is None:
        from_task = None
    new = triage.add_item(conn, project, title, detail, source="pm",
                          from_task=from_task, labels=LABELS)
    return {"test": f["test"], "action": "created", "item": new["id"],
            "seen": 1}


def report(ctx, args, data, lines, output, where, from_task=None):
    """After a passing merge: put ``flaky`` (parsed from ``output``, or a
    ready list; only when there are any) in ``data``, append warning lines to ``lines`` and file
    each in triage unless ``--no-triage``. Never raises."""
    try:
        flaky = output if isinstance(output, list) else parse(output)
    except Exception:  # noqa: BLE001 - never fail a merge
        flaky = []
    if not flaky:  # the output stays as it was
        return flaky
    data["flaky"] = flaky
    skip = getattr(args, "no_triage", False)
    filed = []
    for f, warn in zip(flaky, text_lines(flaky)):
        lines.append(warn)
        if skip:
            continue
        try:
            r = file_one(ctx.conn, ctx.project, f, where, from_task)
        except Exception as e:  # noqa: BLE001 - never fail a merge
            lines.append("warning: could not file flaky test %s in triage: "
                         "%s" % (f["test"], e))
            print("pm: flaky triage: %r" % (e,), file=sys.stderr)
            continue
        filed.append(r)
        lines.append("  " + _filed_text(r))
    data["flaky_triage"] = None if skip else filed
    return flaky


def _filed_text(r):
    if r["action"] == "created":
        return "filed in triage as #%d" % r["item"]
    if r["action"] == "bumped":
        return "already in triage as #%d (seen %d times)" % (r["item"],
                                                             r["seen"])
    return ("already a task, %s (seen %d times; noted in a comment)"
            % (r["task"], r["seen"]))


def add_no_triage_arg(p):
    p.add_argument("--no-triage", action="store_true",
                   help="don't file flaky tests the test run reports "
                        "(FLAKY: lines) in triage; still shown")
