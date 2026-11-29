// PM local board: the card peek's DOM (peek.js shows and places it): the
// nodes for one peekModel() (peek-content.js), in the shared chip family
// (002-chips.css) and css/520-peek.css's layout.
import { ALL, el, state } from "/core.js";
import { labelChips } from "/labels.js";
import { metaGap } from "/meta-line.js";

var TONE = { backlog: "neutral", in_progress: "progress", review: "you", blocked: "danger", done: "accent" };

function row(dl, label, value) {
  if (!value) return;
  var dd = el("dd", null);
  dd.append(value);
  dl.append(el("dt", null, label), dd);
}

function statusBadge(status, label) {
  var b = el("span", "badge peek-status", label);
  b.dataset.tone = TONE[status] || "neutral";
  return b;
}

export function buildPeek(m, t) {
  var out = [];
  var head = el("div", "peek-head");
  if (m.priority) head.append(el("span", "pri " + m.priority, m.priority));
  head.append(el("b", "peek-title", m.title));
  out.push(head);
  var slug = el("div", "peek-slug", m.slug);
  if (state.project === ALL && m.project) slug.append(metaGap(), m.project);
  out.push(slug);

  var facts = el("div", "peek-facts");
  facts.append(statusBadge(m.status, m.statusLabel));
  if (m.owner) facts.append(el("span", m.owner === "you" ? "owner-you" : null, "owner " + m.owner));
  if (m.sprint) facts.append(el("span", "sprint-tag", m.sprint));
  var lc = labelChips(t);
  if (lc) facts.append(lc);
  out.push(facts);

  if (m.detail.lines.length) {
    out.push(el("div", "peek-detail", m.detail.lines.join("\n") + (m.detail.more ? "\n…" : "")));
  }
  if (m.notes) out.push(el("p", "peek-notes", m.notes));

  var dl = el("dl", "peek-rows");
  if (m.parent) row(dl, "Part of", m.parent.title || m.parent.slug);
  if (m.progress) {
    var p = el("span", "peek-progress", m.progress.done + " of " + m.progress.total + " done");
    var bar = el("span", "peek-bar"), fill = el("span", null);
    fill.style.width = Math.round(100 * m.progress.done / m.progress.total) + "%";
    bar.append(fill);
    p.append(bar);
    row(dl, "Sub-tasks", p);
  }
  if (m.deps.length) {
    var deps = el("span", "peek-deps");
    m.deps.forEach(function (d) {
      var one = el("span", "peek-dep", d.slug + " ");
      one.append(d.status ? statusBadge(d.status, d.statusLabel) : el("span", "peek-muted", d.statusLabel));
      deps.append(one);
    });
    row(dl, "Depends on", deps);
  }
  if (m.run) {
    var r = m.run, run = el("span", "peek-run");
    var st = el("span", "badge", r.state);
    st.dataset.tone = r.open ? "accent" : r.failed ? "danger" : "neutral";
    if (r.open) st.dataset.live = "";
    run.append("Run " + r.run + " ", st);
    if (r.model) run.append(metaGap(), r.model);
    if (r.elapsed && r.open && r.started) { // runs.js's tickRuns() moves it
      var t0 = el("span", null, r.elapsed);
      t0.dataset.since = r.started;
      run.append(metaGap(), t0);
    } else if (r.elapsed) run.append(metaGap(), r.elapsed);
    if (r.verdict) run.append(metaGap(), "verdict " + r.verdict);
    row(dl, "Latest run", run);
  } else if (m.loading) row(dl, "Latest run", el("span", "peek-muted", "Loading…"));
  if (m.comment) {
    var c = el("span", null);
    c.append(el("b", null, m.comment.author + ": "), m.comment.line);
    row(dl, "Last comment", c);
  } else if (m.failed) row(dl, "Runs", el("span", "peek-muted", "Couldn't load the latest run and comment"));
  if (dl.childNodes.length) out.push(dl);

  var hint = el("div", "peek-hint");
  hint.append(el("kbd", null, "Enter"), " to open");
  if (m.pinned) hint.append(", ", el("kbd", null, "I"), " or ", el("kbd", null, "Esc"), " to close");
  out.push(hint);
  return out;
}
