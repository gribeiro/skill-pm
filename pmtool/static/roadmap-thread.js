// PM local board: one message of the Roadmap's dialogue with the product
// owner (roadmap-dialogue.js): who and when on a meta line, then the body.
// The owner writes plain text, often long: five goals in order, then "For
// you to decide:" and its questions. msgBody reads that text as paragraphs
// and lists so it reads like a note, not a wall; nothing in it is markup
// (every block is built with textContent).
import { el } from "/core.js";
import { since } from "/request-wait.js";
import { metaSep } from "/meta-line.js";

// A message's text as blocks: paragraphs at blank lines; lines starting
// "- ", "* " or "• " as a list, "1. " or "1) " as a numbered one; a short
// line ending in ":" ("For you to decide:") as a lead-in. Text only: no
// markup is read from it.
var ITEM = /^\s*(?:[-*\u2022]|(\d{1,3})[.)])\s+(.*)$/;
export function msgBody(text) {
  var out = [], para = [], list = null;
  function endPara() {
    if (!para.length) return;
    var one = para.length === 1 && para[0].length <= 48 && /:\s*$/.test(para[0]);
    out.push(el("p", one ? "rm-msg-p rm-msg-lead" : "rm-msg-p", para.join("\n")));
    para = [];
  }
  function endList() { if (list) { out.push(list); list = null; } }
  String(text || "").split("\n").forEach(function (line) {
    var m = ITEM.exec(line);
    if (m) {
      var kind = m[1] ? "ol" : "ul";
      if (list && list.tagName.toLowerCase() !== kind) endList();
      if (!list) {
        endPara();
        list = el(kind, "rm-msg-list");
        if (m[1] && m[1] !== "1") list.start = Number(m[1]);
      }
      list.append(el("li", null, m[2]));
    } else if (!line.trim()) {
      endPara();
      endList();
    } else if (list && /^\s{2,}\S/.test(line)) {
      list.lastChild.append("\n" + line.trim());   // an item's next line
    } else {
      endList();
      para.push(line);
    }
  });
  endPara();
  endList();
  return out;
}

function answerText(a) {
  var picked = (a.selected || []).concat(a.other ? [a.other] : []);
  return (a.header ? a.header + ": " : "") + (picked.join(", ") || "(no answer)");
}

export function message(m, pending) {
  var li = el("li", "rm-msg"), mine = m.author === "you";
  li.dataset.author = mine ? "you" : "owner";
  li.dataset.id = String(m.id);
  var head = el("p", "rm-msg-head meta-line");
  head.append(el("span", "rm-msg-who", mine ? "You" : "Product owner"), metaSep(), el("span", null, since(m.created, Date.now())));
  li.append(head);
  var d = m.data || {};
  if (m.kind === "questions") {
    var qs = d.questions || [];
    li.append(el("p", "rm-msg-body", (qs.length === 1 ? "Asked a question" : "Asked " + qs.length + " questions") +
                                       (pending ? " (answer below):" : ":")));
    var ul = el("ul", "rm-msg-list");
    qs.forEach(function (q) { ul.append(el("li", null, q.question)); });
    li.append(ul);
  } else if (m.kind === "answers") {
    var al = el("ul", "rm-msg-list");
    (d.answers || []).forEach(function (a) { al.append(el("li", null, answerText(a))); });
    li.append(el("p", "rm-msg-body", "Answered:"), al);
  } else {
    var body = el("div", "rm-msg-body");
    body.append.apply(body, msgBody(m.body));
    li.append(body);
  }
  return li;
}
