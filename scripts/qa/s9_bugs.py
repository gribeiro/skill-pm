"""List the QA bug tasks (labels qa + bug) and the triage items QA filed.

Read-only: runs `pm task list --label qa|bug --json --all` and
`pm triage list --json`. Used by the Sprint 9 report (docs/qa/sprint-9.md).
Usage: python3 scripts/qa/s9_bugs.py
"""
import json
import subprocess
import sys


def pm_json(*args):
    out = subprocess.run(["pm"] + list(args) + ["--json"],
                         capture_output=True, text=True)
    if out.returncode:
        print("ERROR pm %s: %s" % (" ".join(args), out.stdout + out.stderr))
        return {}
    return json.loads(out.stdout)


def main():
    tasks = {}
    for label in ("qa", "bug"):
        for t in pm_json("task", "list", "--label", label, "--all").get("tasks", []):
            tasks[t["slug"]] = t
    print("Tasks labelled qa and bug:")
    for slug, t in sorted(tasks.items()):
        labels = t.get("labels") or []
        if "qa" in labels and "bug" in labels:
            print("  %s %s [%s] %s" % (slug, t.get("priority"), t.get("status"),
                                       t.get("title")))
    print("Tasks labelled bug only (not qa):")
    for slug, t in sorted(tasks.items()):
        labels = t.get("labels") or []
        if "bug" in labels and "qa" not in labels:
            print("  %s %s [%s] %s" % (slug, t.get("priority"), t.get("status"),
                                       t.get("title")))
    data = pm_json("triage", "list", "--status", "all")
    items = data.get("items", data if isinstance(data, list) else [])
    print("Triage items:")
    for it in items:
        print("  #%s [%s -> %s] from=%s source=%s: %s" % (
            it.get("id"), it.get("status"), it.get("task") or it.get("reason") or "-",
            it.get("from_task"), it.get("source"), (it.get("title") or "")[:140]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
