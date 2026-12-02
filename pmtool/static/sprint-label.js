// PM local board: a sprint's name inside a sentence. Sprints are often
// named "Sprint 3" already, so "Sprint " + name would say "Sprint Sprint 3";
// sprintLabel() adds the word only when the name does not start with it
// ("Sprint 3" stays "Sprint 3", "S2" becomes "Sprint S2", or "sprint S2"
// with lower set, for the middle of a sentence). cmdk.js, bulk-model.js
// and bulk-write.js repeat the one test inline: their node tests load them
// without this module.
//
// sprintText(): a sprint's name or goal as the board shows it, on one line
// without control characters or bidi controls, as pmtool/sprint_text.py's
// one_line() prints it in the CLI. A bidi override such as U+202E reorders
// what the user reads, and the text after it too; a name stored before the
// door refused such characters (2026-12-01) still holds them. Every place
// that shows a sprint's name or goal (the strip, the picker, the roadmap,
// milestones, feed sentences, titles, aria-labels) goes through it, and
// sprintLabel() does. The stored name stays the identity (option values,
// API paths). feed.js, feed-rows.js, cmdk.js, bulk-model.js and
// bulk-write.js use UNSAFE_SOURCE inline (their node tests load them
// alone); tests/test_sprint_names_on_board.py checks every copy.
export var UNSAFE_SOURCE = "[\\u0000-\\u0008\\u000e-\\u001b\\u007f-\\u0084\\u0086-\\u009f\\u061c\\u200e\\u200f\\u202a-\\u202e\\u2066-\\u2069]";
var UNSAFE = new RegExp(UNSAFE_SOURCE, "g");

export function sprintText(text) {
  return String(text == null ? "" : text).replace(UNSAFE, "").replace(/[\s\u001c-\u001f\u0085]+/g, " ").trim();
}

export function sprintLabel(name, lower) {
  name = sprintText(name);
  if (/^sprint\b/i.test(name)) return name;
  return (lower ? "sprint " : "Sprint ") + name;
}
