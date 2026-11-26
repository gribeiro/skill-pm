// PM local board: Activity-feed sentences for the plugin system's events
// (pmtool/plugins). plugin_veto: a plugin's before_merge / before_run_start
// hook refused a merge, a squad integration or a worker run (on the task,
// when there is one; it changes no task row, so the poll refetches only that
// task). plugin_error: a plugin hook raised or timed out and pm carried on
// (no task; a full refetch, like any project-level event).
import { eventKind, feature } from "/core.js";
import { plain } from "/feed.js";

var ACTIONS = { merge: "merge of ", integrate: "integration of ", run_start: "worker run on " };

function vetoSentence(d, T) {
  var who = "Plugin " + plain(d.plugin || "?") + " refused the ";
  var parts;
  if (d.action === "integrate") {
    parts = [who + "integration of " + plain(d.branch || ("squad/" + (d.squad || "?"))) +
             (d.target ? " into " + plain(d.target) : "")];
  } else {
    parts = [who + (ACTIONS[d.action] || plain(d.action || "action") + " of "), T];
  }
  if (d.reason) parts.push(": " + plain(d.reason));
  return parts;
}

function errorSentence(d) {
  var parts = ["Plugin " + plain(d.plugin || "?") + " failed"];
  if (d.point) parts.push(" in " + plain(d.point));
  if (d.error) parts.push(": " + plain(d.error));
  return parts;
}

eventKind("plugin_veto", { task: true, sentence: vetoSentence });
eventKind("plugin_error", { sentence: errorSentence });

feature({ name: "plugin-events", order: 250 });
