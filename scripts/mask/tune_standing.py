#!/usr/bin/env python3
"""The standing judge's two numbers against each other: how many random
runs it masks (detection) and how many new spans it adds in the keep
corpora (corpus.py), for a ``STANDING_NOISE`` and ``STANDING_SHARE`` you
give (today 8 and 0.5, ``pmtool/mask_rules.py``). The measurement
masking-judge-every-token tuned them with; a proposal to move them
carries its output.

Usage: python3 scripts/mask/tune_standing.py NOISE SHARE [corpus ...]
Refuses to run without a temp HOME, PM_HOME and PM_DB. It changes the two
numbers in this process only.
"""

import os
import random
import string
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import corpus  # noqa: E402  (the temp-home guard runs first)
from pmtool import mask_rules as mr, text_mask  # noqa: E402

ALPHABETS = {
    "alnum": string.ascii_letters + string.digits,
    "urlsafe": string.ascii_letters + string.digits + "-_",
    "upper+digit": string.ascii_uppercase + string.digits,
    "lower+digit": string.ascii_lowercase + string.digits,
    "letters": string.ascii_letters,
}


def detection(seed=1, count=400):
    rng = random.Random(seed)
    rates = {}
    for name, a in ALPHABETS.items():
        for n in (16, 20, 24, 32):
            hit = 0
            for _ in range(count):
                v = "".join(rng.choice(a) for _ in range(n))
                t = "see " + v + " here"
                hit += text_mask.mask_text(t) != t
            rates["%s/%d" % (name, n)] = round(hit / count, 3)
    return rates


def main(argv):
    mr.STANDING_NOISE = int(argv[0])
    mr.STANDING_SHARE = float(argv[1])
    print("detection:", detection())
    for c, texts in corpus.load(argv[2:] or None).items():
        n = 0
        changed = set()
        ex = []
        for label, text in texts:
            found = [f for f in text_mask.findings(text)
                     if f[2] == mr.STANDING_KIND]
            if found:
                n += len(found)
                changed.add(label)
                for f in found[:2]:
                    if len(ex) < 40:
                        ex.append((label[:35], text[f[0]:f[1]][:60]))
        print("%s: %d texts, %d new spans in %d texts" % (
            c, len(texts), n, len(changed)))
        for e in ex:
            print("    ", e)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    main(sys.argv[1:])
