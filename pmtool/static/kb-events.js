// PM local board: Activity-feed sentences for the knowledge base's events
// (pmtool/kb.py, `pm kb`; docs/kb/design.md section 8). They are logged
// project-wide with no task id and change no board row, so the poll
// refetches nothing (board: false). The knowledge base page (a later task)
// may make most of them quiet.
import { eventKind, feature } from "/core.js";

function entry(d) { return d.entry || ""; }

eventKind("kb_add", { board: false, sentence: function (d) {
  return ["Added " + (d.kind === "page" ? "page " : "knowledge entry ") + entry(d)];
} });
eventKind("kb_edit", { board: false, sentence: function (d) {
  return ["Edited knowledge entry " + entry(d) + (d.fields && d.fields.length ? ": " + d.fields.join(", ") : "")];
} });
eventKind("kb_attempt", { board: false, sentence: function (d) {
  return ["Attempt " + (d.attempt || "") + " on " + entry(d) + (d.status ? ": " + d.status : "")];
} });
eventKind("kb_outcome", { board: false, sentence: function (d) {
  return ["Attempt " + (d.attempt || "") + " on " + entry(d) + (d.corrects ? " corrected to " : ": ") + (d.status || "")];
} });
eventKind("kb_link", { board: false, sentence: function (d) {
  return ["Linked knowledge entry " + entry(d) + " to " + (d.task || "")];
} });
eventKind("kb_unlink", { board: false, sentence: function (d) {
  return ["Unlinked knowledge entry " + entry(d) + " from " + (d.task || "")];
} });
eventKind("kb_remove", { board: false, sentence: function (d) {
  return ["Removed knowledge entry " + entry(d)];
} });
eventKind("kb_restore", { board: false, sentence: function (d) {
  return ["Restored knowledge entry " + entry(d)];
} });
eventKind("kb_purge", { board: false, sentence: function (d) {
  return ["Deleted knowledge entry " + entry(d) + " for good"];
} });

feature({ name: "kb-events", order: 260 });
