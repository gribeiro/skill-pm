// PM local board: why a task needs you, the `pm status` ranking, and the
// "Needs you" strip above the lanes. The predicate itself is needsYou() in
// core.js (it mirrors cli._needs_you); this module only imports core.js.
import { ALL, ago, cssEscape, el, needsYou, state, when } from "/core.js";

// cli._NEEDS_YOU_RANK: blocked first, then review, then the rest.
var RANK = { blocked: 0, review: 1, in_progress: 2, backlog: 3 };

// The reason shown on badges: "Blocked", "Review" or "Assigned to you".
export function needsReason(t) {
  if (!needsYou(t)) return "";
  if (t.status === "blocked") return "Blocked";
  if (t.status === "review") return "Review";
  return "Assigned to you";
}

// data-reason value for styling: "blocked", "review" or "you".
export function reasonKey(t) {
  return t.status === "blocked" || t.status === "review" ? t.status : "you";
}

function cmp(a, b) { return a < b ? -1 : a > b ? 1 : 0; }

// Same order as `pm status --all`: (rank, priority, project, slug).
export function byNeedsRank(a, b) {
  var ra = RANK[a.status], rb = RANK[b.status];
  ra = ra === undefined ? 9 : ra;
  rb = rb === undefined ? 9 : rb;
  return (ra - rb) || cmp(String(a.priority || ""), String(b.priority || "")) ||
    cmp(String(a.project || ""), String(b.project || "")) ||
    cmp(String(a.slug || ""), String(b.slug || ""));
}

export function badge(t) {
  var b = el("span", "needs-badge", needsReason(t));
  b.dataset.reason = reasonKey(t);
  return b;
}

// Fill the strip with `tasks` (already filtered to the ones needing you),
// ranked like the CLI. Empty: the strip has no children and stays hidden.
export function renderNeedsStrip(strip, tasks, open) {
  var active = document.activeElement;
  var focusedId = active && strip.contains(active) && active.dataset ? active.dataset.id : null;
  if (!tasks.length) {
    strip.hidden = true;
    strip.replaceChildren();
    return;
  }
  var ranked = tasks.slice().sort(byNeedsRank);
  var h = el("h2", "needs-strip-title", "Needs you");
  h.id = "needs-strip-title";
  h.append(el("span", "count", ranked.length));
  var list = el("ol", "needs-list");
  ranked.forEach(function (t) {
    var li = el("li");
    li.append(row(t, open));
    list.append(li);
  });
  strip.replaceChildren(h, list);
  strip.hidden = false;
  if (focusedId) {
    var again = strip.querySelector('.needs-row[data-id="' + cssEscape(focusedId) + '"]');
    if (again) again.focus({ preventScroll: true });
  }
}

function row(t, open) {
  var b = el("button", "needs-row");
  b.type = "button";
  b.dataset.id = t.id;
  b.dataset.reason = reasonKey(t);
  b.setAttribute("aria-haspopup", "dialog");
  if (state.pending[t.id]) b.classList.add("saving");
  var title = t.title || "Untitled task";
  if (t.priority) b.append(el("span", "pri " + t.priority, t.priority));
  b.append(el("span", "needs-row-title", title));
  var meta = el("span", "needs-row-meta");
  meta.append(badge(t));
  if (state.project === ALL && t.project) meta.append(el("span", "proj", t.project));
  var age = t.updated ? ago(t.updated) : "";
  if (age) {
    var time = el("time", "needs-age", age);
    time.dateTime = t.updated;
    time.title = "Updated " + when(t.updated);
    meta.append(time);
  }
  b.append(meta);
  b.setAttribute("aria-label", (t.priority ? t.priority + " " : "") + title + ", " +
                 needsReason(t) + (age ? ", updated " + age : ""));
  b.addEventListener("click", function () { open(t.id, b); });
  return b;
}
