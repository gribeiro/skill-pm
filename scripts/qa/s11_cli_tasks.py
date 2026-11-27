#!/usr/bin/env python3
"""Print detail, notes and comments of the Sprint 11 CLI tasks (read-only: pm task show)."""
import json
import subprocess
import sys

SLUGS = sys.argv[1:] or [
    "plugins-doc-freeze", "stale-burnup-code-paths", "logo-from-tokens",
    "plugin-test-depends-on-test-order-touch-header-w",
    "docs-squads-spike-md-says-background-agents-keep",
    "more-activity-feed-noise-and-the-inbox-wording-d",
    "leftovers-from-the-first-qa-fix-batch", "inbox-follow-ups",
    "repo-leftovers-4", "flaky-merge-lock-wait",
    "qa-bug-inbox-limit-not-validated", "qa-bug-serial-tests-run-qa-suite",
    "qa-bug-inbox-badge-counts-waiting-only",
]

for slug in SLUGS:
    out = subprocess.run(["pm", "task", "show", slug, "--json"],
                         capture_output=True, text=True)
    if out.returncode:
        print("==", slug, "ERROR", out.stderr)
        continue
    t = json.loads(out.stdout)
    print("=" * 20, slug, t["status"], t.get("labels"), t.get("notes"))
    print(t["detail"])
    if t.get("children"):
        print("-- children:", [c if isinstance(c, str) else c.get("slug")
                               for c in t["children"]])
    if t.get("runs"):
        print("-- verdict:", t["runs"][-1].get("verdict"))
    for c in t.get("comments", []):
        print("-- comment", c.get("author"), ":", c.get("body") or c.get("text"))
    for e in t.get("events", []):
        if e["kind"] == "merge":
            print("-- merge", e["data"].get("merge_sha"))
    print()
