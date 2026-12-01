// PM local board: where the header pickers sit in the page, so the focus
// order follows what is seen. Up to 1023 px (phone.js FOLD_QUERY) the
// Project, Squad and Sprint pickers and Show closed live in the Filters
// disclosure, a band under the header row (css/560-header-tablet.css,
// 090-phone.css place it with `order`). Their markup comes before Needs you,
// so Tab reached them before the row's own buttons although they show below
// it. While folded they are moved to just after the Filters button (the
// disclosure's content follows its button); from 1024 px they go back after
// the row's spacer, where the row shows them. The elements keep their ids,
// listeners and state, and `order` still places them.
// Below 768 px (LINKS_QUERY) the page links fold into the disclosure too
// (Inbox, Triage, Roadmap, Settings, the command button, Insights and
// plugin pages' rows on a phone), and the open band shows them first, before the
// pickers. While it is open they are moved to just after the Filters
// button as well, the pickers after them; closed (or wider), each goes
// back to its own place in the row, where a comment marks it.
import { $, feature } from "/core.js";
import { FOLD_QUERY } from "/phone.js";

var IDS = ["project", "squad-wrap", "sprint-wrap", "closed-wrap"];
export var LINKS_QUERY = "(max-width: 767px)";
var LINKS = "#inbox-open, .triage-open, #roadmap-open, .settings-open, .cmdk-open, #insights-open, .plugin-nav-row";
var marks = [];   // [link, the comment at its place in the row]

function labels() {
  return IDS.map(function (id) {
    var n = $(id);
    return n && n.tagName !== "LABEL" ? n.closest("label") : n;
  }).filter(Boolean);
}

function keepFocus(fn) {
  var had = document.activeElement;
  fn();
  // Moving a node blurs it: put focus back where it was.
  if (had && had !== document.activeElement && had.isConnected && document.contains(had)) had.focus({ preventScroll: true });
}

// The folded page links after the Filters button (lead) or back in their
// places; returns the node the pickers go after when folded.
function placeLinks(lead, btn) {
  if (!lead) {
    marks.forEach(function (m) { if (m[1].isConnected) m[1].replaceWith(m[0]); });
    marks = [];
    return btn;
  }
  var bar = btn.parentNode, after = btn;
  Array.prototype.filter.call(bar.children, function (n) { return n !== btn && n.matches(LINKS); }).forEach(function (l) {
    if (!marks.some(function (m) { return m[0] === l; })) {
      var c = document.createComment("page link: " + (l.id || l.className));
      l.before(c);
      marks.push([l, c]);
    }
    if (after.nextElementSibling !== l) after.after(l);
    after = l;
  });
  return after;
}

export function placePickers(folded, linksLead) {
  var bar = document.querySelector("header.top .bar"), spacer = bar && bar.querySelector(".spacer");
  var btn = $("filters-toggle");
  if (!btn || !spacer) return;
  keepFocus(function () {
    var after = placeLinks(!!(folded && linksLead), btn);
    if (!folded) after = spacer;
    labels().forEach(function (l) {
      if (after.nextElementSibling !== l) after.after(l);
      after = l;
    });
  });
}

function bindFiltersOrder() {
  var mq = window.matchMedia ? window.matchMedia(FOLD_QUERY) : null;
  if (!mq) return;
  var narrow = window.matchMedia(LINKS_QUERY), head = document.querySelector("header.top");
  var sync = function () {
    placePickers(mq.matches, narrow.matches && !!head && head.classList.contains("filters-open"));
  };
  [mq, narrow].forEach(function (q) {
    if (q.addEventListener) q.addEventListener("change", sync);
    else if (q.addListener) q.addListener(sync);
  });
  if (head && window.MutationObserver) new MutationObserver(sync).observe(head, { attributes: true, attributeFilter: ["class"] });
  sync();
}

feature({ name: "filters-order", order: 581, bind: bindFiltersOrder });
