"""Task changes when a worker hands the card back to the PM."""

from pmtool import db


def move(conn, project, task, run, status, note=None):
    """Inside the finish transaction, hand back an eligible card."""
    if task["status"] != "in_progress" or task["owner"] == "you":
        return
    fields = {"status": status, "owner": "pm"}
    if note is not None:
        fields["notes"] = note
    db.update_task(conn, project, task["slug"], log_extra={"run": run},
                   **fields)


def moved_since_start(conn, task):
    """A move after the latest start counts even if the card moved back."""
    return conn.execute(
        "SELECT 1 FROM events WHERE task_id = ? AND kind = 'status'"
        " AND id > (SELECT MAX(id) FROM events WHERE task_id = ?"
        " AND kind = 'run_start') LIMIT 1", (task["id"], task["id"])
    ).fetchone() is not None
