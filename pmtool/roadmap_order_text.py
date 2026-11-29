"""Text for ``pm roadmap item move`` (:mod:`pmtool.roadmap_order`; the
user reads it, at a terminal: only the user moves goals)."""


def _goal(g):
    return "#%d %s" % (g["item"], g["title"])


def fmt_move(mv):
    """The lines for a move, a dry run or an undo."""
    it = mv["item"]
    if not mv["changed"]:
        return ("roadmap item #%d is now at position %d (it was there "
                "already: nothing changed)" % (it["id"], mv["to"]))
    where = ""
    if mv["ahead_of"]:
        where = ", ahead of " + _goal(mv["ahead_of"])
    elif mv["behind"]:
        where = ", behind " + _goal(mv["behind"])
    if mv["undo_of"] is not None:
        head = ("%s the order from before the move of #%d %s" % (
            "would put back" if mv["dry_run"] else "put back", it["id"],
            it["title"]))
    elif mv["dry_run"]:
        head = "roadmap item #%d would be at position %d (%s%s)" % (
            it["id"], mv["to"], it["title"], where)
    else:
        head = "roadmap item #%d is now at position %d (%s%s)" % (
            it["id"], mv["to"], it["title"], where)
    lines = [head]
    if mv["dry_run"]:
        lines.append("  new order: " + "; ".join(
            "%d. #%d %s" % (g["position"], g["id"], g["title"])
            for g in mv["goals"]))
    for p in mv["pairs"]:
        lines.append("  %s%s" % (p["text"], " (%s)" % p["note"]
                                 if p["note"] else ""))
    for w in mv["warnings"]:
        lines.append("  warning: " + w["text"])
    if mv["next_sprint"] != mv["next_sprint_before"]:
        lines.append("  next planned sprint: %s (was %s)" % (
            mv["next_sprint"] or "none", mv["next_sprint_before"] or "none"))
    if mv["dry_run"]:
        lines.append("  dry run: nothing changed")
    elif mv["undo_of"] is not None:
        lines.append("  pm roadmap item move --undo again redoes the move")
    else:
        lines.append("  pm roadmap item move --undo puts the order back")
    return "\n".join(lines)
