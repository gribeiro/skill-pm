// PM local board: where the focus goes when the Needs you strip re-renders
// (needs.js calls restoreFocus() at the end of every render). Send takes
// the answered row out of the list and Undo takes its receipt away, and
// both disable the button that had the focus first, so without this the
// focus ends on the page body and a keyboard user starts again from the
// top. After Send it goes to that answer's Undo or the collapsed receipt
// toggle. After Undo it goes to the reopened row when its owner comes
// back with the poll. Until then the strip's heading holds it. A render
// that rebuilds a focused row or receipt restores focus on its new node.
var intent = null; // {kind: "sent"|"undo", id: task id or null, first: true}

// needs.js's ctx: Send or Undo just finished; the next render places focus.
export function focusAfter(kind, id) { intent = { kind: kind, id: id || null, first: true }; }

// A click elsewhere is the user's own choice of where to be.
document.addEventListener("pointerdown", function () { if (intent && !intent.first) intent = null; }, true);

// What has the focus in the strip before a render, to find again after it.
export function focusMark(strip) {
  var a = document.activeElement;
  if (!a || a === document.body || !a.classList || !strip.contains(a)) return null;
  var sent = a.closest(".needs-sent-row");
  return { row: a.classList.contains("needs-row") ? a.dataset.id : null,
           more: a.classList.contains("needs-more"), receipt: sent ? sent.dataset.task : null,
           toggle: a.classList.contains("needs-sent-toggle") };
}

// p: {rows: {id: {li, b}}, more, sent, stop, head} as needs.js drew them.
export function restoreFocus(strip, mark, p) {
  if (intent && settle(strip, p)) return;
  if (!mark) return;
  var now = document.activeElement;
  if (now && now !== document.body && strip.contains(now) && !now.closest("[hidden]")) return;
  var target = shownRow(p, mark.row) || undoOf(p, mark.receipt) ||
    (mark.toggle && sentToggle(p)) ||
    (mark.more && p.more && p.more.isConnected && p.more) || p.stop || firstButton(p.sent);
  if (target) show(target);
}

// Place the focus Send or Undo asked for. True when it was placed or is
// waiting for the next render; false when the user went elsewhere.
function settle(strip, p) {
  var a = document.activeElement;
  var idle = !a || a === document.body || a === p.head;
  if (!idle && !(intent.first && strip.contains(a))) { intent = null; return false; }
  intent.first = false;
  var target = intent.kind === "sent" ? afterSend(p) : afterUndo(p);
  if (target) {
    intent = null;
    if (target === p.head) p.head.tabIndex = -1;
    if (document.activeElement !== target) show(target);
    return true;
  }
  // Not drawn yet: the heading holds the focus (the body when the strip is hidden).
  var head = headOf(p);
  if (head) { head.tabIndex = -1; if (a !== head) show(head); }
  return true;
}

// That answer's Undo; once its reader has read it (no Undo), the list.
// An answer with no receipt (a squad's round, a request) goes to the list.
function afterSend(p) {
  if (!intent.id) return p.stop || firstButton(p.sent) || headOf(p);
  var r = receiptOf(p, intent.id);
  if (!r) return null; // every project's view: the answer comes with the next load
  return undoTarget(p, r) || p.stop || firstButton(p.sent) || headOf(p);
}

// The reopened row; "Show all" when it is past the shown rows.
function afterUndo(p) {
  var r = p.rows[intent.id];
  if (!r) return null;
  return r.li.hidden ? (p.more && p.more.isConnected ? p.more : p.stop) : r.b;
}

function shownRow(p, id) {
  var r = id && p.rows[id];
  return r && !r.li.hidden ? r.b : null;
}

function receiptOf(p, id) {
  if (!id || !p.sent) return null;
  return Array.prototype.filter.call(p.sent.querySelectorAll(".needs-sent-row"), function (li) {
    return li.dataset.task === id;
  })[0] || null;
}

function undoOf(p, id) {
  var r = receiptOf(p, id);
  return r ? undoTarget(p, r) : null;
}

function undoTarget(p, receipt) {
  var undo = receipt.querySelector(".needs-undo:not([disabled])");
  return undo && (undo.closest("[hidden]") ? sentToggle(p) : undo);
}

function sentToggle(p) { return p.sent && p.sent.querySelector(".needs-sent-toggle"); }

function firstButton(box) {
  return box ? box.querySelector(".needs-sent-list:not([hidden]) .needs-undo:not([disabled])") ||
    box.querySelector(".needs-sent-toggle") : null;
}

function headOf(p) { return p.head && p.head.isConnected && !p.head.closest("[hidden]") ? p.head : null; }

// Focus without a jump; scrolled to the middle only when it is out of sight
// or under the sticky header (what is at its centre is something else).
function show(n) {
  n.focus({ preventScroll: true });
  var r = n.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + Math.min(r.height / 2, 12);
  var at = y >= 0 && y < window.innerHeight ? document.elementFromPoint(x, y) : null;
  if (!at || !n.contains(at)) n.scrollIntoView({ block: "center" });
}
