// PM local board: refresh a task when the reviewer edits a run's verdict.
import { eventKind, feature } from "/core.js";

eventKind("run_verdict", {
  sentence: function (d, T) { return ["Replaced the verdict of run " + d.run + " on ", T]; },
  task: true
});

feature({ name: "run-verdict", order: 51 });
