#!/usr/bin/env python3
"""The cost and the gain of a candidate masking rule, the two numbers a
proposal to change docs/masking-contract.md carries.

MODULE is a Python file defining ``spans(text) -> [(start, end)]``: what
the candidate rule would mask (on top of today's masker). This prints:

* gain: of QA's Sprint 18 form cases (``scripts/qa/s18_security_lib
  .form_cases``, read only) that must be masked, how many today's masker
  plus the candidate keep (10 characters of a probe in a row), and which;
* cost: per keep corpus (corpus.py: ``repo fixture gitlog demo``), the
  spans the candidate adds that today's masker does not cover, the texts
  they change, by shape (``measure_every_token.shape``), with examples.

A candidate that adds a span to the keep corpora must say why each is
worth it; one that adds none and keeps fewer forms is the easy case.

Usage: python3 scripts/mask/measure_candidate.py path/to/candidate.py
       [corpus ...]
Refuses to run without a temp HOME, PM_HOME and PM_DB.
"""

import collections
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import corpus  # noqa: E402  (the temp-home guard runs first)
import measure_every_token as m  # noqa: E402
from pmtool import text_mask, transcript_mask  # noqa: E402

sys.path.insert(0, os.path.join(corpus.ROOT, "scripts", "qa"))


def load(path):
    spec = importlib.util.spec_from_file_location("candidate", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def merged(text, extra):
    allsp = sorted([f[:2] for f in text_mask.findings(text)] + list(extra))
    out = []
    for s, e in allsp:
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return str(transcript_mask.apply(text, [tuple(x) for x in out]))


def gain(mod):
    import s18_security_lib as lib
    kept = []
    total = 0
    for c in lib.form_cases():
        if c["expect"] != "masked":
            continue
        total += 1
        if lib.kept(c["probes"], merged(c["text"], mod.spans(c["text"]))):
            kept.append(c["id"])
    return total, kept


def cost(mod, names):
    rep = {}
    for name, texts in corpus.load(names).items():
        shapes = collections.Counter()
        ex = collections.defaultdict(list)
        hit = set()
        n = 0
        for label, text in texts:
            sp = None
            for s, e in mod.spans(text):
                if sp is None:
                    sp = m.masked_spans(text)
                if m.covered(sp, s, e):
                    continue
                t = text[s:e]
                n += 1
                k = m.shape(t)
                shapes[k] += 1
                hit.add(label)
                if len(ex[k]) < 8:
                    ex[k].append((label[:40], t[:80]))
        rep[name] = {"texts": len(texts), "new_spans": n,
                     "texts_changed": len(hit), "by_shape": dict(shapes),
                     "examples": dict(ex)}
    return rep


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    mod = load(sys.argv[1])
    total, kept = gain(mod)
    print("forms: %d to mask, %d kept: %s" % (total, len(kept), kept))
    print(json.dumps(cost(mod, sys.argv[2:] or None), indent=1))
