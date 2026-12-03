// PM local board: Activity feed sentences for the answers to a plugin
// suggestion (pmtool/plugin_suggest_answers.py, docs/spikes/
// plugin-suggestions.md, sections 6 and 10). The event holds ids, names
// and counts only, no free text from the project. The board's task lists
// don't change with it (board: false): a task Create files has its own
// task_add event.
import { eventKind, feature } from "/core.js";

// What a suggestion is about, from its id (<detector>:<subject>).
function about(d) {
  var id = String(d.id || "");
  var i = id.indexOf(":");
  var subject = i < 0 ? id : id.slice(i + 1);
  if (d.detector === "brief_step" || id.indexOf("brief_step:") === 0) return "a step written into many briefs";
  return subject || "?";
}

// sentence first: tests/test_server_static.py reads it before any ";".
eventKind("plugin_suggestion", {
  sentence: function (d) {
    if (d.action === "create" && d.entry) return ["You added the convention " + d.entry + " from the plugin suggestion about " + about(d)];
    if (d.action === "create") return ["You asked for the plugin " + (d.plugin || "?") + " to be built" + (d.task ? " (filed " + d.task + ")" : "")];
    if (d.action === "later") return ["You put off the plugin suggestion about " + about(d)];
    if (d.action === "never") return ["You turned down the plugin suggestion about " + about(d) + " for good"];
    if (d.action === "undo") return ["You took back your answer to the plugin suggestion about " + about(d)];
    if (d.action === "arrived") return ["The plugin " + (d.plugin || "?") + " arrived; it is not enabled"];
    return ["A plugin suggestion was answered"];
  },
  board: false
});

feature({ name: "plugin-suggest-feed", order: 428 });
