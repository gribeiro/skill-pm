"""qa-s18-report probes (read-only, in process, no pm store touched).

    python3 scripts/qa/s18_report_probe.py notkeys
        Sprint 11's three "not a key" plants (HTML-escaped, base64-wrapped,
        look-alike) through both maskers: kept or masked.
    python3 scripts/qa/s18_report_probe.py round8 SEED [SEED ...]
        Sprint 15's generator (s18_security_lib.gen_cases18) with fresh
        seed prefixes: values kept by the text and transcript maskers, by
        cause, and the forms of s18_security_lib.form_cases still kept.

Planted values are built at run time (s11_secrets_lib.rand/make); only
counts and causes are printed, never a value.
"""
import collections
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _p in (ROOT, os.path.join(ROOT, "scripts", "qa")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import s11_secrets_lib as s11  # noqa: E402
import s14_hosts_lib as s14  # noqa: E402
import s15_cli_lib as s15  # noqa: E402
import s18_security_lib as lib  # noqa: E402


def notkeys():
    for v in ("html-escaped", "base64-wrapped", "lookalike"):
        k, probes = s11.make(v, "s11/probe/" + v)
        text = "Output:\n" + k + "\nend"
        for m in ("text", "transcript"):
            got = lib.mask(m, text)
            print("%-15s %-10s %s" % (v, m, "kept" if got == text else
                                       "masked (%d probe pieces left)" % len(lib.kept(probes, got))))


def round8(seeds):
    for seed in seeds:
        cases = lib.gen_cases18(seed=seed)
        for m in ("text", "transcript"):
            kept = collections.defaultdict(set)
            where = collections.defaultdict(set)
            vals = set()
            for cid, text, v, aname, fname, n in cases:
                if s14.exempt(v):
                    continue
                vals.add(v)
                if s15.kept15(v, lib.mask(m, text)):
                    c = s15.cause15(v, fname)
                    kept[c].add(v)
                    where[c].add("%s/%s/%d" % (fname, aname, n))
            print("seed %s %s: %d cases, %d values, kept %d %s %s" % (
                seed, m, len(cases), len(vals), sum(len(s) for s in kept.values()),
                {c: len(s) for c, s in kept.items()}, {c: sorted(w) for c, w in where.items()}))
    forms = [c for c in lib.form_cases() if c["expect"] == "masked"]
    for m in ("text", "transcript"):
        left = [c["id"] for c in forms if lib.kept(c["probes"], lib.mask(m, c["text"]))]
        print("forms %s: %d of %d still kept %s" % (m, len(left), len(forms), left))
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["notkeys"]:
        sys.exit(notkeys())
    if sys.argv[1:2] == ["round8"]:
        sys.exit(round8(sys.argv[2:] or ["s18r8/a"]))
    print(__doc__)
    sys.exit(2)
