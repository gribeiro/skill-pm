// PM local board: a Close filters button at the foot of the phone's open
// Filters disclosure (css/880-phone-filters.css; docs/design/direction.md,
// Header, "Phone: the Filters disclosure"). While open, the disclosure
// scrolls with the page (header-pin.js), so once read to its end its
// Filters button is off screen; this closes it where the reading ends and
// puts focus back on Filters (whose aria-expanded then says collapsed),
// scrolled into view. Shown only on a phone while Filters is open.
import { $, el, feature } from "/core.js";

function close() {
  var toggle = $("filters-toggle");
  if (!toggle || toggle.getAttribute("aria-expanded") !== "true") return;
  toggle.click(); // phone.js: the class and aria-expanded
  toggle.focus({ preventScroll: true });
  toggle.scrollIntoView({ block: "nearest" });
}

function bind() {
  var head = document.querySelector("header.top"), row = $("filter-row");
  if (!head) return;
  var foot = el("div", "wrap filters-foot");
  var btn = el("button", "filters-close", "Close filters");
  btn.type = "button";
  btn.id = "filters-close";
  btn.setAttribute("aria-controls", "filter-row");
  btn.addEventListener("click", close);
  foot.append(btn);
  if (row) row.after(foot); else head.append(foot);
}

feature({ name: "filters-foot", order: 880, bind: bind });
