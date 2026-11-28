// PM local board, knowledge base: spike results. pm saves a finished spike's
// write-up as a knowledge base page tagged "spike" and linked to the task
// (pmtool/kb_spike.py: at `pm merge`, `pm task move ... done` and
// `pm kb spike`). Here:
//   - the task sheet's Knowledge section (kb-sheet.js) shows a spike task's
//     result first: "Spike result", the page's title (a link to it on the
//     knowledge base page) and its decision line; while there is none, what
//     makes one (or, for a done spike, the command that adds it by hand);
//   - the list's "Spikes" toggle and the entry view's "Decision" and
//     "Full write-up" headings ask isSpikePage().
// A task is a spike when it has the "spike" label (the spike template sets
// it). A helper module (no mount).
import { el } from "/core.js";
import { firstLine, inline } from "./kb-text.js";

export var SPIKE = "spike";

export function isSpikeTask(t) { return !!t && (t.labels || []).indexOf(SPIKE) >= 0; }

export function isSpikePage(e) { return !!e && e.kind === "page" && (e.tags || []).indexOf(SPIKE) >= 0; }

// The spike's page among the entries linked to task t, or null.
export function spikePage(t, linked) {
  if (!isSpikeTask(t)) return null;
  var pages = (linked || []).filter(isSpikePage);
  return pages.filter(function (e) { return e.slug === t.slug; })[0] || pages[0] || null;
}

// Same rule as kb_spike.deliverable(): the path on a "Deliverable: X.md" line.
var DELIVERABLE = /^[ \t>*_-]*deliverable[*_]*[ \t]*:[ \t*_`]*([A-Za-z0-9._][A-Za-z0-9._/-]*\.md)\b/im;
export function deliverable(detail) {
  var m = DELIVERABLE.exec(String(detail || ""));
  return m ? m[1] : "";
}

// The "Spike result" block for task t (null when t isn't a spike). page: its
// result page or null; link(text, entry, cls) makes the link to an entry.
export function spikeBlock(t, page, link) {
  if (!isSpikeTask(t)) return null;
  var box = el("section", "kb-spike-result");
  box.setAttribute("aria-labelledby", "kb-spike-h");
  var h = el("p", "kb-label", "Spike result");
  h.id = "kb-spike-h";
  box.append(h);
  if (page) {
    box.dataset.state = "saved";
    box.append(link(page.title, page, "kb-spike-title"));
    var d = firstLine(page.summary, 400);
    if (d) box.append(inline(el("p", "kb-spike-decision"), d, t.project));
    return box;
  }
  box.dataset.state = "none";
  var path = deliverable(t.detail);
  var p = el("p", "kb-spike-none");
  if (t.status === "done") {
    p.append("No knowledge base page for this spike yet. Add it from a terminal: ",
             el("code", null, "pm kb spike " + t.slug + (path ? "" : " --from FILE")));
  } else {
    p.append("When this spike is merged or moved to Done, its write-up" + (path ? " (" : ""));
    if (path) p.append(el("code", null, path), ")");
    p.append(" becomes a knowledge base page, shown here.");
  }
  box.append(p);
  return box;
}
