#!/usr/bin/env python3
"""What judging every token by its value alone would mask in the keep
corpora (corpus.py): the measurement behind docs/masking-contract.md's
"judging every token" figure (masking-judge-every-token: 840 of 1,320
commit messages, 64%, and 980 of 1,146 tracked files would change).

Every whitespace-separated token of 12+ characters (brackets, quotes and
closing punctuation trimmed) is judged with the after-a-name judges
(``mask_rules.secret_value``, ``mask_rules.random_value``) as if a
secret's name stood before it; a hit the current masker does not already
cover is a new span. Prints JSON: per corpus and judge, new spans, texts
changed and spans by shape, with examples.

Usage: python3 scripts/mask/measure_every_token.py [corpus ...]
(``repo fixture gitlog demo``; all by default). Refuses to run without a
temp HOME, PM_HOME and PM_DB.
"""

import collections
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import corpus  # noqa: E402  (the temp-home guard runs first)
from pmtool import mask_rules as mr, text_mask  # noqa: E402

TOK = re.compile(r"\S+")
LEAD = "([{<\"'`*_~>|"
TRAIL = ")]}>\"'`*,.;:!?|~"
HEX = re.compile(r"[0-9a-fA-F]+")
UUID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")
IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\(\))?")
B64 = re.compile(r"[A-Za-z0-9+/]{16,}={0,2}")


def tokens(text):
    for m in TOK.finditer(text):
        s, e = m.span()
        n = 0
        while s < e and text[s] in LEAD and n < 4:
            s, n = s + 1, n + 1
        n = 0
        while e > s and text[e - 1] in TRAIL and n < 4:
            e, n = e - 1, n + 1
        if e - s >= 12:
            yield s, e, text[s:e]


def shape(t):
    """A rough kind for a token, to read the over-masking by."""
    if HEX.fullmatch(t):
        return "hex%d" % len(t) if len(t) in (16, 32, 40, 64, 128) else \
            "hex-other"
    if UUID.fullmatch(t):
        return "uuid"
    if "://" in t:
        return "url"
    if t.startswith("data:") or "base64," in t:
        return "data-uri"
    if re.match(r"sha(?:1|256|384|512)[-:]", t):
        return "integrity-hash"
    if "/" in t and not B64.fullmatch(t):
        return "path-like"
    if IDENT.fullmatch(t):
        if "_" in t:
            return "ident-snake"
        if re.search(r"[a-z][A-Z]", t):
            return "ident-camel"
        return "ident-other"
    if re.fullmatch(r"[A-Za-z0-9_.\-]+", t):
        return "dotted/version/file" if "." in t else "slug/kebab"
    if B64.fullmatch(t):
        return "base64"
    if "=" in t or ":" in t:
        return "assignment/kv"
    return "other"


def masked_spans(text):
    return [(s, e) for s, e, _ in text_mask.findings(text)]


def covered(spans, s, e):
    return any(a < e and s < b for a, b in spans)


JUDGES = {"secret_value": mr.secret_value, "random_value": mr.random_value}


def run(names):
    report = {}
    for name, texts in corpus.load(names).items():
        per = {j: collections.Counter() for j in JUDGES}
        ex = {j: collections.defaultdict(list) for j in JUDGES}
        hit = {j: set() for j in JUDGES}
        ntok = 0
        for label, text in texts:
            sp = None
            for s, e, t in tokens(text):
                ntok += 1
                for j, f in JUDGES.items():
                    if not f(t):
                        continue
                    if sp is None:
                        sp = masked_spans(text)
                    if covered(sp, s, e):
                        continue
                    k = shape(t)
                    per[j][k] += 1
                    hit[j].add(label)
                    if len(ex[j][k]) < 6:
                        ex[j][k].append(t[:70])
        report[name] = {
            "texts": len(texts), "tokens12": ntok,
            "judges": {j: {"new_spans": sum(per[j].values()),
                           "texts_changed": len(hit[j]),
                           "by_shape": dict(per[j].most_common()),
                           "examples": dict(ex[j])} for j in JUDGES}}
    return report


if __name__ == "__main__":
    print(json.dumps(run(sys.argv[1:] or None), indent=1))
