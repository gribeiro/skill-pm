// PM local board: room for the header's view links (docs/design/
// direction.md, Header, "View links first"). A link in the header's views
// that carries data-nav-fit (every plugin's board.navLink, plugin-pages.js;
// any later built-in view that should follow the same rule) shows on every
// view, in the same place, from 1024 px: the views come right after the
// mark, so nothing that gives way here moves them. Where the row is full
// (the Board's, with its pickers and counts) the items after the spacer
// give way first, one step at a time and only as far as the links need,
// each step a state the header already has at a narrower width (STEPS,
// css/800-nav-room.css):
//   labels    the Project label, "Show ", the live word and, with a mouse,
//             the command button (Ctrl+K opens the menu; as below 1280 px)
//   needs     Needs you as its icon and count (as below 1280 px)
//   mode      the mode switch, last in the row (as below 1280 px with a
//             mouse; Settings > Board and the command menu have it)
//   closed    Show closed while it is off (Settings > Board has it; the
//             sprint strip's note says what it hides)
//   names     the Project, Squad and Sprint pickers narrow, each down to
//             8rem (or its own width, if less): a long name ends in an
//             ellipsis, the whole of it in the box's tooltip and its list
//   words     the Inbox, Triage and Requests words (all three; as below 1440 px)
//   activity  Activity as its icon (as from 641 to 1023 px)
//   pickers   the pickers narrow further (the row's last resort, down to
//             4.5rem); what they can still give counts as the room to spare
// The words come after Show closed and the pickers' names so that they show
// at 1440 px with ordinary content (s20-header-and-phone: a project name of
// about 14 characters, a sprint name of about 22, counts up to two digits,
// the default view links, no plugin links); only unusual content (longer
// names, plugin links, three-digit counts) takes them.
// Only when every step is taken and a link still does not fit is it
// hidden; the command menu's "Go to <title>" leads to its page. The row
// stays one row and keeps its height; nothing overflows and 16 px stay
// free. From 641 to 1023 px
// the fold is the header's overflow and no step is taken; on a phone the
// links are rows of the Filters disclosure (css/640-plugin-nav-phone.css).
// The current page's link is tried first and always shows; then the others
// in their order in the views, and once one does not fit none after it
// shows (the shown links are a prefix of the views' order, plus the current
// page's), so the last link gives way first and its going moves no other
// link: Insights (kept last, data-nav-fit="end", insights.js), then
// the plugins' links from the last, then Roadmap. Measured after every render, resize and header change;
// the steps are taken and measured within one task, so nothing flickers.
// The same steps on every view (board-nits-from-demo-shots): a view that
// hides the Board's own header items (Roadmap, Squads, Insights, Inbox,
// Triage, Settings, plugin pages: no squad and sprint pickers, Show closed,
// Needs you or Activity) had room to spare, so it took no step and showed
// the mode switch, the live word and the command button where the Board
// did not. The row is measured as the Board's (asBoard(): the page's
// html.view-* class, route-shell guard and those items' hiding lifted
// within the same task, so nothing is painted). The view shows what the
// Board shows at that width with that content.
import { $, ALL, feature, hasSquads, state } from "/core.js";
import { PHONE_QUERY } from "/phone.js";

export var DESKTOP_QUERY = "(min-width: 1024px)";
export var STEPS = ["labels", "needs", "mode", "closed", "names", "words", "activity", "pickers"];
var NAMES = STEPS.indexOf("names") + 1;       // the level from which the pickers may narrow to FLOOR_REM
var PICKERS = STEPS.indexOf("pickers") + 1;   // the level from which they may narrow to their 4.5rem floor
export var FLOOR_REM = 8;
var SPARE = 16;           // px the row keeps free with the links
var queued = false;
var rowWatch = null;      // the row's MutationObserver (bind): its records of asBoard() are dropped
var asIs = null;          // off the Board: {sig, floor, allowed}, the Board's steps and links for this row

// Off the Board, the row as the Board has it, for the measure: the page's
// html.view-* class goes (its rules hide the pickers, Show closed and Needs
// you), and the items the Board shows but this view hides by attribute or
// class (the squad picker, Needs you on Squads, Activity) show. Returns
// the undo, or null on the Board. Layout only, undone before the task ends.
function asBoard() {
  var root = document.documentElement, undo = [];
  var views = Array.prototype.filter.call(root.classList, function (c) { return /^view-/.test(c); });
  if (!views.length) return null;
  views.forEach(function (c) { root.classList.remove(c); });
  undo.push(function () { views.forEach(function (c) { root.classList.add(c); }); });
  // route.js keeps Board-only controls out of the first paint on other
  // routes. Those controls also need to be present for this measurement.
  if (!root.hasAttribute("data-board-route")) {
    root.setAttribute("data-board-route", "");
    undo.push(function () { root.removeAttribute("data-board-route"); });
  }
  // Squads requires a project. The Board's picker also sizes itself for
  // "All projects" when it has multiple projects.
  if (state.view === "squads" && state.projects.length > 1) {
    var sizer = bar().querySelector('label[for="project"] .combo-sizer');
    if (sizer) {
      var choice = document.createElement("span");
      choice.textContent = "All projects";
      sizer.append(choice);
      undo.push(function () { choice.remove(); });
    }
  }
  function show(n, on) {
    if (!n || !n.hidden || !on) return;
    n.hidden = false;
    undo.push(function () { n.hidden = true; });
  }
  show($("squad-wrap"), state.project !== ALL && (hasSquads() || state.squad !== ALL));
  show($("needs"), true);
  var act = $("activity-toggle");
  show(act, true);
  if (act && act.classList.contains("no-rail")) {
    act.classList.remove("no-rail");
    undo.push(function () { act.classList.add("no-rail"); });
  }
  return function () {
    undo.reverse().forEach(function (f) { f(); });
    if (rowWatch) rowWatch.takeRecords();
  };
}

function bar() { return document.querySelector("header.top .bar"); }

// A view link by where it leads (a plugin's link may be made again).
function linkKey(a) { return a.getAttribute("href") || a.id; }

function matches(q) { return !!(window.matchMedia && window.matchMedia(q).matches); }

// The width the page must keep within: the layout viewport, not the page's
// own width (on a phone's browser innerWidth grows with an overflowing row).
function screenWidth() {
  return Math.min(window.innerWidth, document.documentElement.clientWidth || window.innerWidth);
}

function spare(b) {
  var s = b.querySelector(":scope > .spacer");
  return s && getComputedStyle(s).display !== "none" ? s.getBoundingClientRect().width : null;
}

// The pickers' own widths (the select or its combobox, not the label's
// word), and what they can still give: their widths above their floor.
function pickers(b) {
  var out = { w: [], give: 0 };
  Array.prototype.forEach.call(b.querySelectorAll(":scope > label.filter:not(.closed-filter)"), function (l) {
    var r = l.getBoundingClientRect(), w = 0;
    if (r.width < 2) return;
    Array.prototype.forEach.call(l.querySelectorAll(":scope > select, :scope > .combo"), function (c) {
      w += c.getBoundingClientRect().width;
    });
    out.w.push(w);
    out.give += Math.max(0, r.width - (parseFloat(getComputedStyle(l).minWidth) || r.width));
  });
  return out;
}

// The row's state: the vertical middle of each shown item (but the views,
// whose width the links change), the views' top, the row's height, the
// spare room, the pickers' widths and the overflow.
function measure(b) {
  var views = b.querySelector("nav.views"), mids = new Map();
  Array.prototype.forEach.call(b.children, function (c) {
    if (c === views || c.hidden) return;
    var r = c.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return;
    var pos = getComputedStyle(c).position;
    if (pos === "absolute" || pos === "fixed") return;   // popovers, visually hidden text
    mids.set(c, (r.top + r.bottom) / 2);
  });
  var vr = views ? views.getBoundingClientRect() : null;
  return { mids: mids, views: vr ? vr.top : null, mid: vr ? (vr.top + vr.bottom) / 2 : null,
           height: b.getBoundingClientRect().height, spare: spare(b), pick: pickers(b),
           over: document.documentElement.scrollWidth > screenWidth() };
}

function fits(base, now, level) {
  if (now.over) return false;
  if (base.views !== null && Math.abs(now.views - base.views) > 4) return false;
  if (now.height > base.height + 0.5) return false;
  var row = true;
  now.mids.forEach(function (m, c) {
    var was = base.mids.has(c) ? base.mids.get(c) : base.mid;
    if (was !== null && Math.abs(m - was) > 4) row = false;
  });
  if (!row) return false;
  if (now.pick.w.length !== base.pick.w.length) return false;
  // Before "names" a picker keeps its own width; before "pickers", at least
  // FLOOR_REM (or its own width, if less).
  var floor = FLOOR_REM * (parseFloat(getComputedStyle(document.documentElement).fontSize) || 16);
  var give = 0;
  for (var i = 0; i < now.pick.w.length; i++) {
    var min = level < NAMES ? base.pick.w[i] : Math.min(base.pick.w[i], floor);
    if (level < PICKERS && now.pick.w[i] < min - 0.5) return false;
    give += Math.max(0, now.pick.w[i] - min);
  }
  if (now.spare === null || base.spare === null) return true;
  // Once the pickers may narrow, what they can still give is room too.
  give = level >= PICKERS ? now.pick.give : level >= NAMES ? give : 0;
  return now.spare + give >= Math.min(SPARE, base.spare);
}

function setLevel(b, level) {
  var v = STEPS.slice(0, level).join(" ");
  if ((b.getAttribute("data-room") || "") === v) return;
  if (v) b.setAttribute("data-room", v); else b.removeAttribute("data-room");
}

// Show every view link that fits, taking the fewest steps; layout reads only.
export function fitNav() {
  var b = bar();
  if (!b) return;
  var root = document.documentElement, views = /(^|\s)view-/.test(root.className);
  // Simple view keeps its own short row on every view (direction.md's
  // "Simple view on" rows), so it is fitted as it is.
  if (!views || root.hasAttribute("data-simple") || !matches(DESKTOP_QUERY)) { asIs = null; fit(b, 0, null, false); return; }
  // As the Board: the steps and the links it shows. Then the view's own
  // row from there: at least those steps and at most those links (the
  // current page's always), more steps only where the view's own row
  // needs them. The Board's answer is kept while the row's words, the
  // width, the view and the look are the same (a poll, the live dot).
  var sig = JSON.stringify([screenWidth(), b.textContent, b.querySelectorAll("[hidden], .has-new").length,
                            document.documentElement.className,
                            document.documentElement.getAttribute("data-simple"),
                            document.documentElement.getAttribute("data-theme-name"), matches("(pointer: coarse)"),
                            state.project, state.squad]);
  if (!asIs || asIs.sig !== sig) {
    var undo = asBoard(), floor = 0, allowed = [];
    try {
      fit(b, 0, null, true);
      floor = (b.getAttribute("data-room") || "").split(" ").filter(Boolean).length;
      b.querySelectorAll("nav.views > a[data-nav-fit]:not(.nav-nofit)").forEach(function (a) { allowed.push(linkKey(a)); });
    } finally { if (undo) undo(); }
    asIs = { sig: sig, floor: floor, allowed: allowed };
  }
  fit(b, asIs.floor, asIs.allowed, false);
}

// The row's steps and links. `floor`: the fewest steps; `allowed`: the only
// links (by linkKey) that may show besides the current page's; `board`: as
// on the Board, where no view link is the current page's.
function fit(b, floor, allowed, board) {
  function current(a) { return !board && a.getAttribute("aria-current") === "page"; }
  var links = Array.prototype.slice.call(b.querySelectorAll("nav.views > a[data-nav-fit]"));
  setLevel(b, 0);
  links.forEach(function (a) { a.classList.remove("plugin-nav-nofit"); a.classList.add("nav-nofit"); });
  if (!links.length) return;
  if (matches(PHONE_QUERY)) {
    // Never in a phone's row, but on its own page (a plugin's link is hidden
    // there by css/640-plugin-nav-phone.css; Roadmap's stays, as Insights's).
    links.forEach(function (a) { if (a.getAttribute("aria-current") === "page") a.classList.remove("nav-nofit"); });
    return;
  }
  var top = matches(DESKTOP_QUERY) ? STEPS.length : 0;
  // The base is the roomiest row (every step taken, no link): the pickers
  // at their own widths and the most room to spare. Measured at no step, a
  // row already full without the links (two-digit counts at 1440 px) had
  // squeezed pickers and no spare as its base, and any step "fitted".
  setLevel(b, top);
  var base = measure(b);
  setLevel(b, floor);
  if (base.over) return;
  var level = floor, gone = false;
  // One link at a time, from the level reached so far: true when it fits.
  function place(a) {
    a.classList.remove("nav-nofit");
    for (var l = level; l <= top; l++) {
      setLevel(b, l);
      if (fits(base, measure(b), l)) { level = l; return true; }
    }
    return false;
  }
  // The current page's link first; it never gives way: where even it
  // does not fit with every step taken, it shows with every step taken.
  links.forEach(function (a) {
    if (!current(a)) return;
    if (!place(a)) level = top;
    setLevel(b, level);
  });
  // Then the others in their order. Once one does not fit, every link
  // after it stays hidden too, even a narrower one that would: the shown
  // links are always the first ones in the views (and the current page's),
  // so the last gives way first and a link's going moves no other link.
  links.forEach(function (a) {
    if (current(a)) return;
    if (gone) return;
    if (allowed && allowed.indexOf(linkKey(a)) < 0) { gone = true; return; }   // the Board doesn't show it
    a.classList.remove("nav-nofit");
    if (!a.getClientRects().length) return;   // hidden by its own page's rules (Simple view, ...)
    if (place(a)) return;
    a.classList.add("nav-nofit");
    setLevel(b, level);
    gone = true;
  });
}

export function fitNavSoon() {
  if (queued) return;
  queued = true;
  requestAnimationFrame(function () { queued = false; fitNav(); });
}

function bind() {
  window.addEventListener("resize", fitNavSoon);
  var head = document.querySelector("header.top");
  if (head && window.MutationObserver) {
    new MutationObserver(fitNavSoon).observe(head, { attributes: true, attributeFilter: ["class"] });
    // A count or button that changes outside a board render (the Inbox,
    // Triage and Requests counts) can take the links' room: fit again.
    // fitNav() only sets the links' classes and the row's data-room, which
    // this doesn't watch.
    var b = head.querySelector(".bar");
    if (b) {
      rowWatch = new MutationObserver(fitNavSoon);
      rowWatch.observe(b, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ["hidden"] });
    }
  }
  // Simple view and the theme change the row's items and fonts.
  new MutationObserver(fitNavSoon).observe(document.documentElement, { attributes: true,
                                                                       attributeFilter: ["data-simple", "data-theme-name"] });
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { asIs = null; fitNavSoon(); });
}

// Late after a render (renderOrder 985): the other modules have set their
// header items by then; inbox.js's title stays last (990), and a count it
// changes refits through the row's observer.
feature({ name: "nav-room", order: 601, renderOrder: 985, bind: bind, render: fitNav });
