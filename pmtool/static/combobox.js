// PM local board: a searchable select, the ARIA combobox-with-listbox
// pattern (sprint-picker.js uses it for the three Sprint fields).
//
//   combobox(anchor, opts)        an input after `anchor`; opts:
//     id, labelledBy              the input's id and the id of its name
//     options()                   [{value, label, text, search, status,
//                                   group, groupLabel, pinned, disabled,
//                                   detail}] in list order (detail: a
//                                   secondary line; rows of a group are
//                                   consecutive; groupLabel: the group's
//                                   name for assistive tech, if not group)
//     value()                     the current value; onPick(value)
//     emptyText, countText(n)     "No ... matches" and the live count
//   selectCombobox(select, opts)  the same, kept in step with a <select>
//     that stays in the page, hidden, as the control that holds the value:
//     setting .value, rebuilding its options, .focus() and aria-invalid
//     reach the box, and a pick sets the select and fires input + change,
//     so every reader of the select keeps working. opts.describe(value,
//     text) adds to each option's row; opts.arrange(rows) may reorder them.
//
// Focus or a click opens the list; typing filters it (case-insensitive
// substring of `search`; pinned rows always stay) and highlights the first
// match; Up/Down, Page Up/Down (8 rows), Home/End move (the list scrolls
// to the highlight), Enter picks, Esc closes and restores (a second Esc
// reaches the dialog), Tab or leaving restores. A refresh while open keeps
// the typed text, the highlight and the scroll. The list is a manual
// popover (top layer: never clipped by the header or a dialog), placed
// inside the viewport and the dialog around the box.
import { el, feature } from "/core.js";
import { PAGE_KEYS, ownScroll, scrollToRow } from "/combo-scroll.js";
import { holdSelection } from "/combo-reselect.js";

var EDGE = 8, GAP = 4, MAX_H = 320, MIN_W = 224;
var POPOVER = typeof HTMLElement !== "undefined" && "popover" in HTMLElement.prototype;
var SVG = "http://www.w3.org/2000/svg";

// The rows a query shows: pinned rows always, others when `search` (or the
// label) contains the query. `first`: the first enabled match.
export function matchRows(options, query) {
  var q = String(query || "").trim().toLowerCase(), rows = [], matches = 0, first = null;
  options.forEach(function (op) {
    if (op.pinned) { rows.push(op); return; }
    var hay = String(op.search != null ? op.search : op.label).toLowerCase();
    if (q && hay.indexOf(q) === -1) return;
    rows.push(op);
    matches++;
    if (first === null && !op.disabled) first = op.value;
  });
  return { rows: rows, matches: matches, first: first };
}

// The next enabled row from `from` (a value) by `step` (+1, -1), or the
// first / last enabled one (step "first" / "last"). Clamped, no wrap.
export function moveActive(rows, from, step) {
  var ok = rows.filter(function (r) { return !r.disabled; });
  if (!ok.length) return null;
  if (step === "first") return ok[0].value;
  if (step === "last") return ok[ok.length - 1].value;
  var i = ok.findIndex(function (r) { return r.value === from; });
  if (i < 0) return (step > 0 ? ok[0] : ok[ok.length - 1]).value;
  return ok[Math.max(0, Math.min(ok.length - 1, i + step))].value;
}

function chevron() {
  var svg = document.createElementNS(SVG, "svg"), p = document.createElementNS(SVG, "path");
  var at = { "class": "combo-chev", viewBox: "0 0 16 16", "aria-hidden": "true", focusable: "false" };
  Object.keys(at).forEach(function (k) { svg.setAttribute(k, at[k]); });
  p.setAttribute("d", "M4 6l4 4 4-4");
  svg.append(p);
  return svg;
}

export function combobox(anchor, o) {
  var listId = o.id + "-list";
  var box = el("span", "combo"), sizer = el("span", "combo-sizer");
  sizer.setAttribute("aria-hidden", "true");
  var input = el("input", "combo-input");
  input.type = "text";
  input.id = o.id;
  input.size = 1; // the sizer, not the input, gives the box its width
  input.autocomplete = "off";
  input.spellcheck = false;
  input.setAttribute("autocapitalize", "off");
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-autocomplete", "list");
  input.setAttribute("aria-expanded", "false");
  input.setAttribute("aria-controls", listId);
  if (o.labelledBy) input.setAttribute("aria-labelledby", o.labelledBy);
  box.append(input, sizer, chevron());
  var pop = el("div", "combo-pop"), list = el("div", "combo-list"), empty = el("p", "combo-empty", o.emptyText || "No matches");
  if (POPOVER) pop.setAttribute("popover", "manual"); else pop.hidden = true;
  list.id = listId;
  list.setAttribute("role", "listbox");
  list.tabIndex = -1;
  if (o.labelledBy) list.setAttribute("aria-labelledby", o.labelledBy);
  empty.hidden = true;
  pop.append(list, empty);
  var status = el("span", "sr-only");
  status.setAttribute("role", "status"); // polite
  anchor.after(box);
  (input.closest("label") || box).after(pop, status);

  var open = false, dirty = false, active = null, rows = [], sig = "", sizeSig = "";
  var suppress = false, wasFocused = false, sayTimer = null;

  function opts() { return o.options() || []; }
  function current() {
    var v = o.value();
    return opts().filter(function (r) { return r.value === v; })[0] || null;
  }
  function shown() { return input.isConnected && input.getClientRects().length > 0; }

  function syncText() {
    var all = opts(), c = current(), t = c ? (c.text != null ? c.text : c.label) : "";
    var s = JSON.stringify(all.map(function (r) { return r.text != null ? r.text : r.label; }));
    if (s !== sizeSig) { // the box is as wide as its longest choice, as a select is
      sizeSig = s;
      sizer.textContent = "";
      all.forEach(function (r) { sizer.append(el("span", null, r.text != null ? r.text : r.label)); });
    }
    if (!open) { input.value = t; input.title = t; }
  }

  function say(text) {
    if (sayTimer) clearTimeout(sayTimer);
    status.textContent = "";
    sayTimer = setTimeout(function () { status.textContent = text; }, 150);
  }
  function countText(n) { return o.countText ? o.countText(n) : n + (n === 1 ? " match" : " matches"); }

  function draw() {
    var res = matchRows(opts(), dirty ? input.value : "");
    rows = res.rows;
    if (!rows.some(function (r) { return r.value === active && !r.disabled; })) active = dirty ? res.first : null;
    var s = JSON.stringify(rows.map(function (r) { return [r.value, r.label, r.status, r.group, r.groupLabel || "", !!r.disabled, r.detail || ""]; })) +
            (dirty && !res.matches ? "|none" : "") + "|" + o.value();
    if (s !== sig) {
      sig = s;
      var top = pop.scrollTop, cur = o.value(), group = null, holder = list;
      list.textContent = "";
      rows.forEach(function (r, i) {
        var g = r.pinned ? null : (r.group || null);
        if (g !== group) {
          group = g;
          holder = list;
          if (g) {
            holder = el("div", "combo-group");
            holder.setAttribute("role", "group");
            // Named from the text, not the heading (CSS upper-cases it).
            holder.setAttribute("aria-label", r.groupLabel || g);
            var h = el("div", "menu-head combo-head", g);
            h.setAttribute("aria-hidden", "true");
            holder.append(h);
            list.append(holder);
          }
        }
        var row = el("div", "combo-opt");
        row.id = o.id + "-o" + i;
        row.dataset.i = String(i);
        row.setAttribute("role", "option");
        if (r.disabled) row.setAttribute("aria-disabled", "true");
        if (r.value === cur) row.classList.add("is-current");
        if (r.detail) {
          var two = el("span", "combo-text");
          two.append(el("span", "combo-label", r.label), el("span", "combo-detail", r.detail));
          row.append(two);
        } else row.append(el("span", "combo-label", r.label));
        if (r.status) row.append(" ", el("span", "combo-status", r.status));
        holder.append(row);
      });
      pop.scrollTop = top;
      empty.hidden = !(dirty && !res.matches);
    }
    var at = -1;
    rows.forEach(function (r, i) { if (r.value === active) at = i; });
    list.querySelectorAll('[role="option"]').forEach(function (n) {
      n.setAttribute("aria-selected", Number(n.dataset.i) === at ? "true" : "false");
    });
    if (at >= 0) input.setAttribute("aria-activedescendant", o.id + "-o" + at);
    else input.removeAttribute("aria-activedescendant");
    return res;
  }

  function scrollToActive() { scrollToRow(list.querySelector('[aria-selected="true"]')); }

  // Inside the viewport (the visible part, above a phone's keyboard) and
  // the open dialog around the box; below it unless above has more room.
  function place() {
    var r = input.getBoundingClientRect(), vv = window.visualViewport;
    var b = { left: 0, top: vv ? vv.offsetTop : 0, right: document.documentElement.clientWidth,
              bottom: vv ? vv.offsetTop + vv.height : window.innerHeight };
    var d = input.closest("dialog[open]");
    if (d) {
      var dr = d.getBoundingClientRect();
      b = { left: Math.max(b.left, dr.left), top: Math.max(b.top, dr.top),
            right: Math.min(b.right, dr.right), bottom: Math.min(b.bottom, dr.bottom) };
    }
    b = { left: b.left + EDGE, top: b.top + EDGE, right: b.right - EDGE, bottom: b.bottom - EDGE };
    var w = Math.max(0, Math.min(Math.max(r.width, MIN_W), b.right - b.left));
    var left = Math.max(b.left, Math.min(r.left, b.right - w));
    pop.style.left = left + "px";
    pop.style.width = w + "px";
    var top = pop.scrollTop; // measuring with no max-height resets it
    pop.style.maxHeight = "none";
    var need = pop.offsetHeight, below = b.bottom - r.bottom - GAP, above = r.top - GAP - b.top;
    var down = below >= Math.min(need, MAX_H) || below >= above;
    var h = Math.max(0, Math.min(MAX_H, need, down ? below : above));
    pop.style.maxHeight = h + "px";
    pop.scrollTop = top;
    pop.style.top = (down ? r.bottom + GAP : r.top - GAP - pop.offsetHeight) + "px";
  }
  function onMove(e) { if (open && !ownScroll(e, pop)) place(); } // not the list's own scroll

  function show() {
    if (open || !shown()) return;
    open = true;
    input.setAttribute("aria-expanded", "true");
    box.style.width = box.offsetWidth + "px"; // typing doesn't resize the header
    if (POPOVER) { try { pop.showPopover(); } catch (e) { /* not connected */ } } else pop.hidden = false;
    var c = current();
    active = c && !c.disabled ? c.value : null;
    var res = draw();
    place();
    scrollToActive();
    say(countText(res.matches));
    window.addEventListener("resize", onMove);
    window.addEventListener("scroll", onMove, true);
    if (window.visualViewport) window.visualViewport.addEventListener("resize", onMove);
  }

  // Close; the box shows the current value again (typed text goes).
  function close() {
    if (!open) { dirty = false; syncText(); return; }
    open = false;
    dirty = false;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    box.style.width = "";
    if (POPOVER) { try { pop.hidePopover(); } catch (e) { /* already hidden */ } } else pop.hidden = true;
    window.removeEventListener("resize", onMove);
    window.removeEventListener("scroll", onMove, true);
    if (window.visualViewport) window.visualViewport.removeEventListener("resize", onMove);
    sig = "";
    list.textContent = "";
    syncText();
    reselect();
  }
  // Typing after a close or a pick replaces the shown choice.
  function reselect() { if (document.activeElement === input) input.select(); }

  function pick(v) {
    var r = rows.filter(function (x) { return x.value === v; })[0];
    if (!r || r.disabled) return;
    close();
    if (v !== o.value()) o.onPick(v);
    syncText();
    reselect();
  }

  input.addEventListener("focus", function () {
    if (suppress) { suppress = false; return; }
    show();
    input.select();
  });
  input.addEventListener("mousedown", function (e) {
    wasFocused = document.activeElement === input;
    // A click on the focused, closed box (after Escape or a pick) reopens it
    // with the text selected: no caret placed, which Chrome would do after
    // the click when the press lands inside the selection.
    if (wasFocused && !open && e.button === 0) e.preventDefault();
  });
  input.addEventListener("click", function () {
    if (!wasFocused) { input.select(); return; } // the focus just opened it
    if (!open) { show(); input.select(); holdSelection(input, function () { return open && !dirty; }); }
    else if (!dirty) close();
  });
  input.addEventListener("input", function () {
    dirty = true;
    if (!open) show();
    var res = matchRows(opts(), input.value);
    active = res.first;
    draw();
    place();
    scrollToActive();
    say(res.matches ? countText(res.matches) : (o.emptyText || "No matches"));
  });
  input.addEventListener("keydown", function (e) {
    var k = e.key;
    if (e.isComposing || e.ctrlKey || e.metaKey) return;
    if (k === "ArrowDown" || k === "ArrowUp") {
      e.preventDefault();
      if (!open) { show(); if (e.altKey) return; }
      if (e.altKey && k === "ArrowUp") { if (active !== null) pick(active); return; }
      active = moveActive(rows, active, k === "ArrowDown" ? 1 : -1);
      draw();
      scrollToActive();
    } else if (PAGE_KEYS[k] && open) {
      e.preventDefault();
      active = moveActive(rows, active, PAGE_KEYS[k]);
      draw();
      scrollToActive();
    } else if (k === "Enter") {
      e.preventDefault(); // never submits the form around it
      if (!open) show(); else if (active !== null) pick(active);
    } else if (k === "Escape") {
      if (!open && !dirty) return; // the second Esc: the dialog's
      e.preventDefault();
      e.stopPropagation();
      close();
    } else if (k === "Tab") {
      close();
    }
  });
  function leave(e) {
    var to = e.relatedTarget;
    if (to && (to === input || pop.contains(to))) return;
    close();
  }
  input.addEventListener("blur", leave);
  pop.addEventListener("focusout", leave);
  // Keep focus in the box while a row is clicked or tapped.
  pop.addEventListener("mousedown", function (e) { e.preventDefault(); });
  pop.addEventListener("click", function (e) {
    var row = e.target.closest ? e.target.closest('[role="option"]') : null;
    if (!row) return;
    var r = rows[Number(row.dataset.i)];
    if (r) pick(r.value);
    if (document.activeElement !== input) { suppress = true; input.focus(); suppress = false; }
  });
  pop.addEventListener("mousemove", function (e) {
    var row = e.target.closest ? e.target.closest('[role="option"]') : null;
    var r = row && rows[Number(row.dataset.i)];
    if (r && !r.disabled && r.value !== active) { active = r.value; draw(); }
  });

  syncText();
  return {
    input: input, list: list, pop: pop,
    isOpen: function () { return open; },
    // Options or value changed: refresh in place (an open list keeps its
    // typed text, highlight and scroll); a box no longer shown closes.
    refresh: function () {
      if (open && !shown()) { close(); return; }
      if (open) { draw(); place(); } else syncText();
    },
    sync: function () { if (!open) syncText(); else draw(); },
    close: close,
    // Focus without opening the list (e.g. to point at a field's error).
    focus: function () {
      if (document.activeElement === input) return;
      suppress = true;
      input.focus();
      suppress = false;
    }
  };
}

export function selectCombobox(sel, o) {
  var proto = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
  function get() { return proto.get.call(sel); }
  var cb = combobox(sel, {
    id: o.id, labelledBy: o.labelledBy, emptyText: o.emptyText, countText: o.countText,
    options: function () {
      var rows = Array.prototype.map.call(sel.options, function (op) {
        var r = { value: op.value, label: op.textContent, text: op.textContent, disabled: op.disabled };
        return o.describe ? Object.assign(r, o.describe(op.value, op.textContent)) : r;
      });
      return o.arrange ? o.arrange(rows) : rows;
    },
    value: get,
    onPick: function (v) {
      proto.set.call(sel, v);
      sel.dispatchEvent(new Event("input", { bubbles: true }));
      sel.dispatchEvent(new Event("change", { bubbles: true }));
    }
  });
  sel.classList.add("combo-native");
  sel.tabIndex = -1;
  Object.defineProperty(sel, "value", {
    configurable: true, get: get,
    set: function (v) { proto.set.call(sel, v); cb.sync(); }
  });
  sel.focus = function () { cb.focus(); };
  function mirror() {
    ["aria-invalid", "aria-describedby"].forEach(function (a) {
      if (sel.hasAttribute(a)) cb.input.setAttribute(a, sel.getAttribute(a));
      else cb.input.removeAttribute(a);
    });
    cb.input.disabled = sel.disabled;
  }
  mirror();
  if (window.MutationObserver) {
    new MutationObserver(function () { cb.refresh(); }).observe(sel, { childList: true, subtree: true, characterData: true });
    new MutationObserver(mirror).observe(sel, { attributes: true, attributeFilter: ["aria-invalid", "aria-describedby", "disabled"] });
  }
  return cb;
}

feature({ name: "combobox", order: 450 });
