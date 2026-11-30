// PM local board: Activity feed sentences for the roadmap's events
// (pmtool/roadmap.py, docs/roadmap.md, section 8). The Roadmap view
// (roadmap.js) reloads on these kinds; the board's task lists don't
// change with them (board: false).
import { eventKind, feature } from "/core.js";

function who(by) {
  return by === "owner" ? "The product owner" : by === "pm" ? "The PM" : "You";
}

eventKind("roadmap_vision", { board: false, sentence: function (d) {
  return [who(d.by) + (d.chars ? " updated the roadmap's vision" : " cleared the roadmap's vision")];
} });

eventKind("roadmap_message", { board: false, sentence: function (d) {
  var verb = d.kind === "questions" ? " asked on the roadmap: " : d.kind === "answers" ? " answered on the roadmap: " : " said on the roadmap: ";
  return [who(d.author) + verb + (d.preview || "")];
} });

var VERBS = {
  add: "proposed", update: "edited", move: "moved", remove: "removed", restore: "restored",
  approve: "approved", unapprove: "took back the approval of", planned: "planned",
  unplan: "put back to approved", ack: "saw"
};

// A move (docs/roadmap.md, section 15): "You moved Real Codex runs ahead
// of Squads page revamp"; an undo says the order is back.
function moveSentence(d) {
  if (d.undo_of) return who(d.by) + " undid the move of " + d.title + ": the goals are back in their earlier order";
  if (d.ahead_of) return who(d.by) + " moved " + d.title + " ahead of " + d.ahead_of.title;
  if (d.behind) return who(d.by) + " moved " + d.title + " behind " + d.behind.title;
  return null;
}

eventKind("roadmap_item", { board: false, sentence: function (d) {
  var moved = d.action === "move" ? moveSentence(d) : null;
  if (moved) return [moved];
  // pm roadmap ack --order (section 16): the PM saw the run order, not a
  // goal (the event names the goal of the latest move only for its record).
  if (d.action === "ack" && d.order) return [who(d.by) + " saw the roadmap's new order" + (d.note ? ": " + d.note : "")];
  var verb = d.action === "add" && d.by !== "owner" ? "added" : VERBS[d.action] || d.action;
  var text = who(d.by) + " " + verb + " the roadmap goal “" + d.title + "”";
  if (d.action === "planned" && d.sprint) text += " as sprint " + d.sprint;
  if (d.action === "unplan" && d.sprint) text += " (its sprint " + d.sprint + " was deleted)";
  if (d.action === "move" && d.to) text += " to place " + d.to;
  if (d.action === "ack" && d.note) text += ": " + d.note;
  return [text];
} });

feature({ name: "roadmap-feed", order: 420 });
