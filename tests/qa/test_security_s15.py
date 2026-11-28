"""QA Sprint 15 security (qa-s15-cli-security) on main: has the shared
value reader (mask_rules.Values, mask-gaps-s14) converged?

Continues tests/qa/test_security_s14.py's adversarial pass:

1. Re-test of the three Sprint 14 bugs whose done definitions this task
   covers (qa-bug-usage-error-echoes-split-or-dash-value,
   qa-bug-url-password-at-then-symbol-kept,
   qa-bug-unquoted-password-with-stop-char-kept): Sprint 14's own cases
   and new variants (generated in other lengths and in larger numbers).
2. Generated passwords, 5x larger than Sprint 14's sample: Sprint 14's
   five alphabets and nine forms, 200 values per alphabet at 12, 16, 24
   and 32 characters (Sprint 14: 40 at 20), through the task-text and the
   transcript maskers; every kept value is grouped by cause
   (s15_cli_lib.cause15). Values the masker exempts by design (PM
   decision: starting with / . or ~, a dotted name; Sprint 13 limit: a
   $ % { < template start) are skipped and counted.
3. New forms: names the text masker doesn't know, value forms after a
   known name, URL ends, and forms that must keep passing
   (s15_cli_lib.form_cases); values with no name at all are limits,
   counted.
4. A sample of each through an agent's ``pm task add --detail`` (DB rows
   and file, pm output, pm log), and usage errors (the positional rule)
   with Sprint 14's values.

Bugs found are expected failures naming their slug (``BUG_*``); limits
are skipped with the reason. Planted values are built at run time from
fragments (s11_secrets_lib.rand/make), never written whole in a file.
Every ``pm`` runs with a temp ``PM_DB``, ``PM_HOME`` and ``HOME``.

Run: python3 -m unittest discover -s tests/qa -t . -p test_security_s15.py
Report: docs/qa/sprint-15/cli-security.md.
"""

import collections
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
for _p in (ROOT, os.path.join(ROOT, "scripts", "qa")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import s13_security_lib as s13  # noqa: E402
import s14_hosts_lib as s14  # noqa: E402
import s15_cli_lib as lib  # noqa: E402

# ------------------------------------------------------------ bugs (S15)

BUG_FEW_CLASSES = "qa-bug-password-of-letters-only-kept"
BUG_CUT_JUDGED = "qa-bug-unquoted-password-judged-on-a-cut-part"
BUG_URL_AT_PATH = "qa-bug-url-password-at-word-then-slash-kept"
BUG_URL_END = "qa-bug-url-password-before-escaped-quote-or-pipe"
BUG_NAMES = "qa-bug-secret-names-pw-auth-accountkey-unknown"
BUG_FORMS = "qa-bug-password-forms-space-yaml-block-kept"

CAUSE_BUGS = {"letters-only": BUG_FEW_CLASSES,
              "not-random-by-rule": BUG_FEW_CLASSES,
              "next-assign-shape": BUG_CUT_JUDGED,
              "unquoted-trimmed": BUG_CUT_JUDGED,
              "read-as-code": BUG_CUT_JUDGED,
              "read-as-regex": BUG_CUT_JUDGED,
              "quote-or-bracket-start": BUG_CUT_JUDGED,
              "url-at-word-then-slash": BUG_URL_AT_PATH,
              "url-digits-then-slash": BUG_URL_AT_PATH}
CAUSE_LIMITS = {"url-quote-or-angle": "a URL password holding an unencoded "
                "quote or < > (characters that end a URL in text): Sprint 14 "
                "QA judgement, a limit"}
FORM_BUGS = {"names": BUG_NAMES, "forms": BUG_FORMS, "url-end": BUG_URL_END}
# the transcript masker masks any generated value after '=' or ':'
TX_PASSES = {"name-azure-accountkey", "name-hmac-key"}


def _name(s):
    import re
    return "test_" + re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def xfail(bug):
    def deco(f):
        f = unittest.expectedFailure(f)
        f.__doc__ = (f.__doc__ or "") + " [bug %s]" % bug
        return f
    return deco


def mask(masker, text):
    from pmtool import text_mask, transcript_mask
    return text_mask.mask_text(text) if masker == "text" else \
        str(transcript_mask.mask(text))


# ------------------------------------------------------------ world

W = None
_TMP = None
_ENV = None
AGENT = {"PM_AGENT": "qa-s15-cli-security"}


def setUpModule():
    global W, _TMP, _ENV
    _TMP = tempfile.mkdtemp(prefix="qa-s15-sec-inproc-")
    _ENV = dict(os.environ)
    os.environ.update({"PM_DB": os.path.join(_TMP, "pm.db"),
                       "PM_HOME": os.path.join(_TMP, "home"),
                       "HOME": os.path.join(_TMP, "userhome"),
                       "PM_SECRETS": "file"})
    lib.refuse_real(os.environ["PM_DB"])
    W = lib.World15(prefix="qa-s15-sec-")
    try:
        W.make_repo()
    except BaseException:
        W.cleanup()
        W = None
        raise


def tearDownModule():
    os.environ.clear()
    os.environ.update(_ENV)
    shutil.rmtree(_TMP, True)
    if W is not None:
        W.cleanup()


_N = [0]


def plant(text, probes):
    """An agent's pm writes ``text`` as task detail: where a probe
    survives (DB rows, the DB file, pm output, pm log)."""
    _N[0] += 1
    slug = "s15-sec-%d" % _N[0]
    W.run14(["task", "add", slug, "Plant", "--detail",
             "Output:\n" + text + "\nend"], markers=AGENT)
    shown = W.run14(["--json", "task", "show", slug])[1] + \
        W.run14(["task", "show", slug])[1] + W.run14(["--json", "log"])[1]
    found = W.where(probes)
    if s13.leaks(probes, shown):
        found.append("pm output")
    return found


# ------------------------------------------------------------ 1. S14 bugs

class S14BugsRetest(unittest.TestCase):
    """The three done definitions: Sprint 14's own cases now pass (their
    tests in test_security_s14 are unexpected successes on main), and the
    shapes they named in other values."""

    def test_split_and_dash_values_in_usage_errors(self):
        from pmtool import cli
        parser = cli.build_parser([])
        bad, n = [], 0
        vals = s14.usage_values()
        for vname in ("split-comma", "split-paren", "split-quote",
                      "split-dquote", "split-space", "dash-first"):
            v, probes, _ = vals[vname]
            for cid, argv in s14.usage_argvs(parser, v)[::7]:
                code, text = s14.usage_error(argv, parser)
                if code is None:
                    continue
                n += 1
                if s13.leaks(probes, text):
                    bad.append((vname, cid))
        self.assertGreater(n, 400)
        self.assertEqual(bad, [])

    def test_url_at_then_symbol(self):
        """'@' then a symbol that can't end a URL (! % * & ^ $): masked
        whole, at every length."""
        bad = []
        for i, sym in enumerate("!%*&^$~+="):
            for n in (4, 9, 14):
                v = lib.s11.rand("s15/at/%d/%d" % (i, n), n) + "@" + \
                    lib.s11.rand("s15/at2/%d/%d" % (i, n), 6) + sym + "x9"
                t = "postgres://app:%s@db.example.com:5432/app" % v
                for m in ("text", "transcript"):
                    if lib.kept15(v, mask(m, t), 6):
                        bad.append((m, sym, n))
        self.assertEqual(bad, [])

    @staticmethod
    def stop_char_misses():
        """``(misses, code_like)``: a stop character (& , ; | ( ) < > { }
        [ ]) inside an unquoted value (head 4 or 9 characters, 16 or 21 in
        all) in the .env, YAML and --password forms; ``code_like``: the
        misses whose head reads as a camelCase call or subscript
        (``tDtQ[...``: mask_rules._CALL)."""
        from pmtool import mask_rules
        bad, code = [], []
        for i, c in enumerate("&,;|()<>{}[]"):
            for head in (4, 9):
                v = lib.s11.rand("s15/stop/a/%d" % i, head) + c + \
                    lib.s11.rand("s15/stop/b/%d" % i, 11)
                for tmpl in s14.GEN_FORMS.values():
                    if '"' in tmpl or "'" in tmpl or "://" in tmpl:
                        continue
                    t = tmpl.replace("{{", "{").replace("}}", "}") \
                        .replace("{v}", v)
                    for m in ("text", "transcript"):
                        if lib.kept15(v, mask(m, t)):
                            (code if mask_rules._CALL.match(v) else
                             bad).append((m, c, head, t[:40]))
        return bad, code

    def test_unquoted_stop_chars(self):
        """Sprint 14's shape: masked whole (but see the next test)."""
        self.assertEqual(self.stop_char_misses()[0], [])

    def test_unquoted_stop_char_after_camel_head(self):
        """A head of mixed-case letters then ( or [ reads as code
        (tDtQ[Q7ZjLDSDvz9 after DB_PASSWORD=): kept whole."""
        self.assertEqual(self.stop_char_misses()[1], [])


# ------------------------------------------------------------ 2. generated

GEN = lib.gen_cases15()


def _rows(masker):
    kept = collections.defaultdict(list)
    skipped = collections.Counter()
    for cid, text, v, aname, fname, n in GEN:
        why = s14.exempt(v)
        if why:
            skipped[why.split(" (")[0]] += 1
            continue
        got = mask(masker, text)
        if lib.kept15(v, got):
            kept[lib.cause15(v, fname)].append((cid, v, got[:120]))
    return kept, skipped


class Generated(unittest.TestCase):
    """No generated value may keep 8 characters in a row (or its whole)
    after a secret name or in a URL password; kept values by cause."""

    @classmethod
    def setUpClass(cls):
        cls.rows = {m: _rows(m) for m in ("text", "transcript")}

    def causes(self, masker, causes):
        kept, _ = self.rows[masker]
        return sorted(cid for c in causes for cid, _, _ in kept.get(c, []))

    def test_sample_size_and_exempt_count(self):
        self.assertGreater(len(GEN), 30000)
        _, skipped = self.rows["text"]
        self.assertLess(sum(skipped.values()), len(GEN) // 20, skipped)

    def test_alnum_and_urlsafe_with_digits(self):
        """Sprint 14's passing shapes stay passing: letters with digits."""
        from pmtool import mask_rules
        for masker in ("text", "transcript"):
            kept, _ = self.rows[masker]
            bad = [cid for rows in kept.values() for cid, v, _ in rows
                   if cid.split("/")[1] in ("alnum", "urlsafe") and
                   mask_rules.random_value(v) and "://" not in cid]
            self.assertEqual(bad, [], masker)

    def test_nothing_else_kept(self):
        known = set(CAUSE_BUGS) | set(CAUSE_LIMITS)
        for masker in ("text", "transcript"):
            kept, _ = self.rows[masker]
            self.assertEqual({c: rows[:2] for c, rows in kept.items()
                              if c not in known}, {}, masker)

    @unittest.skip("not a bug: " + CAUSE_LIMITS["url-quote-or-angle"])
    def test_url_quote_or_angle(self):
        self.assertEqual(self.causes("text", {"url-quote-or-angle"}), [])


for _cause, _bug in sorted(CAUSE_BUGS.items()):
    for _m in ("text", "transcript"):
        def _t(self, _c=_cause, _mm=_m):
            self.assertEqual(self.causes(_mm, {_c}), [])
        _t.__name__ = _name("gen %s %s" % (_cause, _m))
        _t.__doc__ = "generated values kept (%s, %s masker) [bug %s, fixed " \
            "by fix-s15-masking]" % (_cause, _m, _bug)
        setattr(Generated, _t.__name__, _t)


# ------------------------------------------------------------ 3. forms

FORMS = lib.form_cases()


class NewForms(unittest.TestCase):
    """Each new form in both maskers: no probe left."""


def _form_test(cid, masker):
    def test(self):
        text, probes, _ = FORMS[cid]
        got = mask(masker, text)
        self.assertEqual([p[:6] for p in probes if p in got or
                          p[4:16] in got], [], got[:200])
    test.__doc__ = "%s (%s masker)" % (cid, masker)
    return test


for _cid, (_text, _probes, _key) in FORMS.items():
    for _m in ("text", "transcript"):
        _t = _form_test(_cid, _m)
        _t.__name__ = _name("%s %s" % (_cid, _m))
        setattr(NewForms, _t.__name__, _t)


class NamelessLimits(unittest.TestCase):
    """A value with no name or telling flag (a .pgpass line, htpasswd -b,
    keyring set, smbclient -U user%pw, ConvertTo-SecureString): only a
    provider prefix could tell. QA judgement: limits, counted."""

    def test_count(self):
        cases, v = lib.nameless_cases()
        kept = sorted(k for k, t in cases.items()
                      if v[4:16] in mask("text", t))
        self.assertEqual(len(cases), 5)
        print("\n[s15] nameless kept in task text: %d of %d (%s)" % (
            len(kept), len(cases), ", ".join(kept)))


# ------------------------------------------------------------ 4. through pm

def _sample(cause, k=2):
    kept, _ = _rows("text")
    out, seen = [], set()
    for cid, v, _ in kept.get(cause, []):
        if v in seen:
            continue
        seen.add(v)
        text = [c for c in GEN if c[0] == cid][0][1]
        out.append((text, v))
        if len(out) >= k:
            break
    return out


class ThroughPm(unittest.TestCase):
    """A sample of each bug through an agent's pm (task detail)."""

    def test_passing_forms(self):
        texts = [t for t, p, k in FORMS.values() if k is None]
        probes = [p for t, ps, k in FORMS.values() if k is None for p in ps]
        self.assertEqual(plant("\n".join(texts), probes), [])

    def test_passing_generated(self):
        kept, _ = _rows("text")
        # a value kept in any form is planted by the xfail tests: leave it
        # out everywhere (its probe would find that plant)
        bad = {v for rows in kept.values() for _, v, _ in rows}
        cases = [(t, v) for cid, t, v, a, f, n in GEN
                 if not s14.exempt(v) and v not in bad][::40]
        self.assertGreater(len(cases), 500)
        found = []
        for i in range(0, len(cases), 80):
            batch = cases[i:i + 80]
            vals = [v for _, v in batch] + [s14.json_escape(v)
                                            for _, v in batch]
            got = plant("\n".join(t for t, _ in batch), vals)
            if got:
                found.append((i, got))
        self.assertEqual(found, [])


# The read-as-code shape as QA's pass classified it (mask_rules._CALL on
# main 72e1335, before fix-s15-masking made the code test stricter): the
# values of each cause are planted whether or not they are kept now.
_QA_CALL = __import__("re").compile(
    r"(?:[A-Za-z_$][\w$]*\.)+[A-Za-z_$][\w$]*[(\[]|"
    r"[a-z_][a-z0-9_]*[(\[]|[a-z]+(?:[A-Z][a-z0-9]*)+[(\[]")


def _shaped(cause, k=2):
    """Up to ``k`` generated cases (text, value) of ``cause``'s shape."""
    from unittest import mock
    from pmtool import mask_rules
    out, seen = [], set()
    with mock.patch.object(mask_rules, "_CALL", _QA_CALL):
        for cid, text, v, aname, fname, n in GEN:
            if v in seen or s14.exempt(v) or lib.cause15(v, fname) != cause:
                continue
            seen.add(v)
            out.append((text, v))
            if len(out) >= k:
                break
    return out


def _cli_test(cause):
    def test(self):
        # fixed by fix-s15-masking: nothing of the cause is kept now, so
        # QA's own sample of kept values is empty; plant the generated
        # values of the cause's shape instead
        cases = _shaped(cause)
        self.assertTrue(cases, cause)
        self.assertEqual([plant(t, [v]) for t, v in cases],
                         [[]] * len(cases))
    test.__doc__ = "generated %s through pm" % cause
    return test


for _cause in ("letters-only", "next-assign-shape", "read-as-code",
               "url-at-word-then-slash", "url-digits-then-slash"):
    _t = _cli_test(_cause)
    _t.__name__ = _name("gen %s through pm" % _cause)
    setattr(ThroughPm, _t.__name__, _t)

for _key, _bug in FORM_BUGS.items():
    def _t(self, _k=_key):
        cases = [(t, p) for t, p, k in FORMS.values() if k == _k]
        self.assertEqual([c[0][:30] for c in cases
                          if plant(c[0], c[1])], [])
    _t.__name__ = _name("forms %s through pm" % _key)
    setattr(ThroughPm, _t.__name__, _t)


if __name__ == "__main__":
    unittest.main()
