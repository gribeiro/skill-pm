// PM local board: the Inbox page (/inbox, a view like Squads and Settings;
// inbox.js holds the data). Newest first, in two sections: "Needs you"
// (waits on you now) and "Updates" (for your information). Each row: an
// unread dot (with the word for screen readers, and a bold title), the
// title, the Activity sentence of its newest event, when, and Read and
// Snooze buttons. Rows are one roving Tab stop; keys while the page shows:
//   J / K or Down / Up   next / previous row
//   Enter                open the task's sheet (or the request) and mark it read
//   E / Shift+E          mark read or unread / mark all read
//   H                    snooze: 1 hour, tomorrow morning, until it changes
// Opening the page records "seen" but marks nothing read. Rows are kept
// across polls (rebuilt only when their text changes), and so is the
// selected row and focus. While it shows, html.view-inbox hides the board's
// own parts (css/310-inbox.css).
import { ALL, ago, el, feature, findTask, go, state, ui, when } from "/core.js";
import { announce, typing } from "/keys.js";
import { inboxData, itemId, markSeen, onInboxChange, readAll, setRead, showSnoozed, snooze } from "/inbox.js";

var view, sub, lists = {}, empty, snoozeBtn, snoozedList, menu = null;
var rows = {};          // item id -> {sig, li}
var selected = null;    // item id of the roving row
var wasOn = false, newIds = {}, captured = null, showingSnoozed = false, selIndex = 0, wasFocused = false;

function build() {
  view = el("section", "inbox-view");
  view.id = "inbox-view";
  view.setAttribute("aria-labelledby", "inbox-title");
  view.hidden = true;
  var head = el("div", "inbox-head"), h = el("h2", null, "Inbox");
  h.id = "inbox-title";
  h.tabIndex = -1;
  sub = el("p", "muted small inbox-sub");
  var all = el("button", "inbox-all", "Mark all read");
  all.type = "button";
  all.setAttribute("aria-keyshortcuts", "Shift+E");
  all.addEventListener("click", function () { readAll(); });
  var titles = el("div", "inbox-titles");
  titles.append(h, sub);
  head.append(titles, all);
  view.append(head);
  [["needs", "Needs you"], ["updates", "Updates"]].forEach(function (s) {
    var sec = el("section", "inbox-sec"), sh = el("h3", null, s[1]);
    sh.id = "inbox-" + s[0] + "-h";
    sec.setAttribute("aria-labelledby", sh.id);
    var ul = el("ul", "inbox-list");
    ul.dataset.section = s[0];
    sec.append(sh, ul);
    lists[s[0]] = ul;
    view.append(sec);
  });
  empty = el("p", "inbox-empty muted");
  empty.hidden = true;
  view.append(empty);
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

// ------------------------------------------------------------ rows

function target(i) {
  if (i.task) return { kind: "task", id: i.project + "--" + i.task };
  var m = /^request:(\d+)$/.exec(i.key);
  if (m && ui.openAsk) return { kind: "request", id: Number(m[1]) };
  m = /^squad:(.+)$/.exec(i.key);
  if (m) return { kind: "squad", name: m[1] };
  return null;
}

function open(i, from) {
  var t = target(i);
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

function sig(i, snoozed) {
  return [i.title, i.summary, i.time, i.unread, i.count, !!(newIds[itemId(i)] || i.new), snoozed, state.project === ALL,
          ago(i.time)].join("|");
}

// One <li> per item, kept for as long as the item is listed (focus and an
// open Snooze menu survive polls); its text is redrawn when it changes.
function rowFor(i, snoozed) {
  var id = itemId(i), s = sig(i, snoozed), c = rows[id];
  if (!c || c.snoozed !== snoozed) c = rows[id] = makeRow(id, snoozed);
  c.item = i;
  if (c.sig === s) return c.li;
  c.sig = s;
  c.li.dataset.unread = i.unread ? "true" : "false";
  var t = target(i);
  if (t && t.kind === "task") c.main.setAttribute("aria-haspopup", "dialog");
  else c.main.removeAttribute("aria-haspopup");
  var title = el("span", "inbox-title");
  if (i.unread) title.append(el("span", "sr-only", "Unread: "));
  title.append(i.title);
  var meta = el("span", "inbox-meta");
  if (state.project === ALL) meta.append(el("span", "proj", i.project));
  if (newIds[id] || i.new) meta.append(el("span", "inbox-new", "New"));
  var tm = el("time", null, ago(i.time));
  tm.dateTime = i.time;
  tm.title = when(i.time);
  meta.append(tm);
  if (i.count > 1) meta.append(el("span", null, i.count + " updates"));
  if (snoozed) {
    meta.append(el("span", null, i.snoozed_until && i.snoozed_until < "9999"
      ? "snoozed until " + when(i.snoozed_until) : "snoozed until it changes"));
  }
  c.text.replaceChildren(title, el("span", "inbox-summary", i.summary), meta);
  if (snoozed) {
    c.acts[0].setAttribute("aria-label", "Unsnooze: " + i.title);
  } else {
    c.acts[0].textContent = i.unread ? "Mark read" : "Mark unread";
    c.acts[0].setAttribute("aria-label", (i.unread ? "Mark read: " : "Mark unread: ") + i.title);
    c.acts[1].setAttribute("aria-label", "Snooze: " + i.title);
  }
  return c.li;
}

function makeRow(id, snoozed) {
  var li = el("li", "inbox-item");
  li.dataset.id = id;
  var main = el("button", "inbox-row");
  main.type = "button";
  main.dataset.id = id;
  main.tabIndex = -1;
  var dot = el("span", "inbox-dot");
  dot.setAttribute("aria-hidden", "true");
  var text = el("span", "inbox-text");
  main.append(dot, text);
  function item() { return rows[id] ? rows[id].item : null; }
  main.addEventListener("click", function () { if (item()) { select(id); open(item(), main); } });
  var box = el("span", "inbox-acts"), acts;
  if (snoozed) {
    acts = [action("Unsnooze", function () { snooze(item(), { until: null }); announce("Back in the inbox"); })];
  } else {
    acts = [action("Mark read", function () { toggleRead(item()); }, "E"),
            action("Snooze", function (e) { openMenu(item(), e.currentTarget); }, "H")];
  }
  box.append.apply(box, acts);
  li.append(main, box);
  return { li: li, main: main, text: text, acts: acts, snoozed: snoozed, sig: null, item: null };
}

function action(label, fn, key) {
  var b = el("button", "inbox-act", label);
  b.type = "button";
  b.tabIndex = -1;
  if (key) b.setAttribute("aria-keyshortcuts", key);
  b.addEventListener("click", fn);
  return b;
}

function toggleRead(i) {
  setRead(i, !!i.unread);
  announce(i.unread ? "Marked unread" : "Marked read");
}

function fill(ul, nodes) {
  var same = nodes.length === ul.children.length && nodes.every(function (n, k) { return ul.children[k] === n; });
  if (same) return;
  var a = document.activeElement, had = a && ul.contains(a) ? a : null;
  ul.replaceChildren.apply(ul, nodes);
  if (had && had.isConnected) had.focus({ preventScroll: true });
}

function visible() { return Array.prototype.slice.call(view.querySelectorAll(".inbox-list:not([hidden]) .inbox-row")); }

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
    b.closest("li").querySelectorAll(".inbox-act").forEach(function (x) { x.tabIndex = on ? 0 : -1; });
  });
}

function paint() {
  if (!view || state.view !== "inbox") return;
  var d = inboxData();
  if (captured !== state.project && d.ready && d.loadedFor === state.project) {
    // What was new when the page opened keeps its "New" mark while it shows.
    captured = state.project;
    newIds = {};
    d.items.forEach(function (i) { if (i.new) newIds[itemId(i)] = true; });
    Object.keys(rows).forEach(function (id) { rows[id].sig = null; });
    markSeen();
  }
  wasFocused = view.contains(document.activeElement) && document.activeElement !== view.querySelector("#inbox-title");
  var needs = d.items.filter(function (i) { return i.needs_you; });
  var upd = d.items.filter(function (i) { return !i.needs_you; });
  var keep = {};
  fill(lists.needs, needs.map(function (i) { keep[itemId(i)] = 1; return rowFor(i, false); }));
  fill(lists.updates, upd.map(function (i) { keep[itemId(i)] = 1; return rowFor(i, false); }));
  lists.needs.parentNode.hidden = !needs.length;
  lists.updates.parentNode.hidden = !upd.length;
  var sn = showingSnoozed ? d.snoozedItems : [];
  fill(snoozedList, sn.map(function (i) { keep[itemId(i)] = 1; return rowFor(i, true); }));
  snoozedList.hidden = !showingSnoozed;
  snoozeBtn.hidden = !d.snoozed && !showingSnoozed;
  snoozeBtn.textContent = (showingSnoozed ? "Hide snoozed" : "Show snoozed") + " (" + d.snoozed + ")";
  Object.keys(rows).forEach(function (id) { if (!keep[id]) delete rows[id]; });
  var loading = !d.ready;
  empty.hidden = loading || !!d.items.length;
  empty.textContent = d.error ? "Couldn't load the inbox: " + d.error
    : "Nothing here. Merges, tasks sent to you, questions, failed runs, new comments and sprint closes show up here as they happen.";
  sub.textContent = loading ? "Loading…" : d.unread
    ? d.unread + " unread" + (d.needsYou ? " · " + d.needsYou + " need" + (d.needsYou === 1 ? "s" : "") + " you" : "")
    : "All read";
  view.querySelector(".inbox-all").disabled = !d.unread;
  rove();
}

// ------------------------------------------------------------ keys

function selectedItem() { return rows[selected] ? rows[selected].item : null; }
function selectedSnoozed() { return !!(rows[selected] && rows[selected].li.parentNode === snoozedList); }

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

// Arrows inside the list only (they scroll the page elsewhere).
function onListKey(e) {
  if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || menu) return;
  if (!e.target.closest || !e.target.closest(".inbox-item")) return;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); step(e.key === "ArrowDown" ? 1 : -1); }
  else if (e.key === "Home" || e.key === "End") { e.preventDefault(); step(e.key === "Home" ? -1e6 : 1e6); }
}

function onKey(e) {
  if (state.view !== "inbox" || !view || e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || menu) return;
  if (typing(e.target) || typing(document.activeElement) || document.querySelector("dialog[open]")) return;
  var k = e.key, i = selectedItem();
  if (k === "j" || k === "J" || k === "k" || k === "K") { e.preventDefault(); step(/j/i.test(k) ? 1 : -1); return; }
  if ((k === "e" || k === "E") && e.shiftKey) { e.preventDefault(); readAll(); return; }
  if (k === "Enter" && i && !(e.target.closest && e.target.closest("button, a"))) { e.preventDefault(); open(i, null); return; }
  if (!i || selectedSnoozed()) return;
  if (k === "e") { e.preventDefault(); toggleRead(i); }
  else if (k === "h" || k === "H") {
    e.preventDefault();
    var li = rows[selected].li;
    openMenu(i, li.querySelector(".inbox-act:last-child"));
  }
}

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
  var li = anchor.closest("li");
  li.append(box);
  menu = { box: box, anchor: anchor, id: itemId(i) };
  box.querySelector("button").focus();
}

// The row to select once the current one leaves the list.
function neighbour() {
  var all = visible(), at = all.findIndex(function (b) { return b.dataset.id === selected; });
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
    newIds = {};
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
