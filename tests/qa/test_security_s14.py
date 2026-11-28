"""QA Sprint 14, security (qa-s14-hosts-security) on main:

1. argparse-errors-echo-values (leftovers-s14, merge ebb17f8): usage
   errors mask the values typed, for every (nested) subcommand of the
   parser (``pm`` and the enabled built-in plugins' commands): an unknown
   ``--flag=v`` / ``--flag v``, an unknown flag whose name says secret, an
   extra positional, an unknown subcommand, every option with choices
   (``--opt v`` and ``--opt=v``) or a type, every positional with choices;
   values: a provider key, a generated password (letters and digits, and
   with symbols), passwords cut into short pieces by ``, ( ' "`` or a
   blank, one starting with ``-``. In process (the parser and
   ``cli._fail``, never running a command) and through ``bin/pm`` as an
   agent, as a person at a terminal and with no terminal.
2. The 7 Sprint 13 masking bugs (fixed by mask-gaps-s13, merge 09c7b8d):
   tests/qa/test_security_s13.py pins their own cases (green); here new
   variants of each, in task text and the transcript masker, and through
   an agent's ``pm`` (DB rows and raw file, pm output, events).
3. An adversarial pass on the new rules with generated passwords (five
   generator alphabets, nine forms), in process and through ``pm``
   (task text, events, the DB) and through an Antigravity
   ``transcript.jsonl`` (PR #1's new parser): ``pm run start
   --transcript``, ``pm run transcript``, ``pm run finish`` (archive).
   Values the masker exempts by design (PM decision: starting with / . or
   ~, a dotted name; Sprint 13: a $ % { < template start) are skipped and
   counted.

Bugs found are expected failures naming their slug (``BUG_*``); limits are
skipped with the reason. Planted values are built at run time from
fragments (scripts/qa/s14_hosts_lib.py), never written whole in a file.
Every ``pm`` runs with a temp ``PM_DB``, ``PM_HOME`` and ``HOME`` and no
host variable but the ones a test sets.

Run: python3 -m unittest discover -s tests/qa -t . -p test_security_s14.py
Report: docs/qa/sprint-14/security.md.
"""

import json
import os
import re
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
import s14_hosts_lib as lib  # noqa: E402

# ------------------------------------------------------------ bugs (S14)

BUG_USAGE_SPLIT = "qa-bug-usage-error-echoes-split-or-dash-value"
BUG_URL_AT_SYMBOL = "qa-bug-url-password-at-then-symbol-kept"
BUG_UNQUOTED_STOP = "qa-bug-unquoted-password-with-stop-char-kept"
BUG_U0022 = "qa-bug-escaped-json-u0022-quotes-kept"
BUG_LONG_VALUE = "qa-bug-assigned-secret-over-256-chars-tail-kept"
BUG_CURL_JOINED = "qa-bug-curl-u-joined-password-kept"
BUG_WHSEC_SLASH = "qa-bug-whsec-base64-starting-with-slash-kept"
BUG_AKIA_TEXT = "qa-bug-aws-id-joined-by-underscore-in-task-text"
BUG_OVERMASK_CAMEL = "qa-bug-overmask-word-value-after-meta-name"

# Every Sprint 14 bug of this module is fixed: mask-gaps-s14, merged into
# main as 72e8d7a. qa-s15-tidy removed the 42 expectedFailure markers (all
# unexpected successes on main 72e1335; docs/qa/sprint-15/tidy.md). Bug ->
# the commit of mask-gaps-s14 that fixed it (record only):
FIXED = {
    BUG_USAGE_SPLIT: "746bbe3",     # 11 tests: usage split-* (x2), CLI
    BUG_URL_AT_SYMBOL: "bb6a0c3",   # 8: url-at-then-*, generated
    BUG_UNQUOTED_STOP: "80600d2",   # 3: generated (text, transcript, pm)
    BUG_U0022: "5c951f2",           # 3: ej-u0022-quotes
    BUG_LONG_VALUE: "80600d2",      # 4: qp-quoted-300, qp-unquoted-300
    BUG_CURL_JOINED: "3618fc4",     # 3: nm-curl-u-joined
    BUG_WHSEC_SLASH: "152f08a",     # 3: whsec-starts-with-slash
    BUG_AKIA_TEXT: "83e9924",       # 5: akia-text-underscore/-suffix
    BUG_OVERMASK_CAMEL: "becb438",  # 2: OverMaskCamelNames
}

# variant case id -> open bug (text masker; the transcript masker in
# TX_BUGS). None open.
VARIANT_BUGS = {}
TX_BUGS = dict(VARIANT_BUGS)
VARIANT_LIMITS = {
    "akia-text-lower": "a lowercased key id in prose is not a usable key "
                       "as written; identifiers (where tools lowercase "
                       "names) refuse it (QA judgement)",
}

# usage values -> bug (None: must pass). "dash-first" (a value starting
# with '-') was here too: it passes on main fc0f425 since leftovers-s15's
# usage_mask.elide in cli._fail (7937841, f3467c3), so qa-s14-report
# removed its marker (2 unexpected successes); the split-value half of
# qa-bug-usage-error-echoes-split-or-dash-value stayed open; the split-*
# values pass since mask-gaps-s14 (746bbe3), markers removed by qa-s15-tidy.
USAGE_BUGS = {}
USAGE_FIXED = {"dash-first": (BUG_USAGE_SPLIT, "7937841"),   # record only
               "split-comma": (BUG_USAGE_SPLIT, "746bbe3"),
               "split-paren": (BUG_USAGE_SPLIT, "746bbe3"),
               "split-quote": (BUG_USAGE_SPLIT, "746bbe3"),
               "split-dquote": (BUG_USAGE_SPLIT, "746bbe3"),
               "split-space": (BUG_USAGE_SPLIT, "746bbe3")}

# generated-password causes -> open bug or limit (unquoted-stop-char and
# url-at-then-symbol: fixed, see FIXED)
GEN_BUGS = {}
GEN_LIMITS = {"url-quote-or-angle": "a URL password holding an unencoded "
              "quote or < > (characters that end a URL in text): QA "
              "judgement, a limit"}


def _name(s):
    return "test_" + re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def xfail(bug):
    def deco(f):
        f = unittest.expectedFailure(f)
        f.__doc__ = (f.__doc__ or "") + " [bug %s]" % bug
        return f
    return deco


# ------------------------------------------------------------ world

W = None
_TMP = None
_ENV = None


def setUpModule():
    global W, _TMP, _ENV
    _TMP = tempfile.mkdtemp(prefix="qa-s14-sec-inproc-")
    _ENV = dict(os.environ)
    os.environ.update({"PM_DB": os.path.join(_TMP, "pm.db"),
                       "PM_HOME": os.path.join(_TMP, "home")})
    W = lib.World14(prefix="qa-s14-sec-")
    try:
        W.make_repo()
        W.pm("task", "add", "s14-sec-holder", "Holder")
    except BaseException:
        W.cleanup()
        W = None
        raise


def tearDownModule():
    os.environ.clear()
    os.environ.update(_ENV)
    shutil.rmtree(_TMP, True)
    if W is not None and not os.environ.get("QA_S14_KEEP"):
        W.cleanup()


AGENT = {"PM_AGENT": "qa-s14-hosts-security"}
_N = [0]


def plant(text, probes, how="detail", markers=AGENT):
    """An agent's pm writes ``text``: where a probe survives (DB rows by
    table.column, the DB file, pm output, pm log)."""
    _N[0] += 1
    slug = "s14-sec-%d" % _N[0]
    if how == "detail":
        W.run14(["task", "add", slug, "Plant", "--detail",
                 "Output:\n" + text + "\nend"], markers=markers)
    else:
        W.run14(["task", "add", slug, "Plant"], markers=markers)
        W.run14(["task", "update", slug, "--notes", text], markers=markers)
    shown = W.run14(["--json", "task", "show", slug])[1] + \
        W.run14(["task", "show", slug])[1] + W.run14(["--json", "log"])[1]
    found = W.where(probes)
    if s13.leaks(probes, shown):
        found.append("pm output")
    return found


# ------------------------------------------------------------ usage errors

class UsageErrorsInProcess(unittest.TestCase):
    """Every usage error of every subcommand, per planted value: no probe
    in what pm prints (stderr, and the --json error)."""

    @classmethod
    def setUpClass(cls):
        from pmtool import cli
        cls.parser = cli.build_parser([])
        cls.paths = lib.subcommand_paths(cls.parser)

    def leaks_for(self, vname, json_flag=False):
        v, probes, _ = lib.usage_values()[vname]
        bad, n = [], 0
        for cid, argv in lib.usage_argvs(self.parser, v):
            if json_flag:
                argv = argv + ["--json"]
            code, text = lib.usage_error(argv, self.parser)
            if code is None:
                continue          # parsed (nargs="*" or REMAINDER): no error
            n += 1
            self.assertEqual(code, 2, (cid, text[:200]))
            if s13.leaks(probes, text):
                bad.append(cid)
        self.assertGreater(n, 400)
        return bad

    def test_parser_tree_size(self):
        self.assertGreater(len(self.paths), 120)
        names = {" ".join(p) for p, _ in self.paths}
        for want in ("task add", "squad add", "plugin add", "run start",
                     "request close", "model set-key", "milestone add"):
            self.assertIn(want, names)


for _vname in lib.usage_values():
    for _json in (False, True):
        def _t(self, _v=_vname, _j=_json):
            self.assertEqual(self.leaks_for(_v, _j), [])
        _t.__name__ = _name("usage %s%s" % (_vname, " json" if _json
                                             else ""))
        _t.__doc__ = "usage errors carrying a %s value%s" % (
            _vname, " (--json)" if _json else "")
        if _vname in USAGE_BUGS:
            _t = xfail(USAGE_BUGS[_vname])(_t)
        setattr(UsageErrorsInProcess, _t.__name__, _t)


class UsageErrorsShortSecretFlag(unittest.TestCase):
    """A flag whose name says secret hides even a short value."""

    def test_short_values(self):
        from pmtool import cli
        parser = cli.build_parser([])
        for i, v in enumerate(("Xy7#kq9z", "hunter22", "a1b2c3d4",
                               lib.rand("s14/short", 8))):
            for argv in (["task", "add", "a", "b", "--db-password", v],
                         ["squad", "add", "s", "--api-token=" + v],
                         ["task", "list", "--client-secret", v]):
                with self.subTest(i=i, argv=argv[:3]):
                    code, text = lib.usage_error(argv, parser)
                    self.assertEqual(code, 2)
                    self.assertNotIn(v, text)
                    self.assertIn("[masked]", text)


class UsageErrorsCli(unittest.TestCase):
    """A sample through bin/pm: as an agent (each marker), as a person at
    a terminal, and with no terminal and no marker."""

    CASES = (["squad", "add", "s14x", "--scope", "x/**", "--lead-sesion"],
             ["task", "list", "--status"], ["task", "add", "a", "b",
                                            "--priority"],
             ["request", "list", "--limit"],
             ["plugin", "add", "/tmp/qa-s14-none", "--yess"],
             ["run", "finish", "x", "--outcome"])

    def check(self, markers, **kw):
        for vname in ("provider-key", "generated-24", "symbols-20"):
            v, probes, _ = lib.usage_values()[vname]
            for base in self.CASES:
                for j in ([], ["--json"]):
                    with self.subTest(v=vname, argv=base[:2], json=bool(j)):
                        code, out, err = W.run14(base + [v] + j,
                                                 markers=markers, **kw)
                        self.assertEqual(code, 2, out + err)
                        self.assertFalse(s13.leaks(probes, out + err),
                                         (out + err)[:300])
                        if j and not kw.get("pty"):
                            self.assertIn("[masked]",
                                          json.loads(out)["error"])

    def test_as_agent_each_marker(self):
        for m in lib.MARKERS:
            self.check({m: lib.REAL_VALUE[m]})

    def test_as_person_at_terminal(self):
        self.check({}, pty=True)

    def test_no_terminal_no_marker(self):
        self.check({})

    def test_model_set_key_extra_argument(self):
        # set-key takes the extra words (REMAINDER) to refuse them itself
        k, probes = lib.make("sk-ant", "s14/set-key-extra")
        code, out, err = W.run14(["model", "set-key", "nosuch", k],
                                 markers=AGENT)
        self.assertEqual(code, 2)
        self.assertFalse(s13.leaks(probes, out + err))
        self.assertEqual(W.where(probes), [])

    # qa-bug-usage-error-echoes-split-or-dash-value: fixed (746bbe3)
    def test_split_value_through_cli(self):
        v, pieces = lib.split_password("cli-usage-split", ",")
        code, out, err = W.run14(["squad", "add", "s14y", "--scope", "x/**",
                                  "--lead-sesion", v], markers=AGENT)
        self.assertEqual(code, 2)
        self.assertFalse(s13.leaks([v], out + err), err)


# ------------------------------------------------------------ S13 variants

VCASES = {c["id"]: c for c in lib.variant_cases()}


class S13VariantsText(unittest.TestCase):
    """New variants of the 7 Sprint 13 bugs, task-text masker."""


class S13VariantsTranscript(unittest.TestCase):
    """The same variants, transcript masker."""


def _variant_test(cid, masker):
    def test(self):
        c = VCASES[cid]
        got, leaked, _ = s13.run_text_case(c, masker)
        self.assertEqual(leaked, [], "%s: left in %r" % (cid, got[:200]))
    test.__doc__ = "%s (re-test of %s)%s" % (
        cid, VCASES[cid]["bug"], ": " + VCASES[cid]["note"]
        if VCASES[cid]["note"] else "")
    return test


for _cid in VCASES:
    for _cls, _masker, _bugs in ((S13VariantsText, "text", VARIANT_BUGS),
                                 (S13VariantsTranscript, "transcript",
                                  TX_BUGS)):
        _t = _variant_test(_cid, _masker)
        _t.__name__ = _name(_cid)
        if _cid in VARIANT_LIMITS:
            _t = unittest.skip("not a bug: " + VARIANT_LIMITS[_cid])(_t)
        elif _cid in _bugs:
            _t = xfail(_bugs[_cid])(_t)
        setattr(_cls, _t.__name__, _t)
del _cls


class S13VariantsIdentifiers(unittest.TestCase):
    """qa-bug-aws-id-joined-in-identifier variants: check_identifier and
    check_session_id, and through pm (slug, label, lead session)."""

    def test_in_process(self):
        from pmtool import text_mask
        for cid, v, exp in lib.identifier_cases():
            for fn in (text_mask.check_identifier,
                       text_mask.check_session_id):
                with self.subTest(cid, fn=fn.__name__):
                    try:
                        fn("x", v)
                        got = "accepted"
                    except ValueError as e:
                        got = "refused"
                        self.assertNotIn(v[4:16], str(e))
                    self.assertEqual(got, exp)

    def test_through_pm(self):
        W.pm("squad", "add", "s14ls", "--scope", "ls/**")
        for cid, v, exp in lib.identifier_cases():
            if exp != "refused":
                continue
            with self.subTest(cid):
                W.run14(["task", "add", v, "Joined slug"], markers=AGENT)
                W.run14(["task", "add", "s14-l-" + cid, "Joined label",
                         "--label", v], markers=AGENT)
                W.run14(["squad", "update", "s14ls", "--lead-session", v],
                        markers=AGENT)
                self.assertEqual(W.where([v[-12:]]), [])


class S13VariantsCli(unittest.TestCase):
    """One variant per Sprint 13 bug through an agent's pm task add/update
    (DB rows and file, pm output, pm log)."""


for _cid, _how in (("ej-capital-name", "detail"), ("ej-log-line", "notes"),
                   ("ej-escaped-quote-in-value", "detail"),
                   ("url-ipv6-zone", "detail"),
                   ("url-empty-user-hash", "notes"),
                   ("qp-many-stops", "detail"), ("qp-escaped-dq", "notes"),
                   ("nm-PASSWORD_2", "detail"),
                   ("nm-netrc-multiline", "notes"),
                   ("cc-1f", "detail"), ("cc-9f", "notes"),
                   ("cc-in-url-password", "detail"),
                   ("whsec-padded", "detail"),
                   ("ej-u0022-quotes", "detail"),
                   ("url-at-then-bang", "detail"),
                   ("qp-unquoted-300", "notes"),
                   ("nm-curl-u-joined", "detail"),
                   ("whsec-starts-with-slash", "detail"),
                   ("akia-text-underscore", "detail")):
    def _t(self, _c=_cid, _h=_how):
        c = VCASES[_c]
        self.assertEqual(plant(c["text"], c["probes"], _h), [], _c)
    _t.__name__ = _name(_cid + " " + _how)
    _t.__doc__ = "%s through pm (%s)" % (_cid, VCASES[_cid]["bug"])
    if _cid in VARIANT_BUGS:
        _t = xfail(VARIANT_BUGS[_cid])(_t)
    setattr(S13VariantsCli, _t.__name__, _t)


class OverMaskCamelNames(unittest.TestCase):
    """Found by the regression run of tests/qa/test_security_s12.py
    (keep-camel-word-value fails on main 8606b5e): since mask-gaps-s13 a
    camelCase word after the secret word makes a name (passwordValue), so
    passwordPolicy: <a CamelCase word with digits> is masked; the meta word
    (Policy, Lifetime, Hint) only excuses hex and UUID values (snake_case
    names too: password_policy:). A word value under 12 characters is kept
    (secretRotation: Every30Days)."""

    P, T = lib._PW, "tok" + "en"
    KEEP = {"s12-case": P + "Policy: MinLength12Chars",
            "token-lifetime": T + "Lifetime: OneHour3600s",
            "password-hint": P + "Hint: FirstPet2Name",
            "snake-policy": P + "_policy: MinLength12Chars"}
    def _kept(self, text):
        from pmtool import text_mask
        return text_mask.mask_text(text) == text

    # qa-bug-overmask-word-value-after-meta-name: fixed (becb438, 72e8d7a)
    def test_camel_meta_names_kept(self):
        self.assertEqual([k for k, t in self.KEEP.items()
                          if not self._kept(t)], [])

    def test_through_pm(self):
        text = "\n".join(self.KEEP.values())
        W.run14(["task", "add", "s14-overmask-camel", "Keep", "--detail",
                 text], markers=AGENT)
        got = json.loads(W.run14(["--json", "task", "show",
                                  "s14-overmask-camel"])[1])["detail"]
        self.assertEqual(got, text)


# ------------------------------------------------------------ adversarial

GEN = lib.gen_cases()


def _gen_rows(masker):
    """``{(form, alphabet): [(id, value, cause) kept]}`` and the skipped
    (exempt) count."""
    from pmtool import text_mask, transcript_mask
    kept, skipped = {}, 0
    for cid, text, v, aname, fname in GEN:
        if lib.exempt(v):
            skipped += 1
            continue
        got = text_mask.mask_text(text) if masker == "text" else \
            str(transcript_mask.mask(text))
        if lib.full_leak(v, got) or lib.longest_kept(v, got, 10):
            kept.setdefault((fname, aname), []).append(
                (cid, v, lib.cause(v, fname)))
    return kept, skipped


class Adversarial(unittest.TestCase):
    """Generated passwords (40 per alphabet) in every form; no value may
    keep 10 characters in a row (or its whole). Exempt values skipped."""

    @classmethod
    def setUpClass(cls):
        cls.rows = {m: _gen_rows(m) for m in ("text", "transcript")}

    def by_cause(self, masker, causes):
        kept, _ = self.rows[masker]
        return sorted(cid for rows in kept.values() for cid, _, c in rows
                      if c in causes)

    def test_exempt_counted(self):
        _, skipped = self.rows["text"]
        self.assertLess(skipped, len(GEN) // 4, "too many exempt values")

    def test_quoted_and_json_forms(self):
        for masker in ("text", "transcript"):
            kept, _ = self.rows[masker]
            bad = [cid for (f, a), rows in kept.items()
                   if f in ("env-dq", "env-sq", "yaml-dq", "json")
                   for cid, _, _ in rows]
            self.assertEqual(bad, [], masker)

    def test_letters_digits_base64_urlsafe(self):
        for masker in ("text", "transcript"):
            kept, _ = self.rows[masker]
            bad = [cid for (f, a), rows in kept.items()
                   if a in ("alnum", "base64", "urlsafe")
                   for cid, _, _ in rows]
            self.assertEqual(bad, [], masker)

    def test_nothing_else_kept(self):
        known = set(GEN_BUGS) | set(GEN_LIMITS)
        for masker in ("text", "transcript"):
            kept, _ = self.rows[masker]
            bad = [cid for rows in kept.values() for cid, _, c in rows
                   if c not in known]
            self.assertEqual(bad, [], masker)

    # qa-bug-unquoted-password-with-stop-char-kept: fixed (80600d2)
    def test_unquoted_stop_char_text(self):
        self.assertEqual(self.by_cause("text", {"unquoted-stop-char"}), [])

    def test_unquoted_stop_char_transcript(self):
        self.assertEqual(self.by_cause("transcript", {"unquoted-stop-char"}),
                         [])

    # qa-bug-url-password-at-then-symbol-kept: fixed (bb6a0c3)
    def test_url_at_then_symbol(self):
        self.assertEqual(self.by_cause("text", {"url-at-then-symbol"}) +
                         self.by_cause("transcript", {"url-at-then-symbol"}),
                         [])

    @unittest.skip("not a bug: " + GEN_LIMITS["url-quote-or-angle"])
    def test_url_quote_or_angle(self):
        self.assertEqual(self.by_cause("text", {"url-quote-or-angle"}), [])


def _passing_gen(limit=None):
    """Generated cases the masker handles (quoted forms, JSON, letters
    and digits): ``[(text, value)]``."""
    kept, _ = _gen_rows("text")
    bad = {cid for rows in kept.values() for cid, _, _ in rows}
    out = [(text, v) for cid, text, v, a, f in GEN
           if not lib.exempt(v) and cid not in bad]
    return out[:limit] if limit else out


class AdversarialCli(unittest.TestCase):
    """The generated passwords the masker handles, through an agent's pm
    (one task per 60): never in the DB, pm output or pm log in full."""

    def test_through_pm(self):
        cases = _passing_gen()
        self.assertGreater(len(cases), 1000)
        bad = []
        for i in range(0, len(cases), 60):
            batch = cases[i:i + 60]
            text = "\n".join(t for t, _ in batch)
            vals = [v for _, v in batch] + [lib.json_escape(v)
                                            for _, v in batch]
            found = plant(text, vals, "detail" if i % 120 else "notes")
            if found:
                bad.append((i, found))
        self.assertEqual(bad, [])

    # qa-bug-unquoted-password-with-stop-char-kept: fixed (80600d2)
    def test_unquoted_stop_char_through_pm(self):
        v = lib.rand("s14/cli-stop-a", 9) + "&" + lib.rand("s14/cli-stop-b",
                                                           10)
        self.assertEqual(plant("DB_" + lib._PW.upper() + "=" + v, [v]), [])


# ------------------------------------------------------------ Antigravity

class AntigravityTranscript(unittest.TestCase):
    """PR #1's transcript.jsonl parser: planted values in every step shape,
    through pm run start --transcript / run transcript / run finish (the
    archive): never in pm output, the DB or the archive file."""

    @classmethod
    def setUpClass(cls):
        cls.texts, cls.probes = [], []
        for variant in ("sk-ant", "ghp", "github-pat", "xoxb", "auth-header",
                        "json-password", "env-password", "url-userpass",
                        "aws-ini", "stripe", "glpat", "jwt", "pem-rsa"):
            t, p = lib.make(variant, "s14/agy/" + variant)
            cls.texts.append(t)
            cls.probes += p
        for c in ("ej-capital-name", "url-ipv6-zone", "qp-many-stops",
                  "nm-PASSWORD_2", "cc-1f", "whsec-padded"):
            cls.texts.append(VCASES[c]["text"])
            cls.probes += VCASES[c]["probes"]
        for text, v in _passing_gen(36):
            cls.texts.append(text)
            cls.probes.append(v)
        cls.src = os.path.join(W.userhome, ".gemini", "antigravity", "brain",
                               "conv-s14", ".system_generated", "logs")
        cls.path = lib.agy_transcript(os.path.join(cls.src,
                                                   "transcript.jsonl"),
                                      cls.texts)
        W.pm("task", "add", "s14-agy", "Antigravity run")
        W.run14(["run", "start", "s14-agy", "--model", "gemini",
                 "--transcript", cls.path], markers={"ANTIGRAVITY_AGENT": "1"})
        cls.live = W.run14(["--json", "run", "transcript", "s14-agy"],
                           markers={"ANTIGRAVITY_AGENT": "1"})
        cls.live_text = W.run14(["run", "transcript", "s14-agy"],
                                markers={"ANTIGRAVITY_AGENT": "1"})
        cls.fin = W.run14(["--json", "run", "finish", "s14-agy", "--outcome",
                           "ok", "--verdict", "done"],
                          markers={"ANTIGRAVITY_AGENT": "1"})
        cls.archived = W.run14(["--json", "run", "transcript", "s14-agy"],
                               markers={"ANTIGRAVITY_AGENT": "1"})

    def test_parsed(self):
        self.assertEqual(self.live[0], 0, self.live[2])
        page = json.loads(self.live[1])
        items = page.get("items") or page.get("page", {}).get("items") or []
        self.assertGreater(len(items), len(self.texts) // 2,
                           str(page)[:300])
        self.assertEqual(self.fin[0], 0, self.fin[2])

    def test_no_probe_in_pm_output(self):
        for label, res in (("live json", self.live),
                           ("live text", self.live_text),
                           ("finish", self.fin),
                           ("archived json", self.archived)):
            with self.subTest(label):
                self.assertEqual(s13.leaks(self.probes, res[1] + res[2]), [])

    def test_no_probe_in_db_or_archive(self):
        self.assertEqual(W.where(self.probes), [])
        self.assertEqual(W.files_with(self.probes, skip=(self.src,)), [])

    def test_archive_exists(self):
        def archives(o):
            if isinstance(o, dict):
                for k, v in o.items():
                    if k == "archive" and isinstance(v, dict):
                        yield v
                    else:
                        yield from archives(v)
            elif isinstance(o, list):
                for v in o:
                    yield from archives(v)
        found = list(archives(json.loads(self.fin[1])))
        self.assertTrue(found, self.fin[1][:400])
        self.assertGreater(found[0].get("items", 0), len(self.texts) // 2)


if __name__ == "__main__":
    unittest.main()
