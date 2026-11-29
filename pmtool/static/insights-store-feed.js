// PM local board: Activity feed sentences for the Insights store's events
// (pmtool/insights_store.py, docs/insights-store.md, section 8). A run's
// bookkeeping (what it reads now, each insight stored or refused, the
// launcher's numbers) gets no row: the start, the end and a dropped
// insight do. The board's task lists don't change with them (board: false).
import { eventKind, feature } from "/core.js";

var ROWS = { start: 1, done: 1, failed: 1, dropped: 1 };

function plural(n, word) { return n + " " + word + (n === 1 ? "" : "s"); }

// sentence first: tests/test_server_static.py reads it before any ";".
eventKind("insight_run", {
  sentence: function (d) {
    if (d.action === "start") {
      return [d.kind === "close" ? "The analyst started reading the project after sprint " + d.sprint + " closed"
        : "The analyst started reading the project"];
    }
    if (d.action === "done") return ["The analyst wrote " + plural(d.insights || 0, "insight")];
    if (d.action === "failed") return ["The analyst stopped before it finished: " + (d.reason || "no reason given")];
    if (d.action === "dropped") return ["An insight was dropped: its figures could not be checked (" + d.key + ")"];
    if (d.action === "add") return ["The analyst wrote the insight “" + (d.headline || d.key) + "”"];
    if (d.action === "refused") return ["The check refused the insight " + d.key];
    if (d.action === "activity") return ["The analyst is reading the project: " + (d.activity || "")];
    return ["The analyst's run " + d.run + " was updated"];
  },
  board: false,
  feed: function (d) { return !!ROWS[d.action]; }
});

var WORDS = { acted: "acted on", dismissed: "dismissed", wrong: "marked as wrong", undo: "restored" };

eventKind("insight_reaction", { board: false, sentence: function (d) {
  var text = (d.by === "pm" ? "The PM " : "You ") + (WORDS[d.kind] || d.kind) + " the insight “" + (d.headline || d.key) + "”";
  if (d.kind === "acted" && d.ref) text += ": " + d.ref;
  else if (d.preview) text += ": " + d.preview;
  return [text];
} });

feature({ name: "insights-store-feed", order: 427 });
