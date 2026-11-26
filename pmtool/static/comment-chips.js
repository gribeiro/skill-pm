// PM local board: a small comment-count chip on each card that has comments
// (the task's `comment_count`, which /api/tasks adds with one query per
// project). Added after every board render to the card board.js built (or
// kept), so board.js needs no edit; the count is also read out as part of
// the card title's description.
import { boardEl, el, feature, findTask } from "/core.js";

var SVG = "http://www.w3.org/2000/svg";

function icon() {
  var s = document.createElementNS(SVG, "svg");
  s.setAttribute("viewBox", "0 0 16 16");
  s.setAttribute("width", "12");
  s.setAttribute("height", "12");
  s.setAttribute("aria-hidden", "true");
  s.setAttribute("focusable", "false");
  var p = document.createElementNS(SVG, "path");
  p.setAttribute("d", "M2.5 3h11v7.5h-6L4.5 13v-2.5h-2z");
  p.setAttribute("fill", "none");
  p.setAttribute("stroke", "currentColor");
  p.setAttribute("stroke-width", "1.4");
  p.setAttribute("stroke-linejoin", "round");
  s.append(p);
  return s;
}

function words(n) { return n + (n === 1 ? " comment" : " comments"); }

function decorate(card) {
  var t = findTask(card.dataset.id);
  var n = (t && t.comment_count) || 0;
  var chip = card.querySelector(".comment-chip");
  var title = card.querySelector(".card-title");
  var desc = title && document.getElementById(title.getAttribute("aria-describedby"));
  var said = desc && desc.querySelector(".comment-desc");
  if (!n) {
    if (chip) chip.remove();
    if (said) said.remove();
    return;
  }
  if (!chip || chip.dataset.n !== String(n)) {
    var meta = card.querySelector(".meta");
    if (!meta) return;
    var next = el("span", "comment-chip");
    next.dataset.n = String(n);
    next.title = words(n);
    next.setAttribute("aria-hidden", "true"); // the description says it
    next.append(icon(), document.createTextNode(String(n)));
    if (chip) chip.replaceWith(next);
    else meta.insertBefore(next, meta.querySelector(".drag-handle, .move"));
  }
  if (desc) {
    if (!said) { said = el("span", "comment-desc"); desc.append(said); }
    if (said.textContent !== ", " + words(n)) said.textContent = ", " + words(n);
  }
}

export function renderCommentChips() {
  boardEl.querySelectorAll(".card[data-id]").forEach(decorate);
}

feature({ name: "comment-chips", order: 261, render: renderCommentChips });
