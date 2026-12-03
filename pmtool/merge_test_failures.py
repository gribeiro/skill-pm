"""Summaries of failed test commands from scripts/run_tests.py output."""

import re

from pmtool import flaky

MAX_FAILURES = 50
MAX_TEST = 300
MAX_ERROR = 300
HEADER = re.compile(r"(FAIL|ERROR): (.+?)  \[.+\]")
BLOCK_START = "=" * 70
DIVIDER = "-" * 70


def _first_error(lines, start):
    """Skip traceback frames to the first line of the exception."""
    for i in range(start, len(lines)):
        line = lines[i]
        if line in (BLOCK_START, DIVIDER):
            break
        if line and not line[0].isspace() and not line.startswith("Traceback ("):
            return line[:MAX_ERROR]
    return ""


def parse(output):
    """Summarize the final failure blocks and the runner's retry reports."""
    retried = flaky.parse(output)
    seen = {row["test"] for row in retried}
    failures = []
    lines = output.splitlines()
    for i in range(1, len(lines) - 1):
        if lines[i - 1] != BLOCK_START or lines[i + 1] != DIVIDER:
            continue
        match = HEADER.fullmatch(lines[i])
        if not match:
            continue
        kind, test = match.groups()
        test = " ".join(test.split())
        if not test or test in seen:
            continue
        seen.add(test)
        failures.append({"test": test[:MAX_TEST], "kind": kind,
                         "error": _first_error(lines, i + 2)})
        if len(failures) >= MAX_FAILURES:
            break
    summary = {"failed_tests": failures}
    if retried:
        summary["flaky"] = [dict(row, test=row["test"][:MAX_TEST])
                            for row in retried]
    return summary


def text_lines(summary):
    from pmtool import ref_fence
    quote = ref_fence.quote
    lines = []
    if summary["failed_tests"]:
        lines.append("Failed tests:")
        for row in summary["failed_tests"]:
            error = ": " + quote(row["error"], MAX_ERROR) if row["error"] else ""
            lines.append("  %s %s%s" % (row["kind"], quote(row["test"], MAX_TEST),
                                        error))
    lines.extend(flaky.text_lines(summary.get("flaky", ())))
    return lines
