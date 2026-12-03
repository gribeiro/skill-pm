#!/usr/bin/env python3
"""Remove a worker's pmwork directory or sweep stale worker directories."""

import argparse
from collections import deque
from contextlib import contextmanager
import math
import os
from pathlib import Path
import pwd
import stat
import subprocess
import sys
import time


class Refusal(Exception):
    """The cleanup could not establish that a directory is safe to remove."""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal("the arguments are invalid")


def system_temp():
    # tempfile.gettempdir() honors TMPDIR, TEMP and TMP, which can point
    # anywhere. On macOS use the login user's OS-assigned temp directory.
    if sys.platform == "darwin":
        result = subprocess.run(
            ["/usr/bin/getconf", "DARWIN_USER_TEMP_DIR"], check=True,
            capture_output=True, text=True, timeout=10)
        path = Path(result.stdout.strip())
    else:
        path = Path("/tmp")
    if not path.is_absolute():
        raise Refusal("the system temp directory could not be found")
    return path


def temp_root(test_root):
    system = system_temp().resolve(strict=True)
    if test_root is None:
        return system
    root = test_root.resolve(strict=True)
    if test_root.is_symlink() or system not in root.parents or not root.is_dir():
        raise Refusal("the test root must be a directory below the system temp directory")
    return root


@contextmanager
def open_dir(path, parent):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path, flags, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


@contextmanager
def open_root(root):
    # Pin the directory using its canonical path without following a link
    # that might have been substituted since resolve().
    fd = os.open(root.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in root.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                            dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def pmwork_name(name):
    return name.startswith("pmwork.") and len(name) > len("pmwork.")


def check_target(path, root):
    if not pmwork_name(path.name) or path.parent.resolve(strict=True) != root:
        raise Refusal("the path must name a pmwork.* directory directly in the temp root")
    folder = root / path.name
    # The account home (including its pm homes) is independent of the
    # temporary HOME in a worker's environment.
    home = Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
    protected = [home, Path(__file__).resolve().parent.parent]
    for item in protected:
        # Also account for case-insensitive filesystems.
        target, guard = (Path(str(p).casefold()) for p in (folder, item))
        if target == guard or target in guard.parents or guard in target.parents:
            raise Refusal("the path overlaps the account home, a pm home or this checkout")
    return folder


def check_link(parent, target, folder, aliases):
    """Resolve link components without stepping above the worker folder."""
    pending = deque()
    hops = 0
    while True:
        if target.is_absolute():
            for alias in aliases:
                if target.is_relative_to(alias):
                    target = target.relative_to(alias)
                    parent = folder
                    break
            else:
                raise Refusal("a symlink leads outside the worker directory")
        pending.extendleft(reversed(target.parts))
        while pending:
            part = pending.popleft()
            if part == "..":
                if parent == folder:
                    raise Refusal("a symlink leads outside the worker directory")
                parent = parent.parent
                continue
            entry = parent / part
            info = entry.lstat()
            if stat.S_ISLNK(info.st_mode):
                hops += 1
                if hops > 40:
                    raise Refusal("a symlink chain could not be resolved")
                target = Path(os.readlink(entry))
                break
            if pending and not stat.S_ISDIR(info.st_mode):
                raise Refusal("a symlink chain could not be resolved")
            parent = entry
        else:
            return


def same_entry(before, after):
    return (before.st_dev, before.st_ino) == (after.st_dev, after.st_ino)


def walk(fd, current, folder, aliases, device, *, expected=None):
    """Inspect entries, or remove the entries from an earlier inspection."""
    removing = expected is not None
    names = os.listdir(fd)
    if removing and set(names) != expected.keys():
        raise Refusal("the worker directory changed during cleanup")
    entries = {}
    for name in names:
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if info.st_dev != device:
            raise Refusal("the worker directory crosses a filesystem boundary")
        children = None
        if removing:
            previous, children = expected[name]
            if (not same_entry(previous, info) or previous.st_mode != info.st_mode
                    or previous.st_mtime_ns != info.st_mtime_ns):
                raise Refusal("the worker directory changed during cleanup")
        if stat.S_ISDIR(info.st_mode):
            with open_dir(name, fd) as child:
                if not same_entry(info, os.fstat(child)):
                    raise Refusal("the worker directory changed during cleanup")
                children = walk(child, current / name, folder, aliases, device,
                                expected=children)
                if removing:
                    if not same_entry(info, os.stat(name, dir_fd=fd,
                                                    follow_symlinks=False)):
                        raise Refusal("the worker directory changed during cleanup")
                    os.rmdir(name, dir_fd=fd)
        elif removing:
            os.unlink(name, dir_fd=fd)
        elif stat.S_ISLNK(info.st_mode):
            check_link(current, Path(os.readlink(name, dir_fd=fd)), folder, aliases)
        if not removing:
            entries[name] = info, children
    return entries


def live_commands():
    """Return live command lines, or None if a live row lacks its command."""
    # macOS can momentarily show only "(name)" for a live process. Retry
    # the listing, since the missing command could name a worker folder.
    for _ in range(3):
        result = subprocess.run(
            ["/bin/ps", "-Aww", "-o", "pid=", "-o", "stat=", "-o", "command="],
            capture_output=True, text=True, errors="replace", check=True,
            timeout=10, stdin=subprocess.DEVNULL)
        commands = []
        incomplete = False
        for row in result.stdout.splitlines():
            fields = row.split(None, 2)
            if len(fields) < 2 or not fields[0].isdigit():
                raise Refusal("the process list could not be read")
            if fields[1].startswith("Z"):
                continue
            if len(fields) == 2 or (fields[2].startswith("(") and fields[2].endswith(")")):
                incomplete = True
            else:
                commands.append(fields[2])
        if result.stderr or not (commands or incomplete):
            raise Refusal("the process list could not be read")
        if not incomplete:
            return commands
    return None


@contextmanager
def candidate(path, root, root_fd, cutoff=None, commands=()):
    folder = check_target(path, root)
    name = folder.name
    info = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
    if not stat.S_ISDIR(info.st_mode):
        raise Refusal("the path must be a directory without a symlink at its root")
    if info.st_uid != os.getuid():
        raise Refusal("the worker directory belongs to another user")
    if info.st_dev != os.fstat(root_fd).st_dev:
        raise Refusal("the worker directory crosses a filesystem boundary")
    # A basename match also catches relative paths and temp-directory aliases
    # in a command line. Ambiguous matches keep the directory.
    if cutoff is not None and (info.st_mtime >= cutoff
                               or any(name in command for command in commands)):
        yield None
        return
    aliases = [folder]
    if (sys.platform == "darwin" and folder.is_relative_to("/private/var")
            and Path("/var").resolve() == Path("/private/var")):
        aliases.append(Path("/") / folder.relative_to("/private"))
    with open_dir(name, root_fd) as fd:
        if not same_entry(info, os.fstat(fd)):
            raise Refusal("the worker directory changed during cleanup")
        entries = walk(fd, folder, folder, aliases, info.st_dev)
        yield fd, info, aliases, entries


def remove(folder, root_fd, opened):
    fd, info, aliases, entries = opened
    name = folder.name
    latest = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
    if not same_entry(info, latest) or info.st_ctime_ns != latest.st_ctime_ns:
        raise Refusal("the worker directory changed during cleanup")
    walk(fd, folder, folder, aliases, info.st_dev, expected=entries)
    if not same_entry(info, os.stat(name, dir_fd=root_fd, follow_symlinks=False)):
        raise Refusal("the worker directory changed during cleanup")
    os.rmdir(name, dir_fd=root_fd)


def sweep(root, root_fd, hours, apply):
    cutoff = time.time() - hours * 3600
    commands = live_commands()
    if commands is None:
        return False

    candidates = []
    for name in sorted(os.listdir(root_fd)):
        # ps may escape control characters and undecodable bytes.
        if not pmwork_name(name) or not name.isprintable():
            continue
        path = root / name
        try:
            with candidate(path, root, root_fd, cutoff, commands) as opened:
                if opened and apply:
                    _, info, aliases, entries = opened
                    candidates.append((path, info, aliases, entries))
                elif opened:
                    print(path)
        except (Refusal, OSError, RecursionError):
            continue

    if candidates:
        # Inspect the candidates first, then check all of them against a
        # fresh listing before any directory is removed.
        commands = live_commands()
        if commands is None:
            return False
        for path, info, aliases, entries in candidates:
            if any(path.name in command for command in commands):
                continue
            with open_dir(path.name, root_fd) as fd:
                if not same_entry(info, os.fstat(fd)):
                    raise Refusal("the worker directory changed during cleanup")
                remove(path, root_fd, (fd, info, aliases, entries))
            print(path)
    return True


def main(argv=None):
    parser = Parser(description=__doc__, allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("path", type=Path, nargs="?")
    modes.add_argument("--stale", type=float, metavar="HOURS",
                       help="list unused worker directories older than HOURS")
    parser.add_argument("--apply", action="store_true",
                        help="remove the directories found by --stale")
    parser.add_argument("--test-root", type=Path, help=argparse.SUPPRESS)

    try:
        args = parser.parse_args(argv)
        if args.stale is None and args.apply:
            raise Refusal("--apply requires --stale")
        if args.stale is not None and (not math.isfinite(args.stale) or args.stale < 0):
            raise Refusal("--stale requires a finite, nonnegative number of hours")
        root = temp_root(args.test_root)
        with open_root(root) as fd:
            if args.stale is not None:
                if not sweep(root, fd, args.stale, args.apply):
                    print("The process list was incomplete and nothing was removed.",
                          file=sys.stderr)
                return 0
            with candidate(args.path, root, fd) as opened:
                remove(root / args.path.name, fd, opened)

    except Refusal as exc:
        print(f"Refusing cleanup because {exc}.", file=sys.stderr)
    except (OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError):
        print("Refusing cleanup because a path or process list could not be checked.",
              file=sys.stderr)
    else:
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
