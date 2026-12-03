// PM local board: Activity entry for a merge rejected by its tests.
import { eventKind, feature } from "/core.js";

eventKind("merge_failed", { task: true, board: false, sentence: function (d, task) {
  return ["Tests failed while merging ", task];
} });

feature({ name: "merge-failed-event", order: 281 });
