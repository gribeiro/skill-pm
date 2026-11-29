#!/usr/bin/env python3
"""Print how both maskers handle each round-7 form and keep case
(qa-s18-security), in process only (nothing is stored anywhere):

    python3 scripts/qa/s18_probe.py [forms|keep|gen]
"""

import collections
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import s18_security_lib as lib  # noqa: E402


def forms():
    for c in lib.form_cases():
        res = []
        for m in ("text", "transcript"):
            got = lib.mask(m, c["text"])
            res.append("LEAK" if lib.kept(c["probes"], got) else "ok")
        print("%-8s %-10s %-45s text=%-4s tx=%-4s" % (
            c["expect"], c["group"], c["id"], res[0], res[1]))


def keep():
    for cid, t in lib.keep_cases().items():
        res = [("kept" if lib.mask(m, t) == t else "CHANGED: " +
                lib.mask(m, t)[:160]) for m in ("text", "transcript")]
        print("%-28s text=%s | tx=%s" % (cid, res[0], res[1]))


def gen():
    import s14_hosts_lib as s14
    import s15_cli_lib as s15
    cases = lib.gen_cases18()
    for m in ("text", "transcript"):
        kept = collections.defaultdict(list)
        n = vals = 0
        seen = set()
        for cid, text, v, a, f, ln in cases:
            if s14.exempt(v):
                continue
            n += 1
            if v not in seen:
                seen.add(v)
                vals += 1
            if s15.kept15(v, lib.mask(m, text)):
                kept[s15.cause15(v, f)].append((cid, text[:90]))
        kv = {cid.split("/", 1)[1] for rows in kept.values() for cid, _ in rows}
        print("%s: %d cases (%d values), kept %d cases, %d values" % (
            m, n, vals, sum(map(len, kept.values())), len(kv)))
        for c, rows in sorted(kept.items()):
            print("   %s: %d e.g. %s" % (c, len(rows), rows[:3]))


def rows():
    """The report's form table (docs/qa/sprint-18/security.md): one
    Markdown row per form, both maskers, the bug it belongs to."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
    from tests.qa import test_security_s18 as t
    group = None
    for c in lib.form_cases():
        if c["group"] != group:
            group = c["group"]
            print("\n| Form (%s) | Kind | Task text | Transcripts | Bug |" % group)
            print("|---|---|---|---|---|")
        res = []
        for m in ("text", "transcript"):
            got = lib.mask(m, c["text"])
            res.append("**kept**" if lib.kept(c["probes"], got) else "masked")
        bug = t.FORM_BUGS.get(c["id"], ("", None))[0]
        if c["expect"] == "limit":
            bug = "limit: " + c["note"]
        print("| `%s` | %s | %s | %s | %s |" % (c["id"], c["expect"], res[0],
                                               res[1], bug))


def show(ids):
    """The masked text of the form cases named (both maskers), with the
    probes' pieces still there."""
    for c in lib.form_cases():
        if c["id"] not in ids:
            continue
        for m in ("text", "transcript"):
            got = lib.mask(m, c["text"])
            print("== %s (%s): kept %s\n%r" % (c["id"], m,
                                               lib.kept(c["probes"], got),
                                               got[:400]))


if __name__ == "__main__":
    what = sys.argv[1:] or ["forms", "keep"]
    if what[0] == "show":
        show(set(what[1:]))
        sys.exit(0)
    for w in what:
        globals()[w]()
