// PM local board: plain Activity wording for a project's hide and show events.
import { eventKind, feature } from "/core.js";
import { changeList, plain } from "/feed.js";

function projectVisibilitySentence(d, T, ev) {
  var hidden = d.changes && d.changes.hidden;
  if (!hidden || (hidden.new !== 0 && hidden.new !== 1)) return null;
  var name = plain(ev.project);
  var text = hidden.new ? "Hid " + name + " from the board"
    : "Showed " + name + " on the board again";

  var changes = Object.assign({}, d.changes);
  delete changes.hidden;
  var rest = changeList(changes);
  return [text + (rest ? ". Project settings changed: " + rest : "")];
}

eventKind("project", { sentence: projectVisibilitySentence });

feature({ name: "project-visibility-feed", order: 411 });
