// PM local board: where plugins' card chips go (board.cardChip(), the
// registry and the calls are in plugins.js). placeChips(card, items) puts
// one card's chips in place, each item [plugin, text, title, className,
// label, row]: className replaces the default "plugin-chip" class (the
// plugin's CSS styles it), label is added to the card's description (what
// screen readers say after the title), and row puts the chip in the card's
// run row (with the run chips, above the meta row) instead of the meta row.
// Nothing is rebuilt while a card's chips stay the same.
import { el } from "/core.js";

function chipNode(i) {
  var s = el("span", i[3] || "plugin-chip", i[1]);
  s.dataset.plugin = i[0];
  s.dataset.pluginChip = "";
  if (i[2]) s.title = i[2];
  return s;
}

function metaChips(c, items) {
  var box = c.querySelector(".meta > .plugin-chips"), meta = c.querySelector(".meta");
  if (!items.length) { if (box) box.remove(); return; }
  var sig = JSON.stringify(items);
  if (box && box.dataset.sig === sig) return;
  if (!box) {
    if (!meta) return;
    box = el("span", "plugin-chips");
    meta.prepend(box);
  }
  box.dataset.sig = sig;
  box.replaceChildren.apply(box, items.map(chipNode));
}

function rowChips(c, items) {
  var runs = c.querySelector(".runs"), sig = JSON.stringify(items);
  if (!runs && !items.length) return;
  if (runs && (runs.dataset.pluginSig || "[]") === sig) return;
  if (!runs) {
    var meta = c.querySelector(".meta");
    if (!meta) return;
    runs = el("div", "runs");
    runs.dataset.pluginRow = ""; // made for plugin chips only
    meta.before(runs);
  }
  runs.querySelectorAll(":scope > [data-plugin-chip]").forEach(function (n) { n.remove(); });
  items.forEach(function (i) { runs.append(chipNode(i)); });
  runs.dataset.pluginSig = sig;
  if (!items.length && "pluginRow" in runs.dataset) runs.remove();
}

function chipLabel(c, items) {
  var title = c.querySelector(".card-title"), id = title && title.getAttribute("aria-describedby");
  var desc = id ? document.getElementById(id) : null;
  if (!desc) return;
  var text = items.map(function (i) { return i[4]; }).join("");
  var span = desc.querySelector(".plugin-label");
  if (!text) { if (span) span.remove(); return; }
  if (!span) { span = el("span", "plugin-label"); desc.append(span); }
  if (span.textContent !== text) span.textContent = text;
}

export function placeChips(card, items) {
  metaChips(card, items.filter(function (i) { return !i[5]; }));
  rowChips(card, items.filter(function (i) { return i[5]; }));
  chipLabel(card, items);
}
