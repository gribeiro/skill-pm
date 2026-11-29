// PM local board: Activity feed sentence for a wake of a squad's lead
// (pmtool/squad_reach.py, docs/squad-messages.md, section 12.6): a new
// message resumed a stopped lead, or could not. The squad's page shows the
// same words as a notice in the thread.
import { eventKind, feature } from "/core.js";

function range(d) {
  return d.first === d.upto ? "message #" + d.first
    : "messages #" + d.first + " to #" + d.upto;
}

eventKind("squad_wake", { board: false, sentence: function (d) {
  if (d.ok) return ["Woke the lead of squad " + d.squad + " with " + range(d)];
  return ["The lead of squad " + d.squad + " could not be woken: " + (d.why || "unknown reason")];
} });

feature({ name: "squad-wake-feed", order: 426 });
