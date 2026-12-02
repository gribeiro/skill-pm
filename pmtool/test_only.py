"""``pm test --only NAME``: run some of the project's tests, never a command.

An agent on the tight trust profile has ``Bash(git *)`` and ``Bash(pm *)``
only: it can't run ``python3 -m unittest tests.test_x`` itself, and the
project's test command has no Bash entry of its own (a prefix pattern
would also allow any text after the command; see the note above
``squad_runtime.allow_list``). So ``pm test --only NAME`` (repeatable)
passes test names to the stored command, which stays exactly what the
project stored:

- each NAME is checked here first: 1 to :data:`MAX_LEN` characters,
  letters, digits, ``_``, ``.`` and ``/`` only, not starting with ``.``,
  ``/`` or ``-``, no ``..``; at most :data:`MAX_NAMES` of them. No shell
  metacharacter, space, option or path outside the work tree gets through;
- the names reach the command in the environment variable :data:`ENV`,
  space-separated, never pasted into the shell text pm runs;
- only a project whose command reads :data:`ENV` takes them: the project
  pref :data:`PREF` is ``true`` (``pm prefs set test.only true``, once the
  command reads it). Elsewhere ``pm test --only`` refuses rather than run
  the whole suite and call it the named one.

Every run of a test command (pm test, pm review, pm merge, pm squad
integrate) gets an environment without :data:`ENV` unless ``--only``
gave names (:func:`env`): a value inherited from pm's own environment can
never narrow a merge's tests. This repository's ``scripts/check.sh`` reads
it, checks each name again the same way, and runs only those test
modules, classes or tests (after compiling).
"""

import os
import re

ENV = "PM_TEST_ONLY"
PREF = "test.only"
MAX_NAMES = 50
MAX_LEN = 200
NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./]*$")


def check(names):
    """``names`` as a list, each checked; ValueError in plain words."""
    out = []
    for n in names or ():
        if not isinstance(n, str) or not n or len(n) > MAX_LEN \
                or not n.isascii() or not NAME_RE.match(n) \
                or ".." in n or "//" in n:
            raise ValueError(
                "--only takes a test module, class, test or file, e.g. "
                "test_cli, test_cli.CLITest.test_version or tests/test_cli.py:"
                " letters, digits, '_', '.' and '/' only, starting with a "
                "letter, digit or '_', no '..', at most %d characters; not %r"
                % (MAX_LEN, n))
        if n not in out:
            out.append(n)
    if len(out) > MAX_NAMES:
        raise ValueError("--only takes at most %d names (got %d): run the "
                         "whole command instead" % (MAX_NAMES, len(out)))
    return out


def enabled(conn, project):
    """Whether the project says its test command reads :data:`ENV`."""
    from pmtool import prefs
    try:
        v = prefs.get_pref(conn, PREF, project)
    except KeyError:  # project not registered yet
        v = prefs.get_pref(conn, PREF)
    return v is True


def refusal(project):
    return ("project %r's test command does not say it takes a list of "
            "tests, so pm test --only would run all of it: pm passes the "
            "names in $%s, and only to a command that reads it. Once the "
            "command does, the user turns it on with pm prefs set %s true; "
            "until then run pm test without --only" % (project, ENV, PREF))


def env(only=None, base=None):
    """The environment a test command runs in: ``base`` (default
    ``os.environ``) without :data:`ENV`, plus :data:`ENV` when ``only``
    (names :func:`check` passed) is given."""
    out = {k: v for k, v in (os.environ if base is None else base).items()
           if k != ENV}
    if only:
        out[ENV] = " ".join(check(only))
    return out
