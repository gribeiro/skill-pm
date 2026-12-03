"""Machine diagnostics carried by check.sh and run_tests.py output."""

import re

SLEEP = re.compile(
    r"Machine sleep \((check-end|check-stopped|test-run-end|flaky|timeout)\): "
    r"(\d+\.\d)s")
CPU = re.compile(r"  Outside CPU: (\d+\.\d)%, elapsed "
                 r"((?:\d+-)?(?:\d+:)?\d{2}:\d{2}), ([^\r\n]{1,80})")


def machine_diagnostics(output):
    diagnostics = []
    lines = output.splitlines()
    for i, line in enumerate(lines):
        match = SLEEP.fullmatch(line)
        if not match:
            continue
        at, seconds = match.groups()
        processes = []
        for row in lines[i + 1:i + 4]:
            cpu = CPU.fullmatch(row)
            if not cpu:
                break
            percent, elapsed, command = cpu.groups()
            processes.append({"command": command, "cpu_percent": float(percent),
                              "elapsed": elapsed})
        if not processes:
            following = lines[i + 1:i + 2]
            if following == ["  Outside CPU: unavailable"]:
                processes = None
            elif following != ["  Outside CPU: none reported"]:
                continue
        record = {"at": at, "sleep_seconds": float(seconds),
                  "outside_processes": processes}
        if at == "flaky" and i and lines[i - 1].startswith("FLAKY: "):
            record["test"] = lines[i - 1][7:].split(" :: ", 1)[0][:300]
        diagnostics.append(record)
    return diagnostics


def tests_brief(tests):
    if not tests:
        return None
    brief = {"returncode": tests["returncode"], "seconds": tests["seconds"]}
    if tests.get("machine"):
        brief["machine"] = tests["machine"]
    return brief
