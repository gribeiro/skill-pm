"""The Insights check (design note docs/design/insights-2.md, 5.2; the rules
in docs/insights-check.md): before an analyst's insight is stored, every
figure and every quotation in it must rest on a receipt pm resolves itself.

:func:`check` is what :func:`pmtool.insights_store.verify` calls for ``pm
insights add``. It returns the problems, each in words the analyst can act
on ("the figure 113 in facts has no receipt: cite it as {{113|id}}"), or
``[]``. It reads only: the findings engine (uncapped, all sprints), ``pm
stats``, the knowledge base, the task store, and files of the git
repository at the run's commit (never the working tree). No network, no
model, no eval. What it cannot judge (the analyst's reasoning in "Why.",
whether a derive's method is the right one) is listed in the doc.
"""

import os
import re
import subprocess
from datetime import datetime

from pmtool import db, gitops
from pmtool import insights_check_text as tx
from pmtool.insights_check_text import show

WINDOW = 3                      # a quote is within 3 lines of its line
MAX_FILE = 2 * 1024 * 1024      # bytes read per file
MAX_TOTAL = 16 * 1024 * 1024    # bytes read per check
MAX_LIST = 20                   # findings, attempts or tasks per receipt
SCALES = (10.0, 100.0, 1000.0)  # constants a derive may scale by
PROSE = ("facts", "why", "change")
CITE = re.compile(r"\{\{([^{}|]+)\|([^{}|]+)\}\}")
MEASURES = ("done", "total", "avg_cycle_seconds", "rework_rate",
            "success_rate", "runs", "finished_runs", "ok_runs", "reworked",
            "duplicates")
RATES = ("rework_rate", "success_rate")
COMMON = {"id", "type", "kind", "title", "where", "quote", "derive", "uses",
          "chart"}
FIELDS = {"finding": {"finding", "findings"},
          "stat": {"measure", "sprint", "value", "values"},
          "kb": {"entry", "attempt", "attempts"},
          "qa": {"path", "line", "end"}, "doc": {"path", "line", "end"},
          "code": {"path", "line", "end"},
          "task": {"task", "tasks", "status", "label"}}
_WRITTEN = re.compile(r"^(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(\s?%)?$")
_SPRINTS = re.compile(r"\bSprints?\s+(\d+(?:\s*(?:,|and|to|–|-)\s*\d+)*)")


def check(conn, project, run, insight, repo=None):
    """The reasons ``insight`` (as :func:`pmtool.insights_store.clean_insight`
    returns it) may not be stored, ``[]`` when every figure and quote in
    it is supported. ``run``: the run dict (its ``commit`` is where files
    are read; without one, the last commit before the run ``started``).
    ``repo``: a path in the git repository (default: the current
    directory)."""
    return Checker(conn, project, run or {}, insight, repo).run()


# ---------------------------------------------------------------- sources

class Repo(object):
    """Files of the git repository at one commit, read with ``git ls-tree``
    and ``git cat-file`` (two processes for all of a check's files)."""

    def __init__(self, path, run):
        self.problem, self.commit, self.total = None, None, 0
        self.root = gitops.repo_root(path or os.getcwd())
        if not self.root:
            self.problem = ("there is no git repository at %s to read files "
                            "from" % show(path or os.getcwd(), 80))
            return
        want = run.get("commit")
        try:
            if want:
                self.commit = self._git("rev-parse", "--verify", "--quiet",
                                        "%s^{commit}" % want).strip()
                if not self.commit:
                    self.problem = ("the run's commit %s is not in the "
                                    "repository at %s" % (show(want, 44),
                                                          self.root))
                    return
            elif run.get("started"):
                self.commit = self._git("rev-list", "-1", "--before=%s" %
                                        run["started"], "HEAD").strip()
                if not self.commit:
                    self.problem = ("the repository at %s has no commit from"
                                    " before the run started (%s)" % (
                                        self.root, run["started"]))
            else:
                self.commit = self._git("rev-parse", "HEAD").strip()
        except (OSError, subprocess.SubprocessError, ValueError) as e:
            self.problem = "git could not be read: %s" % show(str(e), 100)

    def _git(self, *args, **kw):
        env = dict(os.environ, GIT_LITERAL_PATHSPECS="1",
                   GIT_CONFIG_NOSYSTEM="1", LC_ALL="C")
        p = subprocess.run(["git", "-C", self.root, "-c",
                            "core.quotepath=off"] + list(args),
                           input=kw.get("input"), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, env=env, timeout=20)
        if p.returncode not in (0, 1) and not kw.get("ok_fail"):
            raise ValueError(p.stderr.decode("utf-8", "replace")[:200])
        return p.stdout if kw.get("raw") else p.stdout.decode(
            "utf-8", "replace")

    def read(self, paths):
        """``{path: (text, problem)}`` for clean repository paths."""
        out = {}
        if not paths:
            return out
        raw = self._git("ls-tree", "-l", "-z", "--full-tree", self.commit,
                        "--", *paths, raw=True)
        entries = {}
        for rec in raw.split(b"\0"):
            if not rec:
                continue
            meta, _, name = rec.partition(b"\t")
            mode, typ, sha, size = meta.split(None, 3)
            entries[name.decode("utf-8", "replace")] = (
                mode.decode(), typ.decode(), sha.decode(), size.strip())
        short = self.commit[:7]
        blobs = []
        for p in paths:
            e = entries.get(p)
            if e is None:
                out[p] = (None, "%s is not in the repository at commit %s "
                          "(a file written during the run, or never "
                          "committed, is no receipt)" % (p, short))
            elif e[0] == "120000":
                out[p] = (None, "%s is a symbolic link; cite the file it "
                          "points to" % p)
            elif e[1] == "tree":
                out[p] = (None, "%s is a folder; a receipt names a file and"
                          " a line" % p)
            elif e[1] != "blob":
                out[p] = (None, "%s is not a file (a submodule?)" % p)
            elif int(e[3]) > MAX_FILE:
                out[p] = (None, "%s is %s bytes, over the %d MB the check "
                          "reads; cite a smaller file" % (
                              p, e[3].decode(), MAX_FILE // 2 ** 20))
            elif self.total + int(e[3]) > MAX_TOTAL:
                out[p] = (None, "the receipts' files are over %d MB in all"
                          % (MAX_TOTAL // 2 ** 20))
            else:
                self.total += int(e[3])
                blobs.append((p, e[2]))
        if blobs:
            data = self._git("cat-file", "--batch", raw=True, input="".join(
                sha + "\n" for _, sha in blobs).encode())
            pos = 0
            for p, sha in blobs:
                nl = data.index(b"\n", pos)
                head = data[pos:nl].split()
                size = int(head[2])
                body = data[nl + 1:nl + 1 + size]
                pos = nl + 1 + size + 1
                try:
                    out[p] = (body.decode("utf-8"), None)
                except UnicodeDecodeError:
                    out[p] = (None, "%s is not UTF-8 text" % p)
        return out


def clean_path(p):
    """A repository path the check will read, or a problem."""
    if not isinstance(p, str) or not p or len(p) > 300:
        return None, "path must be a repository path of 1 to 300 characters"
    if re.search(r"[\x00-\x1f\x7f\\]", p):
        return None, "path %s has a control character or a backslash" % (
            show(p, 60))
    if p.startswith(("/", "~")) or re.match(r"^[A-Za-z]:", p):
        return None, ("path %s is absolute; receipts name a path inside the "
                      "repository, such as docs/qa/sprint-13.md" % show(p, 60))
    parts = p.split("/")
    if p.endswith("/"):
        return None, "path %s is a folder; a receipt names a file" % show(p, 60)
    if any(x in ("", ".", "..") for x in parts):
        return None, ("path %s steps outside the repository or is not "
                      "plain (no '..', '.' or '//')" % show(p, 60))
    if parts[0] == ".git" or ".git" in parts or p.startswith("-"):
        return None, "path %s is not a file of the project" % show(p, 60)
    return p, None


class Sources(object):
    """What the receipts resolve against, each read once and only if a
    receipt needs it."""

    def __init__(self, conn, project, run, repo):
        self.conn, self.project, self.run, self.repo_path = (
            conn, project, run, repo)
        self._findings = self._stats = self._repo = None

    def findings(self):
        if self._findings is None:
            from pmtool import findings
            data = findings.findings(self.conn, self.project, window="all",
                                     cap=None)
            self._findings = {f["id"]: f for f in data["findings"]}
        return self._findings

    def stats(self):
        if self._stats is None:
            from pmtool import stats
            data = stats.stats(self.conn, self.project, "*")
            groups = {g["name"]: g for g in data["sprints"] if g["name"]}
            groups["all"] = data["totals"]
            self._stats = groups
        return self._stats

    def repo(self):
        if self._repo is None:
            self._repo = Repo(self.repo_path, self.run)
        return self._repo


# ---------------------------------------------------------------- receipts

class Resolved(object):
    """A receipt after the check: ``ok``, its ``numbers`` (what a cited
    figure may equal), ``texts`` (where a prose quotation may come from),
    ``series`` (for @id in a derive), ``shares`` (percentages, for "most",
    "half" ...), ``values`` (a stat receipt's sprint -> value)."""

    def __init__(self, r):
        self.r, self.id, self.type = r, r["id"], r["type"]
        self.ok, self.numbers, self.texts, self.series = True, [], [], []
        self.shares, self.values, self.findings = [], {}, []
        self.title_ok = []      # figures of the source's own title


def _parse_written(v):
    """A stat value as written: ``(number, decimals, percent)``."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v), tx.decimals_of(v), False
    if isinstance(v, str):
        m = _WRITTEN.match(v.strip())
        if m:
            return (float(m.group(1).replace(",", "") + (
                "." + m.group(2) if m.group(2) else "")),
                len(m.group(2) or ""), bool(m.group(3)))
    return None


def _ts(s):
    try:
        return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")
    except (TypeError, ValueError):
        return None


class Checker(object):
    def __init__(self, conn, project, run, insight, repo):
        self.conn, self.project, self.run_ = conn, project, run
        self.ins = insight
        self.src = Sources(conn, project, run, repo)
        self.problems = []
        self.res = {}
        self.used_derives = set()
        self.verified = []        # (value) of span figures that passed
        self.verified_shares = []

    def say(self, msg):
        if msg not in self.problems:
            self.problems.append(msg)

    def bad(self, res, msg):
        res.ok = False
        self.say("receipt %s: %s" % (res.id, msg))

    # ------------------------------------------------------------ run
    def run(self):
        receipts = self.ins.get("receipts") or []
        for r in receipts:
            self.res[r["id"]] = Resolved(r)
        self._fields()
        self._files()
        for res in self.res.values():
            if res.ok:
                getattr(self, "_r_" + res.type)(res)
        for res in self.res.values():
            if res.ok:
                self._title(res)
        for res in self.res.values():
            if res.ok and res.type in ("finding", "stat"):
                self._display_quote(res)
        self._prose()
        self._headline()
        self._trend()
        self._unused()
        return self.problems

    def _fields(self):
        for res in self.res.values():
            extra = set(res.r) - COMMON - FIELDS[res.type]
            if extra:
                self.bad(res, "field(s) %s are not read by the check for a "
                         "%s receipt (it reads %s)" % (
                             ", ".join(sorted(extra)), res.type, ", ".join(
                                 sorted(FIELDS[res.type]))))
            for k in ("uses",):
                u = res.r.get(k)
                if u is not None and (not isinstance(u, list) or any(
                        x not in self.res for x in u)):
                    self.bad(res, "uses must list receipt ids of this "
                             "insight")
            d = res.r.get("derive")
            if d is not None and not isinstance(d, dict):
                self.bad(res, 'derive is {"figure as written": "expression"}')

    # ------------------------------------------------------------ files
    def _files(self):
        want = {}
        for res in self.res.values():
            if res.type not in ("qa", "doc", "code") or not res.ok:
                continue
            p, why = clean_path(res.r.get("path"))
            if why:
                self.bad(res, why)
                continue
            if res.type == "qa" and not p.startswith("docs/qa/"):
                self.bad(res, "a QA report receipt names a file under "
                         "docs/qa/, not %s (use type doc)" % p)
                continue
            want.setdefault(p, []).append(res)
        if not want:
            return
        repo = self.src.repo()
        if repo.problem:
            for rs in want.values():
                for res in rs:
                    self.bad(res, repo.problem)
            return
        try:
            files = repo.read(sorted(want))
        except (OSError, subprocess.SubprocessError, ValueError) as e:
            files = {p: (None, "git could not read it: %s" % show(str(e)))
                     for p in want}
        for p, rs in want.items():
            text, why = files.get(p, (None, "not read"))
            for res in rs:
                if why:
                    self.bad(res, why)
                else:
                    res.file = text

    def _r_qa(self, res):
        self._r_doc(res)

    def _r_code(self, res):
        self._r_doc(res)

    def _r_doc(self, res):
        r, path = res.r, res.r["path"]
        lines = res.file.split("\n")
        line, end, quote = r.get("line"), r.get("end"), r.get("quote") or ""
        if line is None:
            if quote:
                self.bad(res, "a quote needs the line it is at (line)")
            elif end is not None:
                self.bad(res, "end needs line")
            self._where(res, path, None, None)
            return
        if not 1 <= line <= len(lines):
            return self.bad(res, "%s has %d lines, so line %d is not in it"
                            % (path, len(lines), line))
        if end is not None and (not isinstance(end, int) or isinstance(
                end, bool) or not line <= end <= min(len(lines), line + 200)):
            return self.bad(res, "end must be a line from %d to %d"
                            % (line, min(len(lines), line + 200)))
        self._where(res, path, line, end)
        if not quote:
            return
        lo = max(1, line - WINDOW) if end is None else line
        hi = min(len(lines), line + WINDOW) if end is None else end
        src, starts = self._joined(lines, lo, hi if end is not None else
                                   min(len(lines), hi + 30))
        at, why = tx.find_quote(src, quote)
        limit = starts[hi - lo + 1] if hi - lo + 1 < len(starts) else len(src)
        if at and at[0] < limit and (end is None or at[1] <= len(src)):
            res.numbers = tx.values_in(quote)
            res.series = list(res.numbers)
            res.texts = tx.fragments(quote)
            return
        if why and why != "missing":
            return self.bad(res, "%s at %s:%d: %s" % (show(quote, 60), path,
                                                      line, why))
        whole, wstarts = self._joined(lines, 1, len(lines))
        at2, _ = tx.find_quote(whole, quote)
        if at2:
            n = max(i for i, s in enumerate(wstarts) if s <= at2[0]) + 1
            return self.bad(res, "the quote is in %s at line %d, not %s line "
                            "%d" % (path, n, "within %d lines of" % WINDOW
                                    if end is None else "in lines %d to %d, "
                                    "from" % (line, end), line))
        self.bad(res, "the quote %s is not in %s near line %d: nearest text "
                 "is %s" % (show(quote, 80), path, line,
                            tx.nearest(src[:limit + 200], quote)))

    def _joined(self, lines, lo, hi):
        starts, parts, pos = [], [], 0
        for ln in lines[lo - 1:hi]:
            n = tx.norm(ln)
            starts.append(pos)
            parts.append(n)
            pos += len(n) + 1
        return " ".join(parts), starts

    def _where(self, res, path, line, end):
        w = (res.r.get("where") or "").strip()
        if not w:
            return
        ok = {path}
        if line is not None:
            ok.add("%s:%d" % (path, line))
            if end is not None:
                ok.add("%s:%d-%d" % (path, line, end))
        if w not in ok:
            self.bad(res, "where says %s, but the check read %s; write where"
                     " as %s" % (show(w, 60), sorted(ok)[-1],
                                 sorted(ok)[-1]))

    # ------------------------------------------------------------ kb
    def _r_kb(self, res):
        from pmtool import kb
        r = res.r
        slug = r.get("entry")
        if not isinstance(slug, str) or not slug:
            return self.bad(res, "a knowledge base receipt names its entry "
                            "(entry: the slug)")
        try:
            e = kb.get_entry(self.conn, self.project, slug)
        except (KeyError, ValueError):
            return self.bad(res, "there is no knowledge base entry %s" %
                            show(slug, 60))
        if e.get("removed"):
            return self.bad(res, "the knowledge base entry %s was removed" %
                            slug)
        want = r.get("attempts")
        if r.get("attempt") is not None:
            want = [r["attempt"]] + list(want or [])
        by = {a["seq"]: a for a in e["attempts"]}
        if want is not None:
            if not isinstance(want, list) or not want or len(want) > \
                    MAX_LIST or any(isinstance(x, bool) or not isinstance(
                        x, int) for x in want):
                return self.bad(res, "attempts is a list of attempt numbers")
            missing = [x for x in want if x not in by]
            if missing:
                return self.bad(res, "%s has %d attempts, so not attempt %s"
                                % (slug, len(e["attempts"]), missing[0]))
            pool = []
            for x in want:
                a = by[x]
                pool += [a["change"], a["rationale"], a["predicted"]] + [
                    o["observed"] for o in a["outcomes"]]
        else:
            pool = [e["title"], e["summary"], e.get("body") or ""]
        pool = [tx.norm(p) for p in pool if p]
        res.title_ok = tx.values_in(e["title"])
        where = (r.get("where") or "").strip()
        if where and not where.startswith(slug):
            self.bad(res, "where says %s; for a knowledge base receipt it "
                     "starts with the entry's slug, %s" % (show(where, 60),
                                                          slug))
        quote = r.get("quote") or ""
        if quote:
            parts = [p for p in re.split(r"\s+/\s+", tx.norm(quote)) if p]
            for part in parts:
                found = None
                for text in pool:
                    at, why = tx.find_quote(text, part)
                    if at:
                        found = True
                        break
                    if why != "missing":
                        found = why
                if found is not True:
                    where_s = ("attempt %s" % ", ".join(map(str, want))
                               if want else "its title, summary or page")
                    best = max(pool, key=lambda t: _overlap(t, part)) \
                        if pool else ""
                    return self.bad(res, "%s is not verbatim in %s, %s%s" % (
                        show(part, 80), slug, where_s,
                        (": " + found) if isinstance(found, str) else
                        ": nearest text is %s" % tx.nearest(best, part)))
            res.texts = [f for p in parts for f in tx.fragments(p)]
        counts = {}
        for a in e["attempts"]:
            s = a["outcome"]["status"] if a.get("outcome") else "pending"
            counts[s] = counts.get(s, 0) + 1
            if a.get("awaiting"):
                counts["claimed"] = counts.get("claimed", 0) + 1
        res.numbers = tx.values_in(quote) + [float(len(e["attempts"]))] + [
            float(v) for v in counts.values()] + (
                [float(len(want))] if want else [])
        res.series = tx.values_in(quote)

    # ------------------------------------------------------------ finding
    def _r_finding(self, res):
        r = res.r
        ids = list(r.get("findings") or [])
        if r.get("finding"):
            ids = [r["finding"]] + [x for x in ids if x != r["finding"]]
        if not ids or len(ids) > MAX_LIST or not all(
                isinstance(x, str) for x in ids):
            return self.bad(res, "a finding receipt names its finding id "
                            "(finding, or findings: a list), as pm insights "
                            "--all --json gives them")
        have = self.src.findings()
        for fid in ids:
            f = have.get(fid)
            if f is None:
                return self.bad(res, "there is no finding %s in pm insights "
                                "--all now (a finding that stopped holding "
                                "is no receipt)" % show(fid, 80))
            res.findings.append(f)
        nums = [float(len(ids))]
        for f in res.findings:
            ev = f.get("evidence") or {}
            nums += [float(v) for v in (ev.get("counts") or {}).values()
                     if isinstance(v, (int, float)) and not
                     isinstance(v, bool)]
            nums += tx.values_in(f.get("sentence") or "")
            items = (ev.get("trail") or {}).get("items") or []
            nums.append(float(len(items)))
            # Attempt numbers are places, not counts: the receipt's own
            # quote and title may name them, a derive may not use them.
            res.title_ok += [float(i["seq"]) for i in items if isinstance(
                i, dict) and isinstance(i.get("seq"), int)]
            res.texts.append(tx.norm(f.get("sentence") or ""))
        res.numbers = nums
        res.series = [1.0] * len(ids)

    def trail(self, rid, words):
        res = self.res.get(rid)
        if res is None or res.type != "finding" or not res.ok:
            raise tx.DeriveError("trail() takes a finding receipt that "
                                 "resolved, not @%s" % rid)
        bases = [w for w in words if w in ("claimed", "observed")]
        outs = [w for w in words if w not in ("same_minute", "later")
                and w not in bases]
        timing = [w for w in words if w in ("same_minute", "later")]
        n = 0
        for f in res.findings:
            tr = (f.get("evidence") or {}).get("trail") or {}
            for it in tr.get("items") or []:
                if not isinstance(it, dict):
                    continue
                if outs and it.get("outcome") not in outs:
                    continue
                if bases and it.get("basis") not in bases:
                    continue
                if len(set(timing)) == 1:
                    a, b = _ts(it.get("at")), _ts(it.get("outcome_at"))
                    if a is None or b is None:
                        continue
                    same = abs((b - a).total_seconds()) < 60
                    if same != (timing[0] == "same_minute"):
                        continue
                n += 1
        return n

    def latest(self, rid, outcome):
        res = self.res.get(rid)
        if res is None or res.type != "finding" or not res.ok:
            raise tx.DeriveError("latest() takes a finding receipt that "
                                 "resolved, not @%s" % rid)
        return sum(1 for f in res.findings if ((f.get("evidence") or {}).get(
            "counts") or {}).get("latest") == outcome)

    # ------------------------------------------------------------ stat
    def _r_stat(self, res):
        r = res.r
        m = r.get("measure")
        if m not in MEASURES:
            return self.bad(res, "measure must be one of pm stats' fields: %s"
                            % ", ".join(MEASURES))
        vals = r.get("values")
        if r.get("sprint") is not None:
            if "value" not in r:
                return self.bad(res, "a stat receipt with sprint gives its "
                                "value")
            vals = dict([(r["sprint"], r["value"])] + list(
                (vals or {}).items()))
        if not isinstance(vals, dict) or not vals or len(vals) > 40:
            return self.bad(res, 'a stat receipt gives the values it cites: '
                            '{"values": {"Sprint 9": "3.2%%", ...}} (or '
                            'sprint and value); "all" is every sprint')
        groups = self.src.stats()
        for name, written in vals.items():
            g = groups.get(name)
            if g is None:
                return self.bad(res, "pm stats has no sprint %s" % show(
                    name, 40))
            w = _parse_written(written)
            if w is None:
                return self.bad(res, "the value for %s, %s, is not a number "
                                "as written (3.2%%, 62, 0.86)" % (
                                    name, show(str(written), 20)))
            num, dec, pct = w
            comp = g.get(m)
            if comp is None:
                return self.bad(res, "pm stats has no %s for %s (nothing to "
                                "count)" % (m, name))
            if pct and m not in RATES:
                return self.bad(res, "%s is a count, not a share: write %s "
                                "without %%" % (m, name))
            c = comp * 100.0 if pct else float(comp)
            f = tx.Fig(str(written), num, 0, 0, decimals=dec, percent=pct)
            if not tx.matches(f, c):
                return self.bad(res, "pm stats gives %s %s for %s, not %s "
                                "(rounded as written, %s)" % (
                                    m, _fmt(c, dec + 2) + ("%" if pct else ""),
                                    name, written, "±%s" % _fmt(
                                        0.5 * 10 ** -dec, dec + 1)))
            res.values[name] = num
            res.numbers.append(num)
            res.series.append(num)
            if m in RATES:
                res.shares.append(num if pct else num * 100.0)

    # ------------------------------------------------------------ task
    def _r_task(self, res):
        r = res.r
        slugs = list(r.get("tasks") or [])
        if r.get("task"):
            slugs = [r["task"]] + [s for s in slugs if s != r["task"]]
        if not slugs or len(slugs) > 30 or not all(isinstance(s, str)
                                                    for s in slugs):
            return self.bad(res, "a task receipt names its task (task, or "
                            "tasks: a list of slugs)")
        titles = []
        for s in slugs:
            t = db.get_task(self.conn, self.project, s)
            if t is None:
                return self.bad(res, "there is no task %s" % show(s, 60))
            if r.get("status") and t["status"] != r["status"]:
                return self.bad(res, "task %s is %s, not %s" % (
                    s, t["status"], r["status"]))
            if r.get("label") and r["label"] not in (t.get("labels") or []):
                return self.bad(res, "task %s is not labelled %s" % (
                    s, r["label"]))
            titles.append(tx.norm(t["title"]))
            res.title_ok += tx.values_in(t["title"])
        quote = r.get("quote") or ""
        if quote and not any(tx.find_quote(t, quote)[0] for t in titles):
            return self.bad(res, "the quote %s is not the title of %s" % (
                show(quote, 60), ", ".join(slugs[:3])))
        res.texts = titles
        res.numbers = [float(len(slugs))]
        res.series = [1.0] * len(slugs)

    # ------------------------------------------------------------ derive
    def evaluate(self, res, expr, constants=()):
        """A derive (or chart) expression of receipt ``res``: its value.
        Each number written in it must be one of the numbers of ``res`` or
        of the receipts it ``uses``; ``constants`` may also be written (a
        power of ten the prose itself names: "per 10 tasks", %)."""
        uses = [res] + [self.res[u] for u in (res.r.get("uses") or [])
                        if u in self.res]
        if isinstance(expr, dict):
            uses += [self.res[u] for u in (expr.get("uses") or [])
                     if u in self.res]
            expr = expr.get("expr")
        pool = []
        for u in uses:
            if not u.ok:
                raise tx.DeriveError("it uses receipt %s, which did not "
                                     "resolve" % u.id)
            pool += u.numbers
        names = {u.id for u in uses}

        def literal(text):
            v = float(text)
            if any(abs(v - p) <= 1e-9 * max(1, abs(v)) for p in pool):
                return
            if v in constants:
                return
            raise tx.DeriveError("the number %s is in none of %s" % (
                text, ", ".join(sorted(names))))

        def series(rid):
            if rid not in self.res:
                raise tx.DeriveError("there is no receipt @%s" % rid)
            if rid not in names:
                raise tx.DeriveError("@%s is not in uses" % rid)
            return self.res[rid].series

        ev = tx.Evaluator(literal, series, self.trail, self.latest)
        if isinstance(expr, (int, float)) and not isinstance(expr, bool):
            literal(repr(float(expr)))
            return float(expr)
        v = ev.run(expr)
        if not tx.finite(float(v)):
            raise tx.DeriveError("it is not a finite number")
        return float(v)

    def derive_for(self, res, fig, constants):
        """``(value, key)`` when ``res`` has a derive for ``fig``, raising
        DeriveError when it can't be evaluated; ``(None, None)`` when it
        has none."""
        d = res.r.get("derive") or {}
        keys = {tx.norm(str(k)).lower(): k for k in d}
        for cand in _keys(fig):
            if cand in keys:
                k = keys[cand]
                self.used_derives.add((res.id, k))
                return self.evaluate(res, d[k], constants), k
        return None, None

    # ------------------------------------------------------------ display
    def _title(self, res):
        allowed = res.numbers + self._derived(res) + res.title_ok
        for f in tx.figures(res.r.get("title") or ""):
            if f.kind in ("number", "word") and not any(
                    tx.matches(f, v) for v in allowed):
                self.bad(res, "its title says %s, which is not one of its "
                         "figures" % show(f.text, 30))

    def _derived(self, res):
        out = []
        for k, e in (res.r.get("derive") or {}).items():
            try:
                out.append(self.evaluate(res, e, SCALES))
            except tx.DeriveError:
                pass
        return out

    def _display_quote(self, res):
        """A finding's or stat's quote is pm's words, not a source's: every
        figure in it must be one of the receipt's (or its derives')."""
        allowed = res.numbers + self._derived(res) + res.title_ok
        for f in tx.figures(res.r.get("quote") or ""):
            if f.kind in ("number", "word") and not any(
                    tx.matches(f, v) for v in allowed):
                self.bad(res, "its quote says %s, which %s does not give" % (
                    show(f.text, 30), "pm stats" if res.type == "stat" else
                    "the finding"))

    # ------------------------------------------------------------ prose
    def _plain(self, text):
        """``(plain text, [(start, end, receipt id)])``: the prose as the
        page shows it, and where each cited span sits in it."""
        out, spans, pos, at = [], [], 0, 0
        for m in CITE.finditer(text or ""):
            out.append(text[pos:m.start()])
            at += m.start() - pos
            shown = m.group(1)
            spans.append((at, at + len(shown), m.group(2).strip()))
            out.append(shown)
            at += len(shown)
            pos = m.end()
        out.append((text or "")[pos:])
        return "".join(out), spans

    def _prose(self):
        self.cited = set()
        for field in PROSE:
            plain, spans = self._plain(self.ins.get(field) or "")
            if "{{" in plain or "}}" in plain:
                self.say("%s has a {{ or }} that is not a citation "
                         "{{text|id}}" % field)
            for s, e, rid in spans:
                self.cited.add(rid)
            figs = tx.figures(plain)
            ok_spans = {}
            for f in figs:
                span = _span_of(f.start, f.end, spans)
                if span is None:
                    if f.kind == "share":
                        self.say("%s in %s claims a share and has no receipt:"
                                 " cite it with the receipt that counts it" %
                                 (show(f.text, 30), field))
                    elif f.kind == "multiplier":
                        self.say("%s in %s claims a ratio and has no receipt"
                                 % (show(f.text, 30), field))
                    else:
                        self.say("the figure %s in %s has no receipt: cite "
                                 "it as {{%s|id}}" % (show(f.text, 30), field,
                                                      f.text))
                    continue
                res = self.res.get(span[2])
                if res is None or not res.ok:
                    continue
                before = len(self.problems)
                self._figure(field, f, plain[span[0]:span[1]], res,
                             [g for g in figs if _span_of(
                                 g.start, g.end, spans) == span])
                if len(self.problems) == before and f.kind in ("number",
                                                                "word"):
                    ok_spans.setdefault(span, []).append(f.value)
            for span, vals in ok_spans.items():
                self._span_shares(plain[span[0]:span[1]], vals)
            for s, e, rid in spans:
                res = self.res.get(rid)
                if res is not None and res.ok and res.type == "stat":
                    self._none(field, plain[s:e], res)
            for q, s, e in tx.quotations(plain):
                span = next((sp for sp in spans if sp[0] <= s and
                             e <= sp[1]), None)
                if span is None:
                    self.say("the quotation %s in %s is not inside a cited "
                             "span: cite the receipt that holds it" % (
                                 show(q, 60), field))
                    continue
                res = self.res.get(span[2])
                if res is not None and res.ok:
                    self._quote(field, q, res)
            if field in ("facts", "why"):
                self._trend_words(field, plain)

    def _figure(self, field, f, span_text, res, span_figs):
        constants = self._constants(span_text, f)
        try:
            dv, key = self.derive_for(res, f, constants)
        except tx.DeriveError as e:
            return self.say("receipt %s: the derive for %s can't be used: %s"
                            % (res.id, show(f.text, 30), e))
        if f.kind == "share":
            return self._share(field, f, span_text, res, span_figs, dv)
        if f.kind == "multiplier":
            if dv is None:
                return self.say("%s in %s claims a ratio: give receipt %s a "
                                "derive for it" % (show(f.text, 30), field,
                                                   res.id))
            if abs(dv - f.value) > 0.1 * f.value:
                return self.say("%s in %s says %s times, and the derive on %s "
                                "gives %s" % (show(f.text, 30), field,
                                              _fmt(f.value, 2), res.id,
                                              _fmt(dv, 2)))
            self.verified.append(dv)
            return
        if dv is not None:
            if not tx.matches(f, dv):
                return self.say("the figure %s in %s does not follow from "
                                "receipt %s: its derive gives %s" % (
                                    show(f.text, 30), field, res.id,
                                    _fmt(dv, f.decimals + 2)))
            self.verified.append(f.value)
            return
        pool = res.numbers + [n for u in res.r.get("uses") or []
                              if u in self.res and self.res[u].ok
                              for n in self.res[u].numbers]
        sprints = _sprints_named(span_text)
        if res.type == "stat" and sprints:
            missing = [s for s in sprints if s not in res.values]
            if missing:
                return self.say("%s names %s, which receipt %s gives no value"
                                " for" % (field, missing[0], res.id))
            pool = [res.values[s] for s in sprints]
        if any(tx.matches(f, v) for v in pool):
            self.verified.append(f.value)
            return
        self.say("the figure %s in %s is not in receipt %s (%s)%s" % (
            show(f.text, 30), field, res.id, _holds(pool),
            "; if it is computed, give the receipt a derive for %s" %
            show(f.text, 30)))

    def _span_shares(self, text, vals):
        """"A of B" in a span whose figures passed: the share it states,
        for the headline's "half" or "four in ten"."""
        for m in re.finditer(r"(?<![\w.,])(\d[\d,]*)\s+of\s+(?:the\s+)?"
                             r"(\d[\d,]*)\b", text):
            a, b = (float(x.replace(",", "")) for x in m.groups())
            if b and any(abs(a - v) < 1e-9 for v in vals) and any(
                    abs(b - v) < 1e-9 for v in vals):
                self.verified_shares.append(100.0 * a / b)

    def _none(self, field, text, res):
        """"none in Sprints 11 to 14" citing a stat: each of those sprints'
        values is 0."""
        if not re.search(r"\b(?:none|no|zero)\b", text, re.I):
            return
        sprints = _sprints_named(text)
        if not sprints:
            return
        for s in sprints:
            v = res.values.get(s)
            if v is None:
                return self.say("%s names %s, which receipt %s gives no value"
                                " for" % (field, s, res.id))
            if v != 0:
                return self.say("%s says %s, but receipt %s has %s for %s" % (
                    field, show(text, 60), res.id, _fmt(v, 3), s))

    def _constants(self, span_text, f):
        c = [float(x.replace(",", "")) for x in re.findall(
            r"\bper (10|100|1,000|1000)\b", span_text)]
        if f.percent or f.kind == "share":
            c.append(100.0)
        return tuple(c)

    def _share(self, field, f, span_text, res, span_figs, dv):
        lo, hi = f.band
        cands = []
        if dv is not None:
            cands = [dv]
        else:
            for m in re.finditer(r"(?<![\w.,])(\d[\d,]*)\s+of\s+(?:the\s+)?"
                                 r"(\d[\d,]*)\b", span_text):
                a, b = float(m.group(1).replace(",", "")), float(
                    m.group(2).replace(",", ""))
                if b and any(abs(a - v) < 1e-9 for v in res.numbers) and \
                        any(abs(b - v) < 1e-9 for v in res.numbers):
                    cands.append(100.0 * a / b)
            if not cands and res.shares:
                sprints = _sprints_named(span_text)
                vals = [res.values[s] for s in sprints if s in res.values] \
                    if sprints else res.shares
                if vals and all(lo - 1e-9 <= v <= hi + 1e-9 for v in vals):
                    self.verified_shares += vals
                    return
                if vals:
                    return self.say("%s in %s needs every value from %s%% to "
                                    "%s%%, and receipt %s has %s" % (
                                        show(f.text, 30), field, _fmt(lo, 1),
                                        _fmt(hi, 1), res.id, _holds(vals)))
        if not cands:
            return self.say("%s in %s claims a share: give receipt %s a "
                            "derive for %s (a percentage), or cite the two "
                            "counts (\"52 of 97\")" % (
                                show(f.text, 30), field, res.id,
                                show(f.key, 30)))
        if any(lo - 1e-9 <= c <= hi + 1e-9 for c in cands):
            self.verified_shares += cands
            return
        self.say("%s in %s means %s%% to %s%%, and receipt %s gives %s%%" % (
            show(f.text, 30), field, _fmt(lo, 1), _fmt(hi, 1), res.id,
            _fmt(cands[0], 1)))

    def _quote(self, field, q, res):
        if not res.texts:
            return self.say("the quotation %s in %s cites receipt %s, which "
                            "quotes nothing it could come from" % (
                                show(q, 60), field, res.id))
        why = None
        for t in res.texts:
            at, w = tx.find_quote(t, q)
            if at:
                return
            if w != "missing":
                why = w
        self.say("the quotation %s in %s is not verbatim in receipt %s%s" % (
            show(q, 60), field, res.id, (": " + why) if why else
            ": nearest text is %s" % tx.nearest(max(
                res.texts, key=lambda t: _overlap(t, q)), q)))

    def _trend_words(self, field, text):
        claims = tx.trend_claims(text)
        if claims and not self.ins.get("trend"):
            self.say("%s in %s claims a change over time, but the insight has"
                     " no chart (trend) whose series the check could verify"
                     % (show(claims[0], 40), field))

    # ------------------------------------------------------------ headline
    def _headline(self):
        h = self.ins.get("headline") or ""
        if "{{" in h:
            self.say("the headline has no citations; its figures must be "
                     "ones the text below cites")
        pool = list(self.verified)
        for rid in self.cited:
            res = self.res.get(rid)
            if res is not None and res.ok:
                pool += res.numbers
        shares = list(self.verified_shares)
        for f in tx.figures(h):
            if f.kind == "share":
                if not any(f.band[0] - 1e-9 <= s <= f.band[1] + 1e-9
                           for s in shares):
                    self.say("the headline says %s, and no share the text "
                             "below cites is %s%% to %s%%" % (
                                 show(f.text, 30), _fmt(f.band[0], 1),
                                 _fmt(f.band[1], 1)))
            elif f.kind == "multiplier":
                if not any(abs(v - f.value) <= 0.1 * f.value for v in pool):
                    self.say("the headline says %s, and nothing the text "
                             "below cites gives that ratio" % show(f.text, 30))
            elif not any(tx.matches(f, v) for v in pool):
                self.say("the headline says %s, which is not a figure the "
                         "text below cites" % show(f.text, 30))
        for q, s, e in tx.quotations(h):
            if not any(tx.find_quote(t, q)[0] for r in self.res.values()
                       if r.ok for t in r.texts):
                self.say("the headline quotes %s, which no receipt holds" %
                         show(q, 60))
        claims = tx.trend_claims(h)
        if claims and not self.ins.get("trend"):
            self.say("%s in the headline claims a change over time, but the "
                     "insight has no chart (trend)" % show(claims[0], 40))

    # ------------------------------------------------------------ trend
    def _trend(self):
        t = self.ins.get("trend")
        if not t:
            return
        res = self.res.get(t.get("receipt"))
        if res is None or not res.ok:
            return self.say("the chart's receipt %s did not resolve, so its "
                            "data can't be checked" % show(
                                str(t.get("receipt")), 20))
        chart = res.r.get("chart")
        if not isinstance(chart, dict):
            return self.say("the chart's values are not tied to receipt %s: "
                            "give it chart: {\"<series label>\": "
                            "[\"expression\", ...]} (one per value)" % res.id)
        consts = [float(x.replace(",", "")) for x in re.findall(
            r"\bper (10|100|1,000|1000)\b", (t.get("caption") or "").lower())]
        if (t.get("unit") or "").strip() == "%":
            consts.append(100.0)
        series = []
        if t["type"] in ("rows", "stack"):
            series = [(s["label"], s["values"]) for s in
                      t.get("rows" if t["type"] == "rows" else "series")]
        elif t["type"] == "bars":
            series = [("values", t["values"])]
            if t.get("n") is not None:
                series.append(("n", t["n"]))
        else:
            series = [(b["label"], [p[1] for p in b["parts"]])
                      for b in t["bars"]]
        labels = [s[0] for s in series]
        extra = set(chart) - set(labels)
        if extra:
            self.say("receipt %s's chart has %s, which the chart does not "
                     "show (it shows %s)" % (res.id, ", ".join(
                         show(x, 30) for x in sorted(extra)), ", ".join(
                             show(x, 30) for x in labels)))
        every = []
        for label, values in series:
            exprs = chart.get(label)
            if not isinstance(exprs, list) or len(exprs) != len(values):
                self.say("the chart's %s values are not tied to receipt %s: "
                         "its chart needs %s with %d expressions, one per "
                         "value" % (show(label, 30), res.id, show(label, 30),
                                    len(values)))
                continue
            for i, (v, e) in enumerate(zip(values, exprs)):
                try:
                    got = self.evaluate(res, e, tuple(consts))
                except tx.DeriveError as err:
                    self.say("the chart's %s value %d (%s) can't be derived "
                             "from receipt %s: %s" % (show(label, 30), i + 1,
                                                      _fmt(v, 3), res.id,
                                                      err))
                    continue
                f = tx.Fig(str(v), float(v), 0, 0, decimals=tx.decimals_of(v))
                if not tx.matches(f, got):
                    self.say("the chart's %s value %d is %s, but receipt %s "
                             "gives %s" % (show(label, 30), i + 1, _fmt(v, 3),
                                           res.id, _fmt(got, 3)))
                every.append(float(v))
        pool = every + [sum(every), float(len(t.get("x") or series))] + \
            res.numbers + [n for u in res.r.get("uses") or [] if u in
                           self.res for n in self.res[u].numbers]
        if t["type"] == "split":
            pool += [float(len(t["bars"]))] + [
                float(sum(p[1] for p in b["parts"])) for b in t["bars"]]
        for f in tx.figures(t.get("caption") or ""):
            if f.kind in ("number", "word") and not any(
                    tx.matches(f, v) for v in pool):
                self.say("the chart's caption says %s, which is not in its "
                         "data or receipt %s" % (show(f.text, 30), res.id))

    # ------------------------------------------------------------ unused
    def _unused(self):
        used = set(getattr(self, "cited", set()))
        t = self.ins.get("trend")
        if t:
            used.add(t.get("receipt"))
        for res in self.res.values():
            used.update(res.r.get("uses") or [])
            for e in (res.r.get("derive") or {}).values():
                if isinstance(e, dict):
                    used.update(e.get("uses") or [])
                    e = e.get("expr")
                used.update(re.findall(r"@([A-Za-z0-9_-]{1,16})",
                                       str(e or "")))
            for es in (res.r.get("chart") or {}).values() if isinstance(
                    res.r.get("chart"), dict) else ():
                for e in es if isinstance(es, list) else ():
                    if isinstance(e, dict):
                        used.update(e.get("uses") or [])
                        e = e.get("expr")
                    used.update(re.findall(r"@([A-Za-z0-9_-]{1,16})",
                                           str(e or "")))
        for rid in self.res:
            if rid not in used:
                self.say("receipt %s is not cited anywhere: cite it where its"
                         " figure is, or leave it out" % rid)
        for res in self.res.values():
            for k in (res.r.get("derive") or {}):
                if (res.id, k) not in self.used_derives:
                    self.say("receipt %s has a derive for %s, but no figure "
                             "%s cites it" % (res.id, show(str(k), 30),
                                              show(str(k), 30)))


# ---------------------------------------------------------------- helpers

def _keys(fig):
    t = tx.norm(fig.text).lower()
    out = [t, tx.norm(fig.key).lower()]
    bare = t.replace(" %", "%")
    out += [bare, bare.rstrip("%"), bare.replace(",", ""),
            bare.rstrip("%").replace(",", "")]
    seen, res = set(), []
    for k in out:
        if k and k not in seen:
            seen.add(k)
            res.append(k)
    return res


def _span_of(s, e, spans):
    for sp in spans:
        if sp[0] <= s and e <= sp[1]:
            return sp
    return None


def _sprints_named(text):
    out = []
    for m in _SPRINTS.finditer(text):
        parts = re.split(r"\s*(,|and|to|–|-)\s*", m.group(1))
        nums, joins = parts[0::2], parts[1::2]
        prev = None
        for n, j in zip(nums, [None] + joins):
            n = int(n)
            if j in ("to", "–", "-") and prev is not None and n >= prev:
                out += ["Sprint %d" % k for k in range(prev + 1, n + 1)]
            else:
                out.append("Sprint %d" % n)
            prev = n
    return out


def _holds(pool):
    if not pool:
        return "it holds no figures"
    vals = sorted(set(round(v, 4) for v in pool))
    shown = ", ".join(_fmt(v, 4) for v in vals[:10])
    return "it holds " + shown + (" and %d more" % (len(vals) - 10)
                                  if len(vals) > 10 else "")


def _fmt(v, dec):
    s = ("%." + str(max(0, dec)) + "f") % v
    return s.rstrip("0").rstrip(".") if "." in s else s


def _overlap(a, b):
    wa = set(re.findall(r"\w+", a.lower()))
    wb = set(re.findall(r"\w+", b.lower()))
    return len(wa & wb)
