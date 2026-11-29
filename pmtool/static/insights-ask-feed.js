// PM local board: Activity feed sentences for questions about an insight
// (pmtool/insights_ask.py, docs/insights-store.md, section 14). The question,
// its answer and an answer that could not be shown get a row; a session's
// bookkeeping (which session answers, a first refusal) doesn't. The
// board's task lists don't change with them (board: false).
import { eventKind, feature } from "/core.js";

var ROWS = { ask: 1, answered: 1, failed: 1 };

function about(d) { return "the insight “" + (d.headline || d.key) + "”"; }

// sentence first: tests/test_server_static.py reads it before any ";".
eventKind("insight_question", {
  sentence: function (d) {
    if (d.action === "ask") return ["You asked the analyst about " + about(d) + (d.preview ? ": " + d.preview : "")];
    if (d.action === "answered") return ["The analyst answered your question about the insight " + d.key];
    if (d.action === "failed") {
      return [d.failure === "refused" ? "The analyst could not support its answer about the insight " + d.key
        : "The analyst stopped before it answered: " + (d.reason || "no reason given")];
    }
    if (d.action === "refused") return ["The check refused an answer about the insight " + d.key];
    return ["The analyst is answering your question about the insight " + d.key];
  },
  board: false,
  feed: function (d) { return !!ROWS[d.action]; }
});

feature({ name: "insights-ask-feed", order: 428 });
