"""qa-s18-followup probe (read-only, in process, no pm store touched).

    python3 scripts/qa/s18_followup_probe.py SEED [SEED ...]

Sprint 15's generator (s18_security_lib.gen_cases18) with the given seed
prefixes through both maskers. Prints per seed and masker the values
kept by cause (s18_security_lib.cause18: round 8's ``quoted-under-12``
limit counted apart), then the totals, and for every kept URL password
the cause s15_cli_lib.cause15 gives it and whether it holds a quote,
``<``, ``>`` or a backquote (the check of cause 15's URL order).
Kept values are generated (s11_secrets_lib.rand), never a real key; they
are printed here, on stdout only, for the analysis.
"""
import collections
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _p in (ROOT, os.path.join(ROOT, "scripts", "qa")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import s14_hosts_lib as s14  # noqa: E402
import s15_cli_lib as s15  # noqa: E402
import s18_security_lib as lib  # noqa: E402

QUOTES = "<>\"'`"


def main(seeds):
    total = {m: collections.defaultdict(set) for m in ("text", "transcript")}
    allvals = set()
    url_rows = {}
    for seed in seeds:
        cases = lib.gen_cases18(seed=seed)
        for m in ("text", "transcript"):
            kept = collections.defaultdict(set)
            vals = set()
            for cid, text, v, aname, fname, n in cases:
                if s14.exempt(v):
                    continue
                vals.add(v)
                if s15.kept15(v, lib.mask(m, text)):
                    c = lib.cause18(v, fname)
                    kept[c].add((fname, aname, v))
                    total[m][c].add((fname, aname, v))
                    if fname == "url":
                        url_rows[(m, v)] = (c, s15.cause15(v, fname),
                                            any(q in v for q in QUOTES))
            allvals |= vals
            print("seed %s %s: %d values, kept %d %s" % (
                seed, m, len(vals), sum(len(s) for s in kept.values()),
                {c: len(s) for c, s in sorted(kept.items())}))
    print("ALL %d values (exempt out), seeds %s" % (len(allvals), " ".join(seeds)))
    for m in ("text", "transcript"):
        # rates by distinct value (a value is kept if any form keeps it)
        byc = {c: {v for _, _, v in rows} for c, rows in total[m].items()}
        n = len(set().union(*byc.values())) if byc else 0
        lim = len(byc.get("quoted-under-12", ()))
        print("%s: kept %d values (%.3f %%) in %d form cases; by cause %s; "
              "limit quoted-under-12 %d, beyond limits %d (%.3f %%)" % (
                  m, n, 100.0 * n / len(allvals),
                  sum(len(s) for s in total[m].values()),
                  {c: len(s) for c, s in sorted(byc.items())}, lim, n - lim,
                  100.0 * (n - lim) / len(allvals)))
        for c, rows in sorted(total[m].items()):
            for fname, aname, v in sorted(rows):
                print("  %s %-22s %-8s %-10s %r" % (m, c, fname, aname, v))
    for (m, v), (c18, c15, q) in sorted(url_rows.items()):
        print("url %s cause18=%s cause15=%s holds-quote-or-angle=%s %r" % (
            m, c18, c15, q, v))
    return 0


def urls(seeds):
    """Every generated URL password (kept or not), by the cause cause15
    would give it, and how many of each hold a quote, < > or a backquote:
    does cause15 file a quote-holding password under another cause?"""
    by = collections.Counter()
    quoted = collections.Counter()
    for seed in seeds:
        for cid, text, v, aname, fname, n in lib.gen_cases18(seed=seed):
            if fname != "url" or s14.exempt(v):
                continue
            c = s15.cause15(v, fname)
            by[c] += 1
            if any(q in v for q in QUOTES):
                quoted[c] += 1
    for c in sorted(by):
        print("url cause15 %-24s %5d passwords, %5d hold a quote or angle" % (
            c, by[c], quoted[c]))
    return 0


if __name__ == "__main__":
    if not sys.argv[1:]:
        print(__doc__)
        sys.exit(2)
    if sys.argv[1] == "urls":
        sys.exit(urls(sys.argv[2:]))
    sys.exit(main(sys.argv[1:]))
