"""List the qa+bug tasks filed since a date (default: the Sprint 18 QA pass).

Read-only: runs `pm task list --label bug --all --json` against the project
store. Prints slug, priority, status, sprint, created and the title, one
per line, oldest first. Used by docs/qa/sprint-18.md.
Usage: python3 scripts/qa/s18_bugs.py [SINCE]   (SINCE like 2026-11-29)
"""
import json
import subprocess
import sys


def main(argv):
    since = argv[1] if len(argv) > 1 else "2026-11-29"
    out = subprocess.run(["pm", "task", "list", "--label", "bug", "--all", "--json"],
                         capture_output=True, text=True)
    if out.returncode:
        print("ERROR: %s" % (out.stdout + out.stderr))
        return 1
    tasks = json.loads(out.stdout).get("tasks", [])
    rows = []
    for t in tasks:
        labels = t.get("labels") or []
        if "qa" not in labels:
            continue
        if (t.get("created") or "") < since:
            continue
        rows.append(t)
    rows.sort(key=lambda t: t.get("created") or "")
    for t in rows:
        print("%s | %s | %s | %s | %s | %s" % (
            t["slug"], t.get("priority"), t.get("status"), t.get("sprint"),
            t.get("created"), t.get("title")))
    print("%d qa+bug tasks created since %s" % (len(rows), since))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
