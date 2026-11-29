// PM local board: the Inbox page (/inbox, a view like Squads and Settings;
// inbox.js holds the data, inbox-rows.js draws the rows). Three sections,
// each a headed region shown only when it has items, newest first inside:
// "Waiting on you" (its heading for screen readers only: the line under the
// title already says it), "Failures and QA bugs", "Results" (a roll-up per
// sprint of merged tasks), then the summary line "N other updates". When nothing
// waits on you, the page says so first. Rows are one roving Tab stop, in
// visual order (the tasks of an open roll-up included); keys while the
// page shows:
//   J / K or Down / Up   next / previous row
//   Enter / Space        open the task's sheet (or the request) and mark it
//                        read; on a roll-up or the summary line, open or
//                        close it in place
//   E / Shift+E          mark read or unread / mark all read (not what
//                        waits on you: that goes away when you act on it)
//   H                    snooze: 1 hour, tomorrow morning, until it changes
// Opening the page records "seen" but marks nothing read. Rows, the open
// roll-ups and summary line, the selected row and focus survive polls.
// While it shows, html.view-inbox hides the board's parts (css/310-inbox.css).
import { $, ALL, el, feature, findTask, go, routeUrl, state, ui } from "/core.js";
import { announce, typing } from "/keys.js";
import { canReadAll, inboxData, itemId, markSeen, onInboxChange, readAll, setRead, showSnoozed, snooze } from "/inbox.js";
import { createRows, createSummary, memberId, target } from "/inbox-rows.js";

var SECTIONS = [["waiting", "Waiting on you"], ["problems", "Failures and QA bugs"], ["results", "Results"]];
var view, sub, lists = {}, heads = {}, calm, empty, snoozeBtn, snoozedList, otherList, summary, menu = null, rows;
var selected = null;    // data-id of the roving row
var expanded = {};      // item id -> true for open roll-ups
var otherOpen = false;
var wasOn = false, captured = null, showingSnoozed = false, selIndex = 0, wasFocused = false;

function build() {
  rows = createRows({ open: open, toggleRead: toggleRead, menu: openMenu, member: openMember,
                      unsnooze: function (i) { snooze(i, { until: null }); announce("Back in the inbox"); } });
  view = el("section", "inbox-view page");
  view.id = "inbox-view";
  view.setAttribute("aria-labelledby", "inbox-title");
  view.hidden = true;
  var head = el("div", "inbox-head page-head"), h = el("h2", null, "Inbox");
  h.id = "inbox-title";
  h.tabIndex = -1;
  sub = el("p", "inbox-sub page-head-sub");
  var all = el("button", "inbox-all", "Mark all read"), acts = el("div", "page-head-acts");
  all.type = "button";
  all.setAttribute("aria-keyshortcuts", "Shift+E");
  all.addEventListener("click", function () { readAll(); });
  var titles = el("div", "inbox-titles page-head-titles");
  titles.append(h, sub);
  acts.append(all);
  head.append(titles, acts);
  calm = el("p", "inbox-calm", "Nothing is waiting on you.");
  calm.hidden = true;
  view.append(head, calm);
  SECTIONS.forEach(function (s) {
    // "Waiting on you" is named for screen readers only: it comes first,
    // right under the line that says "12 waiting on you".
    var sec = el("section", "inbox-sec"), sh = el("h3", s[0] === "waiting" ? "sr-only" : null);
    sh.id = "inbox-" + s[0] + "-h";
    sec.setAttribute("aria-labelledby", sh.id);
    sec.dataset.section = s[0];
    var ul = el("ul", "inbox-list");
    sec.append(sh, ul);
    lists[s[0]] = ul;
    heads[s[0]] = sh;
    view.append(sec);
  });
  summary = createSummary(function () {
    otherOpen = !otherOpen;
    selected = "other";
    paint();
  }, openActivity);
  otherList = el("ul", "inbox-list inbox-other-list");
  otherList.setAttribute("aria-label", "Other updates");
  otherList.append(summary.li);
  empty = el("p", "inbox-empty muted");
  empty.hidden = true;
  view.append(otherList, empty);
  snoozeBtn = el("button", "link inbox-snoozed-toggle");
  snoozeBtn.type = "button";
  snoozeBtn.setAttribute("aria-expanded", "false");
  snoozeBtn.addEventListener("click", function () {
    showingSnoozed = !showingSnoozed;
    snoozeBtn.setAttribute("aria-expanded", String(showingSnoozed));
    showSnoozed(showingSnoozed);
    paint();
  });
  snoozedList = el("ul", "inbox-list inbox-snoozed");
  snoozedList.hidden = true;
  snoozedList.setAttribute("aria-label", "Snoozed");
  view.append(snoozeBtn, snoozedList);
  document.querySelector("main .wrap").append(view);
  view.addEventListener("keydown", onListKey);
  window.addEventListener("keydown", onKey);
  onInboxChange(paint);
  if (/^\/+inbox\/?$/.test(window.location.pathname)) document.documentElement.classList.add("view-inbox");
}

// ------------------------------------------------------------ opening

function open(i, from) {
  var t = target(i, ui);
  if (t && t.kind === "rollup") {
    var id = itemId(i), on = !expanded[id];
    if (on) expanded[id] = true; else delete expanded[id];
    selected = id;
    if (on && i.unread) setRead(i, true);
    else paint();
    announce(on ? i.count + " merged task" + (i.count === 1 ? "" : "s") + " listed" : "Closed");
    return;
  }
  if (i.unread) setRead(i, true);
  if (!t) { announce("Marked read"); return; }
  if (t.kind === "task") {
    if (findTask(t.id) && ui.openDetail) ui.openDetail(t.id, from);
    else announce("That task isn't on the board any more");
  } else if (t.kind === "request") {
    ui.openAsk({ project: i.project, id: t.id, from: from });
  } else {
    go("/squad/" + encodeURIComponent(t.name) + "?project=" + encodeURIComponent(i.project));
  }
}

function openMember(i, m, from) {
  select(memberId(i, m));
  var id = i.project + "--" + m.task;
  if (findTask(id) && ui.openDetail) ui.openDetail(id, from);
  else announce("That task isn't on the board any more");
}

// The Activity feed lives on the board: go there and open it (a drawer
// below 1280 px or with the rail hidden).
function openActivity() {
  go(routeUrl("board", ALL));
  var t = $("activity-toggle");
  if (t && t.offsetParent !== null && t.getAttribute("aria-expanded") !== "true") t.click();
}

function toggleRead(i) {
  if (i.section === "waiting") { announce("This waits on you until you act on it; H snoozes it"); return; }
  setRead(i, !!i.unread);
  announce(i.unread ? "Marked unread" : "Marked read");
}

// ------------------------------------------------------------ painting

function fill(ul, nodes) {
  var same = nodes.length === ul.children.length && nodes.every(function (n, k) { return ul.children[k] === n; });
  if (same) return;
  var a = document.activeElement, had = a && ul.contains(a) ? a : null;
  ul.replaceChildren.apply(ul, nodes);
  if (had && had.isConnected) had.focus({ preventScroll: true });
}

function visible() {
  return Array.prototype.slice.call(view.querySelectorAll(".inbox-list:not([hidden]) .inbox-row"))
    .filter(function (b) { return !b.closest("[hidden]"); });
}

function rove() {
  var all = visible();
  if (!all.length) { selected = null; return; }
  if (!all.some(function (b) { return b.dataset.id === selected; })) {
    var a = document.activeElement, lost = a === document.body || !a || !a.isConnected;
    selected = all[Math.min(selIndex, all.length - 1)].dataset.id;
    if (lost && wasFocused) all.filter(function (b) { return b.dataset.id === selected; })[0].focus({ preventScroll: true });
  }
  all.forEach(function (b, k) {
    var on = b.dataset.id === selected;
    if (on) selIndex = k;
    b.tabIndex = on ? 0 : -1;
    b.closest("li").classList.toggle("is-selected", on);
    var line = b.parentNode.classList.contains("inbox-line") ? b.parentNode : null;
    if (line) line.querySelectorAll(".inbox-act").forEach(function (x) { x.tabIndex = on ? 0 : -1; });
  });
}

function newest(a, b) { return String(b.time).localeCompare(String(a.time)) || b.event_id - a.event_id; }

function paint() {
  if (!view || state.view !== "inbox") return;
  var d = inboxData();
  if (captured !== state.project && d.ready && d.loadedFor === state.project) {
    // Opening the page records "seen" once its items are in.
    captured = state.project;
    markSeen();
  }
  wasFocused = view.contains(document.activeElement) && document.activeElement !== view.querySelector("#inbox-title");
  var keep = {};
  function row(i, snoozed) {
    keep[itemId(i)] = 1;
    return rows.rowFor(i, { snoozed: snoozed, expanded: !!expanded[itemId(i)] });
  }
  var unread = 0;
  SECTIONS.forEach(function (s) {
    var mine = d.items.filter(function (i) { return i.section === s[0]; }).sort(newest);
    fill(lists[s[0]], mine.map(function (i) { return row(i, false); }));
    lists[s[0]].parentNode.hidden = !mine.length;
    var n = s[0] === "waiting" ? 0 : mine.filter(function (i) { return i.unread; }).length;
    unread += n;
    heads[s[0]].textContent = s[1] + " (" + mine.length + ")";
    heads[s[0]].setAttribute("aria-label", s[1] + ", " + mine.length + " item" + (mine.length === 1 ? "" : "s") +
      (n ? ", " + n + " unread" : ""));
  });
  var sn = showingSnoozed ? d.snoozedItems : [];
  fill(snoozedList, sn.map(function (i) { return row(i, true); }));
  snoozedList.hidden = !showingSnoozed;
  snoozeBtn.hidden = !d.snoozed && !showingSnoozed;
  snoozeBtn.textContent = (showingSnoozed ? "Hide snoozed" : "Show snoozed") + " (" + d.snoozed + ")";
  rows.forget(keep);
  Object.keys(expanded).forEach(function (id) { if (!keep[id]) delete expanded[id]; });
  var loading = !d.ready;
  calm.hidden = loading || !!d.error || d.waiting > 0;
  summary.paint(d.summaries, otherOpen);
  otherList.hidden = loading || !!d.error;
  empty.hidden = !d.error;
  empty.textContent = d.error ? "Couldn't load the inbox: " + d.error : "";
  var parts = (d.waiting ? [d.waiting + " waiting on you"] : []).concat(unread ? [unread + " unread"] : []);
  sub.textContent = loading ? "Loading…" : parts.join(", ") || "All read";
  view.querySelector(".inbox-all").disabled = !canReadAll();
  rove();
}

// ------------------------------------------------------------ keys

function found() { return selected ? rows.find(selected) : null; }

function select(id, focus) {
  selected = id;
  rove();
  if (focus) {
    var b = visible().filter(function (x) { return x.dataset.id === id; })[0];
    if (b) { b.focus(); b.scrollIntoView({ block: "nearest" }); }
  }
}

function step(by) {
  var all = visible();
  if (!all.length) return;
  var at = all.findIndex(function (b) { return b.dataset.id === selected; });
  var next = at < 0 ? 0 : Math.max(0, Math.min(all.length - 1, at + by));
  select(all[next].dataset.id, true);
}

// Arrows inside the lists only (they scroll the page elsewhere).
function onListKey(e) {
  if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || menu) return;
  if (!e.target.closest || !e.target.closest(".inbox-item")) return;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); step(e.key === "ArrowDown" ? 1 : -1); }
  else if (e.key === "Home" || e.key === "End") { e.preventDefault(); step(e.key === "Home" ? -1e6 : 1e6); }
}

function onKey(e) {
  if (state.view !== "inbox" || !view || e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || menu) return;
  if (typing(e.target) || typing(document.activeElement) || document.querySelector("dialog[open]")) return;
  var k = e.key, f = found(), i = f && !f.member ? f.item : null;
  if (k === "j" || k === "J" || k === "k" || k === "K") { e.preventDefault(); step(/j/i.test(k) ? 1 : -1); return; }
  if ((k === "e" || k === "E") && e.shiftKey) { e.preventDefault(); readAll(); return; }
  if (k === "Enter" && !(e.target.closest && e.target.closest("button, a"))) {
    var b = visible().filter(function (x) { return x.dataset.id === selected; })[0];
    if (b) { e.preventDefault(); b.click(); }
    return;
  }
  if (!i || selectedSnoozed()) return;
  if (k === "e") { e.preventDefault(); toggleRead(i); }
  else if (k === "h" || k === "H") {
    e.preventDefault();
    openMenu(i, rows.get(selected).li.querySelector(".inbox-line .inbox-act:last-child"));
  }
}

function selectedSnoozed() { var c = rows.get(selected); return !!(c && c.li.parentNode === snoozedList); }

// ------------------------------------------------------------ snooze menu

function tomorrowMorning() {
  var d = new Date();
  d.setDate(d.getDate() + 1);
  d.setHours(9, 0, 0, 0);
  return d;
}

function utc(d) { return d.toISOString().replace(/\.\d+Z$/, "Z"); }

function openMenu(i, anchor) {
  closeMenu(false);
  var opts = [["For 1 hour", { until: utc(new Date(Date.now() + 3600e3)) }, "Snoozed for 1 hour"],
              ["Until tomorrow morning", { until: utc(tomorrowMorning()) }, "Snoozed until tomorrow at 9:00"],
              ["Until it changes", { until_change: true }, "Snoozed until it changes"]];
  var box = el("div", "inbox-menu");
  box.setAttribute("role", "menu");
  box.setAttribute("aria-label", "Snooze " + i.title);
  opts.forEach(function (o) {
    var b = el("button", null, o[0]);
    b.type = "button";
    b.setAttribute("role", "menuitem");
    b.tabIndex = -1;
    b.addEventListener("click", function () {
      var back = neighbour();
      closeMenu(false);
      snooze(i, o[1]);
      announce(o[2]);
      if (back) select(back, true); else view.querySelector("#inbox-title").focus();
    });
    box.append(b);
  });
  box.addEventListener("keydown", function (e) {
    var items = Array.prototype.slice.call(box.querySelectorAll("button")), at = items.indexOf(document.activeElement);
    if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); e.stopPropagation(); closeMenu(true); }
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      items[(at + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length].focus();
    } else if (e.key === "Home" || e.key === "End") { e.preventDefault(); items[e.key === "Home" ? 0 : items.length - 1].focus(); }
  });
  anchor.closest(".inbox-line").append(box);
  menu = { box: box, anchor: anchor, id: itemId(i) };
  box.querySelector("button").focus();
}

// The row to select once the current one leaves the list (not its own
// merged tasks, which leave with it).
function neighbour() {
  var all = visible().filter(function (b) { return b.dataset.id.indexOf(selected + "/") !== 0; });
  var at = all.findIndex(function (b) { return b.dataset.id === selected; });
  var n = all[at + 1] || all[at - 1];
  return n ? n.dataset.id : null;
}

function closeMenu(restore) {
  if (!menu) return;
  var m = menu;
  menu = null;
  m.box.remove();
  if (restore && m.anchor.isConnected) m.anchor.focus();
}

// ------------------------------------------------------------ the view

export function renderInbox() {
  if (!view) return;
  var on = state.view === "inbox";
  document.documentElement.classList.toggle("view-inbox", on);
  view.hidden = !on;
  if (on && !wasOn) {
    captured = null;
    view.querySelector("#inbox-title").focus({ preventScroll: true });
  }
  if (!on && wasOn) closeMenu(false);
  wasOn = on;
  if (!on) return;
  document.title = "Inbox · ServicePM";
  paint();
}

function focusInbox() {
  var b = visible().filter(function (x) { return x.dataset.id === selected; })[0];
  (b || view.querySelector("#inbox-title")).focus();
}

document.addEventListener("click", function (e) {
  if (menu && !menu.box.contains(e.target) && e.target !== menu.anchor) closeMenu(false);
});

feature({ name: "inbox-view", order: 311, bind: build, render: renderInbox,
          ui: { renderInbox: renderInbox, focusInbox: focusInbox } });
