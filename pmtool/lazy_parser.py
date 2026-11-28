"""The ``pm`` parser, built for the command being run only.

``pm`` has about 150 subcommands. Building all their argparse parsers
took about 70 ms of CPU on every call, most of it in ``add_parser`` and
``add_argument``, while a call needs one of them. So :func:`cli.
build_parser` with ``lazy=True`` (what :func:`cli.main` uses) runs every
registrar against recorders instead (cheap: a list of calls per command),
then builds real parsers only along the path the command line names
(``pm task add ...``: ``task``, then ``add``). Every other command at each
level gets a stub with its name and help only, so ``pm --help``, ``pm
task --help`` and the "invalid choice" errors list exactly what a full
build lists.

Correctness never depends on guessing right:

- A stub that argparse does pick (a command line the pre-scan misread,
  such as an abbreviated option before the command) parses to
  :data:`STUB`; ``cli`` then builds everything and parses again.
- Registration code that touches a parser in a way the recorders don't
  model raises :class:`NeedFull`, and ``cli`` builds everything.

Registrars and plugins see the same API as before: :func:`cli.
add_command`, :func:`cli.subcommands`, ``.choices`` (name to parser),
``add_argument``, ``add_argument_group``, ``add_mutually_exclusive_group``,
``add_subparsers``, ``set_defaults``, ``get_default``. ``cli.build_parser()``
without ``lazy`` (tests, ``pm`` docs checks) builds everything, as before.
"""

import argparse

STUB = "_pm_stub"           # set on the namespace when a stub was parsed
_REST = "_pm_stub_rest"     # a stub's catch-all positional


class NeedFull(BaseException):
    """Registration needs real parsers: build everything instead.

    A BaseException so a plugin's guarded ``configure`` hook (which
    catches Exception) can't swallow it and drop its command."""


class _Recorder:
    """What registration did to one parser or argument group."""

    _OWN = ("ops", "name", "help", "defaults")

    def __init__(self):
        self.ops = []

    def __setattr__(self, attr, value):
        if attr not in self._OWN:
            raise NeedFull(attr)
        object.__setattr__(self, attr, value)

    def add_argument(self, *args, **kwargs):
        self.ops.append(("arg", args, kwargs))

    def add_argument_group(self, *args, **kwargs):
        g = _Recorder()
        self.ops.append(("group", (args, kwargs), g))
        return g

    def add_mutually_exclusive_group(self, **kwargs):
        g = _Recorder()
        self.ops.append(("mutex", kwargs, g))
        return g

    def __getattr__(self, attr):
        if attr.startswith("__"):
            raise AttributeError(attr)
        raise NeedFull(attr)

    def args(self):
        """Every recorded ``add_argument`` (groups included)."""
        for op in self.ops:
            if op[0] == "arg":
                yield op[1], op[2]
            elif op[0] in ("group", "mutex"):
                for a in op[2].args():
                    yield a


class LazyParser(_Recorder):
    """A command's parser, recorded (see the module docstring)."""

    def __init__(self, name, func, help):
        super().__init__()
        self.name = name
        self.help = help
        self.defaults = {"func": func} if func is not None else {}

    def add_subparsers(self, **kwargs):
        s = LazySubparsers(kwargs)
        self.ops.append(("sub", None, s))
        return s

    def set_defaults(self, **kwargs):
        self.defaults.update(kwargs)

    def get_default(self, dest):
        if dest in self.defaults:
            return self.defaults[dest]
        for args, kwargs in self.args():
            if _dest(args, kwargs) == dest:
                return kwargs.get("default")
        return None

    def subparsers(self):
        for op in self.ops:
            if op[0] == "sub":
                return op[2]
        return None


class IndexStub(LazyParser):
    """A command added from ``pmtool.cli_index`` without importing its
    module: a name and a help line only. Anything that would change it or
    look inside it (a plugin adding ``pm <it> <new>``) needs the real
    registration: :class:`NeedFull`."""

    def __init__(self, name, help):
        super().__init__(name, None, help)

    def _need_full(self, *args, **kwargs):
        raise NeedFull(self.name)

    add_argument = add_argument_group = add_mutually_exclusive_group = \
        add_subparsers = set_defaults = get_default = subparsers = _need_full


class LazySubparsers:
    """A recorded ``add_subparsers()``: its commands by name."""

    def __init__(self, kwargs=None):
        object.__setattr__(self, "kwargs", dict(kwargs or {}))
        object.__setattr__(self, "commands", {})

    def __setattr__(self, attr, value):
        # sub.required = True after add_subparsers(): replayed as the
        # keyword argument it is.
        if attr not in ("required", "metavar", "dest", "help", "title",
                        "description"):
            raise NeedFull(attr)
        self.kwargs[attr] = value

    def add(self, name, func, help):
        p = LazyParser(name, func, help)
        self.commands[name] = p
        return p

    def add_stub(self, name, help):
        """A command whose module isn't imported (:class:`IndexStub`)."""
        p = IndexStub(name, help)
        self.commands[name] = p
        return p

    @property
    def choices(self):
        return self.commands

    # The plugin kernel drops a command whose configure hook failed by
    # editing these (pmtool.plugins.kernel._drop_parser).
    @property
    def _name_parser_map(self):
        return self.commands

    @property
    def _choices_actions(self):
        return []

    @_choices_actions.setter
    def _choices_actions(self, value):
        pass

    def __getattr__(self, attr):
        if attr.startswith("__"):
            raise AttributeError(attr)
        raise NeedFull(attr)


def _dest(args, kwargs):
    if "dest" in kwargs:
        return kwargs["dest"]
    longs = [a for a in args if a.startswith("--")]
    name = (longs or list(args) or [""])[0]
    return name.lstrip("-").replace("-", "_")


_NO_VALUE = ("store_true", "store_false", "store_const", "append_const",
             "count", "help", "version")


def value_options(recorder):
    """The option strings of ``recorder``'s arguments that take a value."""
    out = set()
    for args, kwargs in recorder.args():
        if not args or not args[0].startswith("-"):
            continue
        action = kwargs.get("action")
        if (isinstance(action, str) and action in _NO_VALUE) or \
                kwargs.get("nargs") == 0:
            continue
        if action is not None and not isinstance(action, str):
            continue  # a custom Action class: can't tell, treat as a flag
        out.update(args)
    return out


def next_command(tokens, value_opts):
    """``(index, name)`` of the first positional in ``tokens``, skipping
    options and the values of ``value_opts`` (exact, ``--opt=v``, an
    unambiguous ``--prefix``, or ``-pVALUE``); ``(None, None)`` if none."""
    longs = [o for o in value_opts if o.startswith("--")]
    skip = False
    for i, t in enumerate(tokens):
        if skip:
            skip = False
            continue
        if t == "--":
            return (i + 1, tokens[i + 1]) if i + 1 < len(tokens) else \
                (None, None)
        if not t.startswith("-") or t == "-":
            return i, t
        if "=" in t and t.startswith("--"):
            continue
        if t in value_opts or (t.startswith("--") and
                               any(o.startswith(t) for o in longs)):
            skip = True
        # -pVALUE (value attached) and flags take nothing more
    return None, None


def build(lazy, real_sub, tokens, add_real, value_opts):
    """Fill the real subparsers action ``real_sub`` from ``lazy``: the
    command ``tokens`` names (with what follows it) as a real parser,
    every other one as a stub. ``add_real(sub, name, func, help)`` makes
    a real command parser (``cli.add_command``); ``value_opts``: options
    at this level that take a value."""
    i, name = next_command(tokens, value_opts)
    for cname, cmd in lazy.commands.items():
        if cname == name:
            p = add_real(real_sub, cname, None, cmd.help)
            _replay(cmd, p, cmd, tokens[i + 1:], add_real, value_opts)
        else:
            stub = real_sub.add_parser(cname, help=cmd.help, add_help=False)
            stub.add_argument(_REST, nargs=argparse.REMAINDER,
                              help=argparse.SUPPRESS)
            stub.set_defaults(**{STUB: True})


def _replay(rec, target, cmd, rest, add_real, parent_opts):
    for op in rec.ops:
        kind = op[0]
        if kind == "arg":
            target.add_argument(*op[1], **op[2])
        elif kind == "group":
            args, kwargs = op[1]
            _replay(op[2], target.add_argument_group(*args, **kwargs), cmd,
                    rest, add_real, parent_opts)
        elif kind == "mutex":
            _replay(op[2], target.add_mutually_exclusive_group(**op[1]),
                    cmd, rest, add_real, parent_opts)
        elif kind == "sub":
            real_sub = target.add_subparsers(**op[2].kwargs)
            build(op[2], real_sub, rest, add_real,
                  parent_opts | value_options(cmd))
    if rec is cmd and cmd.defaults:
        target.set_defaults(**cmd.defaults)
