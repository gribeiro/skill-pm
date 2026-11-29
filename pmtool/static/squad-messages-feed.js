// PM local board: Activity feed sentence for a squad's message thread
// (pmtool/squad_messages.py, docs/squad-messages.md, section 8). The
// board's task lists don't change with it (board: false); the squad's
// page reloads its thread on this kind.
import { eventKind, feature } from "/core.js";

function who(d) {
  if (d.author === "lead") return "The lead of squad " + d.squad;
  return d.author === "pm" ? "The PM" : "You";
}

eventKind("squad_message", { board: false, sentence: function (d) {
  var to = d.author === "lead" ? "" : " to squad " + d.squad;
  var verb = d.kind === "question" ? " asked you: "
    : d.kind === "answer" ? " answered the lead of squad " + d.squad + ": " : " said" + to + ": ";
  return [who(d) + verb + (d.preview || "")];
} });

feature({ name: "squad-messages-feed", order: 425 });
