// PM local board: the Insights page (/insights; docs/design/insights-2.md).
// A few conclusions an AI analyst drew from the project's own records, each
// with what was counted, why, what to change and every figure linked to
// its receipt; under them the findings the engine counts. This module:
//   - registers the page (pageRoute) and its ways in: an "Insights" link
//     last in the header's views (after the plugins' links; it follows the
//     rule for view links, nav-room.js, and gives way first), a row in the
//     phone's Filters disclosure, "See what stands out in Insights" under
//     the sprint strip's stats, G then N, and "Go to Insights" in the
//     command menu;
//   - draws the frame: the page head (insights-run.js fills its sentence
//     and Look again), the run's band and the empty box, the list of
//     insights (insights-cards.js) and the findings (insights-findings.js);
//   - loads GET /api/insights/<project>/current (docs/insights-store.md,
//     3.4) when the page shows and on every insight_run or
//     insight_reaction event, and the findings on other changes. A poll
//     rebuilds only the insights whose content changed: an open evidence
//     list, a cited figure followed, a reason being typed and the focus
//     survive it.
// While the page shows, html.view-insights hides the board's own parts
// (css/540-insights.css).
import { $, ALL, api, el, enc, errorText, feature, go, routeUrl, state } from "/core.js";
import { pageRoute } from "/route.js";
import { registerCommand } from "/cmdk.js";
import { goKey } from "/go-keys.js";
import { buildRun, paintRun } from "/insights-run.js";
import { card, sig } from "/insights-cards.js";
import { probe } from "/insights-react.js";
import { buildFindings, findingsStale, loadFindings, paintFindings, setCited } from "/insights-findings.js";

pageRoute("insights", "/insights");

var FINDINGS_MS = 4000;
var view, sub, status, list, link, factsLink, phoneLink;
var data = null, dataFor = null, inflight = null, failed = null, caps = null, capsFor = null;
var wasOn = false, stale = true, cards = new Map(), focusAfter = null, findingsTimer = null;

function build() {
  view = el("section", "insights-view page ins-page");
  view.id = "insights-view";
  view.setAttribute("aria-labelledby", "insights-title");
  view.hidden = true;
  var head = el("div", "ins-head page-head"), titles = el("div", "page-head-titles"), h = el("h2", null, "Insights");
  h.id = "insights-title";
  h.tabIndex = -1;
  sub = el("p", "ins-sub page-head-sub");
  titles.append(h, sub);
  var acts = el("div", "page-head-acts");
  head.append(titles, acts);
  var parts = buildRun(sub, acts);
  status = el("p", "ins-status muted");
  status.setAttribute("role", "status");
  list = el("ol", "ins-list");
  list.setAttribute("aria-label", "Insights, most important first");
  list.hidden = true;
  view.append(head, status);
  view.append.apply(view, parts.concat([list, buildFindings()]));
  document.querySelector("main .wrap").append(view);

  link = el("a", null, "Insights");
  link.href = "/insights";
  link.id = "nav-insights";
  link.dataset.route = "";
  link.title = "Insights (G then N)";
  // The header's rule for view links (nav-room.js); "end": it stays last in
  // the views (plugin-pages.js adds links before it), so when it gives way
  // no other link moves.
  link.dataset.navFit = "end";
  link.setAttribute("aria-current", "false");
  var nav = document.querySelector("header.top nav.views");
  if (nav) nav.append(link);
  // On a phone, a row of the Filters disclosure (with Inbox and Settings).
  phoneLink = el("a", "insights-open");
  phoneLink.id = "insights-open";
  phoneLink.href = "/insights";
  phoneLink.dataset.route = "";
  phoneLink.append(chartIcon(), el("span", null, "Insights"));
  var gear = $("settings-open"), bar = document.querySelector("header.top .bar");
  if (gear) gear.before(phoneLink); else if (bar) bar.append(phoneLink);
  // Under the sprint strip's stats (also where the header's link gives way).
  factsLink = el("a", "ins-facts-link", "See what stands out in Insights");
  factsLink.href = "/insights";
  factsLink.dataset.route = "";
  var facts = document.querySelector("#sprint-strip .sprint-facts");
  if (facts) facts.append(factsLink);
}

// Three bars on a baseline, in the header icons' style (16 px, 1.5 px strokes).
function chartIcon() {
  var NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
  [["width", "16"], ["height", "16"], ["viewBox", "0 0 16 16"], ["aria-hidden", "true"], ["focusable", "false"],
   ["class", "header-icon"]].forEach(function (a) { svg.setAttribute(a[0], a[1]); });
  var p = document.createElementNS(NS, "path");
  p.setAttribute("d", "M2 14h12M4 11.5v-3M8 11.5v-8M12 11.5v-5");
  svg.append(p);
  return svg;
}

// ------------------------------------------------------------ loading

function hasProject() { return !!state.project && state.project !== ALL; }

function loadCurrent() {
  if (!hasProject()) return;
  var p = state.project;
  if (capsFor !== p) {
    capsFor = p;
    caps = null;
    view.dataset.caps = "";
    probe(p, function (c) { if (state.project === p) { caps = c; view.dataset.caps = "known"; paint(); } });
  }
  if (inflight === p) { stale = true; return; }
  inflight = p;
  stale = false;
  api("GET", "/api/insights/" + enc(p) + "/current").then(function (d) {
    if (inflight !== p) return;
    inflight = null;
    failed = null;
    data = d;
    dataFor = p;
    paint();
    if (stale && state.view === "insights") loadCurrent();
  }, function (err) {
    if (inflight !== p) return;
    inflight = null;
    failed = err;
    paint();
  });
}

// After a reaction: refetch, then put the focus on that insight again.
function reload(id) {
  if (id != null) focusAfter = id;
  loadCurrent();
}

// ------------------------------------------------------------ painting

// What has the focus inside a card, to find again in its new markup.
function focusKey(li) {
  var a = document.activeElement;
  if (!a || !li.contains(a)) return null;
  return { cls: a.className, text: a.textContent, rcpt: a.dataset.rcpt || null, tag: a.tagName,
           start: a.selectionStart, end: a.selectionEnd };
}
function refocus(li, k) {
  var found = null;
  if (k.tag === "TEXTAREA") found = li.querySelector("textarea");
  else if (k.rcpt) found = li.querySelector((k.tag === "LI" ? ".rcpt" : "a.ins-cite") + '[data-rcpt="' + k.rcpt + '"]');
  if (!found) found = Array.prototype.find.call(li.querySelectorAll(k.tag.toLowerCase()), function (n) {
    return n.className === k.cls && n.textContent === k.text;
  });
  found = found || li.querySelector("h3");
  if (!found) return;
  if (found.tagName === "H3") found.tabIndex = -1;
  found.focus({ preventScroll: true });
  if ((k.tag === "TEXTAREA" || k.tag === "INPUT") && k.start != null) { try { found.setSelectionRange(k.start, k.end); } catch (e) { /* ignore */ } }
}

function paintList() {
  var items = data && dataFor === state.project ? data.insights || [] : [];
  var latest = data && data.latest, run = data && data.run;
  var running = !!(latest && latest.state === "running" && (!run || latest.id !== run.id));
  list.hidden = !items.length;
  if (running) list.dataset.stale = "true"; else list.removeAttribute("data-stale");
  var react = !!(caps && caps.react), seen = new Set(), before = null;
  items.forEach(function (ins) {
    seen.add(ins.id);
    var s = sig(ins, react), old = cards.get(ins.id), li;
    if (old && old.sig === s) li = old.li;
    else {
      var k = old ? focusKey(old.li) : null;
      li = card(ins, { reload: reload, react: react });
      if (old) old.li.replaceWith(li);
      cards.set(ins.id, { sig: s, li: li });
      if (k) refocus(li, k);
    }
    var at = before ? before.nextSibling : list.firstChild;
    if (at !== li) list.insertBefore(li, at);
    before = li;
  });
  cards.forEach(function (c, id) {
    if (seen.has(id)) return;
    var had = c.li.contains(document.activeElement);
    c.li.remove();
    cards.delete(id);
    if (had) $("insights-title").focus({ preventScroll: true });
  });
  if (focusAfter != null && cards.has(focusAfter)) {
    var li = cards.get(focusAfter).li, to = li.querySelector(".ins-undo, .ins-done a, h3");
    focusAfter = null;
    if (to.tagName === "H3") to.tabIndex = -1;
    to.focus({ preventScroll: true });
  }
}

function clearCards() { cards.forEach(function (c) { c.li.remove(); }); cards.clear(); }

function paint() {
  if (!view || state.view !== "insights") return;
  var ready = hasProject() && data && dataFor === state.project;
  if (!ready) {
    status.textContent = !hasProject() ? "Insights are per project. Pick one in the Project menu."
      : failed ? errorText("Couldn't load the insights: ", failed) : "Loading…";
    paintRun(null, null, reload);
    if (dataFor !== state.project) clearCards();
    list.hidden = true;
    paintFindings();
    return;
  }
  status.textContent = failed ? errorText("Couldn't load the insights: ", failed, ". Showing the last ones loaded.") : "";
  paintRun(data, caps, reload);
  paintList();
  setCited(!!(data.run && (data.insights || []).length));
  paintFindings();
}

function render() {
  if (!view) return;
  var on = state.view === "insights";
  document.documentElement.classList.toggle("view-insights", on);
  view.hidden = !on;
  var cur = on ? "page" : "false", href = routeUrl("insights");
  [link, phoneLink].forEach(function (a) { if (a.getAttribute("aria-current") !== cur) a.setAttribute("aria-current", cur); });
  [link, factsLink, phoneLink].forEach(function (a) { if (a.getAttribute("href") !== href) a.setAttribute("href", href); });
  var justOn = on && !wasOn;
  if (justOn) view.querySelector("#insights-title").focus({ preventScroll: true });
  wasOn = on;
  if (!on) return;
  document.title = "Insights · SkillPM";
  if (hasProject()) {
    if (justOn || stale || dataFor !== state.project) loadCurrent();
    if (justOn || findingsStale()) loadFindings();
  }
  paint();
}

// Insight events change the insights; anything else may change a finding.
function onEvents(events) {
  var mine = events.some(function (e) { return /^insight_/.test(e.kind); });
  var other = events.some(function (e) { return !/^insight_/.test(e.kind); });
  if (mine) { if (state.view === "insights") loadCurrent(); else stale = true; }
  if (other && !findingsTimer) {
    findingsTimer = setTimeout(function () {
      findingsTimer = null;
      if (state.view === "insights") loadFindings();
    }, FINDINGS_MS);
  }
}

export function openInsights() {
  if (state.view === "insights") { var h = $("insights-title"); if (h) h.focus(); return; }
  go(routeUrl("insights"));
}

goKey("n", "Insights", openInsights);

registerCommand({ id: "go:insights", title: "Go to Insights", group: "Go to", hint: "G N",
  keywords: "insights analyst conclusions findings what went wrong stuck cost evidence",
  when: function () { return state.ready && state.projects.length > 0 && state.view !== "insights"; },
  run: function () { openInsights(); } });

feature({ name: "insights", order: 540, bind: build, render: render, onEvents: onEvents });
