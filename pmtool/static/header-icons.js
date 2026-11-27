// PM local board: the icons of the quiet page buttons in the header (Inbox,
// Triage, Requests), drawn as one family with the command, gear and theme
// icons: a 16 px grid, 1.5 px strokes in currentColor with round caps and
// joins (the stroke is set in CSS), no fills. Each has its own outline so
// they can be told apart at 16 px in one colour:
//   - Inbox: a tray with an arrow coming in;
//   - Triage: a check and a cross beside two lines (accept or decline);
//   - Requests: a rounded speech bubble with three dots.
// The SVG is decorative (aria-hidden); the button's name and title carry
// the words and the shortcut.
import { feature } from "/core.js";

var NS = "http://www.w3.org/2000/svg";
var PATHS = {
  inbox: ["M2 9.5V13.5h12V9.5", "M2 9.5h3.5l1 1.5h3l1-1.5H14", "M8 2v5.5", "M5.5 5 8 7.5 10.5 5"],
  triage: ["M2.5 4.5l1.25 1.25L6 3.5", "M8.5 4.5h5", "M2.5 10l3 3M5.5 10l-3 3", "M8.5 11.5h5"],
  requests: ["M4 2.5h8A2 2 0 0 1 14 4.5v5a2 2 0 0 1-2 2H8.5L5 14v-2.5H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2z",
             "M5.5 7h0M8 7h0M10.5 7h0"]
};

export function headerIcon(name) {
  var svg = document.createElementNS(NS, "svg");
  [["width", "16"], ["height", "16"], ["viewBox", "0 0 16 16"], ["aria-hidden", "true"], ["focusable", "false"]]
    .forEach(function (a) { svg.setAttribute(a[0], a[1]); });
  svg.setAttribute("class", "header-icon");
  svg.dataset.icon = name;
  PATHS[name].forEach(function (d) {
    var p = document.createElementNS(NS, "path");
    p.setAttribute("d", d);
    svg.append(p);
  });
  return svg;
}

feature({ name: "header-icons", order: 5 });
