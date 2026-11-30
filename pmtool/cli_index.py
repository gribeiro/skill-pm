"""Which ``*_cli`` module registers which ``pm`` command, so ``pm`` imports
only the ones the command it runs needs.

Every ``pm`` process used to import all the CLI modules (``cli.PLUGINS``,
the board server among them) to register their commands, about a quarter
of a CPU-second, though the lazy parser (``pmtool.lazy_parser``) then
built only the invoked command's parser. A command that isn't run needs
only its name and help (its stub in ``pm --help`` and in "invalid
choice" errors). The index lists, per module, the top-level commands it
adds with their help, and the top-level commands it adds to or changes
(``touches``). :func:`stubs_for` gives the modules ``pm`` doesn't have to
import for a command line, with their stubs.

It is derived, never stored in the repo: :data:`INDEX_FILE` is a cache in
``pmtool/__pycache__/`` (ignored by git, like Python's own bytecode). It
used to be ``pmtool/cli_index.json``, committed and rewritten by hand after
merges; any edit to a ``*_cli.py`` made it stale and two branches'
rewrites conflicted.

- An entry counts only while its module's file is unchanged (size and
  CRC-32 recorded with it). When any module is new or changed,
  :func:`current` rebuilds the whole index once (importing every module,
  as a ``pm`` without an index does) and rewrites the cache; the next
  calls are cheap again. A feature adding or editing a ``*_cli.py`` needs
  no step of its own.
- If the cache can't be written (a read-only checkout), the rebuilt index
  is used for this process only; if the build fails (a module that doesn't
  import), the stale entries are left out and their modules are imported,
  so the real error shows.
- A module whose own commands, or a command it touches, are named on the
  command line is imported. A module whose registration needs real parsers
  is recorded as ``full`` and always imported.
- Registration that touches a stub (a plugin adding ``pm kb <x>`` while
  ``kb`` is a stub) raises ``lazy_parser.NeedFull``: everything is built.
- tests/test_cli_index.py checks every entry against a real registration.

``python3 -m pmtool.cli_index --write`` rebuilds the cache by hand.
Standard library only; reading the index and the modules' bytes costs a
few milliseconds.
"""

import importlib
import json
import os
import sys
import zlib

PKG = os.path.dirname(os.path.abspath(__file__))
INDEX_FILE = os.path.join(PKG, "__pycache__", "cli_index.json")


def _file_of(module):
    return os.path.join(PKG, module.split(".", 1)[1] + ".py")


def fingerprint(module):
    """``[size, crc32]`` of ``module``'s source file, or None."""
    try:
        with open(_file_of(module), "rb") as f:
            data = f.read()
    except OSError:
        return None
    return [len(data), zlib.crc32(data)]


def load(path=None):
    """The index pm uses (:func:`current`); with ``path``, that cache
    file's entries by module as stored (maybe stale), or ``{}`` (missing or
    unreadable)."""
    if path is None:
        return current()
    try:
        with open(path) as f:
            data = json.load(f)
        return {e["module"]: e for e in data["modules"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _fresh(index, modules):
    """True when every module of ``modules`` has an entry for its file as
    it is now."""
    for mod in modules:
        e = index.get(mod)
        if e is None or fingerprint(mod) != e["fingerprint"]:
            return False
    return True


def current(modules=None, path=INDEX_FILE):
    """The index, current for ``modules`` (default ``cli.PLUGINS``): the
    cache when it is, else rebuilt (and the cache rewritten when it can
    be). On a failed build, the cache's entries that are still current."""
    if modules is None:
        from pmtool import cli
        modules = cli.PLUGINS
    index = load(path or INDEX_FILE)
    if _fresh(index, modules):
        return index
    try:
        data = build()
    except Exception:  # a module that doesn't import: import it for real
        return {m: e for m, e in index.items()
                if fingerprint(m) == e["fingerprint"]}
    try:
        _write(data, path)
    except OSError:
        pass
    return {e["module"]: e for e in data["modules"]}


def stubs_for(command, modules, index=None):
    """``{module: [(name, help), ...]}`` for the ``modules`` that needn't
    be imported when the top-level ``command`` (None: no command, as in
    ``pm --help``) runs: an unchanged entry that neither adds nor touches
    ``command``. Without ``index``, :func:`current` (so every module of
    ``modules`` has a current entry, or is imported)."""
    checked = index is None     # current() has read every module already
    if checked:
        index = current(modules)
    out = {}
    for mod in modules:
        e = index.get(mod)
        if e is None or e.get("full") or command in e["touches"]:
            continue
        if not checked and fingerprint(mod) != e["fingerprint"]:
            continue
        out[mod] = [tuple(t) for t in e["tops"]]
    return out


# ---------------------------------------------------------------- building

def _signature(rec):
    """A comparable picture of a recorded parser tree."""
    from pmtool import lazy_parser
    out = []
    for op in rec.ops:
        if isinstance(op[2], lazy_parser.LazySubparsers):
            out.append(("sub", sorted(op[2].kwargs.items()),
                        [(n, p.help, _signature(p), sorted(
                            (k, repr(v)) for k, v in p.defaults.items()))
                         for n, p in op[2].commands.items()]))
        elif isinstance(op[2], lazy_parser._Recorder):
            out.append((op[0], repr(op[1]), _signature(op[2])))
        else:
            out.append((op[0], repr(op[1]), repr(op[2])))
    return out


def _snapshot(rec):
    return {n: (p.help, _signature(p),
                sorted((k, repr(v)) for k, v in p.defaults.items()))
            for n, p in rec.commands.items()}


def build():
    """The index for this checkout: each ``cli.PLUGINS`` module registered
    in order on recorders, after the built-in registrars. A module whose
    registration needs real parsers is left out (always imported)."""
    from pmtool import cli, lazy_parser
    rec = lazy_parser.LazySubparsers(cli._SUBPARSERS)
    for register in cli.REGISTRARS:
        register(rec)
    entries = []
    for mod in cli.PLUGINS:
        before = _snapshot(rec)
        try:
            importlib.import_module(mod).register(rec)
        except lazy_parser.NeedFull:
            entries.append({"module": mod, "fingerprint": fingerprint(mod),
                            "full": True, "tops": [], "touches": []})
            continue
        after = _snapshot(rec)
        tops = [[n, rec.commands[n].help] for n in after if n not in before]
        touches = sorted(n for n in after
                         if n not in before or after[n] != before[n])
        entries.append({"module": mod, "fingerprint": fingerprint(mod),
                        "tops": tops, "touches": touches})
    return {"comment": "A cache, rebuilt by pm when a CLI module changes; "
                       "see pmtool/cli_index.py.",
            "modules": entries}


def _write(data, path=INDEX_FILE):
    """Write ``data`` to ``path`` atomically (another pm may be reading)."""
    import tempfile
    lines = [json.dumps(e, sort_keys=True, ensure_ascii=False)
             for e in data["modules"]]
    text = '{"comment": %s,\n "modules": [\n  %s\n]}\n' % (
        json.dumps(data["comment"]), ",\n  ".join(lines))
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".cli_index.", dir=folder)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write(path=INDEX_FILE):
    data = build()
    _write(data, path)
    return data


if __name__ == "__main__":  # pragma: no cover - a maintenance command
    if sys.argv[1:] != ["--write"]:
        sys.exit("usage: python3 -m pmtool.cli_index --write")
    d = write()
    print("wrote %s: %d modules" % (INDEX_FILE, len(d["modules"])))
