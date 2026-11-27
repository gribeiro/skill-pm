// PM local board: peek at a card (the idea of Linear's peek). Hold Space on
// a focused card, or on a needs-you row, for HOLD_MS and a compact read-only
// preview shows beside it; releasing Space or Esc closes it, the arrow keys
// (which move focus as usual) move it to the next card, Enter opens the
// sheet. With the mouse resting on a card (HOVER_MS) and nothing focused,
// holding Space peeks at that card.
//   - a quick Space tap keeps today's behaviour: it opens the card (the title
//     is a <button>; the keydown's default is prevented, so the tap clicks it
//     on release) or, over a card with nothing focused, scrolls the page;
//   - every other key on a card works while the peek shows (X, S, P, A, T,
//     U, F, Shift+arrows, Alt+arrows, G sequences); one that moves focus off
//     the cards (a menu, a dialog, a field) closes it;
//   - it never takes focus or pointer events: it is aria-hidden, and its
//     content is said once per press through announce() (keys.js), after the
//     run and comment arrive (ANNOUNCE_MS at most); arrows and polls don't
//     repeat it;
//   - it isn't offered on touch or coarse pointers, nor at phone widths;
//   - pinned (pinPeek(), from peek-pin.js: I on a card, or the card menu's
//     "Peek"), it stays without a held key: the arrows move it and each new
//     card is said again (PIN_SAY_MS after the arrows stop); Esc, I again,
//     a click or focus leaving the cards closes it; holding Space works as
//     usual over it. While pinned it is a manual popover, which stale.js
//     counts as "the user is reading": the auto-reload waits (its Reload
//     note shows instead);
//   - a running run's elapsed time is a [data-since] label, moved by
//     runs.js's tickRuns() like the cards' chips;
//   - one node, reused: a poll redraws it only when what it shows changed
//     (peekSig), and re-places it beside the card's new node;
//   - the task payload has everything but the latest run and the last
//     comment; /api/comments/<project>/<slug> has both (runs with their
//     verdicts), fetched FETCH_MS after the peek settles on a card, only when
//     the task has runs or comments, cached by the task's signature and
//     aborted when the peek moves on or closes.
// The builder is peek-content.js (no DOM, tested in Node); peek-view.js
// draws it.
import { $, LANE_LABEL, boardEl, cssEscape, el, enc, feature, findTask, state } from "/core.js";
import { openDetail } from "/detail.js";
import { announce, typing } from "/keys.js";
import { peekModel, peekSig, peekSummary } from "/peek-content.js";
import { buildPeek } from "/peek-view.js";
import { runKey } from "/runs.js";

export var HOLD_MS = 200, HOVER_MS = 300, FETCH_MS = 150, ANNOUNCE_MS = 600, PIN_SAY_MS = 400;
var GAP = 8, PAD = 8, CACHE_MAX = 100;
var CAN = "(hover: hover) and (pointer: fine)", PHONE = "(max-width: 640px)";
var ARROWS = { ArrowUp: 1, ArrowDown: 1, ArrowLeft: 1, ArrowRight: 1 };
var strip = $("needs-strip");
var pop = null;      // the popover node, made on first use
var shown = null;    // {id, src: "card"|"row", sig} while it shows
var held = null;     // the Space press: {id, src, kind: "focus"|"hover", btn, timer, fired, moved, dead}
var pinned = false;  // shown without a held key (pinPeek)
var hover = { id: null, src: null, at: 0 };
var cache = {};      // "project/slug" -> {sig, data: {runs, comments} | {error}}
var inflight = null; // {key, sig, ctrl}
var fetchTimer = null, sayTimer = null, said = true, sayAt = 0, tail = "", frame = 0;

export function peekOn() {
  return !!window.matchMedia && window.matchMedia(CAN).matches && !window.matchMedia(PHONE).matches;
}

export function peekShown() { return shown ? shown.id : null; }
export function peekPinned() { return pinned && !!shown; }

// "card" for a board card's title, "row" for a needs-you row, else null.
export function srcOf(n) {
  if (!n || !n.classList) return null;
  if (n.classList.contains("card-title") && boardEl.contains(n)) return "card";
  if (n.classList.contains("needs-row") && strip && strip.contains(n)) return "row";
  return null;
}

function q(root, sel, id) { return root ? root.querySelector(sel + '[data-id="' + cssEscape(id) + '"]') : null; }
function anchorOf(id, src) { return src === "row" ? q(strip, ".needs-row", id) : q(boardEl, ".card", id); }
function buttonOf(id, src) { return src === "row" ? q(strip, ".needs-row", id) : q(boardEl, ".card-title", id); }
function visible(n) { return !!n && n.getClientRects().length > 0; }

// ------------------------------------------------------------ data

function cacheKey(t) { return t.project + "/" + t.slug; }

// What the fetch depends on; null when the task has no runs or comments
// (runKey() is null until runs.js has the stats: then it may have some).
function needSig(t) {
  var rk = runKey(t);
  if (!(t.comment_count > 0) && rk && !rk[1]) return null;
  return JSON.stringify([t.updated, t.comment_count || 0, rk]);
}

// The fetched part for the model: undefined (nothing to fetch), null
// (loading, nothing cached) or the data (possibly a previous signature's,
// kept on screen while the new one loads so a poll doesn't blank it).
function extraOf(t) {
  if (needSig(t) === null) return undefined;
  var c = cache[cacheKey(t)];
  return c ? c.data : null;
}

function fresh(t) {
  var s = needSig(t), c = cache[cacheKey(t)];
  return s === null || (!!c && c.sig === s);
}

function scheduleFetch() {
  clearTimeout(fetchTimer);
  fetchTimer = setTimeout(load, FETCH_MS);
}

function stopFetch() {
  clearTimeout(fetchTimer);
  if (inflight) inflight.ctrl.abort();
  inflight = null;
}

function load() {
  var t = shown && findTask(shown.id);
  if (!t || fresh(t)) { stopFetch(); return; }
  var key = cacheKey(t), sig = needSig(t);
  if (inflight && inflight.key === key && inflight.sig === sig) return;
  stopFetch();
  var ctrl = new AbortController(), mine = { key: key, sig: sig, ctrl: ctrl };
  inflight = mine;
  fetch("/api/comments/" + enc(t.project) + "/" + enc(t.slug),
        { cache: "no-store", headers: { "Accept": "application/json" }, signal: ctrl.signal })
    .then(function (r) { return r.ok ? r.json() : { error: r.status }; })
    .then(function (d) {
      return d && !d.error ? { runs: d.runs || [], comments: d.comments || [] } : { error: true };
    }, function (err) {
      return err && err.name === "AbortError" ? null : { error: true };
    })
    .then(function (data) {
      if (inflight !== mine || !data) return;
      inflight = null;
      if (Object.keys(cache).length >= CACHE_MAX) cache = {};
      cache[key] = { sig: sig, data: data };
      draw();
      if (!said && Date.now() >= sayAt) say();
    });
}

// ------------------------------------------------------------ drawing

function node() {
  if (pop) return pop;
  pop = el("div", "peek");
  pop.id = "card-peek";
  pop.hidden = true;
  pop.setAttribute("aria-hidden", "true"); // announce() says it instead
  document.body.append(pop);
  return pop;
}

function modelOf(t) {
  return peekModel(t, { tasks: state.tasks, statusLabel: LANE_LABEL, extra: extraOf(t), now: Date.now(), pinned: pinned });
}

function draw() {
  var t = shown && findTask(shown.id);
  var a = shown && anchorOf(shown.id, shown.src);
  if (!t || !visible(a)) { close(); return; }
  var m = modelOf(t), sig = peekSig(m);
  if (sig !== shown.sig) {
    shown.sig = sig;
    node().replaceChildren.apply(pop, buildPeek(m, t));
  }
  place(a);
}

function clamp(v, lo, hi) { return Math.max(lo, Math.min(v, hi)); }

// Beside the card (right, else left) or, for a wide row, below or above it;
// never over it. Under a list-layout row it sits at the row's right end, so
// the titles stay readable while the arrows move it; under a needs-you row,
// at its start, next to the title. Too tall for the room: max-height (the
// detail shrinks).
function place(a) {
  if (!shown) return;
  a = a || anchorOf(shown.id, shown.src);
  if (!visible(a)) { close(); return; }
  var r = a.getBoundingClientRect(), vw = document.documentElement.clientWidth, vh = window.innerHeight;
  pop.style.maxHeight = "";
  var w = pop.offsetWidth, h = pop.offsetHeight, side = null, left, top, room = vh - 2 * PAD;
  if (r.right + GAP + w <= vw - PAD) { side = "right"; left = r.right + GAP; }
  else if (r.left - GAP - w >= PAD) { side = "left"; left = r.left - GAP - w; }
  if (side) top = clamp(r.top, PAD, vh - PAD - Math.min(h, room));
  else {
    left = clamp(shown.src === "card" ? r.right - w : r.left, PAD, vw - PAD - w);
    var below = vh - PAD - r.bottom - GAP, above = r.top - GAP - PAD;
    if (h <= below || below >= above) { side = "below"; room = below; top = r.bottom + GAP; }
    else { side = "above"; room = above; top = r.top - GAP - Math.min(h, room); }
  }
  if (h > room) pop.style.maxHeight = Math.max(0, room) + "px";
  pop.style.left = Math.round(left) + "px";
  pop.style.top = Math.round(top) + "px";
  pop.dataset.side = side;
}

function placeSoon() {
  if (!shown || frame) return;
  frame = requestAnimationFrame(function () { frame = 0; place(); });
}

// ------------------------------------------------------------ show / close

function say() {
  clearTimeout(sayTimer);
  var t = shown && findTask(shown.id);
  if (said || !t) return;
  said = true;
  announce(peekSummary(modelOf(t)) + tail);
  tail = "";
}

function saySoon(ms) {
  said = false;
  clearTimeout(sayTimer);
  sayAt = Date.now() + ms;
  sayTimer = setTimeout(say, ms);
}

// The top layer while pinned: a manual popover (see the top of the file).
function setPinned(on) {
  pinned = on;
  if (!pop) return;
  if (on && pop.showPopover && !pop.hasAttribute("popover")) {
    pop.setAttribute("popover", "manual");
    try { pop.showPopover(); } catch (e) { /* not supported: stays a plain fixed box */ }
  } else if (!on && pop.hasAttribute("popover")) {
    try { pop.hidePopover(); } catch (e) { /* already hidden */ }
    pop.removeAttribute("popover");
  }
}

function show(id, src) {
  var t = findTask(id);
  if (!t) return;
  var first = !shown, moved = !!shown && (shown.id !== id || shown.src !== src);
  if (first || moved) shown = { id: id, src: src, sig: shown ? shown.sig : null };
  node().hidden = false;
  draw();
  if (!shown) return;
  if (!fresh(t)) scheduleFetch(); else stopFetch();
  if (first) saySoon(fresh(t) ? 0 : ANNOUNCE_MS);
  else if (moved && pinned) saySoon(fresh(t) ? PIN_SAY_MS : Math.max(PIN_SAY_MS, ANNOUNCE_MS));
}

export function closePeek() { kill(); }

// Pin the peek on task `id` (src "card" or "row"); false when it can't show.
export function pinPeek(id, src) {
  if (!peekOn() || !findTask(id) || !visible(anchorOf(id, src))) return false;
  var was = !!shown;
  pinned = true;
  show(id, src);
  if (!shown) { pinned = false; return false; }
  setPinned(true);
  if (!was) tail = " Pinned: the arrow keys move it, I or Escape closes it.";
  return true;
}

// Close a pinned peek (`say`: tell screen readers it closed).
export function unpinPeek(say) {
  var was = peekPinned();
  kill();
  if (was && say) announce("Peek closed");
}

function close() {
  stopFetch();
  clearTimeout(sayTimer);
  said = true;
  tail = "";
  setPinned(false);
  if (!shown) return;
  shown = null;
  pop.hidden = true;
  pop.replaceChildren();
}

function kill() {
  close();
  if (held) { clearTimeout(held.timer); held.dead = true; }
}

// ------------------------------------------------------------ keys

function onSpaceDown(e) {
  if (e.ctrlKey || e.metaKey || e.altKey || e.isComposing) return;
  if (held) { e.preventDefault(); return; } // key repeat while held
  if (e.repeat || !peekOn()) return;
  if (typing(e.target) || typing(document.activeElement) || document.querySelector("dialog[open]")) return;
  var a = document.activeElement, src = srcOf(a), kind = "focus", id;
  if (src) id = a.dataset.id;
  else if ((!a || a === document.body || a === document.documentElement) && hover.id &&
           Date.now() - hover.at >= HOVER_MS && visible(anchorOf(hover.id, hover.src))) {
    kind = "hover"; id = hover.id; src = hover.src;
  } else return;
  if (!findTask(id)) return;
  e.preventDefault(); // no button activation, no page scroll: keyup decides
  held = { id: id, src: src, kind: kind, btn: kind === "focus" ? a : null, moved: false, dead: false };
  held.timer = setTimeout(function () { if (held && !held.dead) { held.fired = true; show(held.id, held.src); } }, HOLD_MS);
}

function onKeyDown(e) {
  var k = e.key;
  if (k === " " || k === "Spacebar") { onSpaceDown(e); return; }
  if (!shown && !held) return;
  if (k === "Escape") {
    e.preventDefault();
    e.stopImmediatePropagation(); // Esc closes the peek only, not the selection too
    unpinPeek(true);
  } else if (k === "Enter" && !e.ctrlKey && !e.metaKey && !e.altKey) {
    var id = shown && shown.id, hov = held && held.kind === "hover";
    kill();
    if (hov && id) { e.preventDefault(); openDetail(id); } // a focused card's Enter opens it itself
  } else if (ARROWS[k] && held && held.kind === "hover" && shown && !held.dead) {
    // Peeking under the mouse: the arrows start from that card, as if it
    // had focus (keys.js and display-move.js move focus from there).
    var b = buttonOf(shown.id, shown.src);
    if (!b) return;
    e.preventDefault();
    held.kind = "focus";
    held.btn = b;
    b.focus({ preventScroll: true });
    b.dispatchEvent(new KeyboardEvent("keydown", { key: k, code: e.code, shiftKey: e.shiftKey, bubbles: true, cancelable: true }));
  }
}

function onKeyUp(e) {
  if ((e.key !== " " && e.key !== "Spacebar") || !held) return;
  e.preventDefault();
  var h = held;
  held = null;
  clearTimeout(h.timer);
  if (h.dead) return;
  if (h.fired || h.moved) { if (!pinned) close(); return; } // a pinned peek stays
  // A tap: what Space did before.
  if (h.kind === "focus") {
    var b = h.btn && h.btn.isConnected ? h.btn : buttonOf(h.id, h.src);
    if (b) b.click();
  } else window.scrollBy(0, (e.shiftKey ? -0.8 : 0.8) * window.innerHeight);
}

// Focus moving to another card (arrows, a re-render's restore) moves the
// peek; focus going anywhere else closes it.
function onFocusIn(e) {
  if (!shown && !held) return;
  var n = e.target, src = srcOf(n);
  if (!src) { kill(); return; }
  var id = n.dataset.id;
  if (held) {
    if (held.id !== id || held.src !== src) held.moved = true;
    held.id = id; held.src = src; held.kind = "focus"; held.btn = n;
  }
  if (shown || (held && held.moved && !held.dead)) show(id, src);
}

function onOver(e) {
  if (e.pointerType !== "mouse") return;
  var c = e.target.closest ? e.target.closest(".card, .needs-row") : null;
  var id = c ? c.dataset.id : null;
  if (id === hover.id) return;
  var src = c ? (c.classList.contains("needs-row") ? "row" : "card") : null;
  hover = { id: id, src: src, at: Date.now() };
  if (id && shown && held && held.kind === "hover" && !held.dead) {
    held.id = id; held.src = src; held.moved = true;
    show(id, src);
  }
}

function onLeave() { hover = { id: null, src: null, at: 0 }; }

// ------------------------------------------------------------ wiring

export function renderPeek() { if (shown) draw(); }

export function bindPeek() {
  // Capture, so Esc closes the peek before other features see it (go-keys.js,
  // whose listener is older, still goes first).
  window.addEventListener("keydown", onKeyDown, true);
  window.addEventListener("keyup", onKeyUp, true);
  document.addEventListener("focusin", onFocusIn);
  [boardEl, strip].forEach(function (n) {
    if (!n) return;
    n.addEventListener("pointerover", onOver);
    n.addEventListener("pointerleave", onLeave);
  });
  document.addEventListener("pointerdown", function () { if (shown || held) kill(); }, true);
  window.addEventListener("blur", function () { // a pinned peek stays; a held press is over
    if (held) { clearTimeout(held.timer); held = null; }
    if (!pinned) close();
  });
  document.addEventListener("visibilitychange", function () { if (document.hidden) { kill(); held = null; } });
  window.addEventListener("scroll", placeSoon, true); // lanes scroll on their own
  window.addEventListener("resize", function () { if (!peekOn()) kill(); else placeSoon(); });
}

feature({ name: "peek", order: 520, bind: bindPeek, render: renderPeek });
