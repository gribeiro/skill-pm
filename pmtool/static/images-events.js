// PM local board: the events of images on Needs-you answers in the Activity
// feed (pmtool/images.py; docs/spikes/needs-you-images.md, section 5.1).
//   - image_add and image_remove are quiet: a draft added to or removed from
//     an answer you are writing is no activity anyone acts on (the answer's
//     own events say how many images it carried);
//   - image_prune (`pm image prune --apply`, the user's) gets a sentence.
// None of them changes a board row (board: false).
import { eventKind, feature } from "/core.js";

function size(n) {
  n = Number(n) || 0;
  return n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : (n / 1024).toFixed(1) + " KB";
}

// task: true: they are logged with the task's id and change only that task.
eventKind("image_add", { task: true, quiet: true, board: false });
eventKind("image_remove", { task: true, quiet: true, board: false });
eventKind("image_prune", { board: false, sentence: function (d) {
  var n = Number(d.count) || 0;
  return ["Removed the files of " + n + (n === 1 ? " image" : " images") + " (" + size(d.bytes) +
          ") older than " + (d.older_than || 0) + " days"];
} });

feature({ name: "images-events", order: 710 });
