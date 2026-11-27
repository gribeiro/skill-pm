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
import { $, feature } from "/core.js";
import { FOLD_QUERY } from "/phone.js";

var IDS = ["project", "squad-wrap", "sprint-wrap", "closed-wrap"];

function labels() {
  return IDS.map(function (id) {
    var n = $(id);
    return n && n.tagName !== "LABEL" ? n.closest("label") : n;
  }).filter(Boolean);
}

export function placePickers(folded) {
  var bar = document.querySelector("header.top .bar"), spacer = bar && bar.querySelector(".spacer");
  var btn = $("filters-toggle"), after = folded ? btn : spacer;
  if (!after) return;
  var had = document.activeElement;
  labels().forEach(function (l) {
    if (after.nextElementSibling !== l) after.after(l);
    after = l;
  });
  // Moving a node blurs it: put focus back where it was.
  if (had && had !== document.activeElement && had.isConnected && document.contains(had)) had.focus({ preventScroll: true });
}

function bindFiltersOrder() {
  var mq = window.matchMedia ? window.matchMedia(FOLD_QUERY) : null;
  if (!mq) return;
  var sync = function () { placePickers(mq.matches); };
  if (mq.addEventListener) mq.addEventListener("change", sync);
  else if (mq.addListener) mq.addListener(sync);
  sync();
}

feature({ name: "filters-order", order: 581, bind: bindFiltersOrder });
