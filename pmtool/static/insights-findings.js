// PM local board: the findings, under the analyst's insights on the Insights
// page (docs/design/insights.md, the first design, as the second one keeps
// it: docs/design/insights-2.md, section 7), from
// GET /api/insights/findings?project=&window= (docs/insights.md).
//   - a section head: "Findings", what the engine counted and in which
//     window, and the window control (This sprint, Last 3 sprints, All
//     sprints; the global pref board.insights {window});
//   - per question with something to say, its heading in the margin and its
//     findings in one panel: the claim (semibold) and the detail joined as
//     the engine joins them (claim + "; " + detail, or claim + "."), the
//     trace, the evidence (the first 3 of each kind, then "and N more"), the
//     engine's one action or what became of it (`followup`);
//   - the questions with nothing to say in one closing line, with their
//     notes; nothing at all: one line and a button to widen the window.
// "File a task" opens the board's New task dialog filled in, "Ask the PM"
// the Ask the PM box; both record the finding's id, so the follow-up shows
// here afterwards. A poll repaints only when the payload changed, and an
// open "and N more" and the focus survive it.
import { $, ALL, api, el, enc, errorText, feature, state, ui } from "/core.js";
import { announce } from "/keys.js";
import { getPref, onPref, setPref } from "/prefs.js";
import { openCreateWith } from "/create.js";
import { andList, day, findingDomId, lowerFirst, openTask, plural } from "/insights-receipts.js";
import { traceBox } from "/insights-traces.js";
import { entryUrl, openUrl } from "/kb-events.js";

var PREF = "board.insights", SHOW = 3;
var WINDOWS = [["sprint", "This sprint"], ["3", "Last 3 sprints"], ["all", "All sprints"]];
var QTITLES = { wrong: "What keeps going wrong", stuck: "Where the work gets stuck", cost: "What it cost" };
var STATUS = { backlog: ["Backlog", "neutral"], in_progress: ["In progress", "progress"], review: ["In review", "you"],
               blocked: ["Blocked", "danger"], done: ["Done", "accent"] };

var sec, sentence, winBar, status, body;
var data = null, dataKey = null, inflight = null, failed = null, drawn = null, cites = false;
var opened = new Set();   // "<finding id>|<kind>": an "and N more" left open
var pending = null;       // a finding a receipt asked for, shown once loaded

function winPref() {
  var v = getPref(PREF, null);
  v = v && typeof v === "object" ? v.window : null;
  return WINDOWS.some(function (w) { return w[0] === v; }) ? v : "3";
}
var win = winPref();

export function buildFindings() {
  sec = el("section", "ins-findings");
  sec.setAttribute("aria-labelledby", "fnd-title");
  var head = el("div", "ins-findings-head"), t = el("div"), h = el("h2", null, "Findings");
  h.id = "fnd-title";
  h.tabIndex = -1;
  sentence = el("p", "fnd-sub");
  t.append(h, sentence);
  winBar = el("div", "segmented fnd-window");
  winBar.setAttribute("role", "group");
  winBar.setAttribute("aria-label", "Time window");
  WINDOWS.forEach(function (w) {
    var b = el("button", null, w[1]);
    b.type = "button";
    b.dataset.window = w[0];
    b.setAttribute("aria-pressed", String(w[0] === win));
    b.addEventListener("click", function () { setWindow(w[0]); });
    winBar.append(b);
  });
  head.append(t, winBar);
  status = el("p", "fnd-status");
  status.setAttribute("role", "status");
  body = el("div", "fnd-body");
  sec.append(head, status, body);
  return sec;
}

function setWindow(w, fromPref) {
  if (w === win) return;
  win = w;
  if (!fromPref) setPref(PREF, { window: w });
  Array.prototype.forEach.call(winBar.children, function (b) { b.setAttribute("aria-pressed", String(b.dataset.window === w)); });
  loadFindings();
}

// Whether insights above cite the findings (changes the section's sentence).
export function setCited(on) { if (cites !== on) { cites = on; drawn = null; paintFindings(); } }

function key() { return state.project + "\n" + win; }

export function loadFindings() {
  if (!sec || state.project === ALL || !state.project) return;
  var k = key();
  if (inflight === k) return;
  inflight = k;
  failed = null;
  api("GET", "/api/insights/findings?project=" + enc(state.project) + "&window=" + enc(win)).then(function (d) {
    if (inflight !== k) return;
    inflight = null;
    data = d;
    dataKey = k;
    paintFindings();
  }, function (err) {
    if (inflight !== k) return;
    inflight = null;
    failed = err;
    paintFindings();
  });
  paintFindings();
}

export function findingsStale() { return dataKey !== key(); }

// ------------------------------------------------------------ painting

function link(text, href, onClick, cls) {
  var a = el("a", cls || null, text);
  a.href = href;
  if (onClick) a.addEventListener("click", function (e) {
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
    e.preventDefault();
    onClick(a);
  });
  return a;
}
function q(path) { return path + (state.project ? "?project=" + enc(state.project) : ""); }

function group(f, kind, word, items, make) {
  var span = el("span");
  span.append(el("span", "fnd-k", word));
  items.slice(0, SHOW).forEach(function (x, i) { if (i) span.append(", "); span.append(make(x)); });
  var rest = items.slice(SHOW);
  if (rest.length) {
    var id = f.id + "|" + kind, open = opened.has(id), more = el("span", "fnd-more-list");
    more.hidden = !open;
    rest.forEach(function (x) { more.append(", ", make(x)); });
    var b = el("button", "fnd-more", open ? "fewer" : "and " + rest.length + " more");
    b.type = "button";
    b.dataset.more = id;
    b.setAttribute("aria-expanded", String(open));
    b.addEventListener("click", function () {
      var now = more.hidden;
      more.hidden = !now;
      b.setAttribute("aria-expanded", String(now));
      b.textContent = now ? "fewer" : "and " + rest.length + " more";
      if (now) { opened.add(id); more.querySelector("a").focus(); } else opened.delete(id);
    });
    span.append(more, " ", b);
  }
  return span;
}

function evidence(f) {
  var e = f.evidence || {}, p = el("p", "fnd-ev");
  var kb = e.kb || [], tasks = e.tasks || [], triage = e.triage || [], reqs = e.requests || [], squads = e.squads || [];
  if (kb.length) p.append(group(f, "kb", "Knowledge base", kb, function (s) {
    return link(s, entryUrl(null, s), function (a) { openUrl(a.getAttribute("href")); });
  }));
  if (tasks.length) p.append(group(f, "tasks", tasks.length === 1 ? "Task" : "Tasks", tasks, function (s) {
    return link(s, "#", function (a) { openTask(s, a); });
  }));
  if (triage.length) p.append(group(f, "triage", "Triage", triage, function (n) { return link("#" + n, q("/triage")); }));
  if (reqs.length) p.append(group(f, "requests", reqs.length === 1 ? "Request" : "Requests", reqs, function (n) {
    return link("#" + n, "#", function (a) { if (ui.openAsk) ui.openAsk({ project: state.project, id: n, from: a }); });
  }));
  if (squads.length) p.append(group(f, "squads", squads.length === 1 ? "Squad" : "Squads", squads, function (s) {
    return link(s, q("/squad/" + enc(s)));
  }));
  Array.prototype.forEach.call(p.querySelectorAll("a[href^='/']"), function (a) { a.dataset.route = ""; });
  return p;
}

function fill(id, value) {
  var box = $(id);
  if (!box || value == null) return;
  box.value = value;
  box.dispatchEvent(new Event("input", { bubbles: true }));
}

function doAction(f, from) {
  var a = f.action || {};
  if (a.kind === "file_task") {
    openCreateWith({ insight: f.id }, from);
    fill("create-title", a.title);
    fill("create-detail", a.detail);
    fill("create-priority", a.priority);
    var t = $("create-title");
    if (t) t.focus();
  } else if (ui.openAsk) {
    ui.openAsk({ from: from, text: a.question || "", insight: f.id });
  }
}

function actionButton(f, claimId, label) {
  var b = el("button", null, label || (f.action && f.action.label) || "File a task");
  b.type = "button";
  b.setAttribute("aria-describedby", claimId);
  b.dataset.finding = f.id;
  b.addEventListener("click", function () { doAction(f, b); });
  var act = el("div", "fnd-act");
  act.append(b);
  return act;
}

function followup(f, claimId) {
  var u = f.followup, p = el("p", "fnd-done"), out = [p];
  if (u.kind === "task") {
    var a = link(u.slug, "#", function (x) { openTask(u.slug, x); }, "mono");
    if (u.status === "done") {
      p.append(a, " was done on " + day(u.done) + ", and this still shows.");
      out.push(actionButton(f, claimId, "File another task"));
      return out;
    }
    p.append("Filed as ", a, " on " + day(u.created) + ".");
    var st = STATUS[u.status];
    if (st) { var b = el("span", "badge", st[0]); b.dataset.tone = st[1]; p.append(b); }
    return out;
  }
  var r = link("request #" + u.id, "#", function (x) { if (ui.openAsk) ui.openAsk({ project: state.project, id: u.id, from: x }); });
  if (u.status === "answered") {
    p.append("The PM answered ", r, " on " + day(u.replied) + ":");
    out.push(el("blockquote", "fnd-reply", u.reply || ""));
  } else if (u.status === "closed") {
    p.append("You asked the PM on " + day(u.created) + " (", r, "); it was closed with no reply.");
    out.push(actionButton(f, claimId));
  } else p.append("You asked the PM on " + day(u.created) + " (", r, "); waiting for a reply.");
  return out;
}

var uid = 0;
function finding(f) {
  var li = el("li", "fnd"), e = f.evidence || {};
  li.id = "finding-" + findingDomId(f.id);
  li.tabIndex = -1;
  li.dataset.id = f.id;
  li.dataset.severity = f.severity;
  var on = e.trail && e.trail.on;
  if (on) li.dataset.on = on;
  var claimId = "fnd-claim-" + (++uid), claim = el("p", "fnd-claim");
  claim.id = claimId;
  if (f.severity === "high") claim.append(el("span", "fnd-sr", on === "you" ? "Waiting on you: " : "Wrong now: "));
  // The engine's halves, joined as it joins them (docs/insights.md).
  var head = f.claim || f.sentence || "", rest = f.claim ? (f.detail ? "; " + f.detail : ".") : "";
  claim.append(el("strong", null, head), el("span", "fnd-detail", rest));
  li.append(claim);
  var tr = traceBox(f);
  if (tr) li.append(tr);
  var foot = el("div", "fnd-foot");
  foot.append(evidence(f));
  if (f.followup) foot.append.apply(foot, followup(f, claimId));
  else foot.append(actionButton(f, claimId));
  li.append(foot);
  return li;
}

function widen() {
  if (win === "all") return null;
  var to = win === "sprint" ? "3" : "all";
  var b = el("button", null, to === "3" ? "Look at the last 3 sprints" : "Look at all sprints");
  b.type = "button";
  b.addEventListener("click", function () { setWindow(to); });
  return b;
}

function paintBody(d) {
  var notesBy = {}, byQ = {}, out = [];
  (d.notes || []).forEach(function (x) { (notesBy[x.question] = notesBy[x.question] || []).push(x.text); });
  (d.findings || []).forEach(function (f) { (byQ[f.question] = byQ[f.question] || []).push(f); });
  if (!(d.findings || []).length) {
    var none = el("p", "fnd-none", d.window.phrase === "so far" ? "Nothing stands out so far." : "Nothing stands out " + d.window.phrase + ".");
    var w = d.window.phrase === "so far" ? null : widen();
    if (w) none.append(w);
    out.push(none);
    var notes = [].concat(notesBy.wrong || [], notesBy.stuck || [], notesBy.cost || []);
    if (notes.length) {
      var nn = el("div", "fnd-none-notes");
      notes.forEach(function (t) { nn.append(el("p", null, t)); });
      out.push(nn);
    }
    return out;
  }
  ["wrong", "stuck", "cost"].forEach(function (qid) {
    if (!byQ[qid]) return;
    var s = el("section", "fnd-q"), h3 = el("h3", null, QTITLES[qid]);
    h3.id = "fnd-q-" + qid;
    s.setAttribute("aria-labelledby", h3.id);
    var panel = el("div", "fnd-panel"), ol = el("ol", "fnd-list");
    byQ[qid].forEach(function (f) { ol.append(finding(f)); });
    panel.append(ol);
    var more = (d.more || {})[qid];
    if (more) panel.append(el("p", "fnd-note", plural(more, "more finding") + " not shown: the page shows the first 5 of each question."));
    (notesBy[qid] || []).forEach(function (t) { panel.append(el("p", "fnd-note", t)); });
    s.append(h3, panel);
    out.push(s);
  });
  var quiet = ["wrong", "stuck", "cost"].filter(function (qid) { return !byQ[qid]; });
  if (quiet.length) {
    var rest = el("div", "fnd-rest"), inner = el("div");
    var plain = quiet.filter(function (qid) { return !notesBy[qid]; });
    if (plain.length) inner.append(el("p", null, andList(plain.map(function (qid, i) { return i ? lowerFirst(QTITLES[qid]) : QTITLES[qid]; })) + ": nothing stands out."));
    quiet.filter(function (qid) { return notesBy[qid]; }).forEach(function (qid) {
      inner.append(el("p", null, QTITLES[qid] + ": nothing stands out. " + notesBy[qid].join(" ")));
    });
    rest.append(inner);
    out.push(rest);
  }
  return out;
}

export function paintFindings() {
  if (!sec || state.view !== "insights") return;
  if (state.project === ALL || !state.project) { sec.hidden = true; return; }
  sec.hidden = false;
  var ready = data && dataKey === key();
  if (!ready) {
    status.textContent = failed ? errorText("Couldn't load the findings: ", failed, ". Trying again with the next change.")
      : data ? "" : "Looking through the project…";
    if (!data || data.project !== state.project) { body.replaceChildren(); sentence.textContent = ""; drawn = null; }
    return;
  }
  status.textContent = "";
  var n = (data.findings || []).length;
  var text = n ? plural(n, "thing") + " the engine counted " + data.window.phrase + ". " +
    (cites ? "They are facts, not conclusions; the insights above cite them."
           : "They are facts, not conclusions: the analyst reads them, with the rest of the project, to write insights.")
    : (cites ? "The facts the engine counts, which the insights above cite." : "The facts the engine counts from the project's records.");
  if (sentence.textContent !== text) sentence.textContent = text;
  var sig = JSON.stringify(data) + "|" + cites;
  if (drawn === sig) return;
  drawn = sig;
  // Keep the focus where it was: the same control in the new markup.
  var a = document.activeElement, keep = null;
  if (a && body.contains(a)) {
    var fnd = a.closest(".fnd");
    keep = { id: fnd && fnd.dataset.id, more: a.dataset.more, finding: a.dataset.finding, text: a.textContent, tag: a.tagName };
  }
  body.replaceChildren.apply(body, paintBody(data));
  if (keep) refocus(keep);
  if (pending) { var p = pending; pending = null; showFinding(p.id, p.from); }
}

function refocus(k) {
  var li = k.id ? body.querySelector('.fnd[data-id="' + k.id.replace(/"/g, "") + '"]') : null;
  var to = null;
  if (li && k.more) to = li.querySelector('[data-more="' + k.more.replace(/"/g, "") + '"]');
  if (li && !to) to = Array.prototype.find.call(li.querySelectorAll(k.tag.toLowerCase()), function (n) { return n.textContent === k.text; });
  (to || li || $("fnd-title")).focus({ preventScroll: true });
}

// A receipt's finding: highlighted and focused; another window when this
// one doesn't hold it.
export function showFinding(id, from) {
  var li = body && body.querySelector('.fnd[data-id="' + String(id).replace(/"/g, "") + '"]');
  if (!li) {
    if (win !== "all" && !pending) { pending = { id: id, from: from }; announce("Looking in all sprints"); setWindow("all"); return; }
    announce("That finding no longer stands out, so it isn't in the list.");
    return;
  }
  body.querySelectorAll(".fnd[data-hit]").forEach(function (x) { x.removeAttribute("data-hit"); });
  li.dataset.hit = "true";
  var still = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  li.scrollIntoView({ block: "center", behavior: still ? "auto" : "smooth" });
  li.focus({ preventScroll: true });
}

onPref(PREF, function (v) {
  var w = v && typeof v === "object" ? v.window : null;
  if (w && w !== win && WINDOWS.some(function (x) { return x[0] === w; })) setWindow(w, true);
});

feature({ name: "insights-findings", order: 543, ui: { showFinding: showFinding } });
