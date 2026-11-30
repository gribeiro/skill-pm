"""Argument values out of a usage error.

argparse's errors repeat what was typed: ``unrecognized arguments:
--lead-sesion VALUE``, ``argument --status: invalid choice: 'VALUE'``,
``ambiguous option: --le=VALUE could match ...``. A secret passed under a
mistyped flag would then reach the terminal, logs and transcripts.
:func:`clean` keeps the flag names and every ordinary word or slug, so the
message still says what went wrong, and replaces with ``[masked]``:

- whatever the masker masks (:func:`pmtool.text_mask.mask_text`);
- the value of a flag whose name says it holds a secret (``--password
  v``, ``--api-token=v``, ``argument --token: invalid int value: 'v'``),
  however short, unless it is a placeholder (``$VAR``, ``<x>``, a number);
- any other value that looks generated (:func:`mask_rules.random_value`,
  the masker's own test): under an unknown flag it has no telling name.

When the parser passes the arguments it was given (``argv``: ``pm``'s
parser does), values are found by position, as typed, not by the pieces
the message splits them into (a value holding ``,`` ``(`` a quote or a
blank, or starting with ``-``): every argument in a value position after
a secret-named flag is ``[masked]`` unless it is safe (a number, a
boolean, ``$VAR``, under 3 characters); after an unrecognised flag (one
the message lists) unless it is ordinary (safe, or words, a slug, a path,
a date: ``mask_rules.plain``), so ``--sprint 'Sprint 15'`` stays and
``--sprint hunter22x`` goes; any other argument is judged whole, as
above. The value is
found in the message as typed or as argparse quotes it (``repr``).

:func:`elide` is the second half alone, for the errors a command's handler
raises (``no task 'VALUE'``, ``no model 'VALUE'``): whatever the masker
masks, and any value that looks generated, become ``[masked]``; ordinary
words, slugs, paths, URLs, numbers and dates stay. ``pm``'s one error
printer (``cli._fail``) applies it to every ``pm: error:`` line and the
``--json`` ``error``.

A name pm itself made (a temp file it writes, an entry it found in a
folder, a session id it recorded) can look generated too. The code that
puts one in an error message passes it through :func:`own` first; the
next ``elide(message, keep=take_own())`` keeps exactly those values
readable (still only when the masker itself does not mask them).
``cli._fail`` takes them for every error but a usage error, so what the
caller typed is judged as before.
"""


from pmtool import lazy_re as re  # re.compile compiles on first use
from pmtool import mask_rules, text_mask

MASK = text_mask.MASK

_TOKEN = re.compile(r"[^\s'\"(),]+")
_QUOTED = re.compile(r"'([^']*)'")
_SECRET_FLAG = re.compile(r"(?i)--?" + mask_rules._NAME)
_NUMBER = re.compile(r"-\d")


def _secret_flag(name):
    return bool(_SECRET_FLAG.fullmatch(name))


def _hide(value, secret):
    """Should ``value`` (``secret``: under a secret-named flag) go?"""
    if not value or value == MASK:
        return False
    if secret:
        return not mask_rules.safe(value)
    return mask_rules.random_value(value)


def _ordinary(value):
    """Is ``value`` (typed under an unknown flag) plainly what a person
    types: a number, a boolean, a word or words, a slug, a path, a date
    (:func:`mask_rules.plain`)? ``Sprint 15``, ``qa-s15-cli-security``,
    ``Fix the login page`` are; ``hunter22x`` and ``Q7xk2...`` are not."""
    return (mask_rules.safe(value) or mask_rules.plain(value) or
            mask_rules.word_value(value))


def _is_flag(arg):
    return arg.startswith("-") and len(arg) > 1 and not _NUMBER.match(arg)


def _unrecognised(msg):
    """The text after ``unrecognized arguments:`` (or '')."""
    k = msg.find("unrecognized arguments:")
    return msg[k:] if k != -1 else ""


def _positional_values(msg, argv):
    """The arguments of ``argv`` to hide from ``msg``: see the module
    docstring."""
    unknown = _unrecognised(msg)
    hide = []
    after = None          # the flag a value follows: "hide" or "judge"
    for arg in argv:
        if not isinstance(arg, str) or not arg:
            after = None
            continue
        if _is_flag(arg):
            name, eq, value = arg.partition("=")
            pos = "secret" if _secret_flag(name) else \
                "unknown" if _listed(unknown, name) else "judge"
            if eq:
                if _hide_at(pos, value):
                    hide.append(value)
                after = None
            else:
                after = pos
            continue
        if _hide_at(after, arg) or text_mask.findings(arg):
            hide.append(arg)
        after = None
    return hide


def _hide_at(pos, value):
    """Should ``value`` go, typed after a secret-named flag (``pos``
    "secret": unless safe), an unrecognised one ("unknown": unless
    ordinary) or anywhere else (when it is a secret by the masker's
    judge, :func:`mask_rules.secret_value`)?"""
    if pos == "secret":
        return not mask_rules.safe(value)
    if pos == "unknown":
        return not _ordinary(value)
    return mask_rules.secret_value(value)


_EDGE = " '\"=,()[]:"


def _listed(text, word):
    """Is ``word`` in ``text`` as a word of its own?"""
    i = text.find(word) if word else -1
    while i != -1:
        j = i + len(word)
        if (i == 0 or text[i - 1] in _EDGE) and \
                (j == len(text) or text[j] in _EDGE + "."):
            return True
        i = text.find(word, i + 1)
    return False


def _occurrences(msg, value):
    """Spans of ``value`` in ``msg``, as typed or as argparse quotes it
    (``repr``), standing as a word of its own, before any ``(choose
    from ...)``."""
    end = msg.find(" (choose from ")
    end = len(msg) if end == -1 else end
    out = []
    for form in {value, repr(value)[1:-1]}:
        i = msg.find(form, 0, end)
        while i != -1:
            j = i + len(form)
            if (i == 0 or msg[i - 1] in _EDGE) and \
                    (j == len(msg) or msg[j] in _EDGE + "."):
                out.append((i, j))
            i = msg.find(form, i + 1, end)
    return out


def clean(message, argv=None):
    """``message`` (an argparse error) with argument values that may be
    secrets replaced by ``[masked]``; ``argv``: the arguments the parser
    was given, when known. See the module docstring."""
    if not message or not isinstance(message, str):
        return message
    msg = text_mask.mask_text(message)
    cuts = []
    if argv:
        for value in sorted(set(_positional_values(msg, argv)), key=len,
                            reverse=True):
            cuts += _occurrences(msg, value)
    # "argument --api-token: invalid int value: 'v'": the value is quoted
    head = re.match(r"argument (\S+?): ", msg)
    if head and _secret_flag(head.group(1).split("/")[-1]):
        q = _QUOTED.search(msg, head.end())
        if q and _hide(q.group(1), True):
            cuts.append(q.span(1))
    after_secret = False
    for m in _TOKEN.finditer(msg):
        tok, start = m.group(0), m.start()
        if tok.startswith("-") and len(tok) > 1 and not _NUMBER.match(tok):
            name, eq, value = tok.partition("=")
            secret = _secret_flag(name)
            if eq and _hide(value, secret):
                vs = start + len(name) + 1
                cuts.append((vs, m.end()))
            after_secret = secret and not eq
            continue
        if _hide(tok, after_secret):
            cuts.append(m.span())
        after_secret = False
    if not cuts:
        return msg
    out, pos = [], 0
    for s, e in sorted(set(cuts)):
        if e <= pos:
            continue
        if s < pos:           # overlapping cuts: one [masked]
            pos = e
            continue
        out.append(msg[pos:s])
        out.append(MASK)
        pos = e
    out.append(msg[pos:])
    return "".join(out)


_OWN = {}           # values pm made, in the order own() saw them
_OWN_MAX = 256       # a long-lived process never grows it without bound


def own(value):
    """``value``, a name pm itself made, noted so that the error message
    it goes into keeps it readable (see the module docstring)."""
    if isinstance(value, str) and value:
        _OWN.pop(value, None)
        _OWN[value] = True
        while len(_OWN) > _OWN_MAX:
            del _OWN[next(iter(_OWN))]
    return value


def take_own():
    """The values :func:`own` noted since the last call, forgotten."""
    out = frozenset(_OWN)
    _OWN.clear()
    return out


def elide(message, keep=()):
    """``message`` (any ``pm: error:`` text) with secret-looking and
    generated-looking values replaced by ``[masked]``; see the module
    docstring. Trailing punctuation stays with the sentence. ``keep``:
    values pm made (:func:`take_own`), kept unless the masker masks them."""
    if not message or not isinstance(message, str):
        return message
    msg = text_mask.mask_text(message)
    out, pos = [], 0
    for m in _TOKEN.finditer(msg):
        tok, start = m.group(0).rstrip(".:;!?"), m.start()
        name, eq, value = tok.partition("=")
        if eq and not mask_rules.random_value(name):
            # NAME=value (PM_PLUGIN_TRUST=1): the name stays, the value is judged
            tok, start = value, start + len(name) + 1
        if not tok or tok == MASK or tok in keep or \
                not mask_rules.random_value(tok):
            continue
        out.append(msg[pos:start])
        out.append(MASK)
        pos = start + len(tok)
    out.append(msg[pos:])
    return "".join(out)
