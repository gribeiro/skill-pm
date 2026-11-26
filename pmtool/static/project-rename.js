// PM local board: following a project that `pm project rename` renamed.
// poll.js switches to the new name (from GET /api/projects' `renamed` map, or
// the events poll's `renamed_to`) and calls ui.projectRenamed(old, new); this
// module then puts the new name in the URL, says what happened, and gives the
// project_rename event its Activity sentence.
import { eventKind, feature, showNotice, syncUrl } from "/core.js";
import { announce } from "/keys.js";

var pending = null;

eventKind("project_rename", { sentence: function (d) {
  return ["Project renamed from " + String((d && d.from) || "?") + " to " + String((d && d.to) || "?")];
} });

function projectRenamed(from, to) {
  pending = { from: from, to: to };
}

// After the board re-renders under the new name.
function afterRender() {
  if (!pending) return;
  var p = pending;
  pending = null;
  syncUrl();
  var msg = "Project “" + p.from + "” was renamed to “" + p.to + "”. Showing " + p.to + ".";
  showNotice(msg);
  announce(msg);
}

feature({ name: "project-rename", order: 240, ui: { projectRenamed: projectRenamed }, render: afterRender });
