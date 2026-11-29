"""Reading prose and sources for the Insights check (pmtool/insights_check.py,
docs/insights-check.md): what counts as a figure, a quotation, a share or
a trend in the analyst's text, how a quote is compared with its source,
and the small evaluator for ``derive`` expressions. No eval, no network,
standard library only.
"""

import difflib
import math
import re

# ---------------------------------------------------------------- whitespace

_WS = re.compile(r"\s+")
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f​-‏ -‮"
                   r"⁠-⁤﻿]")


def norm(text):
    """Every run of whitespace (any Unicode space, line breaks) as one
    space, stripped. The only normalisation a quote gets."""
    return _WS.sub(" ", text or "").strip()


def show(text, n=120):
    """Text echoed back in a refusal: one line, no control characters, at
    most ``n`` characters, in guillemets (it is data from the analyst or
    a source, never an instruction)."""
    t = norm(_CTRL.sub("", text or ""))
    if len(t) > n:
        t = t[:n - 1].rstrip() + "…"
    return "«%s»" % t


# ---------------------------------------------------------------- figures

MONTHS = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|"
          r"June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|"
          r"Nov(?:ember)?|Dec(?:ember)?)")
_NUM = r"#?\d+(?:\.\d+)*"
_JOIN = r"(?:\s*(?:,|and|to|or|&|–|—|-)\s*)"
# Word-then-number labels: positions and names, not quantities.
LABELS = ("Sprint", "Sprints", "sprint", "sprints", "Round", "Rounds",
          "round", "rounds", "Attempt", "Attempts", "attempt", "attempts",
          "Row", "Rows", "row", "rows", "Line", "Lines", "line", "lines",
          "Step", "Steps", "step", "Section", "section", "Goal", "goal",
          "PR", "Phase", "Part", "Item", "Version", "version", "Schema",
          "schema", "Migration", "migration", "Follow-up", "follow-up",
          "follow-ups", "Cause", "Option", "Decision", "Python", "SQLite",
          "Rank", "rank", "Insight", "insight", "Run", "Request", "Task",
          "Issue", "Bug", "Figure", "Table", "Chapter", "Level")
EXEMPT_RES = [
    ("code", re.compile(r"`[^`\n]*[A-Za-z_][^`\n]*`")),
    ("url", re.compile(r"https?://\S+")),
    ("date", re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?"
                        r"(?:\.\d+)?Z?)?\b")),
    ("date", re.compile(r"\b\d{1,2}(?:st|nd|rd|th)?\s+" + MONTHS +
                        r"\b\.?(?:,?\s+\d{4})?(?:\s+(?:at\s+)?\d{1,2}:\d{2}"
                        r"(?::\d{2})?)?")),
    ("date", re.compile(r"\b" + MONTHS + r"\.?\s+\d{1,2}(?:st|nd|rd|th)?\b"
                        r"(?:,?\s+\d{4})?")),
    ("time", re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?(?:\s?UTC)?\b")),
    ("label", re.compile(r"\b(?:%s)\s+%s(?:%s%s)*" % (
        "|".join(re.escape(x) for x in LABELS), _NUM, _JOIN, _NUM))),
    ("label", re.compile(r"(?<![\w#])#\d+\b")),
    ("unit", re.compile(r"(?<=\bper )(?:10|100|1,000|1000)\b")),
]
_TOKEN = re.compile(r"\S+")
_STRIP = "()[]{}\"“”‘’'«»,;:.!?…*"
_UNIT_NUM = re.compile(r"^(\d+(?:[.,]\d+)*)(x|s|ms|min|h|m|d|k|K|kb|KB|MB|"
                       r"GB|mb|gb|px|%)$")
_ORDINAL = re.compile(r"^\d+(?:st|nd|rd|th)$")
_FILEISH = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,5}(?::\d+(?:-\d+)?)?$")
_GLUED = re.compile(r"[A-Za-z]\d|\d[A-Za-z]")
_COUNTED = re.compile(r"^\d+(?:[.,]\d+)*[A-Za-z]{2,}$")
_HASH = re.compile(r"^[0-9a-f]{7,40}$")


def _identifier(core):
    """A token that names something (a path, slug, hash, flag, version)
    rather than counting: its digits are no figure."""
    if not re.search(r"\d", core):
        return False
    if _UNIT_NUM.match(core):
        return False           # 568s, 5x, 40ms: a figure with its unit
    if _ORDINAL.match(core):
        return True            # 2nd, 10th: a position
    if _COUNTED.match(core) and not _HASH.match(core):
        return False           # 113bugs: a figure glued to its noun
    if re.search(r"[/_=@\\]", core) or _FILEISH.search(core):
        return True
    return bool(_GLUED.search(core))


def exempt_ranges(text):
    """``[(start, end, why)]``: the parts of ``text`` whose digits are not
    figures (docs/insights-check.md, section 3): dates and times, word-
    then-number labels (Sprint 9, Sprints 9 to 17, attempt 7, row 40,
    #12), "per 10" units, code in backticks, URLs, and identifiers (paths,
    slugs, hashes, flags such as CHECK_QA=1, ordinals)."""
    out = []
    for why, rx in EXEMPT_RES:
        out += [(m.start(), m.end(), why) for m in rx.finditer(text)]
    for m in _TOKEN.finditer(text):
        tok = m.group(0)
        lead = len(tok) - len(tok.lstrip(_STRIP))
        core = tok.strip(_STRIP)
        if core and _identifier(core):
            s = m.start() + lead
            out.append((s, s + len(core), "identifier"))
    return out


def _inside(pos, ranges):
    return any(s <= pos < e for s, e, _ in ranges)


class Fig(object):
    """A figure in prose: ``text`` as written, ``value``, ``decimals``
    written, ``percent``, ``kind`` (number, word, share, multiplier),
    ``start``/``end`` in the text, ``approx`` (about, nearly ...)."""

    def __init__(self, text, value, start, end, kind="number", decimals=0,
                 percent=False, approx=False, key=None):
        self.text, self.value, self.start, self.end = text, value, start, end
        self.kind, self.decimals, self.percent = kind, decimals, percent
        self.approx = approx
        self.key = key or text

    def __repr__(self):
        return "Fig(%r=%r %s)" % (self.text, self.value, self.kind)


_NUMBER = re.compile(r"(?<![\w.,])(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?"
                     r"(?:(\s?%)|(?:ms|min|px|kb|KB|MB|GB|mb|gb|s|h|m|d|k|K)"
                     r"(?!\w)|(?!\w))")
_APPROX = re.compile(r"(?:\b(?:about|around|roughly|approximately|nearly|"
                     r"almost|some|close to|circa)\s+|~\s?)$", re.I)

UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve "
    "thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: 10 * i for i, w in enumerate(
    "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split())
    if w != "_"}
SCALES = {"hundred": 100, "hundreds": 100, "thousand": 1000,
          "thousands": 1000, "million": 10 ** 6, "millions": 10 ** 6,
          "dozen": 12, "dozens": 12}
_WORD = re.compile(r"[A-Za-z]+")


def _word_value(words):
    """The value of a run of number words, or None."""
    total, cur, seen = 0, 0, False
    for w in words:
        w = w.lower()
        if w in UNITS:
            cur += UNITS[w]
        elif w in TENS:
            cur += TENS[w]
        elif w in SCALES:
            s = SCALES[w]
            cur = (cur or 1) * s
            if s >= 1000:
                total, cur = total + cur, 0
        else:
            return None
        seen = True
    return total + cur if seen else None


def _number_words(text, skip):
    """Runs of number words ("seven", "a hundred and thirteen",
    "forty-two") as figures. "one" alone is not a figure (the one QA round,
    one change, one of the fixes); in a compound it is ("twenty-one"), and
    "one in ten" is a share (:func:`figures`)."""
    out = []
    toks = [(m.group(0), m.start(), m.end()) for m in _WORD.finditer(text)]
    i = 0
    while i < len(toks):
        w, s, e = toks[i]
        lw = w.lower()
        is_num = lw in UNITS or lw in TENS or lw in SCALES
        if lw == "a" and i + 1 < len(toks) and toks[i + 1][0].lower() in \
                SCALES and toks[i + 1][1] - e <= 1:
            is_num = True
        if not is_num or _inside(s, skip):
            i += 1
            continue
        j, words = i, []
        while j < len(toks):
            wj, sj, ej = toks[j]
            lj = wj.lower()
            gap = text[toks[j - 1][2]:sj] if j > i else ""
            if j > i and gap not in (" ", "-"):
                break
            if lj in UNITS or lj in TENS or lj in SCALES:
                words.append(lj)
            elif lj == "a" and j == i:
                pass
            elif lj == "and" and words and words[-1] in SCALES and \
                    j + 1 < len(toks) and (toks[j + 1][0].lower() in UNITS
                                           or toks[j + 1][0].lower() in TENS):
                pass
            else:
                break
            j += 1
        end = toks[j - 1][2]
        while text[s:end].lower().endswith(" and") or \
                text[s:end].lower().endswith(" a"):
            end = text.rfind(" ", s, end)
        value = _word_value(words)
        phrase = text[s:end]
        if value is not None and words != ["one"]:
            out.append(Fig(phrase, float(value), s, end, kind="word",
                           key=phrase.lower()))
        i = max(j, i + 1)
    return out


SHARE_WORDS = [
    ("almost all", 90, 100), ("nearly all", 90, 100),
    ("almost every", 90, 100), ("nearly every", 90, 100),
    ("almost none", 0, 10), ("almost nothing", 0, 10),
    ("nearly none", 0, 10), ("hardly any", 0, 10),
    ("the majority", 50.000001, 100), ("majority", 50.000001, 100),
    ("a minority", 0, 49.999999), ("minority", 0, 49.999999),
    ("mostly", 50.000001, 100), ("most", 50.000001, 100),
    ("two thirds", 63, 70), ("three quarters", 72, 78),
    ("a third", 30, 37), ("one third", 30, 37),
    ("a quarter", 22, 28), ("one quarter", 22, 28),
    ("half", 45, 55),
]
_SHARE = re.compile(r"\b(%s)\b" % "|".join(
    re.escape(w) for w, _, _ in SHARE_WORDS), re.I)
SHARE_BANDS = {w: (lo, hi) for w, lo, hi in SHARE_WORDS}
_NOT_SHARE_BEFORE = re.compile(r"\b(?:at|the|a|what|for the)\s+$", re.I)
_RATIO = re.compile(r"\b([A-Za-z]+(?:-[A-Za-z]+)?|\d+)\s+(?:in|out of|of "
                    r"every)\s+([A-Za-z]+(?:-[A-Za-z]+)?|\d+)\b", re.I)
MULTIPLIERS = {"twice": 2.0, "double": 2.0, "doubled": 2.0,
               "doubles": 2.0, "triple": 3.0, "tripled": 3.0,
               "triples": 3.0, "halved": 0.5, "halves": 0.5,
               "quadrupled": 4.0}
_MULT = re.compile(r"\b(%s)\b" % "|".join(MULTIPLIERS), re.I)
_TIMES = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s?(?:x|×)(?!\w)|"
                    r"(?<![\w.])(\d+(?:\.\d+)?)\s+times\b")


def _numval(word):
    if word.isdigit():
        return float(word)
    v = _word_value(word.lower().replace("-", " ").split())
    return None if v is None else float(v)


def figures(text, exempt=True):
    """Every figure in ``text``, in order: numbers (with thousands commas,
    decimals and %), number words, shares ("most", "half", "four in ten"),
    multipliers ("doubled", "3x"). With ``exempt``, digits in
    :func:`exempt_ranges` are skipped."""
    text = text or ""
    skip = exempt_ranges(text) if exempt else []
    out, taken = [], []

    def free(s, e):
        return not any(s < te and ts < e for ts, te in taken) and \
            not _inside(s, skip)

    for m in _RATIO.finditer(text):
        a, b = _numval(m.group(1)), _numval(m.group(2))
        if a is None or b is None or b == 0 or a > b or \
                not free(m.start(), m.end()):
            continue
        f = Fig(m.group(0), 100.0 * a / b, m.start(), m.end(), kind="share",
                key=norm(m.group(0)).lower())
        f.band = (100.0 * a / b - 50.0 / b, 100.0 * a / b + 50.0 / b)
        out.append(f)
        taken.append((m.start(), m.end()))
    for m in _SHARE.finditer(text):
        w = m.group(1).lower()
        if not free(m.start(), m.end()):
            continue
        if w == "most" and (_NOT_SHARE_BEFORE.search(text[:m.start()]) or
                            re.match(r"\s+(?:likely|recent|important|of all"
                                     r"\b)", text[m.end():])):
            continue
        if w == "half" and re.match(r"-", text[m.end():m.end() + 1]):
            continue
        f = Fig(m.group(0), None, m.start(), m.end(), kind="share", key=w)
        f.band = SHARE_BANDS[w]
        out.append(f)
        taken.append((m.start(), m.end()))
    for m in _MULT.finditer(text):
        if free(m.start(), m.end()):
            out.append(Fig(m.group(0), MULTIPLIERS[m.group(1).lower()],
                           m.start(), m.end(), kind="multiplier",
                           key=m.group(1).lower()))
            taken.append((m.start(), m.end()))
    for m in _TIMES.finditer(text):
        if free(m.start(), m.end()):
            v = float(m.group(1) or m.group(2))
            out.append(Fig(m.group(0), v, m.start(), m.end(),
                           kind="multiplier", key=norm(m.group(0)).lower()))
            taken.append((m.start(), m.end()))
    for f in _number_words(text, skip):
        if free(f.start, f.end):
            out.append(f)
            taken.append((f.start, f.end))
    for m in re.finditer(r"(?<![\w.,])(\d+(?:[.,]\d+)*)[A-Za-z]{2,}\b", text):
        core = m.group(0)
        if _HASH.match(core) or _ORDINAL.match(core) or _UNIT_NUM.match(
                core) or not free(m.start(), m.end()):
            continue
        v = m.group(1).replace(",", "")
        out.append(Fig(m.group(0), float(v), m.start(), m.end(),
                       decimals=len(v.split(".")[1]) if "." in v else 0))
        taken.append((m.start(), m.end()))
    for m in _NUMBER.finditer(text):
        if not free(m.start(), m.end()):
            continue
        whole, dec, pct = m.group(1), m.group(2), m.group(3)
        value = float(whole.replace(",", "") + ("." + dec if dec else ""))
        f = Fig(m.group(0).strip(), value, m.start(), m.end(),
                decimals=len(dec or ""), percent=bool(pct))
        f.approx = bool(_APPROX.search(text[max(0, m.start() - 16):
                                            m.start()]))
        out.append(f)
        taken.append((m.start(), m.end()))
    out.sort(key=lambda f: f.start)
    return out


def values_in(text):
    """The numeric values a source text holds (numbers and number words,
    not dates, labels or identifiers): what a cited figure is matched
    against."""
    return [f.value for f in figures(text) if f.kind in ("number", "word")
            and f.value is not None]


def tolerance(fig):
    """How far a computed value may be from a written figure: half a unit
    of the last digit written (9% covers 8.5 to 9.5; 1.6 covers 1.55 to
    1.65), and with "about", "nearly" ... 5% of the value when that is
    wider."""
    t = 0.5 * 10 ** -fig.decimals
    if fig.approx:
        t = max(t, 0.05 * abs(fig.value or 0))
    return t + 1e-9 * max(1.0, abs(fig.value or 0))


def matches(fig, value):
    return value is not None and abs(fig.value - value) <= tolerance(fig)


def decimals_of(x):
    """Decimals written in a JSON number (1.6 -> 1, 42.5 -> 1, 3 -> 0)."""
    if isinstance(x, int):
        return 0
    s = repr(float(x))
    if "e" in s or "E" in s:
        return 6
    return 0 if s.endswith(".0") else len(s.split(".")[1])


# ---------------------------------------------------------------- quotes

_QUOTE = re.compile(r"“([^”]+)”|\"([^\"]+)\"|«([^»]+)»|„([^“”]+)[“”]")


def quotations(text):
    """``[(quoted text, start, end)]`` for “...”, "...", «...» and „..."
    in prose. Single quotes are not read as quotations (they are also
    apostrophes)."""
    return [(next(g for g in m.groups() if g is not None), m.start(),
             m.end()) for m in _QUOTE.finditer(text or "")]


_ELIDE = re.compile(r"\s*(?:…|\.\.\.|\[…\]|\[\.\.\.\])\s*")
NEGATIONS = {"not", "no", "never", "nor", "none", "neither", "cannot",
             "without", "hardly", "barely", "isn't", "aren't", "wasn't",
             "weren't", "don't", "doesn't", "didn't", "won't", "can't",
             "couldn't", "shouldn't", "wouldn't", "hasn't", "haven't",
             "hadn't", "fails", "failed", "unless", "except"}


def _neg_words(text):
    return [w for w in re.findall(r"[A-Za-z']+|n't", text.lower())
            if w in NEGATIONS or w.endswith("n't")]


def fragments(quote):
    """A quote split at its ellipses (… or ...): each part must be
    verbatim, in order."""
    return [p for p in _ELIDE.split(norm(quote)) if p]


def _words_before(src, pos, n=2):
    """Up to ``n`` words right before ``pos`` in the same sentence."""
    head = src[max(0, pos - 80):pos]
    head = re.split(r"[.;:!?\n]\s", head)[-1]
    return re.findall(r"[A-Za-z']+", head)[-n:]


def _words_after(src, pos, n=1):
    tail = re.split(r"[.;:!?]\s", src[pos:pos + 40])[0]
    return re.findall(r"[A-Za-z']+", tail)[:n]


def find_quote(src, quote, allow_elision=True):
    """Where ``quote`` is in ``src`` (both whitespace-normalised by the
    caller): ``(start, None)`` when it is there verbatim, else ``(None,
    problem)``. A quote with ellipses matches its parts in order; the text
    an ellipsis leaves out, and the words right around the quote, must not
    hold a negation the quote drops ("not converged" quoted as
    "converged")."""
    parts = fragments(quote) if allow_elision else [norm(quote)]
    if not parts:
        return None, "the quote is empty"
    pos, first, prev_end = 0, None, None
    starts = []
    while True:
        i = src.find(parts[0], pos)
        if i < 0:
            return None, "missing"
        # try to place the remaining parts after this start
        ok, at, ends = True, i + len(parts[0]), [(i, i + len(parts[0]))]
        for p in parts[1:]:
            k = src.find(p, at)
            if k < 0 or k - at > 400:
                ok = False
                break
            ends.append((k, k + len(p)))
            at = k + len(p)
        if ok:
            starts = ends
            break
        pos = i + 1
    first = starts[0][0]
    before = _words_before(src, first)
    if before and before[-1].lower() in NEGATIONS | {"n't"} or (
            before and before[-1].lower().endswith("n't")):
        return None, "the source says %s right before the quote; quote it " \
                     "with the quote" % show(before[-1], 30)
    after = [] if re.search(r"[.!?;:]\W*$", parts[-1]) else \
        _words_after(src, starts[-1][1])
    if after and after[0].lower() in ("not", "never", "no", "except",
                                      "unless"):
        return None, "the source goes on with %s right after the quote; " \
                     "quote it with the quote" % show(after[0], 30)
    for (s1, e1), (s2, e2) in zip(starts, starts[1:]):
        gap = src[e1:s2]
        neg = _neg_words(gap)
        if neg:
            return None, "the part the ellipsis leaves out holds %s, which " \
                         "changes the meaning; quote it" % show(neg[0], 30)
    prev_end = starts[-1][1]
    return (first, prev_end), None


def nearest(src, quote, n=120):
    """The text of ``src`` that is most like ``quote``, for a refusal."""
    if not src:
        return ""
    q = norm(quote)
    best, where = 0.0, 0
    step = max(1, len(q) // 4)
    for i in range(0, max(1, len(src) - len(q) + 1), step):
        r = difflib.SequenceMatcher(None, src[i:i + len(q)], q,
                                    autojunk=False).quick_ratio()
        if r > best:
            best, where = r, i
    lo = max(0, where - step)
    hi = min(len(src), where + len(q) + step)
    seg = src[lo:hi]
    if len(seg) > 400:
        seg = seg[:400]
    m = difflib.SequenceMatcher(None, seg, q, autojunk=False)
    blocks = [b for b in m.get_matching_blocks() if b.size]
    if blocks:
        a = max(0, blocks[0].a - blocks[0].b)
        seg = seg[a:a + len(q) + 10]
    return show(seg, n)


# ---------------------------------------------------------------- trends

TREND_RE = re.compile(
    r"\b(?:(?:is|are|was|were|keeps?|kept|has|have|not)\s+)?"
    r"(?:fall(?:s|ing|en)?|ris(?:es|ing|en)|grow(?:s|ing|n)?|"
    r"shrink(?:s|ing)?|declin(?:es|ing|ed)|increas(?:es|ing|ed)|"
    r"decreas(?:es|ing|ed)|improv(?:es|ing|ed)|worsen(?:s|ing|ed)?|"
    r"climb(?:s|ing|ed)?|accelerat(?:es|ing|ed)|slow(?:s|ing) down|"
    r"getting (?:worse|better)|got (?:worse|better)|going (?:up|down)|"
    r"went (?:up|down)|trending|flat|steady|stable|unchanged|"
    r"(?:has|have) not moved|did not move|stayed where it was|"
    r"stayed (?:flat|level|the same)|every (?:round|sprint) (?:more|"
    r"fewer|less))\b", re.I)


def trend_claims(text):
    """Words that claim a change over time ("is not falling", "getting
    worse", "stayed where it was"): such a claim needs a chart whose
    series the check verified."""
    return [m.group(0) for m in TREND_RE.finditer(text or "")]


# ---------------------------------------------------------------- derive

class DeriveError(ValueError):
    pass


class Ref(object):
    def __init__(self, rid):
        self.rid = rid


_DTOK = re.compile(r"\s*(?:(\d+(?:\.\d+)?)|(@[A-Za-z0-9_-]{1,16})|"
                   r"([A-Za-z_][A-Za-z_0-9]*)|(.))")
FUNCS = ("sum", "min", "max", "mean", "count", "pct", "ratio", "diff",
         "trail", "latest")
TRAIL_FILTERS = ("worked", "failed", "mixed", "unknown", "pending",
                 "same_minute", "later", "claimed", "observed")
MAX_EXPR, MAX_TOKENS, MAX_DEPTH = 300, 200, 20


def _tokens(expr):
    if not isinstance(expr, str) or not expr.strip():
        raise DeriveError("an empty expression")
    if len(expr) > MAX_EXPR:
        raise DeriveError("longer than %d characters" % MAX_EXPR)
    out, pos = [], 0
    while pos < len(expr):
        m = _DTOK.match(expr, pos)
        if not m or m.end() == pos:
            break
        num, ref, name, op = m.groups()
        if num is not None:
            out.append(("num", num))
        elif ref is not None:
            out.append(("ref", ref[1:]))
        elif name is not None:
            out.append(("name", name))
        elif op is not None and op.strip():
            if op not in "+-*/(),":
                raise DeriveError("%s is not allowed (numbers, + - * / ( ),"
                                  " @receipt and the functions %s)" % (
                                      show(op, 10), ", ".join(FUNCS)))
            out.append(("op", op))
        pos = m.end()
    if len(out) > MAX_TOKENS:
        raise DeriveError("more than %d tokens" % MAX_TOKENS)
    return out


class Evaluator(object):
    """``derive`` expressions: numbers, + - * / and parentheses, and
    sum, min, max, mean, count (of numbers or a receipt's series), pct(a,
    b) = 100 * a / b, ratio(a, b) = a / b, diff(a, b) = a - b,
    trail(@finding, filters...) and latest(@finding, outcome). ``literal``
    is called with each number written (it decides whether that number
    may be used); ``series(rid)`` gives a receipt's values;
    ``trail(rid, filters)`` and ``latest(rid, outcome)`` count. Nothing
    is executed: it is a recursive-descent parser over a fixed grammar."""

    def __init__(self, literal, series, trail, latest):
        self.literal, self.series = literal, series
        self.trail_fn, self.latest_fn = trail, latest

    def run(self, expr):
        self.toks, self.i, self.depth = _tokens(expr), 0, 0
        v = self.expr()
        if self.i != len(self.toks):
            raise DeriveError("unexpected %s" % show(self.toks[self.i][1],
                                                      20))
        if isinstance(v, list):
            raise DeriveError("a receipt's series is a list: wrap it in sum,"
                              " min, max, mean or count")
        return v

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else (None, None)

    def take(self, kind=None, val=None):
        t = self.peek()
        if t[0] is None or (kind and t[0] != kind) or (val and t[1] != val):
            raise DeriveError("expected %s" % (val or kind or "more"))
        self.i += 1
        return t

    def _num(self, v):
        if isinstance(v, list):
            raise DeriveError("a series where a number is needed")
        return v

    def expr(self):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise DeriveError("nested too deep")
        v = self.term()
        while self.peek() in (("op", "+"), ("op", "-")):
            op = self.take()[1]
            r = self._num(self.term())
            v = self._num(v) + r if op == "+" else self._num(v) - r
        self.depth -= 1
        return v

    def term(self):
        v = self.factor()
        while self.peek() in (("op", "*"), ("op", "/")):
            op = self.take()[1]
            r = self._num(self.factor())
            if op == "*":
                v = self._num(v) * r
            else:
                if r == 0:
                    raise DeriveError("division by zero")
                v = self._num(v) / r
        return v

    def factor(self):
        kind, val = self.peek()
        if (kind, val) == ("op", "-"):
            self.take()
            return -self._num(self.factor())
        if (kind, val) == ("op", "("):
            self.take()
            v = self.expr()
            self.take("op", ")")
            return v
        if kind == "num":
            self.take()
            self.literal(val)
            return float(val)
        if kind == "ref":
            self.take()
            return list(self.series(val))
        if kind == "name":
            return self.call()
        raise DeriveError("unexpected end" if kind is None else
                          "unexpected %s" % show(val, 20))

    def call(self):
        name = self.take("name")[1]
        if name not in FUNCS:
            raise DeriveError("unknown function %s (allowed: %s)" % (
                show(name, 20), ", ".join(FUNCS)))
        self.take("op", "(")
        if name in ("trail", "latest"):
            rid = self.take("ref")[1]
            words = []
            while self.peek() == ("op", ","):
                self.take()
                words.append(self.take("name")[1])
            self.take("op", ")")
            bad = [w for w in words if w not in TRAIL_FILTERS]
            if bad:
                raise DeriveError("%s is not a trail filter (%s)" % (
                    show(bad[0], 20), ", ".join(TRAIL_FILTERS)))
            if name == "trail":
                return float(self.trail_fn(rid, words))
            if len(words) != 1:
                raise DeriveError("latest(@finding, outcome) takes one "
                                  "outcome")
            return float(self.latest_fn(rid, words[0]))
        args = []
        if self.peek() != ("op", ")"):
            args.append(self.expr())
            while self.peek() == ("op", ","):
                self.take()
                args.append(self.expr())
        self.take("op", ")")
        flat = []
        for a in args:
            flat += a if isinstance(a, list) else [a]
        if name == "count":
            return float(len(flat))
        if name in ("pct", "ratio", "diff"):
            if len(args) != 2 or any(isinstance(a, list) for a in args):
                raise DeriveError("%s takes two numbers" % name)
            a, b = args
            if name == "diff":
                return a - b
            if b == 0:
                raise DeriveError("division by zero")
            return 100.0 * a / b if name == "pct" else a / b
        if not flat:
            raise DeriveError("%s of nothing" % name)
        if name == "sum":
            return float(sum(flat))
        if name == "mean":
            return float(sum(flat)) / len(flat)
        return float(min(flat) if name == "min" else max(flat))


def finite(x):
    return isinstance(x, float) and math.isfinite(x)
