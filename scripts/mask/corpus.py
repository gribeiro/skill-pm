"""The keep corpora: ordinary text a masking change must leave alone.

The measurement scripts in this folder (docs/masking-contract.md, "How
the contract changes") count what a candidate rule would mask in them:

* ``repo``: every tracked text file of this checkout (docs, code, tests,
  QA reports), except the planted-secret transcript fixtures;
* ``fixture``: ``tests/fixtures/task_text_sample.json`` (real task text);
* ``gitlog``: every commit message (``git log --all``);
* ``demo``: every text cell of the demo database ``scripts/board_shots.py``
  seeds (as agents write them), built in a temp folder.

Importing this module refuses to run without a temp ``HOME``, ``PM_HOME``
and ``PM_DB`` (``scripts/spike/bench_guard.py``): the demo corpus writes a
database, and nothing here may touch a real pm home. Brought into the repo
from the masking-judge-every-token and round-8 measurements (their
scratch folders). Standard library only.
"""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
for p in (ROOT, os.path.join(ROOT, "scripts"),
          os.path.join(ROOT, "scripts", "spike")):
    if p not in sys.path:
        sys.path.insert(0, p)

import bench_guard  # noqa: E402

bench_guard.check()


def tracked():
    out = []
    files = subprocess.run(["git", "ls-files"], capture_output=True,
                           text=True, cwd=ROOT).stdout.split("\n")
    for f in files:
        if not f or f.startswith("tests/fixtures/transcripts/secret"):
            continue
        try:
            with open(os.path.join(ROOT, f), "rb") as fh:
                b = fh.read()
        except OSError:
            continue
        if b"\0" in b[:4096]:
            continue
        try:
            out.append((f, b.decode("utf-8")))
        except UnicodeDecodeError:
            pass
    return out


def fixtures():
    with open(os.path.join(ROOT, "tests", "fixtures",
                           "task_text_sample.json"), encoding="utf-8") as f:
        d = json.load(f)
    return [("sample/%s/%s" % (t.get("task"), t.get("field")), t["text"])
            for t in d["texts"]]


def gitlog():
    r = subprocess.run(["git", "log", "--all", "--format=%H%x00%B%x01"],
                       capture_output=True, text=True, cwd=ROOT).stdout
    out = []
    for rec in r.split("\x01"):
        rec = rec.strip("\n")
        if rec:
            h, _, body = rec.partition("\x00")
            out.append(("commit/" + h[:12], body))
    return out


def qa_reports():
    return [(f, t) for f, t in tracked() if f.startswith("docs/qa/")]


def demo():
    """Every text cell of 12+ characters of the seeded demo database,
    built in a new temp folder (inside the temp home's TMPDIR)."""
    import board_shots
    from pmtool import db
    tmp = tempfile.mkdtemp(prefix="mask-demo-")
    path = os.path.join(tmp, "pm.db")
    conn = db.connect(path)
    db.migrate(conn)
    board_shots.seed(conn)
    try:
        board_shots.seed_roadmap(conn)
    except Exception as e:  # noqa: BLE001 - the roadmap seed is optional
        print("seed_roadmap:", e, file=sys.stderr)
    conn.commit()
    conn.close()
    out = []
    c2 = sqlite3.connect(path)
    for (tbl,) in c2.execute("select name from sqlite_master "
                             "where type='table'"):
        cols = [r[1] for r in c2.execute("pragma table_info(%s)" % tbl)]
        for row in c2.execute("select * from %s" % tbl):
            for col, v in zip(cols, row):
                if isinstance(v, str) and len(v) >= 12:
                    out.append(("demo/%s.%s" % (tbl, col), v))
    c2.close()
    return out


CORPORA = {"repo": tracked, "fixture": fixtures, "gitlog": gitlog,
           "demo": demo}


def load(names=None):
    """``{name: [(label, text)]}`` for ``names`` (all by default)."""
    return {n: CORPORA[n]() for n in (names or CORPORA)}
