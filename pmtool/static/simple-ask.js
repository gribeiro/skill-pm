// PM local board: the "Ask the PM" button in the header row while Simple
// view is on (simple-view.js). Simple view hides the Requests button, and
// its panel holds the only on-screen Ask the PM button above phone width,
// so this one stands in for it there:
//   - #ask-head, built once in the header row before the Requests button
//     (so it sits where Requests was); css/690-simple-ask.css shows it only
//     while data-simple is on <html>, from 641 px (a phone has the floating
//     Ask the PM button, #new-task-fab, which stays as it is);
//   - a click opens the Ask the PM box (ask.js) exactly as C does, and
//     closing the box puts focus back on it;
//   - requests.js's paintButton keeps its hidden state (until the board is
//     ready and has a project) and its needs-you count, with the name
//     "Ask the PM, N requests need you", as on the floating button. It is
//     never rebuilt: a poll updates the count in place.
import { $, el, feature, ui } from "/core.js";
import { headerIcon } from "/header-icons.js";

export var ID = "ask-head";

function buildAskHead() {
  var bar = document.querySelector("header.top .bar");
  if (!bar || $(ID)) return;
  var b = el("button", "toggle ask-head");
  b.type = "button";
  b.id = ID;
  b.hidden = true;
  b.title = "Ask the PM for something in your own words (C)";
  b.setAttribute("aria-keyshortcuts", "c");
  b.append(headerIcon("requests"), el("span", "ask-head-label", "Ask the PM"));
  var count = el("span", "count");
  count.hidden = true;
  b.append(count);
  b.addEventListener("click", function () { if (ui.openAsk) ui.openAsk({ from: b }); });
  var at = $("requests-toggle") || $("activity-toggle") || $("simple-head") || $("settings-open");
  if (at && at.parentNode === bar) bar.insertBefore(b, at);
  else bar.append(b);
}

feature({ name: "simple-ask", order: 690, bind: buildAskHead });
