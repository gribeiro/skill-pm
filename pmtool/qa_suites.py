"""Which QA suites a sprint's QA runs: the suite table and the mapping.

A project's QA squad keeps a small table of its suites, ``suites.md``, in
one of the folders of its scope (the squad's ``scope``, ``pm project set
--qa-scope``; with the default scope pm looks in ``docs/qa/``, then
``tests/qa/``, then ``scripts/qa/``). It is a Markdown table::

    | Suite | Run with | Covers |
    |---|---|---|
    | cli-core | `python3 -m unittest tests.qa.test_cli` | pmtool/cli.py, label:cli |

``Suite`` is a name, ``Run with`` (optional) the command, ``Covers`` what
the suite tests, comma separated: path globs (``*`` also crosses ``/``; a
plain folder covers what is under it) or ``label:NAME`` (a delivered task
with that label). The QA squad owns and maintains the file; pm only reads
it.

:func:`targeted` maps each delivered task's changed paths to suites. pm
does not record the files of a merge, so the paths come from git: each
recorded merge of the task, ``head_before..merge_sha`` (else the merge
commit against its first parent). A suite that covers nothing the sprint
changed is listed as not run, never run by default; with no table the
sprint's QA writes new tests for its deliveries only. Standard library
only.
"""

import os

from pmtool import db, gitops, squads

NAME = "suites.md"
_MAX_PATHS = 400        # changed paths kept per task
_MAX_COVERS = 3         # "because" examples shown per suite


# ---------------------------------------------------------------- table

def _folder(glob):
    """The fixed folder at the start of a scope glob (``docs/qa/**`` ->
    ``docs/qa``), or "" when the glob starts with a wildcard."""
    head = []
    for part in glob.split("/"):
        if any(c in part for c in "*?["):
            break
        head.append(part)
    if head and head == glob.split("/"):
        head = head[:-1] if "." in head[-1] else head
    return "/".join(head)


def candidates(scope):
    """Repo-relative places pm looks for the table, in order: ``suites.md``
    in each folder of ``scope``, a ``docs`` folder first."""
    folders = []
    for g in scope or ():
        f = _folder(g)
        if f and f not in folders:
            folders.append(f)
    folders.sort(key=lambda f: 0 if f.split("/")[0] == "docs" else 1)
    return ["%s/%s" % (f, NAME) for f in folders]


def _cells(line):
    s = line.strip()
    if not s.startswith("|"):
        return None
    s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _plain(text):
    return text.strip().strip("`").strip()


def parse(text):
    """``[{suite, run, covers: [str]}]`` from the table in ``text`` (the
    first table whose header has a Suite and a Covers column). ValueError
    when there is no such table."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        head = _cells(line)
        if not head:
            continue
        low = [h.lower() for h in head]
        col = {}
        for n, h in enumerate(low):
            if "suite" in h and "suite" not in col:
                col["suite"] = n
            elif "cover" in h and "covers" not in col:
                col["covers"] = n
            elif ("run" in h or "command" in h) and "run" not in col:
                col["run"] = n
        if "suite" not in col or "covers" not in col:
            continue
        rows = []
        for row in lines[i + 2:]:
            cells = _cells(row)
            if cells is None:
                break
            if all(set(c) <= set("-: ") for c in cells):
                continue

            def cell(k):
                n = col.get(k)
                return cells[n] if n is not None and n < len(cells) else ""
            name = _plain(cell("suite"))
            if not name:
                continue
            covers = [_plain(c) for c in cell("covers").split(",")]
            rows.append({"suite": name, "run": _plain(cell("run")) or None,
                         "covers": [c for c in covers if c]})
        return rows
    raise ValueError("no table with a Suite and a Covers column")


def load(repo, scope):
    """``{path, rows, error, looked}``: the table found in ``repo`` (None
    when there is none or no repo), ``looked`` the places pm looked."""
    looked = candidates(scope)
    out = {"path": None, "rows": None, "error": None, "looked": looked}
    if not repo:
        return out
    for rel in looked:
        full = os.path.join(repo, rel)
        if not os.path.isfile(full):
            continue
        out["path"] = rel
        try:
            with open(full, encoding="utf-8", errors="replace") as f:
                out["rows"] = parse(f.read())
        except (OSError, ValueError) as e:
            out["error"] = str(e)
        return out
    return out


# ---------------------------------------------------------------- paths

def merges(conn, project, task):
    """The task's recorded merges, oldest first: ``[(merge_sha,
    head_before)]`` from its ``merge`` events."""
    out = []
    for row in conn.execute(
            "SELECT data FROM events WHERE project = ? AND task_id = ? AND"
            " kind = 'merge' ORDER BY id", (project, task["id"])):
        d = db._event_data(row["data"]) or {}
        if d.get("merge_sha"):
            out.append((d["merge_sha"], d.get("head_before")))
    return out


def _diff(repo, a, b):
    out = gitops.run_git(repo, "diff", "--name-only", "--no-renames",
                         a, b, timeout=30)
    return [p for p in out.splitlines() if p]


def changed_paths(repo, merge_list, fallback_sha=None):
    """Paths the merges changed (git: ``head_before..sha``, else
    ``sha^1..sha``), or None when git can't tell (no repo, no sha, a sha
    git doesn't know)."""
    if not repo:
        return None
    pairs = list(merge_list) or ([(fallback_sha, None)] if fallback_sha
                                 else [])
    if not pairs:
        return None
    paths = []
    try:
        for sha, before in pairs:
            got = None
            if before:
                try:
                    got = _diff(repo, before, sha)
                except gitops.GitError:
                    got = None
            if got is None:
                got = _diff(repo, sha + "^1", sha)
            for p in got:
                if p not in paths:
                    paths.append(p)
    except gitops.GitError:
        return None
    return paths[:_MAX_PATHS]


# ---------------------------------------------------------------- mapping

def _covers(token, path, labels):
    if token.lower().startswith("label:"):
        return path is None and token[6:].strip() in labels
    return path is not None and squads._match_len(token, path) >= 0


def targeted(rows, delivered):
    """Map ``delivered`` (``[{slug, paths (list or None), labels}]``) onto
    the table's ``rows``. Returns ``{run: [{suite, run, because}], not_run:
    [{suite, why}], uncovered: [(slug, path)], unknown: [slug]}``:
    ``because`` lists ``(slug, path or "label:X")`` examples."""
    run, not_run = [], []
    covered = set()
    for r in rows:
        because = []
        for d in delivered:
            labels = d.get("labels") or []
            for tok in r["covers"]:
                if _covers(tok, None, labels):
                    because.append((d["slug"], tok))
            for p in d.get("paths") or ():
                if any(_covers(tok, p, labels) for tok in r["covers"]):
                    because.append((d["slug"], p))
                    covered.add((d["slug"], p))
        if because:
            run.append({"suite": r["suite"], "run": r["run"],
                        "because": because})
        else:
            not_run.append({"suite": r["suite"], "why": (
                "covers nothing this sprint changed" if r["covers"]
                else "its Covers cell is empty")})
    uncovered = [(d["slug"], p) for d in delivered
                 for p in d.get("paths") or () if (d["slug"], p) not in covered]
    unknown = [d["slug"] for d in delivered if d.get("paths") is None]
    return {"run": run, "not_run": not_run, "uncovered": uncovered,
            "unknown": unknown}


def _short(items, n):
    shown = ", ".join(items[:n])
    return shown + (" and %d more" % (len(items) - n) if len(items) > n
                    else "")


def brief_lines(table, plan, workers, full=False):
    """The brief's lines on suites: what to run, what not and why."""
    looked = ", ".join(table["looked"]) or "the squad's scope folders"
    if table["rows"] is None:
        why = ("%s can't be read (%s)" % (table["path"], table["error"])
               if table["path"] else "no suite table (pm looked for %s)"
               % looked)
        if full:
            return ["Suites: %s. Run every QA test and script in the "
                    "squad's scope, in parallel up to %d at a time, not one "
                    "at a time." % (why, workers)]
        return ["Suites: %s. Write and run new tests for this sprint's "
                "deliveries only; do not re-run every earlier QA test. In "
                "the report, list the earlier suites under \"Not run, and "
                "why\". Add the table (columns Suite, Run with, Covers) so "
                "the next sprint's QA runs only what a change touches."
                % why]
    src = "from %s" % table["path"]
    if full:
        lines = ["Suites to run (%d, all of %s), in parallel up to %d at a "
                 "time, not one at a time:" % (len(table["rows"]),
                                               table["path"], workers)]
        lines += ["- %s%s" % (r["suite"], ": `%s`" % r["run"]
                              if r["run"] else "") for r in table["rows"]]
        return lines
    lines = ["Suites to run (%d, %s; each task's changed paths come from "
             "git, its merges' diffs, since pm doesn't record a merge's "
             "files), in parallel up to %d at a time, not one at a time:"
             % (len(plan["run"]), src, workers)]
    for s in plan["run"]:
        ex = ["%s %s" % b for b in s["because"]]
        lines.append("- %s%s (covers %s)" % (
            s["suite"], ": `%s`" % s["run"] if s["run"] else "",
            _short(ex, _MAX_COVERS)))
    if not plan["run"]:
        lines.append("- none: no suite covers what this sprint changed")
    lines.append("Not run (%d): don't run these; list each in the report "
                 "under \"Not run, and why\":" % len(plan["not_run"]))
    lines += ["- %s: %s" % (s["suite"], s["why"]) for s in plan["not_run"]]
    if plan["uncovered"]:
        lines.append("Changed paths no suite covers (new tests cover them; "
                     "add them to the table): %s" % _short(
                         ["%s %s" % u for u in plan["uncovered"]], 12))
    if plan["unknown"]:
        lines.append("Changed paths unknown (no merge git knows) for: %s; "
                     "test those through their done definitions only."
                     % ", ".join(plan["unknown"]))
    return lines


def for_brief(conn, project, repo, scope, delivered, workers, full=False):
    """The suite lines of a QA brief and the plan behind them.
    ``delivered``: the brief's delivered dicts (``slug``, ``merge_sha``)."""
    table = load(repo, scope)
    plan = None
    if table["rows"] is not None and not full:
        items = []
        for d in delivered:
            t = db.get_task(conn, project, d["slug"]) or {}
            paths = changed_paths(repo, merges(conn, project, t) if t
                                  else [], d.get("merge_sha"))
            items.append({"slug": d["slug"], "paths": paths,
                          "labels": t.get("labels") or []})
        plan = targeted(table["rows"], items)
    return brief_lines(table, plan, workers, full), {
        "table": table["path"], "looked": table["looked"],
        "run": [s["suite"] for s in plan["run"]] if plan else (
            [r["suite"] for r in table["rows"]] if full and table["rows"]
            else []),
        "not_run": [s["suite"] for s in plan["not_run"]] if plan else []}
