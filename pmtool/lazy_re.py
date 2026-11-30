"""``re``, except that :func:`compile` compiles on first use.

The secret masker (``mask_rules``, ``transcript_mask``, ``text_mask``)
compiles about 120 regexes at module level; compiling them took about
30 ms of CPU on every ``pm`` call that imported the masker, used or not.
Those modules import this one as ``re``::

    from pmtool import lazy_re as re   # re.compile compiles on first use

and keep writing ``re.compile(...)``, ``re.S``, ``re.escape`` and the rest:
everything but :func:`compile` is the standard module's own.

A :class:`LazyPattern` compiles the first time any attribute is asked of
it (``.search``, ``.pattern``, ...), once, under a lock, with the same
arguments ``re.compile`` would have had, so matching is the compiled
pattern's own: the same results, the same errors (a bad pattern raises
``re.error`` at first use instead of at import; the masker's patterns
are fixed, and the masker's tests use every one). After that, the
pattern's methods and attributes are copied into the instance, so a call
costs what it costs on the pattern. Standard library only.
"""

import re as _re
import threading
from re import *  # noqa: F401,F403 - re.S, re.sub, re.error, ... as they are

_LOCK = threading.Lock()

# What a compiled pattern offers (re.Pattern's public attributes).
_ATTRS = ("search", "match", "fullmatch", "split", "findall", "finditer",
          "sub", "subn", "scanner", "pattern", "flags", "groups",
          "groupindex")


class LazyPattern:
    """``re.compile(pattern, flags)``, compiled the first time it is used."""

    def __init__(self, pattern, flags=0):
        self.__dict__["_args"] = (pattern, flags)

    def compiled(self):
        """The compiled pattern (compiling it now if not yet)."""
        rx = self.__dict__.get("_rx")
        if rx is None:
            with _LOCK:
                rx = self.__dict__.get("_rx")
                if rx is None:
                    rx = _re.compile(*self._args)
                    for a in _ATTRS:
                        self.__dict__[a] = getattr(rx, a)
                    self.__dict__["_rx"] = rx
        return rx

    def __getattr__(self, name):
        # Only called for a name not in the instance yet: before the first
        # use, or a name outside _ATTRS.
        if name.startswith("__"):
            raise AttributeError(name)
        return getattr(self.compiled(), name)

    def __setattr__(self, name, value):
        raise AttributeError("a compiled pattern is read-only")

    def __repr__(self):
        rx = self.__dict__.get("_rx")
        if rx is not None:
            return repr(rx)
        return "LazyPattern(%r, %r)" % self._args

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self

    def __reduce__(self):
        return (_re.compile, self._args)


def compile(pattern, flags=0):  # noqa: A001 - re.compile's name, on purpose
    """``re.compile``, compiled on first use (:class:`LazyPattern`)."""
    if isinstance(pattern, (_re.Pattern, LazyPattern)):
        # re.compile(compiled) returns it (and refuses flags with it)
        if isinstance(pattern, LazyPattern):
            pattern = pattern.compiled()
        return _re.compile(pattern, flags)
    return LazyPattern(pattern, flags)


def __getattr__(name):
    # anything ``re`` has outside its __all__: the standard module's own
    return getattr(_re, name)
