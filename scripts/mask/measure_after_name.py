#!/usr/bin/env python3
"""What "mask every value after a secret's name, unless it is in a small
closed keep set" would mask in the keep corpora (corpus.py): the
measurement behind docs/masking-contract.md's "mask everything after a
name" figure (round 8, qa-bug-generated-full-ascii-values-kept-round-8:
209 new spans in the repo at MINLEN=12, 882 at 0; 4 and 30 commit
messages).

Every name rule of ``mask_rules`` (ASSIGN, ENV_SPACE, FLAG, KV_TAB, the
XML forms, NETRC, CURL_USER, SQL, GH, REDIS) reads its value as a plain
reader would (a quoted value to its closing quote, an unquoted one to the
next blank); names that describe a secret (``meta_name``) are skipped; a
value is kept only when empty, a variable or placeholder, a dummy, an
example word, a number or a path. A span the current masker does not
already cover is a new span. Prints a line per corpus (new spans, by
place); OUT=file.json writes every span with its line.

Usage: MINLEN=12 python3 scripts/mask/measure_after_name.py [corpus ...]
Refuses to run without a temp HOME, PM_HOME and PM_DB.
"""

import collections
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import corpus  # noqa: E402  (the temp-home guard runs first)
from pmtool import mask_rules as R, text_mask  # noqa: E402

_VAR = re.compile(r"\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|%[A-Za-z_][A-Za-z0-9_]*%|"
                  r"\{\{[^}]*\}\}|<[^<>]*>|\$\([^)]*\)")
_NUM = re.compile(r"[-+]?\d+(?:\.\d+)?")
WORDS = {"true", "false", "null", "none", "nil", "yes", "no", "undefined",
         "changeme", "[masked]", "...", "redacted", "secret", "password",
         "token"}
RULES = ("ASSIGN", "ENV_SPACE", "FLAG", "KV_TAB", "XML_ELEM", "XML_ATTR",
         "NETRC", "CURL_USER", "SQL_IDENTIFIED", "GH_SECRET", "REDIS_A")


def keep(v):
    """The closed keep set: why ``v`` would stay, or ''."""
    c = v.strip()
    while c[:1] in "\"'`([{" and c[-1:] in "\"'`)]}" and len(c) >= 2:
        c = c[1:-1]
    c = c.rstrip(".,;:")
    if not c:
        return "empty"
    if _VAR.fullmatch(c):
        return "var/placeholder"
    if set(c) <= set("x*.-_#X"):
        return "dummy"
    if c.lower() in WORDS or c.lower() in R.PLACEHOLDERS:
        return "word"
    if _NUM.fullmatch(c):
        return "number"
    if R.is_path(c) and "(" not in c:
        return "path"
    return ""


def spans(t, minlen=0):
    """``[(s, e, value, rule)]`` the closed-set rule would mask."""
    out = []
    values = R.Values(t)
    for name in RULES:
        for m in getattr(R, name).finditer(t):
            gd = m.groupdict()
            if R.meta_name(gd.get("after") or ""):
                continue
            s = m.end("v")
            if gd.get("q"):
                i = m.end("open")
                k = values.closing(i, gd["q"], len(gd.get("bs") or ""))
                if k > i:
                    s, e = i, k
                else:
                    s = m.start("open")
                    ws = R._WS.search(t, s)
                    e = ws.start() if ws else len(t)
            else:
                ws = R._WS.search(t, s)
                e = ws.start() if ws else len(t)
            v = t[s:e]
            if e <= s or len(v.strip("\"'`")) < minlen or keep(v):
                continue
            out.append((s, e, v, name))
    return out


def run(names, minlen):
    rep = {}
    for cname, texts in corpus.load(names).items():
        new = []
        for label, text in texts:
            found = None
            for s, e, v, rule in spans(text, minlen):
                if found is None:
                    found = [(a, b) for a, b, _ in text_mask.findings(text)]
                if any(a < e and s < b for a, b in found):
                    continue
                ls = text.rfind("\n", 0, s) + 1
                le = text.find("\n", e)
                le = len(text) if le == -1 else le
                new.append((label, rule, v[:60], text[ls:le].strip()[:140]))
        rep[cname] = new
    return rep


def place(cname, label):
    if cname != "repo":
        return cname
    if label.startswith("docs/") or label.endswith(".md"):
        return "docs"
    for top in ("tests", "scripts", "pmtool"):
        if label.startswith(top + "/"):
            return top
    return "other"


if __name__ == "__main__":
    minlen = int(os.environ.get("MINLEN", "0"))
    rep = run(sys.argv[1:] or None, minlen)
    for c, rows in rep.items():
        by = collections.Counter(place(c, r[0]) for r in rows)
        print("%s: %d new spans, by place %s" % (c, len(rows),
                                                 dict(by.most_common(8))))
    if os.environ.get("OUT"):
        with open(os.environ["OUT"], "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=0)
