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

:func:`elide` is the second half alone, for the errors a command's handler
raises (``no task 'VALUE'``, ``no model 'VALUE'``): whatever the masker
masks, and any value that looks generated, become ``[masked]``; ordinary
words, slugs, paths, URLs, numbers and dates stay. ``pm``'s one error
printer (``cli._fail``) applies it to every ``pm: error:`` line and the
``--json`` ``error``.
"""

import re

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


def clean(message):
    """``message`` (an argparse error) with argument values that may be
    secrets replaced by ``[masked]``; see the module docstring."""
    if not message or not isinstance(message, str):
        return message
    msg = text_mask.mask_text(message)
    cuts = []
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
        if s < pos:
            continue
        out.append(msg[pos:s])
        out.append(MASK)
        pos = e
    out.append(msg[pos:])
    return "".join(out)


def elide(message):
    """``message`` (any ``pm: error:`` text) with secret-looking and
    generated-looking values replaced by ``[masked]``; see the module
    docstring. Trailing punctuation stays with the sentence."""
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
        if not tok or tok == MASK or not mask_rules.random_value(tok):
            continue
        out.append(msg[pos:start])
        out.append(MASK)
        pos = start + len(tok)
    out.append(msg[pos:])
    return "".join(out)
