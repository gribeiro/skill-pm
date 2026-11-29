// PM local board: Activity feed sentence for the roadmap's product owner
// run (pmtool/roadmap_run.py, docs/roadmap.md, section 13). The board's
// task lists don't change with it (board: false).
import { eventKind, feature } from "/core.js";

var WORDS = {
  start: "The product owner started on the roadmap",
  resume: "The product owner is reading your new message on the roadmap",
  retry: "The product owner started again on the roadmap",
  queued: "Your roadmap message waits for the product owner's current turn",
  failed: "The product owner stopped without finishing; retry it on the Roadmap view"
};

eventKind("roadmap_run", { board: false, sentence: function (d) {
  return [WORDS[d.action] || "The product owner ran on the roadmap"];
} });

feature({ name: "roadmap-run-feed", order: 421 });
