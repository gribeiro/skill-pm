// PM local board: the Activity feed's sentence for "triage_seen", logged
// when pm merge sees a flaky test again that is already in triage and
// bumps its "Seen N times" line (pmtool/flaky.py). triage.js reloads the
// Triage page on any triage_ event.
import { eventKind, feature } from "/core.js";

eventKind("triage_seen", { board: false, sentence: function (d) {
  return ["The PM saw “" + (d.title || "a flaky test") + "” in triage again" +
          (d.seen ? " (" + d.seen + " times now)" : "")];
} });

feature({ name: "triage-flaky", order: 323 });
