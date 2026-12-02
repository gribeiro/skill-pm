"""Approved roadmap goals reach the PM and become sprints and tasks
(roadmap-handoff; the roadmap itself is :mod:`pmtool.roadmap`, contract in
``docs/roadmap.md``, section 11).

The user's rule: the PM creates sprints and tasks only for goals the user
approved. So:

* :func:`to_plan` is the list the PM has to plan: the approved items, in
  order (``roadmap_to_plan`` in ``pm status --json`` and ``pm orient
  --json``, a "Roadmap goals to plan" line in their text), as
  :func:`pmtool.request_goal.goals_to_plan` is for goal requests.
* The PM plans each one as a sprint: ``pm sprint add NAME --goal ...``,
  its tasks with ``pm task add SLUG TITLE --sprint NAME --roadmap ID``
  (:func:`task_source`: the item must be approved, or planned into that
  same sprint; the task's task_add event records ``source:
  "roadmap:<id>"``, as ``--request N`` records ``request:<id>``: no new
  column), then ``pm roadmap planned ID --sprint NAME``.
* A task's link back: :func:`task_link` (``roadmap_item`` in ``pm task
  show --json``); an item's tasks: ``tasks`` and ``task_count`` on every
  item (:func:`pmtool.roadmap.linked_tasks`).
* ``pm sprint delete`` of a sprint an item was planned into puts the item
  back to approved (:func:`pmtool.roadmap.unplan_sprint`, called by
  :func:`pmtool.sprint_delete.delete_sprint`).

Standard library only.
"""

from pmtool import roadmap as rm, sprint_text

PLAN_HINT = ("pm roadmap show; plan each as a sprint with pm sprint add NAME "
             "--goal ..., pm task add SLUG TITLE --sprint NAME --roadmap ID, "
             "then pm roadmap planned ID --sprint NAME")


def to_plan(conn, project):
    """``[{id, position, title, goal, rationale, approved_at, tasks,
    pm_ack, pm_waiting}]``: the approved items not planned yet, in the
    user's order (``tasks``: the ones already filed for it with
    ``--roadmap``, in any sprint; ``pm_ack``: ``{at, note}`` once the PM
    acknowledged it with ``pm roadmap ack``; ``pm_waiting``: ``{since}``
    while it waits on the PM: not acknowledged, or acknowledged more than
    :data:`pmtool.roadmap.ACK_FRESH_MINUTES` ago). Proposed and removed
    items are never in it."""
    return [{k: i[k] for k in ("id", "position", "title", "goal",
                               "rationale", "approved_at", "tasks",
                               "pm_ack", "pm_waiting")}
            for i in rm.approved_items(conn, project)]


def unacknowledged(items):
    """The entries of :func:`to_plan` the PM hasn't acknowledged: what
    ``needs_pm`` and ``pm request wait`` count."""
    return [i for i in items if isinstance(i, dict) and i.get("pm_waiting")]


def fmt_line(items, user=True):
    """``pm status``'s and ``pm orient``'s line for :func:`to_plan`. The
    titles (the product owner run's words) are quoted when an agent reads
    it (``user`` False; :mod:`pmtool.ref_fence`)."""
    from pmtool import ref_fence
    def bits(i):
        out = []
        if i["tasks"]:
            out.append("%d task%s filed" % (
                len(i["tasks"]), "" if len(i["tasks"]) == 1 else "s"))
        if not i.get("pm_waiting"):
            out.append("acknowledged")
        return " (%s)" % ", ".join(out) if out else ""
    return "Roadmap goals to plan (approved by the user): %s (%s)" % (
        "; ".join("#%d %s%s" % (i["id"], ref_fence.quote(i["title"],
                                                         user=user), bits(i))
                  for i in items), PLAN_HINT)


def task_source(conn, project, iid, sprint, environ=None):
    """``"roadmap:<id>"``, the ``source`` of a task ``pm task add
    --roadmap ID`` files into ``sprint``. Refused (ValueError, or
    :class:`pmtool.roadmap.Refused` for the caller) unless the caller is
    the PM or the user, the item is approved (or already planned into this
    same sprint) and the task goes into a sprint."""
    c = rm.caller(conn, project, environ)
    if c["as"] not in rm.ALLOWED["planned"]:
        raise rm.Refused(
            "`pm task add --roadmap` is for the PM or you, and this is %s: "
            "the PM files the tasks of a roadmap goal the user approved"
            % c["who"])
    item = rm.get_item(conn, project, iid)
    n = item["id"]
    if item["state"] == "proposed":
        raise ValueError(
            "roadmap item #%d is proposed, not approved: tasks are filed "
            "only for goals the user approved (they approve it on the "
            "board's Roadmap view or with pm roadmap approve %d)" % (n, n))
    if item["state"] == "removed":
        raise ValueError("roadmap item #%d was removed by the user: nothing "
                         "is filed for it" % n)
    sprint = " ".join(str(sprint or "").split())
    if not sprint:
        raise ValueError("a roadmap goal's tasks go into its sprint: add it "
                         "with pm sprint add NAME --goal ... and give "
                         "--sprint NAME")
    if item["state"] == "planned" and item["sprint"] != sprint:
        raise ValueError("roadmap item #%d is planned as sprint %s: file its "
                         "tasks with --sprint %s" % (
                             n, sprint_text.named(item["sprint"], quoted=False),
                             sprint_text.named(item["sprint"])))
    return rm.SOURCE + str(n)


def task_link(conn, project, task):
    """``{id, title, state, sprint}`` of the roadmap item task row ``task``
    was filed for (its latest task_add event's ``source``), or None."""
    row = conn.execute(
        "SELECT json_extract(data, '$.source') FROM events WHERE kind ="
        " 'task_add' AND task_id = ? ORDER BY id DESC LIMIT 1",
        (task["id"],)).fetchone()
    src = (row[0] if row else None) or ""
    if not isinstance(src, str) or not src.startswith(rm.SOURCE):
        return None
    try:
        item = rm.get_item(conn, project, src[len(rm.SOURCE):])
    except (KeyError, ValueError):
        return None
    return {k: item[k] for k in ("id", "title", "state", "sprint")}


def fmt_link(link):
    """``pm task show``'s line for :func:`task_link`."""
    from pmtool.sprint_label import sprint_label
    state = link["state"]
    if state == "planned":
        state = "planned as %s" % sprint_label(link["sprint"], lower=True)
    return "  roadmap goal: #%d %s (%s)" % (link["id"], link["title"], state)


def add_status(conn, project, data, exists, lines=None):
    """Put ``roadmap_to_plan`` in ``data`` (``[]`` for a project not in the
    DB) and, when there is any and ``lines`` is given, its line."""
    data["roadmap_to_plan"] = to_plan(conn, project) if exists else []
    if lines is not None and data["roadmap_to_plan"]:
        lines.append(fmt_line(data["roadmap_to_plan"]))
    return data["roadmap_to_plan"]

