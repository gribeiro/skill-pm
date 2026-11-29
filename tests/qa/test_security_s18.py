"""QA Sprint 18 security (qa-s18-security): secret masking round 7,
adversarial, on main after fix-s15-masking (edcd16c, "a value after a
secret's name is masked unless plainly not a secret") and the leftovers
round (8d6bade).

1. Forms (``Forms``): new provider key shapes, encodings, multi-line PEM
   variants, values split across lines, URL passwords, separators and
   quoting, invisible and look-alike characters, names
   (s18_security_lib.form_cases), through both maskers. ``control`` forms
   (fixed in earlier rounds) must stay masked; ``limit`` forms (out of
   reach by docs/storage.md, "What masking can't catch") are skipped and
   counted.
2. Generated (``Generated``): Sprint 15's generator with fresh seeds (the
   fix was tuned on Sprint 15's seeds), kept values by cause.
3. Over-masking (``KeepText``): ordinary text byte for byte.
4. New surfaces of Sprints 18, 19 and 24 (``Surfaces``), every one through
   ``bin/pm`` with the role it is written by (the user at no terminal, the
   PM, a squad lead, the roadmap's product owner run with a fake
   ``claude``), read back through ``pm`` and our own board server:
   roadmap vision, dialogue, questions, answers, goals and the PM's ack
   note; the product owner run's output and failure; squad messages,
   questions and answers, ``pm squad thread``/``threads``; request wait
   lines; Insights findings; error and usage messages. A sample of each
   new miss is stored through the roadmap dialogue (``ThroughPm``).

Bugs found are expected failures naming their slug (``BUG_*``). Planted
values are built at run time from fragments (s11_secrets_lib.rand/make),
never written whole in a file. Every ``pm`` runs with a temp ``PM_DB``,
``PM_HOME`` and ``HOME``, ``PM_SECRETS=file``; the board server is our own
on port 0; no model is called.

Run: python3 -m unittest tests.qa.test_security_s18
Report: docs/qa/sprint-18/security.md.
"""

import collections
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

import s11_secrets_lib as s11  # noqa: E402
import s14_hosts_lib as s14  # noqa: E402
import s15_cli_lib as s15  # noqa: E402
import s18_security_lib as lib  # noqa: E402

# ------------------------------------------------------------ bugs (S18)

BUG_PREFIX = "qa-bug-provider-key-prefixes-unknown"
# (slugs are at most 48 characters: pm cut three of them)
BUG_NAMES = "qa-bug-secret-names-subscription-key-passcode-se"
BUG_WRAP = "qa-bug-secret-continued-on-next-line-kept"
BUG_PEM = "qa-bug-key-body-lines-with-prefix-kept"
BUG_URL = "qa-bug-url-password-before-markdown-brace-semico"
BUG_SEP = "qa-bug-password-separators-arrow-qeq-set-kept"
BUG_GEN = "qa-bug-generated-value-read-as-regex-or-empty-qu"
BUG_DETAIL = "qa-bug-run-failure-detail-masked-whole"

# form id -> bug; masker: None = both, else only that one fails
FORM_BUGS = {}
for _c in lib.form_cases():
    if _c["expect"] != "masked":
        continue
    if _c["group"] == "provider" and _c["id"].startswith("bare-"):
        FORM_BUGS[_c["id"]] = (BUG_PREFIX, None)
FORM_BUGS.update({
    "header-ocp-apim-subscription-key": (BUG_NAMES, None),
    "header-x-functions-key": (BUG_NAMES, "text"),
    "sep-passcode-name": (BUG_NAMES, None),
    "sep-totp-seed": (BUG_NAMES, None),
    "quoted-printable-soft-break": (BUG_WRAP, None),
    "wrapped-jwt-76": (BUG_WRAP, None),
    "wrapped-sk-ant-40": (BUG_WRAP, None),
    "wrapped-ghp-20": (BUG_WRAP, None),
    "env-quoted-across-lines": (BUG_WRAP, None),
    "yaml-block-two-lines": (BUG_WRAP, None),
    "pem-cat-n-no-begin": (BUG_PEM, None),
    "pem-comment-prefixed-no-begin": (BUG_PEM, None),
    "pem-blockquote-no-begin": (BUG_PEM, None),
    "url-markdown-bold": (BUG_URL, None),
    "url-markdown-strike": (BUG_URL, None),
    "url-brace-end": (BUG_URL, None),
    "url-inside-query-amp": (BUG_URL, None),
    "url-semicolon-then-word": (BUG_URL, None),
    "url-exclamation-then-word": (BUG_URL, None),
    "urlencoded-url-in-query": (BUG_URL, None),
    "sep-r-arrow": (BUG_SEP, None),
    "sep-makefile-qeq": (BUG_SEP, None),
    "sep-makefile-pluseq": (BUG_SEP, None),
    "sep-ruby-or-eq": (BUG_SEP, None),
    "sep-js-nullish-eq": (BUG_SEP, None),
    "sep-fish-set-gx": (BUG_SEP, None),
    "sep-csh-setenv": (BUG_SEP, None),
    "sep-smart-quoted-name": (BUG_SEP, None),
    "sep-xml-entry-key": (BUG_SEP, None),
    "sep-sql-set-password": (BUG_SEP, None),
})
# a generated value of a cause (s15_cli_lib.cause15) kept on main
GEN_BUGS = {"read-as-regex": BUG_GEN, "quote-or-bracket-start": BUG_GEN}
GEN_LIMITS = {"url-quote-or-angle": "a URL password holding an unencoded "
              "quote or < > (Sprint 14 QA judgement, docs/storage.md limit)",
              # qa-s18-followup: the limit round 8's fix documents
              # (tests/test_mask_generated_causes.py quoted_under_12)
              "quoted-under-12": "a value opening with a quote (after up to "
              "two r/b/u/f prefix letters) whose quotes hold under 12 "
              "characters (docs/storage.md limit, round 8's fix)"}


def _name(s):
    return "test_" + re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


# Fixed on main and re-tested by qa-s18-report (main b1052dd): their tests
# are plain tests now (all eight fixed in masking-judge-every-token, 99d859d).
FIXED = {BUG_PREFIX, BUG_NAMES, BUG_WRAP, BUG_PEM, BUG_URL, BUG_SEP, BUG_GEN,
         BUG_DETAIL}


def xfail(bug):
    def deco(f):
        if bug in FIXED:
            f.__doc__ = (f.__doc__ or "") + " [fixed bug %s]" % bug
            return f
        f = unittest.expectedFailure(f)
        f.__doc__ = (f.__doc__ or "") + " [bug %s]" % bug
        return f
    return deco


mask = lib.mask

# ------------------------------------------------------------ module world

_TMP = None
_ENV = None


def setUpModule():
    global _TMP, _ENV
    _TMP = tempfile.mkdtemp(prefix="qa-s18-sec-inproc-")
    _ENV = dict(os.environ)
    os.environ.update({"PM_DB": os.path.join(_TMP, "pm.db"),
                       "PM_HOME": os.path.join(_TMP, "home"),
                       "HOME": os.path.join(_TMP, "userhome"),
                       "PM_SECRETS": "file"})
    s15.refuse_real(os.environ["PM_DB"])
    s15.refuse_real(os.environ["PM_HOME"])


def tearDownModule():
    os.environ.clear()
    os.environ.update(_ENV)
    shutil.rmtree(_TMP, True)


# ------------------------------------------------------------ 1. forms

FORMS = {c["id"]: c for c in lib.form_cases()}


class Forms(unittest.TestCase):
    """Each form through both maskers: no 10 characters of a probe left
    (as stored, or as a reader sees it)."""

    def test_counts(self):
        n = collections.Counter(c["expect"] for c in FORMS.values())
        groups = collections.Counter(c["group"] for c in FORMS.values())
        self.assertGreaterEqual(len(FORMS), 130)
        print("\n[s18] forms: %s; groups: %s" % (dict(n), dict(groups)))


def _form_test(cid, masker):
    c = FORMS[cid]

    def test(self):
        if c["expect"] == "limit":
            self.skipTest("limit: " + c["note"])
        got = mask(masker, c["text"])
        self.assertEqual(lib.kept(c["probes"], got), [], got[:300])
    test.__doc__ = "%s, %s (%s masker)" % (c["group"], cid, masker)
    bug = FORM_BUGS.get(cid)
    if bug and bug[1] in (None, masker):
        test = xfail(bug[0])(test)
    return test


for _cid in FORMS:
    for _m in ("text", "transcript"):
        _t = _form_test(_cid, _m)
        _t.__name__ = _name("%s %s" % (_cid, _m))
        setattr(Forms, _t.__name__, _t)


class Limits(unittest.TestCase):
    def test_limits_counted(self):
        """The documented limits: how many of them the maskers keep (not
        failed: docs/storage.md)."""
        rows = [(cid, any(lib.kept(c["probes"], mask(m, c["text"]))
                          for m in ("text", "transcript")))
                for cid, c in FORMS.items() if c["expect"] == "limit"]
        self.assertGreaterEqual(len(rows), 5)
        print("\n[s18] limits kept: %d of %d (%s)" % (
            sum(k for _, k in rows), len(rows),
            ", ".join(cid for cid, k in rows if k)))


# ------------------------------------------------------------ 2. generated

GEN = lib.gen_cases18()


def _gen_rows(masker):
    kept = collections.defaultdict(list)
    skipped = collections.Counter()
    for cid, text, v, aname, fname, n in GEN:
        why = s14.exempt(v)
        if why:
            skipped[why.split(" (")[0]] += 1
            continue
        if s15.kept15(v, mask(masker, text)):
            kept[lib.cause18(v, fname)].append((cid, v))
    return kept, skipped


class Generated(unittest.TestCase):
    """Sprint 15's generator with fresh seeds (s18/...): 5 alphabets x 9
    forms x 120 values at 12, 16, 20 and 28 characters."""

    @classmethod
    def setUpClass(cls):
        cls.rows = {m: _gen_rows(m) for m in ("text", "transcript")}

    def values(self, masker, causes):
        kept, _ = self.rows[masker]
        return sorted({v for c in causes for _, v in kept.get(c, [])})

    def test_sample_size(self):
        self.assertGreater(len(GEN), 20000)
        vals = {v for _, _, v, _, _, _ in GEN if not s14.exempt(v)}
        kept, skipped = self.rows["text"]
        kv = {v for c, rows in kept.items() if c not in GEN_LIMITS
              for _, v in rows}
        print("\n[s18] generated: %d cases, %d values (exempt %s); text "
              "masker keeps %d values (%s); limits %d" % (
                  len(GEN), len(vals), dict(skipped), len(kv),
                  {c: len(r) for c, r in kept.items()},
                  sum(len(kept.get(c, [])) for c in GEN_LIMITS)))
        self.assertGreater(len(vals), 2000)

    def test_nothing_else_kept(self):
        known = set(GEN_BUGS) | set(GEN_LIMITS)
        for m in ("text", "transcript"):
            kept, _ = self.rows[m]
            self.assertEqual({c: r[:2] for c, r in kept.items()
                              if c not in known}, {}, m)

    @unittest.skip("not a bug: " + GEN_LIMITS["url-quote-or-angle"])
    def test_url_quote_or_angle(self):
        self.assertEqual(self.values("text", {"url-quote-or-angle"}), [])

    @unittest.skip("not a bug: " + GEN_LIMITS["quoted-under-12"])
    def test_quoted_under_12(self):
        self.assertEqual(self.values("text", {"quoted-under-12"}), [])


for _cause, _bug in sorted(GEN_BUGS.items()):
    for _m in ("text", "transcript"):
        def _t(self, _c=_cause, _mm=_m):
            self.assertEqual(self.values(_mm, {_c}), [])
        _t.__name__ = _name("gen %s %s" % (_cause, _m))
        _t.__doc__ = "generated values kept (%s, %s masker)" % (_cause, _m)
        setattr(Generated, _t.__name__, xfail(_bug)(_t))


# Round 8 (qa-s18-report, main b1052dd): the same generator with six fresh
# seed prefixes the fix of round 7 never saw. Round 7's own seed keeps
# nothing now; these keep 12 of 14,103 values (limits out), all of the
# full-ASCII alphabet, by six causes (read-as-code, next-assign-shape,
# unquoted-trimmed, quote-or-bracket-start, read-as-regex,
# url-at-word-then-slash): the round 7 rate (0.085 %) again.
# (The url-at-word-then-slash one, from s18r8/a, holds a quote: cause15
# misfiled it; lib.cause18 files it under url-quote-or-angle.)
# Fixed on main (cffde17); re-tested by qa-s18-followup: 1 of 14,103 values
# kept, the documented quoted-under-12 limit (s18r8/f), nothing else.
BUG_GEN8 = "qa-bug-generated-full-ascii-values-kept-round-8"
FIXED.add(BUG_GEN8)
GEN8_SEEDS = ("s18r8/a", "s18r8/b", "s18r8/c", "s18r8/d", "s18r8/e", "s18r8/f")
# qa-s18-followup: six seed prefixes nobody used before (not the fix's
# r9final/..., not QA's s18/adv or s18r8/...)
GEN9_SEEDS = ("qa19fu/a", "qa19fu/b", "qa19fu/c", "qa19fu/d", "qa19fu/e",
              "qa19fu/f")


def _kept_by_cause(seeds, masker="text"):
    kept = collections.defaultdict(set)
    values = set()
    for seed in seeds:
        for cid, text, v, aname, fname, n in lib.gen_cases18(seed=seed):
            if s14.exempt(v):
                continue
            values.add(v)
            if s15.kept15(v, mask(masker, text)):
                kept[lib.cause18(v, fname)].add(v)
    return kept, values


class GeneratedRound8(unittest.TestCase):
    """Round 8's seeds, the text masker (what is stored)."""

    seeds = GEN8_SEEDS
    label = "round 8"

    @classmethod
    def setUpClass(cls):
        cls.kept, cls.values = _kept_by_cause(cls.seeds)
        print("\n[s18] %s: %d values, kept %s" % (
            cls.label, len(cls.values),
            {c: len(s) for c, s in cls.kept.items()}))

    def test_sample_size(self):
        self.assertGreater(len(self.values), 14000)

    @xfail(BUG_GEN8)
    def test_no_generated_value_kept(self):
        self.assertEqual(sorted(c for c in self.kept if c not in GEN_LIMITS), [])


class GeneratedFollowup(GeneratedRound8):
    """qa-s18-followup: six fresh seed prefixes (GEN9_SEEDS)."""

    seeds = GEN9_SEEDS
    label = "follow-up (fresh seeds)"


class Cause18(unittest.TestCase):
    """QA's classifier: the limit as round 8's fix defines it, and URL
    passwords holding a quote filed under the limit."""

    def test_quoted_under_12_as_the_product_defines_it(self):
        q = lib.quoted_under_12
        self.assertTrue(q('"' + "XTv9kCBhGd" + '"'))
        self.assertTrue(q("Br\"D*fVZ:51\""))
        self.assertTrue(q("rb'abc'x"))
        self.assertFalse(q("'!6l-c%4F*Yv"))
        self.assertFalse(q('"' + s11.rand("q12", 14) + '"'))
        self.assertFalse(q("rbu'abc'"))            # three prefix letters

    def test_url_quote_before_at_word(self):
        v = "ogJ@x?" + '"' + "-2;EQ"            # round 8's URL value
        self.assertEqual(s15.cause15(v, "url"), "url-at-word-then-slash")
        self.assertEqual(lib.cause18(v, "url"), "url-quote-or-angle")
        self.assertEqual(lib.cause18("ogJ@x?-2;EQ", "url"),
                         "url-at-word-then-slash")


# ------------------------------------------------------------ 3. keep

KEEP = lib.keep_cases()
# The transcript masker masks any value after a secret's name that is not
# safe (pmtool/transcript_mask.py: "it errs on the side of masking"); it
# masks what is shown, the log is unchanged. Recorded, not filed.
TX_MASKS_BY_DESIGN = {"short-sha-after-name", "secret-id-uuid",
                      "env-settings", "placeholders", "camel-words"}


class KeepText(unittest.TestCase):
    """Ordinary text: byte for byte in task text (stored for good)."""


def _keep_test(cid, masker):
    def test(self):
        if masker == "transcript" and cid in TX_MASKS_BY_DESIGN:
            self.skipTest("the transcript masker masks a value after a "
                          "secret's name by design (shown, not stored)")
        self.assertEqual(mask(masker, KEEP[cid]), KEEP[cid])
    test.__doc__ = "keep %s (%s masker)" % (cid, masker)
    return test


for _cid in KEEP:
    for _m in ("text", "transcript"):
        _t = _keep_test(_cid, _m)
        _t.__name__ = _name("keep %s %s" % (_cid, _m))
        setattr(KeepText, _t.__name__, _t)


class FailureDetail(unittest.TestCase):
    """A run's failure detail (the request assistant's and the product
    owner's: ``exit_line`` then the last 20 lines of stderr, masked as one
    text with ``inside=None``)."""

    def detail(self, tail_lines):
        from pmtool import transcript_mask
        lines, body = lib.pem("detail", "RSA ", 30)
        d = "exit status 3\n" + "\n".join(lines[-tail_lines:])
        return str(transcript_mask.mask(d, inside=None)), body

    def test_no_key_left(self):
        got, body = self.detail(20)
        self.assertEqual(lib.kept(lib.body_probes(body), got), [])

    @xfail(BUG_DETAIL)
    def test_exit_line_kept_when_tail_starts_inside_a_key(self):
        got, _ = self.detail(20)
        self.assertTrue(got.startswith("exit status 3\n"), got[:80])

    @xfail(BUG_DETAIL)
    def test_exit_line_kept_when_tail_has_the_begin_line(self):
        got, _ = self.detail(32)
        self.assertTrue(got.startswith("exit status 3\n"), got[:80])


# ------------------------------------------------------------ 4. surfaces

def bundle(tag):
    """``(text, probes)``: forms every earlier round fixed (an Anthropic
    key, a GitHub token, a whole RSA key block, a generated password
    after its name, a URL password, a JWT, an AWS key id)."""
    parts, probes = [], []
    for v in ("sk-ant", "ghp", "jwt", "akia"):
        t, p = s11.make(v, "s18/surf/%s/%s" % (tag, v))
        parts.append(t)
        probes += p
    lines, body = lib.pem("surf/" + tag, "RSA ", 6)    # fits a 2,000 goal
    parts.append("\n".join(lines))
    probes += lib.body_probes(body)
    p = lib.pw("surf/" + tag, 22)
    parts.append("DB_" + lib.UPW + "=" + p)
    probes.append(p)
    u = lib.r("surf/url/" + tag, 20)
    parts.append("postgres://app:" + u + "@db.internal:5432/app")
    probes.append(u)
    return "Pasted output:\n" + "\n".join(parts) + "\nend", probes


def one_key(tag):
    k, p = s11.make("sk-ant", "s18/one/" + tag)
    return "rotate " + k, p


RAW_LOGS = (".jsonl", ".err", ".log")


class Surfaces(unittest.TestCase):
    """Everything written on the new surfaces, then every place it can be
    read: DB rows and files, files under the pm home and the temp HOME
    (raw run logs aside: they are transcripts, masked when shown), every
    ``pm`` output, our own board's API and page."""

    W = None
    P = {}        # surface -> probes
    OUT = {}      # surface -> [(label, text)] read back

    @classmethod
    def setUpClass(cls):
        cls.W = lib.World18()
        try:
            cls.W.make_repo()
            cls._plant()
        except BaseException:
            cls.W.cleanup()
            cls.W = None
            raise

    @classmethod
    def tearDownClass(cls):
        if cls.W is not None:
            cls.W.cleanup()

    # ---- planting
    @classmethod
    def _p(cls, surface, tag=None):
        text, probes = bundle(tag or surface)
        cls.P[surface] = probes
        return text

    @classmethod
    def _k(cls, surface):
        """One key in a short text (questions: 300, options: 200)."""
        text, probes = one_key(surface)
        cls.P[surface] = probes
        return text + "?"

    @classmethod
    def _plant(cls):
        W, pm = cls.W, cls.W.pm18
        pm("project", "set", "--base", "main", "--test-cmd", "true",
           mark=lib.AGENT_MARK)
        pm("sprint", "add", "Sprint 19", mark=lib.AGENT_MARK)
        pm("sprint", "start", "Sprint 19", mark=lib.AGENT_MARK)
        # roadmap: the vision by you at no terminal (stored as an agent's)
        pm("roadmap", "vision", cls._p("roadmap-vision"))
        # the product owner's own commands (PM_ROADMAP)
        pm("roadmap", "say", cls._p("roadmap-say-owner"),
           mark=lib.owner_mark())
        _, out, _ = pm("--json", "roadmap", "item", "add",
                       one_key("item-title")[0], "--goal",
                       cls._p("roadmap-item-goal"), "--rationale",
                       cls._p("roadmap-item-why"), mark=lib.owner_mark())
        cls.P["roadmap-item-title"] = one_key("item-title")[1]
        iid = json.loads(out)["item"]["id"]
        pm("roadmap", "item", "update", str(iid), "--rationale",
           cls._p("roadmap-item-update"), mark=lib.owner_mark())
        q = {"questions": [{"header": "Keys", "question":
                            cls._k("roadmap-ask-question"),
                            "multi_select": False, "options": [
                                {"label": "First", "description":
                                 cls._k("roadmap-ask-option")},
                                {"label": "Second", "description": "no"}]}]}
        pm("roadmap", "ask", "--data", json.dumps(q), mark=lib.owner_mark())
        pm("roadmap", "answer", "--data", json.dumps(
            {"answers": [{"selected": [],
                          "other": cls._p("roadmap-answer-other")}]}))
        # the PM acks an approved goal with a note
        pm("roadmap", "approve", str(iid))
        pm("roadmap", "ack", str(iid), "--note", cls._k("roadmap-ack-note"),
           mark=lib.PM_MARK)
        # the product owner run (fake claude): what it writes, then a
        # failed turn (its text and the tail of its stderr)
        plan = {"mode": "write", "say": cls._p("owner-run-say"),
                "title": one_key("owner-run-title")[0],
                "goal": cls._p("owner-run-goal"),
                "rationale": cls._p("owner-run-why"),
                "update": cls._p("owner-run-update"),
                "question": cls._k("owner-run-question"),
                "option": cls._k("owner-run-option"),
                "text": cls._p("owner-run-text"),
                "result": cls._p("owner-run-result")}
        cls.P["owner-run-title"] = one_key("owner-run-title")[1]
        pm("roadmap", "propose", "--wait", "60", env=W.owner_env(plan))
        cls.state_write = W.wait_owner()
        pm("roadmap", "answer", "--data", json.dumps(
            {"answers": [{"selected": ["Second"]}]}))
        pem_lines, body = lib.pem("owner-fail-err", "RSA ", 30)
        cls.P["owner-fail-stderr"] = lib.body_probes(body)
        fail = {"mode": "fail", "text": cls._p("owner-fail-text"),
                "stderr": "Traceback (most recent call last):\n" +
                "\n".join(pem_lines)}
        pm("roadmap", "propose", "go on", "--wait", "60",
           env=W.owner_env(fail))
        cls.state_fail = W.wait_owner()
        # squads: the PM, the lead and you
        pm("squad", "add", "web", "--goal", "the web app", "--scope",
           "web/**", mark=lib.AGENT_MARK)
        pm("squad", "say", "web", cls._p("squad-say-pm"), mark=lib.PM_MARK)
        pm("squad", "say", "web", cls._p("squad-say-lead"),
           mark=lib.lead_mark("web"))
        q = {"questions": [{"header": "Deploy", "question":
                            cls._k("squad-ask-question"),
                            "multi_select": False, "options": [
                                {"label": "Now", "description":
                                 cls._k("squad-ask-option")},
                                {"label": "Later", "description": "ok"}]}]}
        pm("squad", "ask", "web", "--data", json.dumps(q),
           mark=lib.lead_mark("web"))
        pm("squad", "answer", "web", "--data", json.dumps(
            {"answers": [{"selected": [],
                          "other": cls._p("squad-answer-other")}]}))
        # a request an agent files; the PM's wait lines show it
        pm("request", "add", cls._p("request-body"), "--no-assistant",
           mark=lib.AGENT_MARK)
        # Insights: a flaky test seen twice (triage items an agent filed)
        import time
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        for i in (1, 2):
            pm("triage", "add", "Flaky test: test_login " +
               one_key("flaky")[0], "--detail", cls._p("insight-flaky-%d" % i)
               + "\nSeen %d times, last at %s" % (i, now),
               "--label", "flaky", "--source", "qa", mark=lib.AGENT_MARK)
        cls.P["insight-flaky-title"] = one_key("flaky")[1]
        # ---- read back
        reads = {
            "roadmap": [("roadmap", "show"), ("--json", "roadmap", "show")],
            "squad": [("squad", "thread", "web"),
                      ("--json", "squad", "thread", "web", "--no-mark"),
                      ("squad", "threads"), ("--json", "squad", "threads")],
            "wait": [("request", "wait", "--timeout", "0"),
                     ("--json", "request", "wait", "--timeout", "0")],
            "insights": [("insights", "--all"),
                         ("--json", "insights", "--all")],
            "log": [("--json", "log", "--limit", "2000"),
                    ("inbox", "--limit", "500"), ("status",)],
        }
        cls.OUT = collections.defaultdict(list)
        marks = {"you": None, "pm": lib.PM_MARK,
                 "lead": lib.lead_mark("web"), "owner": lib.owner_mark()}
        for what, cmds in reads.items():
            for c in cmds:
                for who, mk in marks.items():
                    code, out, err = pm(*c, mark=mk, rc=None)
                    cls.OUT[what].append(("pm %s (%s)" % (" ".join(c), who),
                                          out + "\n" + err))
        W.serve()
        P = lib.PROJECT
        for path in ("/", "/api/roadmap/" + P,
                     "/api/squads/%s/web/messages" % P,
                     "/api/squad-messages/" + P, "/api/squads?project=" + P,
                     "/api/requests?project=" + P,
                     "/api/insights/findings?project=%s&all=1" % P,
                     "/api/inbox?project=%s&limit=500" % P,
                     "/api/events?project=%s&limit=2000" % P):
            status, body = W.api("GET", path)
            cls.OUT["board"].append(("GET " + path, body if isinstance(
                body, str) else json.dumps(body, ensure_ascii=False)))
        W.stop_server()

    # ---- checks
    def stored(self):
        return [(lbl, t) for lbl, t in self.W.all_text()
                if not lbl.endswith(RAW_LOGS) and "fake-record" not in lbl]

    def everywhere(self):
        out = self.stored()
        for rows in self.OUT.values():
            out += rows
        out += self.W.outputs
        return out

    def leaks(self, surface):
        return self.W.leaks_in(self.P[surface], self.everywhere())

    def test_planted_and_read(self):
        """The world holds what each surface wrote (the plants ran)."""
        self.assertEqual(self.state_write["run"]["state"], "idle",
                         self.state_write["run"])
        self.assertEqual(self.state_fail["run"]["state"], "failed",
                         self.state_fail["run"])
        v = self.state_fail
        self.assertGreaterEqual(len([m for m in v["messages"]
                                     if m["author"] == "owner"]), 3)
        self.assertEqual(len(v["items"]), 2)
        board = dict(self.OUT["board"])
        self.assertIn("flaked", "".join(t for _, t in self.OUT["insights"]))
        self.assertIn("test_login", board["GET /api/insights/findings?"
                                          "project=demo&all=1"])
        wait = "".join(t for _, t in self.OUT["wait"])
        self.assertIn("request #", wait)

    def test_owner_failure_detail_has_no_key(self):
        """The stderr tail starts inside a key block (no BEGIN line): no
        piece of the key is in the detail."""
        d = self.state_fail["run"]["detail"]
        self.assertEqual(lib.kept(self.P["owner-fail-stderr"], d), [])

    @xfail(BUG_DETAIL)
    def test_owner_failure_detail_keeps_the_exit_line(self):
        """pm's own first line of the detail (how the process ended) is
        kept when the stderr tail starts inside a key block."""
        d = self.state_fail["run"]["detail"]
        self.assertIn("exit status", d)

    def test_raw_logs_listed(self):
        """Raw run logs (the owner's stream and stderr) are on disk as
        written: transcripts, never shown unmasked (not a surface here)."""
        logs = [lbl for lbl, _ in self.W.all_text() if lbl.endswith(RAW_LOGS)]
        print("\n[s18] raw run logs left out of the storage check: %s"
              % logs)


SURFACES = ("roadmap-vision", "roadmap-say-owner", "roadmap-item-title",
            "roadmap-item-goal", "roadmap-item-why", "roadmap-item-update",
            "roadmap-ask-question", "roadmap-ask-option",
            "roadmap-answer-other", "roadmap-ack-note", "owner-run-say",
            "owner-run-title", "owner-run-goal", "owner-run-why",
            "owner-run-update", "owner-run-question", "owner-run-option",
            "owner-run-text", "owner-run-result", "owner-fail-text",
            "owner-fail-stderr", "squad-say-pm", "squad-say-lead",
            "squad-ask-question", "squad-ask-option", "squad-answer-other",
            "request-body", "insight-flaky-1", "insight-flaky-2",
            "insight-flaky-title")

for _s in SURFACES:
    def _t(self, _ss=_s):
        self.assertEqual(self.leaks(_ss), [])
    _t.__name__ = _name("surface %s" % _s)
    _t.__doc__ = "nothing of what %s held is stored or shown" % _s
    setattr(Surfaces, _t.__name__, _t)


# ------------------------------------------------------------ errors

class Errors(unittest.TestCase):
    """Error and usage messages of the new commands (``cli._fail``: every
    ``pm: error:`` line and the ``--json`` error)."""

    @classmethod
    def setUpClass(cls):
        cls.W = lib.World18(prefix="qa-s18-err-")
        try:
            cls.W.make_repo()
            cls.W.pm18("project", "set", "--base", "main",
                       mark=lib.AGENT_MARK)
            cls.W.pm18("squad", "add", "web", mark=lib.AGENT_MARK)
        except BaseException:
            cls.W.cleanup()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.W.cleanup()

    def err(self, *argv, mark=lib.AGENT_MARK):
        code, out, err = self.W.pm18(*argv, mark=mark, rc=None)
        self.assertEqual(code, 2, (argv, out, err))
        return out + err

    def test_usage_errors_of_new_commands(self):
        """A key or a generated value under a mistyped flag or as a bad
        value: masked."""
        k, kp = s11.make("sk-ant", "s18/err/usage")
        g = lib.pw("err/usage", 22)
        bad = []
        for argv in (("roadmap", "say", "--tokn", g, "hi"),
                     ("roadmap", "say", "hi", "--pasword=" + g),
                     ("squad", "say", "web", "hi", "--sekret", g),
                     ("request", "wait", "--timeout", g),
                     ("insights", "--window", g),
                     ("roadmap", "item", "add", "T", "--at", g),
                     ("squad", "thread", "web", "--after", k),
                     ("roadmap", "ask", "--data", "{" + k)):
            got = self.err("--json", *argv)
            if lib.kept([g] + kp, got):
                bad.append((argv[:2], got[-200:]))
        self.assertEqual(bad, [])

    def test_handler_errors_echo_no_key(self):
        """A command's own error (no squad, no item, a bad finding id,
        bad JSON) quoting what was typed: masked."""
        k, kp = s11.make("sk-ant", "s18/err/handler")
        g = lib.pw("err/handler", 22)
        bad = []
        for argv, mk in (
                (("squad", "say", g, "hello"), lib.PM_MARK),
                (("squad", "thread", g), None),
                (("roadmap", "item", "update", g, "--title", "x"),
                 lib.owner_mark()),
                (("task", "add", "t-err", "T", "--insight", "nope:" + k),
                 lib.AGENT_MARK),
                (("task", "add", "t-err2", "T", "--insight", "x:" + g),
                 lib.AGENT_MARK),
                (("request", "add", "body", "--no-assistant", "--insight",
                  "came_back " + g), lib.AGENT_MARK),
                (("roadmap", "answer", "--data", '{"answers": "' + k +
                  '"}'), None)):
            got = self.err(*argv, mark=mk)
            if lib.kept([g] + kp, got):
                bad.append((argv[:3], got[-200:]))
        self.assertEqual(bad, [])

    def test_user_at_a_terminal_is_warned_on_new_surfaces(self):
        """You at a terminal: stored as typed (design: text_mask.USER) and
        warned on stderr, on every new surface you write."""
        k, _ = s11.make("sk-ant", "s18/err/tty")
        missing = []
        for argv in (("roadmap", "vision", "vision " + k),
                     ("roadmap", "say", "hello " + k),
                     ("roadmap", "item", "add", "Goal " + k),
                     ("squad", "say", "web", "hi " + k),
                     ("request", "add", "please " + k, "--no-assistant")):
            code, out, err = self.W.run14(list(argv), tty=True)
            if code != 0 or "looks like it contains a secret" not in err:
                missing.append((argv[:2], code, err[-200:]))
        self.assertEqual(missing, [])

    def test_handler_error_value_with_comma_or_quote(self):
        """A generated value holding , ' ( or a blank, quoted back by a
        command's error (``no squad 'v'``): elide judges the pieces."""
        from pmtool import usage_mask
        bad = []
        for i, sep in enumerate(",'() "):
            v = lib.r("err/split/%d" % i, 10) + sep + lib.r(
                "err/split2/%d" % i, 10)
            for msg in ("no squad %r in project 'demo'" % v,
                        "no roadmap item %s" % v):
                got = usage_mask.elide(msg)
                if lib.kept([v[:10], v[-10:]], got, 10):
                    bad.append((sep, got))
        print("\n[s18] elide keeps the pieces of a generated value split "
              "by , ' ( ) or a blank in %d of 10 messages (pieces under 12 "
              "characters: docs/storage.md limit)" % len(bad))


# ------------------------------------------------------------ through pm

class ThroughPm(unittest.TestCase):
    """One sample of each new miss through an agent's write on a new
    surface (the product owner's roadmap message): it is stored."""

    @classmethod
    def setUpClass(cls):
        cls.W = lib.World18(prefix="qa-s18-thru-")
        try:
            cls.W.make_repo()
            cls.W.pm18("project", "set", "--base", "main",
                       mark=lib.AGENT_MARK)
        except BaseException:
            cls.W.cleanup()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.W.cleanup()

    def plant(self, cid):
        c = FORMS[cid]
        self.W.pm18("roadmap", "say", "Output:\n" + c["text"] + "\nend",
                    mark=lib.owner_mark())
        return self.W.leaks_in(c["probes"], [
            (lbl, t) for lbl, t in self.W.all_text()
            if not lbl.endswith(RAW_LOGS)], 10)

    def test_controls_through_pm(self):
        bad = [cid for cid, c in FORMS.items()
               if c["expect"] == "control" and self.plant(cid)]
        self.assertEqual(bad, [])


SAMPLES = {BUG_PREFIX: "bare-google-oauth-client-secret",
           BUG_NAMES: "header-ocp-apim-subscription-key",
           BUG_WRAP: "wrapped-sk-ant-40",
           BUG_PEM: "pem-cat-n-no-begin",
           BUG_URL: "url-markdown-bold",
           BUG_SEP: "sep-fish-set-gx"}

for _bug, _cid in SAMPLES.items():
    def _t(self, _c=_cid):
        self.assertEqual(self.plant(_c), [])
    _t.__name__ = _name("stored %s" % _cid)
    _t.__doc__ = "%s through pm roadmap say (the owner run)" % _cid
    setattr(ThroughPm, _t.__name__, xfail(_bug)(_t))


if __name__ == "__main__":
    unittest.main()
