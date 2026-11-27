// PM local board: the search row on one line with every filter on
// (leftovers-s13). "Clear filters" gets its second word in a span, so a
// narrow row shows "Clear" (css/620-leftovers-s13.css) while its name stays
// "Clear filters"; filter.js does the same for the count's "Showing ".
import { $, feature } from "/core.js";

function bindSearchRowFit() {
  var b = $("filter-clear");
  if (!b || b.querySelector(".filter-clear-word")) return;
  var word = document.createElement("span");
  word.className = "filter-clear-word";
  word.textContent = " filters";
  b.replaceChildren("Clear", word);
}

feature({ name: "search-row-fit", order: 621, bind: bindSearchRowFit });
