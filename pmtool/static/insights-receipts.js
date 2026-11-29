// PM local board: an insight's prose and its receipts (the Insights page,
// docs/design/insights-2.md, sections 3.3 and 5.1). The analyst marks every
// figure in its prose {{text|receipt}} (docs/insights-store.md, 3.2); here
// each one becomes a link, the page's one bold element: activating it, by
// mouse or keyboard, opens the insight's evidence, highlights the receipt
// that holds the figure and moves focus to it. A receipt names where its
// figure comes from: a finding on this page (followed to the finding), a
// knowledge base entry (its page), a file and line, a pm stats field.
//   prose(p, text, ctx)      fill a paragraph, cited spans as links
//   receiptList(ins, ctx)    the <ol> of receipts
//   showReceipt(art, rid)    open, highlight and focus one receipt
//   openEvidence(art, open)  show or hide an insight's receipts
//   sources(ins)             "Rests on sprint figures, 4 QA reports ..."
// Small helpers the other insights modules share: day(), dayTime(), plural(),
// andList(), lowerFirst().
import { ALL, el, feature, findTask, state, ui } from "/core.js";
import { announce } from "/keys.js";
import { entryUrl, openUrl } from "/kb-events.js";

var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
var CITE = /\{\{([^{}|]+)\|([^{}|]+)\}\}/g;

function pad(n) { return (n < 10 ? "0" : "") + n; }
// "29 Nov" in the viewer's time zone; "29 Nov 2025" in another year.
export function day(iso) {
  var d = new Date(iso);
  if (isNaN(d)) return "";
  return d.getDate() + " " + MONTHS[d.getMonth()] + (d.getFullYear() !== new Date().getFullYear() ? " " + d.getFullYear() : "");
}
// "29 Nov at 02:15".
export function dayTime(iso) {
  var d = new Date(iso);
  return isNaN(d) ? "" : day(iso) + " at " + pad(d.getHours()) + ":" + pad(d.getMinutes());
}
export function plural(n, one, many) { return n + " " + (n === 1 ? one : (many || one + "s")); }
export function andList(xs) { return xs.length < 2 ? xs.join("") : xs.slice(0, -1).join(", ") + " and " + xs[xs.length - 1]; }
export function lowerFirst(t) { return t ? t.charAt(0).toLowerCase() + t.slice(1) : t; }
export function receiptDomId(ins, rid) { return "rcpt-" + ins.id + "-" + String(rid).replace(/[^A-Za-z0-9_-]/g, "_"); }

// The receipts' kinds in the source line, in the store's order (provenance).
var WORDS = { stat: ["sprint figures", "sprint figures"], qa: ["QA report", "QA reports"],
              kb: ["knowledge base entry", "knowledge base entries"], code: ["place in the code", "places in the code"],
              doc: ["doc", "docs"], finding: ["finding below", "findings below"], task: ["task", "tasks"] };
export function sources(ins) {
  var parts = (ins.provenance || []).map(function (p) {
    var w = WORDS[p.type] || [lowerFirst(p.kind), lowerFirst(p.kind)];
    return p.type === "stat" ? w[0] : plural(p.n, w[0], w[1]);
  });
  var text = parts.length ? "Rests on " + andList(parts) + "." : "";
  var seen = (ins.history || []).filter(function (h) { return h.at; }).slice(0, 3).map(function (h) { return day(h.at); });
  seen = seen.filter(function (d, i) { return seen.indexOf(d) === i; });
  if (seen.length) text += (text ? " " : "") + "Also on " + andList(seen.slice().reverse()) + ".";
  return text;
}

// Prose with cited figures: {{text|receipt}} becomes a link to the receipt.
// A cited id the insight has no receipt for stays plain text (the store
// refuses that; a page never shows a link to nothing).
export function prose(p, text, ins, art) {
  var ids = {}, last = 0, m;
  (ins.receipts || []).forEach(function (r) { ids[r.id] = true; });
  text = String(text || "");
  CITE.lastIndex = 0;
  while ((m = CITE.exec(text))) {
    p.append(text.slice(last, m.index));
    if (ids[m[2]]) {
      var a = el("a", "ins-cite", m[1]);
      a.href = "#" + receiptDomId(ins, m[2]);
      a.dataset.rcpt = m[2];
      a.addEventListener("click", function (e) {
        e.preventDefault();
        showReceipt(art || this.closest(".ins"), this.dataset.rcpt, this);
      });
      p.append(a);
    } else p.append(m[1]);
    last = CITE.lastIndex;
  }
  p.append(text.slice(last));
  return p;
}

// Whether an insight's receipts show (kept per insight id across polls).
export var openEv = new Set();

export function openEvidence(art, open) {
  var box = art && art.querySelector(".ins-ev"), b = art && art.querySelector(".ins-ev-toggle");
  if (!box) return;
  box.hidden = !open;
  if (b) b.setAttribute("aria-expanded", String(open));
  var id = Number(art.dataset.id);
  if (open) openEv.add(id); else openEv.delete(id);
}

// The cited figure last followed, so a rebuilt card shows it again.
export var hit = { insight: null, rcpt: null };

export function showReceipt(art, rid, cite) {
  if (!art) return;
  var page = art.closest(".ins-page") || document;
  var target = art.querySelector('.rcpt[data-rcpt="' + rid.replace(/"/g, "") + '"]');
  if (!target) return;
  openEvidence(art, true);
  page.querySelectorAll(".rcpt[data-hit]").forEach(function (r) { r.removeAttribute("data-hit"); });
  page.querySelectorAll("a.ins-cite[aria-current]").forEach(function (c) { c.removeAttribute("aria-current"); });
  target.dataset.hit = "true";
  if (cite) cite.setAttribute("aria-current", "true");
  hit.insight = Number(art.dataset.id);
  hit.rcpt = rid;
  target.focus({ preventScroll: true });
  var still = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  target.scrollIntoView({ block: "nearest", behavior: still ? "auto" : "smooth" });
}

// ------------------------------------------------------------ a receipt

function where(r) {
  var p = el("p", "rcpt-where");
  if (!r.where && !r.finding && !r.entry && !r.path) return null;
  var text = r.where || r.finding || r.entry || (r.path + (r.line ? ":" + r.line : ""));
  if (r.type === "finding" && r.finding) {
    var a = el("a", null, text);
    a.href = "#finding-" + findingDomId(r.finding);
    a.addEventListener("click", function (e) {
      e.preventDefault();
      if (ui.showFinding) ui.showFinding(r.finding, a);
    });
    p.append(a);
  } else if (r.type === "kb") {
    var slug = r.entry || String(text).split(/[,\s]/)[0];
    var k = el("a", null, text);
    k.href = entryUrl(state.project === ALL ? null : state.project, slug);
    k.addEventListener("click", function (e) {
      if (e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
      e.preventDefault();
      openUrl(k.getAttribute("href"));
    });
    p.append(k);
  } else if (r.type === "task" && r.task) {
    var t = el("a", null, text);
    t.href = "#";
    t.addEventListener("click", function (e) {
      e.preventDefault();
      openTask(r.task, t);
    });
    p.append(t);
  } else if (r.type === "qa" || r.type === "doc" || r.type === "code") {
    p.append(el("code", null, text));
  } else p.append(text);
  return p;
}

export function findingDomId(id) { return String(id).replace(/[^a-z0-9]+/gi, "-"); }

// A task named in the evidence: its sheet over this page (as Activity does).
export function openTask(slug, from) {
  var id = state.project + "--" + slug;
  if (findTask(id) && ui.openDetail) ui.openDetail(id, from);
  else announce("The task " + slug + " isn't on the board: it may be archived or deleted.");
}

function receipt(ins, r) {
  var li = el("li", "rcpt");
  li.id = receiptDomId(ins, r.id);
  li.dataset.rcpt = r.id;
  li.tabIndex = -1;
  var body = el("div", "rcpt-body");
  body.append(el("p", "rcpt-title", r.title));
  var w = where(r);
  if (w) body.append(w);
  if (r.quote) body.append(el("blockquote", "rcpt-quote", r.quote));
  li.append(el("span", "rcpt-kind", r.kind || ""), body);
  return li;
}

export function receiptList(ins) {
  var ol = el("ol");
  ol.setAttribute("aria-label", "Evidence");
  (ins.receipts || []).forEach(function (r) { ol.append(receipt(ins, r)); });
  return ol;
}

feature({ name: "insights-receipts", order: 541 });
