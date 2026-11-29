// PM local board: Activity feed sentences for archiving and restoring a
// squad (pmtool/squad_archive.py, README_AGENTS.md "Archiving a squad").
// Both refetch the board (neither is registered quiet or off the board):
// the squad leaves or rejoins /api/squads and the squad filter.
import { eventKind, feature } from "/core.js";

function who(by) { return by === "pm" ? "The PM" : "You"; }

eventKind("squad_archive", { sentence: function (d) {
  var open = (d.open || []).filter(function (i) { return i.kind !== "lead_running" && i.kind !== "branch_unchecked"; }).length;
  var s = who(d.by) + " archived squad " + (d.squad || "?");
  if (d.stopped) s += " and stopped its lead";
  if (open) s += " with " + open + (open === 1 ? " thing" : " things") + " still open";
  return [s];
} });

eventKind("squad_restore", { sentence: function (d) {
  return [who(d.by) + " restored squad " + (d.squad || "?")];
} });

feature({ name: "squad-archive-feed", order: 427 });
