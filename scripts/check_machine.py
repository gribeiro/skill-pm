"""Measure suspend time and take one name-only CPU snapshot."""

import math
import os
import re
import subprocess
import sys
import time

LIMIT = 3
ELAPSED = re.compile(r"(?:\d+-)?(?:\d+:)?\d{2}:\d{2}")


def sample():
    before = time.monotonic()
    wall = time.time()
    return wall, (before + time.monotonic()) / 2


def outside_cpu(root):
    """Return the busiest processes outside the run's groups, or None
    when ps gave no usable answer. Descendants can open their own groups
    (forked tests, Chrome, watchdogs), so walk parent links in the same
    snapshot before excluding groups."""
    try:
        proc = subprocess.run(
            ["ps", "-Aww", "-o", "pid=,ppid=,pgid=,pcpu=,etime=,comm="],
            capture_output=True, text=True, errors="replace", timeout=2,
            env=dict(os.environ, LC_ALL="C"))
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode:
        return None

    rows, children = {}, {}
    for line in proc.stdout.splitlines():
        fields = line.split(None, 5)
        if len(fields) != 6:
            continue
        try:
            pid, parent, group = map(int, fields[:3])
            cpu = float(fields[3])
        except ValueError:
            continue
        elapsed, command = fields[4:]
        name = "".join(c for c in os.path.basename(command) if c.isprintable())
        rows[pid] = (group, cpu, elapsed, name.strip()[:80])
        children.setdefault(parent, []).append(pid)

    if root not in rows:
        return None
    groups, seen = set(), set()
    pending = [root]
    while pending:
        pid = pending.pop()
        if pid in seen:
            continue
        seen.add(pid)
        groups.add(rows[pid][0])
        pending.extend(children.get(pid, ()))

    busiest = [(cpu, elapsed, name) for group, cpu, elapsed, name in rows.values()
               if group not in groups and math.isfinite(cpu) and cpu > 0
               and ELAPSED.fullmatch(elapsed) and name]
    return sorted(busiest, key=lambda row: -row[0])[:LIMIT]


def snapshot(start, root):
    wall, mono = sample()
    sleep = max(0.0, (wall - start[0]) - (mono - start[1]))
    return sleep, outside_cpu(root)


def format_snapshot(at, evidence):
    sleep, processes = evidence
    lines = [f"Machine sleep ({at}): {sleep:.1f}s"]
    if processes is None:
        lines.append("  Outside CPU: unavailable")
    elif not processes:
        lines.append("  Outside CPU: none reported")
    else:
        lines.extend(f"  Outside CPU: {cpu:.1f}%, elapsed {elapsed}, {name}"
                     for cpu, elapsed, name in processes)
    return "\n".join(lines)


if __name__ == "__main__":
    if sys.argv[1:] == ["start"]:
        print(*sample())
    else:
        at, root, start = sys.argv[1:]
        print(format_snapshot(at, snapshot(tuple(map(float, start.split())),
                                           int(root))))
